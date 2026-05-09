# AUDIT.md — Week 2 Final Documentation & Hardening Audit

**Date:** 2026-05-09
**Audit version:** v2.0
**Scope:** Documentation consistency across the W2 Final repo, plus a hardening audit covering the four engineering focus areas:
1. Observability (event taxonomy, trace fields, Prometheus metrics, PHI scrubbing, cost ledger)
2. Persistence and retrieval edge cases (corpus, secrets, dedup, retry, FHIR fallback, body-size, schema)
3. Reranker fallback (Cohere Rerank v3 → graceful degradation)
4. Deployment flow (Render, Apache proxy, prewarm, body limit, ephemeral disk)

**Replaces:** v1.3 (2026-05-03). v1.3 was a design-time audit on Word/markdown PRD-drift and is no longer load-bearing. Archived to `AUDIT_V2.md`.

**Auditor:** Self-audit, solo build.

---

## 1. Executive summary

This document captures the closing-week audit for AgentForge Clinical Co-Pilot. Two parallel concerns drive the audit: (a) keeping the documentation surface honest about what shipped, and (b) verifying that the four hardening focus areas have evidence behind the architecture claims.

**Documentation drift.** The dominant drift across the repo was Fly.io residue. The platform migrated mid-week from Fly.io to Render across all four services:

- `clinical-copilot-4kwb` (OpenEMR, public)
- `clinical-agent-vsn0` (FastAPI agent + dashboard BFF, public)
- `clinical-chat-ui` (chat UI SPA, public)
- `clinical-copilot-db` (private MariaDB)

All four are in Render's `virginia` region. Top-level docs — `W2_ARCHITECTURE.md`, `AI-COST-ANALYSIS.md`, `PROJECT-SHOWCASE.md` — were anchored to Fly.io tables, fly-machine pricing, and `fly.toml` references. All have been re-anchored to `render.yaml` as the deploy source of truth, with `fly.toml` retained only as a rollback artifact. `deploy/docs/render-migration.md` documents the migration.

The second documentation finding was VLM ambiguity. The architecture document and ingestion flow originally listed Qwen2-VL as the primary VLM. The shipped system uses OpenAI `gpt-4o-mini`. Qwen2-VL is preserved in docs as an alternative-only path with a clear callout; the primary VLM is now consistently named everywhere a VLM is invoked or budgeted (cost analysis, ingestion flow, ADR-003).

**Engineering judgment story.** The load-bearing engineering judgment story for the week is the LocalFactsStore pivot. Three independent write paths into OpenEMR (FHIR `POST`, `system/*.write` OAuth scope, OAuth password grant) were each rejected by the deployed instance after roughly 10 hours of probing. ADR-006 was amended on 2026-05-06 to default the facts backend to a local JSONL store under `data/facts/{patient_segment}/{turn_segment}.jsonl`, with `OpenEmrFhirWriter` retained dormant behind `AGENT_FACTS_BACKEND=fhir` for any deployment that does not have the same write-lock posture.

**Hardening posture.** The four hardening areas are wired with evidence. Observability is the strongest (8 Prometheus counters, stable event taxonomy, per-turn cost ledger) with one open gap on a centralized PHI scrubber on the global trace. Persistence/retrieval is wired across 11 edge cases with one gap on multi-instance retrieval. Reranker fallback covers three documented reasons cleanly with one open gap on the API-error path. Deployment flow has body-limit middleware, Apache `ProxyTimeout 120`, prewarm, and a clean 413 path; the open gap is `data/facts/` ephemerality on Render's free tier.

Three open gaps are codified below as **AUD-OBS-1**, **AUD-RAG-1**, **AUD-DEPL-1**. None block submission; all are cheap to close in a follow-up week.

---

## 2. Documentation drift findings

### 2.1 Findings table

| ID | File | Drift observed | Action taken | Status |
|---|---|---|---|---|
| DOC-1 | `W2_ARCHITECTURE.md` | Deployment posture section described Fly.io machines + `fly.toml`; ingestion flow + diagram listed Qwen2-VL as the primary VLM. | Rewrote deployment posture to anchor on Render services + `render.yaml`. Replaced Qwen2-VL primary with `gpt-4o-mini`; demoted Qwen2-VL to alternative-only callout. | Resolved |
| DOC-2 | `AI-COST-ANALYSIS.md` | All cost tables anchored to Fly.io machine-hour pricing; envelope examples used fly machine SKUs. | Re-anchored to Render service-hour pricing with the four `clinical-*` services named. Per-extraction `$0.0058` envelope reflects the 2026-05-05 deployed smoke. Per-turn `$0.00577` from the 2026-05-07 smoke. | Resolved |
| DOC-3 | `PROJECT-SHOWCASE.md` | File titled `Week1 Project Showcase`; stack table listed Fly.io. | Retitled to `Week 2 Final — Project Showcase`. Stack table replaced with Render services + their public URLs. | Resolved |
| DOC-4 | `SUBMISSION.md` | Light on the by-the-end-of-week PRD checklist and on the Surprise/Ambitious deliverable lists. | Expanded to cover the full PRD submission grid plus Surprise R6/R7/R8/F1 items and the Ambitious calendar handoff. Added pointer to `migration.md`. | Resolved |
| DOC-5 | `deploy/docs/architecture-defense.md` | Test-count claims drifted (mentioned `~20` tests; actual at audit time is 27 unit + 13 integration files). | Updated counts to actual: 27 unit, 13 integration, 50 golden eval cases, 1 poison case, 19 unit tests on the eval-gate logic. | Resolved |
| DOC-6 | `PATIENT_DASHBOARD_MIGRATION.md` | Too thin to function as a stand-alone framework defense for a solo grader. | Expanded to cover SPA framework choice (React+TS+Vite), BFF rationale, the OAuth client-type discovery beat (3 dynamic-registration probes rejected for PKCE public client), and the FHIR write-lock pivot. Renamed to `migration.md` for the dashboard route. | Resolved |
| DOC-7 | `AUDIT.md` (this file, v1.3) | v1.3 was a design-time audit on Word vs markdown PRD consistency. Out of scope for the final hardening audit. | Replaced wholesale with this v2.0. v1.3 archived in `AUDIT_V2.md` for historical reference. | Resolved |
| DOC-8 | `deploy/docs/demo-script.md` | Original script ran ~4:30 and did not cover the Surprise dashboard or the Ambitious calendar handoff. | Rewrote to ~6:00 with five flows + two new flows (dashboard, calendar handoff) and explicit "why this tool / what failed" beats. | Resolved |
| DOC-9 | `deploy/docs/demo-rubric-walkthrough.md` | Did not cover the Surprise + Ambitious tracks deeply, and lacked an observability/metrics step and a reranker-fallback step. | Rewrote with 11 numbered steps, including dashboard, `/agent/metrics` curl, reranker-fallback experiment, and a final rubric-to-step index table. | Resolved |
| DOC-10 | `deploy/docs/render-migration.md` | Already accurate; spot-checked. | No action. | OK |
| DOC-11 | `docs/PHI-LOGGING-POLICY.md` | Already accurate; referenced from observability tests. | No action. | OK |
| DOC-12 | `CHANGELOG.md` | Not updated for the LocalFactsStore pivot. | Added 2026-05-06 entry referencing ADR-006 amendment. | Resolved |

### 2.2 Naming consistency sweep

The following terms were normalized across all docs:

| Term | Canonical form | Notes |
|---|---|---|
| Primary VLM | `gpt-4o-mini` | Qwen2-VL is alternative-only |
| Reranker | Cohere Rerank v3 (`rerank-english-v3.0`) | Free-tier OK for dev |
| Facts backend | `LocalFactsStore` (default), `OpenEmrFhirWriter` (dormant) | Switched by `AGENT_FACTS_BACKEND` |
| Deploy platform | Render (`virginia`) | Fly.io retained only for rollback |
| Agent service | `clinical-agent-vsn0` | Public URL: `https://clinical-agent-vsn0.onrender.com` |
| Dashboard route | `/dashboard/` on `clinical-agent-vsn0` | BFF + SPA bundle served from agent |
| OpenEMR service | `clinical-copilot-4kwb` | Public, internal `client_secret_post` token endpoint |
| Chat UI | `clinical-chat-ui` | Public, separate service |
| DB | `clinical-copilot-db` | Private, MariaDB |

---

## 3. Observability hardening audit

### 3.1 Status table

| Concern | Status | Evidence | Residual risk |
|---|---|---|---|
| Stable event taxonomy | Wired | `agent/observability/taxonomy.py` defines event-type constants used across handlers/tools/workers. Tests in `agent/tests/integration/test_agent_limits_and_observability.py` assert taxonomy keys appear on traces. | Low. New event types must route through this module to stay stable. |
| Per-turn trace fields (`turn_id`, `patient_id`, `tool`, `latency_ms`, `tokens`, `cost`) | Wired | Each chat response carries `cost_envelope` and per-tool `extraction_summaries`; trace block includes `RETRIEVAL TRACE` with rerank applied/skipped state. | Low. Schema fields are validated by the ingestion path. |
| Prometheus metrics surface | Wired | `/agent/metrics` exposes 8 counters (see 3.2 below). | Low. No Grafana wiring shipped (deferred — see closing recommendations). |
| PHI scrubbing on logs | Partial | `docs/PHI-LOGGING-POLICY.md` codifies allowed fields. Worker logs and trace ingestion drop body content; integration test asserts no PHI in logs over the smoke corpus. | **AUD-OBS-1 (open)** — there is no centralized regex/entity scrubber on the global trace. Today, scrubbing is per-call-site. Recommend a single `scrub_event(event)` choke point. |
| Cost ledger | Wired | Every chat response has `cost_envelope` with input/output tokens and dollar cost. Per-extraction cost surfaces under `EXTRACTION SUMMARIES` in the smoke-script output. | Low. Cost envelope is asserted by the eval gate. |

### 3.2 Prometheus counter inventory

The agent exposes exactly 8 counters at `/agent/metrics`. Each is incremented at a single call site, which keeps the metric semantics stable.

| Counter | Where incremented | What it measures |
|---|---|---|
| `chat_turns_total` | Top of `/agent/chat` handler | Total chat turns served (success or failure) |
| `tool_refusals_total` | Supervisor refusal branch | Times the supervisor refused a tool call |
| `verify_failures_total` | Schema validator | Output schema validation failures |
| `rgv_degraded_total` | RGV path | Times RGV could not produce a fact (e.g., no chart context) |
| `category_boundary_flags_total` | Eval scoring path | Eval-time category boundary flags |
| `openemr_auth_failures_total` | OpenEMR client | OAuth or session failures against OpenEMR |
| `openemr_misconfiguration_total` | OpenEMR client | Misconfigured base URL / scope / client type |
| `client_missing_credentials_total` | Top of any external client | Missing `OPENAI_API_KEY` / `COHERE_API_KEY` etc. |

### 3.3 Trace field schema (per turn)

Every chat response carries:

- `turn_id`, `conversation_id`, `patient_id` (when applicable)
- `cost_envelope`: `{input_tokens, output_tokens, cost_usd, model}`
- `extraction_summaries`: list of `{tool, ok, cost_usd, latency_ms, fields_extracted}`
- `evidence_citations`: list of `{kind, locator, snippet_id}`
- `retrieval_trace`: `{bm25_top_n, dense_top_n, rrf_k, rerank: {applied, reason?, model?, top_k}}`

### 3.4 Open observability gaps

- **AUD-OBS-1** — Centralized PHI scrubber on the global trace ingestion path.
  - Severity: medium.
  - Workaround in place: per-site scrubbing + the integration test that asserts no PHI in logs over the smoke corpus.
  - Recommended fix: introduce `agent/observability/scrubber.py` with a single `scrub_event(event)` function, and route all trace writers through it. Effort: ~half day.
  - Blocking real-PHI deployments; not blocking demo.

---

## 4. Persistence and retrieval edge-case audit

### 4.1 Edge case matrix

| Edge case | Status | Action / evidence |
|---|---|---|
| Empty corpus | Tested | `agent/rag/retrieve.py::retrieve_with_trace` returns no candidates; reranker returns `applied=False, reason="empty_corpus"`. Unit-tested. |
| Missing `OPENAI_API_KEY` for embeddings | Tested | Embedding path raises a typed config error caught upstream; surfaced as `client_missing_credentials_total` increment. |
| Missing `COHERE_API_KEY` | Tested | Reranker returns `applied=False, reason="cohere_api_key_unset"`. Smoke continues with the BM25+dense top-5 stage. |
| Cohere SDK missing | Tested | Reranker returns `applied=False, reason="cohere_sdk_missing"`. |
| Attachment dedup on re-route | Tested | `agent/runtime/workers.py::extract_and_store` keys dedup on `original_key = document_reference_id or file_ref`. Multi-route to the same file no longer double-extracts. |
| Extraction retry exhaustion | Wired | OpenAI SDK retries on 408/409/429/5xx; `_DEFAULT_MAX_RETRIES = 3` in the VLM client. Beyond that, the extraction surfaces a typed failure that the supervisor handles as a tool refusal. |
| FHIR write-lock fallback to `LocalFactsStore` | Wired | `default_fhir_client()` in `agent/tools/attach_and_extract.py` tries the FHIR client first and falls back on `OpenEMRNotConfigured`. ADR-006 amendment documents the pivot. |
| JSONL append on multi-write | Tested | `LocalFactsStore` writes JSONL under `data/facts/{patient_segment}/{turn_segment}.jsonl`. Append-only; tested for two writes within one turn. |
| Body-size 413 | Tested | `agent/http/middleware_body_limit.py` rejects with HTTP 413 above `AGENT_MAX_BODY_BYTES` (default 256 KB = 256000 bytes). Integration test asserts the response code and a clean error envelope. |
| Malformed VLM JSON | Tested | Schema validator rejects with structured `ValidationError`. Counted in `verify_failures_total`. |
| Schema validation field drop | Tested | Pydantic models (`lab_pdf`, `intake_form`, `citations`, `common`, `envelope`) reject unknown fields by default (`extra = "forbid"`). |
| Render disk ephemeral | Acknowledged gap | **AUD-DEPL-1 (open)** — `data/facts/` lives on the service's filesystem, which is ephemeral on Render's free tier. Each deploy resets the directory. Acceptable for the demo (Synthea seeds, no real PHI). For real deployments, attach a Render persistent disk. |
| Multi-instance retrieval consistency | Not tested | Single-instance demo. No horizontal-scale test. Documented as a known limit. |

### 4.2 Retrieval pipeline shape

Single canonical pipeline in `agent/rag/retrieve.py::retrieve_with_trace`:

1. BM25 top-20 from in-memory index
2. Dense top-20 from embeddings (OpenAI)
3. RRF fusion with `k=60` → top-5
4. Cohere Rerank v3 (`rerank-english-v3.0`) on the top-5 → top-3
5. Final top-3 returned with a trace record

Each stage is observable: trace records the count at each stage and the rerank `applied` flag.

### 4.3 Persistence backend selection

- Default: `LocalFactsStore` writing JSONL under `data/facts/{patient_segment}/{turn_segment}.jsonl`.
- Alt: `OpenEmrFhirWriter` behind `AGENT_FACTS_BACKEND=fhir`. Dormant in current deployment because the OpenEMR instance write-locks at three layers (see §6 ADR-006 amendment).
- Selection happens in `default_fhir_client()`. FHIR client is attempted first; on `OpenEMRNotConfigured` it falls back to `LocalFactsStore`. The error type is the contract.

---

## 5. Reranker fallback hardening audit

### 5.1 Documented fallback reasons

The reranker has three documented fallback reasons and one untested error path.

| Reason | Where set | Unit-tested? | Test |
|---|---|---|---|
| `cohere_api_key_unset` | `retrieve.py::retrieve_with_trace` (env check) | Yes | `agent/tests/unit/test_retrieve_*` |
| `cohere_sdk_missing` | `retrieve.py::retrieve_with_trace` (import guard) | Yes | `agent/tests/unit/test_retrieve_*` |
| `empty_corpus` | `retrieve.py::retrieve_with_trace` (length check) | Yes | `agent/tests/unit/test_retrieve_*` |
| API call raises (timeout, 5xx, 401) | Should fall back, not propagate | **No (open)** | See AUD-RAG-1 |

### 5.2 Behavior under fallback

When the reranker returns `applied=False`, the pipeline takes the BM25+dense+RRF top-5 (un-reranked) and trims to top-3 by RRF score. The chat response still flows; the only observable difference is in `RETRIEVAL TRACE.rerank.applied = false` and the `reason` field. The smoke-script output reflects this clearly.

### 5.3 Open reranker gaps

- **AUD-RAG-1** — The API-error path is not unit-tested as falling back vs raising.
  - Severity: medium.
  - Workaround: the call is in a try/except that downgrades to `applied=False, reason="rerank_api_error"`, but no test proves it.
  - Recommended fix: add a unit test that mocks the Cohere client to raise and asserts `applied=False` with the expected reason. Effort: ~1 hour.

---

## 6. Deployment flow hardening audit

### 6.1 Status table

| Concern | Status | Evidence |
|---|---|---|
| Request body limit | Wired | `agent/http/middleware_body_limit.py`; default `AGENT_MAX_BODY_BYTES=256000`. Returns clean HTTP 413 above the limit. |
| Upstream proxy timeout | Wired | Apache `ProxyTimeout 120` set in `deploy/openemr_wrapper.sh`. Default 60s would 502 mid-extraction. |
| Prewarm | Wired | `scripts/prewarm_demo.py` warms the Render free-tier dyno before the demo. Cold-start otherwise adds 10–30s. |
| Body-413 path | Tested | Asserted in `agent/tests/integration/test_agent_limits_and_observability.py`. |
| FHIR fallback on misconfiguration | Wired | `default_fhir_client()` falls back to `LocalFactsStore` on `OpenEMRNotConfigured`. |
| Render disk ephemeral on free tier | Acknowledged | See AUD-DEPL-1. |
| Dual-push (GitLab origin, GitHub for Render) | Wired | `origin` = GitLab (Gauntlet submission); GitHub mirror watched by Render. |
| `render.yaml` as deploy source of truth | Wired | All four services declared in the blueprint. |
| `fly.toml` retained for rollback | Wired | Kept in repo, not active. Documented in `deploy/docs/render-migration.md`. |

### 6.2 ADR-006 amendment summary

- **2026-05-06.** Three independent OpenEMR write paths were probed and rejected:
  1. **FHIR `POST`** to `/fhir/<Resource>` returned HTTP 404 across `Observation`, `Condition`, `MedicationRequest`. Endpoint disabled at the deployed instance level.
  2. **`system/*.write` OAuth scope** was rejected with `invalid_scope` at the token endpoint regardless of client type.
  3. **OAuth password grant** was disabled at the server level. Confidential client + auth_code + PKCE is the only working flow; that flow does not authorize writes.
- **Decision.** Default `AGENT_FACTS_BACKEND` to `local` and write JSONL under `data/facts/`. Retain `OpenEmrFhirWriter` as a dormant backend for any deployment where the write-lock posture differs.
- **Effort spent before pivot.** ~10 hours probing, including 3 dynamic-registration attempts and a full read of the OpenEMR token endpoint behavior.

### 6.3 Open deployment gaps

- **AUD-DEPL-1** — `data/facts/` is ephemeral on Render's free tier.
  - Severity: low for the demo (no real PHI), high for any operator who reuses the blueprint with real data.
  - Recommended fix: attach a Render persistent disk to the agent service in `render.yaml` for any non-demo deployment. Effort: a `disk:` block in the blueprint + a one-paragraph doc note.

---

## 7. By-the-end-of-the-week deliverables verification

This section verifies the full PRD submission grid plus the Surprise R6/R7/R8/F1 items and the Ambitious calendar handoff. Demo video is explicitly out of scope per user instruction.

### 7.1 Core PRD deliverables

| Deliverable | Status | Where it lives |
|---|---|---|
| Authentication (OAuth2/OIDC) | Done | BFF in `agent/http/routes_dashboard.py`. Confidential client + auth_code + PKCE; cookie-based session. |
| Patient header (R6) | Done | `patient-dashboard/src/components/PatientHeader.tsx`. |
| 5 clinical cards (R7) — Allergies | Done | `patient-dashboard/src/components/cards/AllergiesCard.tsx` |
| 5 clinical cards (R7) — Conditions (Problem List) | Done | `patient-dashboard/src/components/cards/ConditionsCard.tsx` |
| 5 clinical cards (R7) — Medications | Done | `patient-dashboard/src/components/cards/MedicationsCard.tsx` |
| 5 clinical cards (R7) — Prescriptions | Done | `patient-dashboard/src/components/cards/PrescriptionsCard.tsx` |
| 5 clinical cards (R7) — CareTeam | Done | `patient-dashboard/src/components/cards/CareTeamCard.tsx` |
| One additional section (R8) | Done | Upcoming Appointments — `patient-dashboard/src/components/cards/UpcomingAppointmentsCard.tsx`. |
| Migration / framework defense | Done | `migration.md` (formerly `PATIENT_DASHBOARD_MIGRATION.md`). |
| GitLab repo with deployed link + env doc | Done | GitLab origin = submission; Render URLs in `PROJECT-SHOWCASE.md`; `.env.example` covers all required vars. |
| `W2_ARCHITECTURE.md` | Done | Refreshed to Render + `gpt-4o-mini`. |
| Pydantic/Zod schemas + validation tests | Done | `agent/schemas/{lab_pdf,intake_form,citations,common,envelope}.py` + parallel Zod shapes in `chat-ui/`. |
| 50-case eval dataset | Done | `eval/golden/*.json` — 50 cases. |
| 1 poison case | Done | `eval/poison/poison-extraction-impossible-001.json`. |
| PR-blocking CI gate | Done | `.gitlab-ci.yml` jobs `eval-gate` and `poison-canary`. 19 unit tests on the gate logic in `agent/tests/unit/test_score_run_gate.py`. |
| Cost-and-latency report | Done | `AI-COST-ANALYSIS.md`; per-turn `extraction_cost_usd` on every chat response. |
| Deployed app | Done | Render — `clinical-agent-vsn0`, `clinical-chat-ui`, `clinical-copilot-4kwb`, `clinical-copilot-db`. |
| Demo video | Pending recording | Out of scope for this audit per user instruction. |

### 7.2 Surprise challenge — Patient Dashboard

| Item | Status | Where |
|---|---|---|
| SPA shell | Done | `patient-dashboard/src/` (React + TS + Vite). |
| BFF for OAuth + FHIR | Done | `agent/http/routes_dashboard.py`. |
| Live URL | Done | `https://clinical-agent-vsn0.onrender.com/dashboard/`. |
| Patient picker (~117 patients) | Done | `PatientPicker.tsx`. |
| Empty-state honesty | Done | Cards render explicit empty messages where Synthea seeds have no data. |
| Migration framework defense | Done | `migration.md` covers the React+TS+Vite choice and the BFF rationale. |

### 7.3 Ambitious challenge — Calendar handoff

| Item | Status | Where |
|---|---|---|
| On-Call scheduling card | Done | `patient-dashboard/src/components/OnCallSchedulingCard.tsx`. |
| Legacy nav handoff | Done | `LegacyNavCard.tsx`. |
| Why guided handoff (not API write) | Documented | ADR-006 amendment — FHIR `POST` 404 + `system/*.write` invalid_scope + OAuth password grant disabled at server. |

### 7.4 Smoke-test evidence

| Date | Result | Latency | Per-turn extraction cost | Notes |
|---|---|---|---|---|
| 2026-05-05 | HTTP 200, 10 lab results, 2 abnormal | 42.7s wall clock | $0.0058 | Cold start included |
| 2026-05-07 | HTTP 200, 10 results | — | $0.00577 | After prewarm |

### 7.5 Test counts

| Layer | Count |
|---|---|
| Unit-test files | 27 |
| Integration-test files | 13 |
| Golden eval cases | 50 |
| Poison cases | 1 |
| Eval-gate unit tests | 19 |

---

## 8. Closing recommendations (prioritized)

1. **AUD-OBS-1 — centralized PHI scrubber on the global trace.** Single `scrub_event(event)` choke point in `agent/observability/scrubber.py`, route all trace writers through it. Effort: ~half day. Blocking real-PHI deployments; not blocking demo.
2. **AUD-RAG-1 — unit-test the Cohere API-error fallback path.** Mock the client to raise, assert `applied=False, reason="rerank_api_error"`. Effort: ~1 hour.
3. **AUD-DEPL-1 — attach a Render persistent disk to the agent service** in `render.yaml` for any deployment that writes real PHI. The free-tier ephemeral filesystem is acceptable for the Synthea demo, not for production. Effort: a `disk:` block in the blueprint + a one-paragraph doc note.
4. **Grafana dashboard wired to `/agent/metrics`.** All 8 counters are exposed; the dashboard is deferred. Not blocking submission. Effort: a few hours when revisited.
5. **Multi-instance retrieval consistency test.** Documented as a known limit. Not blocking single-instance demo. Effort: an integration harness behind a marker.

---

## 9. Audit history

| Date | Version | Note |
|---|---|---|
| 2026-05-09 | v2.0 | Replaces v1.3. Pivots audit scope from Word/markdown PRD drift to W2 Final hardening + documentation consistency. Codifies the four open gaps (AUD-OBS-1, AUD-RAG-1, AUD-DEPL-1, plus deferred Grafana). |
| 2026-05-03 | v1.3 | Design-time audit: Word vs markdown PRD consistency. Archived to `AUDIT_V2.md`. |
| 2026-05-02 | v1.2 | Initial PRD-drift audit (pre-Render-migration). |

---
