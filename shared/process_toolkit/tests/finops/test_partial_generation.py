"""Tests for FinOps partial-data generation and critical-data validation across Excel, Word, and PowerPoint."""

import json
import os
import docx
import openpyxl
import pptx
import pytest

from process_toolkit import paths
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.docgen.presentation import generate_finops_deck
from process_toolkit.finops.spreadsheet import export_finops_assessment_spreadsheet
from process_toolkit.finops.validation import (
    FinOpsMissingCriticalDataError,
    validate_finops_critical_data,
)


def _docx_all_text(doc: docx.Document) -> str:
    parts = [p.text for p in doc.paragraphs]
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts)


def _docx_headings(doc: docx.Document) -> list[str]:
    return [
        p.text.strip()
        for p in doc.paragraphs
        if p.style and p.style.name.startswith("Heading") and p.text.strip()
    ]


def _pptx_slide_text(slide) -> str:
    parts = []
    for sh in slide.shapes:
        if sh.has_text_frame:
            parts.append(sh.text_frame.text)
        if sh.has_table:
            for row in sh.table.rows:
                for cell in row.cells:
                    parts.append(cell.text)
    return "\n".join(parts)


def _xlsx_all_values(wb: openpyxl.Workbook) -> str:
    vals = []
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            for v in row:
                if v is not None:
                    vals.append(str(v))
    return "\n".join(vals)


# ---------------------------------------------------------------------------
# 1. Critical-Data Validation Tests (Excel, Word, PowerPoint)
# ---------------------------------------------------------------------------


class TestFinOpsCriticalDataValidation:
    def test_empty_payload_lists_all_missing_critical_items(self):
        with pytest.raises(FinOpsMissingCriticalDataError) as exc_info:
            validate_finops_critical_data({}, artifact_label="FinOps report")

        msg = str(exc_info.value)
        assert "document_metadata.organization_name" in msg
        assert "at least one captured assessment section" in msg
        assert msg.endswith("information must be provided.")
        assert len(exc_info.value.missing_fields) == 2

    def test_missing_organization_name_fails_across_all_three_generators(self, tmp_path):
        partial_no_org = {
            "domains": {
                "rate_optimization": {
                    "maturity": "Walk",
                    "commitment_coverage_percentage": "68%",
                }
            }
        }

        # Excel
        with pytest.raises(FinOpsMissingCriticalDataError) as exc_xls:
            export_finops_assessment_spreadsheet(
                output_path=str(tmp_path / "no_org.xlsx"),
                data=partial_no_org,
            )
        assert "document_metadata.organization_name" in str(exc_xls.value)
        assert "information must be provided." in str(exc_xls.value)
        assert not (tmp_path / "no_org.xlsx").exists()

        # PowerPoint
        with pytest.raises(FinOpsMissingCriticalDataError) as exc_ppt:
            generate_finops_deck(partial_no_org, process_name="FinOps")
        assert "document_metadata.organization_name" in str(exc_ppt.value)
        assert "information must be provided." in str(exc_ppt.value)

        # Word
        json_file = tmp_path / "finops_data.json"
        json_file.write_text(json.dumps(partial_no_org), encoding="utf-8")
        res = create_standard_doc_from_file("FinOps", schema_type="finops")
        assert res.startswith("ERROR:")
        assert "document_metadata.organization_name" in res
        assert "information must be provided." in res
        assert list(tmp_path.glob("*.docx")) == []

    def test_org_only_with_no_assessment_sections_fails_across_all_three_generators(self, tmp_path):
        org_only = {"document_metadata": {"organization_name": "EmptyAssessCorp"}}

        # Excel
        with pytest.raises(FinOpsMissingCriticalDataError) as exc_xls:
            export_finops_assessment_spreadsheet(
                output_path=str(tmp_path / "org_only.xlsx"),
                data=org_only,
            )
        assert "at least one captured assessment section" in str(exc_xls.value)
        assert "information must be provided." in str(exc_xls.value)
        assert not (tmp_path / "org_only.xlsx").exists()

        # PowerPoint
        with pytest.raises(FinOpsMissingCriticalDataError) as exc_ppt:
            generate_finops_deck(org_only, process_name="EmptyAssessCorp")
        assert "at least one captured assessment section" in str(exc_ppt.value)
        assert "information must be provided." in str(exc_ppt.value)

        # Word
        json_file = tmp_path / "finops_data.json"
        json_file.write_text(json.dumps(org_only), encoding="utf-8")
        res = create_standard_doc_from_file("EmptyAssessCorp", schema_type="finops")
        assert res.startswith("ERROR:")
        assert "at least one captured assessment section" in res
        assert "information must be provided." in res
        assert list(tmp_path.glob("*.docx")) == []


# ---------------------------------------------------------------------------
# 2. Partial Assessment Data Tests (Single Domain Captured)
# ---------------------------------------------------------------------------


SINGLE_DOMAIN_PARTIAL_DATA = {
    "document_metadata": {
        "organization_name": "PartialCloud Ltd",
        "assessment_date": "2026-12-03",
    },
    "domains": {
        "rate_optimization": {
            "maturity": "Walk",
            "commitment_coverage_percentage": "68%",
            "findings": "1-year Compute Savings Plans cover 68% of steady-state compute.",
            "recommendations": "Layer 3-year commitments to lift coverage toward 80%.",
        }
    },
}

FABRICATED_DEFAULTS = (
    "$12.0M",
    "22% - 28%",
    "GAP-01",
    "REC-01",
    "Orphaned Storage Sweep",
    "Preventative Deny Policies",
    "13.8 / 20",
    "Walk (Emerging Run)",
    "6 Key Capabilities",
    "Automation (Avg 1.8/4)",
)


class TestPartialSingleDomainGeneration:
    def test_excel_only_includes_captured_domain_tabs_and_rows(self, tmp_path):
        out_xlsx = tmp_path / "partial_rate_only.xlsx"
        export_finops_assessment_spreadsheet(
            output_path=str(out_xlsx),
            data=SINGLE_DOMAIN_PARTIAL_DATA,
        )
        assert out_xlsx.is_file()
        wb = openpyxl.load_workbook(str(out_xlsx))

        # Only captured tabs should be present. "Cover Page" appears because
        # document_metadata.organization_name is captured above.
        assert wb.sheetnames == [
            "Cover Page",
            "Overview & Scope",
            "Optimize - Rates & Commit",
            "Maturity Scorecard & Grading",
            "Capability Weights & Config",
            "Visual Analytics & Results",
        ]

        # Cover Page has only Title, Organisation, Author, Version — no questions
        ws_cov = wb["Cover Page"]
        assert [ws_cov.cell(row=r, column=2).value for r in range(5, 9)] == [
            "Title",
            "Organisation",
            "Author",
            "Version",
        ]
        assert ws_cov.cell(row=6, column=3).value == "PartialCloud Ltd"
        assert ws_cov.cell(row=5, column=3).value is None
        assert ws_cov.cell(row=7, column=3).value is None
        assert ws_cov.cell(row=8, column=3).value is None

        # Overview tab has ONLY OV-01 (Organization Name) with Col D description and Col G answer
        ws_ov = wb["Overview & Scope"]
        assert ws_ov.cell(row=5, column=1).value == "OV-01"
        assert ws_ov.cell(row=5, column=4).value
        assert ws_ov.cell(row=5, column=7).value == "PartialCloud Ltd"
        assert ws_ov.cell(row=6, column=1).value is None

        # Optimize - Rates & Commit tab has ONLY OPT-RATE-01. This tab carries a leading
        # Capability column, so Description/Value/Evidence/Confidence are one column
        # right of their position on the 12-column tabs (e.g. Overview & Scope above).
        ws_ro = wb["Optimize - Rates & Commit"]
        assert ws_ro.cell(row=5, column=1).value == "OPT-RATE-01"
        assert ws_ro.cell(row=5, column=2).value == "Rate Optimization"
        assert ws_ro.cell(row=5, column=5).value
        assert ws_ro.cell(row=5, column=8).value == "68%"
        assert ws_ro.cell(row=6, column=1).value is None
        # Evidence & Confidence (Cols K & L) are not fabricated when not captured
        assert not ws_ro.cell(row=5, column=11).value
        assert not ws_ro.cell(row=5, column=12).value

        # Scorecard has ONLY CAP-005 (row 10) and COMPOSITE on row 11
        ws_sc = wb["Maturity Scorecard & Grading"]
        assert ws_sc.cell(row=10, column=1).value == "CAP-005"
        assert ws_sc.cell(row=11, column=1).value == "COMPOSITE"
        assert ws_sc["D5"].value == "=E11"
        assert "1-year Compute Savings Plans" in str(ws_sc.cell(row=10, column=7).value)
        assert "Layer 3-year commitments" in str(ws_sc.cell(row=10, column=8).value)
        # Col D derives from Col E and returns empty string (not fake "Crawl") when unassessed
        col_d_formula = str(ws_sc.cell(row=10, column=4).value)
        col_e_formula = str(ws_sc.cell(row=10, column=5).value)
        assert "ISNUMBER(E10)" in col_d_formula and col_d_formula.endswith(', "")')
        assert "COUNTIF('Optimize - Rates & Commit'!J5:J5" in col_e_formula and col_e_formula.endswith(', "")')

        # Visual Analytics has ONLY the 1 scorecard chart (no 5-Lens charts or dangling refs)
        ws_vis = wb["Visual Analytics & Results"]
        assert len(ws_vis._charts) == 1
        all_text = _xlsx_all_values(wb)
        assert "'5-Lens Assessment'" not in all_text
        for fabricated in FABRICATED_DEFAULTS:
            assert fabricated not in all_text

    def test_word_report_only_renders_captured_domain(self, tmp_path):
        json_file = tmp_path / "finops_data.json"
        json_file.write_text(json.dumps(SINGLE_DOMAIN_PARTIAL_DATA), encoding="utf-8")

        res = create_standard_doc_from_file("PartialCloud Ltd", schema_type="finops")
        assert res.startswith("SUCCESS:")
        docxs = list(tmp_path.glob("*.docx"))
        assert len(docxs) == 1

        doc = docx.Document(str(docxs[0]))
        headings = _docx_headings(doc)
        full_text = _docx_all_text(doc)

        # Captured domain is reported
        assert any("Rate Optimization" in h or "Optimize Cloud Usage & Cost" in h for h in headings)
        assert "PartialCloud Ltd" in full_text
        assert "68%" in full_text
        assert "1-year Compute Savings Plans" in full_text

        # Uncaptured sections are completely skipped
        assert not any("Executive Summary" in h for h in headings)
        assert not any("5-Lens" in h for h in headings)
        assert not any("Observations & Key Findings" in h for h in headings)
        assert not any("Actionable Recommendations" in h for h in headings)
        assert not any("Implementation Roadmap" in h for h in headings)
        assert not any("Adoption Playbook" in h for h in headings)
        assert not any("Glossary" in h for h in headings)
        assert "Not Evaluated" not in full_text
        for fabricated in FABRICATED_DEFAULTS:
            assert fabricated not in full_text

    def test_pptx_deck_only_renders_captured_slides_and_dynamic_agenda(self, tmp_path):
        deck_path = generate_finops_deck(SINGLE_DOMAIN_PARTIAL_DATA, process_name="PartialCloud Ltd")
        assert os.path.isfile(deck_path)

        prs = pptx.Presentation(deck_path)
        slide_texts = [_pptx_slide_text(s) for s in prs.slides]
        all_text = "\n".join(slide_texts)

        # Far fewer than 17 slides (only Cover, Agenda, Maturity Dashboard, Domain Evals, Weighting, Summary)
        assert 4 <= len(prs.slides) <= 8

        # Captured domain appears
        assert "PartialCloud Ltd" in slide_texts[0]
        assert "Rate & Commitment Coverage" in all_text
        assert "68%" in all_text

        # Uncaptured slides are skipped completely
        assert "Executive Summary" not in all_text
        assert "5-Lens Capability Assessment" not in all_text
        assert "Cloud Spend & Addressable Savings Bridge" not in all_text
        assert "Critical Risks, Vulnerabilities" not in all_text
        assert "Prioritized Recommendations" not in all_text
        assert "Phased Implementation Timeline" not in all_text
        assert "3-Stage Adoption Playbook" not in all_text

        # Dynamic agenda (Slide 2) does not mention skipped sections
        agenda_txt = slide_texts[1]
        assert "Executive Summary" not in agenda_txt
        assert "5-Lens" not in agenda_txt
        assert "Implementation Roadmap" not in agenda_txt

        for fabricated in FABRICATED_DEFAULTS:
            assert fabricated not in all_text


# ---------------------------------------------------------------------------
# 3. Partial Data: 5-Lens Only (No Domains / No Exec Summary / No Roadmap)
# ---------------------------------------------------------------------------


LENS_ONLY_PARTIAL_DATA = {
    "document_metadata": {"organization_name": "LensOnly Corp"},
    "lens_assessments": [
        {
            "date": "2026-12-03",
            "target_group": "Platform Engineering",
            "capability": "Allocation",
            "knowledge_target": 4,
            "process_target": 4,
            "metrics_target": 3,
            "adoption_target": 3,
            "automation_target": 3,
            "knowledge_current": 3,
            "process_current": 2,
            "metrics_current": 2,
            "adoption_current": 2,
            "automation_current": 1,
            "comments": "Tagging enforced in prod; dev still manual.",
        }
    ],
}


class TestPartialLensOnlyGeneration:
    def test_excel_lens_only_skips_scorecard_and_domain_tabs(self, tmp_path):
        out_xlsx = tmp_path / "lens_only.xlsx"
        export_finops_assessment_spreadsheet(output_path=str(out_xlsx), data=LENS_ONLY_PARTIAL_DATA)
        wb = openpyxl.load_workbook(str(out_xlsx))

        assert wb.sheetnames == [
            "Cover Page",
            "Overview & Scope",
            "5-Lens Rubric & Framework",
            "5-Lens Assessment",
            "Visual Analytics & Results",
        ]

        # 5-Lens Assessment has exactly 1 data row (row 5) + composite average on row 6
        ws_lens = wb["5-Lens Assessment"]
        assert ws_lens.cell(row=5, column=3).value == "Allocation"
        assert ws_lens.cell(row=6, column=1).value == "COMPOSITE AVERAGE"

        # Visual Analytics has ONLY the 3 5-Lens charts and zero references to Scorecard
        ws_vis = wb["Visual Analytics & Results"]
        assert len(ws_vis._charts) == 3
        all_text = _xlsx_all_values(wb)
        assert "'Maturity Scorecard & Grading'" not in all_text
        for fabricated in FABRICATED_DEFAULTS:
            assert fabricated not in all_text

    def test_word_and_pptx_lens_only_render_cleanly(self, tmp_path):
        # Word
        json_file = tmp_path / "finops_data.json"
        json_file.write_text(json.dumps(LENS_ONLY_PARTIAL_DATA), encoding="utf-8")
        res = create_standard_doc_from_file("LensOnly Corp", schema_type="finops")
        assert res.startswith("SUCCESS:")
        doc = docx.Document(str(next(tmp_path.glob("*.docx"))))
        doc_txt = _docx_all_text(doc)
        assert "Allocation" in doc_txt
        assert "Platform Engineering" in doc_txt
        for fabricated in FABRICATED_DEFAULTS:
            assert fabricated not in doc_txt

        # PowerPoint
        deck_path = generate_finops_deck(LENS_ONLY_PARTIAL_DATA, process_name="LensOnly Corp")
        prs = pptx.Presentation(deck_path)
        ppt_txt = "\n".join(_pptx_slide_text(s) for s in prs.slides)
        assert "5-Lens" in ppt_txt
        assert "Allocation" in ppt_txt
        assert "Core FinOps Domains" not in ppt_txt
        for fabricated in FABRICATED_DEFAULTS:
            assert fabricated not in ppt_txt


# ---------------------------------------------------------------------------
# 4. Blank Questionnaire Template Hygiene
# ---------------------------------------------------------------------------


def test_blank_template_has_no_fabricated_kpi_or_crawl_defaults(tmp_path):
    out_xlsx = tmp_path / "blank_template.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(out_xlsx), blank_template=True)
    wb = openpyxl.load_workbook(str(out_xlsx))

    assert len(wb.sheetnames) == 14
    all_text = _xlsx_all_values(wb)
    for fabricated in ("13.8 / 20", "Walk (Emerging Run)", "6 Key Capabilities", "Automation (Avg 1.8/4)"):
        assert fabricated not in all_text

    # Scorecard Col D derives from Col E (COUNTIF average) and never defaults empty cells to "Crawl"
    ws_sc = wb["Maturity Scorecard & Grading"]
    for row in range(10, 18):
        col_d = str(ws_sc.cell(row=row, column=4).value)
        col_e = str(ws_sc.cell(row=row, column=5).value)
        assert f"ISNUMBER(E{row})" in col_d and col_d.endswith(', "")')
        assert "COUNTIF(" in col_e and col_e.endswith(', "")')

    # Visual Analytics Section 2 references exactly 8 scorecard rows (rows 52..59 -> Scorecard 10..17), never row 18/19
    ws_vis = wb["Visual Analytics & Results"]
    sec2_formulas = [str(ws_vis.cell(row=r, column=1).value or "") for r in range(52, 62)]
    assert "='Maturity Scorecard & Grading'!B17" in sec2_formulas
    assert "='Maturity Scorecard & Grading'!B18" not in sec2_formulas
    assert "='Maturity Scorecard & Grading'!B19" not in sec2_formulas
