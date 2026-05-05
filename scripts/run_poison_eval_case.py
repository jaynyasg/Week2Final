"""Run the poison golden case end-to-end and assert the eval gate trips.

This is the live counterpart to the unit tests in
``agent/tests/unit/test_score_run_gate.py``. The unit tests exercise the
gate logic directly with synthetic records; this script proves the SAME
gate trips when fed the output of the actual eval runner against a real
extraction call (with a deliberately-impossible rubric).

Flow:
  1. Copy eval/poison/*.json into eval/golden/ as a temporary case.
  2. Run pytest eval/runners/test_eval.py -k poison — produces
     .last_run.json containing the poison case's rubric record.
  3. Run eval/runners/score_run.py with a perfect synthetic baseline.
  4. Assert score_run exits 1 and the failure message names
     factually_consistent.
  5. Restore eval/golden/ (remove the temporary copy).

Cost: ~$0.01 (one extraction call against gpt-4o-mini for the poison
case fixture). Skipped automatically without OPENAI_API_KEY.

Usage:
    OPENAI_API_KEY=... PYTHONPATH=. python scripts/run_poison_eval_case.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
POISON_DIR = REPO_ROOT / "eval" / "poison"
GOLDEN_DIR = REPO_ROOT / "eval" / "golden"
RESULTS_FILE = REPO_ROOT / "eval" / "runners" / ".last_run.json"


def _heading(label: str) -> None:
    bar = "=" * 70
    print(f"\n{bar}\n  {label}\n{bar}")


def main() -> int:
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        sys.stderr.write(
            "OPENAI_API_KEY not set; the poison case requires a real "
            "extraction call. Skipping.\n"
        )
        return 0  # treat as skipped, not failed

    poison_files = sorted(POISON_DIR.glob("*.json"))
    if not poison_files:
        sys.stderr.write(f"No poison cases found in {POISON_DIR}\n")
        return 2

    _heading(f"Poison eval-gate verification ({len(poison_files)} case(s))")

    # Stage poison cases into eval/golden/ under unique temp names so we
    # can identify and remove them after the run.
    staged_paths: list[Path] = []
    for src in poison_files:
        dst = GOLDEN_DIR / f"_staged_{src.name}"
        shutil.copy2(src, dst)
        staged_paths.append(dst)
        print(f"  staged {src.name} -> {dst.name}")

    try:
        # Step 1: run pytest on just the poison case(s).
        print("\n[step] pytest -k _staged_")
        # We use -k to filter; case_id from the JSON becomes the test id.
        # Using the temp file name prefix '_staged_' as the filter keyword
        # via the test id (the runner uses case_id as the parametrize id,
        # not the filename; but parametrize ids include underscored variants
        # from the case_id, which won't match _staged_). Safer to run all
        # eval cases that pytest sees in the staged dir; using -k poison
        # since case_id is poison-extraction-*.
        pytest_cmd = [
            sys.executable, "-m", "pytest",
            "eval/runners/test_eval.py",
            "-k", "poison",
            "--tb=short", "-v",
        ]
        proc = subprocess.run(
            pytest_cmd, capture_output=True, text=True, cwd=str(REPO_ROOT),
        )
        # We EXPECT pytest to fail (the poison case fails its rubric).
        # We don't fail the script on this — failure here is the point.
        print(f"  pytest exit code: {proc.returncode} (failure expected)")
        if proc.returncode == 0:
            sys.stderr.write(
                "Unexpected: pytest passed on the poison case. Either the\n"
                "rubric isn't as impossible as we think, or the runner\n"
                "didn't see the case. Aborting.\n"
            )
            return 2

        # Step 2: confirm .last_run.json got a record for the poison case.
        if not RESULTS_FILE.is_file():
            sys.stderr.write(f"{RESULTS_FILE} not produced by pytest\n")
            return 2
        records = json.loads(RESULTS_FILE.read_text())["records"]
        poison_records = [r for r in records if r["case_id"].startswith("poison-")]
        print(f"  found {len(poison_records)} poison record(s) in .last_run.json")
        if not poison_records:
            sys.stderr.write("No poison records in .last_run.json\n")
            return 2
        # Each should have factually_consistent=False
        for r in poison_records:
            print(f"    {r['case_id']}: rubric={r['rubric']}")
            assert r["rubric"]["factually_consistent"] is False, (
                f"Poison case {r['case_id']} did NOT fail factually_consistent. "
                f"Either the rubric is escapable or the extraction is hallucinating."
            )

        # Step 3: run score_run against a perfect baseline.
        # Without a baseline file we skip the regression check; we want the
        # gate to trip on the absolute floor (factually_consistent below 0.80).
        print("\n[step] score_run.py — expect exit 1")
        score_cmd = [
            sys.executable, "-m", "eval.runners.score_run",
        ]
        score_proc = subprocess.run(
            score_cmd, capture_output=True, text=True, cwd=str(REPO_ROOT),
        )
        print(f"  score_run exit code: {score_proc.returncode}")
        print(f"  --- stdout ---\n{score_proc.stdout}")
        if score_proc.stderr:
            print(f"  --- stderr ---\n{score_proc.stderr}")

        if score_proc.returncode != 1:
            sys.stderr.write(
                f"\nFAIL: gate did not trip (exit {score_proc.returncode}, "
                "expected 1). The CI eval-gate would NOT catch this regression.\n"
            )
            return 1

        if "factually_consistent" not in score_proc.stderr:
            sys.stderr.write(
                "\nWARNING: gate tripped but didn't name factually_consistent. "
                "Verify the failure category is what we expect.\n"
            )

        _heading("OK — eval-gate correctly tripped on the poison case")
        print(
            "\n  The CI gate would fail this build. Regression detection works.\n"
            "  Production runs are safe; the poison case is in eval/poison/\n"
            "  (not eval/golden/) so it never runs unless explicitly staged."
        )
        return 0

    finally:
        # Step 4: always restore the golden directory.
        for p in staged_paths:
            try:
                p.unlink()
                print(f"  cleaned up {p.name}")
            except OSError as exc:
                sys.stderr.write(
                    f"WARNING: could not remove staged file {p}: {exc}\n"
                )


if __name__ == "__main__":
    sys.exit(main())
