# Patient dashboard migration — framework defense

> **Surprise + Ambitious challenge tracks (Week 2).** Defense for instructor
> + Surprise PDF rubric per [`docs/brainstorms/w2-ambitious-surprise-challenges-requirements.md`](docs/brainstorms/w2-ambitious-surprise-challenges-requirements.md).
> Companion file `PATIENT_DASHBOARD_MIGRATION.md` at repo root points back here per R9.

**Status:** complete; mirrors what's deployed at <https://clinical-agent-vsn0.onrender.com/dashboard/>.

---

## 1. Framework choice — TypeScript + React (Vite), with a thin FastAPI BFF

| Layer | Choice | Why |
|---|---|---|
| Frontend | **TypeScript + React + Vite** | Same family as existing `chat-ui/`; reuses build/lint/Render-deploy patterns; types make FHIR-shaped data safer than plain JS. Vite is faster than CRA / Next for a single-route SPA and matches the rest of the repo. |
| Auth + data plane | **Backend-for-frontend (BFF)** embedded in `clinical-agent` FastAPI service ([`agent/http/routes_dashboard.py`](agent/http/routes_dashboard.py)) | Forced choice — see §2 |
| Backend | **No new OpenEMR PHP** | R10 prohibits PHP/backend changes; BFF is "approved client path" for browser SPAs |

Rejected alternatives:

- **PHP module inside OpenEMR** — violates R10; ties the dashboard to OpenEMR's release cycle; loses the React typing story.
- **Vue / Svelte / Angular** — `chat-ui` is React; staying consistent halves cognitive load. No technical advantage for this scope.
- **Pure direct-from-SPA OAuth (PKCE public client)** — *attempted, blocked*. See §2.
- **Server-side render (Next.js, Remix)** — overkill for a single-patient view; adds a build/deploy footprint we don't need; the FHIR data is per-request anyway so SSR caching doesn't help.

---

## 2. Rationale and tradeoffs — why a BFF

The Surprise PDF asks for OAuth2/OIDC against the existing trust boundary (R5). Initial design was a **public PKCE client** so the SPA could talk directly to OpenEMR's FHIR API with no server in the middle. **The deployed OpenEMR build categorically rejects that:**

- `/oauth2/default/.well-known/openid-configuration` advertises `"token_endpoint_auth_methods_supported": ["client_secret_post"]` only — *not* `"none"`, which is the PKCE public-client method.
- Three dynamic-registration probes (V1 `api:fhir` aggregate, V2 enumerated `patient/Resource.read` scopes, V3 minimal scopes — all with `token_endpoint_auth_method: "none"`) returned the same error: `"Unsupported token_endpoint_auth_method value : none"`.
- Captured evidence: [`.planning/eval-artifacts/2026-05-06-dashboard-readiness-probe.md`](.planning/eval-artifacts/2026-05-06-dashboard-readiness-probe.md) ([discovery doc shows full `scopes_supported` list including `user/*.read` for confidential clients](.planning/eval-artifacts/2026-05-06-dashboard-readiness-probe.md)).

**Pivot:** confidential client + thin BFF. The BFF holds the `client_secret`, runs Authorization Code + PKCE (defense-in-depth), and proxies FHIR reads via `/dashboard/api/fhir/{path:path}`. The SPA never sees an access token. Plan §"Key Technical Decisions" explicitly allows this: *"if BFF is unavoidable, scope it as thin OAuth proxy with no appointment shadow store."*

**Trade-offs accepted:**

- One extra network hop per FHIR read (BFF proxies to OpenEMR). Latency budget is fine — the BFF and OpenEMR are both on Render's virginia region.
- BFF holds the `client_secret`; rotation is a future operations concern, not a today problem.
- Session storage is in-process dict keyed by signed cookie sid (single-instance only). Multi-instance upgrade path: Redis. Documented in `agent/http/routes_dashboard.py` module docstring.

What we **didn't compromise on** to make the BFF work:

- **No OpenEMR PHP changes.** Verified: R10 honored.
- **No appointment shadow store.** All persistence stays in OpenEMR / `data/facts/` JSONL. Verified: R4 honored.
- **No browser-side secrets.** The httpOnly session cookie is opaque to JS.

---

## 3. Clinician vs patient views (R14)

The deployed OpenEMR build distinguishes patient-context (`patient/*.read`) from user-context (`user/*.read`) at the OAuth-scope level. Discovery doc shows both as supported, but **public clients can only request patient-context** (verified empirically: registration POST with `"scope": "openid offline_access fhirUser launch/patient patient/*.read"` and `token_endpoint_auth_method: "none"` is rejected). Only confidential clients can hold `user/*` scopes.

Our migrated dashboard uses **user-context** (clinician multi-patient view):

- Confidential client `patient-dashboard` registered with: `openid offline_access fhirUser launch user/Patient.read user/Appointment.read user/Condition.read user/AllergyIntolerance.read user/MedicationRequest.read user/CareTeam.read user/Practitioner.read user/Observation.read user/DocumentReference.read user/Encounter.read`.
- The signed-in user sees their assigned patient panel via `GET /dashboard/api/fhir/Patient` (verified: 117 patients on the admin login).
- `PatientPicker` lists those 117 patients; the SPA is bound to one at a time per click.

Patient-context flows (e.g., a SMART patient-launch app rendering only the launching patient) **are not implemented in this dashboard**. They remain reachable via legacy OpenEMR's patient portal. Per R14 documentation requirement: "patient-self-service flows continue to live in legacy OpenEMR's patient-portal routes; we did not migrate them in this scope."

---

## 4. Hybrid layout and legacy navigation (R12, R13, R15, AE4)

**Hybrid coexistence:** the dashboard SPA is one of several islands on the same OpenEMR-Render domain family. Legacy OpenEMR remains fully reachable. The migrated surfaces are exactly the ones in R13 scope:

- Auth (OIDC via OpenEMR's `/oauth2/default/authorize`, completed in BFF callback)
- R6 Patient header
- R7 5 clinical cards (Allergies, Problem List, Medications, Prescriptions, Care Team)
- R8 Upcoming Appointments + standing Meet surfacing
- F1 Schedule on-call video visit (guided handoff per §5)
- Hybrid nav back to legacy OpenEMR ([`patient-dashboard/src/components/LegacyNavCard.tsx`](patient-dashboard/src/components/LegacyNavCard.tsx))

**Session bridging behavior (R15, AE4):**

- User clicks **Sign in via OpenEMR** in the SPA → BFF 302 to `https://clinical-copilot-4kwb.onrender.com/oauth2/default/authorize`. This is OpenEMR's *normal* login page, not a separate identity provider. After the user authenticates, OpenEMR sets its own legacy PHP session cookie (`OpenEMR` cookie family on `clinical-copilot-4kwb.onrender.com`) AND redirects back to our `/dashboard/auth/callback` where the BFF mints an SPA session cookie on `clinical-agent-vsn0.onrender.com`.
- The `LegacyNavCard` opens legacy OpenEMR routes in a new tab. Because the user has the legacy PHP session cookie from step 1, **no second login is expected**.
- **Honest limit:** the legacy PHP session cookie has its own (shorter) idle timeout independent of the SPA session. If the user lets the SPA tab idle for hours and then clicks a legacy nav link, OpenEMR may prompt a re-login. The SPA cookie can outlive the PHP one and vice versa. We do not actively keep both alive.

**Honest limit (FHIR `Patient.id` ↔ OpenEMR `pid`):**

- The SPA holds `Patient.id` (a UUID like `a1b42a4c-dc35-49c9-aa68-3571c8bca6c7`). Legacy OpenEMR routes use a numeric `pid` (e.g., `?set_pid=42`). We don't carry that translation in the SPA — there's no FHIR endpoint that returns OpenEMR's internal pid for a given FHIR id.
- Consequence: legacy nav links land on OpenEMR's main screen / patient finder; the user re-selects the patient there. Documented inline in the `LegacyNavCard` component and in its UI copy.
- This satisfies R12 (legacy reachable) and R15 (limits documented). It does *not* satisfy AE4 in the form of "deep-link directly to this patient's chart"; that would need the pid translation layer. Out of scope for this sprint.

---

## 5. Ambitious calendar handoff (R1–R4, F1, AE1)

**Architecturally:** F1 was supposed to create an OpenEMR appointment from the SPA via API write. **The deployed OpenEMR build blocks that** (ADR-006 2026-05-06 amendment): `system/*.write` and `user/*.write` scopes are rejected at the token endpoint, FHIR POST routes return 404, the OAuth `password` grant is server-disabled. We could not get a write through.

**Implementation:** [`OnCallSchedulingCard`](patient-dashboard/src/components/OnCallSchedulingCard.tsx) is a guided-handoff UI:

- User picks a date + hourly slot (R1) and on-call provider name (R3).
- The standing Google Meet URL (R2; configurable via `VITE_STANDING_MEET_URL`) is displayed prominently with a "copy handoff context" button.
- "Open OpenEMR Calendar" button opens `https://clinical-copilot-4kwb.onrender.com/interface/main/calendar/index.php` in a new tab.
- The clinician confirms the appointment in legacy UI; pasting the standing Meet URL into the appointment description.
- Resulting appointment lives in OpenEMR's database (R4 — no shadow store), and our `UpcomingAppointmentsCard` will surface it via FHIR `Appointment` search next time the patient is loaded.

**AE1 honesty:** *partially* satisfied. The hourly slot, standing Meet, and on-call provider semantics all exist in our flow. The appointment-creation step happens in legacy OpenEMR (where we honestly couldn't write via API), not in the SPA. This is the strongest achievable interpretation of AE1 on this OpenEMR build per the ADR-006 evidence.

---

## 6. Honest behavior summary (what works vs what's empty)

| Surface | Status | Note |
|---|---|---|
| OIDC auth | ✓ Working | Confidential client + auth_code + PKCE; same-domain session bridging works for hybrid nav |
| Patient panel (117 patients) | ✓ Working | Admin user sees full Synthea cohort |
| Patient header (R6) | ✓ Working | All fields populate from FHIR Patient |
| Allergies card (R7) | ◐ Empty | Synthea seed has no AllergyIntolerance for any patient on this build |
| Problem List card (R7) | ◐ Empty | Confirmed across whole 117-patient panel; OpenEMR Condition endpoint returns empty for Synthea seeds on this build |
| Medications card (R7) | ◐ May be empty | Filtered to `status: active`; Synthea generates mostly historical Rx |
| Prescriptions card (R7) | ✓ Working | Historical MedicationRequests; Maurice has 4+ |
| Care Team card (R7) | ◐ Empty | Synthea seed does not generate CareTeam resources by default |
| Upcoming Appointments (R8) | ◐ Empty until F1 | Synthea generates encounter history, not future bookings; UpcomingAppointmentsCard populates after a real appointment is created via §5 handoff |
| Schedule on-call (F1) | ✓ Working as guided handoff | See §5; AE1 partial |
| Hybrid nav (R12) | ✓ Working with documented limits | See §4 |

The empty states are not card bugs — the cards mechanically render bundles, the FHIR endpoint returns empty bundles for those resource types on this Synthea/OpenEMR combination. Honest UI copy ("No allergies on file.") rather than fake data.

---

## 7. Related

- Full requirements brief: [`docs/brainstorms/w2-ambitious-surprise-challenges-requirements.md`](docs/brainstorms/w2-ambitious-surprise-challenges-requirements.md)
- Implementation plan with U1–U8 unit breakdown: [`docs/plans/2026-05-06-001-feat-w2-challenge-hybrid-dashboard-calendar-plan.md`](docs/plans/2026-05-06-001-feat-w2-challenge-hybrid-dashboard-calendar-plan.md)
- Probe evidence (browser-OAuth + CORS + dashboard read shapes): [`.planning/eval-artifacts/2026-05-06-dashboard-readiness-probe.md`](.planning/eval-artifacts/2026-05-06-dashboard-readiness-probe.md)
- ADR-006 amendment (OpenEMR FHIR write-path discovery): [`.planning/adr/ADR-006-fhir-write-path.md`](.planning/adr/ADR-006-fhir-write-path.md)
- BFF code: [`agent/http/routes_dashboard.py`](agent/http/routes_dashboard.py)
- SPA root: [`patient-dashboard/src/App.tsx`](patient-dashboard/src/App.tsx)
- Per-card components: [`patient-dashboard/src/components/`](patient-dashboard/src/components/)
- Companion R9 file: [`PATIENT_DASHBOARD_MIGRATION.md`](PATIENT_DASHBOARD_MIGRATION.md) (pointer back to this file)
