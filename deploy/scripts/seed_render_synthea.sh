#!/usr/bin/env bash
#
# seed_render_synthea.sh — Import Synthea CSV fixtures into Render-hosted OpenEMR
#
# CRITICAL CONSTRAINT: Render's MariaDB is a "Private Service" with no public TCP
# endpoint. Only services within the same Render workspace can reach it at the
# internal hostname 'clinical-copilot-db:3306'. Therefore, the import MUST run
# from inside the OpenEMR container via `render ssh`, not from the local machine.
#
# Usage:
#   1. Ensure MYSQL_PASSWORD is exported locally:
#      export MYSQL_PASSWORD="<password-from-render-dashboard>"
#
#   2. Run this script (from repo root):
#      bash deploy/scripts/seed_render_synthea.sh
#
# The script will:
#   - Check that Render CLI is installed and logged in
#   - Verify the clinical-copilot-db service is deployed
#   - SSH into the OpenEMR container and run import_synthea_to_openemr.py
#   - Verify import success with verify_import.py
#   - Report patient count and seed patient ID
#   - Idempotent: skip if DB already seeded (patient count > 0)

set -euo pipefail

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# ─────────────────────────────────────────────────────────────────────────────
# Configuration & Defaults
# ─────────────────────────────────────────────────────────────────────────────

RENDER_DB_SERVICE="clinical-copilot-db"
RENDER_WEB_SERVICE="clinical-copilot"
DB_HOSTNAME="clinical-copilot-db"
DB_PORT="3306"
DB_USER="${MYSQL_USER:-openemr}"
DB_NAME="${MYSQL_DATABASE:-openemr}"
DB_PASSWORD="${MYSQL_PASSWORD:-}"

# Paths relative to repo root
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IMPORTER="${REPO_ROOT}/scripts/import_synthea_to_openemr.py"
VERIFIER="${REPO_ROOT}/scripts/verify_import.py"
FIXTURES="${REPO_ROOT}/fixtures/sample-patients"

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

log() {
    echo -e "${BLUE}[$(date +'%H:%M:%S')]${NC} $*"
}

success() {
    echo -e "${GREEN}✓${NC} $*"
}

warn() {
    echo -e "${YELLOW}⚠${NC} $*"
}

error() {
    echo -e "${RED}✗${NC} $*" >&2
}

die() {
    error "$@"
    exit 1
}

# ─────────────────────────────────────────────────────────────────────────────
# Preconditions
# ─────────────────────────────────────────────────────────────────────────────

check_render_cli() {
    log "Checking Render CLI…"
    if ! command -v render &>/dev/null; then
        die "render CLI not installed. See: https://docs.render.com/cli"
    fi
    success "render CLI found"
}

check_render_auth() {
    log "Checking Render authentication…"
    if ! render auth whoami &>/dev/null 2>&1; then
        die "Not authenticated with Render. Run: render login"
    fi
    success "Authenticated with Render"
}

check_services_deployed() {
    log "Checking deployed services…"

    if ! render services list 2>/dev/null | grep -q "$RENDER_DB_SERVICE"; then
        die "Service '$RENDER_DB_SERVICE' not found. Is it deployed?"
    fi
    success "Found $RENDER_DB_SERVICE"

    if ! render services list 2>/dev/null | grep -q "$RENDER_WEB_SERVICE"; then
        die "Service '$RENDER_WEB_SERVICE' not found. Is it deployed?"
    fi
    success "Found $RENDER_WEB_SERVICE"
}

check_fixtures() {
    log "Checking fixture files…"

    if [[ ! -f "$FIXTURES/patients.csv" ]]; then
        die "patients.csv not found at $FIXTURES/patients.csv"
    fi

    for file in medications.csv allergies.csv observations.csv; do
        if [[ ! -f "$FIXTURES/$file" ]]; then
            warn "Optional fixture $file not found"
        fi
    done

    success "Found patients.csv and related fixtures"
}

check_mysql_password() {
    if [[ -z "$DB_PASSWORD" ]]; then
        die "MYSQL_PASSWORD not set. Export it locally before running this script."
    fi
    success "MYSQL_PASSWORD is set"
}

check_importer_scripts() {
    log "Checking importer scripts…"

    [[ -f "$IMPORTER" ]] || die "Importer not found at $IMPORTER"
    success "Found import_synthea_to_openemr.py"

    [[ -f "$VERIFIER" ]] || die "Verifier not found at $VERIFIER"
    success "Found verify_import.py"
}

# ─────────────────────────────────────────────────────────────────────────────
# Main Logic
# ─────────────────────────────────────────────────────────────────────────────

check_db_seeded() {
    log "Checking if database is already seeded…"

    # Run a query inside the OpenEMR container to count patients
    local count
    count=$(render ssh "$RENDER_WEB_SERVICE" bash -c \
        "mysql -h '$DB_HOSTNAME' -u '$DB_USER' -p'$DB_PASSWORD' '$DB_NAME' -se \"SELECT COUNT(*) FROM patient_data;\" 2>/dev/null || echo 0" \
        2>/dev/null || echo 0)

    if [[ -z "$count" ]]; then
        count=0
    fi

    if [[ "$count" -gt 0 ]]; then
        warn "Database already seeded with $count patient(s). Skipping import."
        return 0  # Already seeded
    fi

    return 1  # Not seeded
}

run_import() {
    log "Running Synthea import in OpenEMR container…"

    # Copy the Python script and fixtures into the container, then run the importer.
    # Use render ssh to execute the import directly from the OpenEMR service.

    render ssh "$RENDER_WEB_SERVICE" bash -c \
        "cd /var/www/localhost/htdocs/openemr && \
         python3 /mnt/import_synthea_to_openemr.py \
             --host '$DB_HOSTNAME' \
             --port '$DB_PORT' \
             --user '$DB_USER' \
             --password '$DB_PASSWORD' \
             --database '$DB_NAME' \
             --fixtures /mnt/fixtures/sample-patients" \
        || die "Import failed"

    success "Import completed"
}

run_verify() {
    log "Verifying import…"

    render ssh "$RENDER_WEB_SERVICE" bash -c \
        "cd /var/www/localhost/htdocs/openemr && \
         python3 /mnt/verify_import.py \
             --host '$DB_HOSTNAME' \
             --port '$DB_PORT' \
             --user '$DB_USER' \
             --password '$DB_PASSWORD' \
             --db '$DB_NAME'" \
        || die "Verification failed"

    success "Verification passed"
}

report_results() {
    log "Fetching import summary…"

    # Query patient count and seed patient ID
    local patient_count
    patient_count=$(render ssh "$RENDER_WEB_SERVICE" bash -c \
        "mysql -h '$DB_HOSTNAME' -u '$DB_USER' -p'$DB_PASSWORD' '$DB_NAME' -se \
         \"SELECT COUNT(*) FROM patient_data WHERE pubpid != '' AND pubpid IS NOT NULL;\"" \
        2>/dev/null || echo "?")

    local seed_pid
    seed_pid=$(render ssh "$RENDER_WEB_SERVICE" bash -c \
        "mysql -h '$DB_HOSTNAME' -u '$DB_USER' -p'$DB_PASSWORD' '$DB_NAME' -se \
         \"SELECT pid FROM patient_data WHERE pubpid = 'f1aa52b9-aded-3188-9386-012244805ebf' LIMIT 1;\"" \
        2>/dev/null || echo "?")

    echo ""
    echo "═══════════════════════════════════════════════════════════════════"
    echo "IMPORT COMPLETE"
    echo "═══════════════════════════════════════════════════════════════════"
    echo ""
    success "Patient count: $patient_count"
    success "Seed patient UUID: f1aa52b9-aded-3188-9386-012244805ebf"
    success "Seed patient OpenEMR PID: $seed_pid"
    echo ""
    echo "Next steps:"
    echo "  1. Access OpenEMR:"
    echo "     https://${RENDER_WEB_SERVICE}.onrender.com/interface/login/login.php"
    echo "     User: admin"
    echo ""
    echo "  2. Register an OpenEMR API client for the agent:"
    echo "     Administration → Config → API Clients → Register New Client"
    echo "     Grant type: client_credentials"
    echo "     Scopes: patient/Patient.read patient/MedicationRequest.read"
    echo "             patient/Observation.read patient/AllergyIntolerance.read"
    echo ""
    echo "═══════════════════════════════════════════════════════════════════"
    echo ""
}

# ─────────────────────────────────────────────────────────────────────────────
# Main Execution
# ─────────────────────────────────────────────────────────────────────────────

main() {
    echo ""
    log "Render Synthea Import Script"
    log "════════════════════════════════════════════════════════════════════"
    echo ""

    check_render_cli
    check_render_auth
    check_services_deployed
    check_fixtures
    check_mysql_password
    check_importer_scripts

    if check_db_seeded; then
        log "Database already seeded. Exiting."
        exit 0
    fi

    run_import
    run_verify
    report_results
}

main "$@"
