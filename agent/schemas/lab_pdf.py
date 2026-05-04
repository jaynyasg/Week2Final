"""Strict schema for `lab_pdf` extractions.

Required fields per W2 PRD §2:
    test name, value, unit, reference range, collection date, abnormal flag,
    source citation.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum

from pydantic import Field, model_validator

from agent.schemas.citations import SourceCitation, SourceType
from agent.schemas.common import (
    SCHEMA_VERSION,
    ExtractionConfidence,
    ExtractionWarning,
    StrictModel,
)


class AbnormalFlag(str, Enum):
    """Standardised lab abnormal-flag values.

    UNKNOWN means the source did not state a flag and the value cannot be
    classified without the reference range. Eval cases discriminate between
    UNKNOWN and NORMAL — they are not the same thing.
    """

    NORMAL = "normal"
    LOW = "low"
    HIGH = "high"
    CRITICAL_LOW = "critical_low"
    CRITICAL_HIGH = "critical_high"
    ABNORMAL = "abnormal"  # qualitative tests (e.g. "Positive")
    UNKNOWN = "unknown"


class LabResult(StrictModel):
    """A single test result within a lab PDF.

    Either `value_numeric` or `value_text` must be set, not both. This split
    keeps numeric labs (Glucose 92 mg/dL) and qualitative labs (HIV: Negative)
    in one model without losing precision on either side.
    """

    test_name: str = Field(..., min_length=1)
    value_numeric: Decimal | None = Field(
        default=None,
        description="Numeric value when the test is quantitative. Decimal preserves precision.",
    )
    value_text: str | None = Field(
        default=None,
        description="Textual value when the test is qualitative ('Positive', 'Negative', 'Detected').",
    )
    unit: str | None = Field(
        default=None,
        description="Unit string as reported on the source, e.g. 'mg/dL', '%', '10^3/uL'.",
    )
    reference_range: str | None = Field(
        default=None,
        description="Verbatim reference-range string from the source ('70-100', '<200').",
    )
    reference_range_low: Decimal | None = Field(
        default=None,
        description="Parsed lower bound when extractable; null otherwise.",
    )
    reference_range_high: Decimal | None = Field(
        default=None,
        description="Parsed upper bound when extractable; null otherwise.",
    )
    collection_date: date = Field(
        ...,
        description="Date the specimen was collected, ISO 8601.",
    )
    abnormal_flag: AbnormalFlag
    confidence: ExtractionConfidence = ExtractionConfidence.MEDIUM
    citation: SourceCitation

    @model_validator(mode="after")
    def _exactly_one_value(self) -> "LabResult":
        has_numeric = self.value_numeric is not None
        has_text = self.value_text is not None
        if has_numeric == has_text:
            raise ValueError(
                "Exactly one of value_numeric or value_text must be set "
                f"(got numeric={has_numeric}, text={has_text})"
            )
        return self

    @model_validator(mode="after")
    def _ref_range_bounds_ordered(self) -> "LabResult":
        lo = self.reference_range_low
        hi = self.reference_range_high
        if lo is not None and hi is not None and lo > hi:
            raise ValueError(
                f"reference_range_low ({lo}) must be <= reference_range_high ({hi})"
            )
        return self

    @model_validator(mode="after")
    def _citation_must_be_lab_pdf(self) -> "LabResult":
        if self.citation.source_type is not SourceType.LAB_PDF:
            raise ValueError(
                "LabResult.citation.source_type must be lab_pdf "
                f"(got {self.citation.source_type.value})"
            )
        return self


class LabPdfExtraction(StrictModel):
    """Top-level extraction for a lab PDF.

    Patient identity fields are extracted *as printed on the document* so the
    intake_extractor can later cross-check against the OpenEMR record. They
    are never used to overwrite the canonical patient record.
    """

    schema_version: str = Field(default=SCHEMA_VERSION, frozen=True)
    document_reference_id: str = Field(
        ...,
        min_length=1,
        description="OpenEMR DocumentReference id assigned at upload time.",
    )

    # Document-level metadata (all optional — not every lab PDF has them).
    patient_name_on_document: str | None = None
    patient_dob_on_document: date | None = None
    ordering_provider: str | None = None
    collection_date: date | None = None
    report_date: date | None = None
    lab_facility: str | None = None

    results: list[LabResult] = Field(
        default_factory=list,
        description="Individual test rows. May be empty if the document is unreadable.",
    )

    warnings: list[ExtractionWarning] = Field(default_factory=list)
    overall_confidence: ExtractionConfidence = ExtractionConfidence.MEDIUM

    @model_validator(mode="after")
    def _all_citations_match_document(self) -> "LabPdfExtraction":
        """Every per-result citation must reference the same document we uploaded."""
        for idx, result in enumerate(self.results):
            if result.citation.source_id != self.document_reference_id:
                raise ValueError(
                    f"results[{idx}].citation.source_id "
                    f"({result.citation.source_id!r}) does not match "
                    f"document_reference_id ({self.document_reference_id!r})"
                )
        return self
