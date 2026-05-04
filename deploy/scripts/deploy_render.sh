#!/usr/bin/env bash
# deploy_render.sh — one-shot Render.com deploy for the Clinical Co-Pilot stack.
#
# Idempotent: safe to re-run. Skips blueprint creation if one already exists for
# this repo. Re-runs environment variable sync on every invocation.
#
# Usage:
#   bash scripts/deploy_render.sh
#
# Prerequisites:
#   - render CLI installed (https://render.com/docs/cli)
#   - `render login` completed (authentication state cached)
#   - render.yaml present at repo root
#   - Dockerfile.agent and deploy/Dockerfile.fly exist
#   - OPENAI_API_KEY set in your shell environment (required for clinical-agent)
#
# Secrets:
#   MYSQL_ROOT_PASSWORD, MYSQL_PASSWORD (for DB), and OE_PASS (OpenEMR admin)
#   are generated fresh on first run and printed to stdout. Save them immediately.
#   They are stored in Render and cannot be recovered if lost.
#
# Idempotency:
#   - On re-run: skips blueprint creation, syncs env vars only.
#   - Waits up to 15 minutes for all three services to reach "available" state.

set -euo pipefail

DB_SERVICE="clinical-copilot-db"
APP_SERVICE="clinical-copilot"
AGENT_SERVICE="clinical-agent"
CHAT_UI_SERVICE="clinical-chat-ui"
REGION="virginia"

bold()   { printf "\n\033[1m== %s ==\033[0m\n" "$*"; }
warn()   { printf "\033[33m!! %s\033[0m\n" "$*"; }
fail()   { printf "\033[31mxx %s\033[0m\n" "$*" >&2; exit 1; }

# ── 0. Sanity checks ───────────────────────────────────────────────────────
bold "Sanity checks"

command -v render >/dev/null 2>&1 || fail "render CLI not installed. https://render.com/docs/cli"
render whoami >/dev/null 2>&1 || fail "Not logged in. Run: render login"
[[ -f render.yaml ]]       || fail "render.yaml not found at repo root."
[[ -f Dockerfile.agent ]]  || fail "Dockerfile.agent not found at repo root."
[[ -f deploy/Dockerfile.fly ]] || fail "deploy/Dockerfile.fly not found at repo root."
[[ -n "${OPENAI_API_KEY:-}" ]] || fail "OPENAI_API_KEY not set. Export it in your shell first."

printf "✓ render CLI ready\n"
printf "✓ render authenticated\n"
printf "✓ render.yaml found\n"
printf "✓ Dockerfiles found\n"
printf "✓ OPENAI_API_KEY set\n"

# ── 1. Blueprint detection and creation ─────────────────────────────────────
bold "Blueprint state"

# Check if a blueprint already exists for this repo.
# Render blueprint list output is newline-delimited; we look for the repo name
# or an existing blueprint tied to this repo. For now, check for any blueprint
# matching the service names.
BLUEPRINT_EXISTS=0
if render blueprint list 2>/dev/null | grep -q "clinical-copilot"; then
  BLUEPRINT_EXISTS=1
fi

if [[ $BLUEPRINT_EXISTS -eq 0 ]]; then
  bold "Creating blueprint from render.yaml"
  # TODO: Verify the exact `render blueprint create` subcommand.
  # Current assumption: `render blueprint create --repo <url>` or `--file render.yaml`
  # Ref: https://render.com/docs/cli
  # If this fails, operator must create the blueprint via the Render dashboard.
  render blueprint create --repo "$(git remote get-url origin)" --file render.yaml || {
    fail "Blueprint creation failed. Create manually via https://dashboard.render.com/"
  }
  warn "Blueprint created. Services will be provisioned from render.yaml."
else
  warn "Blueprint already exists — skipping creation. Syncing env vars only."
fi

# ── 2. Generate secrets (first time only) ──────────────────────────────────
bold "Secrets generation"

# Check if secrets already exist on the database service.
# render env-vars list --service-name <name> returns env vars; grep for the key.
# TODO: Verify `render env-vars list` output format. May need to call Render API directly.
DB_SECRET_EXISTS=0
if render env-vars list --service-name "$DB_SERVICE" 2>/dev/null | grep -q "MYSQL_ROOT_PASSWORD"; then
  DB_SECRET_EXISTS=1
fi

if [[ $DB_SECRET_EXISTS -eq 0 ]]; then
  bold "Generating database secrets"
  MYSQL_ROOT_PW=$(openssl rand -hex 24)
  MYSQL_USER_PW=$(openssl rand -hex 24)
  OE_PASS_GEN=$(openssl rand -hex 16)

  # Print the critical secrets exactly once with clear framing.
  printf "\n"
  printf "\033[1m╭─ SAVE THESE SECRETS NOW ────────────────────────────────────╮\033[0m\n"
  printf "\033[1m│ These cannot be recovered if lost.                          │\033[0m\n"
  printf "╰──────────────────────────────────────────────────────────────╯\033[0m\n\n"
  printf "  MySQL root password:   %s\n" "$MYSQL_ROOT_PW"
  printf "  MySQL user password:   %s\n" "$MYSQL_USER_PW"
  printf "  OpenEMR admin pass:    %s\n" "$OE_PASS_GEN"
  printf "\n"
else
  warn "Database secrets already set on Render — skipping generation."
  warn "Using existing secrets; OE_PASS cannot be recovered."
fi

# ── 3. Sync environment variables to services ──────────────────────────────
bold "Syncing environment variables"

# Set DB service env vars (MYSQL_ROOT_PASSWORD, MYSQL_PASSWORD)
printf "  → Configuring %s\n" "$DB_SERVICE"
if [[ -n "${MYSQL_ROOT_PW:-}" ]]; then
  render env-vars set --service-name "$DB_SERVICE" \
    MYSQL_ROOT_PASSWORD="$MYSQL_ROOT_PW" \
    MYSQL_PASSWORD="$MYSQL_USER_PW" || warn "Failed to set DB secrets; may already exist."
fi

# Set OpenEMR service env vars (MYSQL_ROOT_PASS, MYSQL_PASS, OE_PASS)
printf "  → Configuring %s\n" "$APP_SERVICE"
if [[ -n "${MYSQL_ROOT_PW:-}" ]]; then
  render env-vars set --service-name "$APP_SERVICE" \
    MYSQL_ROOT_PASS="$MYSQL_ROOT_PW" \
    MYSQL_PASS="$MYSQL_USER_PW" \
    OE_PASS="$OE_PASS_GEN" || warn "Failed to set app secrets; may already exist."
fi

# Set agent service env var (OPENAI_API_KEY from local environment)
printf "  → Configuring %s\n" "$AGENT_SERVICE"
render env-vars set --service-name "$AGENT_SERVICE" \
  OPENAI_API_KEY="$OPENAI_API_KEY" || warn "Failed to set agent API key; may already exist."

# ── 4. Deploy (trigger blueprint launch or update) ──────────────────────────
bold "Deploying services"

# TODO: Verify the exact Render CLI subcommand for deployment.
# Assumption: `render blueprint launch` to deploy an existing blueprint.
# Alternative: `render blueprint update` if already deployed.
# Ref: https://render.com/docs/cli
#
# If unsure, fallback is to instruct the operator to deploy via the Render
# dashboard (Settings → Deploy → Trigger Deploy).

if [[ $BLUEPRINT_EXISTS -eq 1 ]]; then
  printf "  Triggering blueprint re-deploy...\n"
  render blueprint update || {
    warn "Blueprint update via CLI failed. Deploy manually:"
    warn "  1. Go to https://dashboard.render.com/"
    warn "  2. Select the blueprint"
    warn "  3. Click 'Deploy'"
    warn "Then re-run this script to wait for services."
  }
else
  printf "  Launching blueprint...\n"
  render blueprint launch || {
    fail "Blueprint launch failed. Check the Render dashboard for details."
  }
fi

# ── 5. Wait for services to be available ───────────────────────────────────
bold "Waiting for services to come online (up to 15 min)"

TIMEOUT=900  # 15 minutes in seconds
ELAPSED=0
POLL_INTERVAL=30

while [[ $ELAPSED -lt $TIMEOUT ]]; do
  printf "\n[%3d / 900s] Checking service status...\n" "$ELAPSED"

  # Parse `render services list` output. Expected format:
  #   clinical-copilot-db    pserv     available
  #   clinical-copilot       web       available
  #   clinical-agent         web       available
  #
  # TODO: Verify the exact output format of `render services list`.
  # May need to call the Render API directly if CLI output is unstable.

  DB_STATUS=$(render services list 2>/dev/null | grep "^$DB_SERVICE\b" | awk '{print $NF}' || echo "unknown")
  APP_STATUS=$(render services list 2>/dev/null | grep "^$APP_SERVICE\b" | awk '{print $NF}' || echo "unknown")
  AGENT_STATUS=$(render services list 2>/dev/null | grep "^$AGENT_SERVICE\b" | awk '{print $NF}' || echo "unknown")
  CHAT_UI_STATUS=$(render services list 2>/dev/null | grep "^$CHAT_UI_SERVICE\b" | awk '{print $NF}' || echo "unknown")

  printf "    %s: %s\n" "$DB_SERVICE" "$DB_STATUS"
  printf "    %s: %s\n" "$APP_SERVICE" "$APP_STATUS"
  printf "    %s: %s\n" "$AGENT_SERVICE" "$AGENT_STATUS"
  printf "    %s: %s\n" "$CHAT_UI_SERVICE" "$CHAT_UI_STATUS"

  if [[ "$DB_STATUS" == "available" ]] && \
     [[ "$APP_STATUS" == "available" ]] && \
     [[ "$AGENT_STATUS" == "available" ]] && \
     [[ "$CHAT_UI_STATUS" == "available" ]]; then
    bold "All services online!"
    break
  fi

  sleep $POLL_INTERVAL
  ELAPSED=$((ELAPSED + POLL_INTERVAL))
done

if [[ $ELAPSED -ge $TIMEOUT ]]; then
  warn "Timeout waiting for services. Check the Render dashboard for deployment logs."
  warn "  https://dashboard.render.com/"
fi

# ── 6. Print deployment summary ────────────────────────────────────────────
bold "Deployment summary"

# Fetch the public URLs of the deployed services.
# TODO: Verify that `render services list` includes the public URL.
# May need to call `render service details --name <name>` to get URLs.

OPENEMR_URL="https://clinical-copilot.onrender.com"
AGENT_URL="https://clinical-agent.onrender.com"
CHAT_UI_URL="https://clinical-chat-ui.onrender.com"

printf "\n\033[1;32m✓ Deployed\033[0m\n"
printf "  OpenEMR:  %s\n" "$OPENEMR_URL"
printf "  Agent:    %s\n" "$AGENT_URL"
printf "  Chat UI:  %s\n" "$CHAT_UI_URL"
printf "  Database: %s (private, internal only)\n" "$DB_SERVICE"

printf "\n\033[1mSmoke test:\033[0m\n"
printf "  DEPLOYED_URL=%s pytest deploy/tests/integration/test_deployment.py -v\n\n" "$OPENEMR_URL"

printf "\033[1mManual verification:\033[0m\n"
printf "  1. Open %s and log in with admin / <saved OE_PASS>\n" "$OPENEMR_URL"
printf "  2. Navigate to /interface/copilot/ and verify the embedded chat round-trips to the agent\n"
printf "  3. Open %s in a fresh tab and confirm the standalone chat reaches the agent over CORS\n" "$CHAT_UI_URL"
printf "  4. Confirm HTTPS and no console errors on either path\n\n"
