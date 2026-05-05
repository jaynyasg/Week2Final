# ADR-003: TurnState carries content-addressed pointers, not full payloads

**Status:** Accepted
**Date:** 2026-05-04
**Deciders:** Jay Godfrey

## Context

The W2 PRD §4 requires a LangGraph supervisor + 2 workers (`intake_extractor`,
`evidence_retriever`) with logged handoffs. Each worker produces non-trivial
output: `intake_extractor` returns a fully-populated `ExtractionEnvelope`
(can be ~5-50 KB JSON depending on document); `evidence_retriever` returns a
list of `EvidenceChunk` objects with full source metadata.

The state object that flows between supervisor and workers needs to:
1. Be cheap to serialize for `HandoffLog.inputs_hash` / `outputs_hash`
2. Stay compact even on a 6-hop turn (the supervisor's max-hop bound)
3. Survive future moves to multi-instance deployment without reshape
4. Make replay trivial — every transition must reconstruct from logged digests

## Decision

Adopt a **content-addressed pointer pattern**: workers `cas.put(envelope) -> digest`,
return the SHA-256 digest, and the supervisor's `TurnState` carries lists of
digest strings, not the payloads themselves. The CAS backend is in-memory for
MVP; trivially swappable to SQLite / Render Postgres / S3 with no call-site
changes.

## Options Considered

### Option A: In-state full payloads ("maximal state")

| Dimension | Assessment |
|-----------|------------|
| Complexity | Low |
| State size at hop 6 | ~50-300 KB (multi-extraction + multi-evidence) |
| Serialization for HandoffLog hashes | Re-hash the whole payload each transition |
| Multi-instance future | State store must persist nested JSON |
| Debug ergonomics | Excellent — single dict has everything |

**Pros:** Easiest to reason about. No second store to manage. Workers don't need to know about the CAS at all.
**Cons:** State balloons on long turns. Every handoff re-hashes the whole payload, paying the serialization cost twice (once for the hash, once for the worker call). The state object itself becomes the persistence boundary if we ever go multi-instance.

### Option B: State pointer + content-addressed store (chosen)

| Dimension | Assessment |
|-----------|------------|
| Complexity | Medium — small CAS module (~100 lines) plus pointer-discipline in workers |
| State size at hop 6 | ~1-2 KB regardless of payload sizes |
| Serialization for HandoffLog hashes | The digest IS the hash; no re-hashing |
| Multi-instance future | Swap CAS backend (interface unchanged) |
| Debug ergonomics | One indirection (cas.get(digest)) but all blobs are addressable |

**Pros:** Compact state. Handoff hashing is free. Replay just needs the CAS — `HandoffLog.inputs_digest` reconstructs the exact bytes the worker saw. Decouples worker output lifetime from supervisor decision lifetime — a worker can produce an envelope, return its digest, and exit; the supervisor and downstream nodes share the digest, not a Python reference.
**Cons:** One extra module to test. Workers must remember the put-then-return-digest pattern (a small discipline cost; centralized via `attach_and_extract`).

### Option C: External KV store from day one (Redis / Render Postgres-backed)

| Dimension | Assessment |
|-----------|------------|
| Complexity | High |
| Operational surface | Adds a service to the deploy |
| MVP value | Negligible at single-instance scale |

**Pros:** Production-ready persistence on day one.
**Cons:** Premature. The CAS interface is the right abstraction; the in-memory backend is sufficient for MVP. Render Postgres can become the backend later via a single class swap.

## Trade-off Analysis

Option B trades a small amount of code complexity (a ~100-line CAS module + pointer discipline at worker boundaries) for compactness, free handoff-hashing, and future-multi-instance readiness. The in-memory backend is throwaway code; the *interface* is the durable abstraction.

Option A's debug ergonomics advantage is real but partial — once we add a global trace log, "click through to the blob" via `cas.get(digest)` is the same number of clicks as expanding a nested state dict. And A's single-dict state doesn't survive process boundaries cleanly: a future rollout of a separate "answerer" service would have to either re-hydrate the full state via JSON or build exactly the CAS we already would have.

## Consequences

**Easier:**
- `HandoffLog.inputs_digest` and `outputs_digest` are populated by reading state, not by re-hashing payloads.
- Replay tests can drive the supervisor with a CAS pre-populated from a logged trace — perfect for eval-harness regression triage.
- LangGraph's `Annotated[list[str], operator.add]` reducer handles concurrent worker appends without any worker needing to know about other workers.

**Harder:**
- Workers that want to enrich an existing payload (e.g., add a verification flag to an extraction) must put the modified envelope as a NEW digest, not mutate in-place. This is a feature, not a bug — immutability per hop makes traces unambiguous — but it's a learning curve.
- Some debug paths require `cas.get_as(digest, ExtractionEnvelope)` instead of plain attribute access. Mitigated by good logging at worker boundaries.

**To revisit:**
- When (or if) the in-memory CAS becomes a bottleneck. With 50 cases × 6 hops × 2 blobs/hop ≈ 600 blobs/run, and process restart between runs, in-memory is fine for the foreseeable future.
- Whether to add TTL / eviction. For demo data, no. For production-PHI later, yes — the CAS is itself a PHI surface and would want encryption-at-rest plus TTL.

## Action Items

- [x] `agent/runtime/cas.py` — `ContentAddressedStore` with `put` / `get` / `get_as`; module-level `default_store()` for simple wiring.
- [x] `agent/runtime/turn_state.py` — `TurnState` TypedDict with `extraction_digests`, `evidence_digests`, `handoff_digests` fields using LangGraph reducer annotations.
- [x] `agent/tools/attach_and_extract.py` — orchestrator that does `cas.put(envelope)` and returns `(envelope, digest)` so the supervisor can store the digest.
- [ ] Wire into LangGraph supervisor (Thursday work — see ADR-007).
- [ ] Add a CAS unit test once stage 3 (graph) lands, to cover the worker-pointer-discipline assumption.

## References

- `agent/runtime/cas.py` — implementation
- `agent/runtime/turn_state.py` — `TurnState` shape + `HandoffLog`, `EvidenceChunk`, `AttachmentDescriptor` payload models
- W2_ARCHITECTURE.md §8 — pointer-state pattern explanation in the doc
- ADR-007 (forthcoming) — supervisor design, will reference this ADR
