# Changelog

All notable changes to this repository are documented here. The format is inspired by [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- **Option B — LangGraph supervisor wired into deployed `/agent/chat`** (2026-05-05).
  - `ChatRequest.attachments` (max 4 inline-base64 PDFs per turn) +
    `ChatResponse.extraction_summaries` / `evidence_citations` / `extraction_cost_usd`
    fields. Backward-compatible: existing requests without `attachments` are
    byte-identical on the wire.
  - `agent/services/chat_turn.py::run_graph_chat_turn` bridges the HTTP
    layer into `agent/runtime/graph.py` (LangGraph supervisor + 2 workers
    + answerer). `langgraph` is lazy-imported inside the bridge function
    so the module stays loadable on Week-1-only environments.
  - `agent/http/routes_chat.py` dispatcher: requests with attachments
    route to the W2 graph; requests without attachments fall through to
    the Week-1 RGV scaffold.
  - `agent/tests/integration/test_chat_route_with_attachments.py` — 10 new
    integration tests for dispatch, validation, response shape, and
    backward compat.
  - chat-ui file-upload UX (`chat-ui/src/App.tsx`): file picker, doc-type
    selector per attachment, base64 encoding, and post-turn rendering of
    extraction summaries + evidence citations.
- **Pre-commit hook** at `scripts/precommit-syntax-check.sh` to catch
  silent OneDrive-truncation regressions on `.py` files (ast.parse +
  bare-name-tail + annotation-only-at-EOF heuristics). Cross-platform
  Python discovery rejects the Microsoft Store `python.exe` stub.
- **Demo runner** at `scripts/smoke_graph_chat.sh` — hits the deployed
  `/agent/chat` with a base64-encoded fixture; pretty-prints
  `assistant_message` + `extraction_summaries` + `evidence_citations`.
- **Eval artifact** snapshot at
  `.planning/eval-artifacts/2026-05-05-option-b-deployed-smoke.md`
  documenting the first green deployed smoke (HTTP 200, $0.0058 cost,
  42.7 s latency).
- **chat-ui test plan** at `deploy/docs/chat-ui-upload-test-plan.md` —
  8 manual test cases covering happy path, multi-attachment, limits,
  rollback on error, and backward compat.

### Changed

- `deploy/requirements-agent.txt` — added `langgraph`, `pypdfium2`,
  `pillow`, `rank-bm25`, `cohere`. The `pillow` line is non-obvious:
  `pypdfium2.bitmap.to_pil()` lazily imports `PIL.Image` without
  declaring it as a dependency.
- `Dockerfile.agent` — copies `eval/corpus/` into the deployed image
  so the BM25 retriever has chunks at runtime (the path resolves via
  `Path(__file__).parents[2] / "eval" / "corpus"`).
- `deploy/docs/demo-script.md` and `deploy/docs/demo-script-mvp.md` —
  Flow 2 / Flow 3 narration blocks now invoke
  `bash scripts/smoke_graph_chat.sh` against the deployed agent
  (instead of the local `python scripts/demo_extract_and_ask.py`).
  Honest framing: "this is the deployed agent answering, not local code."

- Synthetic **Synthea-style** patient CSV fixtures under `fixtures/sample-patients/` with README and optional FK validation (`scripts/validate_sample_patient_fixtures.py`, PowerShell wrapper, `make validate-fixtures`).
- **GitHub Actions** manual workflow [`.github/workflows/validate-sample-fixtures.yml`](.github/workflows/validate-sample-fixtures.yml) for full fixture scans on demand.
- **GitLab CI** manual job `validate-sample-fixtures` (stdlib-only script, no extra pip install).
- **pytest** header checks for key fixture CSVs (`agent/tests/unit/test_sample_patient_fixtures_headers.py`).
- **`SECURITY.md`** for responsible vulnerability reporting.
- **`.editorconfig`** for consistent encoding and indentation across common file types.
- **`PROJECT-SHOWCASE.md`** living narrative (architecture, users, eval, cost, observability, interview Q&A, tool stack).
- **Pre-commit** local hook to run quick fixture validation (alongside Ruff).
- **Unit tests** for fixture headers and quick validation subprocess.

### Documentation

- Expanded **`USERS.md`** Part 1 (Stage 4 user, workflow, use cases, “why conversational agent”).
- **`USER.md`** as a short alias to `USERS.md` Part 1.
- **`AI-COST-ANALYSIS.md`**, **`.planning/observability-gap-analysis.md`**, eval snapshot under `.planning/eval-artifacts/`.
- **`CONTRIBUTING`** notes on synthetic data and Makefile targets.

### Changed

- README troubleshooting, submission links, pytest count snapshots (re-run `pytest` to refresh numbers).
