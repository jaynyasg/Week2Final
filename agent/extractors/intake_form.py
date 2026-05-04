"""Intake-form extractor.

Public:
    extract_intake_form(pdf_input, document_reference_id)
        -> (IntakeFormExtraction, VlmCallStats, list[RenderedPage])

Mirrors `agent.extractors.lab_pdf` but shaped to intake forms: free-text
fields, key/value layout, NKDA semantics, family-history relations.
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
from agent.schemas import IntakeFormExtraction

_LOG = logging.getLogger(__name__)


_SYSTEM_PROMPT = """\
You are a medical document extractor. Your only job is to read a clinical
patient intake form and return a single JSON object describing what's
printed on the page. You never invent fields, never guess at values you
cannot read, and never include commentary.

Hard rules you must follow without exception:

1. Output ONLY a JSON object. No markdown, no preamble, no trailing text.
2. The JSON must conform exactly to the provided schema. Any optional field
   you cannot confidently read should be omitted or set to null. Required
   fields you cannot read make the entire row a failure — emit a warning
   in `warnings` instead of fabricating values.
3. Every citation object must:
   - have `source_type: "intake_form"`
   - have `source_id` exactly equal to the `document_reference_id` provided
     in the user message
   - have `bbox` with normalized coordinates in [0, 1], top-left origin,
     `x0 < x1` and `y0 < y1`, locating the value (not the label) on the page
   - have `quote_or_value` set to the literal text you extracted from the
     form (e.g. "Jane" for first name, "Lisinopril" for a medication name)

4. NKDA SEMANTICS: if the form says "NKDA", "No known drug allergies", "None",
   or has the allergy table empty, you MUST emit `allergies: []` (an empty
   list). NEVER invent an `Allergy` object with `substance: "NKDA"` — NKDA
   is the *absence* of allergies, not a special allergy.

5. Sex / gender: map case-insensitively to the `Sex` enum:
   - "F" / "Female"     -> "female"
   - "M" / "Male"       -> "male"
   - "Intersex"         -> "intersex"
   - "Other" / "X"      -> "other"
   - blank / unreadable -> "unknown"

6. Family-history relations: map to the `FamilyRelation` enum:
   - "Mother"                                      -> "mother"
   - "Father"                                      -> "father"
   - "Brother" / "Sister" / "Sibling"              -> "sibling"
   - "Maternal grandmother" / "Maternal grandfather" -> "grandparent_maternal"
   - "Paternal grandmother" / "Paternal grandfather" -> "grandparent_paternal"
   - "Son" / "Daughter" / "Child"                  -> "child"
   - anything else (aunt, uncle, cousin)           -> "other"

7. Allergy severity:
   - "Mild"     -> "mild"
   - "Moderate" -> "moderate"
   - "Severe"   -> "severe"
   - blank      -> "unknown"

8. The `chief_concern` block is optional. Only emit it if the form has a
   "Chief concern" / "Reason for visit" / "Today's complaint" section that
   is filled in. If it's blank or missing, omit `chief_concern` entirely.

9. Demographics is REQUIRED. If demographics fields are mostly unreadable,
   set `overall_confidence` to "low" and emit a `warnings` entry, but you
   must still return a Demographics object (with most fields null and
   `sex: "unknown"` if needed). Never omit the demographics block.
"""


_USER_TEMPLATE = """\
Extract an `IntakeFormExtraction` from this patient intake form.

document_reference_id (use this verbatim in every citation.source_id):
  {document_reference_id}

Walk the form and:
  - Demographics block (REQUIRED): first_name, last_name, date_of_birth,
    sex, primary_language, address_line_1, city, state, postal_code. Each
    optional field that's blank stays null. Demographics carries a single
    citation pointing at the demographics section.
  - Chief concern (optional): if a "reason for visit" section exists and
    is filled in, capture text and onset (if stated).
  - Medications: each row in the medications table becomes a Medication
    with name, dose, frequency, indication (the "for" / "indication" column),
    its own confidence and citation.
  - Allergies: each row becomes an Allergy. EMPTY allergy table or
    "NKDA"/"No known drug allergies" -> emit `allergies: []`.
  - Family history: each row becomes a FamilyHistoryEntry with relation,
    condition, age_at_diagnosis (int, optional), deceased (bool, optional).

Set `overall_confidence` reflecting how confident you are in the whole
extraction (low if the scan is poor or you had to drop fields).

Output the JSON now, conforming to the schema attached below.
"""


def extract_intake_form(
    pdf_input: bytes | Path | str,
    document_reference_id: str,
    *,
    dpi: int = DEFAULT_DPI,
    max_pages: int | None = 4,
    model: str | None = None,
) -> tuple[IntakeFormExtraction, VlmCallStats, list[RenderedPage]]:
    """Run the intake-form extraction pipeline end-to-end.

    Args mirror `extract_lab_pdf`. Returns (extraction, stats, pages).

    Raises:
        ExtractionError if the VLM call fails or output cannot validate.
        ValueError if the PDF renders to zero pages.
    """
    pages = render_pdf_to_pages(pdf_input, dpi=dpi, max_pages=max_pages)
    if not pages:
        raise ValueError("Intake form PDF rendered to zero pages")

    user_instructions = _USER_TEMPLATE.format(
        document_reference_id=document_reference_id
    )

    extraction, stats = extract_structured(
        pages,
        IntakeFormExtraction,
        system_prompt=_SYSTEM_PROMPT,
        user_instructions=user_instructions,
        model=model,
    )

    if extraction.document_reference_id != document_reference_id:
        _LOG.warning(
            "VLM returned document_reference_id=%r, expected=%r — overriding",
            extraction.document_reference_id,
            document_reference_id,
        )
        extraction = extraction.model_copy(
            update={"document_reference_id": document_reference_id}
        )

    _LOG.info(
        "intake_form_extracted document_reference_id=%s "
        "n_medications=%d n_allergies=%d n_family_history=%d "
        "overall_confidence=%s warnings=%d",
        document_reference_id,
        len(extraction.medications),
        len(extraction.allergies),
        len(extraction.family_history),
        extraction.overall_confidence.value,
        len(extraction.warnings),
    )
    return extraction, stats, pages
