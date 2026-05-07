# Deployed smoke with retrieval trace — 2026-05-07

Captured run of `bash scripts/smoke_graph_chat.sh` against the deployed
agent at `https://clinical-agent-vsn0.onrender.com`. Demonstrates all
seven Wednesday/Thursday rubric items observably in one command.

## Command

```bash
bash scripts/smoke_graph_chat.sh
```

## Result: HTTP 200

```
smoke: POST https://clinical-agent-vsn0.onrender.com/agent/chat  (attach=1, doc_type=lab_pdf)
smoke: question: Are any of these results abnormal?
smoke: python: py -3
smoke: HTTP 200
```

## ASSISTANT MESSAGE (grounded response with citations)

> Yes, there are abnormal results:
> - **Fasting Glucose**: 112 mg/dL [high] which is above the normal range of 70-99 mg/dL [LAB:1]. This indicates potential prediabetes or diabetes, as fasting glucose ≥126 mg/dL is diagnostic for diabetes [GUIDELINE:3].
> - **Potassium**: 3.4 mmol/L [low] which is below the normal range of 3.5-5.1 mmol/L [LAB:1]. This may indicate hypokalemia, which can have various causes and implications.

Maps to: grounded clinical response with explicit `[LAB:n]` and `[GUIDELINE:n]` citations.

## EXTRACTION SUMMARIES (extraction → persistence rubric items)

```
EXTRACTION SUMMARIES (1)  -- cost $0.00577005
  - lab_pdf  LocalDocumentReference/c2f57e27  -- 10 results (2 abnormal)  -- $0.00577005, 48928 ms
```

- 10 lab rows extracted, 2 flagged abnormal (Fasting Glucose high, Potassium low)
- Cost $0.00577 — under the ADR-002 budget (~$0.006 per attachment-bearing turn)
- `LocalDocumentReference/c2f57e27` is a synthetic FHIR-shaped id minted by `LocalFactsStore` (per ADR-006 amendment; see `agent/tools/local_facts_store.py`)
- Persistence audit trail at `data/facts/<patient_id>/<turn_id>.jsonl`

## EVIDENCE CITATIONS (metadata separation rubric)

```
EVIDENCE CITATIONS (3)
  - [aasld-2017-hepatic-injury-patterns]  Pattern recognition in abnormal liver enzymes  -- https://www.aasld.org/practice-guidelines
  - [who-2011-iron-deficiency-anemia-diagnosis]  Hemoglobin cutoffs and iron deficiency workup  -- https://www.who.int/publications/i/item/WHO-NMH-NHD-MNM-11.1
  - [ada-standards-2024-glycemic-targets]  Glycemic Targets  -- https://diabetesjournals.org/care/issue/47/Supplement_1
```

Each citation prints `chunk_id`, `section`, and `url` as separate fields — citation metadata is structurally separated from chunk text in `EvidenceCitation` (`agent/http/schemas.py:112`), not concatenated into a single string.

## RETRIEVAL TRACE (sparse + dense + rerank rubric items)

```
RETRIEVAL TRACE  (sparse + dense + RRF + rerank)
  corpus_size       : 30
  bm25 (sparse)     : k=20, n=20, top=['who-2011-iron-deficiency-anemia-diagnosis', 'cdc-2022-penicillin-allergy-delabeling', 'ada-standards-2024-cv-risk-in-diabetes']
  dense             : k=20, n=20, top=['who-2011-iron-deficiency-anemia-diagnosis', 'aasld-2017-hepatic-injury-patterns', 'aace-2020-hypothyroidism-tsh-thresholds']
  fused (RRF k=60)  : n=27, top=['who-2011-iron-deficiency-anemia-diagnosis', 'cdc-2022-penicillin-allergy-delabeling', 'uspstf-2020-family-history-cancer']
  rerank            : APPLIED model=rerank-english-v3.0 candidates=5 kept=3 scores=[0.0012, 0.001, 0.0005]
  final top-3 chunks : ['aasld-2017-hepatic-injury-patterns', 'who-2011-iron-deficiency-anemia-diagnosis', 'ada-standards-2024-glycemic-targets']
```

What this proves:

1. **Hybrid retrieval really is hybrid.** BM25 top-3 and dense top-3 differ at positions 2 and 3 — both lanes contribute. If one lane were a no-op the top-3 would match identically.
2. **RRF fusion is doing work.** The fused top-3 differs from either BM25 alone or dense alone (e.g., `uspstf-2020-family-history-cancer` appears in fused-top-3 but in neither sparse-top-3 nor dense-top-3 at index 2).
3. **Cohere Rerank v3 is actually applied.** `applied=True`, `model=rerank-english-v3.0`, with explicit per-document relevance scores. The final top-3 chunks differ from the fused top-3 — `aasld-2017-hepatic-injury-patterns` is rerank position 1 but wasn't in the fused top-3, demonstrating the reranker reordered.
4. **Graceful no-rerank fallback exists.** When `COHERE_API_KEY` is unset, the `rerank` line reads `SKIPPED reason=cohere_api_key_unset (graceful no-rerank fallback)` and the fused order is used directly. Confirmed by `agent/rag/retrieve.py::_cohere_rerank` returning `applied=False` in that branch.

Note on the low absolute rerank scores (0.0012, 0.001, 0.0005): Cohere relevance scores are 0–1, and these are low because the user's question ("Are any of these results abnormal?") is more about extracting interpretation from labs than retrieving guideline text. The reranker is correctly identifying that no guideline chunk strongly answers the literal question — the answerer leans on the extracted lab values for the abnormal flags and uses the glycemic-targets guideline only to contextualize the "potential prediabetes" framing.

## Rubric coverage in this single command

| Rubric item | Where to look in the smoke output |
|---|---|
| PDF ingestion + extraction | `EXTRACTION SUMMARIES` block |
| Cost discipline | `cost $0.00577005` field |
| OpenEMR/FHIR persistence (LocalFactsStore default per ADR-006 amendment) | `LocalDocumentReference/c2f57e27` id format |
| Hybrid RAG (sparse + dense) | `RETRIEVAL TRACE` lines 2 + 3 |
| RRF fusion | `fused (RRF k=60)` line |
| Reranking | `rerank: APPLIED model=...` line |
| Evidence metadata separation | `EVIDENCE CITATIONS` block (chunk_id / section / url separated) |
| Grounded response with citations | `ASSISTANT MESSAGE` (`[LAB:1]`, `[GUIDELINE:3]` inline) |

50-case eval-gate visibility is the parallel command `bash scripts/run_eval_gate_local.sh`
(captured separately at `2026-05-07-eval-gate-local-run.md`).

PHI-safe logging is documented at `docs/PHI-LOGGING-POLICY.md` and verified via
`python -m pytest agent/tests/integration/test_agent_limits_and_observability.py -v`.

## Reproduction

```bash
git clone https://labs.gauntletai.com/jaygodfrey/Week2.git
cd Week2
bash scripts/smoke_graph_chat.sh
```

The deployed-Render run takes ~30–50 s including cold-start. Captured timing in this run:
~49 s extraction latency, ~$0.006 cost. See `SUBMISSION.md` for the full traceability table.
