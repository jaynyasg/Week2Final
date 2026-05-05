# ADR-006: OpenEMR FHIR write path for derived facts

**Status:** Proposed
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

## Action Items

- [ ] Register a system-scoped API client in OpenEMR via the dashboard (`Administration → Config → API Clients`). Capture `client_id` and `client_secret`. Set `OPENEMR_FHIR_CLIENT_ID` and `OPENEMR_FHIR_CLIENT_SECRET` as `sync: false` env vars on the `clinical-agent` Render service.
- [ ] Build `agent/tools/openemr_fhir_writer.py`:
   - `OpenEmrFhirWriter(base_url, client_id, client_secret)` class
   - `_get_access_token()` with proactive refresh
   - `upload_document_reference()`, `create_observation()`, `create_questionnaire_response()` matching `FhirClientProtocol`
   - `If-None-Exist` headers per resource type
   - httpx `max_retries=3` per ADR-002 retry pattern
- [ ] Integration test under `agent/tests/integration/test_openemr_fhir_writer_live.py`, gated on `OPENEMR_FHIR_CLIENT_ID` env var being set.
- [ ] Wire real client into `attach_and_extract` via dependency injection — keep `_StubFhirClient` for unit tests.
- [ ] Add a golden case to `eval/golden/` that exercises the round-trip: `attach_and_extract` → 5+ Observations created → query OpenEMR FHIR `Observation?subject=Patient/<id>` → assert count.
- [ ] Add latency dashboard split: `vlm_latency_ms` vs `fhir_write_latency_ms` per encounter trace.

## References

- W2 PRD §5 (Persist derived facts)
- `agent/tools/attach_and_extract.py` — `FhirClientProtocol` interface + `_StubFhirClient`
- ADR-002 (retry pattern)
- ADR-005 (eval gate — golden case for the round-trip)
- OpenEMR FHIR docs (per OpenEMR site `${OPENEMR_BASE_URL}/swagger/`)
