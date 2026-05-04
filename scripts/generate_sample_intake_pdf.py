"""Generate a realistic synthetic intake-form PDF for VLM extraction testing.

Output: agent/tests/fixtures/sample_intake_form.pdf

Layout mirrors a typical clinic patient-intake form: demographics block,
chief concern, current medications, allergies, family history. Hard-coded
content so tests have a known ground truth.

Run from repo root:
    python scripts/generate_sample_intake_pdf.py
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


def _section_title(text: str, styles) -> Paragraph:
    return Paragraph(
        f'<font color="#0a3d62"><b>{text}</b></font>', styles["Heading3"]
    )


def _kv_table(rows: list[tuple[str, str]]) -> Table:
    """Two-column key/value table for demographics-style sections."""
    tbl = Table(rows, colWidths=[1.8 * inch, 4.5 * inch])
    tbl.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LINEBELOW", (1, 0), (1, -1), 0.5, colors.lightgrey),
            ]
        )
    )
    return tbl


def _list_table(header: list[str], rows: list[list[str]], col_widths: list[float]) -> Table:
    """Tabular list — for medications, allergies, family history."""
    data = [header] + rows
    tbl = Table(data, colWidths=[w * inch for w in col_widths], hAlign="LEFT")
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 10),
                ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 1), (-1, -1), 10),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return tbl


def make_intake_form(out_path: Path) -> None:
    """Standard primary-care intake form. Includes one allergy, three meds,
    three family-history rows — enough variety for the schema to exercise."""
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=LETTER,
        leftMargin=0.7 * inch,
        rightMargin=0.7 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        title="Patient Intake Form",
    )

    styles = getSampleStyleSheet()
    flowables: list = [
        Paragraph("<b>Sunrise Family Medicine</b>", styles["Title"]),
        Paragraph("Patient Intake Form", styles["Heading3"]),
        Paragraph(
            "<i>Form date: 2026-04-30</i>", styles["Normal"]
        ),
        Spacer(1, 0.2 * inch),
    ]

    # ── Demographics ────────────────────────────────────────────────────────
    flowables.append(_section_title("Demographics", styles))
    flowables.append(
        _kv_table(
            [
                ["First Name:", "Jane"],
                ["Last Name:", "Doe"],
                ["Date of Birth:", "1979-06-04"],
                ["Sex:", "Female"],
                ["Primary Language:", "English"],
                ["Address:", "123 Main Street"],
                ["City / State / ZIP:", "Springfield, MA 01103"],
            ]
        )
    )
    flowables.append(Spacer(1, 0.2 * inch))

    # ── Chief Concern ───────────────────────────────────────────────────────
    flowables.append(_section_title("Reason for Today's Visit", styles))
    flowables.append(
        _kv_table(
            [
                ["Chief concern:", "Routine follow-up for hypertension and high cholesterol."],
                ["Onset:", "Conditions ongoing for ~5 years."],
            ]
        )
    )
    flowables.append(Spacer(1, 0.2 * inch))

    # ── Current Medications ─────────────────────────────────────────────────
    flowables.append(_section_title("Current Medications", styles))
    flowables.append(
        _list_table(
            ["Medication", "Dose", "Frequency", "For"],
            [
                ["Lisinopril",   "10 mg",   "once daily",  "Blood pressure"],
                ["Atorvastatin", "20 mg",   "once daily",  "Cholesterol"],
                ["Metformin",    "500 mg",  "twice daily", "Prediabetes"],
            ],
            col_widths=[1.6, 1.0, 1.5, 2.2],
        )
    )
    flowables.append(Spacer(1, 0.2 * inch))

    # ── Allergies ───────────────────────────────────────────────────────────
    flowables.append(_section_title("Allergies", styles))
    flowables.append(
        _list_table(
            ["Substance", "Reaction", "Severity"],
            [
                ["Penicillin", "Hives", "Moderate"],
            ],
            col_widths=[1.8, 2.5, 1.5],
        )
    )
    flowables.append(Spacer(1, 0.2 * inch))

    # ── Family History ──────────────────────────────────────────────────────
    flowables.append(_section_title("Family History", styles))
    flowables.append(
        _list_table(
            ["Relation", "Condition", "Age at Dx", "Deceased"],
            [
                ["Mother",                  "Type 2 diabetes", "55", "No"],
                ["Father",                  "Heart disease",   "60", "Yes"],
                ["Maternal grandmother",    "Stroke",          "68", "Yes"],
            ],
            col_widths=[2.0, 2.3, 1.0, 0.8],
        )
    )
    flowables.append(Spacer(1, 0.3 * inch))

    flowables.append(
        Paragraph(
            "<i>Synthetic test data generated for AgentForge Clinical Co-Pilot. "
            "Not real patient information.</i>",
            styles["Italic"],
        )
    )

    doc.build(flowables)


def main() -> None:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    target = FIXTURE_DIR / "sample_intake_form.pdf"
    make_intake_form(target)
    size_kb = target.stat().st_size / 1024
    print(f"  wrote {target.relative_to(REPO_ROOT)}  ({size_kb:.1f} KB)")
    print("\nFixture ready. Use in agent/tests/integration/test_intake_form_extraction.py.")


if __name__ == "__main__":
    sys.exit(main())
