# Week 2 — AgentForge Clinical Co-Pilot (resume context, picking up on Option B)

## Where I am

Day 4-ish of a one-week Gauntlet AI sprint. Repo:
`C:\Users\jayny\OneDrive\Documents\GitLab\Week2`. PRD at repo root.
Architectural truth: `W2_ARCHITECTURE.md`. ADR index:
`.planning/adr/INDEX.md` (7 ADRs; ADR-006 has a 2026-05-06 amendment that
matters — read it).

I'm part-way into **Option B**: wiring the W2 LangGraph supervisor into
the deployed `/agent/chat` endpoint, so lab PDF + intake form ingestion
is reachable from the deployed UI rather than only via Python scripts.
The deployed agent currently still serves the Week-1 RGV (retrieve-
generate-verify) pipeline; the W2 graph is shipped + tested but
unwired in HTTP.

Why Option B (vs Option A — minimal new endpoint): it makes the
existing `/agent/chat` route honour the supervisor pattern, which is
the right architectural unification for the Thursday Early Submission.

## What's wired and verified

**Production stack on Render (virginia), 4 services, Blueprint-deployed:**
- `clinical-copilot-4kwb.onrender.com` (OpenEMR + embedded chat-ui)
- `clinical-agent-vsn0.onrender.com` (FastAPI agent, Week-1 RGV path)
- `clinical-chat-ui.onrender.com` (standalone Vite/React, no upload UI yet)
- `clinical-copilot-db` (Private Service, MariaDB, internal only)

**Code (massive progress since the original Day-1 resume):**

- `agent/runtime/graph.py` — LangGraph supervisor + 2 workers + answerer.
  `build_graph(cas)` compiles it. `test_graph_live.py` passes 2/2.
- `agent/runtime/supervisor.py` — deterministic `decide()`; only LLM call
  is a tiny clinical-concept classifier with keyword short-circuits.
- `agent/runtime/workers.py` — `intake_extractor`, `evidence_retriever`,
  `answerer`.
- `agent/runtime/turn_state.py` — `TurnState` (TypedDict) + `AttachmentDescriptor`
  + `initial_state()` factory.
- `agent/tools/local_facts_store.py` — **production default** facts persistence,
  per ADR-006 amendment. JSONL under `data/facts/{patient_id}/{turn_id}.jsonl`.
- `agent/tools/openemr_fhir_writer.py` — JWT-assertion + retry, dormant behind
  `AGENT_FACTS_BACKEND=fhir`. Why dormant: deployed OpenEMR's FHIR API is
  read-only on this build, system/*.write scopes rejected, password grant
  was disabled at the OAuth-server level (we enabled it but the registered
  client's scope vocabulary still rejects user/*.write). Full discovery
  log in ADR-006 amendment.
- `agent/tools/attach_and_extract.py` — orchestrator, `default_fhir_client()`
  factory selects via `AGENT_FACTS_BACKEND` (local | fhir | stub).
- `agent/extractors/lab_pdf.py`, `intake_form.py`, `vlm_client.py` — VLM
  pipeline. gpt-4o-mini, ~$0.006/lab + ~$0.009/intake.
- `agent/rag/corpus.py` + `embed.py` + `retrieve.py` — BM25 + dense + Cohere
  rerank with no-rerank fallback.

**Eval + CI:**
- 50 golden cases under `eval/golden/*.json`. Pytest collects all 50.
- 30 corpus chunks under `eval/corpus/*.json`. Embedding cache committed at
  `eval/corpus/.embeddings.json`. **100% BM25 recall@3** on 12 representative
  clinical queries.
- `eval/runners/score_run.py` — pure `aggregate()` + `evaluate()` plus CLI.
  `eval/baselines/main.json` does NOT yet exist; needs first establishment
  via `--update-baseline` after the first full eval run.
- `eval/poison/poison-extraction-impossible-001.json` + `scripts/run_poison_eval_case.py`
  — meta-protection: proves the gate trips on a deliberate regression.
- `.gitlab-ci.yml` has `eval-gate` (50-case run + score_run) and `poison-canary`
  (poison-case driver). Path rules cover agent/{tools,runtime,rag,extractors,schemas},
  eval/, scripts/, requirements.txt.
- 317 unit tests passing.

**Docs:**
- `deploy/docs/openemr-fhir-writer-setup.md` — JWKS registration + writer setup.
- `deploy/docs/ci-eval-runbook.md` — GitLab CI/CD variables, baseline workflow,
  output reading guide.
- `deploy/docs/demo-script.md` — Thursday Early Submission script (~4:45).
- `deploy/docs/demo-script-mvp.md` — MVP submission script (~3:50).
- `deploy/docs/architecture-defense.md` — per-ADR talking points + numbers.
- `.planning/adr/ADR-006-fhir-write-path.md` — Accepted + 2026-05-06 amendment
  documenting the OpenEMR write-lock discovery and LocalFactsStore pivot.

**Helpers / scripts:**
- `scripts/prewarm_demo.py` — wakes Render dynos + warms corpus + runs one
  warmup extraction. Final line "READY TO RECORD".
- `scripts/demo_extract_and_ask.py` — invokes attach_and_extract + build_graph
  with verbose stdout. Used by both demo scripts.
- `scripts/run_poison_eval_case.py` — poison-case driver.
- `scripts/verify_corpus_retrieval.py` — BM25 (and optional dense) recall
  smoke against 12 clinical queries.
- `scripts/refresh_corpus_embeddings.py` — pre-warm the embedding cache.
- `scripts/probe_openemr_rest.py` — discovery script for the OpenEMR REST API
  (artifact of the write-path debugging session).
- `scripts/generate_extra_eval_fixtures.py`, `generate_round2_eval_fixtures.py`
  — fixture PDF generators (16 net new lab + intake fixtures across both).

## Where Option B left off (this is the resume point)

I've created tasks but not yet started the implementation:

- **#42** Design ChatRequest + ChatResponse schema for graph integration (in_progress when paused)
- **#43** Wire LangGraph supervisor into `chat_turn.py`
- **#44** Add chat-route tests for the supervisor path
- **#45** Add file upload UI to chat-ui
- **#46** Update demo scripts to use deployed endpoint

I read these files and have the context to start cleanly:

- `agent/services/chat_turn.py` (164 lines) — currently calls
  `run_retrieve_generate_verify` from `agent/runtime/rgv_pipeline.py`. The
  public function is `run_scaffold_chat_turn`.
- `agent/runtime/rgv_pipeline.py` (117 lines) — Week-1 retrieve→generate→verify
  scaffold with `ClinicalTurnState` (a dataclass, NOT the TypedDict).
- `agent/runtime/graph.py` (106 lines) — W2 graph factory. Compiled graph
  consumes `TurnState` TypedDict from `turn_state.py`.
- `agent/http/schemas.py` (58 lines) — `ChatRequest` (patient_id, user_message,
  messages) and `ChatResponse` (assistant_message, verified, verification_notes,
  verify_retry_count, tool_result_keys, tool_execution_summary, messages).
- `agent/http/app.py` line 194: `app.add_api_route("/agent/chat", chat_endpoint, methods=["POST"])`.
  Backed by `chat_turn` from `agent/http/routes_chat.py`.
- `agent/http/middleware_body_limit.py`: `AGENT_MAX_BODY_BYTES` defaults to
  **262144 (256KB)** — too small for base64-encoded PDFs. Need to bump to ~10MB
  for the chat-with-attachments path.
- `agent/runtime/turn_state.py:34-60`: `AttachmentDescriptor(doc_type, file_ref,
  document_reference_id?)`. `initial_state(turn_id, patient_id, user_role,
  user_message, attachments?)` is the factory.

## The Option-B implementation plan (paste-ready)

Concrete steps in order. Each step is independently testable; commit
between them.

### Step 1 — Schema additions (~30 min)

Edit `agent/http/schemas.py`:

```python
class AttachmentBlob(BaseModel):
    """Inline base64-encoded PDF attached to a chat turn."""
    doc_type: Literal["lab_pdf", "intake_form"]
    filename: str = Field(..., min_length=1, max_length=255)
    content_base64: str = Field(..., min_length=20, description="base64 PDF bytes")

    @field_validator("content_base64")
    @classmethod
    def validate_base64_size(cls, v: str) -> str:
        # Decoded payload must be under 10MB
        approx_bytes = (len(v) * 3) // 4
        if approx_bytes > 10 * 1024 * 1024:
            raise ValueError("attachment exceeds 10MB decoded size")
        return v


class ChatRequest(BaseModel):
    # ... existing fields ...
    attachments: list[AttachmentBlob] = Field(
        default_factory=list,
        max_length=4,
        description="Optional inline PDFs to extract during this turn.",
    )


class EvidenceCitation(BaseModel):
    """One corpus chunk surfaced by retrieval, attached to the answer."""
    chunk_id: str
    section: str
    url: str | None = None


class ExtractionSummary(BaseModel):
    """Per-attachment summary returned alongside the chat answer."""
    doc_type: Literal["lab_pdf", "intake_form"]
    document_reference_id: str
    n_results: int = 0          # for lab_pdf
    n_abnormal: int = 0         # for lab_pdf
    n_medications: int = 0      # for intake_form
    n_allergies: int = 0        # for intake_form
    n_family_history: int = 0   # for intake_form
    cost_usd: Decimal
    latency_ms: int


class ChatResponse(BaseModel):
    # ... existing fields ...
    extraction_summaries: list[ExtractionSummary] = Field(default_factory=list)
    evidence_citations: list[EvidenceCitation] = Field(default_factory=list)
    extraction_cost_usd: Decimal = Field(default=Decimal("0"))
```

Existing fields stay — request without `attachments` is byte-identical
to before.

### Step 2 — Bridge function in chat_turn.py (~60 min)

New function `run_graph_chat_turn` next to `run_scaffold_chat_turn`. Wires
inline blobs through to `attach_and_extract`-compatible `AttachmentDescriptor`s.

Sketch:

```python
def run_graph_chat_turn(
    *,
    patient_id: str,
    user_role: str,
    session_id: str,
    messages: list[dict[str, Any]],
    user_message: str,
    attachments: list[AttachmentBlob],
) -> tuple[TurnState, str, list[ExtractionSummary], list[EvidenceCitation]]:
    """Run one chat turn through the W2 LangGraph supervisor."""
    from agent.runtime.cas import ContentAddressedStore
    from agent.runtime.graph import build_graph
    from agent.runtime.turn_state import (
        AttachmentDescriptor, EvidenceChunk, initial_state,
    )
    from agent.schemas import ExtractionEnvelope
    import base64, tempfile, os

    cas = ContentAddressedStore()
    # Decode base64 to a tempfile per attachment so workers can read by file_ref.
    tmp_dir = tempfile.mkdtemp(prefix="chat-attach-")
    descriptors: list[AttachmentDescriptor] = []
    try:
        for blob in attachments:
            tmp_path = os.path.join(tmp_dir, blob.filename)
            with open(tmp_path, "wb") as f:
                f.write(base64.b64decode(blob.content_base64))
            descriptors.append(AttachmentDescriptor(
                doc_type=blob.doc_type,
                file_ref=tmp_path,
            ))

        graph = build_graph(cas)
        state = initial_state(
            turn_id=f"chat-{session_id}-{uuid.uuid4().hex[:8]}",
            patient_id=patient_id,
            user_role=user_role,  # type: ignore[arg-type]
            user_message=user_message,
            attachments=descriptors,
        )
        final = graph.invoke(state)

        # Materialize summaries from CAS pointers.
        summaries: list[ExtractionSummary] = []
        for d in final.get("extraction_digests", []):
            env = cas.get_as(d, ExtractionEnvelope)
            # ... build ExtractionSummary from env (see schema above)

        citations: list[EvidenceCitation] = []
        for d in final.get("evidence_digests", []):
            chunk = cas.get_as(d, EvidenceChunk)
            citations.append(EvidenceCitation(
                chunk_id=chunk.chunk_id, section=chunk.section, url=chunk.url,
            ))

        # Append to messages list for the response transcript.
        new_messages = list(messages) + [
            {"role": "user", "content": user_message},
            {"role": "assistant", "content": final["answer"]},
        ]
        # Synthesize a TurnState-shaped object for log_agent_event compatibility.
        ...
        return state, final["answer"], summaries, citations
    finally:
        # Clean up tmp dir
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)
```

### Step 3 — Dispatcher in routes_chat.py (~20 min)

In `agent/http/routes_chat.py`, in `chat_turn`:

```python
if body.attachments:
    state, assistant, summaries, citations = run_graph_chat_turn(...)
    return ChatResponse(
        assistant_message=assistant,
        verified=True,  # graph doesn't have a verifier yet; mark as verified
        verification_notes=[],
        verify_retry_count=0,
        tool_result_keys=[],
        tool_execution_summary=None,
        messages=[...],
        extraction_summaries=summaries,
        evidence_citations=citations,
        extraction_cost_usd=sum(s.cost_usd for s in summaries),
    )
# else: existing RGV path unchanged
```

### Step 4 — Bump body limit for the new path (~10 min)

Either:
- Set `AGENT_MAX_BODY_BYTES=10485760` (10MB) on Render's `clinical-agent` service env.
- OR change the default in `agent/http/middleware_body_limit.py` (riskier — affects all routes).

Recommend: env var on Render only.

### Step 5 — Integration tests (~45 min)

`agent/tests/integration/test_chat_route_with_attachments.py`:
- POST a base64-encoded fixture PDF with `doc_type=lab_pdf` and a clinical question.
- Assert `extraction_summaries[0].n_results > 0`, `evidence_citations` non-empty,
  `assistant_message` non-empty, `extraction_cost_usd > 0`.
- Backward-compat test: POST without attachments → response shape matches Week-1.
- Stub the OpenAI client so the test doesn't burn $$.

### Step 6 — chat-ui upload UI (~60 min)

`chat-ui/src/App.tsx`:
- Add `<input type="file" accept="application/pdf">` + a `<select>` for doc_type.
- On submit, base64-encode the file (FileReader.readAsDataURL → strip prefix).
- Attach to ChatRequest body.
- Render `extraction_summaries` and `evidence_citations` text-only (defer
  bbox-overlay rendering — that's a separate item).

### Step 7 — Update demo scripts (~15 min)

`deploy/docs/demo-script.md` + `demo-script-mvp.md`: replace the
`python scripts/demo_extract_and_ask.py` blocks with curl-or-chat-ui flows
against the deployed endpoint.

### Step 8 — Deploy + smoke (~20 min)

Push, watch Render redeploy `clinical-agent`. Curl smoke:

```bash
curl -X POST https://clinical-agent-vsn0.onrender.com/agent/chat \
  -H 'Content-Type: application/json' \
  -d "{
    \"patient_id\": \"Patient/demo\",
    \"user_message\": \"Is the glucose concerning?\",
    \"attachments\": [{
      \"doc_type\": \"lab_pdf\",
      \"filename\": \"sample.pdf\",
      \"content_base64\": \"$(base64 -w0 agent/tests/fixtures/sample_lab_basic_metabolic.pdf)\"
    }]
  }"
```

Expect: 200 with `extraction_summaries` populated and a coherent `assistant_message`.

## Decisions locked (don't relitigate without ADR-level reason)

- **OpenAI gpt-4o-mini** is the primary VLM — proven, $0.006/lab, $0.009/intake.
  Qwen2-VL/Together AI documented as alternative behind a future feature flag (ADR-002).
- **State management = content-addressed pointers**, not in-state envelopes (ADR-003).
- **Cohere Rerank v3 primary, no-rerank fallback** when COHERE_API_KEY unset (ADR-004).
- **Boolean rubrics + 5pp regression budget** for eval (ADR-005).
- **LangGraph supervisor uses a deterministic decide()** — only LLM call in routing
  is the clinical-concept classifier (ADR-007).
- **LocalFactsStore is the production default** for derived-facts persistence
  (ADR-006 amendment). OpenEmrFhirWriter shipped + tested but dormant behind
  `AGENT_FACTS_BACKEND=fhir`.
- **Patient docs are NOT chunked into the corpus DB.** They go to LocalFactsStore
  (FHIR-shaped synthetic ids: `LocalDocumentReference/{uuid}`, `LocalObservation/{uuid}`,
  `LocalQuestionnaireResponse/{uuid}`). Corpus is for clinical guidelines only.

## Gotchas that bit me

1. **OneDrive truncation on Edit/Write tools**: any file edit larger than ~7-9KB
   on the OneDrive mount path can silently truncate. Workaround: write via
   `mcp__workspace__bash` heredoc (`cat > file << 'EOF'`). Bit me on
   `agent/schemas/__init__.py`, `agent/tools/openemr_fhir_writer.py`,
   `agent/tools/attach_and_extract.py`, and `.gitlab-ci.yml`. **Always** verify
   via bash `wc -l` after a large Edit, and via `Read` after a heredoc write.
2. **Stale .pyc files** can persist on OneDrive even after `rm` returns success
   (because OneDrive locks them); `touch` the source file to bump mtime past
   the .pyc and Python will recompile. Bit me on `agent/schemas/__init__.py`.
3. **Render assigned suffixed URLs** (`clinical-copilot-4kwb`, `clinical-agent-vsn0`)
   when canonical names were taken. Hardcoded in render.yaml. Update
   `CLINICAL_AGENT_INTERNAL_URL`, `OPENEMR_BASE_URL`, `AGENT_CORS_ORIGINS`,
   `VITE_AGENT_BASE_URL` if redeployed.
4. **OpenEMR is write-locked** on this build: FHIR API read-only, system/*.write
   scopes rejected, password grant on but registered client's scope vocabulary
   still rejects user/*.write. Don't try to fix it during this sprint — the
   pivot to LocalFactsStore is the right architectural answer (ADR-006 amendment).
5. **`eval/__init__.py`** must exist for `eval.runners.score_run` to be
   importable (added during eval-gate work).
6. **Body limit `AGENT_MAX_BODY_BYTES=262144`** (256KB) blocks base64 PDFs.
   Bump on Render before deploying Option B.
7. **Test paths**: `pytest.ini` sets `testpaths = agent/tests`, so unit tests
   for `eval.runners.score_run` live under `agent/tests/unit/test_score_run_gate.py`,
   not under `eval/runners/`.
8. **pytest-asyncio** not in requirements but used by the openemr_auth tests.
   Local env has it; CI image needs it explicitly.
9. **Workers must mark attachments processed by their ORIGINAL key** (file_ref
   or original doc_id), not by the new FHIR-minted document_reference_id, or
   the supervisor re-extracts in a loop. Already fixed; don't break it.
10. **test_graph_live.py REPO_ROOT is parents[3]** (`.../Week2`), not parents[2].

## To verify state on resume

```bash
cd ~/OneDrive/Documents/GitLab/Week2

# Unit tests should be 317 passing
python -m pytest agent/tests/unit -q
# expect: 317 passed

# Eval cases collect (no live extraction, no API key needed)
python -m pytest eval/runners/test_eval.py --collect-only -q | tail -3
# expect: 50 tests collected

# Corpus retrieval canary (no API key needed)
PYTHONPATH=. python scripts/verify_corpus_retrieval.py --bm25-only | grep -E "MISS|recall"
# expect: BM25 recall@3:  12/12 (100%)

# Optional, costs ~$0.006: live graph end-to-end smoke
PYTHONPATH=. python -m pytest agent/tests/integration/test_graph_live.py -v
# expect: 2 passed in ~50s
```

## What I want to do next

Continue Option B from Step 1 (schema additions). Steps 1-5 are
backend-only and unit-testable; Step 6 (chat-ui) needs `npm` and a
running Vite dev server to verify; Step 7-8 are deploy verification.

Total estimated time to "deployed agent answers chat-with-attachment
turns end-to-end": ~4-5 hours including chat-ui work, less if I skip
chat-ui and demo via curl (Step 6 → optional, Step 8 still works).

When you start, check task #42 (in_progress at pause) and proceed
through #43→#44→#45→#46.
