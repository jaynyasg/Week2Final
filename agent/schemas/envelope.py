"""Transport envelope returned by the `attach_and_extract` tool.

Wraps either a LabPdfExtraction or an IntakeFormExtraction along with
operational metadata (latency, tokens, cost). The envelope is what the
supervisor reads back; the inner extraction is what the answerer reasons over.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Union

from pydantic import Discriminator, Field, Tag

from agent.schemas.common import (
    SCHEMA_VERSION,
    ExtractionWarning,
    StrictModel,
)
from agent.schemas.intake_form import IntakeFormExtraction
from agent.schemas.lab_pdf import LabPdfExtraction


def _extraction_discriminator(v: object) -> str:
    """Resolve which extraction variant we have based on doc_type field name.

    The discriminator key lives on the envelope itself (`doc_type`), but we
    also support discrimination on the inner shape so deserialised JSON works
    even if the envelope key was lost.
    """
    if isinstance(v, dict):
        if "results" in v:
            return "lab_pdf"
        if "demographics" in v:
            return "intake_form"
    if isinstance(v, LabPdfExtraction):
        return "lab_pdf"
    if isinstance(v, IntakeFormExtraction):
        return "intake_form"
    raise ValueError("Cannot determine extraction variant")


ExtractionVariant = Annotated[
    Union[
        Annotated[LabPdfExtraction, Tag("lab_pdf")],
        Annotated[IntakeFormExtraction, Tag("intake_form")],
    ],
    Discriminator(_extraction_discriminator),
]


class CostBreakdown(StrictModel):
    """Per-call cost accounting for one extraction.

    Decimal so we don't accumulate floating-point error across an eval run.
    """

    vlm_input_tokens: int = Field(default=0, ge=0)
    vlm_output_tokens: int = Field(default=0, ge=0)
    vlm_cost_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    storage_cost_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    total_cost_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))


class ExtractionEnvelope(StrictModel):
    """What `attach_and_extract` returns to the supervisor.

    Eval rubrics read this object directly. Keep the surface stable: any
    breaking change requires a `SCHEMA_VERSION` bump.
    """

    schema_version: str = Field(default=SCHEMA_VERSION, frozen=True)
    doc_type: Literal["lab_pdf", "intake_form"]
    document_reference_id: str = Field(..., min_length=1)
    patient_id: str = Field(..., min_length=1)
    extraction: ExtractionVariant
    warnings: list[ExtractionWarning] = Field(default_factory=list)

    started_at: datetime
    completed_at: datetime
    latency_ms: int = Field(..., ge=0)

    cost: CostBreakdown = Field(default_factory=CostBreakdown)
