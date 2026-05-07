#!/usr/bin/env bash
set -euo pipefail

# W2 50-case eval gate — local reproduction.
# Runs pytest on golden cases, scores against baseline, reports pass/fail.
# Requires OPENAI_API_KEY set for actual evaluation (skips gracefully if not).

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

RESULTS_FILE="eval/runners/.last_run.json"
BASELINE_FILE="eval/baselines/main.json"

echo "================================================================================"
echo "W2 50-case eval gate — local reproduction"
echo "================================================================================"
echo ""

# Check for OPENAI_API_KEY
if [[ -z "${OPENAI_API_KEY:-}" ]]; then
  echo "WARNING: OPENAI_API_KEY not set."
  echo "  Eval tests will be skipped. Set OPENAI_API_KEY to run the actual 50-case suite."
  echo ""
fi

# Remove stale results
if [[ -f "$RESULTS_FILE" ]]; then
  rm "$RESULTS_FILE"
fi

# Run pytest, capture exit code
echo "Running pytest eval/runners/test_eval.py -q ..."
PYTEST_EXIT=0
if python -m pytest eval/runners/test_eval.py -q 2>&1 || PYTEST_EXIT=$?; then
  :
fi

echo ""

# If OPENAI_API_KEY was not set, pytest exits with 5 (no tests collected).
# If tests were skipped due to missing key, .last_run.json won't exist.
# In that case, report and exit gracefully.
if [[ ! -f "$RESULTS_FILE" ]]; then
  if [[ -z "${OPENAI_API_KEY:-}" ]]; then
    echo "Skipped: OPENAI_API_KEY not set, no eval cases run."
    echo "To run the eval gate: export OPENAI_API_KEY=<your_key> && $0"
    exit 0
  else
    echo "ERROR: No results file created. pytest may have failed."
    exit 1
  fi
fi

# score_run.py expects .last_run.json to exist. If it does, run scoring.
echo "Running eval/runners/score_run.py ..."
SCORE_EXIT=0
python eval/runners/score_run.py || SCORE_EXIT=$?

echo ""
echo "================================================================================"
echo "Eval gate complete."
echo "================================================================================"

exit "$SCORE_EXIT"
