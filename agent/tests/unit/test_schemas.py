"""Schema contract tests.

These tests lock the public shape of the W2 extraction schemas. They are not
exhaustive functional tests of the extractor — they verify that the schemas
themselves enforce the rules documented in W2_ARCHITECTURE.md §6 and §5.

If a test here fails after a schema edit, you have either:
  (a) intentionally changed the contract — bump SCHEMA_VERSION in common.py
      and update the eval golden cases pinned to it; or
  (b) introduced a bug — fix the schema.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from agent.schemas import (
    SCHEMA_VERSION,
    AbnormalFlag,
    Allergy,
    BoundingBox,
    Demographics,
    ExtractionConfidence,
    ExtractionEnvelope,
    FamilyHistoryEntry,
    IntakeFormExtraction,
    LabPdfExtraction,
    LabResult,
    Medication,
    SourceCitation,
    SourceType,
)
from agent.schemas.intake_form import ChiefConcern, FamilyRelation, Sex


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


DOC_ID_LAB = "DocumentReference/lab-12345"
DOC_ID_INTAKE = "DocumentReference/intake-67890"


def _bbox(page: int = 1) -> BoundingBox:
    return BoundingBox(page=page, x0=0.1, y0=0.2, x1=0.4, y1=0.3)


def _lab_citation(field: str = "results[0].value_numeric") -> SourceCitation:
    return SourceCitation(
        source_type=SourceType.LAB_PDF,
        source_id=DOC_ID_LAB,
        page_or_section="page 1",
        field_or_chunk_id=field,
        quote_or_value="92",
        bbox=_bbox(),
    )


def _intake_citation(field: str) -> SourceCitation:
    return SourceCitation(
        source_type=SourceType.INTAKE_FORM,
        source_id=DOC_ID_INTAKE,
        page_or_section="page 1",
        field_or_chunk_id=field,
        quote_or_value="example",
        bbox=_bbox(),
    )


def _valid_lab_result() -> LabResult:
    return LabResult(
        test_name="Glucose",
        value_numeric=Decimal("92"),
        value_text=None,
        unit="mg/dL",
        reference_range="70-100",
        reference_range_low=Decimal("70"),
        reference_range_high=Decimal("100"),
        collection_date=date(2026, 4, 30),
        abnormal_flag=AbnormalFlag.NORMAL,
        confidence=ExtractionConfidence.HIGH,
        citation=_lab_citation(),
    )


# ---------------------------------------------------------------------------
# BoundingBox
# ---------------------------------------------------------------------------


class TestBoundingBox:
    def test_valid_box(self):
        bb = BoundingBox(page=1, x0=0.0, y0=0.0, x1=1.0, y1=1.0)
        assert bb.page == 1

    @pytest.mark.parametrize(
        "x0,y0,x1,y1",
        [
            (0.5, 0.0, 0.4, 1.0),  # x0 >= x1
            (0.0, 0.5, 1.0, 0.4),  # y0 >= y1
            (0.5, 0.5, 0.5, 0.6),  # x0 == x1
        ],
    )
    def test_misordered_coords_rejected(self, x0, y0, x1, y1):
        with pytest.raises(ValidationError):
            BoundingBox(page=1, x0=x0, y0=y0, x1=x1, y1=y1)

    def test_out_of_unit_range_rejected(self):
        with pytest.raises(ValidationError):
            BoundingBox(page=1, x0=-0.1, y0=0.0, x1=0.5, y1=0.5)
        with pytest.raises(ValidationError):
            BoundingBox(page=1, x0=0.0, y0=0.0, x1=1.5, y1=0.5)

    def test_zero_page_rejected(self):
        with pytest.raises(ValidationError):
            BoundingBox(page=0, x0=0.0, y0=0.0, x1=1.0, y1=1.0)


# ---------------------------------------------------------------------------
# SourceCitation
# ---------------------------------------------------------------------------


class TestSourceCitation:
    def test_lab_pdf_citation_requires_bbox(self):
        with pytest.raises(ValidationError, match="bbox is required"):
            SourceCitation(
                source_type=SourceType.LAB_PDF,
                source_id=DOC_ID_LAB,
                page_or_section="page 1",
                field_or_chunk_id="results[0]",
                quote_or_value="92",
                bbox=None,
            )

    def test_intake_form_citation_requires_bbox(self):
        with pytest.raises(ValidationError, match="bbox is required"):
            SourceCitation(
                source_type=SourceType.INTAKE_FORM,
                source_id=DOC_ID_INTAKE,
                page_or_section="page 1",
                field_or_chunk_id="demographics.first_name",
                quote_or_value="Jane",
                bbox=None,
            )

    def test_guideline_citation_rejects_bbox(self):
        with pytest.raises(ValidationError, match="bbox must be null"):
            SourceCitation(
                source_type=SourceType.GUIDELINE,
                source_id="USPSTF/HTN-2021",
                page_or_section="§3.2",
                field_or_chunk_id="abc123",
                quote_or_value="Treat to <130/80",
                bbox=_bbox(),
            )

    def test_guideline_citation_without_bbox_ok(self):
        SourceCitation(
            source_type=SourceType.GUIDELINE,
            source_id="USPSTF/HTN-2021",
            page_or_section="§3.2",
            field_or_chunk_id="abc123",
            quote_or_value="Treat to <130/80",
        )

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            SourceCitation.model_validate(
                {
                    "source_type": "guideline",
                    "source_id": "x",
                    "page_or_section": "§1",
                    "field_or_chunk_id": "y",
                    "quote_or_value": "z",
                    "bbox": None,
                    "ai_added_field": "should fail",
                }
            )

    def test_empty_quote_rejected(self):
        with pytest.raises(ValidationError):
            SourceCitation(
                source_type=SourceType.GUIDELINE,
                source_id="x",
                page_or_section="§1",
                field_or_chunk_id="y",
                quote_or_value="   ",
            )


# ---------------------------------------------------------------------------
# LabResult
# ---------------------------------------------------------------------------


class TestLabResult:
    def test_valid_numeric_result(self):
        r = _valid_lab_result()
        assert r.value_numeric == Decimal("92")

    def test_qualitative_result_uses_value_text(self):
        r = LabResult(
            test_name="HIV",
            value_numeric=None,
            value_text="Negative",
            unit=None,
            collection_date=date(2026, 4, 1),
            abnormal_flag=AbnormalFlag.NORMAL,
            citation=_lab_citation(),
        )
        assert r.value_text == "Negative"

    def test_both_values_set_rejected(self):
        with pytest.raises(ValidationError, match="Exactly one of"):
            LabResult(
                test_name="Glucose",
                value_numeric=Decimal("92"),
                value_text="92",
                collection_date=date(2026, 4, 30),
                abnormal_flag=AbnormalFlag.NORMAL,
                citation=_lab_citation(),
            )

    def test_neither_value_set_rejected(self):
        with pytest.raises(ValidationError, match="Exactly one of"):
            LabResult(
                test_name="Glucose",
                value_numeric=None,
                value_text=None,
                collection_date=date(2026, 4, 30),
                abnormal_flag=AbnormalFlag.NORMAL,
                citation=_lab_citation(),
            )

    def test_misordered_reference_range_rejected(self):
        with pytest.raises(ValidationError, match="reference_range_low"):
            LabResult(
                test_name="Glucose",
                value_numeric=Decimal("92"),
                collection_date=date(2026, 4, 30),
                abnormal_flag=AbnormalFlag.NORMAL,
                reference_range_low=Decimal("100"),
                reference_range_high=Decimal("70"),
                citation=_lab_citation(),
            )

    def test_non_lab_pdf_citation_rejected(self):
        with pytest.raises(ValidationError, match="must be lab_pdf"):
            LabResult(
                test_name="Glucose",
                value_numeric=Decimal("92"),
                collection_date=date(2026, 4, 30),
                abnormal_flag=AbnormalFlag.NORMAL,
                citation=SourceCitation(
                    source_type=SourceType.GUIDELINE,
                    source_id="x",
                    page_or_section="§1",
                    field_or_chunk_id="y",
                    quote_or_value="z",
                ),
            )

    def test_extra_field_rejected(self):
        payload = _valid_lab_result().model_dump(mode="json")
        payload["loinc_code"] = "2345-7"  # tempting to add, but must bump schema
        with pytest.raises(ValidationError):
            LabResult.model_validate(payload)


# ---------------------------------------------------------------------------
# LabPdfExtraction
# ---------------------------------------------------------------------------


class TestLabPdfExtraction:
    def test_round_trip_json(self):
        original = LabPdfExtraction(
            document_reference_id=DOC_ID_LAB,
            collection_date=date(2026, 4, 30),
            results=[_valid_lab_result()],
        )
        rebuilt = LabPdfExtraction.model_validate_json(original.model_dump_json())
        assert rebuilt == original
        assert rebuilt.schema_version == SCHEMA_VERSION

    def test_empty_results_allowed(self):
        x = LabPdfExtraction(document_reference_id=DOC_ID_LAB)
        assert x.results == []

    def test_citation_doc_id_must_match(self):
        bad_result = _valid_lab_result().model_copy(
            update={
                "citation": SourceCitation(
                    source_type=SourceType.LAB_PDF,
                    source_id="DocumentReference/different-doc",
                    page_or_section="page 1",
                    field_or_chunk_id="results[0].value_numeric",
                    quote_or_value="92",
                    bbox=_bbox(),
                )
            }
        )
        with pytest.raises(ValidationError, match="does not match"):
            LabPdfExtraction(
                document_reference_id=DOC_ID_LAB,
                results=[bad_result],
            )

    def test_extra_top_level_field_rejected(self):
        with pytest.raises(ValidationError):
            LabPdfExtraction.model_validate(
                {
                    "document_reference_id": DOC_ID_LAB,
                    "results": [],
                    "ai_summary": "looks normal",
                }
            )


# ---------------------------------------------------------------------------
# Intake form
# ---------------------------------------------------------------------------


def _valid_intake() -> IntakeFormExtraction:
    return IntakeFormExtraction(
        document_reference_id=DOC_ID_INTAKE,
        demographics=Demographics(
            first_name="Jane",
            last_name="Doe",
            date_of_birth=date(1979, 6, 4),
            sex=Sex.FEMALE,
            citation=_intake_citation("demographics"),
        ),
        chief_concern=ChiefConcern(
            text="Routine follow-up for hypertension",
            citation=_intake_citation("chief_concern"),
        ),
        medications=[
            Medication(
                name="Lisinopril",
                dose="10 mg",
                frequency="daily",
                citation=_intake_citation("medications[0]"),
            )
        ],
        allergies=[
            Allergy(
                substance="Penicillin",
                reaction="hives",
                citation=_intake_citation("allergies[0]"),
            )
        ],
        family_history=[
            FamilyHistoryEntry(
                relation=FamilyRelation.MOTHER,
                condition="Type 2 diabetes",
                age_at_diagnosis=55,
                citation=_intake_citation("family_history[0]"),
            )
        ],
    )


class TestIntakeFormExtraction:
    def test_valid_intake_round_trips(self):
        x = _valid_intake()
        rebuilt = IntakeFormExtraction.model_validate_json(x.model_dump_json())
        assert rebuilt == x

    def test_empty_allergies_means_nkda(self):
        x = IntakeFormExtraction(
            document_reference_id=DOC_ID_INTAKE,
            demographics=Demographics(
                sex=Sex.UNKNOWN,
                citation=_intake_citation("demographics"),
            ),
            allergies=[],
        )
        assert x.allergies == []

    def test_chief_concern_optional(self):
        x = IntakeFormExtraction(
            document_reference_id=DOC_ID_INTAKE,
            demographics=Demographics(
                sex=Sex.UNKNOWN,
                citation=_intake_citation("demographics"),
            ),
            chief_concern=None,
        )
        assert x.chief_concern is None

    def test_subdoc_citation_doc_id_must_match(self):
        with pytest.raises(ValidationError, match="does not match"):
            IntakeFormExtraction(
                document_reference_id=DOC_ID_INTAKE,
                demographics=Demographics(
                    sex=Sex.UNKNOWN,
                    citation=SourceCitation(
                        source_type=SourceType.INTAKE_FORM,
                        source_id="DocumentReference/wrong",
                        page_or_section="page 1",
                        field_or_chunk_id="demographics",
                        quote_or_value="Jane Doe",
                        bbox=_bbox(),
                    ),
                ),
            )

    def test_non_intake_citation_on_subdoc_rejected(self):
        with pytest.raises(ValidationError, match="must be intake_form"):
            Medication(
                name="Lisinopril",
                citation=SourceCitation(
                    source_type=SourceType.LAB_PDF,
                    source_id=DOC_ID_INTAKE,  # right id, wrong type
                    page_or_section="page 1",
                    field_or_chunk_id="m0",
                    quote_or_value="Lisinopril",
                    bbox=_bbox(),
                ),
            )


# ---------------------------------------------------------------------------
# ExtractionEnvelope
# ---------------------------------------------------------------------------


class TestExtractionEnvelope:
    def _envelope_for_lab(self) -> ExtractionEnvelope:
        extraction = LabPdfExtraction(
            document_reference_id=DOC_ID_LAB,
            results=[_valid_lab_result()],
        )
        now = datetime.now(timezone.utc)
        return ExtractionEnvelope(
            doc_type="lab_pdf",
            document_reference_id=DOC_ID_LAB,
            patient_id="Patient/abc",
            extraction=extraction,
            started_at=now,
            completed_at=now,
            latency_ms=1234,
        )

    def test_envelope_round_trips(self):
        env = self._envelope_for_lab()
        rebuilt = ExtractionEnvelope.model_validate_json(env.model_dump_json())
        assert rebuilt.doc_type == "lab_pdf"
        assert isinstance(rebuilt.extraction, LabPdfExtraction)
        assert rebuilt.schema_version == SCHEMA_VERSION

    def test_envelope_intake_round_trip(self):
        intake = _valid_intake()
        now = datetime.now(timezone.utc)
        env = ExtractionEnvelope(
            doc_type="intake_form",
            document_reference_id=DOC_ID_INTAKE,
            patient_id="Patient/abc",
            extraction=intake,
            started_at=now,
            completed_at=now,
            latency_ms=987,
        )
        rebuilt = ExtractionEnvelope.model_validate_json(env.model_dump_json())
        assert rebuilt.doc_type == "intake_form"
        assert isinstance(rebuilt.extraction, IntakeFormExtraction)

    def test_negative_latency_rejected(self):
        env = self._envelope_for_lab().model_dump(mode="json")
        env["latency_ms"] = -1
        with pytest.raises(ValidationError):
            ExtractionEnvelope.model_validate(env)

    def test_extra_field_rejected(self):
        env = self._envelope_for_lab().model_dump(mode="json")
        env["debug_blob"] = {"foo": "bar"}
        with pytest.raises(ValidationError):
            ExtractionEnvelope.model_validate(env)
