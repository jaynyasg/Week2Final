---
date: 2026-05-06
topic: w2-ambitious-surprise-challenges
sources:
  - AgentForge - Clinical CoPilot - Ambitious Challenge.pdf
  - AgentForge — Clinical Co-Pilot W2 — Surprise Challenge_ Modernize the Patient Dashboard.pdf
  - Instructor supplement (hybrid partial migration, `migration.md`, clinician vs patient views, API unchanged): 2026-05-06
---

# Week 2 Ambitious + Surprise challenges — requirements brief

## Summary

Deliver **two additive tracks** in parallel with the core Week 2 Clinical Co-Pilot PRD: (**1**) an OpenEMR-calendar-based flow to book **hourly** slots for a video visit with the **on-call** clinician using an acceptable **standing Google Meet** room; (**2**) a **hybrid, partial frontend migration** of the OpenEMR patient dashboard—**authentication**, **patient header**, **listed clinical cards**, and—by explicit choice—**upcoming (future) appointments**—implemented in a **modern framework** while **legacy OpenEMR remains reachable**, consuming **unchanged** REST/FHIR APIs with **no backend work**, and documenting rationale in **`migration.md`** at the **repository root** (with Gauntlet PDF naming aligned—see R9).

---

## Problem Frame

Gauntlet Week 2 adds optional **challenge PDFs** beyond the core multimodal-agent specification. The **Ambitious** brief asks for calendar-driven scheduling tied to **Google Meet** and an **on-call** doctor. The **Surprise** brief asks for a **presentation-layer port** of the patient dashboard—no redesign of UX and **no custom backend**—with defensible framework choice documented for graders.

The appointments-related sixth section is chosen deliberately so the **Surprise** dashboard and **Ambitious** scheduling **compose narratively**: users see **future** appointments in the dashboard when the EMR (via existing APIs) exposes them, including visits booked through the calendar flow.

An instructor supplement further constrains the dashboard track: **frontend-only** migration of **specific** surfaces, **unchanged APIs**, **hybrid** coexistence with legacy OpenEMR, explicit **clinician vs patient** handling where relevant, and rationale captured in **`migration.md`** at the **repository root**—with a **Sunday noon** submission deadline for the assignment window.

---

## Actors

- **A1. Clinician or authorized staff:** Uses calendar/scheduling UI to pick an hourly slot and join or share the standing Meet for an on-call visit.
- **A2. Clinician / staff dashboard viewer:** Views the migrated patient dashboard sections in an authenticated clinical context when OpenEMR distinguishes this mode from patient self-service.
- **A3. On-call physician (conceptual role):** Target of the scheduled video visit; identity and scheduling rules must remain consistent with OpenEMR configuration—no new server-side role engine.
- **A4. Patient-facing viewer (when applicable):** Uses patient-portal or equivalent flows where the legacy product separates **patient vs clinician** presentation; migrated surfaces must respect that distinction where required by the assignment.

---

## Key Flows

- **F1. Schedule on-call video slot (Ambitious)**  
  - **Trigger:** User opens the calendar/scheduling experience tied to OpenEMR (existing or newly surfaced calendar UI acceptable per PDF).  
  - **Actors:** A1, A3 (conceptually).  
  - **Steps:** Select patient/context as required by OpenEMR → choose **hourly** slot → associate visit with **on-call** scheduling semantics supported by existing product surfaces → use **standing Meet URL** (no Google Meet API requirement) for the video link/join behavior.  
  - **Outcome:** A scheduled appointment exists **as OpenEMR represents it**, discoverable through the same APIs used elsewhere—not a shadow calendar maintained only in the SPA.  
  - **Covered by:** R1–R4, R10.

- **F2. View modern patient dashboard including appointments (Surprise)**  
  - **Trigger:** Authenticated user opens the ported dashboard for a patient.  
  - **Actors:** A2, **A4** (when the deployment exposes a distinct patient-facing dashboard path).
  - **Steps:** OIDC/OAuth2 login → render persistent patient header → render mandated clinical cards from live FHIR → render **upcoming appointments** from live FHIR (or equivalent exposed REST) → optional navigate/join using Meet link when present in returned data.  
  - **Outcome:** Functional parity with legacy dashboard expectations for those sections; appointments list aligns with server truth.  
  - **Covered by:** R5–R10, R12–R15 (coordination **R11** applies program-wide).

- **F3. Hybrid navigation (legacy + migrated)**  
  - **Trigger:** User finishes tasks in migrated dashboard/auth/header/cards or needs a legacy-only screen.  
  - **Actors:** A2, A4.  
  - **Steps:** Authenticate via migrated OIDC/OAuth2 path → use migrated sections → navigate or deep-link to **non-migrated OpenEMR pages** still served by legacy PHP without breaking session assumptions where possible.  
  - **Outcome:** The deployment behaves as a **hybrid application**: modernized islands coexist with the rest of OpenEMR rather than a full cutover.  
  - **Covered by:** R12, R13; auth/session detail **deferred to planning**.

---

## Requirements

**Ambitious Challenge (calendar + standing Meet)**

- **R1.** Scheduling SHALL use OpenEMR’s calendar capability (existing calendar or calendar surfaced for this flow—PDF allows either) with **one-hour** granularity for slot selection.
- **R2.** The video modality SHALL use a **standing Google Meet room** (fixed URL acceptable); generating unique Meet links via Google APIs is **not** required.
- **R3.** The flow SHALL target scheduling with the **on-call** doctor per operational intent of the PDF; exact mapping (provider, group, or schedule) MUST follow OpenEMR’s existing scheduling model—no new backend role engine.
- **R4.** Booked visits SHALL round-trip as **normal appointment data** visible through **existing** OpenEMR-exposed APIs so other surfaces (including the dashboard appointments section) can list them—no parallel “shadow” appointment store in custom backend code.

**Surprise Challenge (dashboard port)**

- **R5.** Authentication SHALL use **OAuth2 / OpenID Connect** against the established trust boundary for the deployment (same spirit as PDF).
- **R6.** Patient header SHALL persist across the dashboard and show **name, date of birth, sex, MRN, and active status**, sourced from live FHIR/API data per PDF.
- **R7.** Clinical cards SHALL include **Allergies, Problem List, Medications, Prescriptions, and Care Team**, each backed by **live** FHIR reads (PDF requirement).
- **R8.** The **sixth** dashboard section SHALL be **upcoming (future) appointments**, populated from live FHIR/API reads; it SHOULD surface entries that correspond to **on-call video visits** scheduled via F1 when those appointments exist as chart data.
- **R9.** Deliver migration rationale documentation meeting **both** naming expectations: **`migration.md`** at the **repository root** (instructor requirement—framework choices, tradeoffs, rationale) **and** substance required by the Surprise PDF under **`PATIENT_DASHBOARD_MIGRATION.md`** (also at **repository root** unless the course explicitly allows a subpath)—either **duplicate** the same content in both files or make **`PATIENT_DASHBOARD_MIGRATION.md`** a short pointer to **`migration.md`** so graders using either filename find the defense.
- **R10.** Custom application code SHALL remain **presentation and integration** only: **no changes to OpenEMR PHP/backend** for these tracks; consume **existing** REST/FHIR surfaces from the SPA or approved client paths. **Do not change existing API contracts** (no breaking additions/removals on OpenEMR’s exposed REST/FHIR for this work).
- **R11.** These two tracks SHALL proceed **in parallel** with core Week 2 multimodal-agent work; integration narrative (appointments section ↔ calendar flow) is intentional but MUST respect API truth from OpenEMR.

**Hybrid scope (instructor supplement)**

- **R12.** The solution SHALL be **hybrid**: migrated **authentication**, **patient header**, **clinical cards**, and **appointments** coexist with **legacy OpenEMR** such that **the remainder of the application stays accessible** (no mandatory whole-EMR rewrite in this assignment).
- **R13.** Migration scope is **explicitly partial**: only the **authentication path**, **patient header**, **listed clinical cards**, **upcoming appointments**, and wiring needed to embed/navigate them—not an implicit obligation to port **every** legacy dashboard widget unless later scoped.
- **R14.** **Clinician vs patient** presentation contexts SHALL be addressed where OpenEMR distinguishes them; document in **`migration.md`** (repo root) how migrated components map to each **view** (or state **not applicable** with evidence from this deployment).
- **R15.** Known integration risks called out by the assignment—**authentication bridging** and **continued access to legacy pages**—SHALL be handled in planning and reflected in acceptance checks (session continuity within realistic constraints).

---

## Acceptance Examples

- **AE1.** **Covers R1, R2, R4.** Given a standing Meet URL configured for the deployment, when the user completes scheduling an hourly on-call slot through the OpenEMR-calendar-aligned UI, then the resulting appointment appears in OpenEMR-backed appointment queries (not only in transient SPA state).

- **AE2.** **Covers R5–R8, R10, R12–R14.** Given an authenticated dashboard session for a patient who has a future appointment row returned by the FHIR/API layer, when the user opens the migrated dashboard, then the **Upcoming appointments** section lists that appointment with correct patient context, **without** a custom server fork, and **without** replacing every legacy dashboard widget beyond the scoped sections.

- **AE3.** **Covers R9.** Given reviewers open the repo root, when they read **`migration.md`** and **`PATIENT_DASHBOARD_MIGRATION.md`** (or follow the pointer between them), then they find explicit framework defense and tradeoffs sufficient for grading (instructor + Surprise PDF).

- **AE4.** **Covers F3, R12, R15.** Given a user authenticated through the migrated auth path, when they navigate from migrated islands to a legacy-only OpenEMR screen and back as supported by the hybrid design, then **legacy pages remain reachable** and session behavior is **documented** (including known limits).

---

## Success Criteria

- Graders can trace **Ambitious** behavior to **hourly calendar scheduling + standing Meet** without undocumented shortcuts that bypass OpenEMR appointment data.
- Graders can run or review the **hybrid ported dashboard** with **OIDC**, **full mandated cards**, **upcoming appointments**, demonstrable **legacy reachability**, and repo-root **`migration.md`** / **`PATIENT_DASHBOARD_MIGRATION.md`** (per R9).
- Submission meets the **Sunday noon** deadline for the active assignment window (Central time per core Week 2 PRD unless instructor states otherwise—confirm in course channel if ambiguous).
- **`ce-plan`** can split work into planning tasks without inventing product behavior: scheduling semantics, API surfaces for appointments, hybrid navigation/auth bridging, and parity scope are pinned above.

---

## Scope Boundaries

- No **custom OpenEMR PHP** changes and **no new bespoke backend service** for these challenge tracks; extend **only** client-side / SPA layers and use **existing** OpenEMR REST/FHIR APIs; **do not** alter API contracts (see R10).
- **No** requirement for **per-slot dynamically generated** Meet links or **Google Workspace** OAuth for Meet creation.
- **No** redesign of patient-dashboard UX beyond faithful port and mandated sections; visual polish follows existing May 2025 UX baseline referenced in the Surprise PDF.
- **No** obligation to migrate **entire** dashboard chrome in one deliverable—only the **scoped** auth/header/cards/appointments islands plus hybrid navigation (R12–R13).
- Core Week 2 PRD (multimodal ingestion, eval gate, supervisor graph, etc.) remains **separately scoped**; this doc does not relax those requirements.

---

## Key Decisions

- **Migrated dashboard stack:** **TypeScript + React** (Vite), aligned with existing `chat-ui` in this repo—typed FHIR/REST clients, OIDC libraries, single frontend language for hybrid islands.
- **Standing Meet URL:** Accepted as assignment-compliant and preferred for simplicity versus Meet API integration.
- **Sixth dashboard section:** **Upcoming appointments**—chosen to align dashboard data with Ambitious-scheduled visits when appointments appear in OpenEMR APIs.
- **Backend constraint:** Explicit **no OpenEMR backend / no custom backend** work for these challenges; integration goes through **existing** APIs only; **API contracts unchanged**.
- **Hybrid partial migration:** Migrated auth/header/cards/appointments coexist with **legacy OpenEMR**; remainder of app stays reachable per instructor supplement.
- **Documentation naming:** Primary artifact **`migration.md`** at **repository root** per instructor; **`PATIENT_DASHBOARD_MIGRATION.md`** at repo root satisfies Surprise PDF naming via duplicate content or pointer (R9).
- **Execution mode:** **Parallel** with core Week 2 delivery.

---

## Dependencies / Assumptions

- OpenEMR exposes **read** paths for **Appointment** (and related references) sufficient to populate the appointments section; exact resource shapes and query parameters are **deferred to planning/research** against this deployment.
- **Write** paths for creating appointments from the SPA (if needed for F1) exist or are otherwise achievable **without** fork changes—**verify during planning**; if writes are not browser-accessible, planning must adjust F1 to the strongest achievable assignment interpretation without violating scope.

---

## Outstanding Questions

### Resolve Before Planning

- *(none blocking—scope pinned for ce-plan kickoff)*

### Deferred to Planning

- **[Needs research]** Which OpenEMR FHIR/REST operations this deployment exposes for **appointment create/read**, and whether browser-origin calls meet auth rules—**affects R4, F1**.
- **[Needs research]** Practical **session bridging** between migrated OIDC flows and legacy PHP pages—**affects F3, R15**.

---

## Grading notes (instructor / self-check)

Use this checklist when preparing submission or reviewing against challenge PDFs.

| PDF expectation | Where addressed |
|-----------------|-----------------|
| Ambitious: OpenEMR calendar (new or existing); hourly selection; Google Meet with on-call doctor | R1–R4, F1, AE1; standing Meet via R2 |
| Surprise: No backend rewrite; REST + FHIR data layer only | R10, Scope Boundaries |
| Surprise: OAuth2/OIDC login | R5, AE2 |
| Surprise: Patient header fields | R6 |
| Surprise: Allergies, Problem List, Meds, Rx, Care Team from FHIR | R7 |
| Surprise: One extra section from allowed list | R8 (appointments) |
| Surprise: `PATIENT_DASHBOARD_MIGRATION.md` defense | R9, AE3 |
| Instructor: repo-root **`migration.md`** rationale | R9, AE3 |
| Instructor: **Hybrid** app—legacy remainder reachable | R12, R13, AE4, F3 |
| Instructor: **Partial** migration (listed components only) | R13, AE2 |
| Instructor: **API unchanged** | R10 |
| Instructor: **Clinician vs patient** views addressed | R14, A2, A4 |
| Instructor: Auth + legacy access risks handled explicitly | R15, AE4 |
| Deadline | Success Criteria (**Sunday noon**—confirm timezone with cohort) |
| Explicit student decisions recorded | Key Decisions + migration doc(s) |

**Narrative hook for evaluators:** The **upcoming appointments** section (R8) should, when data exists, demonstrate continuity between **Ambitious** scheduling and **Surprise** dashboard—without claiming integration that APIs do not support (honesty if writes/list reads differ).

---

## Handoff to `ce-plan`

1. Spawn planning from **Requirements R1–R15**, **flows F1–F3**, and **deferred research** on appointment APIs plus **session bridging** for hybrid navigation.  
2. Split implementation chunks: **(a)** Ambitious calendar + standing Meet wiring + appointment persistence path; **(b)** Hybrid dashboard islands + OIDC + mandatory cards + appointments + repo-root **`migration.md`** / **`PATIENT_DASHBOARD_MIGRATION.md`**; **(c)** Legacy reachability + documented limits (R15).  
3. Validate **AE1–AE4** as integration milestones before polish.
