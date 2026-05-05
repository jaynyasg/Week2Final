"""Locked extraction schemas for Week 2 multimodal ingestion.

Every model in this package is strict (`extra="forbid"`). Any field not declared
here will cause a validation error at parse time. This is intentional — we want
VLM hallucinations to surface as schema errors, not silently flow downstream.

Public surface:
    SourceType, BoundingBox, SourceCitation     -- citation primitives
    AbnormalFlag, LabResult, LabPdfExtraction   -- lab PDF schema
    Demographics, Medication, Allergy,
        FamilyHistoryEntry, IntakeFormExtraction -- intake form schema
    ExtractionConfidence, ExtractionWarning,
        ExtractionEnvelope                       -- transport wrapper

Schema version: bumping `SCHEMA_VERSION` is required whenever a public field is
added, removed, or has its type changed. Eval golden cases are pinned to a
schema version.
"""

from agent.schemas.citations import (
    BoundingBox,
    SourceCitation,
    SourceType,
)
from agent.schemas.common import (
    SCHEMA_VERSION,
    ExtractionConfidence,
    ExtractionWarning,
)
from agent.schemas.envelope import CostBreakdown, ExtractionEnvelope
from agent.schemas.intake_form import (
    Allergy,
    Demographics,
    FamilyHistoryEntry,
    IntakeFormExtraction,
    Medication,
)
from agent.schemas.lab_pdf import (
    AbnormalFlag,
    LabPdfExtraction,
    LabResult,
)

__all__ = [
    "SCHEMA_VERSION",
    # citations
    "SourceType",
    "BoundingBox",
    "SourceCitation",
    # common
    "ExtractionConfidence",
    "ExtractionWarning",
    # lab pdf
    "AbnormalFlag",
    "LabResult",
    "LabPdfExtraction",
    # intake form
    "Demographics",
    "Medication",
    "Allergy",
    "FamilyHistoryEntry",
    "IntakeFormExtraction",
    # envelope
    "CostBreakdown",
    "ExtractionEnvelope",
]
