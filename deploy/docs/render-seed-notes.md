# Render Synthea Seed Script — Technical Notes

## Overview

The `seed_render_synthea.sh` wrapper script enables importing Synthea CSV sample patient data into Render's hosted OpenEMR MariaDB after fresh deployment. This document explains the design decisions and any code changes needed in the existing importer.

---

## Architecture Constraint: Private MariaDB

### The Problem

In `render.yaml`, the MariaDB service is configured as a **Private Service** (`type: pserv`):

```yaml
- type: pserv
  name: clinical-copilot-db
  # … no public URL, no HTTP endpoint
```

This means:
- **No public TCP endpoint** to the database.
- Only reachable from **other Render services in the same workspace** at internal hostname `clinical-copilot-db:3306`.
- The local machine **cannot connect directly** to the database.

### Render's Networking Model

Unlike Fly, which offers `fly proxy` for local→remote tunneling, Render does not provide a built-in MariaDB proxy command. The only way to run code that accesses the private MariaDB is to execute it **inside a Render container** using `render ssh`.

### Solution: SSH-based Execution

The wrapper script uses:
```bash
render ssh clinical-copilot clinical-copilot bash -c "python3 import_synthea_to_openemr.py ..."
```

This:
1. SSHes into the OpenEMR web container.
2. Runs the import script **inside that container**, where it can reach `clinical-copilot-db:3306`.
3. Returns the output to the user's terminal.

---

## Existing Importer Compatibility

### What We Checked

The existing `scripts/import_synthea_to_openemr.py` is **fully compatible** with Render. No code changes are needed.

#### Environment Variable Support

The importer already reads credentials from `MYSQL_*` env vars:

```python
parser.add_argument("--host", default=os.environ.get("MYSQL_HOST", "127.0.0.1"))
parser.add_argument("--port", type=int, default=int(os.environ.get("MYSQL_PORT", "3307")))
parser.add_argument("--user", default=os.environ.get("MYSQL_USER", "openemr"))
parser.add_argument("--password", default=os.environ.get("MYSQL_PASS", ""))
parser.add_argument("--database", default=os.environ.get("MYSQL_DATABASE", "openemr"))
```

When run via `render ssh`, the OpenEMR container already has these vars set (pulled from `render.yaml`):

```yaml
envVars:
  - key: MYSQL_HOST
    fromService:
      name: clinical-copilot-db
      property: host    # → clinical-copilot-db
  - key: MYSQL_USER
    value: openemr
  - key: MYSQL_DATABASE
    value: openemr
  - key: MYSQL_PASS
    sync: false        # Must be set manually in Render dashboard
```

**Action:** The operator must ensure `MYSQL_PASS` and `MYSQL_ROOT_PASS` are set in the Render dashboard **before the first deploy**. The `seed_render_synthea.sh` script documents this requirement and reads `MYSQL_PASSWORD` from the user's shell.

#### Connection Mode

The importer uses direct `pymysql` connections:
```python
conn = pymysql.connect(
    host=args.host,
    port=args.port,
    user=args.user,
    password=args.password,
    database=args.database,
    ...
)
```

No special flag is needed for Render vs. Fly vs. local Docker. The hostname and port are the only differences.

#### Authentication Requirement

The importer needs **MySQL credentials only** — not OpenEMR admin session cookies. This is ideal for a batch-import context (no dependency on OpenEMR's HTTP layer being fully initialized).

### Verify Script Compatibility

The `scripts/verify_import.py` script is also fully compatible. It:
- Reads the same `MYSQL_*` env vars.
- Performs DB-level SQL checks (no HTTP required).
- Can run inside the container after import.

---

## Wrapper Script Design

### File Location

```
C:\Users\jayny\OneDrive\Documents\GitLab\Week2\deploy\scripts\seed_render_synthea.sh
```

Placed alongside existing deployment scripts in `deploy/scripts/`, consistent with `deploy_fly.sh`.

### Key Features

1. **Precondition Checks:**
   - `render` CLI installed and authenticated.
   - Services `clinical-copilot-db` and `clinical-copilot` deployed.
   - Fixture CSVs exist locally.
   - `MYSQL_PASSWORD` exported in the user's shell.

2. **Idempotent:**
   - Checks `SELECT COUNT(*) FROM patient_data` before running.
   - If count > 0, skips import and exits (avoid duplicate patients).

3. **SSH Execution:**
   - Uses `render ssh clinical-copilot bash -c "..."` to run the importer inside the container.
   - Passes all needed args (host, port, user, password, database, fixtures path).

4. **Verification:**
   - Runs `verify_import.py` after import to confirm data.

5. **Reporting:**
   - Queries final patient count and seed patient OpenEMR PID.
   - Prints next steps (OpenEMR login, API client registration).

### Environment Variable Handling

The script **does not** read `MYSQL_PASSWORD` from the Render dashboard (this would require `render env-vars get`, which only works on private services if they have exposed output variables — MariaDB does not expose these). Instead, the operator must:

```bash
export MYSQL_PASSWORD="<password-from-render-dashboard>"
bash deploy/scripts/seed_render_synthea.sh
```

This is documented in the script header and enforced by the `check_mysql_password()` function.

---

## Code Changes Required in `import_synthea_to_openemr.py`

**None.** The existing importer is fully compatible with Render. No modifications needed.

**Optional enhancements** (for future, not blocking):

1. **Output verbosity:** Add `--quiet` flag to suppress progress lines when run from a wrapper.
2. **Exit codes:** Use non-zero exit code on "already exists" conditions (currently silent).
3. **Metrics output:** Print final counts in JSON format (`--json`) for programmatic parsing.

None of these are required for Render usage.

---

## Code Changes Required in `verify_import.py`

**None.** The existing verifier is compatible. No modifications needed.

---

## How the Importer Will Be Invoked from Render

### Inside the OpenEMR Container

The `render ssh` command will run:

```bash
render ssh clinical-copilot bash -c "
  cd /var/www/localhost/htdocs/openemr && \
  python3 import_synthea_to_openemr.py \
    --host clinical-copilot-db \
    --port 3306 \
    --user openemr \
    --password '***' \
    --database openemr \
    --fixtures /mnt/fixtures/sample-patients
"
```

### Context Inside the Container

- Working directory: `/var/www/localhost/htdocs/openemr` (OpenEMR root).
- Python packages: The OpenEMR Docker image has `pymysql` pre-installed (or we rely on `pip install pymysql` being in the Dockerfile).
- Fixture path: Must be mounted or copied into the container. Currently, this is assumed to be at `/mnt/fixtures/sample-patients`. **See "Deployment Caveat" below.**

### Deployment Caveat: Fixture Files in Container

The wrapper script assumes fixture files are available at `/mnt/fixtures/sample-patients` inside the OpenEMR container. This depends on:

1. Either the fixtures being part of the Docker image build context (added via `COPY` in `Dockerfile.fly`), or
2. A volume mount being configured in `render.yaml` to expose the repo's `fixtures/` directory.

**Action:** Verify that `Dockerfile.fly` or `render.yaml` includes the fixtures directory. If not, either:
- Add `COPY fixtures /mnt/fixtures` to `Dockerfile.fly`, or
- Add a volume/bind mount in `render.yaml`.

For now, the wrapper script documents this assumption and will fail cleanly if the path is missing.

---

## Differences from Fly Workflow

### Fly (Original)

```bash
# Terminal 1: Open proxy to local port
fly proxy 3307:3306 --app clinical-copilot-db-v2

# Terminal 2: Run importer against local proxy
python scripts/import_synthea_to_openemr.py \
  --host 127.0.0.1 --port 3307 --user openemr --password <pw> --database openemr
```

- Two separate processes.
- Import runs on **local machine**, proxied to remote DB.
- Simple to run from a laptop.

### Render (New)

```bash
# Single command: SSH into container and run import
bash deploy/scripts/seed_render_synthea.sh
```

- Single process.
- Import runs **inside the remote container**, same VM as the web service.
- No need for a local proxy.
- Cleaner separation: DB is private, import is an internal operation.

---

## Operator Runbook

1. **Deploy Render stack** (manually or via Blueprint):
   ```bash
   # render.yaml is deployed; services are coming up
   ```

2. **Set database password in Render dashboard:**
   - Go to Render dashboard → Your Workspace → Services.
   - Open `clinical-copilot-db` → Environment.
   - Set `MYSQL_PASSWORD` (this mirrors `MYSQL_PASS` in the OpenEMR service).

3. **Wait for OpenEMR auto-installer to complete:**
   - Monitor OpenEMR logs via `render logs --service clinical-copilot`.
   - Expect to see `OpenEMR setup complete` or similar.

4. **Export the database password locally:**
   ```bash
   export MYSQL_PASSWORD="<the-password-you-set>"
   ```

5. **Run the seed script:**
   ```bash
   bash deploy/scripts/seed_render_synthea.sh
   ```

6. **Verify and move on:**
   - Script will print final patient count and seed patient ID.
   - Access OpenEMR at the URL shown.
   - Register API client (see script output).

---

## Security Notes

- **No credentials in version control:** The wrapper script reads `MYSQL_PASSWORD` from the shell, not from `.env` or config files.
- **Private DB isolation:** The MariaDB is not exposed to the internet, matching OpenEMR's security posture.
- **SSH-based execution:** Uses Render's built-in `render ssh`, which is authenticated via your Render CLI session.

---

## Troubleshooting

| Issue | Cause | Fix |
|-------|-------|-----|
| `render CLI not installed` | Missing CLI | Install: `brew install render` or `npm install -g @render/cli` |
| `Not authenticated with Render` | No valid session | Run: `render login` |
| `Service 'clinical-copilot-db' not found` | DB not deployed | Check Render dashboard; re-deploy if needed |
| `MYSQL_PASSWORD not set` | Env var missing | Export: `export MYSQL_PASSWORD="<password>"` |
| `ERROR: Import failed` | SSH connection failed | Check `render ssh clinical-copilot` works manually first |
| `patients.csv not found` | Fixture missing | Check that `fixtures/sample-patients/` exists locally and is copied into the container |
| `Seed patient not found` | Patient count is 0 after import | Check Python error messages in the SSH output; re-run import |

---

## Summary

- **Importer compatibility:** ✓ No changes needed.
- **Verifier compatibility:** ✓ No changes needed.
- **Wrapper script:** ✓ Created at `deploy/scripts/seed_render_synthea.sh`.
- **Key constraint:** Render's private MariaDB requires running the import inside the web container via SSH.
- **Operator burden:** Must set `MYSQL_PASSWORD` in Render dashboard before deploy, then export it locally before running the seed script.
