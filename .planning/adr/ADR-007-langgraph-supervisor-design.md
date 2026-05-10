# ADR-007: LangGraph supervisor + 2 workers design

**Status:** Accepted (Option B wire-up complete 2026-05-05)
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


## 2026-05-05 amendment — Option B: supervisor wired into /agent/chat

The original ADR shipped the LangGraph supervisor + workers + answerer at
`agent/runtime/{graph,supervisor,workers}.py` with passing live tests
(`test_graph_live.py`, 2/2). It did NOT plumb that graph into the deployed
HTTP surface — the deployed `/agent/chat` was still serving the Week-1 RGV
scaffold. This amendment closes that gap.

### What changed

Concrete additions on top of the original ADR-007 scope:

- `agent/http/schemas.py` — added `AttachmentBlob` (inline-base64, max 4
  per turn, base64 validator that rejects `data:` URL prefix) and the
  three structured-extraction response fields (`extraction_summaries`,
  `evidence_citations`, `extraction_cost_usd`). Existing `ChatResponse`
  fields unchanged; new fields default-empty so existing clients see no
  semantic shift.
- `agent/services/chat_turn.py` — added `run_graph_chat_turn()` that
  decodes blobs to tempfiles under `tempfile.mkdtemp(prefix="agent_attach_")`,
  runs `build_graph(cas).invoke(state)`, and projects the CAS-backed
  worker outputs into `ExtractionSummary` + `EvidenceCitation` rows.
  `langgraph` import is intentionally lazy (function-local) to keep the
  module loadable in environments where the W2 deps aren't installed
  yet — the Week-1 RGV path keeps working in that case.
- `agent/http/routes_chat.py` — branches on `body.attachments`; empty
  list dispatches to `run_scaffold_chat_turn` (Week-1 path,
  byte-identical), non-empty dispatches to `run_graph_chat_turn`. The
  graph path returns `verified=True` / `verify_retry_count=0` /
  `tool_result_keys=[]` since the supervisor's contract isn't a verify
  loop; the structured-extraction fields carry the graph's signal.
- `agent/tests/integration/test_chat_route_with_attachments.py` — 10
  new integration tests covering dispatcher correctness (graph vs
  scaffold paths don't cross-fire), validation (invalid base64,
  `data:` prefix, >4 attachments → 422), the response-shape contract,
  intake-axis vs lab-axis summary mapping, and scaffold backward-compat.
- `chat-ui/src/App.tsx` — file-input + doc-type select + attachment
  chip list, base64 encoding via `FileReader.readAsDataURL`, structured
  rendering of `extraction_summaries` and `evidence_citations` after
  the turn completes.
- `Dockerfile.agent` — added `COPY eval/corpus /app/eval/corpus`
  (the BM25 retriever resolves chunks via `Path(__file__).parents[2] /
  "eval/corpus"`, which doesn't exist in the deployed image without
  this).
- `deploy/requirements-agent.txt` — added `langgraph`, `pypdfium2`,
  `pillow`, `rank-bm25`, `cohere`. The `pillow` line is the most
  surprising: `pypdfium2.bitmap.to_pil()` lazily imports `PIL.Image`
  but does not declare it as a dependency, so a slim deploy image
  500s the first time the extractor renders a PDF page.

### Lessons surfaced by the deployed smoke

The first attachment-bearing smoke against
`https://clinical-agent-sl9y.onrender.com/agent/chat` hit three deploy-only
failure modes that local tests didn't catch:

1. **`ModuleNotFoundError: 'langgraph'`-class issues** — for a beat we
   thought this might be the failure mode, but actually the build was
   correctly installing the new requirements; the no-attach baseline
   returning 200 with the new response shape was the proof.
2. **`/app/eval/corpus` missing** — `agent/rag/corpus.py` walks up to
   the repo root, finds no corpus dir in the slim image, returns an
   empty BM25 index, and downstream chokes. Fixed by the Dockerfile
   COPY directive.
3. **`ModuleNotFoundError: 'PIL'`** — pypdfium2's lazy PIL import without
   a stated dependency. Fixed by adding `pillow>=10.0` explicitly.

These are documented in the requirements file with comment blocks so
the next person doesn't have to rediscover them.

### Verification

- 317 unit tests passing (= pre-Option-B baseline; zero regressions)
- 21 chat-route integration tests (11 existing + 10 new attachment-path)
- Live deployed smoke: HTTP 200, 10 lab results extracted (2 abnormal),
  `$0.0058` extraction cost, 3 evidence citations surfaced, 42.7 s
  total latency including Render cold-start. Snapshot:
  `.planning/eval-artifacts/2026-05-05-option-b-deployed-smoke.md`.
- Backward compat: `--no-attach` baseline returns 200 with default-empty
  values for the three new response fields. Existing clients
  unaffected.

### Decisions ratified by this round

- **Inline base64 (not a separate /upload endpoint):** keeps the demo
  + chat-ui flow a single round-trip; the supervisor already knows how
  to fan out over multiple `AttachmentDescriptor`s. The 10 MB ceiling
  on `content_base64` aligns with the Render env's
  `AGENT_MAX_BODY_BYTES=10485760`.
- **Lazy graph imports inside the bridge function:** keeps the module
  loadable without `langgraph` installed (Week-1 path keeps working in
  that case; only attachment-bearing requests surface an ImportError,
  and only at request time). This is a defense-in-depth pattern, not a
  long-term shipping mode.
- **Graph path's verify/retry semantics:** the supervisor doesn't
  retry on a "bad" answer the way the RGV scaffold does — the
  answerer's grounding contract IS the verification (every clinical
  claim must cite an extraction or a guideline chunk). The HTTP
  response surfaces this as `verified=True / verify_retry_count=0` so
  existing clients reading those fields still see them populated.

## References

- W2 PRD §4 (Multi-agent architecture)
- ADR-003 (state pointer pattern — referenced in routing/handoff logic)
- ADR-005 (eval rubrics — supervisor decisions tested in `safe_refusal` and `factually_consistent` categories)
- W2_ARCHITECTURE.md §8 (graph diagram + routing rules)
- `agent/runtime/turn_state.py` (state shape this graph operates on)
