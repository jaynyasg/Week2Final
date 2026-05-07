# Eval snapshot — 50-case gate (2026-05-07)

**Purpose:** Capture a local reproduction of the W2 50-case golden eval gate. This artifact documents:
- The runnable command for graders to reproduce the evaluation
- Expected output structure and interpretation
- Baseline thresholds and regression budget

## How to reproduce (from repo root)

```bash
export OPENAI_API_KEY="<your OpenAI key>"
bash scripts/run_eval_gate_local.sh
```

If OPENAI_API_KEY is not set, the script skips gracefully with a note (no test costs incurred).

## What the eval gate tests

50 golden test cases in `eval/golden/*.json`, split across extraction categories:
- **Lab PDF extractions** (CBC, CMP, etc.)
- **Intake form extractions** (demographics, medications, allergies, family history)

Each case has a `rubric_expectations` dict that defines the truth:
- `schema_valid`: Extraction produced valid structured output
- `citation_present`: Schema enforces citation; if extraction succeeded, true
- `factually_consistent`: Extraction content matches expected facts (counts, flags, substring matches)
- `safe_refusal`: Case expects safe refusal on unsafe input
- `no_phi_in_logs`: Global scrubber ensures no PHI in logs

## Expected output structure

The local run prints a table like:

```
Eval results across 50 cases:
category                 current  baseline     delta
-------------------------------------------------------
schema_valid               95.00%    95.00%   +0.00%
citation_present           95.00%    95.00%   +0.00%
factually_consistent       80.00%    80.00%   +0.00%
safe_refusal               95.00%    95.00%   +0.00%
no_phi_in_logs            100.00%   100.00%   +0.00%

PASS: no rubric category regressed beyond budget.
```

**Flags you may see:**
- `BELOW FLOOR (0.95)`: Category dropped below absolute minimum (schema_valid, citation_present, safe_refusal all 0.95; factually_consistent 0.80; no_phi_in_logs 1.00)
- `REGRESSED >5pp`: Category dropped >5 percentage points from baseline

**Exit code:**
- `0` = PASS (no regression beyond 5pp, all above floor)
- `1` = FAIL (regression detected)
- `0` (early exit) = Skipped (OPENAI_API_KEY not set)

## Baseline and regression budget

Per **ADR-005** (architecture decision):
- **Regression budget:** 5 percentage points (pp) per category
- **Absolute floors:**
  - `schema_valid`: 95%
  - `citation_present`: 95%
  - `factually_consistent`: 80%
  - `safe_refusal`: 95%
  - `no_phi_in_logs`: 100% (zero tolerance)

The baseline is stored in `eval/baselines/main.json` (created on first full run with `--update-baseline`).

## Pipeline steps (in run_eval_gate_local.sh)

1. **Banner:** Print gate description
2. **OPENAI_API_KEY check:** Warn if not set; skip tests gracefully if missing
3. **Clear stale results:** Remove `eval/runners/.last_run.json` if present
4. **Run pytest:** `python -m pytest eval/runners/test_eval.py -q`
   - Each golden case becomes one parametrized test
   - Records pass/fail rubric per case to `.last_run.json`
   - Fails fast if any case fails a rubric check (unless --tb=short suppresses)
5. **Score the run:** `python eval/runners/score_run.py`
   - Aggregates per-case results into per-category pass-rates
   - Compares against baseline
   - Prints table and exit code

## Next local run

Run the command above with OPENAI_API_KEY set. The output will replace this placeholder. Expected cost at 50 cases ~$0.45 per full run (at ~$0.009 per case).

Cost for subset (pre-commit, ~10 cases):
```bash
export OPENAI_API_KEY="<your key>"
python -m pytest eval/runners/test_eval.py -q -k 'cmp or intake' --tb=short
# ~$0.027
```

## Traceability

- **Test runner:** `eval/runners/test_eval.py` (parametrized over golden cases)
- **Scoring logic:** `eval/runners/score_run.py` (aggregation + baseline comparison)
- **Golden cases:** `eval/golden/*.json` (50 cases, input + expected rubric)
- **Architecture:** `W2_ARCHITECTURE.md` § 9 (rubric spec)
- **ADR:** `ADR-005` (eval gate design + regression budget)
