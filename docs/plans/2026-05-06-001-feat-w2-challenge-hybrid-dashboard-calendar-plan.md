---
title: "feat: Week 2 Ambitious + Surprise — hybrid dashboard, OIDC, calendar, standing Meet"
type: feat
status: active
date: 2026-05-06
origin: docs/brainstorms/w2-ambitious-surprise-challenges-requirements.md
---

# feat: Week 2 Ambitious + Surprise — hybrid dashboard, OIDC, calendar, standing Meet

## Summary

Ship two additive tracks in parallel with core Week 2 work: (1) OpenEMR-aligned **hourly** scheduling for an **on-call** visit using a **standing Google Meet** URL, persisting as **normal appointment data** discoverable via existing APIs (F1, R1–R4, AE1); (2) a **new TypeScript + React (Vite)** patient-dashboard SPA that authenticates with **OIDC/OAuth2**, renders the **patient header**, **five clinical cards** plus **upcoming appointments**, and supports **hybrid navigation** back to legacy OpenEMR without modifying OpenEMR PHP or API contracts (F2–F3, R5–R15, AE2–AE4). Flesh out repo-root **`migration.md`** and add **`PATIENT_DASHBOARD_MIGRATION.md`** as duplicate or pointer per R9 (see origin: `docs/brainstorms/w2-ambitious-surprise-challenges-requirements.md`).

---

## Problem Frame

Gauntlet Week 2 optional challenges require calendar-driven on-call video scheduling and a presentation-layer patient dashboard port with grader-visible framework defense, while honoring instructor constraints: **frontend-only** partial migration, **unchanged** OpenEMR REST/FHIR contracts, and **hybrid** coexistence with legacy PHP surfaces.

---

## Requirements

- R1. Calendar scheduling with **one-hour** slot granularity (OpenEMR calendar surfaced or linked per brief).
- R2. Video modality uses a **standing Google Meet** URL (fixed URL acceptable).
- R3. Scheduling semantics map to **on-call** intent using **existing** OpenEMR scheduling model (no new server-side role engine).
- R4. Booked visits appear as **real OpenEMR appointments** visible through **existing** APIs (no shadow store).
- R5. Dashboard authentication uses **OAuth2 / OIDC** against the deployment trust boundary.
- R6. Patient header shows **name, DOB, sex, MRN, active status** from live FHIR/API reads.
- R7. Clinical cards: **Allergies, Problem List, Medications, Prescriptions, Care Team** — each from **live** FHIR reads.
- R8. Sixth section: **upcoming (future) appointments** from live FHIR/API; should reflect F1 bookings when APIs expose them.
- R9. **`migration.md`** (repo root) + **`PATIENT_DASHBOARD_MIGRATION.md`** (repo root): duplicate content **or** pointer from the latter to the former (file **does not exist yet** — create as part of delivery).
- R10. **No OpenEMR backend / PHP changes**; **no breaking changes** to exposed REST/FHIR contracts; integration is **presentation + client** only.
- R11. Proceed **in parallel** with core Week 2 multimodal-agent work; narrative link appointments ↔ calendar without inventing unsupported integration.
- R12. **Hybrid**: legacy OpenEMR remains **reachable** beyond migrated islands.
- R13. **Partial** scope: auth, header, listed cards, appointments, and **navigation wiring only** — not full dashboard port.
- R14. **Clinician vs patient** contexts documented in **`migration.md`** (or N/A with evidence).
- R15. **Auth bridging** and **legacy session** behavior **planned, implemented where feasible, and documented** including limits (F3, AE4).

**Origin actors:** A1 (clinician/staff scheduling), A2 (clinical dashboard viewer), A3 (on-call physician, conceptual), A4 (patient-facing viewer when applicable).

**Origin flows:** F1 schedule on-call video slot; F2 view modern dashboard including appointments; F3 hybrid navigation.

**Origin acceptance examples:** AE1 (R1,R2,R4); AE2 (R5–R8,R10,R12–R14); AE3 (R9); AE4 (F3,R12,R15).

---

## Scope Boundaries

- No custom OpenEMR PHP, no new bespoke backend service for these tracks; no alterations to OpenEMR’s **published** REST/FHIR resource shapes or routes (R10).
- No per-slot dynamic Meet generation or Google Workspace Meet API OAuth (explicitly out of origin scope).
- No full dashboard chrome rewrite; no obligation to port widgets outside R13 list.
- **OpenEMR admin configuration** (OAuth client registration, redirect URIs, enabling already-supported scopes) is **in scope** as operations — not “backend code” — but must be documented as deployment steps, not repo PHP edits.
- Core Week 2 PRD (multimodal agent, eval gate, supervisor graph) stays **separate**; this plan does not subsume those tasks (R11).

### Deferred to Follow-Up Work

- **Full patient-portal parity** beyond scoped sections.
- **Meet API** or unique links per appointment.
- **Entire** OpenEMR UI shell migration.

**Deferred research (origin “Deferred to Planning”) — must close during implementation, not ignored:**

- **Appointment FHIR/REST:** which **read** search params and fields this deployment returns for `Appointment` (and related `Patient`, `Practitioner`, `Location` references); whether **create/update** for appointments is available from a **browser** context under the chosen OAuth grant, or whether F1 must **hand off** to legacy calendar UI for the actual persist step while the SPA only prepares context (deep link / instructions). *Plan assumes implementer verifies early (U1) and documents honest behavior if writes are not browser-accessible.*
- **Session bridging (hybrid):** how OIDC tokens for the SPA relate to **legacy PHP session** cookies when users follow links into classic OpenEMR; document **supported navigation patterns** (same-site, new tab, re-login acceptable) and **known limits** (AE4).

---

## Context & Research

### Relevant Code and Patterns

- **`chat-ui/`** — existing **Vite + React + TypeScript** stack (`chat-ui/package.json`, `chat-ui/vite.config.ts`); use as **pattern reference** for env loading, `VITE_*` build-time config, dev proxy shape, and Docker/Render wiring (`render.yaml` mentions `chat-ui` service).
- **`agent/tools/openemr_fhir.py`** — server-side **client_credentials** FHIR GET patterns to `apis/default/fhir/...` for Patient, MedicationRequest, Observation, AllergyIntolerance; useful for **query shapes** and **bundle parsing**, **not** for copying auth mode into the browser (dashboard must use **user-delegated** OIDC per R5).
- **`deploy/docs/openemr-fhir-writer-setup.md`** and **`.planning/adr/`** — institutional notes on OpenEMR OAuth constraints (e.g., SMART backend services, read-only FHIR on some builds); informs **risk** and **fallback** language in migration docs — dashboard read path should assume **read-first** verification.
- **`scripts/probe_openemr_rest.py`** (and related probes) — extend or add sibling probes for **Appointment**, **Condition**, **CareTeam**, **MedicationRequest** / Rx-related resources **without** changing OpenEMR code, to support U1 evidence.

### Institutional Learnings

- No entries under `docs/solutions/` in this workspace; learnings cited from **`deploy/docs/demo-script.md`** / **`deploy/docs/architecture-defense.md`** / ADRs: deployed OpenEMR may expose **read-only FHIR** or **limited grants** — plan treats **appointment writes** and **scope breadth** as **verify-then-design**, not assumed.

### External References

- OpenEMR and SMART-on-FHIR documentation for **authorization code + PKCE** public clients vs confidential clients — consult during U1/U2 when choosing OIDC library and redirect handling (no specific URL frozen here).

---

## Key Technical Decisions

- **Separate SPA package** (`patient-dashboard/` suggested name): keeps challenge UI decoupled from **`chat-ui`** (agent chat) while reusing Vite/React/TS conventions from `chat-ui` (see origin Key Decisions: TS + React + Vite).
- **Browser OIDC** (authorization code flow with PKCE where supported) for R5; **no** embedding of `OPENEMR_FHIR_CLIENT_SECRET` in frontend — user or confidential-backend **BFF** only if strictly required; prefer **direct browser** to OpenEMR OAuth if deployment allows, else document **minimal** secure relay without new “product backend” (still respect R10 — e.g., static hosting + OpenEMR only; if BFF is unavoidable, scope it as **thin OAuth proxy** with no appointment shadow store).
- **F1 persistence path** chosen after U1: prefer **native OpenEMR calendar** completion if browser writes are blocked; never violate R4/R10.
- **Standing Meet:** configuration surface (e.g., `VITE_STANDING_MEET_URL` or build-time env) documented in `migration.md`; optional injection into appointment **description** or **telecom** only if done through **supported** API fields without contract breaks.
- **R9 documentation:** expand **`migration.md`** as canonical narrative; **create** `PATIENT_DASHBOARD_MIGRATION.md` as a **short pointer** (preferred over duplicate maintenance) unless course demands verbatim duplication — both satisfy “graders using either filename” (AE3).

---

## Open Questions

### Resolved During Planning

- **Where does PATIENT_DASHBOARD_MIGRATION.md live?** Not in repo yet; **create at repo root** per origin R9.
- **Does planning change OpenEMR?** **No** PHP/backend code changes; OAuth client **registration** is configuration, documented in migration/ops notes.

### Deferred to Implementation

- Exact **OAuth client** type OpenEMR admin exposes for this deployment (public PKCE vs confidential).
- Exact **Appointment** search parameters and field mapping for “upcoming” vs “past”.
- Whether **Prescriptions** map to `MedicationRequest` only or require **OpenEMR-specific REST** — implementer follows U1 probe results.
- Concrete **URL map** for legacy deep-links (installation-specific paths).

---

## High-Level Technical Design

> *This illustrates the intended approach and is directional guidance for review, not implementation specification. The implementing agent should treat it as context, not code to reproduce.*

```mermaid
flowchart LR
  subgraph spa [patient-dashboard SPA]
    OIDC[OIDC login]
    H[Patient header]
    C[Clinical cards]
    A[Upcoming appointments]
    CAL[Calendar / schedule UI]
  end
  subgraph emr [OpenEMR existing surfaces]
    FHIR[FHIR REST read]
    REST[Standard REST optional]
    LEG[Legacy PHP UI]
  end
  OIDC --> FHIR
  H --> FHIR
  C --> FHIR
  A --> FHIR
  CAL --> REST
  CAL --> LEG
  spa -->|"deep link / return"| LEG
```

Hybrid loop (F3): user completes OIDC in SPA → uses migrated islands → follows documented links into **LEG** for unmigrated screens → may need **separate** legacy login or shared cookie depending on domain setup; capture **actual** behavior in `migration.md` (R15, AE4).

---

## Implementation Units

- U1. **API and auth feasibility for appointments + OIDC**

**Goal:** Close origin deferred items for **appointment read/write** and **browser OAuth** without touching OpenEMR PHP; produce evidence that drives F1 and dashboard data binding.

**Requirements:** R4, R8, R10, R15 (inputs to documentation); supports F1, F2, F3.

**Dependencies:** None.

**Files:**
- Modify: `scripts/probe_openemr_rest.py` and/or add `scripts/probe_openemr_fhir_appointments.py` (or extend existing probe scripts under `scripts/`)
- Modify: `migration.md` (append “Research findings” subsection with dated results — stub until filled)
- Test: `tests/` or script-level **manual checklist** documented in `migration.md` — *if* a pytest wrapper exists for probes, add `tests/test_openemr_probes.py` or extend existing test that invokes probe helpers; **if no harness exists**, use `Test expectation: none — probe scripts executed in CI or documented manual run` only for this unit **after** implementer confirms repo convention

**Approach:** Probe `GET Appointment?patient=` (and variants), related reads for CareTeam, Condition, ServiceRequest/MedicationDispense if needed for “Prescriptions”; attempt **documented** write path only against **non-production** or course-approved sandbox; record CORS, 401, and scope errors. Do **not** commit secrets.

**Patterns to follow:** `agent/tools/openemr_fhir.py` for URL composition and bundle iteration style (server code is reference only).

**Test scenarios:**
- Happy path: probe with valid credentials returns **parseable** Appointment bundle or explicit “not supported” outcome documented.
- Edge case: empty bundle for patient with no future appointments — UI contract later expects graceful empty state.
- Error path: missing scope or 403 — documented fallback (e.g., legacy-only appointments list).

**Verification:** Written findings in `migration.md` (or linked appendix) state which F1 persistence strategy is valid for this deployment.

---

- U2. **Scaffold `patient-dashboard` Vite app + OIDC shell**

**Goal:** Runnable SPA with login, post-login shell, routing placeholder, and dev proxy pattern analogous to `chat-ui`.

**Requirements:** R5, R10, R12, R11 (parallel delivery structure).

**Dependencies:** U1 informs OAuth client registration steps (documented in README for app).

**Files:**
- Create: `patient-dashboard/package.json`, `patient-dashboard/vite.config.ts`, `patient-dashboard/index.html`, `patient-dashboard/src/main.tsx`, `patient-dashboard/src/App.tsx` (or routed layout), `patient-dashboard/README.md`
- Modify: `render.yaml` (and/or root `README.md`) **only if** course deploys this SPA — env vars for OIDC issuer, client id, redirect, OpenEMR base URL; **no** OpenEMR fork
- Test: `patient-dashboard/src/oidc-config.test.ts` or `patient-dashboard/src/auth/authSession.test.ts` (pure logic for redirect URL construction, state/nonce if implemented)

**Approach:** Add OIDC client library consistent with R5; environment-based configuration; secure token storage strategy (memory + refresh if available); **no** client secret in bundle.

**Patterns to follow:** `chat-ui/vite.config.ts` for `loadEnv`, `base`, and `server.proxy` toward OpenEMR dev host.

**Test scenarios:**
- Happy path: mock OIDC metadata — successful token acquisition path unit-tested OR documented manual OIDC login in README with screenshot checklist for graders.
- Error path: invalid/missing env — user-visible error and console-free of secrets.
- Edge case: token expiry — redirect to login or silent renew **as supported** by library; document behavior.

**Verification:** `npm run dev` in `patient-dashboard` documents successful login against deployment (manual UAT acceptable for auth).

---

- U3. **Patient header (R6) + clinical cards R7**

**Goal:** Live-bound UI for header and five card groups from FHIR reads.

**Requirements:** R6, R7, R10, R12–R14.

**Dependencies:** U2.

**Files:**
- Create: `patient-dashboard/src/components/PatientHeader.tsx`, `patient-dashboard/src/components/cards/*.tsx`, `patient-dashboard/src/fhir/client.ts`, `patient-dashboard/src/fhir/resources.ts`
- Test: `patient-dashboard/src/fhir/resources.test.ts` and/or component tests with MSW for FHIR bundles

**Approach:** Typed mappers from FHIR JSON to view models; parallel `fetch` for independent resources; loading and error states per card; **MRN** from agreed field (`identifier` type per deployment — defer exact coding to implementation using U1 patient probe patterns).

**Patterns to follow:** Defensive parsing akin to `observation_resource_matches_category` discipline in `agent/tools/openemr_fhir.py` for miscategorized data.

**Test scenarios:**
- Happy path: MSW returns bundles — header shows name, DOB, sex, MRN, active; each card lists non-empty rows.
- Edge case: partial failure (one resource 404) — other cards still render; failed card shows safe message.
- Integration: optional **single** Playwright or Cypress spec hitting **mock server** only (`patient-dashboard/e2e/header-cards.spec.ts`) — avoid flaking against live OpenEMR in CI unless repo already patterns that.

**Verification:** Demo patient shows all five domains when FHIR exposes them (manual UAT tied to AE2 narrative).

---

- U4. **Upcoming appointments + standing Meet (R8, R2 narrative)**

**Goal:** Sixth section lists **future** appointments; surfaces Meet URL from FHIR/REST fields when present (standing URL may appear as repeated **location**/**description** per configuration).

**Requirements:** R8, R2, R10, R11.

**Dependencies:** U1 (Appointment query viability), U3 (patient context).

**Files:**
- Create: `patient-dashboard/src/components/cards/UpcomingAppointments.tsx`
- Modify: `patient-dashboard/src/fhir/resources.ts` (appointment queries)
- Test: `patient-dashboard/src/components/cards/UpcomingAppointments.test.tsx` with MSW — future vs past filter correctness

**Test scenarios:**
- Covers AE2 partial: given bundle with future `Appointment.start` in future — row appears with date and join link field when telecom/description contains URL.
- Edge case: no appointments — empty copy, no crash.
- Error path: unauthorized read — matches U2 error handling.

**Verification:** When F1 creates an appointment visible via FHIR, row appears without SPA-local shadow DB (manual / integration narrative).

---

- U5. **Ambitious calendar flow (F1, R1–R4)**

**Goal:** User can select **hourly** slot, target **on-call** semantics per OpenEMR model, attach **standing Meet**, resulting appointment in OpenEMR APIs.

**Requirements:** R1–R4, R10; **AE1**.

**Dependencies:** U1 (persistence strategy).

**Files:**
- Create: `patient-dashboard/src/features/scheduling/` (calendar UI + API adapter)
- Modify: `migration.md` — document on-call mapping choice (provider id, facility, or group) **with screenshots** of OpenEMR admin config if applicable
- Test: `patient-dashboard/src/features/scheduling/scheduleAdapter.test.ts` — pure functions for slot generation / payload mapping given mocked API responses

**Approach:** If browser writes **supported**, implement create via **existing** REST/FHIR from SPA. If **not**, implement **guided handoff**: SPA collects slot + Meet context → opens legacy OpenEMR calendar with query params or documented staff workflow → still satisfy R4 “no shadow store” by ensuring **authoritative** data lives in OpenEMR only; **do not** claim AE1 beyond what deployment allows — document gap honestly in `migration.md`.

**Execution note:** If U1 shows write fragility, add **characterization-style** manual script before investing in UI depth.

**Test scenarios:**
- Happy path (API-capable): schedule action → subsequent FHIR `Appointment` search returns new id (manual or integration).
- Covers AE1 when deployment supports full flow: standing Meet URL present in stored appointment fields as configured.
- Error path: server rejects slot — user sees failure; no client-side-only “success”.

**Verification:** AE1 satisfied **or** documented alternative interpretation with instructor-visible evidence.

---

- U6. **Hybrid navigation + session documentation (F3, R12, R15, AE4)**

**Goal:** Clear navigation from SPA to legacy OpenEMR routes and back **as supported**; **document** session behavior and limits.

**Requirements:** R12, R13, R15; **AE4**.

**Dependencies:** U2.

**Files:**
- Create: `patient-dashboard/src/components/LegacyNav.tsx` (or equivalent link bar)
- Modify: `migration.md` — dedicated **Hybrid navigation & session** section (replace `_TBD_` stubs)
- Test: `Test expectation: none — link targets are environment-specific; verify via documented manual UAT checklist` **or** unit test for URL builder from env config only

**Approach:** Prefer **same-site** links if deployment shares domain; otherwise **new tab** to legacy origin with explicit user messaging about possible second login.

**Verification:** AE4 checklist completed and copied into demo script or `migration.md` appendix.

---

- U7. **Migration documentation R9 + R14**

**Goal:** Graders find framework defense, tradeoffs, clinician vs patient mapping, and hybrid strategy in **`migration.md`**; **`PATIENT_DASHBOARD_MIGRATION.md`** satisfies Surprise PDF filename.

**Requirements:** R9, R14; **AE3**.

**Dependencies:** U1, U5, U6 (content depends on measured behavior).

**Files:**
- Modify: `migration.md` (replace stub sections: framework, rationale, clinician vs patient, hybrid layout)
- Create: `PATIENT_DASHBOARD_MIGRATION.md` — pointer to `migration.md` plus 3–5 line rubric summary **or** full duplicate if course requires
- Test: `Test expectation: none — documentation`

**Verification:** AE3 satisfied by peer read against origin grading table.

---

- U8. **CI and quality gate for new SPA**

**Goal:** `patient-dashboard` builds in CI; lint/test scripts wired so regressions on OIDC config and FHIR mappers are caught.

**Requirements:** R11 (parallel safe integration).

**Dependencies:** U2 minimum; expand as U3–U5 land.

**Files:**
- Modify: root or `.gitlab-ci.yml` / `.github/workflows/*` **only if** repo already centralizes frontend checks — mirror `chat-ui` pattern without duplicating unrelated pipelines
- Create: `patient-dashboard/eslint.config.js` (if repo uses ESLint elsewhere) optional

**Test scenarios:**
- Happy path: CI runs `npm ci && npm run build` (and `npm test` if present) for `patient-dashboard`.
- Error path: failing test blocks merge — matches repo policy.

**Verification:** CI green on branch implementing U8.

---

## System-Wide Impact

- **Interaction graph:** New env vars for dashboard OIDC; possible second service in `render.yaml`; no change to **`agent/`** dispatch or OpenEMR fork for challenge scope unless explicitly extended for shared secrets (avoid).
- **Error propagation:** FHIR errors surface per-card; scheduling errors must not corrupt local optimistic state without R4 compliance.
- **State lifecycle risks:** OIDC refresh tokens in browser storage — document threat model for demo vs production.
- **API surface parity:** Do not change **`agent/tools/openemr_fhir.py`** scopes or routes as part of “unchanged API” — dashboard uses **its own** registered client; agent remains independent.
- **Integration coverage:** AE1–AE4 require **manual or scripted cross-surface** checks (schedule → read appointment; OIDC → legacy link) — unit tests alone insufficient for F3.

---

## Risks & Dependencies

| Risk | Mitigation |
|------|------------|
| Browser cannot obtain Appointment **write** scopes | U1 early; fallback to legacy handoff; honest migration doc |
| OpenEMR FHIR missing CareTeam / Condition / Rx shape | U1 resource probes; graceful degradation + documented “N/A” per R14 evidence |
| OIDC redirect / CORS misconfiguration | Staged dev proxy; document exact origins |
| Confusion between **agent** client_credentials and **dashboard** OIDC | Separate clients; migration.md explains two trust paths |
| Sunday noon deadline | Sequence U1 immediately; parallelize U3/U4 vs U5 after U1 |

---

## Documentation / Operational Notes

- Update course submission checklist: timezone for deadline (origin: confirm Central vs instructor).
- Optional: `deploy/docs/demo-script.md` bullet for hybrid demo path if used in live demo.

---

## Sources & References

- **Origin document:** [docs/brainstorms/w2-ambitious-surprise-challenges-requirements.md](../brainstorms/w2-ambitious-surprise-challenges-requirements.md)
- Related code: `chat-ui/`, `agent/tools/openemr_fhir.py`, `render.yaml`
- Stubs: `migration.md` (repo root)
