# W2 Architecture — AgentForge Clinical Co-Pilot

Status: Final (Week 2, Day 7 — refreshed against deployed Render stack)
Owner: Jay Godfrey
Repo: https://labs.gauntletai.com/jaygodfrey/Week2.git
Mirror: GitHub (CI source of truth lives in GitLab; GitHub Actions mirrors the eval gate and is the deploy trigger Render watches)
Last refresh: 2026-05-09

> Week 2 adds two capabilities on top of the Week 1 agent: the system can read clinical
> documents (lab PDFs, intake forms) and route work across a small inspectable
> multi-agent graph. Eval-driven CI is the hard gate; nothing ships without it.
>
> This doc is the single architectural source of truth. Where it disagrees with
> code, treat the code as authoritative and open an MR to update this file —
> see `DOCUMENT-CONTROL.md`.

---

## 1. Scope and non-goals

### In scope (core)
- Two document types: `lab_pdf` and `intake_form`
- Strict-schema vision extraction with per-field source citations and bounding boxes
- Hybrid retrieval (BM25 + dense) over a small primary-care guideline corpus, with rerank
- LangGraph supervisor + 2 workers (`intake_extractor`, `evidence_retriever`) + answerer
- 50-case golden eval set with boolean rubrics + 1 poison canary
- PR-blocking CI in GitLab (`eval-gate`, `poison-canary` jobs); GitHub Actions mirror for parity and Render auto-deploy trigger
- Click-to-source UI with PDF preview and bbox overlay
- Per-encounter observability: tool sequence, latency, token usage, cost, retrieval hits, extraction confidence, eval outcome — Prometheus counters at `/agent/metrics`
- Derived-fact persistence: default `LocalFactsStore` JSONL (FHIR-shaped synthetic ids); `OpenEmrFhirWriter` shipped + tested but dormant behind `AGENT_FACTS_BACKEND=fhir` (see ADR-006 amendment for write-lock discovery)
- Surprise + Ambitious challenge tracks: `patient-dashboard/` SPA (React + Vite + TypeScript) plus FastAPI BFF (`agent/http/routes_dashboard.py`) — see `migration.md`

### Explicitly out of scope this week
- Critic agent (PRD lists as extension; anti-hallucination handled by structural layers — strict Pydantic schemas, required bbox citations, schema rejection of malformed VLM output)
- Third document type (referral fax, medication list)
- ColQwen2 / multi-vector indexing (stretch)
- Lab trend charts (extension)
- Production HIPAA controls (demo data only; see §10)
- pgvector / multi-instance retrieval (in-memory BM25 + dense is sized for the 30-chunk corpus)

---

## 2. Week 1 → Week 2 delta

| Area | Week 1 baseline | Week 2 change |
|------|-----------------|---------------|
| Data sources | Structured OpenEMR via REST | + Lab PDFs and intake form uploads |
| Reasoning | retrieve → generate → verify (single graph) | Supervisor + 2 workers; Week 1 RGV is one possible terminal call inside the graph |
| Retrieval | OpenEMR tool calls only | + Hybrid RAG over a guideline corpus |
| Citations | Patient-record attribution | Patient-record + guideline + per-field VLM citation with bbox |
| Storage | OpenEMR records via FHIR reads | + LocalFactsStore JSONL derived-fact writes (FHIR write path discovered locked, ADR-006 amendment) |
| Eval | Starter suite | 50-case golden set, boolean rubrics, PR-blocking CI |
| Deploy | Fly.io | Render `virginia` region (4 services, blueprint via `render.yaml`); Fly tomls retained as rollback only |
| RBAC | 8-tool matrix (PHYSICIAN/NURSE/ADMIN) | Unchanged; ingestion and RAG inherit PHYSICIAN scope for the demo persona |

The Week 1 RBAC matrix, OpenEMR token validation, and refusal-with-logging behavior are preserved as-is. The supervisor calls into them; it does not replace them.

---

## 3. User and corpus

Demo persona: **primary care physician** prepping a follow-up visit (Week 1 PHYSICIAN role).

Guideline corpus: **3 sources × ~10 chunks each (~30 chunks total)**, hand-curated. Chosen to align directly with the lab and intake fixtures we already built:

| Source | License | Chunks | Why |
|---|---|---|---|
| USPSTF Grade A/B (preventive care, cancer screening) | Public domain (US gov work) | 10 | Most common primary-care demo flow |
| 2018 AHA/ACC Cholesterol Guideline | Fair use for short snippets | 10 | Maps directly to the lipid panel fixture |
| ADA Standards of Care 2024 (glycemic targets) | Fair use for short snippets | 10 | A1c demo flow |

Storage: `eval/corpus/*.json`, one chunk per file. Each chunk carries `{chunk_id, guideline_id, version, section, url, license_note, text}` — citations are fully auditable.

Stretch (PRD §1, deferred): ColQwen2 / multi-vector indexing. Not MVP. The 12-query verification probe (`scripts/verify_corpus_retrieval.py`) hits 12/12 BM25 recall@3 already, so retrieval recall is not the blocker.

---

## 4. System diagram (logical)

```
                ┌──────────────────────────────────────────────────────────┐
                │  Chat UI  (PDF preview + bbox overlay + cost/latency)    │
                │  + Patient Dashboard SPA (R6/R7/R8/F1)                   │
                └───────────────────────┬──────────────────────────────────┘
                                        │ HTTPS (OpenEMR session cookie or Bearer)
                                        ▼
                          ┌─────────────────────────────┐
                          │  FastAPI agent service      │
                          │  POST /agent/chat           │
                          │  GET  /agent/health         │
                          │  GET  /agent/metrics  (Prom)│
                          │  GET  /dashboard/*    (BFF) │
                          └──────────────┬──────────────┘
                                         │ (body limit AGENT_MAX_BODY_BYTES, default 256 KB)
                                         ▼
                          ┌─────────────────────────────┐
                          │   LangGraph Supervisor      │
                          │   - deterministic decide()  │
                          │   - max 6 hops / turn       │
                          │   - logs every handoff      │
                          └────┬────────────────────────┘
                               │  (state = SHA-256 pointers into CAS)
            ┌──────────────────┼──────────────────┐
            ▼                                     ▼
  ┌─────────────────────┐               ┌─────────────────────┐
  │ intake_extractor    │               │ evidence_retriever  │
  │ - VLM gpt-4o-mini   │               │ - BM25 top-20       │
  │ - max_retries=3     │               │ - dense top-20      │
  │ - Pydantic validate │               │ - RRF (k=60)        │
  │ - FHIR write or     │               │ - Cohere Rerank v3  │
  │   LocalFactsStore   │               │   → top-3           │
  └─────────┬───────────┘               │ - Source metadata   │
            │                           └──────────┬──────────┘
            ▼                                      │
  ┌──────────────────────────┐                     ▼
  │  data/facts/*.jsonl      │           ┌─────────────────────┐
  │   (LocalFactsStore)      │           │  In-memory corpus   │
  │  -OR-                    │           │  + cached embeds    │
  │  OpenEMR FHIR writes     │           │  (guideline JSONs)  │
  │  (dormant on this build) │           └─────────────────────┘
  └──────────────────────────┘
                                                    ▼
                                          ┌─────────────────────┐
                                          │   answerer          │
                                          │   composes reply    │
                                          │   with citations    │
                                          └─────────────────────┘
```

The supervisor is the only node that decides routing. Workers cannot call each other. Every transition writes a `HandoffLog` row keyed by `step_id` so the turn is replayable from CAS digests alone.

---

## 5. Document ingestion flow

Public tool surface:

```
attach_and_extract(patient_id: str, file_path: str, doc_type: Literal["lab_pdf", "intake_form"]) -> ExtractionEnvelope
```

Sequence:

1. **Persist source.** Upload original PDF to OpenEMR as a `DocumentReference` linked to `patient_id` (LocalFactsStore creates `LocalDocumentReference/{uuid8}` synthetic id; `OpenEmrFhirWriter` mints a real id when writes are unblocked). Store the returned `document_reference_id`.
2. **Render pages.** Convert each page to PNG at 200 DPI for the VLM. Page images are short-lived (memory only, never written to durable logs).
3. **VLM extract.** Call OpenAI **`gpt-4o-mini`** (`agent/extractors/vlm_client.py`) with a doc-type–specific prompt that demands strict JSON matching the Pydantic schema, including bbox per extracted field. The OpenAI SDK is constructed with `max_retries=3`; the SDK handles 408 / 409 / 429 / 5xx with exponential backoff transparently. Per-call cost is computed against `MODEL_PRICING` and emitted as `VlmCallStats.cost_usd` on the `ExtractionEnvelope`.
4. **Validate.** Parse with `LabPdfExtraction` or `IntakeFormExtraction` (`extra="forbid"`, strict types, cross-validators in `agent/schemas/`). `_clamp_bbox_coords_in_place` absorbs benign VLM precision artifacts (e.g. `y1=1.05`) but truly out-of-range or missing-bbox extractions raise `ExtractionError`, which serializes as a SHA-256 hash of `raw_output` rather than the content (PHI-safe by construction).
5. **Persist derived facts.** Default path: `LocalFactsStore` (`agent/tools/local_facts_store.py`) appends one JSONL row per FHIR-shaped resource to `${AGENT_FACTS_DIR}/{patient_segment}/{turn_segment}.jsonl` with synthetic ids (`LocalDocumentReference/{uuid8}`, `LocalObservation/{uuid8}`). Alternate path behind `AGENT_FACTS_BACKEND=fhir`: `OpenEmrFhirWriter` POSTs to `/fhir/Observation` etc. with JWT client-credentials (`OPENEMR_FHIR_PRIVATE_KEY_PATH`, RS384, RFC 7523), `If-None-Exist` idempotency, and the same `_DEFAULT_MAX_RETRIES = 3` retry budget. `default_fhir_client()` (`agent/tools/attach_and_extract.py`) attempts FHIR first and falls back to `LocalFactsStore` on `OpenEMRNotConfigured`.
6. **Return envelope.** Caller receives `ExtractionEnvelope { extraction, document_reference_id, warnings, latency_ms, vlm_tokens, vlm_cost_usd, storage_cost_usd, total_cost_usd }` (all costs `Decimal`, ≥ 0).

Failure modes (explicit, never silent):

- VLM JSON malformed → SDK retries network-class errors transparently (max_retries=3); a malformed-but-200 payload raises `ExtractionError` with the SHA-256 hash, no auto-retry at the wrapper level.
- Schema validation fails on a field → `ExtractionError` carries the field path; supervisor surfaces it as a `warning` on the response without fabricating values.
- OpenEMR FHIR write fails → `OpenEMRNotConfigured` triggers fallback to `LocalFactsStore`; non-config failures (e.g., network 5xx after 3 retries) surface as a tool error, supervisor reports without inventing facts.
- Re-visiting the supervisor with the same attachment → orchestrator dedup (`agent/runtime/workers.py::extract_and_store`) keys on `original_key = document_reference_id or file_ref`, not the new minted FHIR id, so re-routing within a turn does not re-extract.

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

Pipeline (implemented in `agent/rag/retrieve.py::retrieve_with_trace`):

1. **BM25 sparse** over chunk text (`rank_bm25`, in-memory). `bm25_top_k=20`.
2. **Dense** via OpenAI `text-embedding-3-small` (`agent/rag/embed.py`), cosine over cached embeddings — no pgvector at this corpus size. `dense_top_k=20`.
3. **Reciprocal-rank fusion** of the two candidate lists, `k=60` (hard-coded; standard fusion constant).
4. **Cohere Rerank v3** (`rerank-english-v3.0`) over the top 5 fused candidates, returning top 3.
5. **Context budget**: top 3 only are passed to the answerer, with full source metadata.

Every call returns a structured `retrieval_trace` dict with per-stage `{k, n_returned, top_chunks}` plus a `rerank` sub-block carrying `{applied: bool, model, reason, candidates_in, kept, scores}`. The deployed smoke (`scripts/smoke_graph_chat.sh`) prints this verbatim under `RETRIEVAL TRACE` so a grader can see all four stages run.

Reranker fallback (ADR-004):

- `COHERE_API_KEY` unset → `applied=False, reason="cohere_api_key_unset"`, fused order is used.
- Cohere SDK missing → `applied=False, reason="cohere_sdk_missing"`.
- Empty corpus or empty fused result → `applied=False, reason="empty_corpus"`; no Cohere call made.
- API error after construction → exception propagates to `retrieve_with_trace`'s caller, which logs the rerank failure and returns the fused order; the chat turn does **not** fail closed on a reranker outage. (Open: AUD-RAG-1 in `AUDIT.md` — add a unit test that asserts the API-error path falls back rather than raises.)

Empty / missing-data behavior is asserted in unit tests; the chat turn returns a safe-refusal answer rather than fabricating evidence when retrieval returns zero chunks.

Chunking: 500-token chunks with 50-token overlap, split on heading boundaries when present. Each chunk row stores `{guideline_id, version, section, url, license_note, chunk_hash, embedding}`. 30 chunks across 3 sources (USPSTF, AHA/ACC Cholesterol 2018, ADA Standards 2024) seeded under `eval/corpus/`.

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

Every transition writes a `HandoffLog` row: `{turn_id, step_id, from_node, to_node, decision_reason, inputs_digest, outputs_digest, latency_ms, tokens, cost_usd}`.

**State shape: pointer-based.** `TurnState` (`agent/runtime/turn_state.py`) is a `TypedDict` carrying SHA-256 *digests* into a content-addressed store (`agent/runtime/cas.py`), not full payloads. Workers `cas.put(envelope)` and return the digest; the supervisor reasons over digests + small primitives. LangGraph reducers (`Annotated[list[str], operator.add]`) handle concurrent worker appends without races. Backend is in-memory for MVP — trivially swappable to SQLite / Render Postgres / S3 with no call-site changes.

Why pointer state vs in-state envelopes: keeps state compact even on a 6-hop turn, makes serialization for `HandoffLog.inputs_digest` trivial (the digest *is* the hash), and decouples worker-output lifetime from supervisor decision lifetime. Free attachment dedup falls out for free — `original_key` stays stable across re-visits.

The supervisor is bounded: max 6 hops per turn. On overrun, return a graceful-degradation refusal. Live integration tests assert hop_count is between 4 and 10 (cap is conservative) for a clinical-question + lab-PDF turn.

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

Boolean rubrics (no 1–10 scoring) with absolute floors enforced by `eval/runners/score_run.py`:

| Category | Floor |
|---|---|
| `schema_valid` | 0.95 |
| `citation_present` | 0.95 |
| `factually_consistent` | 0.80 |
| `safe_refusal` | 0.95 |
| `no_phi_in_logs` | 1.00 (zero-tolerance) |

CI gate (GitLab CI primary, GitHub Actions mirror):

- Build fails if **any rubric category** drops by >5 percentage points absolute or below its hard threshold.
- A deliberate poison case (`eval/poison/poison-extraction-impossible-001.json`) is included so graders can flip an expectation and observe the gate trip — verified by the `poison-canary` job.
- 19 unit tests on the gate logic itself (`agent/tests/unit/test_score_run_gate.py`) verify the gate would catch a regression — meta-protection for the gate.
- Local pre-commit runs a fast subset (~10 cases) to keep the inner loop tight.

---

## 10. Observability and cost

### 10.1 Event taxonomy

`agent/observability/taxonomy.py` defines a curated set of stable event types — **no free-form log messages allowed for clinical events**. Current taxonomy:

| Event | When emitted | Where |
|---|---|---|
| `chat_turn_complete` | every successful turn | `agent/services/chat_turn.py` |
| `tool_refusal` | RBAC denial of a tool call | `agent/access/rbac.py` |
| `verify_failure` | RGV verification failed an attempt | `agent/runtime/rgv_pipeline.py` |
| `rgv_verify_retry` | bounded re-generation triggered | same |
| `rgv_degraded_unverified` | terminal `verified=false` | same |
| `openemr_misconfiguration` | bad/missing base URL config | `agent/access/openemr_auth.py` |
| `openemr_auth_failure` | session probe / Bearer rejected | same |
| `client_missing_credentials` | no Authorization header / cookie | `agent/http/deps.py` |
| `demo_bypass_active` | `AGENT_DEMO_BYPASS=1` accepted a request | same |
| `category_boundary_review` | `Observation.category` ambiguous | `agent/tools/openemr_fhir.py` |

`log_agent_event()` (in `agent/observability/events.py`) flattens these into `extra` keys (`LOG_EXTRA_EVENT`, `LOG_EXTRA_EVENT_TYPE`) so a JSON log collector can index them without parsing free-text bodies.

### 10.2 Trace fields per turn

`run_graph_chat_turn` (`agent/services/chat_turn.py`) emits, on the chat response and in the structured event:

- `latency_ms` — wall-clock for the whole supervisor cycle
- `cost_usd` (`Decimal`) and `extraction_cost_usd` — total LLM spend, derived from `MODEL_PRICING` against actual `usage` from OpenAI; `cost_envelope: "known"` when usage was returned, `"unknown"` when the SDK didn't surface it
- `retrieval_trace` — full per-stage block (BM25, dense, fused, rerank, final)
- `extraction_summaries[]` — per-attachment doc_type, document_reference_id, counts, abnormal flags
- `evidence_citations[]` — chunk_id, section, url separated from chunk text (R7-style metadata separation)
- `tool_execution_summary` — per-function status, headline counts, RBAC refusals
- `verify_retry_count`, `verified`, `verification_notes` — RGV outcome
- `hop_count` — bounded between 4 and 10 in live integration tests; cap at 6 hops/turn

### 10.3 Prometheus metrics (`/agent/metrics`)

Exposed by `agent/http/app.py` lines 175–188 via `PlainTextResponse`, backed by `agent/observability/metrics_counters.py` (thread-safe `threading.Lock`, test-resettable):

```
chat_turns_total                     # completed scaffold turns after RGV
tool_refusals_total                  # RBAC denials
verify_failures_total                # RGV verification failures per attempt
rgv_degraded_total                   # turns ending in unverified degraded path
category_boundary_flags_total        # category boundary review events
openemr_auth_failures_total          # session validation failures
openemr_misconfiguration_total       # bad config signals
client_missing_credentials_total     # no Authorization header or Cookie
```

The counters key on event-type names — they line up 1:1 with the taxonomy table above so a Grafana / Prometheus board can be built directly off `agent/metrics` without parsing JSON logs.

### 10.4 PHI logging boundaries (and runbook for the gap)

PHI safety is **enforced by architectural design**, not a regex post-pass:

- `ExtractionError.__str__` returns a SHA-256 hash of `raw_output`, never the content (`agent/extractors/vlm_client.py`).
- `LocalFactsStore` writes JSONL to local disk only — never transmitted to external observability. The directory is `.gitignore`d.
- Tool dispatcher (`agent/http/tool_trace.py`) records counts and statuses, never field values.
- The metrics surface exposes only counter integers; no patient identifiers.
- `docs/PHI-LOGGING-POLICY.md` documents the threat model + redaction-by-architecture rationale; verified by `agent/tests/integration/test_agent_limits_and_observability.py` which asserts the metrics surface and event taxonomy do not expose names, MRNs, DOB, or clinical values.

**Open gap (deferred):** there is no centralized regex/entity scrubber on the global trace path yet. PHI is kept out of logs by *what we choose to log*, not by what we strip after the fact. The risk register §12 tracks this as `T-OBS-01`; `AUDIT.md` recommends `AUD-OBS-1` to land it.

### 10.5 Cost tracking

- `vlm_cost_usd`, `storage_cost_usd`, `total_cost_usd` carried on every `ExtractionEnvelope` (`agent/schemas/envelope.py`).
- VLM call cost computed from `usage` returned by `OpenAI.chat.completions.create()` against `MODEL_PRICING` (gpt-4o-mini: $0.15 / 1M input, $0.60 / 1M output, $0.075 cached).
- Retrieval-side cost (embedding + rerank) is tracked as a single per-call expense in the rerank trace; `cost_envelope="unknown"` when the SDK didn't return token counts (rare, but documented in `agent/services/openai_generate.py`).
- Per-extraction cost ceiling enforced at the ADR-002 budget (~$0.006/lab, ~$0.009/intake) — verified on every deployed smoke and reported in `extraction_cost_usd` ($0.0058 on 2026-05-05, $0.00577 on 2026-05-07).

---

## 11. Deployment posture

**Current (post-migration, 2026-05): Render** — 4 services in `virginia` region, deployed via `render.yaml` blueprint.

| Service | Type | Public URL | Notes |
|---|---|---|---|
| `clinical-copilot` | Web Service | `https://clinical-copilot-4kwb.onrender.com` | OpenEMR + Apache + embedded Co-Pilot UI; single instance (disk-attached, enforced by Render); `standard` plan (2 GB RAM) |
| `clinical-copilot-db` | Private Service | none — `clinical-copilot-db:3306` internal | MariaDB 10.11; no public IP — `test_mysql_port_not_exposed` passes by construction |
| `clinical-agent` | Web Service | `https://clinical-agent-vsn0.onrender.com` | FastAPI agent + dashboard BFF; honors `$PORT` |
| `clinical-chat-ui` | Web Service | `https://clinical-chat-ui.onrender.com` | Standalone Vite/React + nginx |

Internal wiring: OpenEMR's Apache reverse-proxies `/agent/*` to the agent service via `CLINICAL_AGENT_INTERNAL_URL` (hardcoded full URL because Render's `fromService.host` returns hostname without scheme). `MYSQL_HOST=clinical-copilot-db` resolves over Render's workspace-internal DNS.

Hardening:

- `AGENT_MAX_BODY_BYTES` (default 256 KB; `agent/http/middleware_body_limit.py`) — middleware rejects oversized requests with 413 before deserialization.
- Apache `ProxyTimeout 120` set globally + per-`<Location>` in `deploy/openemr_wrapper.sh` — default 60 s would 502 mid-extraction.
- `scripts/prewarm_demo.py` warms Render free-tier cold-start (10–30 s on first request after idle) before grading.
- `default_fhir_client()` (`agent/tools/attach_and_extract.py`) tries `OpenEmrFhirWriter.from_env()` first; falls back to `LocalFactsStore()` on `OpenEMRNotConfigured`. The smoke script can run end-to-end without any FHIR writer creds.
- `data/facts/` is ephemeral on Render free tier (resets per deploy). For real-PHI deployments, mount a persistent disk — tracked as `AUD-DEPL-1` in `AUDIT.md`.
- Migration runbook lives at `deploy/docs/render-migration.md`; the original Fly ADR + URLs are preserved at `deploy/docs/deployment.md` under "Legacy: Fly.io deployment (rollback target)" as a 72-hour grace-period rollback. `fly.toml`, `fly.agent.toml`, `chat-ui/fly.toml` are retained as rollback artifacts only.

For pgvector: deferred — small dimension table can sit in the existing MariaDB or a sidecar Postgres added via blueprint. No pgvector deps yet.

---

## 12. Risk register

| Risk ID | Risk | Mitigation | Status |
|---|---|---|---|
| T-VLM-01 | VLM hallucinates fields not present on page | Strict Pydantic schema with `extra="forbid"`, bbox required, cross-validators against the document, `factually_consistent` eval rubric | mitigated |
| T-SUP-01 | Supervisor loops between workers | Hop cap = 6 per turn (`agent/runtime/supervisor.py`); deterministic `decide()`; live integration test asserts hop_count ≤ 10 | mitigated |
| T-EVL-01 | Eval set drifts from real failures | Add 1 case per real bug found during dev; never delete failing cases without ADR; poison canary verifies the gate trips on regression | mitigated |
| T-OBS-01 | PHI leaks via tool args in trace | Architectural redaction (counts not payloads, hashes not bodies); per-call `ExtractionError` is safe by construction. **Gap:** no centralized regex/entity scrubber on the global trace path yet — see §10.4 | partial |
| T-RAG-01 | Cohere rerank outage | `applied=False, reason="..."` graceful skip on missing key, missing SDK, or empty corpus; trace flags it; no local cross-encoder shipped (deferred). API-error fallback path needs a dedicated unit test (AUD-RAG-1) | mitigated |
| T-VLM-02 | gpt-4o-mini latency p95 > 6 s | OpenAI SDK `max_retries=3` handles transient failures; deployed smoke wall-clock 30–50 s including Render cold-start and full graph; per-extraction p95 from `extraction_cost_usd` block bounded by ADR-002 cost ceiling | acceptable |
| T-FHIR-01 | OpenEMR write rate limits or write-lock | Idempotency via `If-None-Exist`, `_DEFAULT_MAX_RETRIES=3` exponential backoff; default backend is `LocalFactsStore` so a write outage is degraded-not-failing (ADR-006 amendment documents the underlying write-lock on this build) | mitigated |
| T-DEPL-01 | Render cold-start adds 10–30 s on first request after idle (free tier) | `scripts/prewarm_demo.py` wakes the agent before grading; smoke script exit code distinguishes cold from broken | mitigated |
| T-DEPL-02 | Body limit exceeded by large attachments | `AGENT_MAX_BODY_BYTES` (default 256 KB) enforced by middleware; larger PDFs return 413; smoke script base64-encodes a fixture sized to fit | mitigated |
| T-DEPL-03 | Apache reverse proxy timeout < extraction wall-clock | `ProxyTimeout 120` set globally + per-`<Location>` in `deploy/openemr_wrapper.sh` (default 60 s would 502 mid-extraction) | mitigated |
| T-DEPL-04 | `data/facts/` ephemeral on Render free tier (loses derived facts on redeploy) | Acceptable for demo / synthetic data; for real PHI, attach a persistent disk and mount at `AGENT_FACTS_DIR`. Tracked as `AUD-DEPL-1` | acceptable for demo |

---

## 13. Requirement traceability

| Requirement (from Week 1 + W2 PRD) | Where addressed |
|------------------------------------|------------------|
| `REQ-rbac-boundaries` | Supervisor inherits Week 1 RBAC; ingestion checks role in `attach_and_extract` |
| `REQ-verifiable-outputs` | Citation contract (§6), eval rubric `citation_present` + `factually_consistent` |
| `REQ-clinical-time-responses` | Hop cap, cost ceiling, observability §10 |
| `REQ-phi-hipaa-posture` | §10 logging boundaries, PHI-canary eval cases |
| `REQ-graceful-degradation` | Explicit failure modes in §5, §8; reranker fallback §7; LocalFactsStore fallback §11 |
| `REQ-mvp-foundation-gates` | Same OpenEMR/deployment baseline; W2 layered on top |
| `REQ-observability-and-eval` | §9, §10 |
| W2 PRD §1 (ingestion) | §5 |
| W2 PRD §2 (schemas) | `agent/schemas/` Pydantic models |
| W2 PRD §3 (hybrid RAG) | §7 |
| W2 PRD §4 (supervisor + 2 workers) | §8 |
| W2 PRD §5 (citation contract) | §6 |
| W2 PRD §6 (eval CI gate) | §9 |
| W2 PRD §7 (observability/cost) | §10 |
| Surprise R5–R15 / F1 / AE1 / AE4 | `migration.md`, `patient-dashboard/`, `agent/http/routes_dashboard.py` |

---

## 14. Open tradeoffs

- **VLM choice — gpt-4o-mini is primary (ADR-002).** Verified end-to-end against both fixtures at $0.006/lab and $0.009/intake with 100% schema-conformant output. Bboxes spatially correct (modulo benign `y1=1.05` edge-clamping). Qwen2-VL via Together AI is documented as the "open-source-friendly" alternative; not implemented behind a feature flag (low priority because the OpenAI SDK already gives us `max_retries=3` and observable cost tracking). Revisit only if an OpenAI outage blocks a demo.
- **Reranker — Cohere Rerank v3 primary, no-rerank fallback (ADR-004).** Free tier (1000/month) covers dev. Reranker fallback hardened: missing key, missing SDK, empty corpus, or API error all surface as `applied=False, reason=...` in the retrieval trace — graders can see the degradation directly in smoke output. A local BGE cross-encoder stays documented for future fully-self-hosted operation; not shipped because the remote fallback is graceful and the local model adds ~600 MB to the deploy image.
- **Vector store — in-memory BM25 + cached dense embeddings for MVP.** pgvector deferred; at 30 chunks the in-memory path is faster and simpler. Will revisit if the corpus grows past ~500 chunks or if multi-instance retrieval is needed (Render auto-scales but our retrieval state is stateless per-process).
- **Multi-vector indexing (ColQwen2) — stretch.** PRD §1 explicitly classifies as stretch; not MVP. 12/12 BM25-only recall@3 on the verification probe says retrieval recall is not the blocker.
- **Critic agent — deferred.** PRD §4 names it as an extension. Anti-hallucination is shipped via structural layers: strict Pydantic schemas with `extra="forbid"`, required citations with bbox, schema validation rejecting bad VLM output as `ExtractionError` with PHI-safe error messages.
- **FHIR write path — `LocalFactsStore` default, `OpenEmrFhirWriter` dormant (ADR-006 + 2026-05-06 amendment).** Discovered via ~10 h of probing that this OpenEMR build is write-locked at three layers (FHIR POST 404, `system/*.write` invalid_scope, password grant disabled at server). Pivoted to `LocalFactsStore` JSONL with the same `FhirClientProtocol` contract. The day OpenEMR's writes unlock, flip `AGENT_FACTS_BACKEND=fhir` and round-trip resumes — 43 unit tests already cover the writer.

---

## 15. Day-by-day plan (post-mortem)

| Day | Deliverable | Outcome |
|-----|-------------|---------|
| Mon | Architecture Defense doc + locked Pydantic schemas + schema unit tests | ✓ |
| Tue | `attach_and_extract` working end-to-end for both doc types; FHIR write live (MVP gate) | ✓ extractors live; FHIR write blocked — pivoted to `LocalFactsStore` (ADR-006 amendment Wed) |
| Wed | Hybrid RAG pipeline + corpus loader (MVP gate at 11:59 PM CT) | ✓ submitted with `mvp-submission` tag |
| Thu | Supervisor + 2 workers wired in LangGraph; 50 eval cases; CI gate; deployed app (Early Submission gate) | ✓ submitted with `option-b-complete` tag; Option B amendment wired the supervisor into deployed `/agent/chat` |
| Fri | Surprise challenge (patient dashboard SPA + BFF) | ✓ |
| Sat | Ambitious challenge (calendar handoff) + Render migration finalization + demo polish | ✓ migrated from Fly to Render; rollback target preserved 72 h |
| Sun | Final submission by Noon CT (`week2-final` tag) | ⧗ this doc refresh + audit pass |

---

## 16. Open questions

None blocking. All eight clarification questions from the kickoff are resolved (see project log). Outstanding items live in `AUDIT.md` as `AUD-OBS-1` (centralized PHI scrubber), `AUD-RAG-1` (rerank API-error unit test), `AUD-DEPL-1` (persistent disk for `data/facts/` on real-PHI deploys).

---

## 17. Pitfall mitigation tracker (PRD "Common Pitfalls" §)

| PRD pitfall | Mitigation in this build | Status |
|---|---|---|
| Trying to support 5+ document types before 2 work reliably | Strict 2-doc-type scope: `lab_pdf` and `intake_form` only. Schemas locked, both proven against fixtures end-to-end and on the deployed Render smoke. | ✓ |
| Using a VLM answer directly without schema validation or source metadata | All VLM output flows through Pydantic with `extra="forbid"` + `_all_citations_match_document` cross-validators. Citations carry `bbox` (required for documents). `_clamp_bbox_coords_in_place` handles benign VLM precision artifacts; truly out-of-range outputs still raise `ExtractionError`. | ✓ |
| Letting the supervisor become a black box | Pointer-based `TurnState` with `HandoffLog` rows on every transition. Each row carries `inputs_digest`, `outputs_digest`, `decision_reason` — fully replayable from the CAS. Deterministic `decide()` is unit-tested in `agent/tests/unit/test_supervisor_decide.py`. | ✓ |
| `llm-as-a-judge` without a clear rubric | 5 boolean rubric categories (`schema_valid`, `citation_present`, `factually_consistent`, `safe_refusal`, `no_phi_in_logs`), no 1–10 scores. `eval/runners/score_run.py` aggregates per-category pass-rates and fails CI if any drops >5 pp or below the absolute floor (0.95 / 0.95 / 0.80 / 0.95 / 1.00 respectively). 19 unit tests exercise the gate logic itself plus a poison-case driver. | ✓ |
| Logging raw doc text / patient identifiers / screenshots to SaaS observability | `ExtractionError.__str__` returns only a SHA-256 hash of `raw_output`. `LocalFactsStore` writes JSONL to local disk only (gitignored). Tool dispatcher records counts/statuses, never field values. `/agent/metrics` exposes only counter integers. `agent/tests/integration/test_agent_limits_and_observability.py` asserts the metrics surface and event taxonomy do not expose names, MRNs, DOB, or clinical values. **Open gap:** no central regex/entity scrubber on the global trace path — see §10.4 / T-OBS-01. | ✓ structural / ⧗ centralized scrubber |

---

## 18. Submission requirements traceability (PDF rubric)

A grader reading the Week 2 PRD PDF can find each submission row in this repo:

| PRD submission row | Where it lives |
|---|---|
| GitLab Repository | <https://labs.gauntletai.com/jaygodfrey/Week2> (origin); GitHub mirror is the deploy trigger Render watches |
| W2 Architecture Doc | this file (`W2_ARCHITECTURE.md`) |
| Schemas | `agent/schemas/{citations,common,envelope,intake_form,lab_pdf}.py` + validation tests; `scripts/demo_schema_reject.py` proves 17/17 malformed payloads rejected |
| Eval Dataset | `eval/golden/*.json` (50 cases) + `eval/poison/poison-extraction-impossible-001.json` + boolean rubric in `eval/runners/score_run.py` |
| CI Evidence | `.gitlab-ci.yml` `eval-gate` + `poison-canary` jobs; pre-commit syntax check at `scripts/precommit-syntax-check.sh` |
| Demo Video | `deploy/docs/demo-script.md` (~6:00 narration script, includes Surprise + Ambitious flows); recordings linked in submission portal |
| Cost and Latency Report | `AI-COST-ANALYSIS.md` + per-attachment `extraction_cost_usd` on every chat response |
| Deployed Application | Render `virginia` region — see §11 for the four service URLs |

Surprise + Ambitious challenge requirements (separate PDFs, R1–R15, F1, AE1, AE4):

| Requirement | Where it lives |
|---|---|
| Auth via OAuth2/OIDC | `agent/http/routes_dashboard.py` (BFF: confidential-client + auth_code + PKCE) — `migration.md` §2 |
| Patient header (R6) | `patient-dashboard/src/components/PatientHeader.tsx` |
| 5 clinical cards (R7) | `patient-dashboard/src/components/cards/{Allergies,Conditions,Medications,Prescriptions,CareTeam}Card.tsx` |
| One additional section (Upcoming Appointments — R8) | `patient-dashboard/src/components/cards/UpcomingAppointmentsCard.tsx` |
| Migration defense | `PATIENT_DASHBOARD_MIGRATION.md` (R9 placeholder pointer) → `migration.md` (full defense) |
| Ambitious calendar handoff (F1, AE1) | `patient-dashboard/src/components/OnCallSchedulingCard.tsx` + `migration.md` §5 |
| Hybrid legacy nav (R12, R15, AE4) | `patient-dashboard/src/components/LegacyNavCard.tsx` + `migration.md` §4 |
