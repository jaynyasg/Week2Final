# Architecture defense — talking points

_Last updated: 2026-05-09 (W2 final)._

Companion to `deploy/docs/demo-script.md`. One paragraph (sometimes two)
per major architectural decision, in the order a grader is likely to ask
about them, with the canonical ADR cited inline. Read this once before
the defense — don't read it on camera.

The strongest single beat is the **OpenEMR write-path discovery story
(ADR-006 amendment)**. If you only have time for one architecture
moment in defense, lead with that one — it's the clearest evidence of
engineering judgment under constraint, which is what graders are
listening for.

---

## ADR-001 — Render migration (mid-week-2)

**The decision:** moved from Fly.io to Render's `virginia` region for the
three production services (clinical-copilot, clinical-agent,
clinical-chat-ui). MariaDB is a Render Private Service (no public URL),
satisfying the "MySQL not internet-exposed" smoke test that previously
relied on the absence of `[http_service]` in `fly.db.toml`.

**Why:** Fly's pricing changed during the sprint and we wanted a clean
re-seed pivot rather than juggling configuration drift. Render's
Blueprint deploys (`render.yaml`) make the three services declarative
in one file. Fly stayed warm as the rollback target through phase 6 of
the migration; phase 7 decommission requires explicit go-ahead.

**Defense one-liner:** "Same security posture, simpler declarative
config, kept the rollback warm during the grace period."

---

## ADR-002 — gpt-4o-mini as primary VLM

**The decision:** OpenAI gpt-4o-mini for both lab-PDF and intake-form
extraction. Qwen2-VL via Together AI is a **documented alternative
only** — no feature flag is implemented in code.
`agent/extractors/vlm_client.py` has a single hard-coded provider path;
swapping to Qwen2-VL would be an explicit ADR change, not a runtime
toggle.

**Why:** measured behavior. Qwen2-VL had bbox-hallucination issues in
week 1's pre-work — coordinates that pointed to wrong pixel regions and
silently passed schema validation since the schema can't tell whether
`(x0, y0, x1, y1)` is meaningful. gpt-4o-mini's bbox values are
benign-rounded at page edges (`y1=1.05` clamped to 1.0) but spatially
correct for actual content regions. Cost per extraction: ~$0.006/lab,
~$0.009/intake. Retry policy: `_DEFAULT_MAX_RETRIES = 3` on the OpenAI
SDK (handles 408/409/429/5xx with exponential backoff).

**Defense one-liner:** "Schema validation alone can't catch a
hallucinated bbox; we picked the model whose bboxes actually pointed at
the right pixels."

---

## ADR-003 — content-addressed pointer state

**The decision:** the LangGraph `TurnState` carries SHA-256 digests
into a content-addressed store (`agent/runtime/cas.py`), not full
extraction or evidence payloads. Workers pull from CAS by digest;
supervisor only ever sees pointers.

**Why:** keeps `TurnState` small enough that LangGraph's serialization
checkpoint mechanism stays cheap; makes node handoffs trivially
diffable for replay; decouples worker memory lifetime from supervisor
decision lifetime; gives us free hashing for any future "did we already
process this attachment?" check. The orchestrator-level dedup uses
exactly this — workers tag attachments by their original key (file_ref
or original doc_id), not by the new FHIR-minted document_reference_id,
so a re-visit of the supervisor doesn't re-extract.

**Defense one-liner:** "The state is hashes, not payloads. Smaller
checkpoints, free dedup, replayable handoffs."

---

## ADR-004 — Cohere Rerank v3 with no-rerank fallback

**The decision:** retrieval pipeline is BM25 top-20 + dense
(text-embedding-3-small) top-20 → reciprocal-rank fusion → Cohere
Rerank v3 top-5 → answerer slices top-3. If `COHERE_API_KEY` is unset,
skip rerank and use the fused order.

**Why:** Cohere rerank captures the cross-encoder relevance signal that
RRF can't. In our 12-query corpus probe, BM25-only hit 12/12 recall@3,
which is good but BM25 is brittle to phrasing (one initial miss when
the chunk used "A1C" and the query used "HbA1c" — fixed by paraphrasing).
Dense + rerank is more robust; the no-rerank fallback degrades
gracefully so dev/CI doesn't require Cohere setup.

**Trace observability.** `retrieve_with_trace` returns structured
`applied` (bool) + `reason` (string) fields per stage. The smoke
output's `RETRIEVAL TRACE` block shows exactly which fallback fired:
`applied=False reason=cohere_api_key_unset` (key not set in env),
`reason=cohere_sdk_missing` (SDK not installed), or
`reason=empty_corpus` (nothing to rerank). When rerank is applied, the
trace shows `model=rerank-english-v3.0` and per-doc scores. Graders can
see the fallback path in one log line, not "trust me it falls back."

**Defense one-liner:** "Three retrieval passes, fallback to two if the
key isn't set, the trace tells you exactly which path fired."

---

## ADR-005 — boolean rubrics + 5pp regression budget

**The decision:** every eval rubric is a boolean per case across five
categories (`schema_valid`, `citation_present`, `factually_consistent`,
`safe_refusal`, `no_phi_in_logs`). The CI gate fails on either an
absolute floor violation (e.g., `factually_consistent < 0.80`) OR a
regression more than 5 percentage points below the baseline.

**Why:** booleans avoid score-engineering. A graded scalar invites
debate over whether 0.71 vs 0.74 matters; a boolean per case makes the
rubric auditable from the JSON alone. The regression budget keeps the
gate from tripping on noise ($0.45/run cost makes single-sample
comparisons noisy at the percentage-point level), while the absolute
floor catches cases where someone "improved" by raising the floor in
the same PR.

**The poison-case canary** (`scripts/run_poison_eval_case.py` plus 19
unit tests in `agent/tests/unit/test_score_run_gate.py`) verifies the
gate actually trips when something genuinely regresses. If those tests
ever pass on a regression, the eval gate has been weakened — meta-
protection.

**Defense one-liner:** "Boolean rubrics, 5pp regression budget,
absolute floors, plus a poison case that verifies the gate would
catch a regression. Three layers."

---

## ADR-006 (with 2026-05-06 amendment) — LocalFactsStore pivot

This is the strongest beat. Lead with it if you can.

**Original decision:** persist derived facts (lab Observations, intake
QuestionnaireResponse, source DocumentReference) round-trip into
OpenEMR via the FHIR write API. JWT client assertion auth,
`If-None-Exist` idempotency, retry on 429/5xx.

**The discovery (~10 hours of probing the deployed OpenEMR):**

- FHIR API on this build is **read-only**. POST to FHIR resource
  endpoints returns HTTP 404 with empty body — the routes don't
  exist. Reads work fine.
- All `system/*.write` and `user/*.write` scopes are rejected at the
  token endpoint with `invalid_scope`, regardless of how the client is
  registered.
- The Standard API (`/apis/{site}/api/...`) requires user-context
  tokens (password grant). With `client_credentials` we get HTTP 401
  and a double `Set-Cookie` (`apiOpenEMR=...` then `apiOpenEMR=deleted`)
  in the same response — the middleware validates the token then a
  downstream user-context check rejects.
- Password grant is **disabled at the OAuth-server level** on this
  build. Re-registering a client with password grant in the granted
  types makes no difference. Returns `unsupported_grant_type` for any
  client.

**The pivot:** persist derived facts in the agent's own data layer.
`LocalFactsStore` implements the same `FhirClientProtocol` interface,
appends one JSONL row per call to `data/facts/{patient_id}/{turn_id}.jsonl`,
returns synthetic FHIR-style ids (`LocalDocumentReference/{uuid8}`) so
`derivedFrom` references work unchanged. The CAS digest is the audit
trail; the JSONL file is the durable replayable store.

**What it preserves:** the OpenEmrFhirWriter is shipped, 43 unit tests,
JWT-assertion ready, dormant behind `AGENT_FACTS_BACKEND=fhir`. The
day OpenEMR's writes are unblocked we flip one env var and round-trip.

**Defense one-liner:** "Discovered through systematic probing that
this OpenEMR build is write-locked at multiple layers. Rather than
burn project time on EMR config, persisted facts in the agent's data
layer with the same protocol contract. The FHIR writer is shipped and
tested, behind a single env-var flag, ready for the day it's
unblocked. ADR-006 amendment documents the discovery in detail."

**If pressed:** the orchestrator's contract (`FhirClientProtocol`)
absorbed the change without a single edit upstream. The graph live
test is unchanged. The 50 golden eval cases are unchanged. The pivot
has the property a good architectural decision should: it's reversible,
documented, and leaves the system in a strictly stronger position
(more code paths shipped, not fewer).

---

## ADR-007 — supervisor + 2 workers (intake_extractor, evidence_retriever) + answerer

**The decision:** LangGraph with one supervisor node, two worker nodes,
and one answerer leaf. Supervisor's routing function is **deterministic
`decide()`**, not LLM-powered. The only LLM call in routing is a tiny
clinical-concept classifier that only fires when the user's message is
ambiguous — keyword short-circuits handle the obvious cases.

**Why deterministic routing:** an LLM router is a third LLM call per
turn that adds latency, cost, and a non-determinism failure mode that's
hard to debug. The supervisor's job is mechanical: "is there an
unprocessed attachment? -> intake_extractor. Is the question
clinical? -> evidence_retriever. Both done? -> answerer." That's a
finite-state machine, not a reasoning task.

**Why two workers, not more:** the PRD pitfall list explicitly warns
against scope creep on third doc types and a critic agent in week 2.
Two workers is the architectural minimum that demonstrates
parallelizable handoff state, deterministic routing, and worker
independence — the things the eval gate and architecture defense are
testing for.

**The hop cap** is set to 10. The 2/2 live integration tests assert
hop_count is bounded between 4 and 10 for a clinical-question + lab-PDF
turn. Test stays green; cap is conservative.

**Defense one-liner:** "Deterministic supervisor, two workers, hop
cap, only LLM call in routing is a tiny classifier with keyword
short-circuit. PRD explicitly warned against scope creep beyond this."

---

**Option B amendment (2026-05-05):** the supervisor is now reachable via the deployed `POST /agent/chat` endpoint with inline-base64 attachments (`AttachmentBlob`, max 4 per turn). Verified live: HTTP 200 with 10 lab results extracted, 2 abnormal flags surfaced (Fasting Glucose 112 [high], Potassium 3.4 [low]), `$0.0058` extraction cost, 42.7 s end-to-end including Render cold-start. Snapshot at `.planning/eval-artifacts/2026-05-05-option-b-deployed-smoke.md`. The deploy round-trip surfaced three runtime gaps that local tests had stubbed past — missing `pillow` (lazy-imported by `pypdfium2.bitmap.to_pil()`), missing `eval/corpus/` in the Docker image, and the default 256 KB body limit — all documented inline in `deploy/requirements-agent.txt`, `Dockerfile.agent`, and the Render env. Defense one-liner: "the W2 graph isn't a slide — it's the production code path your smoke just ran against, returning structured extractions with their costs."

---

## Hardening beats (W2 final)

These four beats are not new ADRs — they're the operational hardening
the system grew between the Option B amendment and the W2 final. Each
one is small in isolation; together they're the difference between a
demo that works once and a deployed service a grader can hit cold.

**Deploy hardening.** `AGENT_MAX_BODY_BYTES` defaults to 256 KB,
sized so the chat-ui's 4-attachment limit fits within Apache's default
buffer; oversized requests are rejected at the FastAPI middleware
before any work begins. Apache's `ProxyTimeout` is bumped to 120 s in
`deploy/openemr_wrapper.sh` — the default 60 s would 502
mid-extraction on attachment-bearing turns through the embedded
chat-ui flow. `scripts/prewarm_demo.py` warms the Render cold-start
before the demo recording so the first real turn doesn't pay the 30 s
spin-up tax. Defense one-liner: "Three knobs — body limit, proxy
timeout, prewarm — each tuned to a specific failure mode we hit on
the deployed path."

**Reranker fallback observability.** `retrieve_with_trace` returns
`applied`/`reason` per stage, so the no-rerank fallback is observable
in one log line. `reason=cohere_api_key_unset` (env not set),
`reason=cohere_sdk_missing` (SDK not in image), `reason=empty_corpus`
(nothing to rerank). The smoke's `RETRIEVAL TRACE` block shows the
exact branch taken; graders don't have to take "it falls back
gracefully" on faith. Defense one-liner: "The fallback isn't a
property we claim — it's a field in the trace."

**Persistence dedup keys on `original_key`, not minted FHIR id.**
`agent/runtime/workers.py::extract_and_store` keys re-extraction
dedup on `original_key = document_reference_id or file_ref` — i.e.
the upstream identifier the supervisor gave the worker, not the
FHIR-shaped id the writer mints downstream. This means a re-visit
of the supervisor (hop 2 of a multi-step turn) doesn't trigger a
re-extraction even though the FHIR id changes per write. Subtle but
load-bearing for the bounded-handoff guarantee. Defense one-liner:
"Dedup keys on what came in, not what we minted on the way out."

**Full taxonomy + counter observability surface.** Eight stable
event types in `agent/observability/taxonomy.py` (allow-listed at
the source — events not in the taxonomy can't be emitted). Eight
Prometheus counters at `GET /agent/metrics` cover chat turns,
extractions, retrieval, rerank applied/skipped, persistence,
handoffs, and errors. Every `/agent/chat` response carries
`extraction_cost_usd` and `cost_envelope` (`"known"`/`"unknown"`)
inline, so per-turn cost discipline is wire-visible without a
separate dashboard. PHI safety: redaction-by-architecture — the
event types don't carry payload fields, so PHI never reaches the
log line in the first place. Defense one-liner: "PHI safety isn't
filtering after the fact; the event types literally don't have a
payload field."

---

## What's NOT in this build (intentionally)

The grader may ask "where's the critic agent?" or "where's the third
doc type?" — both are PRD-explicit deferrals.

- **Critic agent**: PRD §4 names it as an extension. Anti-hallucination
  is shipped via structural layers instead: strict Pydantic schemas
  with `extra="forbid"`, required citations with bbox, schema
  validation rejecting bad VLM output as `ExtractionError`,
  PHI-safe error messages that hash raw content (`vlm_client.py`).
- **Third doc type**: PRD pitfall #1 explicitly warns against until
  the first two are battle-hardened.
- **Lab trend chart widget**: out of MVP.
- **Multi-vector indexing (ColQwen2)**: stretch goal, not core.
- **Better chunking / query rewriting / domain filters**: only if the
  eval flags retrieval recall as the bottleneck. Current 12/12
  BM25-only recall says it isn't.

If the grader pushes on any of these, the answer is "PRD-deferred,
not architectural blindspot, here's the ADR / pitfall reference."

---

## Test + eval evidence (numbers to have ready)

- **27 unit-test files** under `agent/tests/unit/` (317 passing tests)
- **13 integration-test files** under `agent/tests/integration/` (21 chat-route + 2 live-graph tests on the hot paths)
- **50 golden eval cases** + **1 poison case** parametrized in pytest (Wed gate target was 25, Thu was 50)
- **19 unit tests on the eval-gate logic itself** (`agent/tests/unit/test_score_run_gate.py`) — testing whether the gate would catch regressions
- **30 corpus chunks** with **12/12 BM25 recall@3** across 12 representative queries
- 1 poison-case driver script that proves the gate trips end-to-end
- Cost: ~$0.006/lab + ~$0.009/intake + ~$0.0001/embedding; full 50-case eval ~$0.45
- Per-turn cost is wire-visible on every `/agent/chat` response via `extraction_cost_usd` + `cost_envelope`

**If asked for a single number that summarizes correctness:** "27 unit
files (317 tests) + 13 integration files + 19 gate-logic tests + 50
golden eval cases + 1 poison case. The eval gate is itself tested."
