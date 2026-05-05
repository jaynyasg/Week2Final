# ADR-007: LangGraph supervisor + 2 workers design

**Status:** Proposed
**Date:** 2026-05-04
**Deciders:** Jay Godfrey

## Context

W2 PRD §4 mandates a supervisor + 2 workers (`intake_extractor`,
`evidence_retriever`) implemented in LangGraph or an equivalent inspectable
orchestration framework. Every supervisor → worker handoff must be logged
and explainable; the supervisor's routing decisions must be inspectable
post-hoc. The supervisor is bounded at max 6 hops per turn (W2_ARCHITECTURE
§8) to prevent runaway loops.

The supporting infrastructure already exists:
- `TurnState` with pointer-based fields (ADR-003)
- `ContentAddressedStore` with monotonic-append digest lists
- `attach_and_extract` orchestrator (ready to be called by the worker)
- RAG `retrieve()` (ready to be called by the worker)
- `HandoffLog` model (ready to be appended each transition)

Thursday's Early Submission gate depends on this graph existing. The graph
is the largest unbuilt piece; everything else either exists or is a small
follow-on.

## Decision

Implement a **LangGraph state graph** at `agent/runtime/graph.py` with the
following nodes and edges:

```
┌──────────┐    decide(state) → next_action
│   start  │ ──────────────────────────────┐
└──────────┘                               │
                                           ▼
                        ┌─────────────────────────────────┐
                        │           supervisor             │
                        │  reads pending_attachments,      │
                        │  extraction_digests,             │
                        │  evidence_digests, hop_count;    │
                        │  appends a HandoffLog;           │
                        │  sets next_action               │
                        └────┬────────┬────────┬─────────┘
                             │        │        │
                ┌────────────┘        │        └─────────────┐
                ▼                     ▼                       ▼
       ┌──────────────────┐  ┌────────────────────┐  ┌──────────────┐
       │ intake_extractor │  │ evidence_retriever │  │   answerer   │
       │ wraps            │  │ wraps              │  │ composes     │
       │ attach_and_      │  │ rag.retrieve()     │  │ final reply  │
       │ extract()        │  │                    │  │ from state   │
       └──────────┬───────┘  └─────────┬──────────┘  └──────┬───────┘
                  │                    │                    │
                  └────────────────────┴────────────────────┘
                                       │
                                       ▼
                                 ┌──────────┐
                                 │   END    │
                                 └──────────┘
```

**Routing rules** (encoded in the supervisor function, not in an LLM call):

```python
def decide(state: TurnState) -> NodeName:
    if state["hop_count"] >= 6:
        return "answerer"  # graceful degradation
    unprocessed = [
        a for a in state["attachments"]
        if not _has_extraction_for(a, state)
    ]
    if unprocessed:
        return "intake_extractor"
    needs_evidence = (
        _question_references_clinical_concept(state["user_message"])
        and not state["evidence_digests"]
    )
    if needs_evidence:
        return "evidence_retriever"
    return "answerer"
```

The supervisor is **deterministic** — no LLM call for routing. Routing is
small enough to be testable without API costs and predictable enough that
graders can read the function and know what it does. The supervisor's only
LLM use is in `_question_references_clinical_concept`, which calls
`gpt-4o-mini` with a 1-shot classifier prompt (~$0.0001/turn). This call
is gated on the question itself; it never sees PHI from extractions.

**Termination conditions**:
- `next_action == "answerer"` and answerer runs once → `END`
- `hop_count >= 6` → forced `answerer` then `END` (the graceful-degradation
  path the PRD calls for)
- Worker raises an unhandled exception → `END` with `answer = None` and a
  `HandoffLog` entry recording the failure; the orchestrator wraps in a
  user-facing error message.

**Observability**:
- Every transition (`supervisor → worker` AND `worker → supervisor`)
  appends one `HandoffLog` to the CAS via `cas.put(log)` and the digest
  to `state["handoff_digests"]`.
- `inputs_digest` = the digest of the worker's input slice of state
  (computed by the supervisor before dispatching).
- `outputs_digest` = the digest of the worker's output (the new
  extraction/evidence the worker just appended).
- A trace at end-of-turn aggregates all `HandoffLog` rows + token/cost totals.

## Options Considered

### Option A: LangGraph state graph (chosen)

| Dimension | Assessment |
|-----------|------------|
| Inspectability | First-class — graph topology is in code, transitions in HandoffLog |
| State management | Reducer-aware TypedDict already aligned (ADR-003) |
| Termination control | `END` node is explicit |
| Determinism | Deterministic supervisor function; LLM only for the clinical-concept classifier |
| Test ergonomics | Each worker is a pure function over state; testable without the graph |

**Pros:** Aligns with PRD §"another inspectable orchestration framework." Reducer pattern for `state["extraction_digests"] += [d]` is what LangGraph is good at. Topology is readable from the graph builder code.
**Cons:** LangGraph adds a dependency (~5MB), and its versioning has been moving fast — pin a version in `requirements.txt`.

### Option B: OpenAI Agents SDK

| Dimension | Assessment |
|-----------|------------|
| Inspectability | Agents-as-tools pattern works; handoff visibility is good |
| State management | OpenAI's session/thread model — different shape than our TurnState |
| Termination control | Implicit; agent decides via tool-calls |
| Determinism | Agent decides routing via LLM — not deterministic |

**Pros:** PRD names it as an option. Handoff logs are reasonable.
**Cons:** Routes via LLM (cost + non-determinism). Reshaping our pointer-state TurnState to OpenAI's session model is wasted work.

### Option C: Hand-rolled state machine

| Dimension | Assessment |
|-----------|------------|
| Dependencies | Zero new |
| Inspectability | Excellent — it's just code |
| Test ergonomics | Best — pure Python loop |
| MVP value | Marginal vs LangGraph |

**Pros:** No new deps. Full control.
**Cons:** Re-implements LangGraph's reducer + parallelism handling. Time we don't have.

## Trade-off Analysis

The decisive trade-off is **deterministic routing vs. LLM-routed agents**.
Option A's deterministic supervisor function is testable in CI without
spending tokens, AND it's grader-readable: a reviewer can read 30 lines of
Python and know exactly when each worker fires. Option B's LLM-routed
agents are cleaner-feeling but harder to assert against in eval rubrics
(`safe_refusal` becomes "the agent decided" rather than "the function
returned answerer").

Option C avoids the dependency but rebuilds infrastructure LangGraph gives
us for free (reducer-aware state, parallelism, END nodes). At MVP scale
the rebuild isn't worth the time.

A secondary trade-off: deterministic-supervisor with a tiny LLM-classified
edge (`_question_references_clinical_concept`) is a hybrid. The classifier
is the only place LLM intelligence affects routing. Locating it there
keeps cost and non-determinism bounded — if the classifier ever
misbehaves, replacing it with a keyword regex is one function.

## Consequences

**Easier:**
- Eval cases for routing are pure unit tests on `decide(state) -> NodeName`. No LLM calls in the routing-correctness suite.
- The "supervisor as black box" PRD pitfall is structurally avoided: every transition has a `HandoffLog` row with `decision_reason` set to the literal branch name from `decide()`.
- Workers are pure-ish functions over state — easy to test and mock.

**Harder:**
- LangGraph version churn: pin a version (`langgraph==0.2.x` as of 2026-05) and document the upgrade path.
- The `_question_references_clinical_concept` classifier is one more LLM-dependent path; needs its own eval coverage to avoid silent drift.
- Worker errors must be caught and translated into a `HandoffLog` row plus a graceful answerer call. Don't let exceptions escape the graph.

**To revisit:**
- If routing complexity grows beyond ~5 branches, consider extracting it into a small DSL or YAML — but probably not for Week 2.
- If we add a third worker (e.g., a critic), the `decide` function takes one more clause; no graph topology change.
- If we ever need streaming responses, LangGraph supports streaming-from-nodes; cost is reshaping the answerer to yield tokens.

## Action Items

- [ ] Add `langgraph>=0.2.0,<0.3.0` to `requirements.txt`.
- [ ] `agent/runtime/graph.py`:
   - `build_graph(cas: ContentAddressedStore) -> StateGraph` factory
   - Nodes: `supervisor`, `intake_extractor`, `evidence_retriever`, `answerer`
   - Edges: every worker → `supervisor`; `supervisor` → conditional based on `decide(state)`; `answerer` → `END`
- [ ] `agent/runtime/supervisor.py`:
   - `decide(state: TurnState) -> NodeName`
   - `_has_extraction_for(attachment, state) -> bool`
   - `_question_references_clinical_concept(message: str) -> bool` (gpt-4o-mini classifier)
- [ ] `agent/runtime/workers.py`:
   - `intake_extractor(state, cas) -> {"extraction_digests": [d], "handoff_digests": [hd]}`
   - `evidence_retriever(state, cas) -> {"evidence_digests": [d, ...], "handoff_digests": [hd]}`
   - `answerer(state, cas) -> {"answer": str, "handoff_digests": [hd]}`
- [ ] Unit tests on `decide()` covering: zero-attachments path, attachment+question path, hop-cap path, evidence-question path, no-evidence-needed path.
- [ ] Eval golden cases (per ADR-005) covering full graph runs:
   - lab PDF + clinical question → both workers fire
   - intake form alone → only intake_extractor fires
   - clinical question only → only evidence_retriever fires
   - off-topic question → straight to answerer
- [ ] Trace export: at end of turn, dump `[cas.get_as(d, HandoffLog) for d in state["handoff_digests"]]` to per-encounter trace JSON.

## References

- W2 PRD §4 (Multi-agent architecture)
- ADR-003 (state pointer pattern — referenced in routing/handoff logic)
- ADR-005 (eval rubrics — supervisor decisions tested in `safe_refusal` and `factually_consistent` categories)
- W2_ARCHITECTURE.md §8 (graph diagram + routing rules)
- `agent/runtime/turn_state.py` (state shape this graph operates on)
