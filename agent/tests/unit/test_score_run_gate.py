"""Unit tests for the eval-gate scorer (eval/runners/score_run.py).

These tests verify the regression budget actually catches regressions —
i.e., that the CI gate would fail when scores drop below floors or when
they regress more than the 5pp budget vs. baseline. Per the W2 priority
list, this is the "verify CI eval-gate trips on a deliberate poison
case" deliverable.

We test the pure aggregation/evaluation functions, not the CLI, so the
tests are deterministic and don't require an OPENAI_API_KEY or live eval.
A separate poison-case driver (scripts/run_poison_eval_case.py) covers
the end-to-end flow.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from eval.runners.score_run import (
    ABSOLUTE_FLOOR,
    REGRESSION_BUDGET,
    RUBRIC_CATEGORIES,
    aggregate,
    evaluate,
)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _record(case_id: str, **rubric_overrides) -> dict:
    """Build one .last_run.json-shaped record with all rubrics True except overrides."""
    rubric = {k: True for k in RUBRIC_CATEGORIES}
    rubric.update(rubric_overrides)
    return {
        "case_id": case_id,
        "category": "extraction-clean-lab",
        "rubric": rubric,
    }


# --------------------------------------------------------------------------- #
# aggregate()
# --------------------------------------------------------------------------- #


class TestAggregate:
    def test_empty_returns_zeros(self):
        scores = aggregate([])
        for cat in RUBRIC_CATEGORIES:
            assert scores[cat] == 0.0

    def test_all_pass_returns_ones(self):
        records = [_record(f"c{i}") for i in range(5)]
        scores = aggregate(records)
        for cat in RUBRIC_CATEGORIES:
            assert scores[cat] == 1.0

    def test_partial_pass_returns_fractions(self):
        # 3 of 4 cases pass factually_consistent; rest are perfect
        records = [
            _record("c0"),
            _record("c1"),
            _record("c2"),
            _record("c3", factually_consistent=False),
        ]
        scores = aggregate(records)
        assert scores["factually_consistent"] == 0.75
        assert scores["schema_valid"] == 1.0

    def test_missing_rubric_key_treated_as_false(self):
        # Defensive: if a record's rubric is missing a key, count it as a fail
        records = [
            {"case_id": "c0", "category": "extraction-clean-lab",
             "rubric": {"schema_valid": True}},  # other categories absent
        ]
        scores = aggregate(records)
        assert scores["schema_valid"] == 1.0
        assert scores["factually_consistent"] == 0.0


# --------------------------------------------------------------------------- #
# evaluate() — core gate logic
# --------------------------------------------------------------------------- #


class TestEvaluatePass:
    def test_all_above_floor_no_regression_passes(self):
        scores = {k: 1.0 for k in RUBRIC_CATEGORIES}
        baseline = {k: 1.0 for k in RUBRIC_CATEGORIES}
        failures, details = evaluate(scores, baseline)
        assert failures == []
        assert all(d["flag"] == "" for d in details)

    def test_small_regression_within_budget_passes(self):
        # 4pp regression < 5pp budget — passes
        scores = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                  "factually_consistent": 0.96}
        baseline = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                    "factually_consistent": 1.00}
        failures, _ = evaluate(scores, baseline)
        assert failures == []

    def test_at_floor_exactly_passes(self):
        # factually_consistent floor = 0.80, current = 0.80 (NOT below)
        scores = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                  "factually_consistent": 0.80}
        baseline = {k: 0.0 for k in RUBRIC_CATEGORIES}  # no regression
        failures, details = evaluate(scores, baseline)
        assert "factually_consistent" not in failures
        fc_detail = next(d for d in details if d["category"] == "factually_consistent")
        assert fc_detail["flag"] == ""


class TestEvaluateBelowFloor:
    def test_factually_consistent_below_floor_fails(self):
        # 0.79 is below the 0.80 floor — fail regardless of baseline
        scores = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                  "factually_consistent": 0.79}
        baseline = {k: 0.0 for k in RUBRIC_CATEGORIES}  # no regression
        failures, details = evaluate(scores, baseline)
        assert failures == ["factually_consistent"]
        fc_detail = next(d for d in details if d["category"] == "factually_consistent")
        assert fc_detail["flag"] == "below_floor"
        assert fc_detail["current"] == 0.79
        assert fc_detail["floor"] == 0.80

    def test_no_phi_in_logs_zero_tolerance(self):
        # Floor is 1.00 — even one PHI leak fails
        scores = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                  "no_phi_in_logs": 0.99}
        baseline = {k: 1.0 for k in RUBRIC_CATEGORIES}
        failures, _ = evaluate(scores, baseline)
        assert "no_phi_in_logs" in failures

    def test_multiple_below_floor_all_reported(self):
        scores = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                  "factually_consistent": 0.50,
                  "schema_valid": 0.90}  # below 0.95 floor
        baseline = {k: 0.0 for k in RUBRIC_CATEGORIES}
        failures, _ = evaluate(scores, baseline)
        assert set(failures) == {"factually_consistent", "schema_valid"}


class TestEvaluateRegression:
    def test_regression_exceeding_budget_fails(self):
        # 8pp regression > 5pp budget — fail. Above floor so this is a pure
        # regression test.
        scores = {k: 0.92 for k in RUBRIC_CATEGORIES}
        baseline = {k: 1.00 for k in RUBRIC_CATEGORIES}
        # but schema_valid floor is 0.95; 0.92 is below floor too.
        # Use just factually_consistent (floor 0.80) with both passing floor:
        scores = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                  "factually_consistent": 0.92}
        baseline = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                    "factually_consistent": 1.00}
        failures, details = evaluate(scores, baseline)
        assert failures == ["factually_consistent"]
        fc_detail = next(d for d in details if d["category"] == "factually_consistent")
        assert fc_detail["flag"] == "regressed"
        assert fc_detail["delta"] == pytest.approx(-0.08)

    def test_regression_within_budget_passes(self):
        scores = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                  "factually_consistent": 0.96}
        baseline = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                    "factually_consistent": 1.00}
        failures, _ = evaluate(scores, baseline)
        assert failures == []

    def test_regression_exactly_at_budget_passes(self):
        # delta = -0.05, exactly at budget; spec says "more than" so pass
        scores = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                  "factually_consistent": 0.95}
        baseline = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                    "factually_consistent": 1.00}
        failures, _ = evaluate(scores, baseline)
        assert failures == []


class TestEvaluateInteraction:
    def test_below_floor_takes_priority_over_regression_label(self):
        """If a category is BOTH below floor and regressed, label it below_floor."""
        scores = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                  "factually_consistent": 0.50}
        baseline = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                    "factually_consistent": 1.00}
        _, details = evaluate(scores, baseline)
        fc_detail = next(d for d in details if d["category"] == "factually_consistent")
        assert fc_detail["flag"] == "below_floor"  # not "regressed"

    def test_custom_floors_override_default(self):
        # Loosen the factually_consistent floor to 0.5 — 0.6 should now pass
        scores = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                  "factually_consistent": 0.6}
        baseline = {k: 0.0 for k in RUBRIC_CATEGORIES}
        loose_floors = {**ABSOLUTE_FLOOR, "factually_consistent": 0.5}
        failures, _ = evaluate(scores, baseline, floors=loose_floors)
        assert failures == []

    def test_custom_regression_budget(self):
        # Tighter budget (1pp) catches a 3pp regression
        scores = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                  "factually_consistent": 0.97}
        baseline = {**{k: 1.0 for k in RUBRIC_CATEGORIES},
                    "factually_consistent": 1.00}
        failures, _ = evaluate(scores, baseline, regression_budget=0.01)
        assert failures == ["factually_consistent"]


# --------------------------------------------------------------------------- #
# CLI-level smoke: poison records cause non-zero exit
# --------------------------------------------------------------------------- #


class TestCliPoison:
    """End-to-end: synthetic .last_run.json + baseline → score_run.py CLI exit code."""

    REPO_ROOT = Path(__file__).resolve().parents[3]

    def _run_score(self, results_path: Path, baseline_path: Path) -> tuple[int, str, str]:
        cmd = [
            sys.executable, "-m", "eval.runners.score_run",
            "--results-file", str(results_path),
            "--baseline-file", str(baseline_path),
        ]
        result = subprocess.run(
            cmd, capture_output=True, text=True, cwd=str(self.REPO_ROOT),
        )
        return result.returncode, result.stdout, result.stderr

    def _write_results(self, path: Path, records: list[dict]) -> None:
        path.write_text(json.dumps({"records": records}), encoding="utf-8")

    def _write_baseline(self, path: Path, scores: dict) -> None:
        path.write_text(json.dumps(scores), encoding="utf-8")

    def test_poison_record_below_floor_returns_exit_1(self, tmp_path):
        results = tmp_path / "last_run.json"
        baseline = tmp_path / "baseline.json"
        # 3 of 10 cases fail factually_consistent → 0.70 which is below 0.80 floor
        records = [_record(f"c{i}") for i in range(7)] + [
            _record(f"c{i}", factually_consistent=False) for i in range(7, 10)
        ]
        self._write_results(results, records)
        self._write_baseline(baseline, {k: 1.0 for k in RUBRIC_CATEGORIES})

        rc, stdout, stderr = self._run_score(results, baseline)
        assert rc == 1, (
            f"Expected gate failure, got exit {rc}\nstdout:\n{stdout}\n"
            f"stderr:\n{stderr}"
        )
        assert "FAIL" in stderr
        assert "factually_consistent" in stderr

    def test_clean_records_return_exit_0(self, tmp_path):
        results = tmp_path / "last_run.json"
        baseline = tmp_path / "baseline.json"
        records = [_record(f"c{i}") for i in range(10)]
        self._write_results(results, records)
        self._write_baseline(baseline, {k: 1.0 for k in RUBRIC_CATEGORIES})

        rc, stdout, _ = self._run_score(results, baseline)
        assert rc == 0
        assert "PASS" in stdout

    def test_phi_leak_zero_tolerance_returns_exit_1(self, tmp_path):
        """no_phi_in_logs floor is 1.00 — a single failure trips the gate."""
        results = tmp_path / "last_run.json"
        baseline = tmp_path / "baseline.json"
        records = [_record(f"c{i}") for i in range(99)] + [
            _record("c99", no_phi_in_logs=False),
        ]
        self._write_results(results, records)
        self._write_baseline(baseline, {k: 1.0 for k in RUBRIC_CATEGORIES})

        rc, _, stderr = self._run_score(results, baseline)
        assert rc == 1
        assert "no_phi_in_logs" in stderr
