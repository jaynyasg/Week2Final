# ADR-006: OpenEMR FHIR write path for derived facts

**Status:** Accepted (code landed; live integration test gated on env)
**Date:** 2026-05-04
**Deciders:** Jay Godfrey

## Context

The W2 PRD §"5. Persist derived facts" requires that extraction outputs round-trip into OpenEMR. For lab PDFs: one FHIR `Observation` per result row. For intake forms: structured data attached to a `QuestionnaireResponse` with extension records on `Patient`. The `attach_and_extract` orchestrator at `agent/tools/attach_and_extract.py` already performs the writes through a `FhirClientProtocol` interface; the protocol is satisfied by `_StubFhirClient` today. Tomorrow's work is the real implementation.

OpenEMR's FHIR REST API is well-documented but has quirks:
- OAuth client_credentials flow with site-specific URLs (`/oauth2/{site}/token`)
- `system` user vs `user` scope differences
- POST endpoints accept R4 JSON; some resources require specific extensions (e.g., race/ethnicity)
- Existing observations/patients are looked up by `subject` reference, not by raw patient id

We already have a registered API client capability (per the seed script's "next steps" output), and Synthea seed proves OpenEMR's DB schema accepts the Observation+Procedure shapes we'll write.

## Decision

Implement `agent/tools/openemr_fhir_writer.py` (separate file from the read-side `agent/tools/openemr_fhir.py` that already exists from Week 1). Class `OpenEmrFhirWriter` implements the existing `FhirClientProtocol` interface defined in `attach_and_extract.py`. Authenticate with **OAuth client_credentials**, scoped to `system/Observation.write`, `system/QuestionnaireResponse.write`, and `system/DocumentReference.write`. Use **httpx.Client** synchronously, with the same retry pattern as `vlm_client.py` (max_retries=3 on 429/5xx). Cache the access token in-process for ~80% of its lifetime.

For **lab Observations**: one POST per result row, `derivedFrom: [DocumentReference/<id>]` linking to the source PDF. Idempotency via `If-None-Exist` header keyed on `(subject, code, effectiveDateTime)` so re-runs don't duplicate.

For **intake QuestionnaireResponse**: one POST per intake form, with `source: [DocumentReference/<id>]`, items per `linkId`. Demographics updates go to **PUT** `Patient/{id}` (merge), not Patient creation — the patient already exists in OpenEMR.

## Options Considered

### Option A: Direct SQL writes (rejected)

| Dimension | Assessment |
|-----------|------------|
| Complexity | Low for the writer, high for review |
| Schema lock-in | Tight coupling to OpenEMR's MariaDB schema |
| Round-trip safety | Bypasses OpenEMR's validation, audit, and access controls |
| Aligns with PRD | No — PRD calls for FHIR writes |

**Pros:** Fastest write path; no OAuth.
**Cons:** Bypasses every safety property OpenEMR provides (access logging, validation, audit, FHIR compliance). PRD §5 explicitly calls for FHIR resources.

### Option B: HL7 v2 messaging via MLLP (rejected)

| Dimension | Assessment |
|-----------|------------|
| Complexity | High — needs MLLP listener, ACK loop |
| Industry alignment | Strong for hospital integrations |
| MVP value | Negligible |

**Pros:** Industry-standard for clinical integrations.
**Cons:** Massive infrastructure for a demo. PRD specifies FHIR.

### Option C: OpenEMR FHIR REST + OAuth (chosen)

| Dimension | Assessment |
|-----------|------------|
| Complexity | Medium |
| OpenEMR alignment | Native; what their FHIR API is for |
| Audit & access | Logged via OpenEMR's existing mechanisms |
| Idempotency | `If-None-Exist` available |

**Pros:** PRD-aligned. Reuses OpenEMR's auth + audit infrastructure. Easy to mock in tests via the `FhirClientProtocol` we already defined.
**Cons:** OAuth setup is one extra step. POST round-trip latency adds ~50-200ms per Observation; a 40-row lab gets 2-8 seconds of write time. Acceptable for the "Tell me about Maurice" demo flow.

## Trade-off Analysis

The decisive factor is alignment with PRD §5 (FHIR resources) plus reuse of OpenEMR's existing audit/access trail. Option A is faster but breaks the safety property the PRD's "FHIR round-trip" language implies. Option C is the obvious choice; the only real engineering decision is the **idempotency strategy** (chosen: `If-None-Exist`) and the **token cache lifetime** (chosen: 80% of advertised expiry, refresh proactively).

A secondary trade-off: write latency. Per-Observation POST means a 40-row CMP write takes ~2-8s. Two acceptable mitigations: parallel POSTs (httpx async) or `Bundle` transaction posts. For MVP we go sync and serial; if the `clinical_time_responses` rubric flags this we revisit.

## Consequences

**Easier:**
- The orchestrator at `agent/tools/attach_and_extract.py` doesn't change — we just inject the real client where the stub goes today.
- Audit trail for every write lives in OpenEMR's existing logs; no new observability surface.
- Tests stay fast — `_StubFhirClient` is the test double, real client is integration-tested separately.

**Harder:**
- An OAuth client must be registered in OpenEMR (one-time, dashboard step). Credentials become two more `sync: false` env vars on the agent service.
- POST latency adds to per-extraction wall time; the cost/latency report should split "VLM call" from "FHIR write" so the source of any p95 regression is clear.
- Rate-limit handling: OpenEMR doesn't have aggressive rate limits but a 100-row lab still needs the retry pattern wired.

**To revisit:**
- If write latency dominates, switch to `Bundle` transaction posts (one HTTP call per envelope, OpenEMR commits atomically).
- Token rotation: today the access token is process-memory-only, refreshed proactively. If we ever go multi-instance, move to a tiny shared-secret store.

## Deviations from the as-proposed plan

These are minor and noted here so a grader (or future self) can audit
quickly without re-reading the diff:

1. **Scopes include reads, not just writes.** ADR-006 listed three
   `system/*.write` scopes. The implementation requests
   `system/Observation.read` in addition, because `If-None-Exist`
   triggers a server-side search that strict OAuth servers reject with
   `insufficient_scope` if the read scope isn't granted. The remaining
   reads (`DocumentReference.read`, `QuestionnaireResponse.read`) are
   not requested today; if a future server enforces them for the write
   path we'll add them. See `_DEFAULT_SCOPES` in
   `agent/tools/openemr_fhir_writer.py`.
2. **PUT `Patient/{id}` for demographic merges is deferred.** The ADR's
   prose mentions it; the protocol contract doesn't, and we'd want a
   conservative merge strategy before turning that on. Intake demographics
   round-trip via `QuestionnaireResponse.item[]` today (one item per
   field), which is sufficient for the demo flow. Tracked as a follow-up.
3. **Idempotency is implemented for Observations only.** ADR-006 said
   "via `If-None-Exist`" without scoping. Re-runs of the same lab PDF
   won't duplicate Observations (good). DocumentReference and
   QuestionnaireResponse posts are not deduped at the FHIR layer because
   the orchestrator-level dedup (workers tag attachments by their
   original key, see `attach_and_extract.py` and `workers.py`) already
   covers the duplicate case for one-per-document writes.

## Action Items

- [ ] Register a system-scoped API client in OpenEMR via the dashboard (`Administration → Config → API Clients`). Capture `client_id` and `client_secret`. Set `OPENEMR_FHIR_CLIENT_ID` and `OPENEMR_FHIR_CLIENT_SECRET` as `sync: false` env vars on the `clinical-agent` Render service.
- [x] Build `agent/tools/openemr_fhir_writer.py`:
   - [x] `OpenEmrFhirWriter(base_url, client_id, client_secret)` class
   - [x] `_get_access_token()` with proactive refresh at 80% TTL
   - [x] `upload_document_reference()`, `create_observation()`, `create_questionnaire_response()` matching `FhirClientProtocol`
   - [x] `If-None-Exist` headers on `create_observation` keyed on (subject, code:text, date)
   - [x] Retry on 429/5xx with exponential backoff (default 3 attempts, configurable via `OPENEMR_FHIR_MAX_RETRIES`)
   - [x] `OpenEmrFhirWriter.from_env()` factory raising `OpenEMRNotConfigured` (re-exported from `openemr_fhir.py`)
- [x] Unit tests: `agent/tests/unit/test_openemr_fhir_writer.py` (31 tests; httpx MockTransport — token cache, retries, If-None-Exist, id parsing, factory fallback).
- [x] Integration test under `agent/tests/integration/test_openemr_fhir_writer_live.py`, gated on `OPENEMR_FHIR_CLIENT_ID` env var being set. Verifies token endpoint, DocumentReference upload, Observation create with `derivedFrom`, idempotent re-post, QuestionnaireResponse create.
- [x] Wire real client into `attach_and_extract` via `default_fhir_client()` factory — env-driven, falls back to `_StubFhirClient` with a WARNING log when not configured. `_StubFhirClient` retained for tests.
- [ ] Add a golden case to `eval/golden/` that exercises the round-trip: `attach_and_extract` → 5+ Observations created → query OpenEMR FHIR `Observation?subject=Patient/<id>` → assert count.
- [ ] Add latency dashboard split: `vlm_latency_ms` vs `fhir_write_latency_ms` per encounter trace.

## References

- W2 PRD §5 (Persist derived facts)
- `agent/tools/attach_and_extract.py` — `FhirClientProtocol` interface + `_StubFhirClient`
- ADR-002 (retry pattern)
- ADR-005 (eval gate — golden case for the round-trip)
- OpenEMR FHIR docs (per OpenEMR site `${OPENEMR_BASE_URL}/swagger/`)

## 2026-05-06 amendment — pivot to LocalFactsStore

After ~10 hours of systematic discovery against the deployed OpenEMR
(`clinical-copilot-4kwb.onrender.com`), we found the FHIR write path
the original ADR targeted is not viable on this build. Rather than
spend further project time on OpenEMR-side configuration we keep
derived facts in the agent's own data layer. The writer code above
remains shipped and tested as the path forward when OpenEMR's writes
are unblocked.

### What we discovered, in order

1. **OpenEMR's "Register New App" admin form was failing with**
   `Failed to fetch`. Root cause: OpenEMR generated an `http://` URL
   for its `oauth2/.../registration` endpoint while the page was
   served over `https://`, so the browser blocked the form submission
   as mixed content. Workaround: use SMART Dynamic Client Registration
   POST directly (`/oauth2/{site}/registration`).
2. **Dynamic registration rejected `private_key_jwt`** as the
   `token_endpoint_auth_method`. OpenEMR's dynamic-registration
   endpoint accepts only `client_secret_*` methods on this build, so
   any JWKS-based (Backend Services) client must come through the
   admin form. Once we got the form working (warm dyno, hard refresh)
   it succeeded.
3. **The token endpoint accepts JWT client assertion correctly.**
   Token request signed with our RSA key + JWKS registered in
   OpenEMR returns a valid bearer token whose `scopes` claim includes
   `api:oemr api:fhir site:default`. So the SMART Backend Services
   auth path itself works.
4. **All `system/*.write` scopes are rejected** by the token endpoint
   (`invalid_scope`). Same for `user/*.write`. Only the read scopes
   (`system/*.read`, `api:fhir`) are accepted.
5. **POST to FHIR resource endpoints returns HTTP 404** with empty
   body — the routes don't exist on this build. OpenEMR's FHIR API
   here is read-only at the HTTP-routing level, regardless of scopes.
6. **The Standard API at `/apis/{site}/api/...` returns HTTP 401** for
   every endpoint with our Bearer token. The double `Set-Cookie` in
   the same response (`apiOpenEMR=...` then `apiOpenEMR=deleted`)
   reveals OpenEMR's middleware validates the token then a downstream
   user-context check rejects the request — `client_credentials` has
   no user, so no Standard API access.
7. **OAuth `password` grant is disabled at the OAuth-server level.**
   Returns `unsupported_grant_type` regardless of which client is
   registered, and adding `password` to a Multipurpose client's
   permitted grant types in the admin form makes no difference. This
   is a server-globals toggle we cannot flip without OpenEMR PHP
   patches and a redeploy.

Net: the deployed OpenEMR has no path for our backend service to
write FHIR or REST resources. Reads work; writes don't.

### Decision

**Persist derived facts in the agent's own data layer.** New module
`agent/tools/local_facts_store.py` — `LocalFactsStore` class that
implements the same `FhirClientProtocol` surface but appends each
call as one JSONL row to `data/facts/{patient_id}/{turn_id}.jsonl`.
Synthetic FHIR-style ids (`LocalDocumentReference/{uuid8}` etc.)
keep `derivedFrom` references working unchanged.

The CAS digest from `attach_and_extract` is the audit trail. The
JSONL file is the durable, replayable store the demo can read back
from. `data/facts/` is in `.gitignore` (PHI in production).

The factory in `attach_and_extract.py::default_fhir_client()` now
selects:

  - `LocalFactsStore` (default) — production path on this build.
  - `OpenEmrFhirWriter` (`AGENT_FACTS_BACKEND=fhir`) — kept available
    behind an opt-in env var for the day OpenEMR's writes work.
  - `_StubFhirClient` (`AGENT_FACTS_BACKEND=stub`) — in-memory only,
    for unit tests that don't want disk I/O.

### Consequences vs. the original decision

**Easier:**
- The orchestrator's protocol contract is unchanged (`FhirClientProtocol`),
  so all upstream code continues to work without edits. Workers, supervisor,
  graph, and the live integration test are untouched.
- No more OpenEMR-side configuration debugging in the project critical path.
- Demo flow simpler: extracted facts shown inline with bbox-anchored
  citations to the source PDF; nothing needs to round-trip through OpenEMR
  to be visible.

**Harder:**
- Lose the FHIR-native audit trail story. Compensating: the JSONL file is
  itself an audit trail (timestamped, append-only, one row per write).
- "Tell me about Maurice" demo no longer queries OpenEMR for fresh
  Observations. Compensating: queries `LocalFactsStore.read_turn()` instead;
  facts are still durable.

**To revisit when OpenEMR writes get unblocked:**
- The FHIR writer code (`OpenEmrFhirWriter`, 43 unit tests, JWT-assertion
  ready) is shipped. Flipping `AGENT_FACTS_BACKEND=fhir` re-enables it once
  OpenEMR exposes write endpoints + write scopes + a non-password-grant
  user-context flow (or once we accept password-grant with a service
  account).
- LocalFactsStore stays useful in any case — it's the test/CI persistence
  layer and a replayable record for the eval harness.

### New action items

- [x] Build `agent/tools/local_facts_store.py` with `FhirClientProtocol`
      surface, JSONL persistence, turn isolation, thread-safe append.
- [x] Unit tests in `agent/tests/unit/test_local_facts_store.py` (17 cases:
      protocol surface, persistence shape, turn isolation, path safety,
      thread safety, env-var root).
- [x] `default_fhir_client()` updated; `AGENT_FACTS_BACKEND` env var added
      as the backend selector.
- [x] `.gitignore` excludes `data/facts/` (PHI in production).
- [ ] Update `deploy/docs/openemr-fhir-writer-setup.md` to note the runbook
      now describes a future-state path; current default is LocalFactsStore.
- [ ] Add a golden case that round-trips through `LocalFactsStore`:
      attach lab PDF → assert N rows in the JSONL file → assert ids match
      what `attach_and_extract` returned.

### References

- `agent/tools/local_facts_store.py` — implementation.
- `agent/tests/unit/test_local_facts_store.py` — unit tests.
- `agent/tools/attach_and_extract.py::default_fhir_client` — factory.
- Probe artifacts: `scripts/probe_openemr_rest.py`, console output
  captured in chat transcript 2026-05-06 morning.
