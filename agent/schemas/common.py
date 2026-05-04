"""Shared primitives for the Week 2 extraction schemas."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Bump when any public field is added/removed/typed differently.
# Eval golden cases pin to this version.
SCHEMA_VERSION: Literal["w2.1.0"] = "w2.1.0"


class StrictModel(BaseModel):
    """Base for all extraction schemas.

    `extra="forbid"` makes any unexpected field raise a ValidationError, which
    is how we catch VLM-invented fields. `str_strip_whitespace` normalises
    incidental whitespace from VLM output.
    """

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
        frozen=False,
    )


class ExtractionConfidence(str, Enum):
    """Per-field confidence reported by the VLM.

    Boolean rubrics in the eval gate use HIGH/MEDIUM as "trust" and LOW as
    "treat as missing". Intentionally coarse — a 0–1 score gives a false
    sense of precision.
    """

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ExtractionWarning(StrictModel):
    """Non-fatal issue surfaced during extraction.

    Examples: a field failed validation and was dropped; a page was unreadable;
    a value was clamped to a range.
    """

    code: str = Field(
        ...,
        description="Stable machine code for grouping warnings, e.g. 'lab.value.unparseable'.",
    )
    message: str = Field(
        ...,
        description="Human-readable explanation. MUST NOT contain raw PHI.",
    )
    field_path: str | None = Field(
        default=None,
        description="Dotted path into the extraction object, e.g. 'results[2].value_numeric'.",
    )
