"""Demonstration of Pydantic strict schema rejection.

This script constructs malformed extraction payloads and validates them against
the LabResult, LabPdfExtraction, and intake form schemas to prove that strict
validation catches and rejects invalid data.

Run with: py -3 -m pytest scripts/demo_schema_reject.py
or: cd /path/to/Week2 && PYTHONPATH=. python3 scripts/demo_schema_reject.py

Exit code 0 means all validations rejected as expected.
Exit code 1 means at least one malformed payload unexpectedly passed.
"""

import sys
from datetime import date
from decimal import Decimal
from pydantic import ValidationError

from agent.schemas.lab_pdf import LabResult, LabPdfExtraction, AbnormalFlag
from agent.schemas.intake_form import (
    IntakeFormExtraction,
    Demographics,
    ChiefConcern,
    Medication,
    Allergy,
    Sex,
)
from agent.schemas.citations import SourceCitation, SourceType, BoundingBox


def test_case(case_num, label, payload, model_class, expect_field=None):
    """
    Attempt to validate a payload. Print the result.
    Return True if validation failed as expected, False if it unexpectedly passed.
    """
    try:
        model_class(**payload)
        print(f"  FAIL  Case {case_num}: {label}")
        print(f"         Payload: {str(payload)[:100]}...")
        print(f"         Status: UNEXPECTEDLY PASSED (should have rejected)")
        return False
    except ValidationError as e:
        print(f"  PASS  Case {case_num}: {label}")
        # Show error details
        errors = e.errors()
        error_fields = [err.get("loc", [])[-1] if err.get("loc") else "?" for err in errors]
        print(f"         Rejected fields: {error_fields}")
        if errors:
            print(f"         First error: {errors[0]['msg'][:80]}")
        return True
    except Exception as e:
        print(f"  ERROR Case {case_num}: {label}")
        print(f"         Unexpected exception: {type(e).__name__}: {e}")
        return False


def main():
    """Run validation tests on malformed payloads."""
    print("=" * 80)
    print("PYDANTIC STRICT SCHEMA REJECTION DEMONSTRATION")
    print("=" * 80)
    print()

    cases_passed = 0
    cases_total = 0

    # Helper: valid citation for lab tests
    def valid_lab_citation():
        return SourceCitation(
            source_type=SourceType.LAB_PDF,
            source_id="doc-123",
            page_or_section="page 1",
            field_or_chunk_id="results[0]",
            quote_or_value="92",
            bbox=BoundingBox(page=1, x0=0.1, y0=0.2, x1=0.9, y1=0.3),
        )

    # Helper: valid intake citation
    def valid_intake_citation():
        return SourceCitation(
            source_type=SourceType.INTAKE_FORM,
            source_id="doc-456",
            page_or_section="page 1",
            field_or_chunk_id="demographics",
            quote_or_value="John Doe",
            bbox=BoundingBox(page=1, x0=0.0, y0=0.0, x1=0.5, y1=0.2),
        )

    print("TEST SUITE 1: LabResult schema")
    print("-" * 80)

    # Test 1.1: Missing required field (test_name)
    cases_total += 1
    payload = {
        "value_numeric": Decimal("92"),
        "unit": "mg/dL",
        "collection_date": date(2024, 1, 15),
        "abnormal_flag": AbnormalFlag.NORMAL,
        "citation": valid_lab_citation(),
    }
    if test_case(1, "Missing required field 'test_name'", payload, LabResult):
        cases_passed += 1
    print()

    # Test 1.2: Missing required field (collection_date)
    cases_total += 1
    payload = {
        "test_name": "Glucose",
        "value_numeric": Decimal("92"),
        "unit": "mg/dL",
        "abnormal_flag": AbnormalFlag.NORMAL,
        "citation": valid_lab_citation(),
    }
    if test_case(2, "Missing required field 'collection_date'", payload, LabResult):
        cases_passed += 1
    print()

    # Test 1.3: Extra unexpected field (extra="forbid")
    cases_total += 1
    payload = {
        "test_name": "Glucose",
        "value_numeric": Decimal("92"),
        "unit": "mg/dL",
        "collection_date": date(2024, 1, 15),
        "abnormal_flag": AbnormalFlag.NORMAL,
        "citation": valid_lab_citation(),
        "unexpected_field": "This should not be here",  # StrictModel forbids extra fields
    }
    if test_case(3, "Extra unexpected field (extra='forbid' in StrictModel)", payload, LabResult):
        cases_passed += 1
    print()

    # Test 1.4: Invalid enum value
    cases_total += 1
    payload = {
        "test_name": "Glucose",
        "value_numeric": Decimal("92"),
        "unit": "mg/dL",
        "collection_date": date(2024, 1, 15),
        "abnormal_flag": "INVALID_FLAG",  # Not a valid AbnormalFlag
        "citation": valid_lab_citation(),
    }
    if test_case(4, "Invalid enum: abnormal_flag='INVALID_FLAG'", payload, LabResult):
        cases_passed += 1
    print()

    # Test 1.5: Validator: both value_numeric and value_text set (should be exactly one)
    cases_total += 1
    payload = {
        "test_name": "HIV",
        "value_numeric": Decimal("1"),
        "value_text": "Positive",  # Both set — violates @model_validator
        "collection_date": date(2024, 1, 15),
        "abnormal_flag": AbnormalFlag.ABNORMAL,
        "citation": valid_lab_citation(),
    }
    if test_case(5, "Validator: both value_numeric and value_text set", payload, LabResult):
        cases_passed += 1
    print()

    # Test 1.6: Validator: reference_range_low > reference_range_high
    cases_total += 1
    payload = {
        "test_name": "Glucose",
        "value_numeric": Decimal("92"),
        "unit": "mg/dL",
        "reference_range_low": Decimal("150"),
        "reference_range_high": Decimal("70"),  # Backwards!
        "collection_date": date(2024, 1, 15),
        "abnormal_flag": AbnormalFlag.NORMAL,
        "citation": valid_lab_citation(),
    }
    if test_case(6, "Validator: reference_range_low > reference_range_high", payload, LabResult):
        cases_passed += 1
    print()

    # Test 1.7: Validator: citation source_type not LAB_PDF
    cases_total += 1
    wrong_citation = SourceCitation(
        source_type=SourceType.INTAKE_FORM,  # Wrong!
        source_id="doc-456",
        page_or_section="page 1",
        field_or_chunk_id="demographics",
        quote_or_value="Glucose",
        bbox=BoundingBox(page=1, x0=0.0, y0=0.0, x1=0.5, y1=0.2),
    )
    payload = {
        "test_name": "Glucose",
        "value_numeric": Decimal("92"),
        "collection_date": date(2024, 1, 15),
        "abnormal_flag": AbnormalFlag.NORMAL,
        "citation": wrong_citation,
    }
    if test_case(7, "Validator: citation.source_type=INTAKE_FORM (not LAB_PDF)", payload, LabResult):
        cases_passed += 1
    print()

    print("TEST SUITE 2: LabPdfExtraction schema")
    print("-" * 80)

    # Test 2.1: Missing required field (document_reference_id)
    cases_total += 1
    payload = {
        "results": [],
    }
    if test_case(8, "Missing required field 'document_reference_id'", payload, LabPdfExtraction):
        cases_passed += 1
    print()

    # Test 2.2: Validator: result citation source_id doesn't match document_reference_id
    cases_total += 1
    payload = {
        "document_reference_id": "doc-123",
        "results": [
            {
                "test_name": "Glucose",
                "value_numeric": Decimal("92"),
                "collection_date": date(2024, 1, 15),
                "abnormal_flag": AbnormalFlag.NORMAL,
                "citation": SourceCitation(
                    source_type=SourceType.LAB_PDF,
                    source_id="DIFFERENT_DOC",  # Doesn't match document_reference_id
                    page_or_section="page 1",
                    field_or_chunk_id="results[0]",
                    quote_or_value="92",
                    bbox=BoundingBox(page=1, x0=0.1, y0=0.2, x1=0.9, y1=0.3),
                ),
            }
        ],
    }
    if test_case(9, "Validator: result citation.source_id != document_reference_id", payload, LabPdfExtraction):
        cases_passed += 1
    print()

    print("TEST SUITE 3: IntakeFormExtraction schema")
    print("-" * 80)

    # Test 3.1: Missing required field (document_reference_id)
    cases_total += 1
    payload = {
        "demographics": {
            "citation": valid_intake_citation(),
        },
    }
    if test_case(10, "Missing required field 'document_reference_id' in IntakeFormExtraction", payload, IntakeFormExtraction):
        cases_passed += 1
    print()

    # Test 3.2: Missing required field (demographics)
    cases_total += 1
    payload = {
        "document_reference_id": "doc-456",
    }
    if test_case(11, "Missing required field 'demographics'", payload, IntakeFormExtraction):
        cases_passed += 1
    print()

    # Test 3.3: Invalid enum in Demographics (sex field)
    cases_total += 1
    payload = {
        "document_reference_id": "doc-456",
        "demographics": {
            "sex": "invalid_sex",  # Not a valid Sex enum value
            "citation": valid_intake_citation(),
        },
    }
    if test_case(12, "Invalid enum: demographics.sex='invalid_sex'", payload, IntakeFormExtraction):
        cases_passed += 1
    print()

    # Test 3.4: Validator: demographics.citation.source_type not INTAKE_FORM
    cases_total += 1
    wrong_citation_lab = SourceCitation(
        source_type=SourceType.LAB_PDF,  # Wrong!
        source_id="doc-456",
        page_or_section="page 1",
        field_or_chunk_id="demographics",
        quote_or_value="John",
        bbox=BoundingBox(page=1, x0=0.0, y0=0.0, x1=0.5, y1=0.2),
    )
    payload = {
        "document_reference_id": "doc-456",
        "demographics": {
            "citation": wrong_citation_lab,
        },
    }
    if test_case(13, "Validator: demographics.citation.source_type=LAB_PDF (not INTAKE_FORM)", payload, IntakeFormExtraction):
        cases_passed += 1
    print()

    # Test 3.5: Missing required field in Medication (name)
    cases_total += 1
    payload = {
        "document_reference_id": "doc-456",
        "demographics": {
            "citation": valid_intake_citation(),
        },
        "medications": [
            {
                "dose": "10 mg",  # Missing required 'name'
                "citation": valid_intake_citation(),
            }
        ],
    }
    if test_case(14, "Missing required field 'name' in Medication", payload, IntakeFormExtraction):
        cases_passed += 1
    print()

    # Test 3.6: Invalid AllergyReactionSeverity enum value
    cases_total += 1
    payload = {
        "document_reference_id": "doc-456",
        "demographics": {
            "citation": valid_intake_citation(),
        },
        "allergies": [
            {
                "substance": "Penicillin",
                "severity": "EXTREME",  # Not a valid AllergyReactionSeverity
                "citation": valid_intake_citation(),
            }
        ],
    }
    if test_case(15, "Invalid enum: allergies[0].severity='EXTREME'", payload, IntakeFormExtraction):
        cases_passed += 1
    print()

    # Test 3.7: Validator: FamilyHistoryEntry age_at_diagnosis out of range (ge=0, le=120)
    cases_total += 1
    payload = {
        "document_reference_id": "doc-456",
        "demographics": {
            "citation": valid_intake_citation(),
        },
        "family_history": [
            {
                "relation": "mother",
                "condition": "Diabetes",
                "age_at_diagnosis": 150,  # Out of range [0, 120]
                "citation": valid_intake_citation(),
            }
        ],
    }
    if test_case(16, "Validator: age_at_diagnosis=150 (out of range 0-120)", payload, IntakeFormExtraction):
        cases_passed += 1
    print()

    # Test 3.8: Validator: IntakeFormExtraction citation mismatch
    cases_total += 1
    mismatched_citation = SourceCitation(
        source_type=SourceType.INTAKE_FORM,
        source_id="DIFFERENT_DOC",  # Doesn't match document_reference_id
        page_or_section="page 1",
        field_or_chunk_id="demographics",
        quote_or_value="John",
        bbox=BoundingBox(page=1, x0=0.0, y0=0.0, x1=0.5, y1=0.2),
    )
    payload = {
        "document_reference_id": "doc-456",
        "demographics": {
            "citation": mismatched_citation,
        },
    }
    if test_case(17, "Validator: demographics.citation.source_id != document_reference_id", payload, IntakeFormExtraction):
        cases_passed += 1
    print()

    # Summary
    print("=" * 80)
    print(f"SUMMARY: {cases_passed}/{cases_total} validations rejected as expected")
    print("=" * 80)

    if cases_passed == cases_total:
        print("SUCCESS: All malformed payloads correctly rejected by strict schemas.")
        return 0
    else:
        print(f"FAILURE: {cases_total - cases_passed} case(s) unexpectedly passed validation.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
