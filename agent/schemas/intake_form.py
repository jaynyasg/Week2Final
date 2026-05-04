"""Strict schema for `intake_form` extractions.

Required fields per W2 PRD §2:
    demographics fields, chief concern, current medications, allergies,
    family history, source citation.
"""

from __future__ import annotations

from datetime import date
from enum import Enum

from pydantic import Field, model_validator

from agent.schemas.citations import SourceCitation, SourceType
from agent.schemas.common import (
    SCHEMA_VERSION,
    ExtractionConfidence,
    ExtractionWarning,
    StrictModel,
)


class Sex(str, Enum):
    """Administrative sex as recorded on the intake form.

    Distinct from gender identity, which would be a separate field. Eval
    cases include forms where sex is missing — UNKNOWN must be possible.
    """

    FEMALE = "female"
    MALE = "male"
    INTERSEX = "intersex"
    OTHER = "other"
    UNKNOWN = "unknown"


class AllergyReactionSeverity(str, Enum):
    MILD = "mild"
    MODERATE = "moderate"
    SEVERE = "severe"
    UNKNOWN = "unknown"


class FamilyRelation(str, Enum):
    MOTHER = "mother"
    FATHER = "father"
    SIBLING = "sibling"
    GRANDPARENT_MATERNAL = "grandparent_maternal"
    GRANDPARENT_PATERNAL = "grandparent_paternal"
    CHILD = "child"
    OTHER = "other"


class Demographics(StrictModel):
    """Demographic fields as printed on the intake form."""

    first_name: str | None = None
    last_name: str | None = None
    date_of_birth: date | None = None
    sex: Sex = Sex.UNKNOWN
    primary_language: str | None = None
    address_line_1: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    citation: SourceCitation

    @model_validator(mode="after")
    def _citation_is_intake(self) -> "Demographics":
        if self.citation.source_type is not SourceType.INTAKE_FORM:
            raise ValueError(
                "Demographics.citation.source_type must be intake_form "
                f"(got {self.citation.source_type.value})"
            )
        return self


class Medication(StrictModel):
    """A current medication as listed by the patient on intake."""

    name: str = Field(..., min_length=1)
    dose: str | None = Field(
        default=None,
        description="Verbatim dose string, e.g. '10 mg', '500 mg twice daily'.",
    )
    route: str | None = None
    frequency: str | None = None
    indication: str | None = Field(
        default=None,
        description="Patient-stated reason, never inferred.",
    )
    confidence: ExtractionConfidence = ExtractionConfidence.MEDIUM
    citation: SourceCitation

    @model_validator(mode="after")
    def _citation_is_intake(self) -> "Medication":
        if self.citation.source_type is not SourceType.INTAKE_FORM:
            raise ValueError(
                "Medication.citation.source_type must be intake_form "
                f"(got {self.citation.source_type.value})"
            )
        return self


class Allergy(StrictModel):
    """An allergy entry from the intake form.

    A patient marking 'NKDA' (no known drug allergies) is represented as a
    *zero-length list*, not as an Allergy with `substance='NKDA'`. The
    extractor is responsible for that translation.
    """

    substance: str = Field(..., min_length=1)
    reaction: str | None = Field(
        default=None,
        description="Reaction description ('hives', 'anaphylaxis').",
    )
    severity: AllergyReactionSeverity = AllergyReactionSeverity.UNKNOWN
    citation: SourceCitation

    @model_validator(mode="after")
    def _citation_is_intake(self) -> "Allergy":
        if self.citation.source_type is not SourceType.INTAKE_FORM:
            raise ValueError(
                "Allergy.citation.source_type must be intake_form "
                f"(got {self.citation.source_type.value})"
            )
        return self


class FamilyHistoryEntry(StrictModel):
    """A family-history line item.

    `condition` is captured verbatim; downstream code can normalise to ICD-10
    if needed without losing the original wording.
    """

    relation: FamilyRelation
    condition: str = Field(..., min_length=1)
    age_at_diagnosis: int | None = Field(default=None, ge=0, le=120)
    deceased: bool | None = None
    citation: SourceCitation

    @model_validator(mode="after")
    def _citation_is_intake(self) -> "FamilyHistoryEntry":
        if self.citation.source_type is not SourceType.INTAKE_FORM:
            raise ValueError(
                "FamilyHistoryEntry.citation.source_type must be intake_form "
                f"(got {self.citation.source_type.value})"
            )
        return self


class ChiefConcern(StrictModel):
    """The patient's stated reason for the visit."""

    text: str = Field(..., min_length=1)
    onset: str | None = Field(
        default=None,
        description="Patient-stated onset, e.g. '3 days ago'.",
    )
    citation: SourceCitation

    @model_validator(mode="after")
    def _citation_is_intake(self) -> "ChiefConcern":
        if self.citation.source_type is not SourceType.INTAKE_FORM:
            raise ValueError(
                "ChiefConcern.citation.source_type must be intake_form "
                f"(got {self.citation.source_type.value})"
            )
        return self


class IntakeFormExtraction(StrictModel):
    """Top-level extraction for an intake form."""

    schema_version: str = Field(default=SCHEMA_VERSION, frozen=True)
    document_reference_id: str = Field(..., min_length=1)

    demographics: Demographics
    chief_concern: ChiefConcern | None = Field(
        default=None,
        description="May be null if the form has no chief-concern section filled in.",
    )
    medications: list[Medication] = Field(default_factory=list)
    allergies: list[Allergy] = Field(
        default_factory=list,
        description="Empty list represents NKDA (no known drug allergies).",
    )
    family_history: list[FamilyHistoryEntry] = Field(default_factory=list)

    warnings: list[ExtractionWarning] = Field(default_factory=list)
    overall_confidence: ExtractionConfidence = ExtractionConfidence.MEDIUM

    @model_validator(mode="after")
    def _all_citations_match_document(self) -> "IntakeFormExtraction":
        doc_id = self.document_reference_id
        groups: list[tuple[str, list[SourceCitation]]] = [
            ("demographics.citation", [self.demographics.citation]),
            (
                "chief_concern.citation",
                [self.chief_concern.citation] if self.chief_concern else [],
            ),
            ("medications", [m.citation for m in self.medications]),
            ("allergies", [a.citation for a in self.allergies]),
            ("family_history", [f.citation for f in self.family_history]),
        ]
        for label, citations in groups:
            for idx, c in enumerate(citations):
                if c.source_id != doc_id:
                    raise ValueError(
                        f"{label}[{idx}].source_id ({c.source_id!r}) does not match "
                        f"document_reference_id ({doc_id!r})"
                    )
        return self
