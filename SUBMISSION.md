# Submission — AgentForge Clinical Co-Pilot (Week 2)

> **For the grader.** Top-level index of the submission. Every claim
> below resolves to a specific file path in this repo or a runnable
> command. If anything looks unsupported, follow the link — the
> evidence lives in the code, the ADRs, or the eval artifacts, not in
> this document.

**Author:** Jay Godfrey
**Sprint:** Gauntlet AI Week 2 (one-week sprint, days 1-7)
**Repository (canonical):** <https://labs.gauntletai.com/jaygodfrey/Week2>
**Submission tags:** `mvp-submission` (Wed), `option-b-complete` (Thu prep), `week2-final` (Sun)

---

## 90-second verification

The deployed system answers a real clinical question against an attached
lab PDF, with structured extractions and guideline citations, in one
shell command:

```bash
git clone https://labs.gauntletai.com/jaygodfrey/Week2.git
cd Week2
bash scripts/smoke_graph_chat.sh
```

**Expected:** `HTTP 200`, an assistant message naming abnormal labs by
name with reference ranges, an `EXTRACTION SUMMARIES (1)` block with
counts and cost, and an `EVIDENCE CITATIONS` block with retrieved
guideline chunks. Total wall time ~30-50 s including Render cold-start.

A captured run is at
[`.planning/eval-artifacts/2026-05-05-option-b-deployed-smoke.md`](.planning/eval-artifacts/2026-05-05-option-b-deployed-smoke.md).

For the **backward-compat baseline** (no attachments, Week-1 RGV path):

```bash
bash scripts/smoke_graph_chat.sh --no-attach
```

---

## What's deployed (Render, virginia region)

| Service | URL | What it does |
|---|---|---|
| OpenEMR + embedded chat-ui | `https://clinical-copilot-4kwb.onrender.com` | OpenEMR site + chat-ui at `/interface/copilot/` + Apache reverse-proxy `/agent/*` to the agent |
| FastAPI agent | `https://clinical-agent-sl9y.onrender.com` | The supervisor + workers + answerer; `POST /agent/chat`, `GET /agent/health`, `GET /agent/metrics` |
| Standalone chat-ui | `https://clinical-chat-ui.onrender.com` | React SPA pointing directly at the agent (Tab 2 in the demo script) |
| MariaDB | (private, no public URL) | OpenEMR's database; satisfies "MySQL not internet-exposed" |

Blueprint config: [`render.yaml`](render.yaml). Migration narrative:
[`deploy/docs/render-migration.md`](deploy/docs/render-migration.md).

---

## Scope split — what's MVP, what's Thursday, what's Sunday

| Gate | Promise (from PRD) | What this submission demonstrates | Demo |
|---|---|---|---|
| **Wed MVP** | Lab PDF + intake form ingestion + first evidence retrieval | All three working end-to-end, terminal smoke against the deployed agent | [`deploy/docs/demo-script-mvp.md`](deploy/docs/demo-script-mvp.md) (~3:50) |
| **Thu Early** | Multi-agent supervisor + 50-case eval + grounded answerer | Full LangGraph supervisor wired into the deployed `/agent/chat`, with 50 golden cases under a CI gate and a poison-case canary | [`deploy/docs/demo-script.md`](deploy/docs/demo-script.md) (~4:45) |
| **Sun Final** | Polish + defense | Likely a polish pass on the Thursday script + responses to feedback. | TBD |

Both demo scripts use the deployed system (`scripts/smoke_graph_chat.sh`),
not local code. Honest framing: "this is the deployed agent answering."

---

## PRD requirements traceability

Where each W2 PRD requirement is satisfied:

| PRD requirement | Implementation | Tests / evidence |
|---|---|---|
| Lab PDF ingestion (extract test name, value, unit, reference range, abnormal flag, citation) | [`agent/extractors/lab_pdf.py`](agent/extractors/lab_pdf.py), [`agent/schemas/lab_pdf.py`](agent/schemas/lab_pdf.py) | [`agent/tests/integration/test_extractors_live.py`](agent/tests/integration/test_extractors_live.py); fixtures under `agent/tests/fixtures/sample_lab_*.pdf` |
| Intake form ingestion (demographics, chief concern, meds, allergies, family hx) | [`agent/extractors/intake_form.py`](agent/extractors/intake_form.py), [`agent/schemas/intake_form.py`](agent/schemas/intake_form.py) | same as above; fixtures under `agent/tests/fixtures/sample_intake_*.pdf` |
| RAG over clinical guidelines (BM25 + dense + Cohere rerank w/ no-rerank fallback) | [`agent/rag/corpus.py`](agent/rag/corpus.py), [`agent/rag/embed.py`](agent/rag/embed.py), [`agent/rag/retrieve.py`](agent/rag/retrieve.py) | 30 chunks at `eval/corpus/`; [`scripts/verify_corpus_retrieval.py`](scripts/verify_corpus_retrieval.py) shows 12/12 BM25 recall@3 |
| Multi-agent supervisor + 2 workers + answerer | [`agent/runtime/graph.py`](agent/runtime/graph.py), [`agent/runtime/supervisor.py`](agent/runtime/supervisor.py), [`agent/runtime/workers.py`](agent/runtime/workers.py) | [`agent/tests/integration/test_graph_live.py`](agent/tests/integration/test_graph_live.py); deterministic `decide()` per ADR-007 |
| Content-addressed pointer state | [`agent/runtime/cas.py`](agent/runtime/cas.py), [`agent/runtime/turn_state.py`](agent/runtime/turn_state.py) | ADR-003; `Annotated[list[str], operator.add]` reducers |
| Bounded handoffs (max 6 hops/turn) | [`agent/runtime/supervisor.py`](agent/runtime/supervisor.py) hop-cap logic | unit tests in `agent/tests/unit/test_supervisor_decide.py` |
| HTTP API with attachments | [`agent/http/schemas.py`](agent/http/schemas.py) (`AttachmentBlob`, `ExtractionSummary`, `EvidenceCitation`), [`agent/http/routes_chat.py`](agent/http/routes_chat.py), [`agent/services/chat_turn.py`](agent/services/chat_turn.py) (`run_graph_chat_turn`) | 21 integration tests; deployed smoke 2026-05-05 |
| OpenEMR session-based auth (no separate creds) | [`agent/access/openemr_auth.py`](agent/access/openemr_auth.py), [`agent/http/deps.py`](agent/http/deps.py) | [`agent/tests/unit/test_openemr_auth.py`](agent/tests/unit/test_openemr_auth.py) |
| Role-aware tooling (PHYSICIAN / NURSE / ADMIN) | [`agent/access/rbac.py`](agent/access/rbac.py), [`agent/tools/dispatch.py`](agent/tools/dispatch.py) | [`agent/tests/unit/test_rbac_matrix.py`](agent/tests/unit/test_rbac_matrix.py) |
| 50-case eval gate, PR-blocking | `eval/golden/*.json`, [`eval/runners/score_run.py`](eval/runners/score_run.py), [`eval/runners/test_eval.py`](eval/runners/test_eval.py) | [`.gitlab-ci.yml`](.gitlab-ci.yml) `eval-gate` job; ADR-005 |
| Poison-case canary (proves gate trips on regression) | [`eval/poison/poison-extraction-impossible-001.json`](eval/poison/poison-extraction-impossible-001.json), [`scripts/run_poison_eval_case.py`](scripts/run_poison_eval_case.py) | `.gitlab-ci.yml` `poison-canary` job |
| Derived-fact persistence (FHIR-shaped) | [`agent/tools/local_facts_store.py`](agent/tools/local_facts_store.py) (default), [`agent/tools/openemr_fhir_writer.py`](agent/tools/openemr_fhir_writer.py) (dormant behind `AGENT_FACTS_BACKEND=fhir`) | ADR-006 + 2026-05-06 amendment documenting the OpenEMR write-lock discovery |

---

## ADR index

| ADR | Title | Status |
|---|---|---|
| [ADR-001](.planning/adr/ADR-001-render-migration.md) | Render migration | Accepted |
| [ADR-002](.planning/adr/ADR-002-vlm-openai-primary.md) | gpt-4o-mini as primary VLM | Accepted |
| [ADR-003](.planning/adr/ADR-003-state-cas-pointer.md) | Content-addressed pointer state | Accepted |
| [ADR-004](.planning/adr/ADR-004-cohere-reranker.md) | Cohere Rerank v3 + no-rerank fallback | Accepted |
| [ADR-005](.planning/adr/ADR-005-eval-rubric-and-budget.md) | Boolean rubrics + 5pp regression budget | Accepted |
| [ADR-006](.planning/adr/ADR-006-fhir-write-path.md) | OpenEMR FHIR write-path → LocalFactsStore pivot (with 2026-05-06 amendment documenting the discovery) | Accepted (with amendment) |
| [ADR-007](.planning/adr/ADR-007-langgraph-supervisor-design.md) | LangGraph supervisor + 2 workers design (with 2026-05-05 Option B amendment wiring it into HTTP) | Accepted |

Index: [`.planning/adr/INDEX.md`](.planning/adr/INDEX.md). Defense
talking points (one paragraph per ADR, in the order a grader is likely
to ask): [`deploy/docs/architecture-defense.md`](deploy/docs/architecture-defense.md).

---

## Test evidence

| Layer | Count | How to run | Captured at |
|---|---:|---|---|
| Unit tests | 317 passing | `python -m pytest agent/tests/unit -q` | locally + CI |
| Chat-route integration | 21 passing (11 Week-1 + 10 Option B) | `python -m pytest agent/tests/integration/test_chat_route.py agent/tests/integration/test_chat_route_with_attachments.py -q` | locally + CI |
| Live graph end-to-end | 2 passing (~51 s, ~$0.006) | `python -m pytest agent/tests/integration/test_graph_live.py -v` | requires `OPENAI_API_KEY` |
| 50-case eval gate | runs in CI on every PR; exit codes 0/1/2 (pass / regression / hard-fail) per ADR-005 | `.gitlab-ci.yml` job `eval-gate` | CI artifacts |
| Eval-gate logic itself | 19 unit tests on `score_run.py` (proves the gate would catch regressions) | `python -m pytest agent/tests/unit/test_score_run_gate.py -v` | locally + CI |
| Poison canary | runs in CI on every PR (proves gate trips end-to-end) | `.gitlab-ci.yml` job `poison-canary` | CI artifacts |
| Deployed smoke (with attachment) | HTTP 200, 10 results / 2 abnormal, $0.0058 cost, 42.7 s | `bash scripts/smoke_graph_chat.sh` | [`.planning/eval-artifacts/2026-05-05-option-b-deployed-smoke.md`](.planning/eval-artifacts/2026-05-05-option-b-deployed-smoke.md) |
| chat-ui upload UX | 8 manual TCs | [`deploy/docs/chat-ui-upload-test-plan.md`](deploy/docs/chat-ui-upload-test-plan.md) | manually verified pre-recording |

---

## Cost (steady-state, gpt-4o-mini)

| Path | Per call | Notes |
|---|---:|---|
| Lab PDF extraction | ~$0.006 | Measured: $0.0058 on 2026-05-05 deployed smoke; budget per ADR-002 |
| Intake form extraction | ~$0.009 | Estimate from local runs; intake schema is larger than lab |
| Answerer (per turn) | <$0.001 | Small prompt, ~512 max-tokens reply |
| Cohere rerank | ~$0.001 | Optional; degrades gracefully when `COHERE_API_KEY` unset |
| **Per attachment-bearing turn** | **~$0.007-0.012** | Within ADR-002 budget |
| Per turn observability | n/a | `extraction_cost_usd` is on every `/agent/chat` response; `cost_envelope: "known"` when all extractions priced from the SDK, `"unknown"` if any line item lacks pricing — wire-visible cost discipline, not a downstream dashboard |

Full cost model: [`AI-COST-ANALYSIS.md`](AI-COST-ANALYSIS.md). Per-turn cost is also surfaced inline on every chat response via `extraction_cost_usd`.

---

## Architecture in one paragraph

A LangGraph state-graph supervisor (deterministic `decide()`, only LLM
call in routing is a tiny clinical-concept classifier with keyword
short-circuits) routes between two workers — `intake_extractor` (wraps
`attach_and_extract` for lab PDFs and intake forms via gpt-4o-mini with
Pydantic-validated extraction) and `evidence_retriever` (BM25 + dense +
Cohere rerank with a no-rerank fallback when `COHERE_API_KEY` is unset)
— plus an `answerer` node that composes the final reply. State carries
SHA-256 pointers into a content-addressed store, not full payloads, so
worker outputs stay compact and serializable. Derived facts persist
via `LocalFactsStore` (JSONL under `data/facts/{patient}/{turn}.jsonl`,
FHIR-shaped synthetic ids) since the deployed OpenEMR's FHIR write
path is locked on this build (ADR-006 amendment); the `OpenEmrFhirWriter`
is shipped + tested but dormant behind the `AGENT_FACTS_BACKEND=fhir`
env flag for the day the write path opens up. Every supervisor →
worker transition logs a `HandoffLog` row keyed by step_id, making
traces fully replayable from the CAS. Bounded at max 6 hops per turn.

Diagram + narrative: [`W2_ARCHITECTURE.md`](W2_ARCHITECTURE.md).

---

## By-the-end-of-the-week deliverables (W2 PRD checklist)

| W2 PRD submission row | File | One-command verification |
|---|---|---|
| Working production deployment | [`render.yaml`](render.yaml) + [`deploy/docs/render-migration.md`](deploy/docs/render-migration.md) | `bash scripts/smoke_graph_chat.sh` |
| Source code (canonical repo) | <https://labs.gauntletai.com/jaygodfrey/Week2> | `git clone … && cd Week2` |
| Brain lift / project showcase | [`PROJECT-SHOWCASE.md`](PROJECT-SHOWCASE.md) | read |
| Architecture diagram + narrative | [`W2_ARCHITECTURE.md`](W2_ARCHITECTURE.md) | read |
| ADR index | [`.planning/adr/INDEX.md`](.planning/adr/INDEX.md) | read (7 ADRs + ADR-006 amendment) |
| Architecture defense talking points | [`deploy/docs/architecture-defense.md`](deploy/docs/architecture-defense.md) | read once before defense |
| Rubric crosswalk demo (command-by-command) | [`deploy/docs/demo-rubric-walkthrough.md`](deploy/docs/demo-rubric-walkthrough.md) | follow each row's command |
| Final demo script | [`deploy/docs/demo-script.md`](deploy/docs/demo-script.md) | read; record per script |
| Cost-and-Latency report | [`AI-COST-ANALYSIS.md`](AI-COST-ANALYSIS.md) + per-turn `extraction_cost_usd` on every chat response | `bash scripts/smoke_graph_chat.sh` (look for `EXTRACTION SUMMARIES` block) |
| 50-case eval (PR-blocking) | `eval/golden/*.json` + [`eval/runners/score_run.py`](eval/runners/score_run.py) | `bash scripts/run_eval_gate_local.sh` |
| Poison canary | [`eval/poison/poison-extraction-impossible-001.json`](eval/poison/poison-extraction-impossible-001.json) + [`scripts/run_poison_eval_case.py`](scripts/run_poison_eval_case.py) | `.gitlab-ci.yml` `poison-canary` job |
| Schema-rejection demo | [`scripts/demo_schema_reject.py`](scripts/demo_schema_reject.py) | `PYTHONPATH=. py -3 scripts/demo_schema_reject.py` |
| Surprise challenge: dashboard migration | [`PATIENT_DASHBOARD_MIGRATION.md`](PATIENT_DASHBOARD_MIGRATION.md) + [`migration.md`](migration.md) | <https://clinical-agent-sl9y.onrender.com/dashboard/> |
| PHI logging policy | [`docs/PHI-LOGGING-POLICY.md`](docs/PHI-LOGGING-POLICY.md) | `python -m pytest agent/tests/integration/test_agent_limits_and_observability.py -v` |
| Pre-warm script (Render cold-start) | [`scripts/prewarm_demo.py`](scripts/prewarm_demo.py) | `py -3 scripts/prewarm_demo.py` |

## Surprise + Ambitious checklist

| Rubric ID | Item | File / location |
|---|---|---|
| R5 | Patient picker (panel of patients clinician owns) | [`patient-dashboard/src/components/PatientPicker.tsx`](patient-dashboard/src/components/PatientPicker.tsx) |
| R6 | Patient header (demographics, vitals, identifiers) | [`patient-dashboard/src/components/PatientHeader.tsx`](patient-dashboard/src/components/PatientHeader.tsx) |
| R7 | Clinical cards (Allergies / Conditions / Medications / Prescriptions / CareTeam) | [`patient-dashboard/src/components/cards/`](patient-dashboard/src/components/cards/) — `AllergiesCard.tsx`, `ProblemListCard.tsx`, `MedicationsCard.tsx`, `PrescriptionsCard.tsx`, `CareTeamCard.tsx` |
| R8 | Upcoming appointments | [`patient-dashboard/src/components/cards/UpcomingAppointmentsCard.tsx`](patient-dashboard/src/components/cards/UpcomingAppointmentsCard.tsx) |
| R9 | Migration narrative file (named `PATIENT_DASHBOARD_MIGRATION.md`) | [`PATIENT_DASHBOARD_MIGRATION.md`](PATIENT_DASHBOARD_MIGRATION.md) (pointer) + [`migration.md`](migration.md) (canonical) |
| R10 | No new OpenEMR PHP code | confirmed by repo grep — all new code is in `patient-dashboard/` (TS) and `agent/http/routes_dashboard.py` (FastAPI BFF) |
| R12 | Hybrid layout + legacy navigation | [`patient-dashboard/src/components/LegacyNavCard.tsx`](patient-dashboard/src/components/LegacyNavCard.tsx) + session-bridging in [`agent/http/routes_dashboard.py`](agent/http/routes_dashboard.py) |
| R14 | Clinician vs patient view distinction | clinician-only auth path in [`agent/http/routes_dashboard.py`](agent/http/routes_dashboard.py) (OIDC confidential client; OpenEMR practitioner role) |
| R15 | Legacy nav + back-to-OpenEMR | [`patient-dashboard/src/components/LegacyNavCard.tsx`](patient-dashboard/src/components/LegacyNavCard.tsx) |
| F1 | On-call scheduling handoff | [`patient-dashboard/src/components/OnCallSchedulingCard.tsx`](patient-dashboard/src/components/OnCallSchedulingCard.tsx) (guided handoff to OpenEMR's calendar) |
| AE1 | Ambitious calendar handoff design rationale | [`migration.md`](migration.md) §F1 |
| AE4 | Session bridging + hybrid nav design | [`migration.md`](migration.md) §R12/R15 |

---

## Demo videos

Linked in the Gauntlet submission portal entries for each gate:

- **Wed MVP** — submitted 2026-05-06; covers ingestion + retrieval per the PRD's MVP gate.
- **Thu Early Submission** — covers full supervisor + eval gate + LocalFactsStore pivot beat per the PRD's Thursday gate.
- **Sun Final** — final demo script at [`deploy/docs/demo-script.md`](deploy/docs/demo-script.md); rubric walkthrough at [`deploy/docs/demo-rubric-walkthrough.md`](deploy/docs/demo-rubric-walkthrough.md); architecture-defense talking points at [`deploy/docs/architecture-defense.md`](deploy/docs/architecture-defense.md).

Recording scripts (with exact narration, timing, terminal commands,
and contingency notes):

| Script | Use |
|---|---|
| [`deploy/docs/demo-script-mvp.md`](deploy/docs/demo-script-mvp.md) | Wed MVP recording (~3:50) |
| [`deploy/docs/demo-script.md`](deploy/docs/demo-script.md) | Final demo recording (~4:45) |
| [`deploy/docs/demo-rubric-walkthrough.md`](deploy/docs/demo-rubric-walkthrough.md) | Command-by-command rubric crosswalk (graders following along) |
| [`deploy/docs/architecture-defense.md`](deploy/docs/architecture-defense.md) | Talking-points doc for the architecture defense (read once before the defense) |

---

## Known limitations (intentional, not bugs)

- **OpenEMR FHIR write path is locked** on this build. We discovered
  this empirically (~10 hours of probing) and pivoted to LocalFactsStore.
  The full discovery log + protocol exchange is in
  [ADR-006's 2026-05-06 amendment](.planning/adr/ADR-006-fhir-write-path.md).
- **Render free-tier cold-start** adds ~10-30 s on the first request
  after idle. The smoke script's wall time of 42.7 s on 2026-05-05
  reflects this; steady-state is ~30 s.
- **Qwen2-VL via Together AI** is documented as an alternative VLM in
  ADR-002 but not implemented behind a feature flag. gpt-4o-mini is the
  shipping default.
- **Apache `ProxyTimeout` was bumped to 120 s** to accommodate
  attachment-bearing turns through the embedded chat-ui flow (default
  60 s would 502 mid-extraction). See `deploy/openemr_wrapper.sh`.

---

## How to reproduce locally

```bash
# 1. Clone
git clone https://labs.gauntletai.com/jaygodfrey/Week2.git
cd Week2

# 2. Python env (3.12+ recommended)
python -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3. Set OPENAI_API_KEY (and optionally COHERE_API_KEY)
export OPENAI_API_KEY=sk-...

# 4. Unit + integration tests (317 + 21 = 338 should pass)
PYTHONPATH=. python -m pytest agent/tests/unit -q
PYTHONPATH=. python -m pytest agent/tests/integration/test_chat_route.py agent/tests/integration/test_chat_route_with_attachments.py -q

# 5. Live graph end-to-end (~51 s, ~$0.006 OpenAI cost)
PYTHONPATH=. python -m pytest agent/tests/integration/test_graph_live.py -v

# 6. 12-query corpus retrieval recall (no API key needed, BM25 only)
PYTHONPATH=. python scripts/verify_corpus_retrieval.py | tail -10

# 7. Smoke against the deployed agent
bash scripts/smoke_graph_chat.sh
```

A pre-commit hook at [`scripts/precommit-syntax-check.sh`](scripts/precommit-syntax-check.sh)
catches silent file truncations (a OneDrive-sync hazard documented in the
ADR-007 amendment) on every commit. Install once via:
`bash scripts/precommit-syntax-check.sh --install`.
