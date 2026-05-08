# PATIENT_DASHBOARD_MIGRATION.md

> R9 companion file. Per the Surprise PDF rubric, this filename must exist at
> the repo root. Per the instructor supplement, the canonical migration
> rationale lives in `migration.md`. This file points there to avoid
> duplicate-content drift.

**Read [`migration.md`](migration.md)** for the full framework defense:

1. Framework choice (TypeScript + React + Vite + thin FastAPI BFF)
2. Why a BFF was forced (deployed OpenEMR build rejects public PKCE clients)
3. Clinician vs patient view distinction (R14)
4. Hybrid layout + legacy navigation behavior + session bridging (R12, R15, AE4)
5. Ambitious calendar handoff implementation (R1–R4, F1, AE1)
6. Honest behavior summary — what works vs what's empty in the deployed Synthea seed
7. Related links (probe artifacts, ADR-006 amendment, code locations)

**Live deployment:** <https://clinical-agent-vsn0.onrender.com/dashboard/>

**Quick verification (graders running the rubric live):**
- Sign in via OpenEMR Login → 117-patient panel loads
- Pick any patient → header + 5 clinical cards + Upcoming Appointments populate from live FHIR through the `/dashboard/api/fhir/` BFF proxy
- Below the cards: On-Call Scheduling card (F1 guided handoff) + Legacy OpenEMR navigation card (R12 hybrid)
