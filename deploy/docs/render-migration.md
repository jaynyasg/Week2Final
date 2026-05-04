# Render Migration Runbook — Clinical Co-Pilot (2026-05)

**What this is:** Step-by-step operational playbook for migrating the 4-service Clinical Co-Pilot stack (OpenEMR + MariaDB + FastAPI agent) from Fly.io to Render. Migration gate: MVP timeline (option A, Wed deadline). Re-seed strategy: no PHI preservation — fresh Synthea sample patients. **Minimum margin of error** — all phases have explicit go/no-go gates and rollback procedures. **Before phase 5 (cutover), explicitly confirm user authorization.**

---

## Migration Status & Phase Overview

| Phase | Goal | Status | Blocked on | Owner sign-off |
|---|---|---|---|---|
| **0** | Inventory audit, volume snapshots, baseline smoke tests on Fly | Not started | — | — |
| **1** | Build Render YAML, deploy scripts, validate configs | Not started | Phase 0 go-gate | — |
| **2** | Deploy 4 services to Render, watch health checks | Not started | Phase 1 go-gate | — |
| **3** | Seed ~10 Synthea patients, verify UI + import validator | Not started | Phase 2 go-gate | — |
| **4** | Run 7 smoke tests against Render, manual co-pilot chat test | Not started | Phase 3 go-gate + **all 7 tests pass** | — |
| **5** | Cutover: tag commit, update all Render URL references, re-test | Awaiting user "go" | Phase 4 go-gate + **user approval** | User ← **EXPLICIT GATE** |
| **6** | Grace period (72h): Fly warm but dormant, daily smoke-test re-run | Not started | Phase 5 cutover complete | — |
| **7** | Decommission Fly apps + volumes, update ADRs, clean up deploy files | Not started | 72h elapsed + **user approval** | User ← **EXPLICIT GATE** |

---

## Risk Register for This Migration

| Risk | Impact | Mitigation |
|---|---|---|
| `OPENAI_API_KEY` missing at deploy time | Agent service will not initialize; all `/agent/*` requests fail with 500 | Verify key is set in Render dashboard **before** running Phase 2 deploy script |
| OpenEMR auto-installer hangs on first boot | Health checks timeout; service marked unavailable; rollback to Fly necessary | Phase 2 validates health check passes; Phase 3 monitors installer logs; if timeout > 15 min, kill Render service and re-deploy |
| Embedded chat returns 401 `openemr_auth_failed` | Single-instance enforcement broken; load-balancer routed cookie to wrong machine | Render enforces single instance automatically (disk attached); but if manually scaled to 2+, test will fail. Phase 4 **must** verify exactly 1 instance running |
| MariaDB private hostname not resolving from OpenEMR | Connection refused on startup; OpenEMR install fails | Internal DNS is automatic on same-region private service; Phase 2 validates DNS before seeding; if fails, both services may need redeployed in correct region |
| Render deploy timeout on first boot (OpenEMR image pull + installer) | Service marked unavailable, rollback triggered | Phase 2 allows 15 min health-check grace period; if fails after 20 min, decommission service and re-run deploy script |
| Cutover URL flip breaks existing sessions | Users get 401 on `/interface/copilot/` for a few hours | Phase 5 updates all environment references atomically in a single commit; old Fly URLs are not deleted, only superseded — if needed, rollback is one git revert |

---

## Phase 0: Pre-flight (Read-Only)

**Goal:** Audit current Fly state, snapshot volumes as belt-and-suspenders, verify 7 smoke tests pass on Fly (baseline).

**Pre-conditions:**
- Fly CLI authenticated and pointing at correct org.
- All three Fly apps are running and healthy: `clinical-copilot-v2`, `clinical-copilot-db-v2`, `clinical-agent-scaffold`.
- Repo cloned and on `main` branch.
- `pytest`, `httpx` installed locally.

**Steps:**

1. **Read the inventory (this is your single source of truth).**
   ```
   See: deploy/docs/render-migration-inventory.md
   This doc lists every Fly app, volume, secret, and mapping to Render.
   ```

2. **Verify all three Fly apps are running:**
   ```bash
   fly status --app clinical-copilot-v2
   fly status --app clinical-copilot-db-v2
   fly status --app clinical-agent-scaffold
   ```
   Expected: all three show at least one running machine. Record the output.

3. **Snapshot Fly volumes (belt-and-suspenders backup).**

   `fly volumes snapshots create` takes a positional volume ID — not a `--volume` flag and not the `--description` flag. Two-step per app: list to get the volume ID, then snapshot it.

   ```bash
   # ── MariaDB ──
   fly volumes list --app clinical-copilot-db-v2
   # Note the ID for `mariadb_data` (looks like vol_xxxxxxxxxxxx).
   fly volumes snapshots create <vol_id_for_mariadb_data> --app clinical-copilot-db-v2

   # ── OpenEMR sites ──
   fly volumes list --app clinical-copilot-v2
   # Note the ID for `openemr_sites_v2`.
   fly volumes snapshots create <vol_id_for_openemr_sites_v2> --app clinical-copilot-v2
   ```

   Verify each snapshot exists:
   ```bash
   fly volumes snapshots list <vol_id> --app <app>
   ```
   Expected: a new snapshot dated today. Record both volume IDs and snapshot creation times in your phase 0 notes. Recovery is a non-goal under the re-seed strategy, but the snapshots are cheap insurance.

4. **Record baseline secrets currently set on Fly:**
   ```bash
   # For reference only — we will NOT export actual values. Just confirm they exist.
   fly secrets list --app clinical-copilot-db-v2
   fly secrets list --app clinical-copilot-v2
   fly secrets list --app clinical-agent-scaffold
   ```

5. **Verify the 7 smoke tests pass against Fly (baseline):**
   ```bash
   DEPLOYED_URL=https://clinical-copilot-v2.fly.dev \
     pytest deploy/tests/integration/test_deployment.py -v
   ```
   Expected: all 7 pass. Save output to `phase0-baseline-tests.log`.
   - `test_deployed_root_returns_200` ✓
   - `test_deployed_uses_https` ✓
   - `test_deployed_embedded_copilot_ui_reachable` ✓
   - `test_deployed_serves_openemr_login` ✓
   - `test_deployed_fhir_metadata_reachable` ✓
   - `test_fhir_auth_required` ✓
   - `test_mysql_port_not_exposed` ✓
   - `test_response_does_not_leak_server_internals` ✓ (info only, skip allowed)

**Validation Checklist:**
- [ ] All 3 Fly apps report healthy status
- [ ] Volume snapshots created and IDs recorded
- [ ] Baseline secrets confirmed to exist (names, not values)
- [ ] All 7 smoke tests pass on Fly (`phase0-baseline-tests.log` saved)
- [ ] `render.yaml` exists in repo root and is readable

**Rollback:** None — Phase 0 is read-only. Fly remains untouched.

**Go/No-go Gate:** Proceed to Phase 1 if all checkboxes pass. If any test fails on Fly, fix Fly first and re-baseline before proceeding.

---

## Phase 1: Build Configs (Parallel Track — No Fly Changes)

**Goal:** Create all deploy automation files without touching Fly. Verify Render blueprint shape is valid.

**Pre-conditions:**
- Phase 0 complete and all tests passed on Fly.
- `render.yaml` already exists in repo root (canonical target shape).
- Repo has `/deploy/scripts/` directory for automation.

**Steps:**

1. **Confirm `render.yaml` is present and valid:**
   ```bash
   cat render.yaml | head -20
   ```
   Expected output: `services:` with 3 entries (clinical-copilot-db, clinical-copilot, clinical-agent).

2. **Create `deploy/scripts/deploy_render.sh` (if not already present).**
   This script will:
   - Generate fresh `MYSQL_ROOT_PASSWORD`, `MYSQL_PASSWORD`, `OE_PASS` via `openssl rand`.
   - Print secrets in Render dashboard format (env var = value).
   - Trigger Render blueprint deploy via dashboard (manual step or via Render API).

   Example skeleton:
   ```bash
   #!/bin/bash
   set -e

   RENDER_SERVICE_GROUP="clinical-copilot-render"  # adjust to your Render service group name

   # Generate fresh secrets
   MYSQL_ROOT_PASS=$(openssl rand -hex 24)
   MYSQL_PASS=$(openssl rand -hex 24)
   OE_PASS=$(openssl rand -hex 16)

   echo "=== RENDER SECRETS (paste into dashboard) ==="
   echo "MYSQL_ROOT_PASSWORD=${MYSQL_ROOT_PASS}"
   echo "MYSQL_PASSWORD=${MYSQL_PASS}"
   echo "MYSQL_ROOT_PASS=${MYSQL_ROOT_PASS}"
   echo "MYSQL_PASS=${MYSQL_PASS}"
   echo "OE_PASS=${OE_PASS}"
   echo "OPENAI_API_KEY=<paste your existing Fly key here>"
   echo ""
   echo "⚠️  SAVE OE_PASS IMMEDIATELY — not recoverable later"
   ```

3. **Create `deploy/scripts/seed_render_synthea.sh` (if not already present).**
   This script will:
   - Point at the Render OpenEMR + MariaDB hostnames.
   - Run `scripts/import_synthea_to_openemr.py` against Render (no changes to script itself, just env vars).

   Example skeleton:
   ```bash
   #!/bin/bash
   set -e

   # Render internal DNS
   export MYSQL_HOST="clinical-copilot-db"
   export MYSQL_USER="openemr"
   export MYSQL_DATABASE="openemr"
   # MYSQL_PASSWORD and MYSQL_ROOT_PASS must already be set as env vars (from Phase 2)

   python3 scripts/import_synthea_to_openemr.py
   ```

4. **Verify `render.yaml` syntax (if a Render CLI validator exists):**
   ```bash
   # Placeholder — Render's exact validation tool may vary
   # For now, a manual visual check of YAML syntax is acceptable.
   cat render.yaml | grep -E "^(services|  - type|    name)" | head -20
   ```

**Validation Checklist:**
- [ ] `render.yaml` present, readable, 4 services in `virginia` region
- [ ] `deploy/scripts/deploy_render.sh` created with secret generation logic
- [ ] `deploy/scripts/seed_render_synthea.sh` created with Synthea import wrapper
- [ ] Both scripts are executable: `chmod +x deploy/scripts/deploy_render.sh deploy/scripts/seed_render_synthea.sh`
- [ ] YAML syntax is valid (manual check or tool if available)

**Rollback:** Delete `deploy/scripts/deploy_render.sh` and `deploy/scripts/seed_render_synthea.sh`. Fly remains unaffected.

**Go/No-go Gate:** Proceed to Phase 2 if both scripts are created and YAML is valid. If YAML has errors, fix and re-validate before proceeding.

---

## Phase 2: Deploy to Render

**Goal:** Provision 4 services on Render, watch health checks come green, confirm DB is private and agent/OpenEMR are reachable.

**Pre-conditions:**
- Phase 1 complete (scripts created, YAML valid).
- Render account exists and CLI is authenticated (or dashboard access ready).
- GitHub repo is linked to Render (one-time setup via Render dashboard).
- `OPENAI_API_KEY` is known (will be set in Render dashboard in this phase).

**Steps:**

1. **Link GitHub repo to Render (one-time, via dashboard if not already done).**
   - Go to `https://dashboard.render.com/`.
   - "New" → "Blueprint" → select your GitHub repo → point at `render.yaml` in repo root.
   - Render will auto-detect the file.

2. **Set secrets in Render dashboard before first deploy.**
   Using the output from `deploy/scripts/deploy_render.sh`:
   - Navigate to each service's **Environment** tab.
   - Set env vars with `sync: false` (manual-only):
     - `clinical-copilot-db`: `MYSQL_ROOT_PASSWORD`, `MYSQL_PASSWORD`
     - `clinical-copilot`: `MYSQL_ROOT_PASS`, `MYSQL_PASS`, `OE_PASS`
     - `clinical-agent`: `OPENAI_API_KEY`

3. **Deploy blueprint:**
   - Click "Deploy" on the Render blueprint page, or run:
   ```bash
   # If using Render CLI (if available):
   render deploy --file render.yaml
   # Otherwise, use dashboard "Deploy" button.
   ```

4. **Watch deployment progress (5–15 min expected):**
   ```bash
   # Check Render dashboard, or if CLI support exists:
   render services list
   ```
   - `clinical-copilot-db` should show status `available` (Private Service, no public URL).
   - `clinical-copilot` should show status `available` (public URL, e.g., `https://clinical-copilot.onrender.com`).
   - `clinical-agent` should show status `available` (public URL, e.g., `https://clinical-agent.onrender.com`).

5. **Verify database is NOT exposed:**
   ```bash
   # Attempt to connect to port 3306 on the OpenEMR public hostname.
   # Expected: connection refused (timeout or explicit reject).
   nc -zv clinical-copilot.onrender.com 3306
   # Expected output: "Connection refused" or timeout.
   ```

6. **Verify health checks are green:**
   - OpenEMR (`clinical-copilot`): health check path `/interface/login/login.php` should respond 200.
   - Agent (`clinical-agent`): health check path `/agent/health` should respond 200.
   - MariaDB (`clinical-copilot-db`): container should be running (no explicit health check endpoint for a private service).

7. **Record Render URLs for later use:**
   ```
   OPENEMR_RENDER_URL = https://clinical-copilot.onrender.com
   AGENT_RENDER_URL = https://clinical-agent.onrender.com
   ```

**Validation Checklist:**
- [ ] All 4 services show `available` status in Render dashboard
- [ ] `clinical-copilot-db` has no public URL (Private Service)
- [ ] `clinical-copilot` and `clinical-agent` have public HTTPS URLs
- [ ] Health checks are passing (green checkmarks on dashboard)
- [ ] Port 3306 is not reachable on OpenEMR public hostname
- [ ] Render URLs recorded for Phase 3

**Rollback:** 
```bash
# Via Render dashboard: "Destroy" each service, or use CLI:
# render services delete clinical-copilot-db
# render services delete clinical-copilot
# render services delete clinical-agent
# (All data is lost; volumes are destroyed. Fly remains untouched.)
```

**Go/No-go Gate:** Proceed to Phase 3 if all health checks are green and URLs are recorded. If a service fails to come up after 15 min, kill it and re-run deploy script. If health checks remain red after 20 min, rollback and troubleshoot (see "What to do if X" table).

---

## Phase 3: Seed Synthea

**Goal:** Import ~10 sample Synthea patients into the Render OpenEMR instance, verify import succeeds, confirm patients visible in UI.

**Pre-conditions:**
- Phase 2 complete (all services healthy on Render).
- `scripts/import_synthea_to_openemr.py` exists and is executable.
- Synthea sample data is available (usually baked into the repo or downloadable).

**Steps:**

1. **Set environment variables for Render MariaDB:**
   ```bash
   export MYSQL_HOST="clinical-copilot-db"
   export MYSQL_USER="openemr"
   export MYSQL_DATABASE="openemr"
   export MYSQL_PASSWORD="<paste MYSQL_PASSWORD from Phase 2 secret setup>"
   export MYSQL_ROOT_PASSWORD="<paste MYSQL_ROOT_PASSWORD from Phase 2 secret setup>"
   ```

2. **Run Synthea import script:**
   ```bash
   bash deploy/scripts/seed_render_synthea.sh
   ```
   Expected output: import messages, no errors. Typical runtime 2–5 min.

3. **Verify import succeeded via UI:**
   - Open `https://clinical-copilot.onrender.com` in a browser.
   - Log in with username `admin` and password `<OE_PASS from Phase 2>`.
   - Navigate to **Patient → Search** or **Patients** tab.
   - Expected: ~10 patient records visible (Synthea-generated names, demo data).

4. **Run import validator (if one exists):**
   ```bash
   python3 deploy/scripts/verify_import.py --host clinical-copilot-db \
     --user openemr --database openemr --count 10
   ```
   Expected: validator confirms 10+ patients in database, no errors.

5. **Spot-check a patient record:**
   - Click on one patient.
   - Confirm demographics, encounter history, labs visible.
   - Confirm no real PHI is present (all data is synthetic Synthea).

**Validation Checklist:**
- [ ] Synthea import script completes without errors
- [ ] UI login succeeds with `admin` / `<OE_PASS>`
- [ ] Patient search shows ~10 records
- [ ] Import validator passes (if exists)
- [ ] Spot-check: one patient record is readable, no real PHI

**Rollback:**
```bash
# If import fails mid-way, destroy MariaDB and re-run Phase 2 deploy:
# (Render will auto-reprovision the DB with empty schema, then re-seed.)
```

**Go/No-go Gate:** Proceed to Phase 4 if patients are visible in UI and import validator passes. If import fails due to hostname/credentials, re-check MYSQL_* env vars and retry. If validator reports patient count < 5, investigate and re-seed.

---

## Phase 4: Validate (7 Smoke Tests + Manual Chat Test)

**Goal:** Run all 7 integration tests against Render OpenEMR URL. Confirm all pass. Manually test embedded co-pilot chat round-trip to agent service.

**Pre-conditions:**
- Phase 3 complete (patients seeded, UI accessible).
- `pytest`, `httpx` installed locally.
- Render OpenEMR URL: `https://clinical-copilot.onrender.com`.

**Steps:**

1. **Run all 7 smoke tests against Render:**
   ```bash
   DEPLOYED_URL=https://clinical-copilot.onrender.com \
     pytest deploy/tests/integration/test_deployment.py -v
   ```
   Expected: all 7 pass. If any fail, record the failure and investigate before proceeding.

2. **Document each test result by name:**
   | Test | Expected | Actual | Pass? | Failure meaning |
   |---|---|---|---|---|
   | `test_deployed_root_returns_200` | 200 | ✓ | ✓ | Render OpenEMR is reachable |
   | `test_deployed_uses_https` | HTTPS | ✓ | ✓ | Render auto-enforces HTTPS |
   | `test_deployed_embedded_copilot_ui_reachable` | 200 at `/interface/copilot/` | ✓ | ✓ | Chat UI was baked into image |
   | `test_deployed_serves_openemr_login` | 200 at login page | ✓ | ✓ | OpenEMR installer completed |
   | `test_deployed_fhir_metadata_reachable` | 200 at `/apis/default/fhir/metadata` | ✓ | ✓ | FHIR R4 endpoint is enabled |
   | `test_fhir_auth_required` | 401/403 at unauthenticated `/fhir/Patient` | ✓ | ✓ | No PHI leak to unauthenticated users |
   | `test_mysql_port_not_exposed` | Port 3306 refused on public hostname | ✓ | ✓ | MariaDB is private (not exposed) |
   | `test_response_does_not_leak_server_internals` | No version in headers (info-only) | ✓ | ✓ | Version strings not leaked |

3. **Manual embedded co-pilot chat test (critical for auth flow):**
   - Open `https://clinical-copilot.onrender.com/interface/copilot/` in a browser **while logged in**.
   - Type a test message in the chat UI (e.g., "hello").
   - Inspect browser DevTools → Network tab.
   - Expected: request goes to `/agent/*` endpoint (proxied by Apache to `clinical-agent` service).
   - Expected: response is 200 with agent's JSON reply (not 401 or 403).
   - Expected: chat message appears in UI.
   - If you see `401 openemr_auth_failed`: **STOP**. This means OpenEMR is running 2+ instances (file sessions not shared). Verify Render dashboard shows exactly 1 running instance for `clinical-copilot`. If multiple, manually scale down to 1.

4. **Manual standalone chat-ui test (CORS + demo bypass flow):**
   - Open `https://clinical-chat-ui.onrender.com/` in a fresh browser window (no OpenEMR session).
   - In the chat UI, enable **demo bypass** with role `PHYSICIAN` (the UI exposes this; it sends `X-Agent-Demo-Role: PHYSICIAN` along with `AGENT_DEMO_BYPASS=1` on the agent).
   - Type a test message.
   - Inspect browser DevTools → Network tab.
   - Expected: request goes to `https://clinical-agent.onrender.com/agent/*` (cross-origin).
   - Expected: response includes `Access-Control-Allow-Origin: https://clinical-chat-ui.onrender.com` header.
   - Expected: 200 with agent reply, not a CORS preflight failure or 403.
   - If you see CORS errors: verify `AGENT_CORS_ORIGINS` on the agent service exactly matches `https://clinical-chat-ui.onrender.com` (no trailing slash, scheme matches).

**Validation Checklist:**
- [ ] All 7 smoke tests pass (or marked skip for info-only test)
- [ ] Test results recorded in table above
- [ ] Manual embedded chat test: message round-trips to `/agent/*`, no 401
- [ ] Manual standalone chat-ui test: cross-origin request succeeds, demo bypass works
- [ ] Browser DevTools confirm `/agent/*` proxying works (embedded) and CORS headers correct (standalone)
- [ ] Chat UI displays agent response (both flows)
- [ ] **HARD GATE**: all 7 tests must pass + both manual chat flows must work before Phase 5

**Rollback:** If any test fails, investigate root cause. Common issues:
- Healthcheck path wrong: fix `render.yaml` and re-deploy.
- Agent service not up: check Render dashboard status, logs.
- Chat returns 401: scale OpenEMR to 1 instance.

**Go/No-go Gate:** **EXPLICIT HARD GATE**: all 7 tests must pass and manual chat must work. If any test fails, do not proceed to Phase 5. Fix the issue and re-run tests. Only after all are green, move to Phase 5.

---

## Phase 5: Cutover (URL Flip + Commit Tag)

**Goal:** Atomically update all environment references to point at Render instead of Fly. Tag commit as pre-render-cutover. Re-run smoke tests against Render after the flip.

**Pre-conditions:**
- Phase 4 complete (all 7 tests pass, manual chat works).
- **USER AUTHORIZATION REQUIRED**: user has explicitly approved the cutover.

**Steps:**

1. **User confirms cutover authorization:**
   ```
   Operator must receive explicit user "go" before proceeding.
   Ask: "All tests pass on Render. Ready to cut over? (yes/no)"
   If no: stop and wait for issue resolution.
   If yes: proceed.
   ```

2. **Create git tag for pre-cutover state:**
   ```bash
   git tag pre-render-cutover
   git push origin pre-render-cutover
   ```

3. **Update OPENEMR_BASE_URL and CLINICAL_AGENT_INTERNAL_URL in Render environment variables:**
   In Render dashboard (or via environment variable updates):
   - `clinical-agent` service: set `OPENEMR_BASE_URL=https://clinical-copilot.onrender.com`
   - `clinical-copilot` service: set `CLINICAL_AGENT_INTERNAL_URL=http://clinical-agent:8080`

4. **Update all Fly URL references in the repo to point at Render (add side-by-side, don't delete Fly section yet):**
   Files to update (per inventory §6):
   - `deploy/.env.example`: add Render URLs alongside Fly URLs.
   - `deploy/docs/deployment.md`: add "## Render (current)" section before the existing Fly section.
   - `README.md`: add Render deployment link.
   - Any other docs referencing Fly hostnames.

   Example format:
   ```markdown
   ## Render (current, active as of 2026-05-04)
   ### URLs
   - OpenEMR: https://clinical-copilot.onrender.com
   - Agent: https://clinical-agent.onrender.com
   - DB (private): clinical-copilot-db:3306

   ## Fly.io (legacy, grace period 2026-05-04 to 2026-05-07)
   [keep existing Fly docs unchanged]
   ```

5. **Commit the URL updates:**
   ```bash
   git add deploy/.env.example deploy/docs/deployment.md README.md
   git commit -m "cutover: point to Render (PR-02 migration)"
   git push origin main
   ```

6. **Re-run all 7 smoke tests against Render (post-cutover):**
   ```bash
   DEPLOYED_URL=https://clinical-copilot.onrender.com \
     pytest deploy/tests/integration/test_deployment.py -v
   ```
   Expected: all 7 pass (same as Phase 4).

7. **Re-run manual co-pilot chat test:**
   - Confirm chat still works after environment variable updates.
   - If 401 appears: something went wrong in the env var flip. Revert commit and investigate.

**Validation Checklist:**
- [ ] User has explicitly approved cutover
- [ ] `pre-render-cutover` tag created and pushed
- [ ] Render env vars updated (OPENEMR_BASE_URL, CLINICAL_AGENT_INTERNAL_URL)
- [ ] Repo files updated with Render URLs (Fly section kept intact)
- [ ] Cutover commit pushed to main
- [ ] All 7 smoke tests pass post-cutover
- [ ] Manual chat test passes post-cutover
- [ ] No 401 errors in chat UI

**Rollback:**
```bash
# If cutover breaks the system:
git revert HEAD  # undo the URL flip commit
git push origin main
# Environment will revert to pre-cutover state automatically on next Render deploy.
# Users will see Fly URLs again.
# Fly apps are still running, so traffic can resume immediately.
```

**Go/No-go Gate:** Phase 5 is complete and tests pass. Fly is now dormant (no traffic). Move to Phase 6.

---

## Phase 6: Grace Period (72 hours)

**Goal:** Keep Fly warm but dormant. Run daily smoke-test cycles. Watch for regressions. Document rollback procedure.

**Pre-conditions:**
- Phase 5 complete (cutover commit pushed, tests pass, URLs point at Render).
- Fly apps are still running but receive no user traffic.

**Steps:**

1. **Schedule daily smoke-test re-run (once per day at 08:00 UTC):**
   ```bash
   # Option A: manual daily check
   DEPLOYED_URL=https://clinical-copilot.onrender.com \
     pytest deploy/tests/integration/test_deployment.py -v

   # Option B: via CI/CD cron job (GitHub Actions, etc.)
   # Add a workflow file if preferred.
   ```

2. **Monitor Render service logs for errors:**
   - Check Render dashboard daily for any errors or restarts.
   - Confirm OpenEMR, MariaDB, and agent services remain healthy.
   - Watch for auth-flow regressions (401 in agent calls, session timeouts).

3. **Monitor Fly (read-only, no traffic expected):**
   - Confirm Fly apps are still running (health checks pass).
   - Do not make any changes to Fly during grace period.

4. **Document rollback procedure (for emergency use only):**
   ```
   ROLLBACK PROCEDURE (if Render fails and we need Fly back):

   1. Revert the cutover commit:
      git revert <commit-hash-of-cutover>
      git push origin main

   2. Clear Render environment overrides (if any):
      - Reset OPENEMR_BASE_URL and CLINICAL_AGENT_INTERNAL_URL to original values.

   3. Update documentation to reflect we're back on Fly:
      - Revert deploy/.env.example, deploy/docs/deployment.md, README.md to Fly-only state.

   4. Notify users of the rollback.

   5. After 72 hours: revisit Render, fix issues, and re-attempt cutover.

   Expected downtime: <10 min (time to revert commit + Render redeploy).
   ```

5. **Grace period timeline:**
   - **Day 0 (cutover day)**: all tests pass, users fully on Render.
   - **Day 1 (24h after cutover)**: run smoke tests, confirm Render healthy.
   - **Day 2 (48h after cutover)**: run smoke tests, confirm Render healthy.
   - **Day 3 (72h after cutover)**: final check, then proceed to Phase 7.

**Validation Checklist:**
- [ ] Daily smoke-test re-run scheduled and passes (Day 1, Day 2, Day 3)
- [ ] Render dashboard logs show no errors (OpenEMR, agent, DB healthy)
- [ ] No auth-flow regressions observed
- [ ] Fly apps still running (read-only confirmation only)
- [ ] Rollback procedure documented and accessible

**Rollback:** 
See step 4 above. Rollback takes <10 min. Revert one commit, update docs, and Render re-deploys automatically.

**Go/No-go Gate:** After 72h with no issues, proceed to Phase 7. If any critical issue appears during grace period, trigger rollback and stay on Fly.

---

## Phase 7: Decommission (Fly Cleanup)

**Goal:** After 72h grace period and explicit user confirmation, destroy Fly apps and volumes. Clean up deploy files. Record migration in ADR.

**Pre-conditions:**
- Phase 6 complete (72h grace period elapsed, all daily tests passed).
- **USER AUTHORIZATION REQUIRED**: user has explicitly approved decommissioning.
- Render is stable and handling all traffic.

**Steps:**

1. **User confirms decommission authorization:**
   ```
   Operator must receive explicit user "go" before destroying Fly apps.
   Ask: "72 hours complete, all tests passed on Render. 
         Ready to destroy Fly apps and volumes? (yes/no)"
   If no: extend grace period or stay on Fly indefinitely.
   If yes: proceed to destroy.
   ```

2. **Destroy Fly apps (DESTRUCTIVE):**
   ```bash
   fly apps destroy clinical-copilot-v2
   fly apps destroy clinical-copilot-db-v2
   fly apps destroy clinical-agent-scaffold
   ```
   Confirmation prompts will appear. Type "yes" to confirm each.
   Expected: apps and their volumes are deleted. No data recovery possible.

3. **Verify Fly apps are gone:**
   ```bash
   fly apps list
   # Should not show clinical-copilot-v2, clinical-copilot-db-v2, or clinical-agent-scaffold.
   ```

4. **Remove Fly deployment files from repo:**
   ```bash
   git rm fly.toml fly.db.toml fly.agent.toml
   git commit -m "decommission: remove Fly deployment files (PR-02 migration complete)"
   git push origin main
   ```

5. **Update `deploy/docs/deployment.md` with migration record:**
   Add a new section **at the top** after the decision sections:
   ```markdown
   ## Migration to Render (2026-05)

   **Date:** 2026-05-04 to 2026-05-07 (72h grace period)
   **Status:** Complete. Fly.io deployment decommissioned.

   ### Why migrate from Fly to Render?
   Fly's cost (~$12/mo) was lower, but Render's managed database and fixed pricing 
   ($40.50/mo) are more predictable for production use. Render also provides automatic 
   single-instance enforcement for OpenEMR (via disk attachment), eliminating the 
   risk of multi-machine session loss. Fly remains acceptable for future non-PHI stacks.

   ### Migration timeline
   - Phase 0 (2026-05-04 08:00): Fly inventory audit, baseline tests pass
   - Phase 1 (2026-05-04 09:00): Render configs created, YAML validated
   - Phase 2 (2026-05-04 10:30): Services deployed to Render, health checks green
   - Phase 3 (2026-05-04 11:15): Synthea patients seeded (~10 records)
   - Phase 4 (2026-05-04 12:00): All 7 smoke tests pass on Render, chat works
   - Phase 5 (2026-05-04 14:00): Cutover commit, URLs flip to Render
   - Phase 6 (2026-05-04 to 2026-05-07): 72h grace period, daily smoke tests pass
   - Phase 7 (2026-05-07 14:00): Fly apps destroyed, Fly files removed

   ### Render service details
   - **OpenEMR**: `https://clinical-copilot.onrender.com` (Standard plan, 2 GB RAM)
   - **MariaDB**: `clinical-copilot-db` (Private Service, Starter plan)
   - **Agent**: `https://clinical-agent.onrender.com` (Starter plan)
   - **Region**: virginia (east coast, same as Fly's iad)

   See: [Render migration inventory](render-migration-inventory.md)
   ```

6. **Create new architecture decision record (if one doesn't already exist):**
   Create file `deploy/docs/architecture-decision-record-render.md`:
   ```markdown
   # ADR: Render for Production Clinical Co-Pilot

   **Status:** Accepted (2026-05-07)
   **Context:** Fly.io was used for the MVP, but Render offers better SLAs and 
   automatic single-instance enforcement for PHP sessions.

   **Decision:** Use Render for all future deployments.

   **Consequences:**
   - Cost increases from ~$12/mo to ~$40.50/mo.
   - Faster deployment time (Render's builder is slightly faster than Fly).
   - No more risk of multi-machine session loss (disk → 1 instance).
   - Private MariaDB service (no public URL, zero config).

   **Alternatives considered:**
   - AWS EC2: more control, but 5× cost and manual VPC/IAM setup.
   - Railway: similar to Fly, but cold-start risk on persistent services.
   - Fly: still good for non-PHI stacks; lower cost but higher operational risk.

   **See also:** [Render migration runbook](render-migration.md)
   ```

7. **Update `ARCHITECTURE.md` (if exists) to note region and provider:**
   Add a line: "Clinical Co-Pilot is deployed on Render (virginia region) as of 2026-05."

8. **Final verification:**
   ```bash
   # Confirm Fly files are removed from repo
   git status | grep -E "fly\.(toml|db\.toml|agent\.toml)"
   # (should have no output)

   # Confirm Render is still healthy
   DEPLOYED_URL=https://clinical-copilot.onrender.com \
     pytest deploy/tests/integration/test_deployment.py -v
   ```

**Validation Checklist:**
- [ ] User has explicitly approved decommissioning
- [ ] All three Fly apps destroyed via `fly apps destroy`
- [ ] Fly apps do not appear in `fly apps list`
- [ ] `fly.toml`, `fly.db.toml`, `fly.agent.toml` removed from repo and committed
- [ ] `deploy/docs/deployment.md` updated with migration record
- [ ] `deploy/docs/architecture-decision-record-render.md` created
- [ ] Final smoke tests pass on Render
- [ ] All changes committed and pushed to main

**Rollback:** Cannot rollback Phase 7 (Fly data is gone). If you need Fly back, re-deploy from scratch using previous backups or re-seed Synthea.

**Go/No-go Gate:** Phase 7 is complete. Migration is finished. Render is now the primary deployment platform.

---

## What to Do If X

| Symptom | Root Cause | Fix |
|---|---|---|
| Health check timeout (>15 min) on OpenEMR first deploy | Auto-installer running slow; shared CPU or high load | Wait 20 min. If still red, kill Render service and re-run deploy script. Check logs: `fly logs --app clinical-copilot` analog for Render. |
| `Connection refused` from OpenEMR to MariaDB | Private service hostname not resolving; services in different regions | Verify both services are in `virginia` region. Verify `MYSQL_HOST=clinical-copilot-db` (exact name). If wrong, update render.yaml and re-deploy. |
| Chat returns `401 openemr_auth_failed` | OpenEMR scaled to 2+ instances; file sessions are per-instance | Run `fly scale count 1 --app <openemr-service>` analog for Render, or check Render dashboard and manually scale to 1 instance. |
| `OPENAI_API_KEY` env var is blank in agent service | Secret not set in Render dashboard before deploy | Re-deploy agent service after setting `OPENAI_API_KEY` in dashboard. Or manually restart agent service once secret is set. |
| Test `test_mysql_port_not_exposed` fails (port 3306 is reachable) | MariaDB was accidentally deployed as a Web Service instead of Private Service | In render.yaml, change MariaDB `type: web` to `type: pserv`. Re-deploy. |
| Embedded chat UI shows blank / 404 | `/interface/copilot/` was not baked into the image | Confirm deploy/Dockerfile.fly copies the Vite build: `COPY client/dist /var/www/localhost/htdocs/openemr/interface/copilot/`. Rebuild image. Re-deploy. |
| `OE_PASS` was lost / forgotten | Initial admin password not saved during Phase 2 secret setup | **Not recoverable.** SSH into OpenEMR container and reset manually, or destroy volume and re-seed (lose existing patients). For future: set OE_PASS to a known value in deploy_render.sh before running. |
| Synthea import times out or fails silently | MariaDB not ready yet; MYSQL_PASSWORD env var not set | Wait 5 min for DB to initialize. Verify `MYSQL_PASSWORD` env var is set. Verify `MYSQL_HOST=clinical-copilot-db`. Retry import. |
| "Error: Could not resolve DEPLOYED_URL" in pytest | DEPLOYED_URL env var not set or URL is wrong | Ensure you're using the correct Render OpenEMR URL, e.g., `https://clinical-copilot.onrender.com`. Set: `export DEPLOYED_URL=https://clinical-copilot.onrender.com`. |
| Smoke tests fail with SSL error (certificate validation) | Render HTTPS cert not yet issued or expired | Wait 5 min for Render to issue certificate. Confirm URL is reachable in browser first. If cert never issued, check Render dashboard for cert provisioning status. |
| Agent service keeps crashing (status: crashed) | Missing OPENAI_API_KEY or other required env var | Check Render logs: `render logs clinical-agent` (or dashboard). Confirm all env vars from `sync: false` are set in dashboard. Re-set missing vars and restart service. |
| Cannot log into OpenEMR UI (password rejected) | Wrong `OE_PASS` (initial admin password) | Confirm you are using the value printed during Phase 2 secret setup. If lost, see "OE_PASS was lost" row above. |
| Post-cutover: chat still tries to call old Fly agent URL | CLINICAL_AGENT_INTERNAL_URL not updated in OpenEMR service | In Render dashboard, update OpenEMR service env var: `CLINICAL_AGENT_INTERNAL_URL=http://clinical-agent:8080` (Render internal DNS, not public URL). Restart OpenEMR service. Re-run tests. |

---

## Summary Checklist (Copy & Paste for Operator)

Use this checklist to track your progress through all 8 phases:

```
PHASE 0: Pre-flight
  [ ] All 3 Fly apps running and healthy
  [ ] Volume snapshots created
  [ ] 7 smoke tests pass on Fly (baseline recorded)
  [ ] Go gate: proceed to Phase 1

PHASE 1: Build configs
  [ ] render.yaml present and valid
  [ ] deploy/scripts/deploy_render.sh created
  [ ] deploy/scripts/seed_render_synthea.sh created
  [ ] Both scripts executable
  [ ] Go gate: proceed to Phase 2

PHASE 2: Deploy to Render
  [ ] GitHub repo linked to Render
  [ ] Secrets set in Render dashboard (MYSQL_*, OE_PASS, OPENAI_API_KEY)
  [ ] Blueprint deployed, all 4 services `available`
  [ ] Health checks green
  [ ] Port 3306 not exposed
  [ ] Render URLs recorded
  [ ] Go gate: proceed to Phase 3

PHASE 3: Seed Synthea
  [ ] Import script runs without error
  [ ] ~10 patients visible in OpenEMR UI
  [ ] Import validator passes (if exists)
  [ ] Spot-check: one patient record is readable
  [ ] Go gate: proceed to Phase 4

PHASE 4: Validate
  [ ] All 7 smoke tests pass on Render
  [ ] Test results documented
  [ ] Manual chat test: `/agent/*` proxy works, no 401
  [ ] **HARD GATE**: all 7 tests must pass before Phase 5

PHASE 5: Cutover (requires user "go")
  [ ] User approves cutover
  [ ] pre-render-cutover tag created
  [ ] Render env vars updated (OPENEMR_BASE_URL, CLINICAL_AGENT_INTERNAL_URL)
  [ ] Repo files updated with Render URLs (Fly sections kept)
  [ ] Cutover commit pushed
  [ ] All 7 smoke tests pass post-cutover
  [ ] Manual chat test passes post-cutover

PHASE 6: Grace period (72h)
  [ ] Daily smoke-test re-run: Day 1 pass
  [ ] Daily smoke-test re-run: Day 2 pass
  [ ] Daily smoke-test re-run: Day 3 pass
  [ ] Render logs show no errors
  [ ] Rollback procedure documented

PHASE 7: Decommission (requires user "go")
  [ ] User approves decommissioning
  [ ] Fly apps destroyed
  [ ] Fly files removed from repo
  [ ] deployment.md updated with migration record
  [ ] architecture-decision-record-render.md created
  [ ] Final smoke tests pass on Render
  [ ] All changes committed and pushed

MIGRATION COMPLETE
  [ ] Render is primary deployment platform
  [ ] Fly is fully decommissioned
  [ ] Documentation updated
```

---

**Last updated:** 2026-05-04
**Next review:** After Phase 7 is complete (2026-05-07).
