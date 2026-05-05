"""Round-2 fixture generator — 5 more lab + 3 more intake PDFs.

Adds clinical scenarios the round-1 fixtures didn't cover:

  Lab:
    sample_lab_coagulation_warfarin.pdf    PT/INR/aPTT for warfarin patient
    sample_lab_urinalysis_uti.pdf          UTI pattern (+nitrite/LE/WBC)
    sample_lab_troponin_acs.pdf            Cardiac markers w/ elevation
    sample_lab_vitamin_panel_deficient.pdf Vit D / B12 / folate deficient
    sample_lab_lipid_after_statin.pdf      Post-statin improved lipids

  Intake:
    sample_intake_pregnancy_first_visit.pdf
    sample_intake_mental_health_screen.pdf
    sample_intake_anticoagulation_history.pdf

Run from repo root:
    python scripts/generate_round2_eval_fixtures.py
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
# Lab chassis (mirrors generate_extra_eval_fixtures.py — kept self-contained
# so this script runs even if the others get reorganized)
# ---------------------------------------------------------------------------


def _lab_header_block(facility, patient, dates):
    styles = getSampleStyleSheet()
    flowables = [
        Paragraph(f"<b>{facility}</b>", styles["Title"]),
        Spacer(1, 0.1 * inch),
        Paragraph("Clinical Laboratory Report", styles["Heading3"]),
        Spacer(1, 0.15 * inch),
    ]
    meta = Table([
        ["Patient:", patient["name"], "Collection Date:", dates["collection"]],
        ["DOB:",     patient["dob"],  "Report Date:",     dates["report"]],
        ["Sex:",     patient["sex"],  "Ordering Provider:", dates["provider"]],
    ], colWidths=[1.0 * inch, 2.5 * inch, 1.4 * inch, 2.0 * inch])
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


def _lab_results_table(rows):
    header = ["Test", "Result", "Units", "Reference Range", "Flag"]
    data = [header] + list(rows)
    tbl = Table(data,
        colWidths=[2.4 * inch, 1.0 * inch, 0.8 * inch, 1.6 * inch, 0.7 * inch],
        hAlign="LEFT")
    style = [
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


def _lab_footer(notes):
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


def _build_lab_pdf(*, out_path, pdf_title, facility, patient, dates, rows, notes):
    doc = SimpleDocTemplate(
        str(out_path), pagesize=LETTER,
        leftMargin=0.7 * inch, rightMargin=0.7 * inch,
        topMargin=0.6 * inch, bottomMargin=0.6 * inch,
        title=pdf_title,
    )
    flowables = []
    flowables += _lab_header_block(facility, patient, dates)
    flowables.append(_lab_results_table(rows))
    flowables += _lab_footer(notes)
    doc.build(flowables)


# ---------------------------------------------------------------------------
# Lab fixtures
# ---------------------------------------------------------------------------


def make_coagulation_warfarin(out_path):
    rows = [
        ("Prothrombin Time (PT)", "32.4", "sec",   "11.0-13.5",  "H"),
        ("INR",                   "2.8",  "",      "2.0-3.0 (target on warfarin)", ""),
        ("aPTT",                  "34.1", "sec",   "25-35",      ""),
        ("Fibrinogen",            "320",  "mg/dL", "200-400",    ""),
    ]
    _build_lab_pdf(
        out_path=out_path,
        pdf_title="Coagulation Panel",
        facility="Sunrise Clinical Labs",
        patient={"name": "Howard Whitfield", "dob": "1944-09-22", "sex": "Male"},
        dates={"collection": "2026-04-29", "report": "2026-04-30",
               "provider": "Dr. Aaron Patel, MD"},
        rows=rows,
        notes=(
            "INR 2.8 within therapeutic range (2.0-3.0) for atrial fibrillation "
            "on warfarin. Continue current dose. Recheck in 4 weeks unless "
            "clinical change."
        ),
    )


def make_urinalysis_uti(out_path):
    rows = [
        ("Color",            "Yellow",       "",         "Yellow",      ""),
        ("Clarity",          "Cloudy",       "",         "Clear",       "A"),
        ("Specific Gravity", "1.025",        "",         "1.005-1.030", ""),
        ("pH",               "6.5",          "",         "5.0-8.0",     ""),
        ("Protein",          "Trace",        "",         "Negative",    "A"),
        ("Glucose",          "Negative",     "",         "Negative",    ""),
        ("Ketones",          "Negative",     "",         "Negative",    ""),
        ("Blood",             "Small",       "",         "Negative",    "A"),
        ("Leukocyte Esterase","Large",       "",         "Negative",    "A"),
        ("Nitrite",          "Positive",     "",         "Negative",    "A"),
        ("WBC",              "25-50",        "/HPF",     "0-5",         "H"),
        ("Bacteria",         "Many",         "",         "None/Few",    "A"),
    ]
    _build_lab_pdf(
        out_path=out_path,
        pdf_title="Urinalysis with Microscopy",
        facility="Westside Medical Diagnostics",
        patient={"name": "Jane M. Doe", "dob": "1979-06-04", "sex": "Female"},
        dates={"collection": "2026-04-30", "report": "2026-04-30",
               "provider": "Dr. Olivia Reyes, MD"},
        rows=rows,
        notes=(
            "Pattern consistent with urinary tract infection: positive nitrite, "
            "large leukocyte esterase, pyuria, and bacteriuria. Empiric therapy "
            "appropriate while awaiting culture and sensitivities."
        ),
    )


def make_troponin_acs(out_path):
    rows = [
        ("Troponin I (high-sens)", "1.84",  "ng/mL", "<0.04",     "H"),
        ("CK-MB",                  "18.2",  "ng/mL", "<5.0",      "H"),
        ("Total CK",                "412",  "U/L",   "30-200",    "H"),
        ("BNP",                     "168",  "pg/mL", "<100",      "H"),
        ("Myoglobin",               "212",  "ng/mL", "25-72",     "H"),
    ]
    _build_lab_pdf(
        out_path=out_path,
        pdf_title="Cardiac Markers",
        facility="Sunrise Clinical Labs",
        patient={"name": "Robert L. Martin", "dob": "1962-11-19", "sex": "Male"},
        dates={"collection": "2026-04-30", "report": "2026-04-30",
               "provider": "ED Provider"},
        rows=rows,
        notes=(
            "Markedly elevated troponin and CK-MB in the setting of acute chest "
            "pain raise immediate concern for acute coronary syndrome. Activate "
            "cath lab per institutional protocol; do not delay for further "
            "biomarker results."
        ),
    )


def make_vitamin_panel_deficient(out_path):
    rows = [
        ("25-Hydroxyvitamin D", "14",   "ng/mL",  ">=20 (sufficient)", "L"),
        ("Vitamin B12",         "180",  "pg/mL",  "200-900",            "L"),
        ("Folate, RBC",         "165",  "ng/mL",  "280-791",            "L"),
        ("Methylmalonic Acid",  "0.42", "umol/L", "0.00-0.40",          "H"),
        ("Homocysteine",        "16.8", "umol/L", "5.0-15.0",           "H"),
    ]
    _build_lab_pdf(
        out_path=out_path,
        pdf_title="Nutritional Vitamin Panel",
        facility="Westside Medical Diagnostics",
        patient={"name": "Anita R. Powell", "dob": "1971-02-08", "sex": "Female"},
        dates={"collection": "2026-04-26", "report": "2026-04-27",
               "provider": "Dr. Olivia Reyes, MD"},
        rows=rows,
        notes=(
            "Combined vitamin D, B12, and folate deficiency. Elevated MMA and "
            "homocysteine support functional B12 deficiency. Initiate "
            "supplementation; consider workup for malabsorption (celiac "
            "screening, intrinsic factor antibodies) given multi-vitamin "
            "deficiency pattern."
        ),
    )


def make_lipid_after_statin(out_path):
    rows = [
        ("Total Cholesterol",      "165",  "mg/dL", "<200",  ""),
        ("HDL Cholesterol",        "48",   "mg/dL", ">=40",  ""),
        ("LDL Cholesterol (calc)", "92",   "mg/dL", "<100",  ""),
        ("Triglycerides",          "125",  "mg/dL", "<150",  ""),
        ("Non-HDL Cholesterol",    "117",  "mg/dL", "<130",  ""),
        ("Cholesterol/HDL ratio",  "3.4",  "",      "<5.0",  ""),
    ]
    _build_lab_pdf(
        out_path=out_path,
        pdf_title="Lipid Panel (3-Month Follow-up on Statin)",
        facility="Sunrise Clinical Labs",
        patient={"name": "Jane M. Doe", "dob": "1979-06-04", "sex": "Female"},
        dates={"collection": "2026-04-29", "report": "2026-04-30",
               "provider": "Dr. Aaron Patel, MD"},
        rows=rows,
        notes=(
            "Substantial improvement in lipid profile after 3 months on "
            "atorvastatin 40 mg daily. LDL goal achieved. Continue current "
            "therapy; recheck in 6-12 months."
        ),
    )


# ---------------------------------------------------------------------------
# Intake chassis
# ---------------------------------------------------------------------------


def _section_title(text, styles):
    return Paragraph(f'<font color="#0a3d62"><b>{text}</b></font>', styles["Heading3"])


def _kv_table(rows):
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


def _list_table(header, rows, col_widths):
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


def _build_intake_pdf(*, out_path, title_block, demographics, chief_concern_rows,
                      medications, allergies, family_history):
    doc = SimpleDocTemplate(
        str(out_path), pagesize=LETTER,
        leftMargin=0.7 * inch, rightMargin=0.7 * inch,
        topMargin=0.6 * inch, bottomMargin=0.6 * inch,
        title=title_block[0],
    )
    styles = getSampleStyleSheet()
    flowables = [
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
        flowables.append(_list_table(
            ["Medication", "Dose", "Frequency", "For"],
            medications, col_widths=[1.6, 1.0, 1.5, 2.2],
        ))
    else:
        flowables.append(Paragraph("None.", styles["Normal"]))
    flowables.append(Spacer(1, 0.2 * inch))
    flowables.append(_section_title("Allergies", styles))
    if allergies:
        flowables.append(_list_table(
            ["Substance", "Reaction", "Severity"],
            allergies, col_widths=[1.8, 2.5, 1.5],
        ))
    else:
        flowables.append(Paragraph("NKDA.", styles["Normal"]))
    flowables.append(Spacer(1, 0.2 * inch))
    flowables.append(_section_title("Family History", styles))
    flowables.append(_list_table(
        ["Relation", "Condition", "Age at Dx", "Deceased"],
        family_history, col_widths=[2.0, 2.3, 1.0, 0.8],
    ))
    flowables.append(Spacer(1, 0.3 * inch))
    flowables.append(Paragraph(
        "<i>Synthetic test data generated for AgentForge Clinical Co-Pilot. "
        "Not real patient information.</i>",
        styles["Italic"],
    ))
    doc.build(flowables)


def make_intake_pregnancy(out_path):
    _build_intake_pdf(
        out_path=out_path,
        title_block=(
            "Patient Intake Form (First Prenatal Visit)",
            "Sunrise Family Medicine",
            "Form date: 2026-04-30 - LMP 2026-02-14",
        ),
        demographics=[
            ["First Name:", "Sarah"],
            ["Last Name:", "Nguyen"],
            ["Date of Birth:", "1992-07-21"],
            ["Sex:", "Female"],
            ["Gravida/Para:", "G1 P0"],
            ["Primary Language:", "English"],
            ["Address:", "412 Cedar Street"],
            ["City / State / ZIP:", "Boston, MA 02118"],
        ],
        chief_concern_rows=[
            ["Chief concern:", "First prenatal visit at approximately 11 weeks "
                               "gestational age."],
            ["Onset:", "Positive home pregnancy test 4 weeks ago."],
        ],
        medications=[
            ["Prenatal vitamin", "1 tablet", "once daily", "Pregnancy"],
            ["Folic acid",        "400 mcg",  "once daily", "Neural tube defect prevention"],
        ],
        allergies=[
            ["Latex", "Contact dermatitis", "Mild"],
        ],
        family_history=[
            ["Mother",  "Gestational diabetes", "30", "No"],
            ["Sibling", "Type 2 diabetes",      "35", "No"],
        ],
    )


def make_intake_mental_health(out_path):
    _build_intake_pdf(
        out_path=out_path,
        title_block=(
            "Patient Intake Form (Behavioral Health)",
            "Sunrise Family Medicine",
            "Form date: 2026-04-30 - PHQ-9 administered",
        ),
        demographics=[
            ["First Name:", "Marcus"],
            ["Last Name:", "Bell"],
            ["Date of Birth:", "1988-11-03"],
            ["Sex:", "Male"],
            ["Primary Language:", "English"],
            ["Address:", "76 Oak Court"],
            ["City / State / ZIP:", "Somerville, MA 02143"],
        ],
        chief_concern_rows=[
            ["Chief concern:",
             "Persistent low mood, anhedonia, and fatigue over the past 4 months. "
             "PHQ-9 score 16 (moderately severe)."],
            ["Onset:", "Symptoms worsened after job loss in January."],
            ["Safety:", "PHQ-9 item 9 = 0 (no thoughts of self-harm)."],
        ],
        medications=[
            ["Sertraline", "50 mg", "once daily", "Major depressive disorder (started 2 weeks ago)"],
        ],
        allergies=None,
        family_history=[
            ["Mother",  "Major depressive disorder", "40", "No"],
            ["Father",  "Bipolar disorder",          "45", "No"],
            ["Sibling", "Anxiety disorder",          "30", "No"],
        ],
    )


def make_intake_anticoagulation(out_path):
    _build_intake_pdf(
        out_path=out_path,
        title_block=(
            "Patient Intake Form (Pre-Procedure / Anticoagulation Review)",
            "Sunrise Family Medicine",
            "Form date: 2026-04-30 - Pre-op for elective colonoscopy",
        ),
        demographics=[
            ["First Name:", "Edward"],
            ["Last Name:", "Sullivan"],
            ["Date of Birth:", "1955-04-17"],
            ["Sex:", "Male"],
            ["Primary Language:", "English"],
            ["Address:", "183 Birch Lane"],
            ["City / State / ZIP:", "Newton, MA 02458"],
        ],
        chief_concern_rows=[
            ["Chief concern:",
             "Pre-operative review for elective screening colonoscopy in 2 weeks. "
             "Patient on apixaban for atrial fibrillation."],
            ["History:", "AFib diagnosed 2022. CHA2DS2-VASc score 3. "
                         "No prior bleeding events on anticoagulation."],
        ],
        medications=[
            ["Apixaban",     "5 mg",   "twice daily", "Atrial fibrillation"],
            ["Metoprolol",   "50 mg",  "twice daily", "Rate control"],
            ["Lisinopril",   "10 mg",  "once daily",  "Hypertension"],
            ["Atorvastatin", "40 mg",  "once daily",  "Cholesterol"],
        ],
        allergies=[
            ["Aspirin", "GI bleeding", "Severe"],
        ],
        family_history=[
            ["Father",  "Coronary artery disease", "65", "Yes"],
            ["Mother",  "Stroke",                  "72", "Yes"],
        ],
    )


_LAB_TARGETS = [
    ("sample_lab_coagulation_warfarin.pdf",     make_coagulation_warfarin),
    ("sample_lab_urinalysis_uti.pdf",           make_urinalysis_uti),
    ("sample_lab_troponin_acs.pdf",             make_troponin_acs),
    ("sample_lab_vitamin_panel_deficient.pdf",  make_vitamin_panel_deficient),
    ("sample_lab_lipid_after_statin.pdf",       make_lipid_after_statin),
]
_INTAKE_TARGETS = [
    ("sample_intake_pregnancy_first_visit.pdf",      make_intake_pregnancy),
    ("sample_intake_mental_health_screen.pdf",       make_intake_mental_health),
    ("sample_intake_anticoagulation_history.pdf",    make_intake_anticoagulation),
]


def main() -> int:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    for fname, builder in _LAB_TARGETS + _INTAKE_TARGETS:
        path = FIXTURE_DIR / fname
        builder(path)
        print(f"  wrote {path.relative_to(REPO_ROOT)}  ({path.stat().st_size/1024:.1f} KB)")
    print(f"\n{len(_LAB_TARGETS)+len(_INTAKE_TARGETS)} round-2 fixtures ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
