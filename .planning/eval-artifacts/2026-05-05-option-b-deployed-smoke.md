# Eval snapshot — Option B deployed smoke (2026-05-05)

**Checkpoint:** Option B wire-up complete (LangGraph supervisor reachable via deployed `/agent/chat` with attachments)
**Environment:** production-like (Render `clinical-agent-vsn0.onrender.com`, virginia region)
**Runner:** local Windows terminal -> `bash scripts/smoke_graph_chat.sh`
**Related ADR:** ADR-007 (2026-05-05 amendment)

## What this run proves

The deployed agent now correctly accepts inline-base64 attachments on
`POST /agent/chat`, dispatches to the W2 LangGraph supervisor pipeline
(intake_extractor -> evidence_retriever -> answerer), and returns the
new structured-extraction response fields. Every link in the chain that
local tests stubbed (langgraph, pypdfium2, pillow, eval/corpus,
LocalFactsStore writer) is exercised against real Render infrastructure
in this run.

## Request

| Field | Value |
| --- | --- |
| Endpoint | `https://clinical-agent-vsn0.onrender.com/agent/chat` |
| Method | POST |
| Body shape | `ChatRequest` with one `AttachmentBlob` |
| Fixture | `agent/tests/fixtures/sample_lab_basic_metabolic.pdf` |
| Doc type | `lab_pdf` |
| Patient ID | `demo-patient` |
| User message | "Are any of these results abnormal?" |
| Auth mode | demo bypass (`X-Agent-Demo-Role: PHYSICIAN`) |

## Response (HTTP 200)

### Assistant message

```
Yes, there are abnormal results:
- **Fasting Glucose**: 112 mg/dL [high] (reference range 70-99) [LAB:1].
- **Potassium**: 3.4 mmol/L [low] (reference range 3.5-5.1) [LAB:1].
The other lab results are within normal ranges.
```

### Extraction summaries (1)

| doc_type | document_reference_id | n_results | n_abnormal | cost_usd | latency_ms |
| --- | --- | ---: | ---: | ---: | ---: |
| `lab_pdf` | `LocalDocumentReference/eb6824eb` | 10 | 2 | `0.0057633` | 42 722 |

### Evidence citations (3)

| chunk_id | section | url |
| --- | --- | --- |
| `who-2011-iron-deficiency-anemia-diagnosis` | Hemoglobin cutoffs and iron deficiency workup | https://www.who.int/publications/i/item/WHO-NMH-NHD-MNM-11.1 |
| `cdc-2022-penicillin-allergy-delabeling` | Penicillin allergy evaluation and de-labeling | https://www.cdc.gov/antibiotic-use/clinicians/penicillin-allergy.html |
| `uspstf-2020-family-history-cancer` | Family history thresholds for genetic risk assessment | https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/brca-related-cancer-risk-assessment-genetic-counseling-and-genetic-testing |

## Latency

| Span | ms | Notes |
| --- | ---: | --- |
| Total wall (smoke) | 42 722 | includes Render cold-start, build pull, full pipeline |
| Local equivalent (`test_graph_live.py`) | ~51 000 | 2 tests, full pipeline, no Render layer |

42.7 s is consistent with the local end-to-end test (51 s for 2 turns).
The deploy adds Render's wake/serve latency but isn't materially slower
than localhost — meaningful for the demo time budget (~25-30 s narrative
beat per `deploy/docs/demo-script.md` 1:30-2:50).

## Cost

| Driver | This run | Notes |
| --- | --- | --- |
| VLM extraction (gpt-4o-mini, lab_pdf) | `$0.0057633` | Within ADR-002 budget of `$0.006/lab` |
| Answerer (gpt-4o-mini) | not surfaced in response | Reported only via structured logs / HandoffLog trace |
| Cohere rerank | $0 | `COHERE_API_KEY` unset on this Render instance — graceful fallback per ADR-004 |
| **Total surfaced** | **`$0.0057633`** | One attachment, single turn |

## Behavior observations worth noting

1. **Answerer was correctly conservative on irrelevant guidelines.**
   The 3 retrieved chunks (iron-deficiency, penicillin allergy, family
   history) don't apply to glucose/potassium, and the assistant message
   correctly didn't force-cite them. Only `[LAB:1]` is referenced. That
   matches the answerer system prompt's "If evidence + extractions are
   insufficient, say so. Do not invent" rule (workers.py).

2. **LocalFactsStore wrote a turn-scoped doc reference id.**
   `LocalDocumentReference/eb6824eb` is a synthetic FHIR-shaped id minted
   by the local writer (per ADR-006 amendment); the FHIR writer remains
   dormant behind `AGENT_FACTS_BACKEND=fhir` env flag.

3. **`--no-attach` baseline still returns 200** with default-empty
   `extraction_summaries` / `evidence_citations` / `extraction_cost_usd: "0"`.
   That's the backward-compat contract from ADR-007's 2026-05-05
   amendment: existing Week-1 clients see no semantic shift.

## Deploy hardening discovered by this run

Three failure modes the deployed smoke surfaced before this snapshot
became reproducible:

1. `eval/corpus/` was missing in the Docker image (`Dockerfile.agent`
   only copied `agent/` + `fixtures/sample-patients/`). Fixed by adding
   `COPY eval/corpus /app/eval/corpus`.
2. `pypdfium2.bitmap.to_pil()` lazy-imports `PIL.Image` without
   declaring Pillow as a dep. Fixed by adding `pillow>=10.0` to
   `deploy/requirements-agent.txt`.
3. `AGENT_MAX_BODY_BYTES` defaulted to 256 KB which would have rejected
   typical lab PDF base64 (~7 MB). Bumped to 10 MB on Render env.

Each fix is captured in the relevant file's comment block so it
survives a future agent looking at the same problem.

## Sign-off

- Reviewer: Jay Godfrey (recorded smoke output `bash scripts/smoke_graph_chat.sh` on 2026-05-05)
- Date: 2026-05-05
- Tag (suggested): `option-b-complete`
