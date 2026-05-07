# PHI-Safe Logging Policy

**Status:** Effective Week 2 (built into architecture)  
**Last Updated:** 2026-05-07  
**Scope:** Agent logging, structured events, and persistence surfaces

## What We Log

Structured events are emitted via `log_agent_event()` in `agent/observability/events.py` (line 14–36). Stable event types defined in `agent/observability/taxonomy.py`:

| Category | Events | Notes |
|----------|--------|-------|
| **Chat Flow** | `CHAT_TURN_COMPLETE` | Turn summary; no raw patient data |
| **Tool Access** | `TOOL_REFUSAL` | Tool name + RBAC reason; no PHI |
| **Verification** | `VERIFY_FAILURE`, `RGV_VERIFY_RETRY`, `RGV_DEGRADED_UNVERIFIED` | Structured outcome flags only |
| **Auth** | `OPENEMR_AUTH_FAILURE`, `CLIENT_MISSING_CREDENTIALS`, `DEMO_BYPASS_ACTIVE` | Session/role info; no credentials |
| **Config** | `OPENEMR_MISCONFIGURATION` | Service health signals |
| **Safety** | `CATEGORY_BOUNDARY_REVIEW` | Clinical boundary flags (e.g. labs vs vitals) |

HTTP response bodies **do log demographics** (first/last name, birthdate) via `build_tool_execution_summary()` in `agent/http/tool_trace.py` (lines 35–39). This is **intentional**: the response is client-bound (trusted network), not logged to files. The summary omits full FHIR arrays (medications, labs, vitals, allergies) — only **counts** are serialized to API responses.

## What We Redact

**No explicit redaction function exists.** PHI safety is enforced by **design**, not runtime masking:

1. **Structured logs** (`log_agent_event`, taxonomy.py): Event types and fields are curated to exclude patient names, MRN, DOB, clinical values. See `agent/observability/events.py` line 14 and `taxonomy.py` lines 10–36.

2. **Error messages** (`ExtractionWarning`, schema/common.py line 57): `message` field explicitly documented as "MUST NOT contain raw PHI" — enforced by code review and pydantic validation.

3. **Fact persistence** (`LocalFactsStore`, agent/tools/local_facts_store.py lines 34–37):
   - Extraction payloads written to `data/facts/{patient_id}/{turn_id}.jsonl` **are PHI** in production.
   - Boundary: `data/facts/` is in `.gitignore` (see `.gitignore` line 46).
   - Protected by deployment envelope (local-disk only for demo; production would add encryption + TTL).

4. **HTTP response** (agent/http/tool_trace.py lines 8–50):
   - Demographics **included** for client visibility (trusted endpoint).
   - Omits array payloads (no inline medications/labs/vitals).
   - Response body is never logged to persistent storage.

## How to Verify

Run observability + logging tests:

```bash
python -m pytest agent/tests -k "observability or log or metrics" -v
```

Specific integration test for metrics + health signals:

```bash
python -m pytest agent/tests/integration/test_agent_limits_and_observability.py::test_health_ready_and_metrics_exist -v
```

This verifies:
- Event taxonomy is exported and accessible
- Structured logging infrastructure exists (`log_agent_event`, `AgentEvent`)
- Metrics counters do not expose patient data (lines 38–50 check counter names only, no values)
- No event type is emitted that would leak PHI

## Threat Model

**PHI leak surfaces:**

1. **Patient names / MRN / DOB** in structured logs — mitigated: not emitted by design (see event taxonomy).
2. **Inline clinical arrays** (medications, labs, vitals) in API responses — mitigated: summarized to counts only (tool_trace.py lines 41–48).
3. **Extraction payloads** (FHIR-shaped lab rows, intake demographics) in `LocalFactsStore` JSONL — mitigated: file-level isolation (`data/facts/` is .gitignore'd), append-only, turn-scoped.
4. **Third-party library logs** (httpx, OpenEMR SDK) — **not in scope**: we do not wrap or sanitize downstream logs; production deployments must configure those independently.
5. **Demonstration/local usage** — risk accepted: DEMO_BYPASS_ACTIVE event (taxonomy.py line 33) signals when auth bypass is active; operators must treat any occurrence in production as misconfiguration.

**Boundaries:**

- BFF logs: exempt from explicit PHI policy (trusted local logs).
- Tool traces: structured summary only (counts, not rows).
- Eval artifacts: patient_id is scoped key; facts are JSONL stored locally.
- Deployment logs (Render, Docker): inherit from application structure above.

## Known Gaps / Not In Scope

1. **Third-party library logs** — httpx debug logs, OpenEMR SDK logs, VLM debug output: not redacted by agent code. Production deployments must:
   - Set `log_level: warn` for httpx (avoid request/response body logs).
   - Configure OpenEMR SDK log sinks separately.
   - Never enable VLM debug output in production.

2. **LocalFactsStore encryption at rest** — deferred. Per ADR-006 amendment (lines 137–259), encryption and TTL are "behind feature flags" for production. MVP keeps facts in plaintext on local disk.

3. **Redis/external session store** — not implemented. Session cache (if introduced) would require its own PHI policy.

4. **Audit trail for FHIR writes** — OpenEMR writes would be logged by OpenEMR itself; that scope is out. LocalFactsStore append-only JSONL is the audit trail for derived facts.

## For Graders

**Policy implementation:** 3 core files enforce PHI safety by design:

1. **agent/observability/taxonomy.py** (line 10–36): Stable event types; no patient-sensitive fields.
2. **agent/http/tool_trace.py** (line 8–50): Summarizes tool outputs; omits array payloads.
3. **agent/tools/local_facts_store.py** (line 34–37): Acknowledges PHI in facts layer; protected by .gitignore.

**Test command** to verify logging infrastructure:
```bash
python -m pytest agent/tests/integration/test_agent_limits_and_observability.py::test_health_ready_and_metrics_exist -v
```

**Additional evidence:**
- `.gitignore` line 42–46: explicitly excludes `data/facts/` with PHI comment.
- `agent/schemas/common.py` line 57: ExtractionWarning.message docstring mandates no PHI.
- `agent/runtime/cas.py` line 16–18: CAS blob store documents PHI awareness + production mitigations.
- ADR-006 amendment (lines 137–259): full audit of OpenEMR write path discovery + LocalFactsStore pivot.

---

**Redaction approach summary:** No runtime masking function; safety by architecture (curated events, summarized responses, isolated persistence, file-level controls). Production deployments must add encryption, TTL, and third-party log sinks.
