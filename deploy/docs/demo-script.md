# Demo Script — AgentForge Clinical Co-Pilot (Week 2 Final)

**Target runtime:** ~6:00 (longer than the prior 4:30 cut because this version covers Surprise + Ambitious tracks).
**Audience:** Grader. Senior-engineer framing — every tool choice and every issue encountered is called out as it happens.
**Assumes:** Render services pre-warmed, two browser tabs open (chat UI + dashboard), one terminal for the smoke script, one PDF fixture (`eval/fixtures/lab_pdf_sample.pdf`) on disk.

---

## Pre-flight checklist

1. Run `python scripts/prewarm_demo.py` against the deployed agent. Render free-tier cold-start adds 10–30s otherwise; prewarm puts the demo on warm dyno time.
2. Tabs open:
   - `https://clinical-chat-ui.onrender.com` (chat UI)
   - `https://clinical-agent-sl9y.onrender.com/dashboard/` (patient dashboard SPA)
3. Terminal at repo root with `.venv` activated and `.env` loaded.
4. Lab PDF fixture: `eval/fixtures/lab_pdf_sample.pdf`. Intake form fixture: `eval/fixtures/intake_form_sample.pdf`.
5. Confirm `curl https://clinical-agent-sl9y.onrender.com/agent/health` returns 200.

---

## 0:00–0:30 — Hook

> "AgentForge Clinical Co-Pilot. Solo build, four Render services, multi-agent supervisor over LangGraph, RAG over the chart, VLM extraction over uploaded PDFs, FHIR-backed dashboard, and a 50-case eval gate that blocks PRs. Six minutes — three core flows plus the Surprise patient dashboard and the Ambitious calendar handoff."

Open with the architecture diagram on screen for two beats so the grader has the shape in their head before the live demo.

---

## 0:30–1:30 — Flow 1: Chart-grounded conversation (Maurice, RBAC, RGV)

**Action.** In chat UI, sign in as the clinician role. Pick patient *Maurice*. Ask: *"What was Maurice's last A1c and when was it taken?"*

**Beats to call out.**
- Supervisor decides between `retrieve_chart`, `attach_and_extract`, and answer-direct. For a chart question with no upload, it routes to retrieval.
- Retrieval returns top-3 with a citation block.
- The answer cites the chart fact, not a free-form recall.
- RGV (response-grounded validation) is the verifier that holds the answer to its citation. If the citation does not contain the fact, RGV degrades the answer rather than letting an unsupported claim through. Counter: `rgv_degraded_total`.
- RBAC: switch to a non-clinician role and re-ask. The agent refuses cleanly; counter `tool_refusals_total` increments.

**Why these tools.**
- **LangGraph as supervisor.** Inspectable state, deterministic `decide()`, pointer-state hops bounded at 6 per turn. Picked over a free-form ReAct loop because graders need to see the route, not infer it.
- **BM25 + dense + RRF + Cohere Rerank v3.** BM25 catches exact medical-code matches; dense catches paraphrase. RRF (`k=60`) fuses them without tuning a learned mixer. Cohere Rerank v3 adds a cross-encoder relevance signal that RRF cannot capture; the free tier covers dev usage and the path falls back gracefully if the key is missing.

**Issue encountered.**
- Retrieval initially under-ranked numeric labs because BM25 tokenizes `7.2%` poorly. Fix was the dense leg + reranker — dense embedding handles the value-context, rerank pulls the right snippet to top-1.

---

## 1:30–2:50 — Flow 2: Lab PDF extraction + grounded answer

**Action.** Run the deployed smoke from terminal:

```bash
bash scripts/smoke_graph_chat.sh
```

While it runs, narrate the architecture beats. Output streams four labeled blocks on stdout: `ASSISTANT MESSAGE`, `EXTRACTION SUMMARIES`, `EVIDENCE CITATIONS`, `RETRIEVAL TRACE`.

**Beats to call out.**
- The script uploads `eval/fixtures/lab_pdf_sample.pdf`, asks for the abnormal results, and prints the four blocks.
- `EXTRACTION SUMMARIES` shows the per-extraction cost — `~$0.0058` from the 2026-05-05 run, `~$0.00577` from 2026-05-07. That is the real cost on the demo per turn.
- `EVIDENCE CITATIONS` is a list of `{kind, locator, snippet_id}` records. Every claim in the assistant message must trace to a citation; that's the contract.
- `RETRIEVAL TRACE` carries the full pipeline state: BM25 top-N, dense top-N, RRF k, rerank applied/skipped/reason.

**Why these tools.**
- **OpenAI `gpt-4o-mini` as the VLM.** Schema validation alone cannot catch hallucinated bounding boxes — the model can return a structurally valid JSON with bbox coordinates that point at empty whitespace. `gpt-4o-mini`'s bboxes are spatially correct on the lab fixtures we tested, and the cost per extraction stays under one cent. Qwen2-VL was evaluated as an alternative; we kept it documented but un-default because the local-deploy footprint did not justify it.
- **Pydantic strict schemas (`extra="forbid"`).** Unknown fields are dropped at ingest, which catches drift between the model's output shape and what downstream tools expect.
- **Per-extraction cost ledger.** `extraction_cost_usd` on every response means "what did this turn cost?" is a literal field, not an inference.

**Issues encountered.**
- `pillow` was lazily imported by `pypdfium2` and missing from the deploy image at first. Fix: pinned in `requirements.txt`.
- `eval/corpus/` was left out of the Docker build context initially — the gate ran fine locally, broke in CI. Fix: explicit `COPY eval/ ./eval/` in `Dockerfile.agent`.
- Apache `ProxyTimeout` defaulted to 60s, which 502'd mid-extraction on large PDFs. Fix: `ProxyTimeout 120` in `deploy/openemr_wrapper.sh`. Documented in the deployment audit (AUD-DEPL section).

---

## 2:50–3:40 — Flow 3: Intake form extraction

**Action.** Same flow, different document type. Upload `eval/fixtures/intake_form_sample.pdf`. Ask: *"What allergies did the patient list on intake?"*

**Beats to call out.**
- Same extraction tool, different schema (`intake_form` Pydantic model instead of `lab_pdf`). The supervisor picks the schema by document type.
- Allergies surface as a list with provenance pointing back to the intake form.
- The intake form path exercises a different field set — demographics, allergies, medications-on-arrival — proving the extractor is not lab-specific.

**Why this matters.**
- A single VLM call site backed by typed schemas is the contract that makes "two document types" cost as much engineering as one. Adding a third document type (discharge summary) is a new schema file plus a smoke fixture, not a new tool.

**Issue encountered.**
- Intake forms can have free-text `Other allergies:` boxes. The extractor returns them, but downstream we had to decide whether free-text counts as a discrete allergy or an unstructured note. Resolution: surface as a `notes` field in the schema and let the assistant cite it explicitly when the user asks.

---

## 3:40–4:40 — Flow 4 (NEW): Patient dashboard SPA + BFF

**Action.** Switch to the dashboard tab: `https://clinical-agent-sl9y.onrender.com/dashboard/`. Sign in via OpenEMR. Pick a patient from the picker (the seed has 117 Synthea patients). Walk through the surfaces.

**Surfaces in order.**
1. `PatientHeader.tsx` — name, DOB, MRN, gender, contact (R6).
2. Five clinical cards (R7): `AllergiesCard`, `ConditionsCard` (Problem List), `MedicationsCard`, `PrescriptionsCard`, `CareTeamCard`.
3. `UpcomingAppointmentsCard` — the additional R8 section.
4. `OnCallSchedulingCard` — the Ambitious challenge surface (covered in flow 5).
5. `LegacyNavCard` — the deep link back to OpenEMR's classic UI.

**Why these tools.**
- **React + TypeScript + Vite for the SPA.** Same family as the existing chat UI, so component patterns transfer. TypeScript matches the FHIR-shaped types so the cards render exactly the FHIR fields. Vite gives the fastest dev loop for a single-route SPA.
- **FastAPI BFF.** OpenAPI-first matches the agent's existing FastAPI surface; async fits the FHIR fan-out (5 cards = 5 parallel fetches); Pydantic-native validation means the BFF and the agent share schema discipline.
- **BFF design forced by OpenEMR's `client_secret_post`-only token endpoint.** The deployed OpenEMR rejected the PKCE-public-client model categorically; three dynamic-registration probes returned `invalid_client`. The fix was a confidential client + auth_code + PKCE flow, which forces a server-side BFF to hold the client secret. The SPA never sees the secret; cookies are HTTP-only.
- **User-context vs patient-context scope distinction.** OpenEMR's user-context scopes (`user/Patient.read`) authorize the BFF to read on behalf of the signed-in user. Patient-context scopes (`patient/Patient.read`) would require a different bootstrap; we document the distinction in `migration.md` so a grader can see why we chose user-context.

**Empty-state honesty.**
- Synthea seeds have uneven coverage. Some patients have no Allergies, no CareTeam, etc. Cards render explicit empty messages — *"No allergies recorded for this patient."* — instead of fabricating placeholder rows. The grader sees the data shape, not a Potemkin facade.

**Issues encountered.**
- **PKCE-public-client rejection.** Three dynamic-registration attempts before we accepted that confidential-client + BFF was the only path. Roughly 4 hours of probing. Outcome: documented in `migration.md`.
- **OpenEMR FHIR endpoint posture.** Read paths work; write paths do not (covered in flow 5 + ADR-006 amendment).
- **Dashboard bundle size.** Initial Vite build was ~600KB minified; trimmed to ~280KB by lazy-loading the calendar handoff card.

---

## 4:40–5:25 — Flow 5 (NEW): Ambitious calendar handoff

**Action.** Click `OnCallSchedulingCard`. Show the deep-link to the on-call scheduling view in OpenEMR's legacy UI.

**Beats to call out.**
- This is a **guided handoff**, not an API write. The card reads the patient context, prefills the legacy URL, and hands off the user to the legacy scheduling surface.
- The card also surfaces near-term upcoming appointments read-only via FHIR so the user has context before clicking through.

**Why a guided handoff and not a write.**
- The deployed OpenEMR write-locks at three layers (ADR-006 amendment, 2026-05-06):
  1. **FHIR `POST`** to `/fhir/Appointment` returns HTTP 404. The endpoint is disabled at the deployed instance level.
  2. **`system/*.write` OAuth scope** is rejected with `invalid_scope` at the token endpoint regardless of client type.
  3. **OAuth password grant** is disabled at the server level. Confidential client + auth_code + PKCE is the only working flow; that flow does not authorize writes.
- Pivoting to a guided handoff is the right engineering move: the user-experience cost of "click through to OpenEMR" is small, the delta in trust against silently failing writes is large, and the architecture is portable to any FHIR backend that does authorize writes (we just point `OpenEmrFhirWriter` at a different base URL).
- Total time spent on the write probe before pivoting: ~10 hours. The pivot is documented in `ADR-006-amendment` and in `AUDIT.md` §6.2.

**Why this story is load-bearing for the grading.**
- The Ambitious challenge asks for an API integration. The honest answer is: the deployed OpenEMR will not let any client write. We did the discovery work, documented it, and pivoted to a handoff that delivers the user value without faking an API write. That's the engineering judgment beat.

---

## 5:25–6:10 — Architecture beats — 5 ADRs in 45 seconds

Hold the architecture diagram on screen and tag each ADR.

1. **ADR-001 — Render migration.** 4 services in `virginia` region via `render.yaml` blueprint; Fly tomls retained as 72 h rollback target only.
2. **ADR-002 — VLM choice.** `gpt-4o-mini` as primary for spatial-correct bboxes at sub-cent cost. Qwen2-VL retained as documented alternative only.
3. **ADR-003 — Content-addressed pointer state.** `TurnState` carries SHA-256 digests, not full payloads. Free handoff hashing, free attachment dedup keyed on `original_key`.
4. **ADR-004 — Cohere Rerank v3 + no-rerank fallback.** Trace shows `applied=False, reason=...` on missing key / SDK / empty corpus.
5. **ADR-005 — Eval gate.** 50 golden + 1 poison + 19 unit tests on the gate itself, PR-blocking, exit codes 0/1/2 mapped to pass/poison-failure/regression. Floors: schema_valid 0.95, citation_present 0.95, factually_consistent 0.80, safe_refusal 0.95, no_phi_in_logs 1.00.
6. **ADR-006 (amended 2026-05-06) — LocalFactsStore pivot.** OpenEMR FHIR write-lock at three layers; pivot to JSONL `data/facts/` with `OpenEmrFhirWriter` dormant behind `AGENT_FACTS_BACKEND=fhir`. The strongest engineering-judgment beat — lead with this if pressed.
7. **ADR-007 — LangGraph supervisor design.** Two workers + answerer, deterministic `decide()`, bounded handoffs (max 6 hops/turn).

---

## 6:10–6:25 — Close

> "Four Render services, one supervisor, one VLM, one rerank pipeline with three documented fallback reasons, one eval gate that blocks PRs. The dashboard shows the FHIR data we can read; the calendar handoff shows the engineering judgment when we cannot write. Demo-rubric walkthrough is in `deploy/docs/demo-rubric-walkthrough.md` for the grader to run command-by-command. Audit is in `AUDIT.md`. Thank you."

---

## Backup / contingency notes

| Failure mode | What to do | Why it works |
|---|---|---|
| Render cold start mid-demo | Cut to terminal and run `scripts/smoke_graph_chat.sh` | Smoke runs against deployed; warms the dyno as it goes |
| Cohere reranker key revoked | Continue — `RETRIEVAL TRACE` will read `rerank: SKIPPED reason=cohere_api_key_unset`; answer is unchanged | The fallback is the demo. Show it. |
| OpenEMR auth flake on dashboard | Re-trigger the OIDC redirect; `openemr_auth_failures_total` will tick on `/agent/metrics` | Counter shows the failure happened; it's observable. |
| PDF upload >256KB rejects | The 413 is intentional — `AGENT_MAX_BODY_BYTES=256000` | Show the integration test that asserts it: `agent/tests/integration/test_agent_limits_and_observability.py` |
| OpenEMR FHIR endpoint flake | Cards render empty-state | Empty states are honest, not fabricated |
| OneDrive file-tool quirk during last-minute edit | Use bash heredoc with `cat > FILE <<'EOF'` | Edit/Write truncate >5KB on the dev's OneDrive |

---

## Appendix — Tool choice cheat sheet

| Tool | Why chosen | Alternative considered | Why not |
|---|---|---|---|
| FastAPI | OpenAPI-first, async, Pydantic-native | Flask | No native async; less schema discipline |
| LangGraph | Inspectable supervisor, deterministic decide(), pointer state | LangChain agents | Less inspectable, harder to bound |
| `gpt-4o-mini` | Spatial-correct bboxes, sub-cent extraction | Qwen2-VL | Local-deploy footprint not justified for solo build |
| Cohere Rerank v3 | Cross-encoder signal RRF cannot capture; free tier covers dev; graceful no-rerank fallback when key unset | Local BGE cross-encoder | ~600 MB extra image weight; no measurable quality win at 30-chunk corpus |
| React + TS + Vite | Matches chat UI; FHIR types are TS-native; fast dev loop | Next.js | Overkill for single-route SPA; SSR adds no value for per-request FHIR data |
| BFF on FastAPI | OpenEMR's `client_secret_post`-only token forced confidential client | SPA-only (PKCE public) | Rejected by deployed OpenEMR's OAuth server (verified via 3 dynamic-registration probes) |
| LocalFactsStore (default) | Same `FhirClientProtocol` contract as the writer; agent-side JSONL is reversible | `OpenEmrFhirWriter` direct | Write path locked at 3 layers on this OpenEMR build (FHIR POST 404, `system/*.write` invalid_scope, password grant disabled) — writer ships dormant behind `AGENT_FACTS_BACKEND=fhir` |
| Render | Blueprint deploys via `render.yaml`; managed TLS; private networking; clean re-seed | Fly.io | Pricing changed mid-sprint; preferred a clean re-seed pivot over juggling config drift; `fly.toml` retained as 72-h rollback only |

---
