# Render Migration — Phase 0 Inventory

**Status:** Phase 0 (read-only audit). Fly stack is untouched.
**Date:** 2026-05-04
**Driver:** Migration from Fly.io → Render with re-seed (no data preservation).

This document captures the current Fly state, the Render target shape, and the
exact mapping between them. Every later phase reads from this inventory.

---

## 1. Current Fly state (4 apps, region `iad`)

| Fly app | Type | Image / build | Volume | Public? | Memory | URL |
|---|---|---|---|---|---|---|
| `clinical-copilot-v2` | OpenEMR + Apache | `deploy/Dockerfile.fly` (multi-stage; openemr/openemr:7.0.2) | `openemr_sites_v2` (3 GB) → `/var/www/localhost/htdocs/openemr/sites` | Yes (HTTPS) | 1 GB | https://clinical-copilot-v2.fly.dev |
| `clinical-copilot-db-v2` | MariaDB 10.11 | `mariadb:10.11` | `mariadb_data` (3 GB) → `/var/lib/mysql` | **No** (6PN only) | 1 GB | `clinical-copilot-db-v2.internal:3306` |
| `clinical-agent-scaffold` | FastAPI agent | `Dockerfile.agent` (python:3.12-slim) | None | Yes (HTTPS) | 512 MB | https://clinical-agent-scaffold.fly.dev |
| `clinical-chat-ui` | Standalone Vite/React + nginx | `chat-ui/Dockerfile` (node:20-alpine build → nginx:1.27-alpine) | None | Yes (HTTPS) | 256 MB | https://clinical-chat-ui.fly.dev |

The chat-ui is **separate from** the embedded `/interface/copilot/` path inside OpenEMR. The embedded path is same-origin (Apache reverse-proxies to the agent). The standalone chat-ui is a different origin and reaches the agent via CORS. Both flows are in active use — both must migrate.

Coupling notes:

- OpenEMR runs on **exactly one machine** (`auto_stop_machines = "off"`, `min_machines_running = 1`, `--ha=false`) because PHP file sessions cannot be shared across instances.
- Apache reverse-proxies `/agent/*` to whatever URL is in `CLINICAL_AGENT_INTERNAL_URL` (currently the agent's public Fly URL — a previous workaround for IPv6-only `.internal` resolution on the agent side).
- The 7 smoke tests in `deploy/tests/integration/test_deployment.py` enforce: HTTPS, login page, FHIR metadata, no PHI leak unauthenticated, MariaDB port 3306 not publicly reachable, version-header hygiene.

## 2. Secrets currently set on Fly

These need to exist on Render with the **same names** (per `deploy/.env.example` and `scripts/deploy_fly.sh`).

### `clinical-copilot-db-v2` (MariaDB)
| Secret | Source | Notes |
|---|---|---|
| `MYSQL_ROOT_PASSWORD` | `openssl rand -hex 24` | Generated fresh on Render |
| `MYSQL_PASSWORD` | `openssl rand -hex 24` | Generated fresh on Render |
| `MYSQL_USER` | literal `openemr` | |
| `MYSQL_DATABASE` | literal `openemr` | |

### `clinical-copilot-v2` (OpenEMR)
| Secret | Source | Notes |
|---|---|---|
| `MYSQL_HOST` | DB hostname | On Fly: `clinical-copilot-db-v2.internal`. **On Render: `clinical-copilot-db` (private service hostname).** |
| `MYSQL_ROOT_PASS` | mirrors DB's `MYSQL_ROOT_PASSWORD` | |
| `MYSQL_USER` | literal `openemr` | |
| `MYSQL_PASS` | mirrors DB's `MYSQL_PASSWORD` | |
| `MYSQL_DATABASE` | literal `openemr` | |
| `OE_USER` | literal `admin` | |
| `OE_PASS` | `openssl rand -hex 16` | **Save this** — only printed once |

### `clinical-agent-scaffold` (FastAPI agent)
| Secret / env var | Current Fly value | Render plan |
|---|---|---|
| `OPENEMR_BASE_URL` | `https://clinical-copilot-v2.fly.dev` | `https://clinical-copilot.onrender.com` (full URL — agent code requires the protocol) |
| `OPENAI_API_KEY` | (live key) | Copy from Fly secret. Operator exports it locally before running `deploy_render.sh`. |
| `AGENT_DEMO_BYPASS` | `1` | `1` — enables `X-Agent-Demo-Role` header bypass of OpenEMR session validation. **Demo only**, never with real PHI. |
| `AGENT_LLM_CSV_TOOLS` | `1` | `1` — enables model-driven CSV cohort tool loop against `fixtures/sample-patients/`. Required for the demo flow. |
| `AGENT_CORS_ORIGINS` | `https://clinical-chat-ui.fly.dev` | `https://clinical-chat-ui.onrender.com` — allows the standalone chat-ui to call `/agent/*` cross-origin. |
| Any future Anthropic / Langfuse keys | (not set) | Copy if set |

No PHI/credentials are pulled from Fly — Render gets fresh-generated DB and OE_PASS values; only `OPENAI_API_KEY` carries over.

### `clinical-chat-ui` (standalone chat UI)
| Secret / env var | Current Fly value | Render plan |
|---|---|---|
| `VITE_AGENT_BASE_URL` | `https://clinical-agent-scaffold.fly.dev` (build arg in `chat-ui/fly.toml`) | `https://clinical-agent.onrender.com` — baked into the JS bundle at build time. Render passes envVars as Docker build args automatically. |

## 3. Render target shape (4 services, region `virginia`)

| Render service | Type | Source | Disk | Public? | Plan | Internal hostname |
|---|---|---|---|---|---|---|
| `clinical-copilot-db` | Private Service | `mariadb:10.11` | 3 GB → `/var/lib/mysql` | No | Starter | `clinical-copilot-db` |
| `clinical-copilot` | Web Service | `deploy/Dockerfile.fly` | 3 GB → `/var/www/localhost/htdocs/openemr/sites` | Yes | Standard (single instance) | n/a — public URL |
| `clinical-agent` | Web Service | `Dockerfile.agent` | None | Yes | Starter | `clinical-agent` |
| `clinical-chat-ui` | Web Service | `chat-ui/Dockerfile` | None | Yes | Starter | `clinical-chat-ui` |

Critical Render-specific properties this layout depends on:

1. **Private Service** type means no public URL is created — same property as Fly's omission of `[http_service]` on `fly.db.toml`. Smoke test `test_mysql_port_not_exposed` will pass.
2. **Web Services with persistent disks** must run as a **single instance** (Render does not allow scaling beyond 1 when a disk is attached). This matches OpenEMR's session requirement automatically.
3. **Internal DNS:** services in the same Render workspace + region resolve to each other by service name. `clinical-copilot` → `clinical-copilot-db:3306` will work without exposing 3306 publicly.
4. **No cold-start risk on Standard+:** Render web services on Starter plan or above stay warm. Free-tier services spin down after 15 min idle — we are not using free tier for OpenEMR.

## 4. Fly → Render config mapping

| Fly concept | Fly file | Render equivalent | Render file/UI |
|---|---|---|---|
| App | `fly.toml` `app =` | Service | `render.yaml` `services[].name` |
| Region | `primary_region = "iad"` | Region | `services[].region: virginia` |
| Build args | `[build.args]` | Build env | `services[].envVars` (build-time set on dashboard) |
| Persistent volume | `[[mounts]]` | Disk | `services[].disk` |
| HTTP service | `[http_service]` | Web Service type | `services[].type: web` |
| Private (no public URL) | omit `[http_service]` | Private Service type | `services[].type: pserv` |
| Single instance | `min_machines_running = 1`, `--ha=false` | Auto (with disk) | n/a — enforced by Render |
| Health check | `[[http_service.checks]]` | Health check path | `services[].healthCheckPath` |
| Region + memory | `[[vm]] size`, `memory` | Plan | `services[].plan` |
| Secrets | `fly secrets set` | Env vars (sync: false) | Render dashboard → Environment |

## 5. Cost comparison

| Item | Fly | Render (planned) |
|---|---|---|
| OpenEMR app | shared-cpu-1x / 1 GB → ~$5/mo | Standard (2 GB) → $25/mo |
| MariaDB | shared-cpu-1x / 1 GB → ~$5/mo | Starter Private Service → $7/mo |
| Agent | shared-cpu-1x / 512 MB → ~$2/mo | Starter Web Service → $7/mo |
| Chat UI | shared-cpu-1x / 256 MB (cold-start) → ~$1/mo | Starter Web Service → $7/mo |
| Disks | included in Fly volume | $0.25/GB/mo × 6 GB = $1.50/mo |
| **Total** | **~$13/mo** | **~$47.50/mo** |

Render is meaningfully more expensive; document this in the post-migration ADR
update so the cost decision is explicit. If cost matters more later, the
chat-ui and agent could move to Render's free tier (15-min cold start tolerated)
but the OpenEMR + DB pair must stay on paid plans.

## 6. Files that reference Fly URLs (need updates at cutover)

Searched the repo for the four Fly hostnames. Touch list for the cutover commit:

| Reference | File | Change |
|---|---|---|
| `clinical-copilot-v2.fly.dev` | `fly.toml`, `deploy/.env.example`, `.env.example`, `README.md`, `deploy/docs/deployment.md`, `deploy/README-fly-agent.md` | Replace with `clinical-copilot.onrender.com` |
| `clinical-agent-scaffold.fly.dev` | `fly.toml` `[env]`, `chat-ui/fly.toml` build args, deploy docs | Replace with `clinical-agent.onrender.com` |
| `clinical-chat-ui.fly.dev` | `deploy/README-fly-agent.md`, `deploy/docs/safe-rollout.md`, `chat-ui/README.md` | Replace with `clinical-chat-ui.onrender.com` |
| `clinical-copilot-db-v2.internal:3306` | `deploy/.env.example`, deploy docs | Replace with `clinical-copilot-db:3306` |
| `flyctl` / `fly deploy` mentions | `README.md`, all of `deploy/docs/*.md`, `Makefile`, `scripts/*.sh` | Add Render parallel section; do not delete Fly section yet |

Do **not** rewrite the existing Fly content during cutover. Keep both sections side-by-side until phase 7 (decommission). This preserves the rollback path.

## 7. Smoke test target after cutover

The seven existing tests in `deploy/tests/integration/test_deployment.py` are URL-driven via `DEPLOYED_URL`. To run against Render:

```bash
DEPLOYED_URL=https://clinical-copilot.onrender.com \
  pytest deploy/tests/integration/test_deployment.py -v
```

All seven must pass before phase 5 (cutover). One additional manual check
required: open `${DEPLOYED_URL}/interface/copilot/` while logged into OpenEMR
and confirm the embedded chat round-trips through `/agent/*` to the agent service.

## 8. Open items for phase 1

1. **Decide on Render plan tier** for OpenEMR. Standard ($25/mo, 2 GB RAM) vs. Starter ($7/mo, 512 MB). OpenEMR's auto-installer is memory-hungry on first boot — Standard is the safer pick for the MVP migration.
2. **Confirm Synthea import works** against a fresh Render MariaDB. The existing `scripts/import_synthea_to_openemr.py` uses MYSQL_HOST env var — should work as-is with the Render hostname.
3. **Decide on rollback window length.** 48h or 72h? Defaults to 72h in the runbook.
