# Clinical Co-Pilot — AgentForge (Gauntlet AI Week 2)

> **Graders / instructors:** start with [`SUBMISSION.md`](SUBMISSION.md) for the index, and
> [`deploy/docs/demo-rubric-walkthrough.md`](deploy/docs/demo-rubric-walkthrough.md) for the
> command-by-command rubric demo. Each row in the rubric crosswalk below maps to an exact
> file path and a runnable command.

A multimodal clinical co-pilot that ingests lab PDFs and intake forms, persists derived
facts (LocalFactsStore JSONL on this OpenEMR build per [ADR-006](.planning/adr/ADR-006-fhir-write-path.md) amendment;
`OpenEmrFhirWriter` shipped + dormant behind `AGENT_FACTS_BACKEND=fhir`), retrieves clinical
guidelines via hybrid sparse+dense+rerank, and produces grounded answers with structured
citations. Runs on a LangGraph supervisor with deterministic routing and content-addressed
state pointers.

---

## Week 2 rubric crosswalk

| Rubric item | Implementation | One-command verification |
|---|---|---|
| Lab PDF + intake form ingestion | [`agent/extractors/lab_pdf.py`](agent/extractors/lab_pdf.py), [`agent/extractors/intake_form.py`](agent/extractors/intake_form.py) | `bash scripts/smoke_graph_chat.sh` (deployed) — see EXTRACTION SUMMARIES block |
| **Strict schema rejection** (Pydantic) | [`agent/schemas/`](agent/schemas/) (lab_pdf, intake_form, citations, common, envelope) | `PYTHONPATH=. py -3 scripts/demo_schema_reject.py` — 17 malformed payloads all rejected |
| Multi-agent supervisor + 2 workers + answerer | [`agent/runtime/supervisor.py`](agent/runtime/supervisor.py), [`agent/runtime/workers.py`](agent/runtime/workers.py), [`agent/runtime/graph.py`](agent/runtime/graph.py) | `py -3 -m pytest agent/tests/integration/test_graph_live.py -v` |
| **Hybrid RAG (sparse + dense)** | [`agent/rag/retrieve.py`](agent/rag/retrieve.py) (`retrieve_with_trace`) — BM25 + OpenAI text-embedding-3-small + RRF | smoke output's `RETRIEVAL TRACE` block shows BM25 n / dense n / fused n / final top chunks |
| **Reranking (Cohere v3)** | [`agent/rag/retrieve.py::_cohere_rerank`](agent/rag/retrieve.py) with structured fallback (`applied`/`reason`) when `COHERE_API_KEY` unset (`cohere_api_key_unset`), SDK missing (`cohere_sdk_missing`), or empty corpus (`empty_corpus`) — ADR-004 | smoke `RETRIEVAL TRACE` block: `rerank: APPLIED model=rerank-english-v3.0 ... scores=[...]` or `applied=False reason=cohere_api_key_unset` |
| **Evidence metadata separation** (citations) | [`agent/schemas/citations.py`](agent/schemas/citations.py) + [`agent/http/schemas.py`](agent/http/schemas.py) `EvidenceCitation` (chunk_id, section, url separate from text) | smoke `EVIDENCE CITATIONS` block prints each citation's structured fields |
| **OpenEMR/FHIR persistence** | [`agent/tools/local_facts_store.py`](agent/tools/local_facts_store.py) (default), [`agent/tools/openemr_fhir_writer.py`](agent/tools/openemr_fhir_writer.py) (dormant). Pivot reasons in [ADR-006 amendment](.planning/adr/ADR-006-fhir-write-path.md) (writes blocked at server level on this OpenEMR build) | `cat data/facts/<patient_id>/<turn_id>.jsonl` after a smoke run |
| **50-case eval gate** (PR-blocking) | 50 cases at [`eval/golden/*.json`](eval/golden/), runner [`eval/runners/test_eval.py`](eval/runners/test_eval.py) + [`eval/runners/score_run.py`](eval/runners/score_run.py), CI gate [`.gitlab-ci.yml`](.gitlab-ci.yml) `eval-gate` job | `bash scripts/run_eval_gate_local.sh` — reports per-category pass-rate vs baseline (5pp regression budget per [ADR-005](.planning/adr/ADR-005-eval-rubric-and-budget.md)) |
| Poison-case canary | [`eval/poison/poison-extraction-impossible-001.json`](eval/poison/poison-extraction-impossible-001.json) | `.gitlab-ci.yml` `poison-canary` job (asserts gate trips on regression) |
| **PHI-safe logging** | [`agent/observability/taxonomy.py`](agent/observability/taxonomy.py) (8+ curated event types, no raw PHI), [`agent/http/tool_trace.py`](agent/http/tool_trace.py) (counts not payloads, hashes not bodies) | Full policy: [`docs/PHI-LOGGING-POLICY.md`](docs/PHI-LOGGING-POLICY.md). Verify: `python -m pytest agent/tests/integration/test_agent_limits_and_observability.py -v` |
| Bounded handoffs (max 6 hops/turn) | [`agent/runtime/supervisor.py`](agent/runtime/supervisor.py) hop-cap | `py -3 -m pytest agent/tests/unit/test_supervisor_decide.py -v` |
| Content-addressed pointer state (ADR-003) | [`agent/runtime/cas.py`](agent/runtime/cas.py), [`agent/runtime/turn_state.py`](agent/runtime/turn_state.py) | Inspect HandoffLog rows in CAS via deployed smoke output |
| Role-aware tooling (PHYSICIAN/NURSE/ADMIN) | [`agent/access/rbac.py`](agent/access/rbac.py), [`agent/tools/dispatch.py`](agent/tools/dispatch.py) | `py -3 -m pytest agent/tests/unit/test_rbac_matrix.py -v` |
| Cost discipline (ADR-002) | [`agent/extractors/vlm_client.py::_compute_cost_usd`](agent/extractors/vlm_client.py) + [`AI-COST-ANALYSIS.md`](AI-COST-ANALYSIS.md) | smoke output prints per-extraction cost; under ADR-002 budget |
| **Surprise + Ambitious challenge tracks** (Sun final) | BFF: [`agent/http/routes_dashboard.py`](agent/http/routes_dashboard.py); SPA: [`patient-dashboard/`](patient-dashboard/); design rationale: [`migration.md`](migration.md) (R9) | `https://clinical-agent-sl9y.onrender.com/dashboard/` (live) |

---

## Production deployment (Render, virginia)

| Service | URL | Purpose |
|---|---|---|
| OpenEMR + embedded chat-ui | https://clinical-copilot-4kwb.onrender.com | OpenEMR site + chat-ui at `/interface/copilot/` |
| FastAPI agent + dashboard BFF | https://clinical-agent-sl9y.onrender.com | `POST /agent/chat`, `GET /dashboard/*` |
| Standalone chat-ui | https://clinical-chat-ui.onrender.com | React SPA over the agent |
| MariaDB | (private) | OpenEMR's DB; not internet-exposed |

Blueprint: [`render.yaml`](render.yaml). Migration narrative: [`deploy/docs/render-migration.md`](deploy/docs/render-migration.md).

---

## 90-second smoke (deployed)

```bash
git clone https://labs.gauntletai.com/jaygodfrey/Week2.git
cd Week2
bash scripts/smoke_graph_chat.sh
```

Expected output sections:
- `ASSISTANT MESSAGE` — grounded answer with `[LAB:...]` and `[GUIDELINE:...]` citations
- `EXTRACTION SUMMARIES (1)` — counts + cost
- `EVIDENCE CITATIONS (N)` — chunk_id, section, URL per citation (R7-style metadata separation)
- `RETRIEVAL TRACE` — BM25 n / dense n / RRF fused / rerank applied + scores (sparse+dense+rerank visibility)

A captured run: [`.planning/eval-artifacts/2026-05-05-option-b-deployed-smoke.md`](.planning/eval-artifacts/2026-05-05-option-b-deployed-smoke.md).

---

## Architecture in one paragraph

A LangGraph state-graph supervisor (deterministic `decide()`, only LLM call in routing is
a tiny clinical-concept classifier) routes between two workers — `intake_extractor`
(`attach_and_extract` for lab PDFs and intake forms via gpt-4o-mini with Pydantic-validated
extraction) and `evidence_retriever` (`retrieve_with_trace`: BM25 top-20 + dense top-20 +
RRF k=60 + Cohere Rerank v3 top-5 → final top-3, with per-stage `applied`/`reason` trace
fields so the rerank fallback is observable) — plus an `answerer` node that composes the
final reply. State carries SHA-256 pointers into a content-addressed store, so worker
outputs stay compact and serializable. Derived facts persist via `LocalFactsStore` (default;
JSONL under `data/facts/{patient}/{turn}.jsonl`, FHIR-shaped synthetic ids) since the
deployed OpenEMR's FHIR write path is locked on this build (ADR-006 amendment); the
`OpenEmrFhirWriter` is shipped + tested but dormant behind `AGENT_FACTS_BACKEND=fhir`, and
`default_fhir_client()` tries FHIR first and falls back on `OpenEMRNotConfigured`.
Every supervisor → worker transition logs a `HandoffLog` row keyed by step_id, making
traces fully replayable from the CAS. Bounded at max 6 hops per turn.

Diagram + narrative: [`W2_ARCHITECTURE.md`](W2_ARCHITECTURE.md). ADRs:
[`.planning/adr/INDEX.md`](.planning/adr/INDEX.md).

---

## Runtime observability

- **8 Prometheus counters** at `GET /agent/metrics` (chat turns, extractions, retrieval, rerank applied/skipped, persistence, handoffs, errors).
- **`extraction_cost_usd`** + **`cost_envelope`** (`"known"` / `"unknown"`) on every `/agent/chat` response — per-turn cost discipline is wire-visible, not a separate dashboard.
- **Curated event taxonomy** at [`agent/observability/taxonomy.py`](agent/observability/taxonomy.py) — 8+ stable event types, allow-listed at the source.
- **PHI safety: redaction-by-architecture** — counts not payloads, hashes not bodies. PHI never reaches the log line because the structured event types don't carry payload fields.
- Full policy + verification: [`docs/PHI-LOGGING-POLICY.md`](docs/PHI-LOGGING-POLICY.md).

---

## Local reproduction

```bash
# Python env (3.12+)
python -m venv .venv
source .venv/bin/activate     # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Set OPENAI_API_KEY (and optionally COHERE_API_KEY for full rerank)
export OPENAI_API_KEY=sk-...

# Unit + integration tests (~338 should pass)
PYTHONPATH=. python -m pytest agent/tests/unit -q
PYTHONPATH=. python -m pytest agent/tests/integration/test_chat_route.py agent/tests/integration/test_chat_route_with_attachments.py -q

# Schema rejection demo (17 malformed payloads, no API key needed)
PYTHONPATH=. python scripts/demo_schema_reject.py

# 50-case eval gate (one-command)
bash scripts/run_eval_gate_local.sh

# Live graph end-to-end (~51 s, ~$0.006 OpenAI cost)
PYTHONPATH=. python -m pytest agent/tests/integration/test_graph_live.py -v

# 12-query corpus retrieval recall (BM25 only, no API key needed)
PYTHONPATH=. python scripts/verify_corpus_retrieval.py | tail -10

# Deployed smoke
bash scripts/smoke_graph_chat.sh
```

A pre-commit hook at [`scripts/precommit-syntax-check.sh`](scripts/precommit-syntax-check.sh)
catches silent file truncations (a OneDrive-sync hazard); install once via
`bash scripts/precommit-syntax-check.sh --install`.

---

## CI gates

GitLab (`.gitlab-ci.yml`):
- `ruff` + `pytest` over `agent/tests` and `deploy/tests` (per-PR)
- `eval-gate` (50-case rubric, blocks merge if regression > 5pp per category)
- `poison-canary` (asserts gate trips on a deliberately-failing case)

GitHub Actions (`.github/workflows/`):
- `agent-tests.yml` — pytest mirror
- `latency-gate-scheduled.yml` — periodic latency budget check
- `validate-sample-fixtures.yml` — Synthea CSV cohort integrity

---

## Documentation index

- [`SUBMISSION.md`](SUBMISSION.md) — submission entry point for graders
- [`deploy/docs/demo-rubric-walkthrough.md`](deploy/docs/demo-rubric-walkthrough.md) — command-by-command rubric demo
- [`docs/PHI-LOGGING-POLICY.md`](docs/PHI-LOGGING-POLICY.md) — PHI logging policy + verification
- [`W2_ARCHITECTURE.md`](W2_ARCHITECTURE.md) — diagrams + invariants
- [`.planning/adr/INDEX.md`](.planning/adr/INDEX.md) — 7 ADRs (with ADR-006 amendment for the FHIR-write pivot)
- [`AI-COST-ANALYSIS.md`](AI-COST-ANALYSIS.md) — list-price cost model
- [`AUDIT.md`](AUDIT.md) — Week 2 Final documentation & hardening audit (doc drift + observability/persistence/reranker/deploy gaps tracked as `AUD-OBS-1`, `AUD-RAG-1`, `AUD-DEPL-1`)
- [`PROJECT-SHOWCASE.md`](PROJECT-SHOWCASE.md) — narrative for reviewers
- [`USERS.md`](USERS.md) — user/workflow source of truth (Stage 4)
- [`migration.md`](migration.md) — Surprise/Ambitious challenge framework defense
- [`PATIENT_DASHBOARD_MIGRATION.md`](PATIENT_DASHBOARD_MIGRATION.md) — R9 placeholder pointer to `migration.md`
- [`deploy/docs/architecture-defense.md`](deploy/docs/architecture-defense.md) — one-paragraph-per-ADR defense talking points
- [`CHANGELOG.md`](CHANGELOG.md) — notable repo changes

---

## Known limitations (intentional, not bugs)

- **OpenEMR FHIR write path is locked on this build.** Discovered empirically (~10h of probing); the writer code is shipped + tested but dormant. See ADR-006 amendment for the protocol exchange evidence.
- **Synthea-on-this-OpenEMR-build** does not expose `Condition` or `CareTeam` resources for any patient in the user-context FHIR panel. Dashboard cards (R7) handle the empty case gracefully and document this honestly.
- **Render free-tier cold-start** adds ~10–30 s on first request after idle.
- **Public PKCE OAuth clients are not supported** on the deployed OpenEMR build (`token_endpoint_auth_methods_supported = [client_secret_post]` only). Dashboard SPA uses a confidential-client BFF accordingly.

---

## Submission tags

- `mvp-submission` — Wednesday MVP
- `option-b-complete` — Thursday Early Submission prep
- `week2-final` — Sunday final (Surprise + Ambitious + polish)
