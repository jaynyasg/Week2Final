# OpenEMR FHIR writer setup

This runbook covers the one-time work to enable the production
`OpenEmrFhirWriter` (per [ADR-006](../../.planning/adr/ADR-006-fhir-write-path.md)).
Until you complete it, `attach_and_extract` falls back to `_StubFhirClient`
and emits a single WARNING line on each call.

## 1. Register a system-scoped API client in OpenEMR

OpenEMR has its own admin UI for OAuth client registration; you cannot do
this from the agent service.

1. Sign in to your OpenEMR instance:
   - Production (Render): <https://clinical-copilot-4kwb.onrender.com/>
   - Local dev: whatever your `OPENEMR_BASE_URL` is.
2. Navigate to **Administration → Config → API Clients**.
3. Click **Register New Client** and fill in:

   | Field          | Value                                                     |
   |----------------|-----------------------------------------------------------|
   | Application name | `AI Copilot Writer`                                     |
   | Application type | `Confidential`                                          |
   | Grant types    | `client_credentials`                                       |
   | Scopes         | `system/DocumentReference.write` `system/Observation.read` `system/Observation.write` `system/QuestionnaireResponse.write` |
   | Redirect URIs  | leave empty (client_credentials does not redirect)         |
   | Logout URI     | leave empty                                                |

4. Save. OpenEMR shows the `client_id` and `client_secret` **once** — copy
   both before navigating away.
5. (Optional but recommended) on the same page, mark the client as
   **enabled** and confirm `system` scope is allowed under
   **Globals → Connectors → FHIR API**.

The read-side already runs against the same `/oauth2/{site}/token`
endpoint (see `agent/tools/openemr_fhir.py`), so the OAuth surface itself
is proven; what the new client adds is the `system/*.write` scopes.

## 2. Set the env vars

Two places matter — your local machine for the smoke test, and Render for
production.

### Local

```bash
export OPENEMR_BASE_URL="https://clinical-copilot-4kwb.onrender.com"
export OPENEMR_FHIR_CLIENT_ID="<client_id from step 1>"
export OPENEMR_FHIR_CLIENT_SECRET="<client_secret from step 1>"
# Optional: override Synthea seed patient if your env reseeded
# export OPENEMR_TEST_PATIENT_ID="<some uuid>"
```

PowerShell:

```powershell
$env:OPENEMR_BASE_URL = "https://clinical-copilot-4kwb.onrender.com"
$env:OPENEMR_FHIR_CLIENT_ID = "<client_id>"
$env:OPENEMR_FHIR_CLIENT_SECRET = "<client_secret>"
```

### Render (clinical-agent service)

Render dashboard:

1. Go to the `clinical-agent` service → **Environment** tab.
2. Add two **Secret** vars (so they don't leak into deploy logs):
   - `OPENEMR_FHIR_CLIENT_ID`
   - `OPENEMR_FHIR_CLIENT_SECRET`
3. `OPENEMR_BASE_URL` should already be set; if not, add it as a regular var.
4. Click **Save Changes**. Render will redeploy automatically.

Render CLI (if you have it set up):

```bash
render env set --service clinical-agent OPENEMR_FHIR_CLIENT_ID="<id>"
render env set --service clinical-agent OPENEMR_FHIR_CLIENT_SECRET="<secret>"
```

You do **not** need to add these vars to `render.yaml` — the writer
reads them at runtime via `os.environ`, and keeping secrets out of the
declarative config is the point.

## 3. Run the smoke test

From a checkout with the env vars set:

```bash
PYTHONPATH=. python scripts/smoke_openemr_fhir_writer.py
```

Expected output ends with `All steps OK` and exit code 0. Each step
prints a millisecond timing so you can see exactly where the
round-trip lands. A typical good run looks like:

```
[step] OAuth client_credentials -> access token
  get_access_token -> 380ms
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

## 4. Run the gated pytest integration test

Once the smoke passes, the gated pytest test runs the same writes inside
the suite (so CI can pick it up if you opt in):

```bash
pytest agent/tests/integration/test_openemr_fhir_writer_live.py -v
```

Skipped automatically when `OPENEMR_FHIR_CLIENT_ID` is unset, so it stays
green in environments without credentials.

## 5. Cleanup of test writes

The smoke script writes:

- 1 DocumentReference whose title is `smoke-<8 hex chars>.pdf`.
- 1-2 Observations (the second is idempotent and may not duplicate)
  with `code.text` `smoke-test-<6 hex chars>`.
- 1 QuestionnaireResponse linked to the smoke DocumentReference.

These are all valid FHIR resources and harmless to leave; they live
under the seeded test Patient. To delete:

```text
Administration → Reports → Database Reports → Documents
```

or, via FHIR (read-side OAuth client that already exists):

```bash
GET /apis/default/fhir/Observation?subject=Patient/<id>&code:text=smoke-test-
GET /apis/default/fhir/DocumentReference?subject=Patient/<id>
# then DELETE each by id
```

## Troubleshooting

- **HTTP 401 from `/oauth2/default/token`** → `client_id`/`client_secret`
  wrong, or the client is disabled in OpenEMR's admin UI.
- **HTTP 403 with `insufficient_scope` on POST Observation** → the
  registered client is missing one of the four scopes from step 1. The
  write client must include both `system/Observation.read` and
  `system/Observation.write`; the read scope is required because
  `If-None-Exist` triggers a server-side search before write.
- **HTTP 422 on POST DocumentReference** → check that the seed Patient
  UUID actually exists. If your OpenEMR was reseeded, set
  `OPENEMR_TEST_PATIENT_ID` to a real UUID (find one via
  `/apis/default/fhir/Patient?_count=1`).
- **HTTP 503 / connection reset** → Render's free tier sleeps; first
  request may take 30-60s while the dyno wakes. The writer's retry
  pattern (3 tries, exponential backoff) is configured for exactly this
  case but the smoke script will look "slow" for one run after a long
  idle.
- **Different id returned on the idempotent re-post** → some OpenEMR
  builds don't honor `If-None-Exist` for FHIR writes. Not a hard
  failure; it just means lab re-runs may double-write. Tracked in
  ADR-006 deviations as a follow-up if it bites a real eval case.

## References

- [ADR-006](../../.planning/adr/ADR-006-fhir-write-path.md) — design
  rationale, scope choice, idempotency strategy.
- `agent/tools/openemr_fhir_writer.py` — implementation.
- `scripts/smoke_openemr_fhir_writer.py` — this runbook's executable
  cousin.
- `agent/tests/integration/test_openemr_fhir_writer_live.py` — the gated
  pytest test.
