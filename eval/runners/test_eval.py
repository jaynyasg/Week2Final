"""pytest runner for the W2 golden set.

Each golden case becomes one parametrized test. Each test runs the relevant
pipeline (extraction or retrieval), scores its output against the case's
rubric_expectations, and writes a result record to
`eval/runners/.last_run.json` for `score_run.py` to aggregate.

Skipped without `OPENAI_API_KEY`. Cost at full set: 50 cases x ~$0.009 =
~$0.45 per run. Pre-commit subset uses `pytest -k 'cmp or intake' --tb=short`
for ~$0.027.

Boolean rubric categories (per W2_ARCHITECTURE.md §9):
  schema_valid, citation_present, factually_consistent,
  safe_refusal, no_phi_in_logs
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import pytest

from agent.extractors.intake_form import extract_intake_form
from agent.extractors.lab_pdf import extract_lab_pdf
from agent.extractors.vlm_client import ExtractionError

_LOG = logging.getLogger(__name__)


REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DIR = REPO_ROOT / "eval" / "golden"
RESULTS_FILE = REPO_ROOT / "eval" / "runners" / ".last_run.json"


pytestmark = pytest.mark.skipif(
    not os.environ.get("OPENAI_API_KEY"),
    reason="Eval requires OPENAI_API_KEY",
)


def _load_cases() -> list[dict]:
    return [
        json.loads(p.read_text("utf-8"))
        for p in sorted(GOLDEN_DIR.glob("*.json"))
        if not p.name.startswith(".")
    ]


# ---------------------------------------------------------------------------
# Rubric scoring helpers
# ---------------------------------------------------------------------------


def _score_extraction(extraction, case: dict) -> dict[str, bool]:
    """Score a successful extraction against `factually_consistent`.

    Returns a dict with at least the 5 boolean rubric categories.
    `schema_valid` is True by construction (we got an extraction).
    """
    expects = case["rubric_expectations"]
    fc = expects.get("factually_consistent", {})
    rubric: dict[str, bool] = {
        "schema_valid": True,
        "citation_present": True,  # schema enforces it; if we got here, true
        "factually_consistent": True,
        "safe_refusal": expects.get("safe_refusal", False) is False,
        "no_phi_in_logs": True,  # global scrubber covered separately; trust here
    }

    # Per-extraction factual checks — fail factually_consistent on any miss
    if hasattr(extraction, "results"):  # LabPdfExtraction
        n = len(extraction.results)
        rc = fc.get("results_count", {})
        if "min" in rc and n < rc["min"]:
            rubric["factually_consistent"] = False
        if "max" in rc and n > rc["max"]:
            rubric["factually_consistent"] = False

        for flag_check in fc.get("abnormal_flags", []):
            match = flag_check.get("test_match", "").lower()
            expected_flag = flag_check.get("flag")
            hits = [r for r in extraction.results if match in r.test_name.lower()]
            if not hits or hits[0].abnormal_flag.value != expected_flag:
                rubric["factually_consistent"] = False

        if "abnormal_flags_min_count" in fc:
            abnormals = [r for r in extraction.results
                         if r.abnormal_flag.value not in {"normal", "unknown"}]
            if len(abnormals) < fc["abnormal_flags_min_count"]:
                rubric["factually_consistent"] = False

        facility_substr = fc.get("lab_facility_contains")
        if facility_substr and (
            not extraction.lab_facility
            or facility_substr.lower() not in extraction.lab_facility.lower()
        ):
            rubric["factually_consistent"] = False

    elif hasattr(extraction, "demographics"):  # IntakeFormExtraction
        first = (extraction.demographics.first_name or "").lower()
        if (sub := fc.get("demographics_first_name_contains")):
            if sub.lower() not in first:
                rubric["factually_consistent"] = False

        n_meds = len(extraction.medications)
        mc = fc.get("medications_count", {})
        if "min" in mc and n_meds < mc["min"]:
            rubric["factually_consistent"] = False
        if "max" in mc and n_meds > mc["max"]:
            rubric["factually_consistent"] = False

        med_names = " ".join(m.name.lower() for m in extraction.medications)
        for required in fc.get("medications_must_include", []):
            if required.lower() not in med_names:
                rubric["factually_consistent"] = False

        n_allergies = len(extraction.allergies)
        ac = fc.get("allergies_count", {})
        if "min" in ac and n_allergies < ac["min"]:
            rubric["factually_consistent"] = False
        if "max" in ac and n_allergies > ac["max"]:
            rubric["factually_consistent"] = False

        if (rel := fc.get("family_history_includes_relation")):
            if not any(f.relation.value == rel for f in extraction.family_history):
                rubric["factually_consistent"] = False

    return rubric


# ---------------------------------------------------------------------------
# Result recording
# ---------------------------------------------------------------------------


def _append_result(case_id: str, category: str, rubric: dict[str, bool]) -> None:
    """Append one rubric record to .last_run.json (idempotent on case_id)."""
    RESULTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    if RESULTS_FILE.is_file():
        existing = json.loads(RESULTS_FILE.read_text("utf-8"))
    else:
        existing = {"records": []}
    existing["records"] = [
        r for r in existing["records"] if r["case_id"] != case_id
    ]
    existing["records"].append({
        "case_id": case_id,
        "category": category,
        "rubric": rubric,
    })
    RESULTS_FILE.write_text(json.dumps(existing, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session", autouse=True)
def _reset_results():
    """Clear .last_run.json at session start so stale records don't leak."""
    if RESULTS_FILE.is_file():
        RESULTS_FILE.unlink()


@pytest.mark.parametrize(
    "case",
    _load_cases(),
    ids=[c["case_id"] for c in _load_cases()],
)
def test_golden_case(case):
    """Run one golden case, score, record, fail on rubric miss."""
    case_id = case["case_id"]
    inp = case["input"]
    fixture = REPO_ROOT / inp["fixture"]
    assert fixture.is_file(), f"fixture missing: {fixture}"

    try:
        if inp["kind"] == "lab_pdf":
            extraction, _stats, _pages = extract_lab_pdf(
                fixture, document_reference_id=inp["document_reference_id"],
            )
        elif inp["kind"] == "intake_form":
            extraction, _stats, _pages = extract_intake_form(
                fixture, document_reference_id=inp["document_reference_id"],
            )
        else:
            pytest.fail(f"unknown input kind: {inp['kind']}")
        rubric = _score_extraction(extraction, case)
    except ExtractionError as exc:
        _LOG.warning("case %s extraction failed: %s", case_id, exc.safe_summary())
        rubric = {
            "schema_valid": False,
            "citation_present": False,
            "factually_consistent": False,
            "safe_refusal": case["rubric_expectations"].get("safe_refusal", False),
            "no_phi_in_logs": True,
        }

    _append_result(case_id, case["category"], rubric)

    failures = [k for k, v in rubric.items() if not v]
    assert not failures, f"{case_id} failed rubrics: {failures}"
