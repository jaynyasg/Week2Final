"""Generate additional synthetic fixture PDFs for the W2 eval golden set.

Adds 5 new lab fixtures and 3 new intake fixtures to
``agent/tests/fixtures/`` so the golden set (eval/golden/) can grow past
the original three cases without re-using the same documents.

Lab fixtures:
  sample_lab_cbc_normal.pdf            CBC, all values within reference
  sample_lab_cbc_anemia.pdf            CBC consistent with iron-deficiency
                                       anemia (low RBC, hemoglobin, MCV)
  sample_lab_hba1c_diabetic.pdf        HbA1c only, value 9.4 % (high)
  sample_lab_tsh_hypothyroid.pdf       TSH high, free T4 low
  sample_lab_lft_elevated.pdf          Hepatic panel - AST/ALT high

Intake fixtures:
  sample_intake_pediatric.pdf          Age 6, parent-completed; 1 med
  sample_intake_geriatric_polypharm.pdf  8 meds, 2 allergies, multi-relation FH
  sample_intake_minimal_nkda.pdf       No meds, NKDA, single-line chief concern

The chassis helpers below are local to this script (kept self-contained
rather than importing from ``generate_sample_lab_pdf.py``) so it can run
on any machine where the original generators are present.

Run from repo root:
    python scripts/generate_extra_eval_fixtures.py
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


# ---------------------------------------------------------------------------
# Shared chassis (same look-and-feel as the original generators).
# ---------------------------------------------------------------------------


def _lab_header_block(facility: str, patient: dict, dates: dict) -> list:
    styles = getSampleStyleSheet()
    flowables: list = [
        Paragraph(f"<b>{facility}</b>", styles["Title"]),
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
    meta.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
    ]))
    flowables.append(meta)
    flowables.append(Spacer(1, 0.25 * inch))
    return flowables


def _lab_results_table(rows: list[tuple]) -> Table:
    header = ["Test", "Result", "Units", "Reference Range", "Flag"]
    data = [header] + list(rows)
    tbl = Table(
        data,
        colWidths=[2.4 * inch, 1.0 * inch, 0.8 * inch, 1.6 * inch, 0.7 * inch],
        hAlign="LEFT",
    )
    style: list = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 10),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 1), (-1, -1), 10),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]
    for i, row in enumerate(rows, start=1):
        flag = (row[4] or "").strip().upper()
        if flag in {"H", "L", "HH", "LL", "A"}:
            style.append(("TEXTCOLOR", (4, i), (4, i), colors.red))
            style.append(("FONTNAME", (4, i), (4, i), "Helvetica-Bold"))
    tbl.setStyle(TableStyle(style))
    return tbl


def _lab_footer(notes: str) -> list:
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


def _build_lab_pdf(
    *,
    out_path: Path,
    pdf_title: str,
    facility: str,
    patient: dict,
    dates: dict,
    rows: list[tuple],
    notes: str,
) -> None:
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=LETTER,
        leftMargin=0.7 * inch,
        rightMargin=0.7 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        title=pdf_title,
    )
    flowables: list = []
    flowables += _lab_header_block(facility=facility, patient=patient, dates=dates)
    flowables.append(_lab_results_table(rows))
    flowables += _lab_footer(notes)
    doc.build(flowables)


# ---------------------------------------------------------------------------
# Lab fixtures
# ---------------------------------------------------------------------------


def make_cbc_normal(out_path: Path) -> None:
    rows = [
        ("WBC",                "6.8",  "x10^9/L",  "4.0-11.0",   ""),
        ("RBC",                "4.7",  "x10^12/L", "4.2-5.4",    ""),
        ("Hemoglobin",         "13.9", "g/dL",     "12.0-15.5",  ""),
        ("Hematocrit",         "41",   "%",        "36-46",      ""),
        ("MCV",                "89",   "fL",       "80-100",     ""),
        ("MCH",                "29.6", "pg",       "27-33",      ""),
        ("MCHC",               "33.9", "g/dL",     "32-36",      ""),
        ("Platelets",          "245",  "x10^9/L",  "150-400",    ""),
        ("Neutrophils %",      "56",   "%",        "40-70",      ""),
        ("Lymphocytes %",      "32",   "%",        "20-40",      ""),
    ]
    _build_lab_pdf(
        out_path=out_path,
        pdf_title="Complete Blood Count",
        facility="Sunrise Clinical Labs",
        patient={"name": "Jane M. Doe", "dob": "1979-06-04", "sex": "Female"},
        dates={"collection": "2026-04-22", "report": "2026-04-23",
               "provider": "Dr. Aaron Patel, MD"},
        rows=rows,
        notes="All CBC indices within normal limits. No clinical action required.",
    )


def make_cbc_anemia(out_path: Path) -> None:
    rows = [
        ("WBC",          "5.6",  "x10^9/L",  "4.0-11.0",   ""),
        ("RBC",          "3.5",  "x10^12/L", "4.2-5.4",    "L"),
        ("Hemoglobin",   "9.8",  "g/dL",     "12.0-15.5",  "L"),
        ("Hematocrit",   "30",   "%",        "36-46",      "L"),
        ("MCV",          "72",   "fL",       "80-100",     "L"),
        ("MCH",          "22",   "pg",       "27-33",      "L"),
        ("MCHC",         "30",   "g/dL",     "32-36",      "L"),
        ("RDW",          "16.2", "%",        "11.5-14.5",  "H"),
        ("Platelets",    "412",  "x10^9/L",  "150-400",    "H"),
        ("Ferritin",     "8",    "ng/mL",    "11-307",     "L"),
    ]
    _build_lab_pdf(
        out_path=out_path,
        pdf_title="Complete Blood Count + Iron Studies",
        facility="Sunrise Clinical Labs",
        patient={"name": "Jane M. Doe", "dob": "1979-06-04", "sex": "Female"},
        dates={"collection": "2026-04-22", "report": "2026-04-23",
               "provider": "Dr. Aaron Patel, MD"},
        rows=rows,
        notes=(
            "Microcytic, hypochromic anemia with low ferritin - pattern "
            "consistent with iron-deficiency anemia. Reactive thrombocytosis "
            "noted. Recommend GI evaluation and iron repletion."
        ),
    )


def make_hba1c_diabetic(out_path: Path) -> None:
    rows = [
        ("Hemoglobin A1c", "9.4", "%",
         "<5.7 (normal); 5.7-6.4 (prediabetes); >=6.5 (diabetes)", "H"),
    ]
    _build_lab_pdf(
        out_path=out_path,
        pdf_title="Hemoglobin A1c",
        facility="Westside Medical Diagnostics",
        patient={"name": "Robert L. Martin", "dob": "1962-11-19", "sex": "Male"},
        dates={"collection": "2026-04-28", "report": "2026-04-29",
               "provider": "Dr. Olivia Reyes, MD"},
        rows=rows,
        notes=(
            "HbA1c above the 6.5 % diagnostic threshold for diabetes. Estimated "
            "average glucose ~223 mg/dL. Initiate diabetes education and review "
            "ADA glycemic targets."
        ),
    )


def make_tsh_hypothyroid(out_path: Path) -> None:
    rows = [
        ("TSH",       "8.6", "mIU/L", "0.4-4.0", "H"),
        ("Free T4",   "0.7", "ng/dL", "0.8-1.8", "L"),
        ("Free T3",   "2.1", "pg/mL", "2.3-4.2", "L"),
        ("Anti-TPO",  "115", "IU/mL", "<35",     "H"),
    ]
    _build_lab_pdf(
        out_path=out_path,
        pdf_title="Thyroid Function Panel",
        facility="Westside Medical Diagnostics",
        patient={"name": "Anita R. Powell", "dob": "1971-02-08", "sex": "Female"},
        dates={"collection": "2026-04-25", "report": "2026-04-26",
               "provider": "Dr. Olivia Reyes, MD"},
        rows=rows,
        notes=(
            "Pattern consistent with primary hypothyroidism (likely Hashimoto "
            "thyroiditis given anti-TPO positivity). Recommend levothyroxine "
            "initiation and TSH recheck in 6-8 weeks."
        ),
    )


def make_lft_elevated(out_path: Path) -> None:
    rows = [
        ("AST (SGOT)",          "112", "U/L",   "10-40",   "H"),
        ("ALT (SGPT)",          "164", "U/L",   "7-56",    "H"),
        ("Alkaline Phosphatase","98",  "U/L",   "44-147",  ""),
        ("Total Bilirubin",     "1.4", "mg/dL", "0.1-1.2", "H"),
        ("Direct Bilirubin",    "0.5", "mg/dL", "0.0-0.3", "H"),
        ("Albumin",             "4.0", "g/dL",  "3.5-5.0", ""),
        ("Total Protein",       "7.0", "g/dL",  "6.4-8.3", ""),
        ("GGT",                 "88",  "U/L",   "9-48",    "H"),
    ]
    _build_lab_pdf(
        out_path=out_path,
        pdf_title="Hepatic Function Panel",
        facility="Sunrise Clinical Labs",
        patient={"name": "Robert L. Martin", "dob": "1962-11-19", "sex": "Male"},
        dates={"collection": "2026-04-26", "report": "2026-04-27",
               "provider": "Dr. Aaron Patel, MD"},
        rows=rows,
        notes=(
            "Hepatocellular injury pattern with mild bilirubin elevation. "
            "AST/ALT ratio < 1; correlate with viral hepatitis serologies and "
            "medication review."
        ),
    )


# ---------------------------------------------------------------------------
# Intake chassis
# ---------------------------------------------------------------------------


def _section_title(text: str, styles) -> Paragraph:
    return Paragraph(
        f'<font color="#0a3d62"><b>{text}</b></font>', styles["Heading3"]
    )


def _kv_table(rows: list[list[str]]) -> Table:
    tbl = Table(rows, colWidths=[1.8 * inch, 4.5 * inch])
    tbl.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LINEBELOW", (1, 0), (1, -1), 0.5, colors.lightgrey),
    ]))
    return tbl


def _list_table(header, rows, col_widths) -> Table:
    data = [header] + rows
    tbl = Table(data, colWidths=[w * inch for w in col_widths], hAlign="LEFT")
    tbl.setStyle(TableStyle([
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
    ]))
    return tbl


def _build_intake_pdf(
    *,
    out_path: Path,
    title_block: tuple[str, str, str],
    demographics: list[list[str]],
    chief_concern_rows: list[list[str]],
    medications: list[list[str]] | None,
    allergies: list[list[str]] | None,
    family_history: list[list[str]],
) -> None:
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=LETTER,
        leftMargin=0.7 * inch,
        rightMargin=0.7 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        title=title_block[0],
    )
    styles = getSampleStyleSheet()
    flowables: list = [
        Paragraph(f"<b>{title_block[1]}</b>", styles["Title"]),
        Paragraph(title_block[0], styles["Heading3"]),
        Paragraph(f"<i>{title_block[2]}</i>", styles["Normal"]),
        Spacer(1, 0.2 * inch),
        _section_title("Demographics", styles),
        _kv_table(demographics),
        Spacer(1, 0.2 * inch),
        _section_title("Reason for Today's Visit", styles),
        _kv_table(chief_concern_rows),
        Spacer(1, 0.2 * inch),
        _section_title("Current Medications", styles),
    ]
    if medications:
        flowables.append(
            _list_table(
                ["Medication", "Dose", "Frequency", "For"],
                medications,
                col_widths=[1.6, 1.0, 1.5, 2.2],
            )
        )
    else:
        flowables.append(Paragraph("None.", styles["Normal"]))
    flowables.append(Spacer(1, 0.2 * inch))
    flowables.append(_section_title("Allergies", styles))
    if allergies:
        flowables.append(
            _list_table(
                ["Substance", "Reaction", "Severity"],
                allergies,
                col_widths=[1.8, 2.5, 1.5],
            )
        )
    else:
        flowables.append(
            Paragraph("NKDA (No Known Drug Allergies).", styles["Normal"])
        )
    flowables.append(Spacer(1, 0.2 * inch))
    flowables.append(_section_title("Family History", styles))
    flowables.append(
        _list_table(
            ["Relation", "Condition", "Age at Dx", "Deceased"],
            family_history,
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


def make_intake_pediatric(out_path: Path) -> None:
    _build_intake_pdf(
        out_path=out_path,
        title_block=(
            "Patient Intake Form (Pediatric)",
            "Sunrise Family Medicine",
            "Form date: 2026-04-30 - Completed by parent/guardian",
        ),
        demographics=[
            ["First Name:", "Maya"],
            ["Last Name:", "Hernandez"],
            ["Date of Birth:", "2020-03-12"],
            ["Sex:", "Female"],
            ["Primary Language:", "English"],
            ["Address:", "47 Linden Way"],
            ["City / State / ZIP:", "Worcester, MA 01608"],
            ["Guardian:", "Sofia Hernandez (mother)"],
        ],
        chief_concern_rows=[
            ["Chief concern:", "Recurrent ear infections and possible asthma."],
            ["Onset:", "Symptoms over the past ~6 months."],
        ],
        medications=[
            ["Albuterol inhaler", "90 mcg/puff", "as needed",
             "Wheezing episodes"],
        ],
        allergies=[
            ["Amoxicillin", "Rash", "Mild"],
        ],
        family_history=[
            ["Mother", "Asthma",            "12", "No"],
            ["Father", "Seasonal allergies", "20", "No"],
        ],
    )


def make_intake_geriatric_polypharm(out_path: Path) -> None:
    _build_intake_pdf(
        out_path=out_path,
        title_block=(
            "Patient Intake Form (Annual Wellness Visit)",
            "Sunrise Family Medicine",
            "Form date: 2026-04-30",
        ),
        demographics=[
            ["First Name:", "Howard"],
            ["Last Name:", "Whitfield"],
            ["Date of Birth:", "1944-09-22"],
            ["Sex:", "Male"],
            ["Primary Language:", "English"],
            ["Address:", "8 Garden Lane"],
            ["City / State / ZIP:", "Concord, MA 01742"],
        ],
        chief_concern_rows=[
            ["Chief concern:",
             "Annual wellness visit; medication review and fall risk."],
            ["Onset:", "Stable chronic conditions over 10+ years."],
        ],
        medications=[
            ["Lisinopril",      "20 mg",   "once daily",  "Blood pressure"],
            ["Atorvastatin",    "40 mg",   "once daily",  "Cholesterol"],
            ["Metformin",       "1000 mg", "twice daily", "Type 2 diabetes"],
            ["Aspirin",         "81 mg",   "once daily",  "Cardiac prevention"],
            ["Levothyroxine",   "75 mcg",  "once daily",  "Hypothyroidism"],
            ["Tamsulosin",      "0.4 mg",  "once daily",  "BPH"],
            ["Donepezil",       "5 mg",    "once daily",  "Mild cognitive impairment"],
            ["Vitamin D3",      "2000 IU", "once daily",  "Bone health"],
        ],
        allergies=[
            ["Sulfa drugs",  "Hives",          "Moderate"],
            ["Codeine",      "Nausea/vomiting", "Mild"],
        ],
        family_history=[
            ["Father",                "Heart disease",     "62", "Yes"],
            ["Mother",                "Type 2 diabetes",   "58", "Yes"],
            ["Sibling",               "Colon cancer",      "70", "No"],
            ["Maternal grandmother",  "Stroke",            "78", "Yes"],
        ],
    )


def make_intake_minimal_nkda(out_path: Path) -> None:
    _build_intake_pdf(
        out_path=out_path,
        title_block=(
            "Patient Intake Form (New Patient)",
            "Sunrise Family Medicine",
            "Form date: 2026-04-30",
        ),
        demographics=[
            ["First Name:", "Daniel"],
            ["Last Name:", "Park"],
            ["Date of Birth:", "1995-08-15"],
            ["Sex:", "Male"],
            ["Primary Language:", "English"],
            ["Address:", "210 Hawthorne Avenue"],
            ["City / State / ZIP:", "Cambridge, MA 02139"],
        ],
        chief_concern_rows=[
            ["Chief concern:", "Establishing care; no acute complaints."],
        ],
        medications=None,
        allergies=None,
        family_history=[
            ["Father", "Hypertension", "55", "No"],
        ],
    )


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


_LAB_TARGETS = [
    ("sample_lab_cbc_normal.pdf",        make_cbc_normal),
    ("sample_lab_cbc_anemia.pdf",        make_cbc_anemia),
    ("sample_lab_hba1c_diabetic.pdf",    make_hba1c_diabetic),
    ("sample_lab_tsh_hypothyroid.pdf",   make_tsh_hypothyroid),
    ("sample_lab_lft_elevated.pdf",      make_lft_elevated),
]

_INTAKE_TARGETS = [
    ("sample_intake_pediatric.pdf",            make_intake_pediatric),
    ("sample_intake_geriatric_polypharm.pdf",  make_intake_geriatric_polypharm),
    ("sample_intake_minimal_nkda.pdf",         make_intake_minimal_nkda),
]


def main() -> None:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    for filename, builder in _LAB_TARGETS + _INTAKE_TARGETS:
        path = FIXTURE_DIR / filename
        builder(path)
        size_kb = path.stat().st_size / 1024
        print(f"  wrote {path.relative_to(REPO_ROOT)}  ({size_kb:.1f} KB)")
    total = len(_LAB_TARGETS) + len(_INTAKE_TARGETS)
    print(f"\n{total} extra fixtures ready under {FIXTURE_DIR}.")


if __name__ == "__main__":
    sys.exit(main())
