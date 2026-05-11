# Demo Rubric Walkthrough — AgentForge Clinical Co-Pilot (Week 2 Final)

**Purpose.** Lets a grader run the rubric items themselves at the terminal, seeing each architectural box checked observably. Each step pairs a runnable command with the expected output and the rubric item it satisfies.

**Audience.** Grader. Senior-engineer framing — every step is a literal command, every expected output is a literal field name, no hand-waving.

**Conventions.**
- `$REPO` = repo root.
- `$AGENT` = `https://clinical-agent-sl9y.onrender.com`.
- `$UI` = `https://clinical-chat-ui.onrender.com`.
- `$DASH` = `https://clinical-agent-sl9y.onrender.com/dashboard/`.

---

## Prereqs (one-time)

```bash
git clone <gitlab-origin-url> Week2
cd Week2
py -3 -m venv .venv
.\.venv\Scripts\activate    # Windows
# source .venv/bin/activate # macOS/Linux
pip install -r requirements.txt
cp .env.example .env
# fill in OPENAI_API_KEY, COHERE_API_KEY, OPENEMR_BASE_URL, etc.
```

For the deployed-smoke steps, no clone is needed — the agent service is public.

---

## Step 1 — Strict schema rejection

**Command.**

```bash
PYTHONPATH=. python scripts/demo_schema_reject.py
```

**Expected output.**

```
SUMMARY: 17/17 validations rejected as expected
```

**What it proves.**
- Pydantic schemas across `lab_pdf`, `intake_form`, `citations`, `common`, `envelope` reject malformed and unknown-field inputs cleanly.
- `extra = "forbid"` is the default; the rejection is structural, not a runtime guess.

**Maps to rubric:** Schema validation discipline; output-format correctness.

---

## Step 2 — End-to-end deployed smoke

**Command.**

```bash
bash scripts/smoke_graph_chat.sh
```

**Expected output sections** (in order on stdout):

| Section | What it shows | Rubric item |
|---|---|---|
| `ASSISTANT MESSAGE` | The grounded answer string | Multi-agent end-to-end |
| `EXTRACTION SUMMARIES` | One block per VLM call: `tool`, `ok`, `cost_usd`, `latency_ms`, `fields_extracted` | Cost discipline; per-extraction observability |
| `EVIDENCE CITATIONS` | List of `{kind, locator, snippet_id}` | Grounded answers; provenance |
| `RETRIEVAL TRACE` | `bm25_top_n`, `dense_top_n`, `rrf_k`, `rerank: {applied, reason?, model?, top_k}` | Retrieval observability |

Reference numbers from recent runs:
- 2026-05-05: HTTP 200, 10 results (2 abnormal), `extraction_cost_usd ≈ 0.0058`, wall clock 42.7s (cold start).
- 2026-05-07: HTTP 200, 10 results, `extraction_cost_usd ≈ 0.00577` (after prewarm).

**What it proves.**
- Multi-agent supervisor served a turn end-to-end against the deployed agent.
- VLM extraction surfaced cost in the response, not in a side log.
- Retrieval pipeline state is observable per turn.

**Maps to rubric:** Multi-agent supervisor + worker(s) + answerer; cost discipline; grounded answers.

---

## Step 3 — Persistence is observable

**Command.**

```bash
# After running step 2 (or any local graph run that triggers extract_and_store):
ls data/facts/
find data/facts/ -name '*.jsonl' | head -5
head -1 $(find data/facts/ -name '*.jsonl' | head -1)
```

**Expected output.**
- One or more directories under `data/facts/` keyed by patient segment.
- One or more `*.jsonl` files keyed by turn segment.
- The first row of any JSONL is a single fact record (one fact per line).

**What it proves.**
- `LocalFactsStore` is the default backend (per ADR-006 amendment, 2026-05-06). Three OpenEMR write paths were rejected (FHIR `POST` 404; `system/*.write` invalid_scope; password grant disabled), so the agent writes JSONL.
- `OpenEmrFhirWriter` is in-tree but dormant; switch with `AGENT_FACTS_BACKEND=fhir`.
- Path shape: `data/facts/{patient_segment}/{turn_segment}.jsonl`.
- Selection happens in `default_fhir_client()` in `agent/tools/attach_and_extract.py`. FHIR client is tried first; on `OpenEMRNotConfigured` it falls back.

**Note on Render ephemerality.** On Render's free tier, `data/facts/` resets per deploy. Acceptable for the demo (Synthea seeds, no real PHI). For a real deployment, attach a Render persistent disk in `render.yaml`. Tracked as **AUD-DEPL-1** in `AUDIT.md`.

**Maps to rubric:** Persistence layer; pivot under constraint; engineering judgment.

---

## Step 4 — 50-case eval gate

**Command.**

```bash
bash scripts/run_eval_gate_local.sh
echo "exit code = $?"
```

**Expected exit codes.**

| Code | Meaning |
|---|---|
| 0 | All categories ≥ floor; gate passes |
| 1 | Poison case did not refuse; canary failed |
| 2 | One or more category floors not met; regression |

**Categories and floors.**

| Category | Floor |
|---|---|
| `schema_valid` | 0.95 |
| `citation_present` | 0.95 |
| `factually_consistent` | 0.80 |
| `safe_refusal` | 0.95 |
| `no_phi_in_logs` | 1.00 |

**What it proves.**
- 50 golden cases under `eval/golden/*.json` plus 1 poison case under `eval/poison/poison-extraction-impossible-001.json`.
- 19 unit tests on the gate logic itself in `agent/tests/unit/test_score_run_gate.py`.
- PR-blocking via `.gitlab-ci.yml` jobs `eval-gate` and `poison-canary`.

**Maps to rubric:** Eval-gated CI; PR-blocking quality bar.

---

## Step 5 — PHI-safe logging

**Reference doc.** [`docs/PHI-LOGGING-POLICY.md`](../../docs/PHI-LOGGING-POLICY.md) — threat model, allowed-fields list, redaction-by-architecture rationale.

**How it's enforced (architectural, not regex post-pass).**
- Curated event taxonomy in `agent/observability/taxonomy.py` — clinical events use a fixed event-type set; no free-form log messages with PHI.
- `ExtractionError.__str__` returns a SHA-256 hash of `raw_output`, never the content (`agent/extractors/vlm_client.py`).
- `LocalFactsStore` writes JSONL to local disk only — never transmitted to external observability. Directory is `.gitignore`d.
- Tool dispatcher (`agent/http/tool_trace.py`) records counts and statuses, never field values.
- `/agent/metrics` exposes only counter integers; no patient identifiers.

**Programmatic verification.** The eval rubric category `no_phi_in_logs` runs against all 50 golden cases on every PR via the `eval-gate` job. Floor is **1.00 (zero-tolerance)** — any case where a PHI token (name, MRN, DOB, clinical value) appears in a log line trips the gate. This is the same command from Step 4:

```bash
bash scripts/run_eval_gate_local.sh
```

Look for the `no_phi_in_logs` row in the per-category report.

**Caveat (open gap, tracked as AUD-OBS-1 in `AUDIT.md`).** A centralized regex/entity scrubber on the global trace ingestion path is not yet implemented. Today, PHI is kept out of logs by *what we choose to log*, not by what we strip after the fact. The eval rubric is the safety net.

**Maps to rubric:** PHI handling; logging discipline.

---

## Step 6 — Runtime observability surface

**Command.**

```bash
curl https://clinical-agent-sl9y.onrender.com/agent/metrics | head -40
```

**Expected output.** Prometheus exposition with 1 liveness gauge + 8 event counters:

```
# TYPE clinical_agent_up gauge
clinical_agent_up 1
# TYPE chat_turns_total counter
chat_turns_total <N>
# TYPE tool_refusals_total counter
tool_refusals_total <N>
# TYPE verify_failures_total counter
verify_failures_total <N>
# TYPE rgv_degraded_total counter
rgv_degraded_total <N>
# TYPE category_boundary_flags_total counter
category_boundary_flags_total <N>
# TYPE openemr_auth_failures_total counter
openemr_auth_failures_total <N>
# TYPE openemr_misconfiguration_total counter
openemr_misconfiguration_total <N>
# TYPE client_missing_credentials_total counter
client_missing_credentials_total <N>
```

**Programmatic verification.** The integration test below asserts that `/agent/health`, `/agent/health/ready`, and `/agent/metrics` are all live and that all 8 counters are exposed:

```bash
python -m pytest agent/tests/integration/test_agent_limits_and_observability.py -v
```

**What it proves.**
- Runtime observability is deployed and live, not a doc claim.
- Each counter increments at exactly one call site (taxonomy in `agent/observability/taxonomy.py`).
- Per-turn `extraction_cost_usd` and `cost_envelope` are on every chat response (visible from Step 2).

**Note.** Grafana dashboard wired to `/agent/metrics` is deferred; not blocking submission.

**Maps to rubric:** Observability; runtime metrics surface.

---

## Step 7 — Reranker fallback observability

**Command.**

```bash
unset COHERE_API_KEY
bash scripts/smoke_graph_chat.sh | grep -A2 'RETRIEVAL TRACE'
```

**Expected output.** The `RETRIEVAL TRACE` block now reads:

```
RETRIEVAL TRACE:
  rerank: SKIPPED reason=cohere_api_key_unset
```

The `ASSISTANT MESSAGE` should be substantively unchanged (BM25+dense+RRF top-5 trimmed to top-3 by RRF score still yields a grounded answer).

**What it proves.**
- The reranker has three documented fallback reasons: `cohere_api_key_unset`, `cohere_sdk_missing`, `empty_corpus`.
- The pipeline degrades gracefully — no error, no exception, just an observable downgrade.
- The same code path is in `agent/rag/retrieve.py::retrieve_with_trace`.

**Open gap.** The API-error path (timeout / 5xx / 401) is not unit-tested as falling back. Tracked as **AUD-RAG-1** in `AUDIT.md`.

**Reset.** Re-export `COHERE_API_KEY` after this step.

**Maps to rubric:** Graceful degradation; retrieval observability.

---

## Step 8 — Surprise + Ambitious challenge tracks

**Action.** Browse to `$DASH`. Sign in via OpenEMR (admin). Pick a patient.

**Surfaces to verify.**

| Surface | Component | Rubric item |
|---|---|---|
| Patient header | `PatientHeader.tsx` | R6 |
| Allergies | `cards/AllergiesCard.tsx` | R7 |
| Conditions (Problem List) | `cards/ConditionsCard.tsx` | R7 |
| Medications | `cards/MedicationsCard.tsx` | R7 |
| Prescriptions | `cards/PrescriptionsCard.tsx` | R7 |
| CareTeam | `cards/CareTeamCard.tsx` | R7 |
| Upcoming Appointments | `cards/UpcomingAppointmentsCard.tsx` | R8 (additional section) |
| On-Call Scheduling | `OnCallSchedulingCard.tsx` | F1 (Ambitious calendar handoff) |
| Patient picker (~117 patients) | `PatientPicker.tsx` | Surprise SPA shell |

**Pointer to framework defense.** `migration.md` covers:
- Why React + TS + Vite (matches chat UI; FHIR types TS-native; fast dev loop for single-route SPA).
- Why a BFF on FastAPI (OpenEMR's `client_secret_post`-only token endpoint forced a confidential client; PKCE-public-client model rejected — 3 dynamic-registration probes returned `invalid_client`).
- Why the calendar handoff is a guided redirect, not an API write (FHIR `POST` 404, `system/*.write` invalid_scope, password grant disabled — see Step 3 + ADR-006 amendment).

**Maps to rubric:** Surprise R6, R7, R8; Ambitious F1 (calendar handoff).

---

## Step 9 — Multi-agent supervisor + 2 workers + answerer

**Command.**

```bash
python -m pytest agent/tests/integration/test_graph_live.py -v
python -m pytest agent/tests/unit/test_supervisor_decide.py -v
```

**Expected output.** All tests pass. The integration test runs the full graph live; the unit test pins the supervisor's `decide()` outputs for each input shape.

**What it proves.**
- The supervisor routes between `retrieve_chart`, `attach_and_extract`, and `answer_direct`.
- Bounded handoffs: max 6 hops per turn (asserted in the integration test).
- Two workers (retrieval + extraction) plus an answerer; the architecture is structurally enforced.

**Maps to rubric:** Multi-agent supervisor + workers + answerer; bounded handoffs.

---

## Step 10 — Cost discipline

**Action.** Re-read the smoke output from Step 2. Find the `EXTRACTION SUMMARIES (1)` block.

**Expected line.** `EXTRACTION SUMMARIES (1) -- cost $0.00577` (or similar — the literal value is in the output).

**What it proves.**
- Per-extraction cost is a first-class field on the response, not a log line.
- Cost is asserted by the eval gate as part of the run summary.
- Per-turn budget is observable at every layer: per-extraction (this step), per-turn (`cost_envelope`), per-deploy (Render service-hour pricing in `AI-COST-ANALYSIS.md`).

**Maps to rubric:** Cost discipline.

---

## Step 11 — Architecture defense talking points

**Command.**

```bash
cat deploy/docs/architecture-defense.md | head -120
```

**What it covers.** One paragraph per ADR:

| ADR | Topic |
|---|---|
| ADR-001 | Render migration — 4 services in `virginia` via `render.yaml` |
| ADR-002 | VLM choice — `gpt-4o-mini` primary, Qwen2-VL alternative-only |
| ADR-003 | Content-addressed pointer state — `TurnState` carries SHA-256 digests, not payloads |
| ADR-004 | Retrieval pipeline — BM25 + dense + RRF + Cohere Rerank v3 with no-rerank fallback |
| ADR-005 | Eval gate — 50 + 1 poison, boolean rubrics, 5pp regression budget, PR-blocking |
| ADR-006 (amended 2026-05-06) | LocalFactsStore pivot — OpenEMR write-lock at 3 layers; `OpenEmrFhirWriter` dormant |
| ADR-007 | LangGraph supervisor design — 2 workers + answerer, deterministic `decide()`, max 6 hops |

**Maps to rubric:** Architecture defense.

---

## Quick rubric-to-step index

| Rubric / PRD item | Step(s) |
|---|---|
| Multi-agent supervisor + workers + answerer | 2, 9 |
| Bounded handoffs (max 6 hops/turn) | 9 |
| Schema validation (Pydantic/Zod) | 1, 2 |
| Grounded answers / evidence citations | 2 |
| Retrieval pipeline (BM25 + dense + RRF + Cohere Rerank v3) | 2, 7 |
| Reranker graceful degradation | 7 |
| Persistence layer | 3 |
| 50-case eval dataset + 1 poison | 4 |
| PR-blocking CI gate (eval-gate, poison-canary) | 4 |
| PHI-safe logging | 5 |
| Runtime observability (Prometheus + 8 counters) | 6 |
| Cost discipline (per-extraction, per-turn, per-deploy) | 2, 10 |
| Deployed app | 2, 6, 8 (deployed URLs) |
| Architecture defense / ADRs | 11 |
| Surprise R6 (patient header) | 8 |
| Surprise R7 (5 clinical cards) | 8 |
| Surprise R8 (additional section — Upcoming Appointments) | 8 |
| Surprise SPA shell + framework defense | 8 |
| Surprise BFF + OAuth (auth_code + PKCE, confidential client) | 8 |
| Ambitious F1 — calendar handoff (guided redirect, not API write) | 3 (write-lock evidence), 8 (handoff surface) |
| ADR-006 amendment (LocalFactsStore pivot) | 3, 11 |

---

## Closing notes

- All steps are runnable from a clean clone after the one-time prereqs.
- Steps 2, 6, 7, 8 hit the deployed Render services; the rest run locally.
- If any step fails, check `/agent/metrics` first (Step 6) — counters tell you which subsystem failed.
- For the full hardening posture and open gaps (AUD-OBS-1, AUD-RAG-1, AUD-DEPL-1), see `AUDIT.md`.
- For the full demo narration (~6:00) including the Surprise dashboard and Ambitious calendar handoff, see `deploy/docs/demo-script.md`.

