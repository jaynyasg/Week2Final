# patient-dashboard

Hybrid OpenEMR patient-dashboard SPA for the Week 2 Surprise + Ambitious challenge tracks. Vite + React + TypeScript, mirrors `chat-ui/` conventions. Talks exclusively to the BFF mounted at `/dashboard/*` on the `clinical-agent` service (see `agent/http/routes_dashboard.py`).

The browser **never** holds an OAuth access token. The BFF holds the OpenEMR confidential-client `client_secret` and exchanges authorization codes server-side per ADR-006 2026-05-06 amendment + dashboard-readiness probe (see `.planning/eval-artifacts/2026-05-06-dashboard-readiness-probe.md`). The deployed OpenEMR build does not support public PKCE clients, so direct-SPA OIDC is not feasible.

## Local dev

Prereqs: a running `clinical-agent` FastAPI service at `http://127.0.0.1:8000` with the BFF env vars set (see below).

```powershell
cd patient-dashboard
npm ci
npm run dev
```

Vite dev server listens on `http://localhost:5173` and proxies `/dashboard/*` to the agent. Override with `VITE_DEV_PROXY_TARGET` if the agent is on a different host/port.

## BFF env vars (set on the `clinical-agent` service)

| Var | Value |
|---|---|
| `OPENEMR_BASE_URL` | `https://clinical-copilot-4kwb.onrender.com` |
| `OPENEMR_DASHBOARD_OIDC_CLIENT_ID` | confidential client id from OpenEMR admin (registered 2026-05-06) |
| `OPENEMR_DASHBOARD_OIDC_CLIENT_SECRET` | matching client secret (`sync: false` on Render) |
| `OPENEMR_DASHBOARD_REDIRECT_URI` | `http://localhost:8000/dashboard/auth/callback` (dev) or `https://clinical-agent-vsn0.onrender.com/dashboard/auth/callback` (prod) |
| `OPENEMR_DASHBOARD_COOKIE_SECRET` | random 32-byte string for HMAC-signing the session cookie (`sync: false`) |
| `OPENEMR_DASHBOARD_SECURE_COOKIES` | `1` in prod, unset in dev (so cookies work over HTTP localhost) |
| `OPENEMR_DASHBOARD_SPA_RETURN` | optional; defaults to `/dashboard/` |

## Auth flow

1. SPA loads → `fetchMe()` calls `GET /dashboard/api/me`.
2. If 401, `redirectToLogin()` sends the browser to `/dashboard/auth/login`.
3. BFF generates state + PKCE verifier, sets a short-lived signed login cookie, redirects to OpenEMR `/oauth2/default/authorize`.
4. User logs in via OpenEMR's normal login page. OpenEMR establishes its own legacy PHP session at the same time, which makes hybrid nav (R12) work without a second login.
5. OpenEMR redirects back to `/dashboard/auth/callback?code=...`. BFF validates state, exchanges code+verifier+secret with `client_secret_post`, stores tokens in process memory keyed by signed session cookie, redirects to the SPA.
6. All FHIR reads go through `GET /dashboard/api/fhir/<path>`. BFF proxies to `/apis/default/fhir/<path>` with the user's bearer token. Refresh-token rotation handles expiry.

## What's stubbed

`App.tsx` renders the dashboard shell with placeholder cards. U3–U6 of the implementation plan populate them:
- U3 — Patient header (R6) + 5 clinical cards (R7)
- U4 — Upcoming appointments (R8) + standing Meet surfacing (R2)
- U5 — Calendar / on-call scheduling flow (F1) — guided handoff to legacy OpenEMR per ADR-006 amendment
- U6 — Hybrid navigation links to legacy OpenEMR (R12)

See `docs/plans/2026-05-06-001-feat-w2-challenge-hybrid-dashboard-calendar-plan.md` for the full unit breakdown.
