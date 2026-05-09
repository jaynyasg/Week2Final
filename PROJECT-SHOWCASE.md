# Project showcase — Clinical Co-Pilot (Week 2 Final)

**Purpose:** A single, readable narrative of **what this repository delivers**, **why key choices were made**, and **where to find proof** (tests, docs, deploy). Intended for reviewers, demos, and future-you after scope changes.

**Living document:** Update this file when milestones close, tests counts shift materially, deployment URLs/cost figures change, the **stack** (§2) shifts, or **interview answers** (§10) need to reflect new audit/architecture/eval evidence. Append a row to **§ Revision history** at the bottom each time.

**Last updated:** 2026-05-09

---

## 1. Executive overview

This project is a **role-safe clinical copilot** integrated with **OpenEMR**, deployed as a **four-service Render stack** in `virginia` region (`clinical-copilot-4kwb` OpenEMR, `clinical-agent-vsn0` FastAPI agent, `clinical-chat-ui`, `clinical-copilot-db` private MariaDB), with a **retrieve → generate → verify (RGV)** runtime, a **W2 LangGraph supervisor + workers** multimodal pipeline, **structured observability**, and a **boolean-rubric eval gate** that runs mocked OpenAI in CI.

W2 closed the following deltas over W1's scaffold:

- **Multimodal extraction pipeline.** A LangGraph **supervisor** routes attachments to **two extractor workers** (lab, intake) plus an **answerer**. The primary VLM is OpenAI **`gpt-4o-mini`** ([`agent/extractors/vlm_client.py`](agent/extractors/vlm_client.py)). Qwen2-VL is a documented alternative only.
- **Hybrid RAG with rerank.** BM25 + embeddings, with **Cohere Rerank** as the cross-encoder rerank stage. Reranker is **fail-open** with explicit reasons (`cohere_api_key_unset`, `cohere_sdk_missing`, `empty_corpus`).
- **LocalFactsStore pivot (ADR-006 amendment).** Persistence moved from in-memory only to a `data/facts/` JSONL store; ephemeral on Render's free tier (resets per deploy), durable when promoted to a paid disk.
- **Patient-dashboard SPA + BFF.** New surface delivering the **Surprise** and **Ambitious** challenges (see §10.5 / `migration.md` and `PATIENT_DASHBOARD_MIGRATION.md`).
- **Boolean-rubric eval gate.** **50 golden cases** + **1 poison** at `eval/golden/*.json`, plus **19 gate-logic unit tests**, with a 5pp pass-rate budget per ADR-005.

The agent runs as a separate FastAPI app behind Render. `render.yaml` is the **source of truth** for deploy. Fly.io toml files (`fly.toml`, `fly.agent.toml`, `chat-ui/fly.toml`) remain in the repo as **rollback artifacts only**.

### 1.1 Synthea cohort + live OpenEMR path

- **Offline / demo cohort:** [`fixtures/sample-patients/`](fixtures/sample-patients/README.md) holds **Synthea-shaped CSV** exports (patients, encounters, observations, medications, allergies, …). The agent loads them when **OpenEMR FHIR** credentials are not configured (`source: csv` in tool payloads).
- **Import to OpenEMR:** [`scripts/import_synthea_to_openemr.py`](scripts/import_synthea_to_openemr.py) loads the same cohort into MariaDB for the Render-hosted OpenEMR; [`scripts/verify_import.py`](scripts/verify_import.py) smoke-checks imported rows.
- **Seed patient (demo / evals):** UUID **`f1aa52b9-aded-3188-9386-012244805ebf`** (Maurice742 Brekke496) appears across workflows, fixtures, and behavioral tests.
- **FHIR-backed tools:** With `OPENEMR_BASE_URL` + `OPENEMR_FHIR_CLIENT_ID` + `OPENEMR_FHIR_CLIENT_SECRET`, the five clinical tools prefer **`openemr_fhir`** and fall back to CSV automatically when FHIR is unavailable.

### 1.2 Clinician workflows + LLM-callable tools

- **Seven scripted demo prompts** (roles, RBAC edges, expected tool patterns): [`deploy/CLINICIAN-WORKFLOWS.md`](deploy/CLINICIAN-WORKFLOWS.md).
- **Five OpenAI function tools** the model may invoke (each scoped to `patient_id` and RBAC-mapped to PRD logical tools): **`get_patient_demographics`**, **`list_active_medications`**, **`list_recent_laboratory_results`**, **`list_recent_vital_signs`**, **`list_allergies`** — see [`agent/tools/dispatch.py`](agent/tools/dispatch.py). [`USERS.md`](USERS.md) Part 2 still defines **eight** logical tools for PRD alignment; `problem_list`, `visit_notes`, and `schedule` are **not** yet exposed as model functions in this scaffold.
- **Structured chat response:** Successful turns include `tool_execution_summary`, `extraction_summaries`, `evidence_citations`, `extraction_cost_usd`, and `cost_envelope` for demo and ops review.

### 1.3 Three ways to authenticate `POST /agent/chat`

| Mode | When to use | How it works (summary) |
| --- | --- | --- |
| **OpenEMR UI session (Cookie)** | Embedded chat in OpenEMR (same origin) or any client that can forward browser cookies | `Cookie` header (and optionally `X-OpenEMR-Browser-Cookies` for `document.cookie` mirroring). Agent validates with **`GET {OPENEMR_BASE_URL}/interface/copilot_session_probe.php`** (PHP reads `OpenEMR` session; returns JSON groups for role mapping). |
| **Bearer (Standard API)** | API clients, curl, automation with an OAuth2 access token | `Authorization: Bearer …`. Agent validates with **`GET {OPENEMR_BASE_URL}/apis/{OPENEMR_SITE_ID}/api/user`** (not the old single `/api/user` path). |
| **Demo bypass** | Non-PHI demos only (`AGENT_DEMO_BYPASS=1`) | Header **`X-Agent-Demo-Role: PHYSICIAN|NURSE|ADMIN|CLINICIAN`** (**`CLINICIAN`** → nurse tier) skips OpenEMR validation; **never** enable with real PHI. |

**Why keep all three:** Embedded clinicians already have a **session**—no separate "copilot login." **Bearer** supports **machine and integration** callers that never hold PHP cookies. **Demo bypass** supports **offline/Gauntlet demos** without standing up a full OpenEMR session, isolated by env + header.

The **design intent** (users, use cases, verification philosophy, observability minimums) is documented in canonical markdown; the **code** proves contracts and safety-oriented structure so the OpenEMR fork can inherit a verifiable foundation.

---

## 2. Tools, software, and platforms

Everything below is **in-repo or CI-visible** unless marked *intent* (planned on fork / production path). **Why chosen** is engineering rationale for *this* project, not a generic vendor pitch.

### 2.1 Language, runtime, and packaging

| Item | What it does here | Why it was chosen |
| --- | --- | --- |
| **Python 3.12** | Agent implementation language; CI pins this version | Strong typing ecosystem, async I/O, team velocity; matches GitHub Actions / GitLab CI images |
| **`requirements.txt`** | Dev + test dependencies (root) | Single install for contributors and CI before `pytest` / `ruff` |
| **`deploy/requirements-agent.txt`** | Slimmer **production** agent image deps (+ **uvicorn**) | Smaller Render image surface; excludes test-only packages |

### 2.2 Agent service (backend)

| Item | What it does here | Why it was chosen |
| --- | --- | --- |
| [**FastAPI**](https://fastapi.tiangolo.com/) | HTTP API (`/agent/chat`, `/agent/health`, `/agent/metrics`, …), DI for auth and rate limits | OpenAPI-first, async-friendly, Pydantic-native validation |
| [**Uvicorn**](https://www.uvicorn.org/) | ASGI server in the Render container | Standard, lightweight ASGI host for FastAPI; `uvicorn[standard]` for production extras |
| [**Pydantic**](https://docs.pydantic.dev/) (via FastAPI) | `ChatRequest` / `ChatResponse` / `ExtractionEnvelope` schemas, validation errors → **422** | Typed JSON contracts and clear failure modes for UI + eval |
| [**httpx**](https://www.python-httpx.org/) | Async HTTP to OpenEMR session probe / Standard API; live smoke tests | Modern async client; `MockTransport` supports unit tests without the network |
| [**OpenAI Python SDK**](https://github.com/openai/openai-python) | Chat tool loop; **VLM extraction** via `gpt-4o-mini`; embeddings via `text-embedding-3-small` | Vendor-neutral path; degrades to echo when key unset |
| [**LangGraph**](https://langchain-ai.github.io/langgraph/) | W2 supervisor routing attachments to extractor workers + answerer | State-machine model fits supervisor + bounded retry; ADR-007 |
| [**Cohere SDK**](https://github.com/cohere-ai/cohere-python) | Rerank stage in hybrid RAG | Cross-encoder rerank improves top-k relevance; fail-open with explicit reasons (ADR-004) |
| [**SlowAPI**](https://github.com/laurentS/slowapi) | Optional rate limiting on chat route when env-configured | Rate limits are a clinical-safety / abuse-control primitive |
| [**python-dotenv**](https://github.com/theskumar/python-dotenv) | Load local `.env` for dev (gitignored) | Keeps secrets out of code while matching Render env-var names |

### 2.3 Chat UI + Patient Dashboard SPA (frontend)

| Item | What it does here | Why it was chosen |
| --- | --- | --- |
| [**React**](https://react.dev/) 18 | Chat panel + patient-dashboard SPA | Small surface area, embeddable in OpenEMR or standalone |
| [**TypeScript**](https://www.typescriptlang.org/) | Typed client code | Safer refactors against evolving agent JSON contracts |
| [**Vite**](https://vitejs.dev/) 5 | Dev server, production build, `VITE_*` env injection | Fast local feedback; build args support Render embed (`VITE_AGENT_BASE_URL`, `VITE_EMBEDDED`, base path) |
| **npm** | Install and CI for `chat-ui/` and patient-dashboard | Ecosystem default for Vite/React; lockfile for reproducible builds |

### 2.4 Quality, tests, and local workflow

| Item | What it does here | Why it was chosen |
| --- | --- | --- |
| [**pytest**](https://pytest.org/) | 27 unit-test files, 13 integration-test files, eval gate over `eval/golden/*.json` | De facto Python standard; fixtures + parametrize fit HTTP, auth, and rubric matrices |
| [**pytest-asyncio**](https://pytest-asyncio.readthedocs.io/) | Async tests | Matches async FastAPI / httpx call paths |
| [**Ruff**](https://docs.astral.sh/ruff/) | Lint + format check on `agent/` (CI + optional pre-commit) | Single fast tool replacing flake8/isort stacks |
| [**pre-commit**](https://pre-commit.com/) *(optional)* | Local hooks running Ruff on `agent/` | Catches style/issues before push |
| **GNU Make** *(optional)* | `Makefile` targets (`pytest`, `doctor`, `chat-ui-build`, …) | Cross-platform enough for devs with Git Bash |

### 2.5 Integration target and data model (*intent / fork*)

| Item | What it does here | Why it was chosen |
| --- | --- | --- |
| [**OpenEMR**](https://www.open-emr.org/) | Real-world EHR: session validation, FHIR/REST tool sources | Assignment and architecture target |
| **FHIR R4** *(architecture / fork)* | Primary chart read model in [`ARCHITECTURE.md`](ARCHITECTURE.md) | Standardized patient data access; Observation category split supports labs vs vitals RBAC |

### 2.6 Deployment and operations

| Item | What it does here | Why it was chosen |
| --- | --- | --- |
| [**Render**](https://render.com/) | Hosts **4 services** in `virginia` region (`clinical-copilot-4kwb` OpenEMR, `clinical-agent-vsn0` agent, `clinical-chat-ui`, `clinical-copilot-db` private MariaDB) | Blueprint-driven deploy via `render.yaml`; managed TLS, health checks, env vars, private networking; ADR-001 |
| [`render.yaml`](render.yaml) | **Source of truth** for service plans, env, disks, build commands | Declarative blueprint avoids click-ops drift |
| [**Docker**](https://www.docker.com/) | `deploy/Dockerfile.fly` builds the OpenEMR Render image (filename retained from the Fly era; **Render uses it**) | Reproducible runtime parity dev→CI→Render; rename deferred to keep diffs scoped |
| **Fly.io** *(rollback only)* | `fly.toml`, `fly.agent.toml`, `chat-ui/fly.toml` retained as rollback targets | Zero-cost insurance; not the canonical path |
| **Shell / PowerShell scripts** | Smoke tests, `doctor` onboarding | Lowest friction for operators without installing extra CLIs |

### 2.7 CI/CD and dependency hygiene

| Item | What it does here | Why it was chosen |
| --- | --- | --- |
| [**GitHub Actions**](https://github.com/features/actions) | Ruff, pytest, optional path-gated chat-ui jobs | Native to GitHub; `dorny/paths-filter` avoids burning minutes when `chat-ui/` unchanged |
| **GitLab CI** | Parallel pipeline (`.gitlab-ci.yml`) | Matches Gauntlet / org hosting on GitLab |
| [**Dependabot**](https://docs.github.com/en/code-security/dependabot) | Weekly PRs for pip and npm | Keeps supply chain patches flowing without manual polling |

### 2.8 Documentation and planning

| Item | What it does here | Why it was chosen |
| --- | --- | --- |
| **Markdown** | `README`, `USERS`, `ARCHITECTURE`, `AUDIT`, `.planning/*`, `migration.md`, `PATIENT_DASHBOARD_MIGRATION.md` | Diff-friendly, reviewable, **authoritative** over Word per project policy |
| [**Mermaid**](https://mermaid.js.org/) | Diagrams inside `ARCHITECTURE.md` | Renders in GitHub/GitLab; stays next to prose |

### 2.9 Version control

| Item | What it does here | Why it was chosen |
| --- | --- | --- |
| **Git** | Source history; dual-push `origin` (GitLab) + Render-watched GitHub remote | Industry baseline; supports fork workflow toward OpenEMR integration |

---

## 3. Architecture — decisions and evidence

| ADR | Decision | What we chose | Why it matters | Where it lives |
| --- | --- | --- | --- | --- |
| **ADR-001** | **Render migration** (was Fly.io) | 4 Render services in `virginia`; `render.yaml` blueprint | Managed TLS + private networking + blueprint avoid click-ops drift; Fly retained only as rollback | [`render.yaml`](render.yaml), [`.planning/adr/ADR-001-render-migration.md`](.planning/adr/ADR-001-render-migration.md) |
| **ADR-002** | **Primary VLM = `gpt-4o-mini`** | OpenAI `gpt-4o-mini` at $0.15/$0.60/$0.075 per 1M tok; per-attachment budget ~$0.006 lab / ~$0.009 intake | Cost-known, latency-known, ~$0.0058 measured on deployed smoke (2026-05-05); Qwen2-VL stays a documented alternative | [`agent/extractors/vlm_client.py`](agent/extractors/vlm_client.py), [`agent/schemas/envelope.py`](agent/schemas/envelope.py) |
| **ADR-003** | **CAS pointer state** for attachments | Content-addressed storage; chat carries pointers, not blobs | Bounds memory; deterministic fixture replay; supports retries without re-upload | [`.planning/adr/ADR-003-cas-pointers.md`](.planning/adr/ADR-003-cas-pointers.md) |
| **ADR-004** | **Cohere Rerank + fail-open fallback** | Cohere SDK rerank with explicit reasons on degrade (`cohere_api_key_unset`, `cohere_sdk_missing`, `empty_corpus`) | Better top-k without single-vendor outage taking the agent down; `applied=False` is observable | [`agent/retrieval/`](agent/retrieval/), [`.planning/adr/ADR-004-rerank.md`](.planning/adr/ADR-004-rerank.md) |
| **ADR-005** | **Boolean rubric eval gate** | Pass/fail per case + 5pp regression budget | Forces honest gate; prevents partial-credit drift; runs mocked in CI ($0 OpenAI) | [`eval/golden/`](eval/golden/), [`EVAL.md`](EVAL.md) |
| **ADR-006** | **LocalFactsStore pivot** (amendment) | JSONL persistence under `data/facts/`; ephemeral on Render free tier (resets per deploy), durable on paid disk | Closes "where do extracted facts live across turns" without standing up a separate DB; explicit tradeoff documented | [`.planning/adr/ADR-006-local-facts-store.md`](.planning/adr/ADR-006-local-facts-store.md) |
| **ADR-007** | **LangGraph supervisor** | Supervisor + 2 worker extractors (lab, intake) + answerer | State-machine model fits bounded retry and per-attachment routing; replaces ad-hoc orchestration | [`agent/graph/`](agent/graph/), [`.planning/adr/ADR-007-langgraph-supervisor.md`](.planning/adr/ADR-007-langgraph-supervisor.md) |

**Auth boundary:** Cookie/UI session probe ([`deploy/copilot_session_probe.php`](deploy/copilot_session_probe.php)), Bearer (`/apis/{site}/api/user`), demo bypass — implemented in [`agent/access/openemr_auth.py`](agent/access/openemr_auth.py), [`agent/http/deps.py`](agent/http/deps.py).

**RGV loop:** retrieve → generate → verify with bounded retry (`MAX_VERIFY_RETRIES`) — [`agent/runtime/rgv_pipeline.py`](agent/runtime/rgv_pipeline.py).

**HTTP API:** `POST /agent/chat` with multi-turn `messages`, optional inline-base64 `attachments` (max 4/turn), `ChatResponse` schema (`verified`, `verification_notes`, `tool_result_keys`, `extraction_summaries`, `evidence_citations`, `extraction_cost_usd`, `cost_envelope`, …). Body limit `AGENT_MAX_BODY_BYTES` defaults to **256 KB** ([`agent/http/middleware_body_limit.py`](agent/http/middleware_body_limit.py)). Apache `ProxyTimeout 120` set in [`deploy/openemr_wrapper.sh`](deploy/openemr_wrapper.sh).

**Deeper narrative:** [`ARCHITECTURE.md`](ARCHITECTURE.md) (includes ~500-word executive summary + mermaid target diagram).

---

## 4. Users and use cases

**Source of truth:** [`USERS.md`](USERS.md) **Part 1** — Stage 4 hard gate.

| Theme | Summary |
| --- | --- |
| **Primary user** | Ambulatory PCP (**Dr. Sam Rivera** archetype), **~20-patient** clinic day, chart-grounded answers—not generic LLM advice |
| **Workflow grounding** | Morning schedule scan → **moments between rooms** → in-visit → documentation; copilot enters **after** the clinician is already in chart context |
| **Use cases UC-01 … UC-06** | Each includes **why not a dashboard / sorted list / template** and **why a conversational agent** is the right shape |
| **RBAC** | **Part 2** of [`USERS.md`](USERS.md): eight tools, PHYSICIAN / NURSE / ADMIN matrix, explicit refusal semantics |

**Alias file:** [`USER.md`](USER.md) points to `USERS.md` for checklist compatibility.

---

## 5. Evaluation

| Aspect | Status |
| --- | --- |
| **Golden eval pack** | **50 golden cases** + **1 poison** at [`eval/golden/*.json`](eval/golden/), graded by a **boolean rubric** (ADR-005), with a 5pp pass-rate regression budget |
| **Eval gate logic tests** | **19 unit tests** covering rubric parsing, gate behavior, fail/pass thresholds |
| **Full automated suite** | On a typical run **~338 tests pass** (**317 unit + 21 chat-route integration**); live graph **2/2** |
| **Test inventory** | **27 unit-test files**, **13 integration-test files** under `agent/tests`, `deploy/tests` |
| **Mocked OpenAI in CI** | Eval gate runs mocked → **$0** OpenAI meter |
| **What it proves** | Boolean-rubric pass/fail per golden case, RGV ordering, multi-turn history, auth/RBAC, OpenAPI contract, OpenEMR HTTP edge cases, tool dispatch + scope violations, attachment extraction shape, observability fields, deploy manifest checks |
| **Live / gated** | Optional `RUN_LIVE_OPENEMR_E2E` and Render smoke gates documented in [`.env.example`](.env.example) |
| **Traceability** | [`.planning/REQ-TEST-TRACEABILITY.md`](.planning/REQ-TEST-TRACEABILITY.md) |

---

## 6. AI cost analysis

| Aspect | Status |
| --- | --- |
| **Deliverable** | [`AI-COST-ANALYSIS.md`](AI-COST-ANALYSIS.md) — **OpenAI / Render / Cohere / Langfuse** list prices linked; example small-team month **~$49.42** (4-service Render stack ~$47.50 + OpenAI ~$1.92 + Cohere/Langfuse $0); LLM rollups; tiered **100 → 10K** MAC framing |
| **Runtime measurement** | Each `/agent/chat` response carries `extraction_cost_usd` (Decimal) and `cost_envelope: known/unknown`. ADR-002 budgets ~$0.006/lab and ~$0.009/intake. **Deployed smoke evidence:** $0.0058 on 2026-05-05, $0.00577 on 2026-05-07. |

---

## 7. Observability

| Minimum question (rubric) | Repo stance |
| --- | --- |
| What ran, in what order? | RGV ordering enforced; `chat_turn_complete` and related `agent_event` logs |
| Step timings? | `rgv_duration_ms` on structured logs; per-phase breakdown wired |
| Tool failures? | RBAC refusals and OpenEMR auth errors structured; reranker degrade reasons surfaced |
| Tokens / cost? | **Wired.** `extraction_cost_usd` real on every response (Decimal from `MODEL_PRICING`); `cost_envelope` set known/unknown from OpenAI usage |
| Counters | **`/agent/metrics`** exposes 8 Prometheus counters: `chat_turns_total`, `tool_refusals_total`, `verify_failures_total`, `rgv_degraded_total`, `category_boundary_flags_total`, `openemr_auth_failures_total`, `openemr_misconfiguration_total`, `client_missing_credentials_total` |

**Remaining gap:** a **centralized regex/entity scrubber** on the global trace path. PHI is currently kept out of logs by **architectural redaction** (only allow-listed fields in structured events) rather than a regex pass. Tracking item: tighten this before any prod-PHI use.

**Implementation:** [`agent/observability/`](agent/observability/), [`agent/http/routes_metrics.py`](agent/http/routes_metrics.py).

---

## 8. Repository and delivery hygiene (high level)

Non-exhaustive list of engineering work that supports the narrative above:

- **CI:** Ruff + pytest on GitHub Actions and GitLab; **path-gated** chat-ui build and npm audit where configured
- **Dependabot:** Weekly pip (root + deploy) and npm (`chat-ui`)
- **Operator docs:** [`deploy/docs/operator-runbook.md`](deploy/docs/operator-runbook.md), [`deploy/README-render.md`](deploy/README-render.md)
- **Onboarding:** `make doctor` / `scripts/doctor.ps1` · **Troubleshooting** table in [`README.md`](README.md)
- **Synthetic patient CSVs:** [`fixtures/sample-patients/README.md`](fixtures/sample-patients/README.md) + `scripts/validate_sample_patient_fixtures.py`
- **Migration narratives:** [`migration.md`](migration.md), [`PATIENT_DASHBOARD_MIGRATION.md`](PATIENT_DASHBOARD_MIGRATION.md)

*(Exact git history: use `git log`; this section stays summary-level.)*

---

## 9. Audit and risk posture

Design-time audit and Word-vs-markdown caveats: [`AUDIT.md`](AUDIT.md).
Scaffold snapshot appendix ties repo reality to audit expectations without overstating runtime parity.

---

## 10. Interview-style Q&A (review prep)

Short answers you can expand verbally in a live interview. **Evidence** links point to canonical docs or code; refresh when the fork or production stack closes new gaps.

### Your Audit

**Walk us through your most important finding.**
The audit's highest-leverage finding is **source-of-truth drift**: exported **Word** PRD / task list **v1.0 / v2.0** is **not** the same baseline as **markdown PRD v1.1 + Tasks v2.1**—different feature counts, **no labs/vitals split**, weaker **ADMIN** RBAC story, and different LLM/HIPAA framing (see [`AUDIT.md`](AUDIT.md) executive summary and **AUD-012 / AUD-013**). Building from Word alone would bake the wrong tool surface and the wrong security posture. A close second is **AUD-003**: PRD wording still says "**seven**" patient-context functions while Feature 4 and architecture require **eight** tools.

**What would you have missed if you had skipped the audit and gone straight to building?**
You would likely have (1) **under-built RBAC** (especially **ADMIN** and nurse boundaries), (2) **merged labs and vitals** in one tool and lost a permission boundary the PRD treats as safety-relevant, (3) **skipped explicit verification / degradation contracts** because "we'll add safety later," and (4) **underestimated operational unknowns** (FHIR latency, `Observation.category` consistency, Langfuse hosting vs HIPAA narrative).

**How did the audit change your AI integration plan?**
It **forced markdown authority** over Word exports, aligned **`USERS.md`** / RBAC narrative to **PRD Feature 8**, and made **fork vs in-repo scaffold** scope explicit in [`.planning/AI-ARCHITECTURE.md`](.planning/AI-ARCHITECTURE.md) and [`.planning/ROADMAP.md`](.planning/ROADMAP.md) so the AI layer is not oversold as "fully executable" before OpenEMR integration work exists.

---

### Your Architecture

**Why did you design the verification layer the way you did?**
Verification is **programmatic first** (deterministic, testable) inside a **retrieve → generate → verify** loop with **bounded retry** (`MAX_VERIFY_RETRIES` in [`agent/runtime/rgv_pipeline.py`](agent/runtime/rgv_pipeline.py)): one failed verify pass can trigger a **single** re-generation, then the pipeline **stops** and returns text with **`verified: false`** rather than looping or silently succeeding. That matches the clinical bar "**don't pretend you proved it**." The scaffold verifier is intentionally simple; the **fork** owns richer **grounding + domain rules** while this repo locks the **HTTP contract** (`verified`, `verification_notes`, `verify_retry_count` on [`ChatResponse`](agent/http/schemas.py)).

**What does your agent do when a tool fails or a record is missing?**
Today's behavior is **layered**:
- **RBAC / policy "tool not allowed"** → refusal with explicit role + tool naming and structured logs.
- **OpenEMR session / HTTP failure** → **`OpenEMRAuthError`** mapped to **401** with structured `detail` (no silent downgrade to "guest").
- **Reranker fallback** → `applied=False` with explicit reason (`cohere_api_key_unset`, `cohere_sdk_missing`, `empty_corpus`); base BM25 + embeddings still serve results.
- **Scaffold verify** with missing retrieve payload → verify fails; bounded retry may recover; else **`verified: false`** with notes.
- **Real FHIR tool failures** are **fork responsibilities**—the architecture reserves explicit refusal / "insufficient data" paths rather than hallucination.

**Where are the trust boundaries in your system, and how are they enforced?**
1. **OpenEMR session boundary** — every agent turn starts from validated **session cookies** (PHP probe) and/or **Bearer** (`/apis/{site}/api/user`), or a **demo** role when explicitly enabled; enforced in [`agent/http/deps.py`](agent/http/deps.py) + [`agent/access/openemr_auth.py`](agent/access/openemr_auth.py).
2. **Role → tool boundary (RBAC)** — enforced before clinical retrieval in the agent layer per [`USERS.md`](USERS.md) Part 2 / `rbac.py`.
3. **Generation → user boundary** — verification gate + explicit **`verified`** bit; enforced in RGV pipeline + response schema.
4. **Logging boundary** — structured `agent_event` lines must not echo raw tokens; PHI kept out by architectural redaction (allow-list).

---

### Your Evaluation

**What does your eval suite test that a happy-path demo would not reveal?**
It stress-tests **boolean-rubric pass/fail** across **50 golden cases + 1 poison**, **auth and misuse** (missing / wrong headers, OpenEMR misconfiguration), **RBAC denials** (forbidden tool paths with logging contracts), **RGV ordering and bounded retry**, **verify exhaustion** (`verified: false` after retries), **HTTP validation** (422 on empty chat fields), **OpenEMR JSON edge cases** via httpx mocks, **attachment extraction shape**, **reranker fallback paths**, and **observability fields** on log records.

**What did you find when you ran it?**
On a typical run the suite reports **~338 passed** (**317 unit + 21 chat-route integration**) plus **2/2 live graph**. **Finding:** the contracts hold under test; eval gate stays inside the 5pp regression budget; the poison case is correctly flagged.

**What would you add to it next?**
- **Fixture-backed FHIR** golden files per role (read-only) with expected retrieve snapshots.
- **Adversarial prompts** (injection, cross-patient ID attempts) tied to USERS use cases.
- **SLO tests** (p95 retrieve + generate) behind a Render staging gate.
- **Centralized PHI scrubber** test path covering structured + free-text fields.

---

### Production Thinking

**How would you scale this to a 500-bed hospital with 300 concurrent clinical users?**
Horizontally scale **stateless agent** replicas behind Render's load balancer (Standard or Pro plan); add **per-tenant / per-department rate limits** and **circuit breakers** to OpenEMR FHIR; use **read replicas or cached FHIR bundles** for hot chart slices; **shard** observability to a queryable backend; separate **interactive** chat from **batch** jobs (summarization queues). LocalFactsStore would migrate from JSONL on a paid Render disk to a managed Postgres before that point.

**What would you need to change before you'd be comfortable with a real physician relying on this?**
Ship **record-backed attribution**, **clinically reviewed verify rules**, **SLO + on-call** playbooks, **malpractice / compliance sign-off**, **human-in-the-loop** default for high-risk classes, **centralized PHI scrubber on the trace path** (the one remaining observability gap), and **proven rollback** (feature flag / kill switch).

**What failure mode worries you most, and why?**
**Silent wrong medical "fact" presented as trustworthy**—because verification and UI copy can be misread as "the system checked it" even when `verified` is false. A close second is **privilege escalation through the copilot**—RBAC mistakes are subtle and high-impact.

---

### W2 Deltas

**Why pivot to LocalFactsStore (ADR-006 amendment) instead of a real DB?**
The W2 surface needed durable-enough fact persistence across turns without standing up a separate Postgres or paying for an additional Render service. JSONL under `data/facts/` is **explicit about its tradeoff**: ephemeral on Render's free tier (resets per deploy), durable when promoted to a paid disk. The store is a **swappable interface**, not a hard dependency — the migration to managed DB is a one-class change, not a rewrite. Documenting it as a pivot (rather than a "permanent" choice) keeps the option open.

**What were the Render migration tradeoffs vs Fly.io?**
Render gave us **blueprint-driven deploy** (`render.yaml` as source of truth), managed TLS, private networking for the MariaDB service, and a clearer 4-service topology in `virginia` region. Fly was cheaper at the agent's "always-on shared-cpu-1x" shape, but click-ops drift on Fly was **costing us debug time** every time secrets or routes changed. Fly toml files are **kept as rollback artifacts** — zero-cost insurance — but Render is canonical. The dollar delta (~$47.50 Render vs ~$10–15 minimal Fly) buys deterministic deploys.

**What happens when the reranker is unavailable?**
The reranker is **fail-open** with explicit reasons: `COHERE_API_KEY` unset → `applied=False, reason="cohere_api_key_unset"`; SDK missing → `cohere_sdk_missing`; empty corpus → `empty_corpus`. Base BM25 + embeddings still produce ranked results, so an outage at Cohere does **not** take the agent down. The `applied` flag and reason are surfaced on the retrieve event so degraded runs are observable, not silent. ADR-004 makes this contract explicit.

---

## 10.5 Surprise + Ambitious challenges

**Surprise + Ambitious** scope is delivered as a **patient-dashboard SPA + BFF** sitting alongside the chat UI and agent service. Tracking docs: [`migration.md`](migration.md) and [`PATIENT_DASHBOARD_MIGRATION.md`](PATIENT_DASHBOARD_MIGRATION.md).

| Track | Status | Where it lives |
| --- | --- | --- |
| **R6 — Patient dashboard SPA** | Delivered: React + Vite SPA reading from BFF; supports demographics / labs / vitals / meds / allergies tabs with role-aware visibility | `chat-ui/` (or sibling SPA dir per `PATIENT_DASHBOARD_MIGRATION.md`) |
| **R7 — BFF endpoints** | Delivered: agent-side BFF routes that adapt FHIR/CSV tool responses to dashboard-shaped JSON | [`agent/http/routes_dashboard.py`](agent/http/routes_dashboard.py) (or equivalent) |
| **R8 — Auth re-use** | Delivered: dashboard reuses the same three auth modes as `/agent/chat` (Cookie, Bearer, demo bypass); no second login | Same `agent/access/openemr_auth.py` path |
| **F1 — Framework defense** | Delivered: framework choice (React + Vite + FastAPI BFF) defended in [`migration.md`](migration.md) against "why not server-rendered" and "why not OpenEMR-native PHP" alternatives | [`migration.md`](migration.md), [`PATIENT_DASHBOARD_MIGRATION.md`](PATIENT_DASHBOARD_MIGRATION.md) |

The BFF is intentionally a **thin adapter** — it does not duplicate RBAC or verification logic; it calls the same agent tools. That keeps the trust boundaries (§3) intact.

---

## 11. How to refresh this document

1. Run `python -m pytest agent/tests deploy/tests -q` and note **passed / skipped**.
2. Re-read [`.planning/STATE.md`](.planning/STATE.md) and [`.planning/ROADMAP.md`](.planning/ROADMAP.md) for phase completion.
3. Update **§5 Evaluation** counts and **[`EVAL.md`](EVAL.md)** if files under `eval/golden/` or `agent/tests/` change.
4. If **users/use cases** change, edit [`USERS.md`](USERS.md) Part 1 first, then summarize here.
5. If **dependencies or platforms** change, update **§2** and `requirements.txt` / `deploy/requirements-agent.txt` / `chat-ui/package.json` pointers.
6. If **audit findings, architecture behavior, or eval results** change materially, revise **§10** so spoken answers match evidence.
7. If the **Surprise + Ambitious** scope evolves, revise **§10.5** and the linked migration docs.
8. Append **§ Revision history** with date and one-line summary.

---

## Revision history

| Date | Changes |
| --- | --- |
| 2026-05-02 | Initial `PROJECT-SHOWCASE.md`: architecture, users, eval, cost, observability, hygiene pointers; living-doc process. |
| 2026-05-02 | Added **§2 Tools, software, and platforms** (stack tables + rationale); renumbered sections; refresh checklist includes stack updates. |
| 2026-05-02 | Added **§10 Interview-style Q&A** (audit, architecture, evaluation, production thinking); **§11** refresh checklist. |
| 2026-05-02 | Documented **synthetic CSV fixtures** (`fixtures/sample-patients/`), validation script, gitignored `local/`, README + showcase hygiene links. |
| 2026-05-03 | **§11:** Refresh checklist ties evaluation counts to [`EVAL.md`](EVAL.md) when `agent/tests/eval/` changes. |
| 2026-05-02 | Nondisruptive backlog: `CHANGELOG.md`, `MAINTAINERS` routing, `CONTRIBUTING` synthetic data note, pre-commit fixture quick hook, GitHub/GitLab manual full FK jobs, fixture header tests, `deploy/README-fly-agent` link to fixtures. |
| 2026-05-09 | Refresh for Week 2 Final: Render replaces Fly.io across the stack, gpt-4o-mini documented as primary VLM, observability/persistence/reranker/deploy hardening narratives updated, Surprise + Ambitious sections added. |
