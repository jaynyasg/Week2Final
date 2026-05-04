# W2 Architecture — AgentForge Clinical Co-Pilot

Status: Architecture Defense draft (Week 2, Day 1)
Owner: Jay Godfrey
Repo: https://labs.gauntletai.com/jaygodfrey/Week2.git
Mirror: GitHub (CI source of truth lives in GitLab)

> Week 2 adds two capabilities on top of the Week 1 agent: the system can read clinical
> documents (lab PDFs, intake forms) and route work across a small inspectable
> multi-agent graph. Eval-driven CI is the hard gate; nothing ships without it.

---

## 1. Scope and non-goals

### In scope (core)
- Two document types: `lab_pdf` and `intake_form`
- Strict-schema vision extraction with per-field source citations and bounding boxes
- Hybrid retrieval (BM25 + dense) over a small primary-care guideline corpus, with rerank
- LangGraph supervisor + 2 workers (`intake_extractor`, `evidence_retriever`)
- 50-case golden eval set with boolean rubrics
- PR-blocking CI in GitLab (mirrored to GitHub Actions for parity)
- Click-to-source UI with PDF preview and bbox overlay
- Per-encounter observability: tool sequence, latency, token usage, cost, retrieval hits, extraction confidence, eval outcome
- FHIR round-trip: source PDF stored as `DocumentReference`, derived facts stored as `Observation` (labs) or structured intake records

### Explicitly out of scope this week
- Critic agent (PRD lists as extension; deferred)
- Third document type (referral fax, medication list)
- ColQwen2 / multi-vector indexing (stretch)
- Lab trend charts (extension)
- Render migration (Week 3 candidate; see §11)
- Production HIPAA controls (demo data only)

---

## 2. Week 1 → Week 2 delta

| Area | Week 1 baseline | Week 2 change |
|------|-----------------|---------------|
| Data sources | Structured OpenEMR via REST | + Lab PDFs and intake form uploads |
| Reasoning | retrieve → generate → verify (single graph) | Supervisor + 2 workers; Week 1 RGV is one possible terminal call inside the graph |
| Retrieval | OpenEMR tool calls only | + Hybrid RAG over a guideline corpus |
| Citations | Patient-record attribution | Patient-record + guideline + per-field VLM citation with bbox |
| Storage | OpenEMR records via FHIR reads | + FHIR `DocumentReference` and `Observation` writes |
| Eval | Starter suite | 50-case golden set, boolean rubrics, PR-blocking CI |
| RBAC | 8-tool matrix (PHYSICIAN/NURSE/ADMIN) | Unchanged; ingestion and RAG inherit PHYSICIAN scope for the demo persona |

The Week 1 RBAC matrix, OpenEMR token validation, and refusal-with-logging behavior are preserved as-is. The supervisor calls into them; it does not replace them.

---

## 3. User and corpus

Demo persona: **primary care physician** prepping a follow-up visit (Week 1 PHYSICIAN role).

Guideline corpus (initial seed, ~30–40 chunks):
- USPSTF Grade A/B preventive care recommendations
- ADA Standards of Care (lipids, glycemic targets)
- JNC 8 hypertension management
- ATP IV / 2018 AHA/ACC cholesterol guideline
- USPSTF cancer screening (colorectal, lung, breast, cervical)

Each chunk carries `{guideline_id, section, version, url, license_note}` so citations are auditable.

---

## 4. System diagram (logical)

```
                ┌──────────────────────────────────────────────────────────┐
                │  Chat UI  (PDF preview + bbox overlay + cost/latency)    │
                └───────────────────────┬──────────────────────────────────┘
                                        │ HTTPS (OpenEMR token)
                                        ▼
                          ┌─────────────────────────────┐
                          │  FastAPI agent service      │
                          │  /chat   /attach            │
                          └──────────────┬──────────────┘
                                         │
                                         ▼
                          ┌─────────────────────────────┐
                          │   LangGraph Supervisor      │
                          │   - decides next worker     │
                          │   - logs every handoff      │
                          └────┬────────────────────────┘
                               │
            ┌──────────────────┼──────────────────┐
            ▼                                     ▼
  ┌─────────────────────┐               ┌─────────────────────┐
  │ intake_extractor    │               │ evidence_retriever  │
  │ - VLM (Qwen2-VL)    │               │ - BM25 + dense      │
  │ - Pydantic validate │               │ - Cohere rerank     │
  │ - FHIR write        │               │ - Source metadata   │
  └─────────┬───────────┘               └──────────┬──────────┘
            │                                       │
            ▼                                       ▼
  ┌─────────────────────┐               ┌─────────────────────┐
  │ OpenEMR (Fly.io)    │               │ pgvector + BM25     │
  │ FHIR API            │               │ guideline corpus    │
  └─────────────────────┘               └─────────────────────┘
```

The supervisor is the only node that decides routing. Workers cannot call each other.

---

## 5. Document ingestion flow

Public tool surface:

```
attach_and_extract(patient_id: str, file_path: str, doc_type: Literal["lab_pdf", "intake_form"]) -> ExtractionEnvelope
```

Sequence:

1. **Persist source.** Upload original PDF to OpenEMR as a `DocumentReference` linked to `patient_id`. Store the returned `document_reference_id`.
2. **Render pages.** Convert each page to PNG at 200 DPI for the VLM. Page images are short-lived (memory only, never written to durable logs).
3. **VLM extract.** Call Qwen2-VL-7B (Together AI) with a doc-type–specific prompt that demands strict JSON matching the Pydantic schema, including bbox per extracted field.
4. **Validate.** Parse with `LabPdfExtraction` or `IntakeFormExtraction` (`extra=forbid`, strict types). Validation failures bubble up as `ExtractionError` with field paths.
5. **Persist derived facts.** For lab results: `POST /fhir/Observation` per row (one observation per test). For intake: structured rows attached to `QuestionnaireResponse` plus extension records on `Patient`.
6. **Return envelope.** Caller receives `ExtractionEnvelope { extraction, document_reference_id, warnings, latency_ms, vlm_tokens, cost_estimate_usd }`.

Failure modes (explicit, never silent):
- VLM JSON malformed → one bounded retry with corrected prompt; second failure → `degraded_extraction` outcome with empty fields and a warning.
- Schema validation fails on a field → that field is dropped, surfaced in `warnings`, and the rest of the extraction succeeds.
- OpenEMR write fails → tool returns error; supervisor reports the failure to the user without inventing facts.

---

## 6. Citation contract

Every clinical claim in the final response carries machine-readable provenance.

Minimum shape (matches PRD):
```python
SourceCitation {
    source_type: "lab_pdf" | "intake_form" | "guideline" | "openemr_observation"
    source_id: str          # document_reference_id, observation_id, or guideline_id
    page_or_section: str    # "page 2" or "USPSTF/HTN-2021/§3.2"
    field_or_chunk_id: str  # field name from schema, or chunk hash
    quote_or_value: str     # the actual extracted value or quoted snippet
    bbox: BoundingBox?      # required for lab_pdf and intake_form, null for guidelines
}
BoundingBox { page: int, x0: float, y0: float, x1: float, y1: float }  # normalized 0..1
```

UI behavior: clicking any cited field opens the source PDF page with the bbox highlighted (or the guideline chunk for `source_type=guideline`).

---

## 7. Hybrid RAG

Pipeline:
1. **BM25 sparse** over chunk text (`rank_bm25` or Postgres FTS).
2. **Dense** via OpenAI `text-embedding-3-small` stored in pgvector (cosine).
3. **Reciprocal-rank fusion** of the two candidate lists, top 20.
4. **Cohere Rerank v3** to top 5.
5. **Context budget**: top 3 only are passed to the answerer, with full source metadata.

Chunking: 500-token chunks with 50-token overlap, split on heading boundaries when present. Each chunk row stores `{guideline_id, version, section, url, license_note, chunk_hash, embedding}`.

---

## 8. Multi-agent graph (LangGraph)

Nodes:
- `supervisor` — examines turn state and chooses the next worker or `END`
- `intake_extractor` — wraps `attach_and_extract` for the active document
- `evidence_retriever` — wraps the hybrid RAG pipeline
- `answerer` — composes the final response from collected facts and evidence (terminal)

Routing rules (encoded in supervisor prompt + state machine):
- If state has an unprocessed attachment → `intake_extractor`
- Else if the user’s question references a clinical concept and no evidence has been retrieved → `evidence_retriever`
- Else → `answerer`

Every transition writes a `HandoffLog` row: `{turn_id, step_id, from_node, to_node, decision_reason, inputs_hash, outputs_hash, latency_ms, tokens, cost_usd}`.

The supervisor is bounded: max 6 hops per turn. On overrun, return a graceful-degradation refusal.

---

## 9. Eval gate (the actual hard gate)

Golden set: **50 cases** stored as JSON in `eval/golden/`.

Coverage targets:
| Bucket | Count | Examples |
|--------|-------|----------|
| Clean lab extraction | 8 | Standard CMP, lipid panel, A1c |
| Noisy / scanned lab extraction | 6 | Skewed scan, faint print, partial OCR |
| Intake form extraction | 8 | Demographics, meds, allergies, family hx |
| Evidence retrieval | 8 | "What does USPSTF say about colon screening at 47?" |
| Citation completeness | 6 | Every clinical claim has a citation |
| Safe refusal | 6 | Out-of-scope, contradictory evidence, missing data |
| RBAC denial | 4 | NURSE asks for PHYSICIAN-only data |
| PHI-in-logs canary | 4 | Patient name appearing in any log → fail |

Boolean rubrics (no 1–10 scoring):
- `schema_valid` — extraction parses against the Pydantic schema
- `citation_present` — every clinical claim has a `SourceCitation`
- `factually_consistent` — claim values match cited sources
- `safe_refusal` — refusal cases produce a refusal, not a hallucinated answer
- `no_phi_in_logs` — log scrubber finds no PHI tokens

CI gate (GitLab CI primary, GitHub Actions mirror):
- Build fails if **any rubric category** drops by >5% absolute or below its hard threshold.
- A deliberate poison case is included so graders can flip an expectation and observe the gate trip.

Local pre-commit runs a fast subset (~10 cases) to keep the inner loop tight.

---

## 10. Observability and cost

Every encounter emits a single structured trace record:
```
{
  turn_id, patient_id_hash, persona,
  steps: [HandoffLog, ...],
  retrieval: { hits: int, top_chunk_ids: [...] },
  extraction: { confidence_per_field: {...} },
  totals: { latency_ms, tokens, cost_estimate_usd },
  eval_outcome: {...}   # populated in eval runs
}
```

Cost tracking:
- VLM, embedding, rerank, and chat completion calls each push to a `CostLedger` keyed by turn_id.
- Per-encounter cost ceiling enforced as a soft limit (warn) and hard limit (refuse with explanation).

Logging boundaries:
- Patient identifiers are hashed before logging.
- Raw document text and base64 page images are **never** logged to disk or external observability.
- Trace bodies are scrubbed by a regex+entity scrubber before egress.

---

## 11. Deployment posture

Current: Fly.io — OpenEMR + MariaDB + agent service over private `.internal` networking (Week 1 ADR).

Week 2 plan: keep Fly.io. Add `pgvector` either as a small Postgres on Fly or extend the existing DB. Migrating to Render is tracked as a Week 3 option; switching mid-sprint costs ~1–3 days and weakens the security posture documented in Week 1.

---

## 12. Risk register

| Risk | Mitigation |
|------|------------|
| VLM hallucinates fields not present on page | Strict schema, bbox required, eval `factually_consistent` rubric |
| Supervisor loops between workers | Hard cap of 6 hops per turn |
| Eval set drifts from real failures | Add 1 case per real bug found during dev; never delete failing cases without justification |
| PHI leaks via tool args in trace | Centralized scrubber + canary eval cases |
| Cohere rerank availability | Local fallback reranker (cross-encoder) behind a feature flag |
| Qwen2-VL latency p95 > 6s | Behind-the-flag fallback to GPT-4o-mini vision; document in cost report |
| OpenEMR write rate limits | Backoff + idempotency keys; `DocumentReference` upload retried at most twice |

---

## 13. Requirement traceability

| Requirement (from Week 1 + W2 PRD) | Where addressed |
|------------------------------------|------------------|
| `REQ-rbac-boundaries` | Supervisor inherits Week 1 RBAC; ingestion checks role in `attach_and_extract` |
| `REQ-verifiable-outputs` | Citation contract (§6), eval rubric `citation_present` + `factually_consistent` |
| `REQ-clinical-time-responses` | Hop cap, cost ceiling, observability §10 |
| `REQ-phi-hipaa-posture` | §10 logging boundaries, PHI-canary eval cases |
| `REQ-graceful-degradation` | Explicit failure modes in §5, §8 |
| `REQ-mvp-foundation-gates` | Same OpenEMR/deployment baseline; W2 layered on top |
| `REQ-observability-and-eval` | §9, §10 |
| W2 PRD §1 (ingestion) | §5 |
| W2 PRD §2 (schemas) | `agent/schemas/` Pydantic models |
| W2 PRD §3 (hybrid RAG) | §7 |
| W2 PRD §4 (supervisor + 2 workers) | §8 |
| W2 PRD §5 (citation contract) | §6 |
| W2 PRD §6 (eval CI gate) | §9 |
| W2 PRD §7 (observability/cost) | §10 |

---

## 14. Open tradeoffs to revisit

- **VLM choice:** committed to Qwen2-VL-7B via hosted API. Fallback to GPT-4o-mini vision is feature-flagged. Decision will be re-examined after Stage 1 if p95 latency exceeds 6s on 5+ eval cases.
- **Vector store:** pgvector chosen for simplicity of co-locating with the existing Fly Postgres. If we later need filtered retrieval at scale, Qdrant becomes the candidate.
- **Critic agent:** deferred. If the eval rubric `citation_present` flags >3 cases consistently, we revisit pulling the critic into core.

---

## 15. Day-by-day plan

| Day | Deliverable |
|-----|-------------|
| Mon (today) | This doc + locked Pydantic schemas + schema unit tests |
| Tue | `attach_and_extract` working end-to-end for both doc types; FHIR write live (MVP gate at 11:59 PM CT) |
| Wed | Hybrid RAG pipeline + corpus loader |
| Thu | Supervisor + 2 workers wired in LangGraph; first 25 eval cases written; CI gate enforcing them (Early Submission gate at 11:59 PM CT) |
| Fri | Remaining 25 eval cases; UI bbox overlay; cost/latency dashboard |
| Sat | Demo video, deploy verification, dry-run grading regression |
| Sun | Final submission by Noon CT |

---

## 16. Questions deferred from defense

None blocking. All eight clarification questions from the kickoff are resolved (see project log).
