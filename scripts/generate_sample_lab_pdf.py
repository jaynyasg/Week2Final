"""Generate a realistic synthetic lab report PDF for VLM extraction testing.

Output: agent/tests/fixtures/sample_lab_basic_metabolic.pdf
       agent/tests/fixtures/sample_lab_lipid_panel.pdf

Why hard-coded values: tests need a known ground truth to assert against. The
PDFs intentionally include common edge cases — abnormal flags, qualitative
results, unparsed reference ranges — so the eval suite can probe schema
robustness without hitting an LLM ten different ways.

Run from repo root:
    python scripts/generate_sample_lab_pdf.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = REPO_ROOT / "agent" / "tests" / "fixtures"


# Re-exported so generate_sample_intake_pdf.py can use the same fixture dir.
__all__ = ["FIXTURE_DIR", "REPO_ROOT"]


def _header_block(facility: str, patient: dict, dates: dict) -> list:
    """Top-of-page metadata block: facility, patient identity, key dates."""
    styles = getSampleStyleSheet()
    title = styles["Title"]
    normal = styles["Normal"]

    flowables: list = [
        Paragraph(f"<b>{facility}</b>", title),
        Spacer(1, 0.1 * inch),
        Paragraph("Clinical Laboratory Report", styles["Heading3"]),
        Spacer(1, 0.15 * inch),
    ]

    meta = Table(
        [
            ["Patient:", patient["name"], "Collection Date:", dates["collection"]],
            ["DOB:",     patient["dob"],  "Report Date:",     dates["report"]],
            ["Sex:",     patient["sex"],  "Ordering Provider:", dates["provider"]],
        ],
        colWidths=[1.0 * inch, 2.5 * inch, 1.4 * inch, 2.0 * inch],
    )
    meta.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
            ]
        )
    )
    flowables.append(meta)
    flowables.append(Spacer(1, 0.25 * inch))
    return flowables


def _results_table(rows: list[tuple]) -> Table:
    """Lab results table. Each row: (test, result, units, reference, flag)."""
    header = ["Test", "Result", "Units", "Reference Range", "Flag"]
    data = [header] + list(rows)

    tbl = Table(
        data,
        colWidths=[2.4 * inch, 1.0 * inch, 0.8 * inch, 1.6 * inch, 0.7 * inch],
        hAlign="LEFT",
    )

    style: list = [
        # Header row
        ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 10),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
        # Body
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 1), (-1, -1), 10),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]

    # Highlight abnormal flag cells
    for i, row in enumerate(rows, start=1):
        flag = (row[4] or "").strip().upper()
        if flag in {"H", "L", "HH", "LL", "A"}:
            style.append(("TEXTCOLOR", (4, i), (4, i), colors.red))
            style.append(("FONTNAME", (4, i), (4, i), "Helvetica-Bold"))

    tbl.setStyle(TableStyle(style))
    return tbl


def _footer(notes: str) -> list:
    styles = getSampleStyleSheet()
    return [
        Spacer(1, 0.3 * inch),
        Paragraph("<b>Notes</b>", styles["Heading4"]),
        Paragraph(notes, styles["Normal"]),
        Spacer(1, 0.2 * inch),
        Paragraph(
            "<i>Synthetic test data generated for AgentForge Clinical Co-Pilot. "
            "Not real patient information.</i>",
            styles["Italic"],
        ),
    ]


# ---------------------------------------------------------------------------
# Concrete fixtures
# ---------------------------------------------------------------------------


def make_basic_metabolic_panel(out_path: Path) -> None:
    """Standard CMP — mostly normal with one HIGH and one LOW for variety."""
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=LETTER,
        leftMargin=0.7 * inch,
        rightMargin=0.7 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        title="Basic Metabolic Panel",
    )

    flowables: list = []
    flowables += _header_block(
        facility="Sunrise Clinical Labs",
        patient={
            "name": "Jane M. Doe",
            "dob": "1979-06-04",
            "sex": "Female",
        },
        dates={
            "collection": "2026-04-30",
            "report": "2026-05-01",
            "provider": "Dr. Aaron Patel, MD",
        },
    )

    rows = [
        # (Test, Result, Units, Reference Range, Flag)
        ("Glucose, fasting",       "112",  "mg/dL",  "70-99",       "H"),
        ("Sodium",                 "139",  "mmol/L", "136-145",     ""),
        ("Potassium",              "3.4",  "mmol/L", "3.5-5.1",     "L"),
        ("Chloride",               "102",  "mmol/L", "98-107",      ""),
        ("Bicarbonate (CO2)",      "26",   "mmol/L", "22-29",       ""),
        ("Blood Urea Nitrogen",    "14",   "mg/dL",  "7-20",        ""),
        ("Creatinine",             "0.92", "mg/dL",  "0.6-1.1",     ""),
        ("Calcium",                "9.6",  "mg/dL",  "8.6-10.2",    ""),
        ("Total Protein",          "7.1",  "g/dL",   "6.4-8.3",     ""),
        ("Albumin",                "4.3",  "g/dL",   "3.5-5.0",     ""),
    ]

    flowables.append(_results_table(rows))
    flowables += _footer(
        "Glucose elevated; recommend repeat fasting glucose or HbA1c. Potassium "
        "marginally low; correlate with diuretic use if applicable."
    )

    doc.build(flowables)


def make_lipid_panel(out_path: Path) -> None:
    """Lipid panel with multiple abnormals — useful for evidence-retrieval tests."""
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=LETTER,
        leftMargin=0.7 * inch,
        rightMargin=0.7 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        title="Lipid Panel",
    )

    flowables: list = []
    flowables += _header_block(
        facility="Sunrise Clinical Labs",
        patient={
            "name": "Jane M. Doe",
            "dob": "1979-06-04",
            "sex": "Female",
        },
        dates={
            "collection": "2026-04-30",
            "report": "2026-05-01",
            "provider": "Dr. Aaron Patel, MD",
        },
    )

    rows = [
        ("Total Cholesterol",      "232",  "mg/dL", "<200",        "H"),
        ("HDL Cholesterol",        "38",   "mg/dL", ">=40",        "L"),
        ("LDL Cholesterol (calc)", "152",  "mg/dL", "<100",        "H"),
        ("Triglycerides",          "210",  "mg/dL", "<150",        "H"),
        ("Non-HDL Cholesterol",    "194",  "mg/dL", "<130",        "H"),
        ("Cholesterol/HDL ratio",  "6.1",  "",      "<5.0",        "H"),
    ]

    flowables.append(_results_table(rows))
    flowables += _footer(
        "Lipid profile consistent with elevated cardiovascular risk. Recommend "
        "ASCVD risk calculation and consideration of statin therapy per "
        "2018 AHA/ACC Cholesterol Guideline."
    )

    doc.build(flowables)


def main() -> None:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)

    targets = [
        (FIXTURE_DIR / "sample_lab_basic_metabolic.pdf", make_basic_metabolic_panel),
        (FIXTURE_DIR / "sample_lab_lipid_panel.pdf",     make_lipid_panel),
    ]

    for path, builder in targets:
        builder(path)
        size_kb = path.stat().st_size / 1024
        print(f"  wrote {path.relative_to(REPO_ROOT)}  ({size_kb:.1f} KB)")

    print("\nFixtures ready. Use these in agent/tests/integration/test_lab_pdf_extraction.py.")


if __name__ == "__main__":
    sys.exit(main())
