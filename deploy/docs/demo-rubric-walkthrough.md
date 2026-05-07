# Demo rubric walkthrough — command-by-command (W2)

> **Purpose.** Lets a grader run the rubric items themselves at the terminal,
> seeing each architectural box checked observably. Pairs with [`demo-script.md`](demo-script.md)
> (which is the recorded narration script) and [`demo-script-mvp.md`](demo-script-mvp.md).
>
> **Total time:** ~6–8 minutes if all commands are run in order, including a
> Render cold-start.

---

## Prereqs (one-time)

```bash
git clone https://labs.gauntletai.com/jaygodfrey/Week2.git
cd Week2
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export OPENAI_API_KEY=sk-...           # required for live extraction + eval
export COHERE_API_KEY=...              # optional; rerank degrades to no-rerank fallback if unset
```

---

## Step 1 — Strict schema rejection (Pydantic)

> **Rubric item:** strict schema rejection of malformed extraction payloads.
> **Where it lives:** `agent/schemas/{lab_pdf, intake_form, citations, common, envelope}.py`.

```bash
PYTHONPATH=. python scripts/demo_schema_reject.py
```

**Expected output (last line):** `SUMMARY: 17/17 validations rejected as expected`.
Each rejected case prints the field that triggered the ValidationError plus a
truncated copy of the malformed payload. Exit code is non-zero if any case
unexpectedly passes — so this script is also CI-friendly.

---

## Step 2 — End-to-end deployed smoke (extraction → persistence → retrieval → rerank → grounded answer)

> **Rubric items hit in one command:**
> upload PDF, extraction, persistence, retrieval (sparse+dense), rerank,
> evidence citations with metadata separation, grounded response.

```bash
bash scripts/smoke_graph_chat.sh
```

**Expected:** HTTP 200. The script pretty-prints four sections; what to look at
in each, mapped to rubric items:

- `ASSISTANT MESSAGE` — grounded reply with inline `[LAB:...]` and
  `[GUIDELINE:...]` citations. **Maps to:** grounded response with citations.
- `EXTRACTION SUMMARIES (1) -- cost $...` — counts and per-attachment cost.
  **Maps to:** PDF ingestion + extraction; cost discipline (ADR-002).
- `EVIDENCE CITATIONS (N)` — each row prints `[chunk_id]  section -- url`,
  i.e. citation metadata separated from chunk text. **Maps to:** evidence
  metadata separation.
- `RETRIEVAL TRACE` — per-stage block:
  - `bm25 (sparse)   : k=20, n=20, top=[...]`
  - `dense           : k=20, n=20, top=[...]`
  - `fused (RRF k=60): n=20, top=[...]`
  - `rerank          : APPLIED model=rerank-english-v3.0 candidates=5 kept=3 scores=[0.92, 0.84, 0.71]`
  - `final top-3 chunks : [...]`
  When `COHERE_API_KEY` is unset the rerank line reads
  `SKIPPED reason=cohere_api_key_unset (graceful no-rerank fallback)` —
  the fused order is still used. **Maps to:** hybrid RAG (sparse + dense)
  with reranking, both observable per-stage.

A captured run from 2026-05-05 is at
[`.planning/eval-artifacts/2026-05-05-option-b-deployed-smoke.md`](../../.planning/eval-artifacts/2026-05-05-option-b-deployed-smoke.md).

---

## Step 3 — Persistence is observable, not implied

> **Rubric item:** OpenEMR/FHIR persistence (per ADR-006 amendment, satisfied by
> `LocalFactsStore` on this OpenEMR build because writes are server-locked).

After running step 2 OR after `pytest agent/tests/integration/test_graph_live.py`,
derived facts have been appended to a JSONL audit trail. Inspect it directly:

```bash
ls -la data/facts/                                 # one dir per patient (e.g. Patient__test-graph-001/)
PATIENT_DIR=$(ls -d data/facts/*/ | head -1)
ls -la "$PATIENT_DIR"                              # turn-<id>.jsonl files
head -1 "$PATIENT_DIR"turn-*.jsonl | python -m json.tool | head -15
```

**Expected:** one JSON row per write, with FHIR-shaped synthetic ids
(`LocalDocumentReference/{uuid8}`, `LocalObservation/{uuid8}`). Sample first row
from a real local run:

```json
{
  "kind": "DocumentReference",
  "patient_id": "Patient/test-graph-001",
  "turn_id": "turn-fd620f07d29b",
  "ts": "2026-05-05T22:22:12+00:00",
  "id": "LocalDocumentReference/95a8afb6",
  "size_bytes": 3173,
  "content_type": "application/pdf",
  "title": "sample_lab_basic_metabolic.pdf"
}
```

Subsequent rows are `Observation` resources (one per lab row) with `derivedFrom`
pointing at the `DocumentReference`. Note: `data/facts/` on the **deployed**
agent is ephemeral (resets per Render deploy); inspect persistence after a
*local* graph run (`pytest agent/tests/integration/test_graph_live.py` or
`scripts/prewarm_demo.py`) for stable evidence.
The dormant `OpenEmrFhirWriter` (43 unit tests, JWT-assertion ready) ships
behind `AGENT_FACTS_BACKEND=fhir` for the day OpenEMR's writes unlock; flip
the env var and the same `FhirClientProtocol` interface routes to OpenEMR.

The pivot rationale + protocol-level evidence is in
[ADR-006 amendment](../../.planning/adr/ADR-006-fhir-write-path.md) (~10h of
discovery: invalid_scope on `system/*.write`, FHIR POST returns 404, OAuth
password grant disabled at server level).

---

## Step 4 — 50-case eval gate (one command)

> **Rubric item:** 50-case eval gate with PR-blocking CI integration.

```bash
bash scripts/run_eval_gate_local.sh
```

**Expected:** banner, pytest run over the 50 cases at `eval/golden/*.json`,
then `score_run.py` reports per-category pass-rate vs baseline. Exit 0 on
pass, 1 on regression beyond 5pp budget per category (ADR-005), 2 if the
results file is missing (e.g., `OPENAI_API_KEY` unset → tests skipped).

The CI version (`.gitlab-ci.yml` `eval-gate` job) runs identically on every
MR; the `poison-canary` job verifies the gate would actually trip on a
deliberately-failing case (meta-protection for the gate itself).

A captured local-run snapshot template:
[`.planning/eval-artifacts/2026-05-07-eval-gate-local-run.md`](../../.planning/eval-artifacts/2026-05-07-eval-gate-local-run.md).

---

## Step 5 — PHI-safe logging

> **Rubric item:** PHI-safe logging with documented policy.

```bash
python -m pytest agent/tests/integration/test_agent_limits_and_observability.py -v
```

**Expected:** the relevant test asserts that the `/agent/metrics` surface and
the structured event taxonomy do not expose patient names, MRNs, DOB, or
clinical values.

Full policy + threat model + redaction-by-architecture rationale:
[`docs/PHI-LOGGING-POLICY.md`](../../docs/PHI-LOGGING-POLICY.md).

---

## Step 6 — Surprise + Ambitious challenge tracks (live)

> **Rubric items:** OIDC dashboard, hybrid migration, framework defense.

In a fresh browser tab:

```
https://clinical-agent-vsn0.onrender.com/dashboard/
```

After signing in via OpenEMR (clinician / Multiple-patients-application
context — see [`migration.md`](../../migration.md) for why), the dashboard
renders R6 patient header (name, DOB+age, sex, MRN, active pill) and R7
clinical cards (Allergies, Problem List, Medications, Prescriptions, Care Team)
backed by live FHIR reads through the BFF at `/dashboard/api/fhir/*`.

Browser never holds an OAuth access token; the BFF (FastAPI, embedded in the
clinical-agent service) holds the confidential `client_secret`. Architecture
+ R5/R10/R12/R14 framework defense in [`migration.md`](../../migration.md).

---

## Quick rubric-to-step index

| Rubric item | Demo step |
|---|---|
| Strict schema rejection | Step 1 |
| Lab PDF / intake form ingestion | Step 2 |
| Hybrid RAG (sparse + dense) | Step 2 (`RETRIEVAL TRACE` block) |
| Reranking (Cohere v3) | Step 2 (`rerank: APPLIED ...` line) |
| Evidence metadata separation | Step 2 (`EVIDENCE CITATIONS` block) |
| Grounded response with citations | Step 2 (`ASSISTANT MESSAGE` block) |
| OpenEMR/FHIR persistence | Step 3 (`data/facts/` JSONL) |
| 50-case eval gate | Step 4 |
| PHI-safe logging | Step 5 |
| Surprise + Ambitious challenges | Step 6 |
