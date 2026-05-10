# OpenEMR FHIR writer setup

This runbook covers the one-time work to enable the production
`OpenEmrFhirWriter` (per [ADR-006](../../.planning/adr/ADR-006-fhir-write-path.md)).
Until you complete it, `attach_and_extract` falls back to `_StubFhirClient`
and emits a single WARNING line on each call.

OpenEMR enforces the **SMART on FHIR Backend Services** profile for any
`system/*` scope — i.e. the OAuth `client_credentials` grant must use a
**signed JWT client assertion** rather than `client_secret`. Concretely
that means:

1. Generate an RSA keypair on your machine (one-time).
2. Paste the public half (as JWKS) into OpenEMR's "Register New App" form.
3. Keep the private half on disk and point `OPENEMR_FHIR_PRIVATE_KEY_PATH`
   at it; the writer signs an RS384 JWT for each token request.

The legacy `client_secret` flow still works in the writer for any
`patient/*`-scope client (used by some unit tests and the existing
read-side code) — you don't have to remove it. But you can't get
`system/*.write` without the JWT path.

## 1. Generate the keypair + JWKS

From the repo root:

```bash
python scripts/generate_openemr_jwks.py
```

That:

- writes the private key to `secrets/openemr_fhir_writer.pem` (PKCS8 PEM,
  mode `0600`). `secrets/` is in `.gitignore` so it won't be committed.
- prints a JWKS JSON document to stdout. **Copy that JWKS** — you'll
  paste it into OpenEMR in the next step.

Useful flags:

```bash
# Pick a different output path
python scripts/generate_openemr_jwks.py --out path/to/key.pem

# Override the kid (default: today's date YYYY-MM-DD)
python scripts/generate_openemr_jwks.py --kid prod-2026-05-05

# Also write the JWKS to a file (useful if you want to host it)
python scripts/generate_openemr_jwks.py --jwks-out secrets/jwks.json
```

If the script refuses with "refusing to overwrite existing private key",
that's intentional — pass `--force` to overwrite, or `--out` to keep the
old one and start a new one.

## 2. Register the OAuth client in OpenEMR

1. Sign in as admin to <https://clinical-copilot-4kwb.onrender.com/>.
2. Make sure the API endpoints are enabled:
   **Administration → Globals → Connectors** and tick
   - `Enable OpenEMR Standard REST API`
   - `Enable OpenEMR FHIR REST API`
   - any OAuth2-related toggles.
   Save the page (don't skip — settings won't persist otherwise).
3. **Administration → System → API Clients → Register New App**.
4. Fill in:

   | Field | Value |
   |-------|-------|
   | App Name | `AI Copilot` |
   | Confidential client | ✅ check this |
   | App Type | `Web` (or `Service` if shown) |
   | Application URI | `https://clinical-agent-sl9y.onrender.com` |
   | Redirect URI | `https://clinical-agent-sl9y.onrender.com/oauth/callback` |
   | Logout Redirect URI | leave empty or same as Redirect URI |
   | **JSON Web Key Set** | paste the JWKS JSON from step 1 |
   | JSON Web Key Set URI | leave empty (we're using inline JWKS) |
   | Scopes | paste the scope string below as one line |

5. Scopes to request (one line, space-separated):

   ```
   openid offline_access system/Patient.read system/MedicationRequest.read system/AllergyIntolerance.read system/Observation.read system/Observation.write system/DocumentReference.read system/DocumentReference.write system/QuestionnaireResponse.read system/QuestionnaireResponse.write
   ```

6. Save. OpenEMR shows the **Client ID** (long hex/uuid). With the JWT
   path there is no client_secret — the JWKS replaces it. Copy the
   client_id immediately.
7. Back on the API Clients list, **edit the new client and toggle
   `Enabled = Yes`**. New clients are disabled by default.

## 3. Set the env vars

Two places matter — your local machine for the smoke test, and Render for
production.

### Local (bash / Git Bash)

```bash
export OPENEMR_BASE_URL="https://clinical-copilot-4kwb.onrender.com"
export OPENEMR_FHIR_CLIENT_ID="<client_id from step 2>"
export OPENEMR_FHIR_PRIVATE_KEY_PATH="secrets/openemr_fhir_writer.pem"
# Optional: matches the kid in your JWKS so OpenEMR can pick the right key
export OPENEMR_FHIR_KEY_ID="$(date +%F)"
```

### Local (PowerShell)

```powershell
$env:OPENEMR_BASE_URL = "https://clinical-copilot-4kwb.onrender.com"
$env:OPENEMR_FHIR_CLIENT_ID = "<client_id>"
$env:OPENEMR_FHIR_PRIVATE_KEY_PATH = "secrets/openemr_fhir_writer.pem"
$env:OPENEMR_FHIR_KEY_ID = (Get-Date -Format "yyyy-MM-dd")
```

### Render (clinical-agent service)

Render dashboard:

1. Go to the `clinical-agent` service → **Environment** tab.
2. Add as **Secret**:
   - `OPENEMR_FHIR_CLIENT_ID` (regular secret)
   - `OPENEMR_FHIR_PRIVATE_KEY_PEM_B64` (recommended) — base64-encoded
     contents of the PEM file. Generate locally with
     `base64 -w0 secrets/openemr_fhir_writer.pem`. The agent service
     would decode it on startup; you'd add a small bootstrap that writes
     the decoded PEM to `/etc/secrets/openemr_fhir_writer.pem` and sets
     `OPENEMR_FHIR_PRIVATE_KEY_PATH=/etc/secrets/openemr_fhir_writer.pem`.
     (TODO: that bootstrap shim is not yet in `agent/http/app.py`; for
     tonight, a simpler path is to upload the PEM as a Render
     "secret file" and point the env var at the mount path.)
3. `OPENEMR_BASE_URL` should already be set; if not, add it.
4. **Do NOT** set `OPENEMR_FHIR_CLIENT_SECRET` for a JWT-style client —
   it'll be ignored, but it's a confusing red herring.
5. Save Changes → Render redeploys.

If you have the Render CLI:

```bash
render env set --service clinical-agent OPENEMR_FHIR_CLIENT_ID="<id>"
# ... and upload the PEM as a secret file, then:
render env set --service clinical-agent OPENEMR_FHIR_PRIVATE_KEY_PATH="/etc/secrets/openemr_fhir_writer.pem"
```

## 4. Run the smoke test

```bash
PYTHONPATH=. python scripts/smoke_openemr_fhir_writer.py
```

Expected output ends with `All steps OK` and exit code 0. Each step
prints a millisecond timing so you can see exactly where the round-trip
lands. A typical good run after a warm dyno:

```
[step] OAuth client_credentials -> access token
  get_access_token -> 480ms
  ok -> token len=288 prefix='eyJ0eX'

[step] POST DocumentReference (tiny dummy PDF)
  upload_document_reference -> 540ms
  ok -> doc_ref=DocumentReference/abc123

[step] POST Observation (1st write)
  create_observation -> 410ms
  ok -> obs_id=Observation/def456

[step] POST Observation (2nd write — expect If-None-Exist hit)
  create_observation_repost -> 220ms
  ok -> idempotent: same id returned (Observation/def456)

[step] POST QuestionnaireResponse
  create_questionnaire_response -> 380ms
  ok -> qr_id=QuestionnaireResponse/ghi789
```

Exit codes:

| Code | Meaning                                               |
|------|-------------------------------------------------------|
| 0    | All five steps succeeded.                              |
| 1    | Configuration missing or `from_env()` failed.          |
| 2    | A FHIR step failed; the failure step is in the trace.  |

## 5. Run the gated pytest integration test

Once the smoke passes, the gated pytest test runs the same writes inside
the suite (so CI can pick it up if you opt in):

```bash
pytest agent/tests/integration/test_openemr_fhir_writer_live.py -v
```

Skipped automatically when `OPENEMR_FHIR_CLIENT_ID` is unset, so it stays
green in environments without credentials.

## Troubleshooting

- **`HTTP 400 invalid_request` from `/oauth2/default/token`** → with the
  legacy form-encoded path, often a placeholder client_id (literal
  `"..."`) snuck through. With the JWT path, usually the assertion is
  rejected. Run with `python -W default` and look for the WARNING from
  the writer; if it's missing, hit the endpoint with `curl -v` and read
  the JSON body's `hint` field.
- **`HTTP 401 invalid_client`** → the client is disabled in OpenEMR's
  admin UI, or the `kid` on the JWT doesn't match a `kid` in the
  registered JWKS. Set `OPENEMR_FHIR_KEY_ID` to the same value used as
  `--kid` when generating the keypair.
- **`HTTP 403 insufficient_scope` on POST Observation** → the registered
  client is missing one of the required scopes. The write client must
  include both `system/Observation.read` AND `system/Observation.write`;
  the read scope is required because `If-None-Exist` triggers a
  server-side search before write.
- **`HTTP 422` on POST DocumentReference** → check that the seed Patient
  UUID exists. Override with `OPENEMR_TEST_PATIENT_ID=<real uuid>`.
- **`HTTP 503` / connection reset** → Render's free tier sleeps; first
  request may take 30-60s while the dyno wakes. The writer's retry
  pattern (3 tries, exponential backoff) handles this; the smoke script
  will look "slow" once after a long idle.
- **JWT assertion fails with `invalid signature`** → almost always
  means the JWKS pasted into OpenEMR doesn't match the private key on
  disk. Re-run `python scripts/generate_openemr_jwks.py` and re-paste.
- **Different id returned on the idempotent re-post** → some OpenEMR
  builds don't honor `If-None-Exist` for FHIR writes. Not a hard
  failure; lab re-runs may double-write. Tracked in ADR-006 deviations.

## Cleanup of test writes

The smoke writes:

- 1 DocumentReference whose title is `smoke-<8 hex chars>.pdf`.
- 1-2 Observations (the second is idempotent and may not duplicate)
  with `code.text` `smoke-test-<6 hex chars>`.
- 1 QuestionnaireResponse linked to the smoke DocumentReference.

These are valid FHIR resources and harmless to leave; they live under
the seeded test Patient. To delete via OpenEMR's admin UI:

```text
Administration → Reports → Database Reports → Documents
```

Or via the FHIR API itself:

```bash
GET /apis/default/fhir/Observation?subject=Patient/<id>&code:text=smoke-test-
GET /apis/default/fhir/DocumentReference?subject=Patient/<id>
# then DELETE each by id
```

## References

- [ADR-006](../../.planning/adr/ADR-006-fhir-write-path.md) — design
  rationale, scope choice, idempotency strategy.
- `agent/tools/openemr_fhir_writer.py` — implementation.
- `scripts/generate_openemr_jwks.py` — keypair + JWKS generator.
- `scripts/smoke_openemr_fhir_writer.py` — operator smoke test.
- `agent/tests/integration/test_openemr_fhir_writer_live.py` — gated
  pytest test.
- SMART on FHIR Backend Services
  <https://hl7.org/fhir/uv/bulkdata/authorization/index.html>
- RFC 7523 — JWT Profile for OAuth2 Client Authentication
  <https://datatracker.ietf.org/doc/html/rfc7523>
