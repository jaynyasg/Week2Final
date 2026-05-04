#!/usr/bin/env bash
# seed_render_synthea.sh — Idempotent Synthea seed against Render-hosted OpenEMR.
#
# Approach: the seed payload (importer + 4 CSVs + pymysql) is baked into the
# `clinical-copilot` Docker image at /opt/seed/ via deploy/Dockerfile.fly.
# This script just SSHs into the running container and runs the importer in
# place. The container already has MYSQL_HOST, MYSQL_USER, MYSQL_PASS,
# MYSQL_DATABASE in its environment (set by render.yaml), so the importer
# picks them up via its argparse defaults — no local secret handling.
#
# Prerequisites (one-time):
#   1. render CLI installed: https://render.com/docs/cli
#   2. Logged in: `render login`
#   3. Stack deployed AND clinical-copilot rebuilt with the seed payload
#      baked in (i.e. you've pushed the Dockerfile.fly seed-payload changes
#      and Render finished the rebuild).
#
# Usage (from repo root):
#   bash deploy/scripts/seed_render_synthea.sh
#
# Idempotent: re-runs are no-ops once data exists.
#
# Render CLI invocation note:
#   This script uses `render ssh <service> <command>` form. If your version
#   of the Render CLI uses a different non-interactive form (e.g. `--`
#   separator), the script will fail at the first `render ssh` call with a
#   clear error; fall back to the manual mode in §6 below.

set -euo pipefail

RENDER_WEB_SERVICE="clinical-copilot"

bold()    { printf "\n\033[1m== %s ==\033[0m\n" "$*"; }
warn()    { printf "\033[33m!! %s\033[0m\n" "$*"; }
fail()    { printf "\033[31mxx %s\033[0m\n" "$*" >&2; exit 1; }
success() { printf "\033[32m✓\033[0m %s\n" "$*"; }

# ── 0. Sanity checks ────────────────────────────────────────────────────────
bold "Sanity checks"
command -v render >/dev/null 2>&1 || fail "render CLI not installed. https://render.com/docs/cli"
render whoami >/dev/null 2>&1     || fail "Not logged in. Run: render login"
success "render CLI ready, authenticated"

# ── 1. Verify seed payload exists in the container ──────────────────────────
bold "Verifying seed payload in container"

# We check by listing /opt/seed/. If the container hasn't been rebuilt with
# the seed payload, this returns "No such file or directory" and we abort.
if ! render ssh "$RENDER_WEB_SERVICE" ls /opt/seed/import_synthea_to_openemr.py >/dev/null 2>&1; then
    fail "/opt/seed/import_synthea_to_openemr.py not found in '$RENDER_WEB_SERVICE'.
Did you commit + push the Dockerfile.fly seed-payload changes?
Once Render finishes rebuilding clinical-copilot, the seed payload will be
present at /opt/seed/. Watch the Events tab — typically 5-8 minutes."
fi
success "Seed payload present at /opt/seed/"

# ── 2. Idempotency check ────────────────────────────────────────────────────
bold "Checking patient count"

# Use mysql client (already in the OpenEMR image). Reads creds from the
# container's env via shell expansion ON THE REMOTE side — outer single
# quotes prevent local shell expansion.
count=$(render ssh "$RENDER_WEB_SERVICE" sh -c \
    'mysql -h"$MYSQL_HOST" -u"$MYSQL_USER" -p"$MYSQL_PASS" -D"$MYSQL_DATABASE" -se "SELECT COUNT(*) FROM patient_data;" 2>/dev/null' \
    || echo 0)

count="${count:-0}"
count="${count//[!0-9]/}"  # strip any non-digit chars (warnings, etc.)
count="${count:-0}"

if [[ "$count" -gt 0 ]]; then
    warn "Database already seeded ($count patients in patient_data). Skipping import."
    printf "\nIf you intended a clean re-seed, wipe the disks first:\n"
    printf "  Render dashboard → clinical-copilot-db → Settings → Disks → delete\n"
    printf "  Render dashboard → clinical-copilot    → Settings → Disks → delete\n"
    printf "  Then redeploy both services.\n\n"
    exit 0
fi
success "DB is empty — proceeding with import"

# ── 3. Run the importer ─────────────────────────────────────────────────────
bold "Running Synthea import (typically 1-3 minutes)"

# The importer's argparse defaults read MYSQL_USER / MYSQL_PASS / MYSQL_DATABASE
# from env. We override --host (env says clinical-copilot-db) and --port (3306;
# the default 3307 was for Fly's port-forward proxy).
render ssh "$RENDER_WEB_SERVICE" sh -c \
    'cd /opt/seed && python3 import_synthea_to_openemr.py --host "$MYSQL_HOST" --port 3306 --fixtures /opt/seed/fixtures' \
    || fail "Import failed. Check the output above for the failing query / row."

success "Import completed"

# ── 4. Verify ───────────────────────────────────────────────────────────────
bold "Verifying import"

# verify_import.py does NOT read env vars by default — pass creds explicitly.
render ssh "$RENDER_WEB_SERVICE" sh -c \
    'cd /opt/seed && python3 verify_import.py --host "$MYSQL_HOST" --port 3306 --user "$MYSQL_USER" --password "$MYSQL_PASS" --db "$MYSQL_DATABASE"' \
    || fail "Verification failed. Re-run this script (it'\''s idempotent), or inspect the DB manually."

success "Verification passed"

# ── 5. Done ─────────────────────────────────────────────────────────────────
bold "Done"
printf "\nNext steps:\n"
printf "  1. Open OpenEMR — log in and confirm patients appear in the patient list.\n"
printf "  2. Optional — register an OpenEMR API client for FHIR-backed agent flows:\n"
printf "       Administration → Config → API Clients → Register New Client\n"
printf "       grant_type: client_credentials\n"
printf "       scopes: patient/Patient.read patient/MedicationRequest.read\n"
printf "               patient/Observation.read patient/AllergyIntolerance.read\n"
printf "  3. If you registered an API client, set its credentials on the agent service:\n"
printf "       Render dashboard → clinical-agent → Environment\n"
printf "         OPENEMR_FHIR_CLIENT_ID=<id>\n"
printf "         OPENEMR_FHIR_CLIENT_SECRET=<secret>\n\n"

# ── 6. Manual fallback (if `render ssh <service> <cmd>` syntax doesn't work) ──
# If this script fails at step 1 with an error about ssh syntax, run the
# following manually instead:
#
#   render ssh clinical-copilot
#   # — once inside the container —
#   ls /opt/seed/import_synthea_to_openemr.py
#   mysql -h"$MYSQL_HOST" -u"$MYSQL_USER" -p"$MYSQL_PASS" -D"$MYSQL_DATABASE" -se "SELECT COUNT(*) FROM patient_data;"
#   cd /opt/seed && python3 import_synthea_to_openemr.py --host "$MYSQL_HOST" --port 3306 --fixtures /opt/seed/fixtures
#   cd /opt/seed && python3 verify_import.py --host "$MYSQL_HOST" --port 3306 --user "$MYSQL_USER" --password "$MYSQL_PASS" --db "$MYSQL_DATABASE"
#   exit
