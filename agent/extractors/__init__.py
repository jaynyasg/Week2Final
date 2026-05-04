"""Multimodal document extractors for the Week 2 ingestion flow.

Public surface:
    render_pdf_to_pages       -- PDF bytes → per-page PNG bytes (in-memory)
    extract_structured        -- VLM call with strict-schema parsing
    extract_lab_pdf           -- LabPdfExtraction from a lab PDF
    extract_intake_form       -- IntakeFormExtraction from an intake form

All extractors return Pydantic-validated objects with citations and bounding
boxes. VLM hallucinations surface as ValidationError — they never silently
flow into downstream code.
"""

from agent.extractors.pdf_renderer import (
    DEFAULT_DPI,
    render_pdf_to_pages,
)
from agent.extractors.vlm_client import (
    ExtractionError,
    extract_structured,
)

__all__ = [
    "DEFAULT_DPI",
    "render_pdf_to_pages",
    "ExtractionError",
    "extract_structured",
]
