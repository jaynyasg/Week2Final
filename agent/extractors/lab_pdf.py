"""Lab PDF extractor.

Public:
    extract_lab_pdf(pdf_input, document_reference_id) -> (LabPdfExtraction, VlmCallStats)

Wraps the generic VLM client with the lab-specific system prompt and user
instructions. The schema (LabPdfExtraction) is embedded into the prompt so
the model knows the exact field shape, and validated post-call so VLM
hallucinations surface as ValidationError rather than silently flowing
downstream.

Design notes:
- The `document_reference_id` is passed by the caller (set at OpenEMR upload
  time). We inject it into the prompt and the model is told to use it
  verbatim in every per-result citation. The schema's
  `_all_citations_match_document` validator catches any deviation.
- We do NOT ask the model to emit `schema_version` or `confidence` defaults —
  those are filled by Pydantic when missing. Less surface area for the model
  to mess up.
- Bbox coordinates are normalized [0,1] with top-left origin (matching
  PDF.js conventions in the chat UI overlay; W2_ARCHITECTURE.md §6).
"""

from __future__ import annotations

import logging
from pathlib import Path

from agent.extractors.pdf_renderer import (
    DEFAULT_DPI,
    RenderedPage,
    render_pdf_to_pages,
)
from agent.extractors.vlm_client import VlmCallStats, extract_structured
from agent.schemas import LabPdfExtraction

_LOG = logging.getLogger(__name__)


_SYSTEM_PROMPT = """\
You are a medical document extractor. Your only job is to read a clinical
lab report PDF and return a single JSON object describing what's printed on
the page. You never invent fields, never guess at values you cannot read,
and never include commentary.

Hard rules you must follow without exception:

1. Output ONLY a JSON object. No markdown, no preamble, no trailing text.
2. The JSON must conform exactly to the provided schema. Any field you cannot
   confidently read from the document must be either omitted (if optional)
   or set to a defensible default (`abnormal_flag: "unknown"` for missing
   flags; `confidence: "low"` for blurry / partial reads).
3. Every per-result `citation` object must:
   - have `source_type: "lab_pdf"`
   - have `source_id` exactly equal to the `document_reference_id` provided
     in the user message
   - have `bbox` with normalized coordinates in [0, 1], top-left origin,
     `x0 < x1` and `y0 < y1`
   - have `quote_or_value` set to the literal text you extracted (e.g. "92"
     for a numeric glucose result, "Negative" for a qualitative HIV result)
4. For each lab result row, set EXACTLY ONE of `value_numeric` or
   `value_text`, never both, never neither. Quantitative measurements
   (Glucose 92 mg/dL) → `value_numeric`. Qualitative results
   (HIV Negative) → `value_text`.
5. Reference ranges: copy the verbatim string into `reference_range`. If the
   range is unambiguous and numeric ("70-100"), also fill
   `reference_range_low` and `reference_range_high`. Do not parse open-ended
   ranges like "<200" or ">=40" — leave the parsed bounds null.
6. Abnormal flags map as follows:
   - "H" / "HIGH" / red highlight on high side  -> "high"
   - "L" / "LOW" / red highlight on low side    -> "low"
   - "HH" / "CRITICAL HIGH" / "PANIC HIGH"      -> "critical_high"
   - "LL" / "CRITICAL LOW"  / "PANIC LOW"       -> "critical_low"
   - "A" / "ABNORMAL" with no direction         -> "abnormal"
   - explicit "Normal" or empty cell with value-in-range -> "normal"
   - empty cell without enough info to classify -> "unknown"
7. If you genuinely cannot read a row, omit it from `results` and add a
   warning to `warnings` with `code` "lab.row.unreadable" and a
   non-PHI-revealing `message`.

Patient identifiers visible on the document (name, DOB) go into the top-level
`patient_name_on_document` and `patient_dob_on_document` fields *as printed*.
These are extracted for cross-checking only — they are never used to
overwrite the canonical patient record.
"""


_USER_TEMPLATE = """\
Extract a `LabPdfExtraction` from this lab report.

document_reference_id (use this verbatim in every citation.source_id):
  {document_reference_id}

Walk the document and:
  - Capture top-level metadata: patient name and DOB (as printed), ordering
    provider, collection date, report date, lab facility — all into the
    matching schema fields, leaving any not visible as null.
  - Walk each test-result row in the table(s). For each, build a LabResult
    with: test_name, value_numeric or value_text (exactly one), unit,
    reference_range (verbatim string), reference_range_low/high if unambiguous,
    collection_date (use the report's stated collection date if rows don't
    have per-row dates), abnormal_flag (per the mapping in the system rules),
    confidence ("high" / "medium" / "low" — your read confidence on that row),
    and a citation with bbox locating the value cell on the page.
  - Set `overall_confidence` reflecting how confident you are in the whole
    extraction (low if the scan is poor or you had to omit rows).

Output the JSON now, conforming to the schema attached below.
"""


def extract_lab_pdf(
    pdf_input: bytes | Path | str,
    document_reference_id: str,
    *,
    dpi: int = DEFAULT_DPI,
    max_pages: int | None = 4,
    model: str | None = None,
) -> tuple[LabPdfExtraction, VlmCallStats, list[RenderedPage]]:
    """Run the lab-PDF extraction pipeline end-to-end.

    Args:
        pdf_input: bytes / Path / str — the lab PDF.
        document_reference_id: OpenEMR DocumentReference id; will be embedded
            in the prompt and required to match every result's
            `citation.source_id`.
        dpi: render DPI for the VLM. Defaults to 200.
        max_pages: cap on pages to render and send to the VLM. 4 is plenty
            for a typical lab report; protects against runaway costs on a
            misuploaded 200-page document.
        model: override the VLM model (env var VLM_MODEL takes precedence
            otherwise; default: gpt-4o-mini).

    Returns:
        (extraction, stats, pages) — the validated extraction, VLM call
        metadata for cost/latency logging, and the rendered pages (so the
        caller can keep them for UI overlay or discard).

    Raises:
        ExtractionError if the VLM call fails or the response cannot be
        validated against LabPdfExtraction.
    """
    pages = render_pdf_to_pages(pdf_input, dpi=dpi, max_pages=max_pages)
    if not pages:
        raise ValueError("Lab PDF rendered to zero pages")

    user_instructions = _USER_TEMPLATE.format(
        document_reference_id=document_reference_id
    )

    extraction, stats = extract_structured(
        pages,
        LabPdfExtraction,
        system_prompt=_SYSTEM_PROMPT,
        user_instructions=user_instructions,
        model=model,
    )

    # Belt-and-suspenders: the schema's @model_validator already enforces
    # this, but a clear log line here is easier to grep than a stack trace.
    if extraction.document_reference_id != document_reference_id:
        _LOG.warning(
            "VLM returned document_reference_id=%r, expected=%r — overriding",
            extraction.document_reference_id,
            document_reference_id,
        )
        # Force-correct on the parsed object so downstream code can trust it.
        extraction = extraction.model_copy(
            update={"document_reference_id": document_reference_id}
        )

    _LOG.info(
        "lab_pdf_extracted document_reference_id=%s n_results=%d "
        "overall_confidence=%s warnings=%d",
        document_reference_id,
        len(extraction.results),
        extraction.overall_confidence.value,
        len(extraction.warnings),
    )
    return extraction, stats, pages
