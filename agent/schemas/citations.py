"""Citation primitives.

Every clinical claim returned by the agent must point back to one of these.
The bbox is required for `lab_pdf` and `intake_form` so the UI can highlight
the source region; for `guideline` and `openemr_observation` it is null.
"""

from __future__ import annotations

from enum import Enum

from pydantic import Field, field_validator, model_validator

from agent.schemas.common import StrictModel


class SourceType(str, Enum):
    LAB_PDF = "lab_pdf"
    INTAKE_FORM = "intake_form"
    GUIDELINE = "guideline"
    OPENEMR_OBSERVATION = "openemr_observation"


class BoundingBox(StrictModel):
    """Page-relative bounding box for a VLM-extracted region.

    Coordinates are normalised to [0, 1] so the UI is resolution-independent.
    Origin is top-left to match PDF.js conventions in the chat UI overlay.
    """

    page: int = Field(
        ...,
        ge=1,
        description="1-based page number within the source PDF.",
    )
    x0: float = Field(..., ge=0.0, le=1.0, description="Left edge, normalised.")
    y0: float = Field(..., ge=0.0, le=1.0, description="Top edge, normalised.")
    x1: float = Field(..., ge=0.0, le=1.0, description="Right edge, normalised.")
    y1: float = Field(..., ge=0.0, le=1.0, description="Bottom edge, normalised.")

    @model_validator(mode="after")
    def _coords_well_ordered(self) -> "BoundingBox":
        if self.x0 >= self.x1:
            raise ValueError(f"x0 ({self.x0}) must be < x1 ({self.x1})")
        if self.y0 >= self.y1:
            raise ValueError(f"y0 ({self.y0}) must be < y1 ({self.y1})")
        return self


class SourceCitation(StrictModel):
    """Machine-readable provenance for a single clinical claim.

    Matches the W2 PRD §5 minimum citation shape:
        {source_type, source_id, page_or_section, field_or_chunk_id, quote_or_value}
    plus an optional bbox (required for document sources).
    """

    source_type: SourceType
    source_id: str = Field(
        ...,
        min_length=1,
        description=(
            "Stable identifier: document_reference_id, observation_id, or "
            "guideline chunk hash."
        ),
    )
    page_or_section: str = Field(
        ...,
        min_length=1,
        description="'page 2' for PDFs, 'USPSTF/HTN-2021/§3.2' for guidelines.",
    )
    field_or_chunk_id: str = Field(
        ...,
        min_length=1,
        description="Schema field name (e.g. 'results[3].value_numeric') or chunk hash.",
    )
    quote_or_value: str = Field(
        ...,
        min_length=1,
        description=(
            "The actual extracted value or quoted snippet from the source. This "
            "is what the eval `factually_consistent` rubric compares against."
        ),
    )
    bbox: BoundingBox | None = Field(
        default=None,
        description="Required when source_type is lab_pdf or intake_form; null otherwise.",
    )

    @model_validator(mode="after")
    def _bbox_required_for_documents(self) -> "SourceCitation":
        document_sources = {SourceType.LAB_PDF, SourceType.INTAKE_FORM}
        if self.source_type in document_sources and self.bbox is None:
            raise ValueError(
                f"bbox is required for source_type={self.source_type.value}"
            )
        if self.source_type not in document_sources and self.bbox is not None:
            raise ValueError(
                f"bbox must be null for source_type={self.source_type.value}"
            )
        return self

    @field_validator("quote_or_value")
    @classmethod
    def _quote_not_just_whitespace(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("quote_or_value cannot be empty or whitespace-only")
        return v
