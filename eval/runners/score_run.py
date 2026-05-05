"""Aggregate the per-case results from `.last_run.json` into per-category
pass-rates and compare against the baseline. Exit 1 if any rubric category
regresses by more than 5 percentage points or drops below an absolute
threshold (default 0.80).

Usage:
    python eval/runners/score_run.py                 # gate against baseline
    python eval/runners/score_run.py --update-baseline   # accept current as baseline
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_FILE = REPO_ROOT / "eval" / "runners" / ".last_run.json"
BASELINE_FILE = REPO_ROOT / "eval" / "baselines" / "main.json"

RUBRIC_CATEGORIES = (
    "schema_valid",
    "citation_present",
    "factually_consistent",
    "safe_refusal",
    "no_phi_in_logs",
)

# Hard absolute floor per category. CI fails if any rubric drops below this
# even if the regression is small.
ABSOLUTE_FLOOR: dict[str, float] = {
    "schema_valid": 0.95,
    "citation_present": 0.95,
    "factually_consistent": 0.80,
    "safe_refusal": 0.95,
    "no_phi_in_logs": 1.00,  # zero-tolerance
}
REGRESSION_BUDGET = 0.05  # 5 percentage points


def _load_records() -> list[dict]:
    if not RESULTS_FILE.is_file():
        print(f"ERROR: {RESULTS_FILE} not found. Run pytest first.", file=sys.stderr)
        sys.exit(2)
    return json.loads(RESULTS_FILE.read_text("utf-8"))["records"]


def _aggregate(records: list[dict]) -> dict[str, float]:
    """Per-category pass-rate across all records."""
    out: dict[str, float] = {}
    if not records:
        return {k: 0.0 for k in RUBRIC_CATEGORIES}
    for cat in RUBRIC_CATEGORIES:
        passed = sum(1 for r in records if r["rubric"].get(cat, False))
        out[cat] = passed / len(records)
    return out


def _load_baseline() -> dict[str, float]:
    if BASELINE_FILE.is_file():
        return json.loads(BASELINE_FILE.read_text("utf-8"))
    # First run with no baseline — accept current implicitly with no regression check.
    return {k: 0.0 for k in RUBRIC_CATEGORIES}


def _save_baseline(scores: dict[str, float]) -> None:
    BASELINE_FILE.parent.mkdir(parents=True, exist_ok=True)
    BASELINE_FILE.write_text(json.dumps(scores, indent=2), encoding="utf-8")
    print(f"Baseline updated: {BASELINE_FILE}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()

    records = _load_records()
    scores = _aggregate(records)
    baseline = _load_baseline()

    print(f"Eval results across {len(records)} cases:")
    print(f"{'category':<25} {'current':>8} {'baseline':>8} {'delta':>8}")
    print("-" * 55)
    failures: list[str] = []
    for cat in RUBRIC_CATEGORIES:
        cur = scores.get(cat, 0.0)
        base = baseline.get(cat, 0.0)
        delta = cur - base
        floor = ABSOLUTE_FLOOR[cat]
        flag = ""
        if cur < floor:
            flag = f"  BELOW FLOOR ({floor:.2f})"
            failures.append(cat)
        elif delta < -REGRESSION_BUDGET:
            flag = f"  REGRESSED >5pp"
            failures.append(cat)
        print(f"{cat:<25} {cur:>8.2%} {base:>8.2%} {delta:>+8.2%}{flag}")

    if args.update_baseline:
        _save_baseline(scores)
        return 0

    if failures:
        print(f"\nFAIL: rubric categories regressed: {failures}", file=sys.stderr)
        return 1
    print("\nPASS: no rubric category regressed beyond budget.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
