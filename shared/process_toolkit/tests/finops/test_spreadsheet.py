import os
import re
from urllib.parse import urlparse
import openpyxl
import pytest

from process_toolkit.finops.spreadsheet import (
    QUESTIONNAIRE_TABS,
    export_finops_assessment_spreadsheet,
    import_finops_assessment_spreadsheet,
)


def test_export_finops_assessment_spreadsheet_creates_valid_xlsx(tmp_path):
    output_file = tmp_path / "finops_questionnaire.xlsx"
    result_path = export_finops_assessment_spreadsheet(output_path=str(output_file))

    assert os.path.isfile(result_path)
    assert os.path.getsize(result_path) > 0

    wb = openpyxl.load_workbook(result_path)

    # Check Cover Page + all 7 question tabs + 5-lens + scorecard + weights + instructions + visual analytics exist in order
    expected_tabs = (
        ["Cover Page"]
        + [tab["title"] for tab in QUESTIONNAIRE_TABS]
        + [
            "5-Lens Rubric & Framework",
            "5-Lens Assessment",
            "Maturity Scorecard & Grading",
            "Capability Weights & Config",
            "Instructions & Framework",
            "Visual Analytics & Results",
        ]
    )
    assert wb.sheetnames == expected_tabs

    # Verify Visual Analytics & Results is the last tab in the workbook
    assert wb.sheetnames[-1] == "Visual Analytics & Results"

    # Verify Visual Analytics tab has 4 charts and KPI cards
    ws_vis = wb["Visual Analytics & Results"]
    assert "FINOPS FOUNDATION ASSESSMENT RESULTS & VISUAL ANALYTICS" in str(ws_vis["A1"].value)
    assert len(ws_vis._charts) == 4
    chart_titles = [str(ch.title) for ch in ws_vis._charts]
    assert any("Capability Scores: Current vs. Target" in t for t in chart_titles)
    assert any("Relative Gap" in t for t in chart_titles)
    assert any("5-Lens Orthogonal Profile" in t for t in chart_titles)
    assert any("Domain Composite Maturity Scores" in t for t in chart_titles)

    # Verify 5-Lens Assessment tab exists and has official super-headers & formulas
    ws_lens = wb["5-Lens Assessment"]
    assert "FINOPS FOUNDATION 5-LENS" in str(ws_lens["A1"].value)
    assert ws_lens.cell(row=3, column=1).value == "STEP 1: TARGET GROUP & CAPABILITY"
    assert ws_lens.cell(row=4, column=1).value == "Date"
    assert ws_lens.cell(row=4, column=2).value == "Target Group"
    assert ws_lens.cell(row=4, column=3).value == "Target Capability Scope"
    assert ws_lens.cell(row=4, column=4).value == "Knowledge (Target)"
    assert ws_lens.cell(row=4, column=14).value == "Current Score (0-20)"
    assert ws_lens.cell(row=4, column=16).value == "Relative to Target (Gap)"
    assert str(ws_lens.cell(row=5, column=14).value).startswith("=IF")

    # Verify 5-Lens Rubric & Framework tab exists with definitions and 22 capabilities
    ws_rubric = wb["5-Lens Rubric & Framework"]
    assert "5-LENS ASSESSMENT MODEL" in str(ws_rubric["A1"].value)
    assert ws_rubric.cell(row=50, column=1).value == "Allocation"

    # Verify Overview & Scope tab (12 columns including Col D Question Description & Intent)
    ws_ov = wb["Overview & Scope"]
    assert "ASSESSMENT OVERVIEW" in str(ws_ov["A1"].value)
    assert ws_ov.cell(row=4, column=1).value == "ID"
    assert ws_ov.cell(row=4, column=2).value == "Capability Topic"
    assert ws_ov.cell(row=4, column=3).value == "Granular Measurable Question"
    assert ws_ov.cell(row=4, column=4).value == "Question Description & Intent"
    assert ws_ov.cell(row=4, column=5).value == "Unit / Measurement Type"
    assert "Benchmark Guidance" in str(ws_ov.cell(row=4, column=6).value)
    assert "Client Metric" in str(ws_ov.cell(row=4, column=7).value)
    assert ws_ov.cell(row=4, column=8).value == "Normalized Value"
    assert ws_ov.cell(row=4, column=9).value == "Current Maturity"
    assert "Evidence" in str(ws_ov.cell(row=4, column=10).value)
    assert ws_ov.cell(row=4, column=11).value == "Data Confidence"
    assert "Scope" in str(ws_ov.cell(row=4, column=12).value)
    assert ws_ov.cell(row=4, column=13).value is None

    assert ws_ov.cell(row=5, column=1).value == "OV-01"
    assert "Organization Legal Name" in str(ws_ov.cell(row=5, column=2).value)
    assert len(str(ws_ov.cell(row=5, column=4).value or "").strip()) > 15

    # Verify Understand Usage & Cost tab (has a leading Capability column; UUC-01 is
    # still row 5 since "Allocation" sorts first and UUC-01 was already first within it)
    ws_uuc = wb["Understand Usage & Cost"]
    assert "UNDERSTAND USAGE & COST" in str(ws_uuc["A1"].value)
    assert ws_uuc.cell(row=5, column=1).value == "UUC-01"
    assert ws_uuc.cell(row=5, column=2).value == "Allocation"
    assert "Direct Cost Center Allocation Rate" in str(ws_uuc.cell(row=5, column=3).value)

    # Verify Optimize - Rates & Commit tab. Rows are grouped/sorted by Capability, and
    # "Licensing & SaaS" (OPT-RATE-05, OPT-RATE-08, OPT-RATE-09) sorts before
    # "Rate Optimization" (OPT-RATE-01..), so OPT-RATE-05 is row 5 and OPT-RATE-01 is row 8.
    ws_ro = wb["Optimize - Rates & Commit"]
    assert "RATES & COMMITMENT" in str(ws_ro["A1"].value)
    assert ws_ro.cell(row=5, column=1).value == "OPT-RATE-05"
    assert ws_ro.cell(row=5, column=2).value == "Licensing & SaaS"
    assert ws_ro.cell(row=6, column=1).value == "OPT-RATE-08"
    assert ws_ro.cell(row=6, column=2).value == "Licensing & SaaS"
    assert ws_ro.cell(row=7, column=1).value == "OPT-RATE-09"
    assert ws_ro.cell(row=7, column=2).value == "Licensing & SaaS"
    assert ws_ro.cell(row=8, column=1).value == "OPT-RATE-01"
    assert ws_ro.cell(row=8, column=2).value == "Rate Optimization"
    assert "Current Compute Commitment Coverage" in str(ws_ro.cell(row=8, column=3).value)

    # Verify CC BY 4.0 attribution & non-endorsement footnote on Tab 1 and every sheet's print footer
    ov_texts = [str(c.value or "") for row in ws_ov.iter_rows() for c in row]
    assert any(
        "CC BY 4.0" in t
        and any(
            urlparse(u).scheme == "https" and urlparse(u).hostname == "www.finops.org"
            for u in re.findall(r"https?://[^\s)\"']+", t)
        )
        and "not affiliated with, endorsed by, or certified by the FinOps Foundation" in t
        for t in ov_texts
    )
    for sheet in wb.worksheets:
        assert "CC BY 4.0" in (sheet.oddFooter.left.text or "")
        assert "not FinOps Foundation-endorsed" in (sheet.oddFooter.left.text or "")
        for row in sheet.iter_rows():
            for cell in row:
                assert "Official FinOps Foundation" not in str(cell.value or "")

    # Verify Optimize - Network, Data, AI tab (Architecting & Workload Placement)
    ws_tech = wb["Optimize - Network, Data, AI"]
    assert "NETWORK, DATA SERVICES & AI" in str(ws_tech["A1"].value)
    assert ws_tech.cell(row=5, column=1).value == "OPT-TECH-01"
    assert ws_tech.cell(row=5, column=2).value == "Architecting & Workload Placement"
    assert "Egress" in str(ws_tech.cell(row=5, column=3).value)

    # Verify Maturity Scorecard & Grading tab
    ws_score = wb["Maturity Scorecard & Grading"]
    assert "FINOPS MATURITY ASSESSMENT SCORECARD" in str(ws_score["A1"].value)
    assert "OVERALL FINOPS MATURITY" in str(ws_score["A4"].value)
    assert ws_score.cell(row=9, column=1).value == "ID"
    assert ws_score.cell(row=9, column=2).value == "FinOps Capability Domain"
    assert ws_score.cell(row=10, column=1).value == "CAP-001"
    assert "Understand Usage & Cost" in str(ws_score.cell(row=10, column=2).value)
    assert ws_score.cell(row=18, column=1).value == "COMPOSITE"

    # Verify Instructions tab
    ws_inst = wb["Instructions & Framework"]
    assert "STEP-BY-STEP" in str(ws_inst["A1"].value)

    # Verify DataValidation dropdowns on domain worksheets
    assert len(ws_uuc.data_validations.dataValidation) >= 2
    assert len(ws_ro.data_validations.dataValidation) >= 2
    assert len(ws_score.data_validations.dataValidation) >= 1

    # Verify N/A is in the maturity dropdown list
    uuc_mat_dv = [dv for dv in ws_uuc.data_validations.dataValidation if "Crawl" in dv.formula1][0]
    assert "N/A" in uuc_mat_dv.formula1

    # Verify Data Confidence dropdown list
    uuc_conf_dv = [dv for dv in ws_uuc.data_validations.dataValidation if "High" in dv.formula1][0]
    assert "Medium" in uuc_conf_dv.formula1

    # Verify autopopulate formulas in Column H (Normalized) and Column I (Maturity) on the
    # 12-column Overview tab, and the equivalent Column I/J on the 13-column UUC tab
    assert str(ws_ov.cell(row=5, column=9).value) == '="N/A"'
    assert str(ws_uuc.cell(row=5, column=10).value).startswith("=IF")
    assert str(ws_uuc.cell(row=5, column=9).value).startswith("=IF")

    # Verify conditional formatting rules on domain and scorecard sheets
    assert len(ws_uuc.conditional_formatting) > 0
    assert len(ws_score.conditional_formatting) >= 2

    # Verify word wrap is enabled across all 12 columns on the Overview tab (no Capability column)
    for col in range(1, 13):
        cell = ws_ov.cell(row=5, column=col)
        assert cell.alignment is not None
        assert cell.alignment.wrap_text is True, f"Cell at row 5, col {col} does not have wrap_text=True"

    # Verify word wrap is enabled across all 13 columns on the UUC tab (has a Capability column)
    for col in range(1, 14):
        cell = ws_uuc.cell(row=5, column=col)
        assert cell.alignment is not None
        assert cell.alignment.wrap_text is True, f"Cell at row 5, col {col} does not have wrap_text=True"


def test_import_finops_assessment_spreadsheet_populates_json(tmp_path):
    output_file = tmp_path / "finops_questionnaire.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(output_file))

    # Simulate client filling in questions across multiple tabs
    wb = openpyxl.load_workbook(str(output_file))

    def _set_by_id(ws, qid: str, answer: str, maturity: str | None = None):
        # Column positions shift by 1 on tabs with a leading Capability column
        # (detected dynamically here via the header row, rather than assumed).
        has_cap_col = ws.cell(row=4, column=2).value == "Capability"
        offset = 1 if has_cap_col else 0
        answer_col, maturity_col = 7 + offset, 9 + offset
        for r in range(5, ws.max_row + 1):
            if str(ws.cell(row=r, column=1).value or "").strip() == qid:
                ws.cell(row=r, column=answer_col, value=answer)
                if maturity is not None:
                    ws.cell(row=r, column=maturity_col, value=maturity)
                return
        raise AssertionError(f"Question ID {qid} not found on sheet {ws.title}")

    # 1. Fill Overview & Scope
    ws_ov = wb["Overview & Scope"]
    _set_by_id(ws_ov, "OV-01", "Acme HyperScale Logistics")
    _set_by_id(ws_ov, "OV-04", "$18,500,000")

    # 2. Fill Understand Usage & Cost (includes AI spend attribution under Allocation)
    ws_uuc = wb["Understand Usage & Cost"]
    _set_by_id(ws_uuc, "UUC-01", "85%", maturity="Walk")
    _set_by_id(ws_uuc, "UUC-03", "CostCenter, Environment, Owner, ApplicationID")
    _set_by_id(ws_uuc, "UUC-04", "Cloud Policy Deny (SCPs/Azure Policy)")
    _set_by_id(ws_uuc, "OPT-TECH-03", "Per-Model / Per-Feature Token Attribution")

    # 3. Fill Optimize - Rates & Commit
    ws_ro = wb["Optimize - Rates & Commit"]
    _set_by_id(ws_ro, "OPT-RATE-01", "82%", maturity="Walk")
    _set_by_id(ws_ro, "OPT-RATE-02", "96%")

    # 4. Fill Optimize - Workload & Waste
    ws_wo = wb["Optimize - Workload & Waste"]
    _set_by_id(ws_wo, "OPT-WORK-02", "18%")
    _set_by_id(ws_wo, "OPT-WORK-04", "142 unattached disks")

    # 5. Fill Optimize - Network, Data, AI
    ws_tech = wb["Optimize - Network, Data, AI"]
    _set_by_id(ws_tech, "OPT-TECH-01", "7.5%")

    # 6. Fill one real row of the 5-Lens Assessment tab -- this tab is
    # never auto-populated with sample data (see spreadsheet.py's own
    # comment on why that was removed), so a real import test must supply
    # its own row directly.
    ws_lens = wb["5-Lens Assessment"]
    ws_lens.cell(row=5, column=1, value="2026-11-28")
    ws_lens.cell(row=5, column=2, value="Engineering")
    ws_lens.cell(row=5, column=3, value="Rate Optimization")
    for col, val in ((4, "3"), (5, "3"), (6, "2"), (7, "2"), (8, "2")):
        ws_lens.cell(row=5, column=col, value=val)
    for col, val in ((9, "2"), (10, "2"), (11, "1"), (12, "1"), (13, "0")):
        ws_lens.cell(row=5, column=col, value=val)
    ws_lens.cell(row=5, column=20, value="Commitment coverage at 82%; renewal strategy in place.")

    wb.save(str(output_file))

    # Import completed spreadsheet
    result = import_finops_assessment_spreadsheet(file_path=str(output_file), persist=False)

    assert result["status"] == "SUCCESS"
    assert result["extracted_fields_count"] >= 7
    assert len(result["tabs_scanned"]) >= 7

    data = result["data"]
    # Verify metadata & overview fields
    assert data["document_metadata"]["organization_name"] == "Acme HyperScale Logistics"
    assert data["executive_summary"]["annual_cloud_spend_estimate"] == "$18,500,000"

    # Verify v2 schema and framework metadata
    assert data["schema_version"] == "2.0.0"
    assert data["framework_version"] == "FinOps Framework 2026"
    assert data["focus_version"] == "FOCUS 1.1"
    assert "Cloud Infrastructure" in data["scopes"]
    assert len(data["capabilities"]) > 0
    assert "lens_assessments" in data
    assert len(data["lens_assessments"]) > 0
    assert data["lens_assessments"][0]["capability"] == "Rate Optimization"

    # Verify domain fields
    assert data["domains"]["cost_allocation_and_metadata"]["allocation_percentage"] == "85%"
    assert data["domains"]["cost_allocation_and_metadata"]["maturity"] == "Walk"
    assert data["domains"]["rate_optimization"]["commitment_coverage_percentage"] == "82%"
    assert data["domains"]["rate_optimization"]["commitment_utilization_percentage"] == "96%"
    assert data["domains"]["rate_optimization"]["maturity"] == "Walk"
    assert data["domains"]["workload_optimization"]["average_cpu_utilization"] == "18%"

    # Verify network and AI fields
    assert data["domains"]["network_and_data_transfer"]["egress_spend_percentage"] == "7.5%"
    assert data["domains"]["ai_and_data_platforms"]["ai_spend_tracking_granularity"] == "Per-Model / Per-Feature Token Attribution"

    # Verify calculated executive summary and maturity score
    assert "maturity_score" in data["executive_summary"]
    assert isinstance(data["executive_summary"]["maturity_score"], (int, float))
    assert data["executive_summary"]["overall_maturity"] in ("Crawl", "Walk", "Run")


def test_spreadsheet_configurable_weights_roundtrip(tmp_path):
    output_file = tmp_path / "weighted_questionnaire.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(output_file))

    wb = openpyxl.load_workbook(str(output_file))

    # Verify Scorecard weighting columns (I, J, K) and weighted composite formula in E18
    ws_score = wb["Maturity Scorecard & Grading"]
    assert "Weight" in str(ws_score.cell(row=9, column=9).value)
    assert "Effective" in str(ws_score.cell(row=9, column=10).value)
    assert "Weighted" in str(ws_score.cell(row=9, column=11).value)
    assert ws_score.cell(row=10, column=9).value == pytest.approx(0.15, abs=0.001)
    assert "SUM(K10:K17)" in str(ws_score.cell(row=18, column=5).value)
    assert str(ws_score["D5"].value) == "=E18"

    # Verify Capability Weights & Config tab lists all 22 capabilities summing to 100%
    ws_w = wb["Capability Weights & Config"]
    cap_rows = [ws_w.cell(row=r, column=2).value for r in range(11, 33)]
    assert len(cap_rows) == 22
    assert "Rate Optimization" in cap_rows
    assert "Sustainability" in cap_rows

    # Simulate assessor customizing weights in Excel:
    # Set Rate Optimization to 25% (0.25) and Sustainability to 0% (0.0)
    for r in range(11, 33):
        if ws_w.cell(row=r, column=2).value == "Rate Optimization":
            ws_w.cell(row=r, column=4, value=0.25)
        elif ws_w.cell(row=r, column=2).value == "Sustainability":
            ws_w.cell(row=r, column=4, value=0.0)

    # Also customize Scorecard CAP-005 (Rate Optimization, Row 14) to 30%
    ws_score.cell(row=14, column=9, value=0.30)
    wb.save(str(output_file))

    res = import_finops_assessment_spreadsheet(file_path=str(output_file), persist=False)
    assert res["status"] == "SUCCESS"
    cw = res["data"]["capability_weights"]
    assert cw["is_custom"] is True
    assert cw["capability_weights"]["Sustainability"] == 0.0
    assert cw["capability_weights"]["Rate Optimization"] > 20.0
    assert abs(sum(cw["capability_weights"].values()) - 100.0) < 0.2
    assert cw["scorecard_area_weights"]["CAP-005"] > 20.0
    assert abs(sum(cw["scorecard_area_weights"].values()) - 100.0) < 0.2


def test_visual_analytics_last_tab_embeds_slide_deck_dashboards_for_populated_only(tmp_path):
    import json
    from pathlib import Path

    # 1. Blank template: 4 native charts, 0 static dashboard PNGs
    blank_path = tmp_path / "blank.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(blank_path), blank_template=True)
    wb_blank = openpyxl.load_workbook(str(blank_path))
    assert wb_blank.sheetnames[-1] == "Visual Analytics & Results"
    ws_blank = wb_blank["Visual Analytics & Results"]
    assert len(ws_blank._charts) == 4
    assert len(ws_blank._images) == 0

    # 2. Partial populated assessment (only rate_optimization captured):
    #    embeds ONLY visuals backed by captured data (no 5-Lens, ROI, Waterfall, or Playbook)
    partial_data = {
        "document_metadata": {"organization_name": "Partial FinOps Co"},
        "domains": {
            "rate_optimization": {
                "commitment_coverage_percentage": "72%",
                "maturity": "Walk",
            }
        },
    }
    partial_path = tmp_path / "partial.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(partial_path), data=partial_data)
    wb_partial = openpyxl.load_workbook(str(partial_path))
    assert wb_partial.sheetnames[-1] == "Visual Analytics & Results"
    ws_partial = wb_partial["Visual Analytics & Results"]
    assert len(ws_partial._images) >= 2
    partial_text = "\n".join(
        str(c.value) for row in ws_partial.iter_rows() for c in row if c.value is not None
    )
    assert "EXECUTIVE DASHBOARD GRAPHICS (SLIDE-DECK VISUAL ANALYTICS)" in partial_text
    assert "FinOps Foundation 4-Domain Maturity Dashboard" in partial_text
    assert "5-Lens Orthogonal Radar Dashboard" not in partial_text
    assert "ROI vs. Effort Matrix" not in partial_text
    assert "Spend & Savings Bridge Waterfall" not in partial_text
    assert "Adoption & OCM Playbook Dashboard" not in partial_text

    # 3. Full populated assessment (canonical FinOps example):
    #    embeds the full set of slide-deck executive dashboard graphics on the last tab
    example_json = (
        Path(__file__).resolve().parents[4]
        / "samples"
        / "GCP"
        / "ProcessEngineering"
        / "examples"
        / "FinOps"
        / "finops_data.json"
    )
    full_data = json.loads(example_json.read_text(encoding="utf-8"))
    full_path = tmp_path / "full.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(full_path), data=full_data)
    wb_full = openpyxl.load_workbook(str(full_path))
    assert wb_full.sheetnames[-1] == "Visual Analytics & Results"
    ws_full = wb_full["Visual Analytics & Results"]
    assert len(ws_full._images) >= 6
    full_text = "\n".join(
        str(c.value) for row in ws_full.iter_rows() for c in row if c.value is not None
    )
    assert "Executive Maturity Overview vs. Peer Benchmark" in full_text
    assert "FinOps Foundation 4-Domain Maturity Dashboard" in full_text
    assert "Scoring Methodology & Capability Weighting Model" in full_text
    assert "Annual Cloud Spend & Savings Bridge Waterfall" in full_text
    assert "FinOps Foundation 5-Lens Orthogonal Radar Dashboard" in full_text
    assert "Prioritized Recommendations ROI vs. Effort Matrix" in full_text
    assert "CC BY 4.0" in full_text


def test_questionnaire_col_d_descriptions_and_new_questions_roundtrip(tmp_path):
    """Verifies plain-English descriptions on every question, all 22 requested
    rewrites/splits/additions, dynamic Scorecard cross-sheet references, and full round-trip import."""
    out_file = tmp_path / "finops_enhanced.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(out_file), blank_template=True)
    wb = openpyxl.load_workbook(str(out_file))

    # 1. Every single question across all tabs has a non-empty description, found by its
    # ID (rows are grouped/sorted by Capability on tabs with an inserted leading column)
    seen_ids = {}
    for tab in QUESTIONNAIRE_TABS:
        ws = wb[tab["title"]]
        has_cap_col = bool(tab.get("has_capability_column"))
        offset = 1 if has_cap_col else 0
        question_col, desc_col, answer_col = 3 + offset, 4 + offset, 7 + offset
        assert ws.cell(row=4, column=desc_col).value == "Question Description & Intent"

        id_to_row = {
            str(ws.cell(row=r, column=1).value): r
            for r in range(5, 5 + len(tab["items"]))
        }
        for item in tab["items"]:
            qid = item["id"]
            idx = id_to_row[qid]
            q_text = str(ws.cell(row=idx, column=question_col).value or "")
            desc = str(ws.cell(row=idx, column=desc_col).value or "").strip()
            assert len(desc) >= 20, f"Question {qid} on {tab['title']} has empty/too-short description"
            seen_ids[qid] = (tab["title"], idx, q_text, desc, answer_col)

    # 2. Verify all new & split question IDs exist and rewrites contain plain-English terms
    expected_new_ids = [
        "UUC-10A", "UUC-10B", "UUC-11A", "UUC-11B", "UUC-11C", "UUC-11D",
        "QBV-01B", "QBV-02B", "QBV-04B", "QBV-09",
        "OPT-WORK-08", "OPT-WORK-09",
        "OPT-TECH-06", "OPT-TECH-07",
        "MGT-01B", "MGT-05B", "MGT-06B",
    ]
    for nid in expected_new_ids:
        assert nid in seen_ids, f"Missing newly added/split question {nid}"

    # Spot-check rewritten plain-English wording
    assert "FinOps Open Cost and Usage Specification" in seen_ids["UUC-07"][2] or "FinOps Open Cost" in seen_ids["UUC-07"][3]
    assert "3 months" in seen_ids["QBV-03"][2].lower() or "12 months" in seen_ids["QBV-03"][2].lower()
    assert "reserved instance" in seen_ids["OPT-RATE-02"][2].lower() or "savings plan" in seen_ids["OPT-RATE-02"][2].lower()
    assert "staggered" in seen_ids["OPT-RATE-04"][2].lower()
    assert "laddering" not in seen_ids["OPT-RATE-04"][2].lower()
    assert "byol" in seen_ids["OPT-RATE-05"][2].lower() or "bring your own" in seen_ids["OPT-RATE-05"][2].lower()
    assert "focp" not in seen_ids["MGT-03"][2].lower()

    # 3. Verify all 8 Scorecard rows aggregate multi-question Column J ranges via COUNTIF
    # in Col E (Score 1-5) and derive Col D (Current Maturity) from E{row}
    ws_sc = wb["Maturity Scorecard & Grading"]
    for sc_row in range(10, 18):
        mat_formula = str(ws_sc.cell(row=sc_row, column=4).value or "")
        score_formula = str(ws_sc.cell(row=sc_row, column=5).value or "")
        assert f"ISNUMBER(E{sc_row})" in mat_formula, f"Scorecard row {sc_row} Col D should derive from E{sc_row}: {mat_formula}"
        assert "COUNTIF(" in score_formula, f"Scorecard row {sc_row} Col E should average via COUNTIF: {score_formula}"
        assert "!J" in score_formula, f"Scorecard row {sc_row} Col E does not reference Column J: {score_formula}"
        assert "!H" not in score_formula, f"Scorecard row {sc_row} has stale Column H ref: {score_formula}"
        assert "!I" not in score_formula, f"Scorecard row {sc_row} has stale Column I ref: {score_formula}"

    # 4. Fill in answers for all new/split questions and verify round-trip import into JSON
    new_answers = {
        "OV-01": "Meridian Cloud Services",
        "UUC-10A": "Standards Defined & Grouped (Business/Ops/Security)",
        "UUC-10B": "Automated Proportional Allocation Rules",
        "UUC-11A": "Direct CSP Billing Access (Full)",
        "UUC-11B": "Resource-Level Granular Billing Data",
        "UUC-11C": "Direct CSP Relationship (No Reseller)",
        "UUC-11D": "Near Real-Time / Multiple Times Daily",
        "QBV-01B": "Cost per customer, Cost per API call, Cost per workload",
        "QBV-02B": "Monitored + Influence Decisions + Management Reporting",
        "QBV-04B": "Historical Spend + Business Forecasts + Project Plans + Seasonal Factors",
        "QBV-09": "Automated Enforcement / Prevention Controls",
        "OPT-WORK-08": "Intelligent Tiering / Lifecycle Optimization",
        "OPT-WORK-09": "Automated Predictive Autoscaling",
        "OPT-TECH-06": "Managed-First Cloud Strategy",
        "OPT-TECH-07": "Standardized TCO & Cost-Driven Review",
        "MGT-01B": "Dedicated FinOps Team / CoE",
        "MGT-05B": "Automated Approval Controls / FinOps Gate",
        "MGT-06B": "Strict Allowlist & Denylist Guardrails (SCP/Azure Policy/Org Policy)",
    }
    for qid, val in new_answers.items():
        tab_title, row_idx, _, _, answer_col = seen_ids[qid]
        wb[tab_title].cell(row=row_idx, column=answer_col, value=val)
    wb.save(str(out_file))

    res = import_finops_assessment_spreadsheet(file_path=str(out_file), persist=False, seed_from_baseline=False)
    assert res["status"] == "SUCCESS"
    domains = res["data"]["domains"]
    assert domains["cost_allocation_and_metadata"]["non_taggable_cost_handling"] == "Automated Proportional Allocation Rules"
    assert domains["cost_allocation_and_metadata"]["billing_data_granularity"] == "Resource-Level Granular Billing Data"
    assert domains["cost_allocation_and_metadata"]["reseller_cmsp_control"] == "Direct CSP Relationship (No Reseller)"
    assert domains["cost_allocation_and_metadata"]["billing_data_latency"] == "Near Real-Time / Multiple Times Daily"
    assert "Cost per API call" in domains["unit_economics_and_kpis"]["additional_unit_metrics"]
    assert domains["unit_economics_and_kpis"]["cost_metrics_governance_and_usage"] == "Monitored + Influence Decisions + Management Reporting"
    assert "Seasonal Factors" in domains["budgeting_and_forecasting"]["forecast_driver_inputs"]
    assert domains["budgeting_and_forecasting"]["budget_governance_controls"] == "Automated Enforcement / Prevention Controls"
    assert domains["workload_optimization"]["storage_lifecycle_policies"] == "Intelligent Tiering / Lifecycle Optimization"
    assert domains["workload_optimization"]["autoscaling_adoption"] == "Automated Predictive Autoscaling"
    assert domains["ai_and_data_platforms"]["managed_vs_self_hosted_data_services"] == "Managed-First Cloud Strategy"
    assert domains["ai_and_data_platforms"]["managed_vs_hosted_cost_governance"] == "Standardized TCO & Cost-Driven Review"
    assert domains["organizational_governance_and_culture"]["dedicated_finops_function_status"] == "Dedicated FinOps Team / CoE"
    assert domains["organizational_governance_and_culture"]["deployment_cost_approval_model"] == "Automated Approval Controls / FinOps Gate"
    assert domains["organizational_governance_and_culture"]["service_allowlist_denylist_guardrails"] == "Strict Allowlist & Denylist Guardrails (SCP/Azure Policy/Org Policy)"


def test_legacy_11_column_spreadsheet_import_backwards_compatibility():
    """Ensures legacy 11-column FinOps spreadsheets (without Col D Description) still import cleanly."""
    from pathlib import Path

    legacy_xlsx = (
        Path(__file__).resolve().parents[4]
        / "samples"
        / "GCP"
        / "ProcessEngineering"
        / "examples"
        / "TestSamples"
        / "FinOps"
        / "Northwind_Cloud_Baseline"
        / "05_FinOps_Questionnaire_Partial.xlsx"
    )
    assert legacy_xlsx.is_file()
    res = import_finops_assessment_spreadsheet(file_path=str(legacy_xlsx), persist=False, seed_from_baseline=False)
    assert res["status"] == "SUCCESS"
    assert res["extracted_fields_count"] > 0
    assert res["data"]["document_metadata"]["organization_name"]


AFFECTED_CAPABILITY_TABS = [
    "Understand Usage & Cost",
    "Quantify Business Value",
    "Manage FinOps Practice",
    "Optimize - Rates & Commit",
    "Optimize - Workload & Waste",
    "Optimize - Network, Data, AI",
]


def test_capability_column_present_grouped_and_sorted_on_six_tabs(tmp_path):
    """Verifies the leading Capability column exists only on the 6 flagged tabs, every
    item has a non-empty capability drawn from the 22 named Capabilities, rows are
    grouped/sorted by capability within each tab, and unaffected tabs stay 12-column."""
    out_file = tmp_path / "capability_column.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(out_file), blank_template=True)
    wb = openpyxl.load_workbook(str(out_file))

    tabs_by_title = {tab["title"]: tab for tab in QUESTIONNAIRE_TABS}

    for title in AFFECTED_CAPABILITY_TABS:
        tab = tabs_by_title[title]
        assert tab.get("has_capability_column") is True
        ws = wb[title]
        assert ws.cell(row=4, column=2).value == "Capability"
        assert ws.cell(row=4, column=3).value == "Capability Topic"

        row_caps = [
            ws.cell(row=r, column=2).value
            for r in range(5, 5 + len(tab["items"]))
        ]
        assert all(cap for cap in row_caps), f"{title} has a row with an empty Capability"
        assert row_caps == sorted(row_caps), f"{title} rows are not sorted by Capability: {row_caps}"

        # Every item's own declared capability matches what was actually rendered
        declared_caps = {item.get("capability") for item in tab["items"]}
        assert declared_caps == set(row_caps)

    # Unaffected question tab (Overview & Scope) stays plain 12-column, no Capability column
    ov_tab = tabs_by_title["Overview & Scope"]
    assert not ov_tab.get("has_capability_column")
    ws_ov = wb["Overview & Scope"]
    assert ws_ov.cell(row=4, column=2).value == "Capability Topic"

    # Cover Page is a simple 4-field executive cover sheet (not in QUESTIONNAIRE_TABS)
    assert "Cover Page" not in tabs_by_title
    ws_cov = wb["Cover Page"]
    assert [ws_cov.cell(row=r, column=2).value for r in range(5, 9)] == [
        "Title",
        "Organisation",
        "Author",
        "Version",
    ]
    assert ws_cov.cell(row=4, column=1).value is None


def test_capability_column_maturity_and_normalized_formulas_use_shifted_columns(tmp_path):
    """Verifies Normalized Value / Current Maturity formulas on the 6 Capability-column
    tabs reference the shifted Columns I/J (not the standard H/I), for both the
    choice/text-based maturity_formula items and the numeric generator-function items."""
    out_file = tmp_path / "capability_formulas.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(out_file), blank_template=True)
    wb = openpyxl.load_workbook(str(out_file))

    ws_uuc = wb["Understand Usage & Cost"]
    for r in range(5, 5 + len(next(t for t in QUESTIONNAIRE_TABS if t["title"] == "Understand Usage & Cost")["items"])):
        norm_formula = str(ws_uuc.cell(row=r, column=9).value or "")
        mat_formula = str(ws_uuc.cell(row=r, column=10).value or "")
        if norm_formula.startswith("=IF"):
            assert "H" + str(r) in norm_formula, f"row {r} normalized formula should read Col H: {norm_formula}"
        if mat_formula.startswith("=IF"):
            assert "I" + str(r) in mat_formula, f"row {r} maturity formula should read Col I: {mat_formula}"
            assert "H" + str(r) not in mat_formula, f"row {r} maturity formula has a stale Col H ref: {mat_formula}"

    # Optimize - Rates & Commit uses the numeric _pct_formula/_pct_lower_formula generators
    # for several items -- confirm those also got shifted to norm_col="I", not left at "H".
    ws_ro = wb["Optimize - Rates & Commit"]
    tab_ro = next(t for t in QUESTIONNAIRE_TABS if t["title"] == "Optimize - Rates & Commit")
    id_to_row = {
        str(ws_ro.cell(row=r, column=1).value): r
        for r in range(5, 5 + len(tab_ro["items"]))
    }
    for item in tab_ro["items"]:
        if "{row}" not in item.get("maturity_formula", ""):
            continue
        r = id_to_row[item["id"]]
        mat_formula = str(ws_ro.cell(row=r, column=10).value or "")
        assert f"I{r}" in mat_formula, f"{item['id']} maturity formula should read Col I: {mat_formula}"
        assert f"H{r}" not in mat_formula, f"{item['id']} maturity formula has a stale Col H ref: {mat_formula}"


def test_cover_page_layout_roundtrip_subbanners_and_13col_fallback(tmp_path):
    """Verifies:
    1. Cover Page is Tab 1 with only Title, Organisation, Author, Version (no questions)
       and round-trips cleanly into document_metadata without polluting capabilities.
    2. Row 2 sub-banner column letters match actual Row 4 headers on every question tab.
    3. Instructions tab references match the 14-worksheet tab numbers and ordering.
    4. 13-column import fallback reads Col H even when 'Client Metric' header is renamed,
       and captures the Capability name on imported capability entries.
    """
    out_file = tmp_path / "cover_and_subbanners.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(out_file), blank_template=True)
    wb = openpyxl.load_workbook(str(out_file))

    # 1. Exact tab ordering: Cover Page first, Manage FinOps Practice before the 3 Optimize tabs
    assert wb.sheetnames[0] == "Cover Page"
    assert wb.sheetnames[1] == "Overview & Scope"
    assert wb.sheetnames.index("Manage FinOps Practice") < wb.sheetnames.index("Optimize - Rates & Commit")

    # 2. Row 2 sub-banner column letters must match actual Row 4 headers on ALL question tabs
    for tab in QUESTIONNAIRE_TABS:
        ws = wb[tab["title"]]
        sub = str(ws["A2"].value or "")
        col_headers = {
            openpyxl.utils.get_column_letter(c): str(ws.cell(row=4, column=c).value or "")
            for c in range(1, ws.max_column + 1)
        }
        matches = list(re.finditer(r"Column ([A-Z]+) \('([^']+)'\)", sub))
        assert len(matches) == 3, f"Expected 3 column refs in sub-banner on {tab['title']}: {sub}"
        for m in matches:
            col_letter, col_label = m.group(1), m.group(2)
            assert col_label in col_headers.get(col_letter, ""), (
                f"Sub-banner mismatch on {tab['title']}: Column {col_letter} says {col_label!r} "
                f"but Row 4 has {col_headers.get(col_letter)!r}"
            )

    # 3. Instructions tab references updated 14-worksheet tab numbers
    ws_inst = wb["Instructions & Framework"]
    inst_text = "\n".join(str(c.value or "") for row in ws_inst.iter_rows() for c in row)
    assert "Tabs 1-2" in inst_text
    assert "Tabs 3-8" in inst_text
    assert "Tab 9" in inst_text
    assert "Tab 10" in inst_text
    assert "Tabs 11-12" in inst_text

    # 4. Fill Cover Page fields + a 13-col question whose 'Client Metric' header is renamed
    ws_cov = wb["Cover Page"]
    ws_cov.cell(row=5, column=3, value="Meridian Cloud FinOps Maturity Assessment")
    ws_cov.cell(row=6, column=3, value="Meridian Cloud Corp")
    ws_cov.cell(row=7, column=3, value="Alex Gray")
    ws_cov.cell(row=8, column=3, value="1.2")

    ws_uuc = wb["Understand Usage & Cost"]
    ws_uuc.cell(row=4, column=8, value="Response Value")  # simulate renamed answer header -> triggers fallback
    for r in range(5, ws_uuc.max_row + 1):
        if str(ws_uuc.cell(row=r, column=1).value or "").strip() == "UUC-01":
            ws_uuc.cell(row=r, column=8, value="88%")
            break

    wb.save(str(out_file))

    res = import_finops_assessment_spreadsheet(file_path=str(out_file), persist=False, seed_from_baseline=False)
    assert res["status"] == "SUCCESS"
    meta = res["data"]["document_metadata"]
    assert meta["title"] == "Meridian Cloud FinOps Maturity Assessment"
    assert meta["organization_name"] == "Meridian Cloud Corp"
    assert meta["assessor"] == "Alex Gray"
    assert meta["version"] == "1.2"
    # Cover Page must not pollute capabilities list
    assert not any(c.get("domain") == "Cover Page" for c in res["data"]["capabilities"])
    # 13-column fallback must read Col 8 ('88%') and record the Capability name
    assert res["data"]["domains"]["cost_allocation_and_metadata"]["allocation_percentage"] == "88%"
    uuc01_caps = [c for c in res["data"]["capabilities"] if c.get("id") == "UUC-01"]
    assert uuc01_caps and uuc01_caps[0].get("capability") == "Allocation"


def test_2026_framework_capabilities_domain_alignment_and_instructions_note(tmp_path):
    """Validates strict 2026 FinOps Foundation Framework alignment:
    - All 22 capabilities in FINOPS_CAPABILITIES_2026 match DOMAIN_TO_CAPABILITIES (names & domains).
    - Every question on the 6 domain tabs uses a canonical 2026 capability belonging to that tab's domain.
    - Instructions tab includes an explicit FinOps Framework 2026 Standard note.
    """
    from process_toolkit.finops.spreadsheet import FINOPS_CAPABILITIES_2026
    from process_toolkit.finops.weights import DOMAIN_TO_CAPABILITIES, DEFAULT_CAPABILITY_WEIGHTS

    domain_names = {
        "understand_usage_and_cost": "Understand Usage & Cost",
        "quantify_business_value": "Quantify Business Value",
        "optimize_usage_and_cost": "Optimize Usage & Cost",
        "manage_finops_practice": "Manage the FinOps Practice",
    }
    cap_to_domain = {
        cap: domain_names[dom_key]
        for dom_key, caps in DOMAIN_TO_CAPABILITIES.items()
        for cap in caps
    }

    assert {c["capability"] for c in FINOPS_CAPABILITIES_2026} == set(DEFAULT_CAPABILITY_WEIGHTS)
    for entry in FINOPS_CAPABILITIES_2026:
        assert entry["domain"] == cap_to_domain[entry["capability"]]

    for tab in QUESTIONNAIRE_TABS:
        if not tab.get("has_capability_column"):
            continue
        for item in tab["items"]:
            cap = item["capability"]
            assert cap in cap_to_domain, f"Non-2026 capability {cap!r} on {item['id']}"
            assert cap_to_domain[cap] == tab["domain"], (
                f"{item['id']} on {tab['title']} has capability {cap!r} (belongs to {cap_to_domain[cap]!r})"
            )

    out_file = tmp_path / "framework_2026.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(out_file), blank_template=True)
    wb = openpyxl.load_workbook(str(out_file))
    ws_inst = wb["Instructions & Framework"]
    inst_text = "\n".join(str(c.value or "") for row in ws_inst.iter_rows() for c in row)
    assert "FinOps Framework 2026 Standard" in inst_text
    assert "Usage Optimization" in inst_text
    assert "Architecting & Workload Placement" in inst_text
    assert "Governance, Policy & Risk" in inst_text
    assert "Executive Strategy Alignment" in inst_text


def test_scorecard_multi_question_averaging_and_2026_additions(tmp_path):
    """Verifies:
    1. All 8 new SaaS, multi-cloud commercial, AI/GPU, and TBM questions exist on the right
       tabs/capabilities (including Reporting & Analytics) with Excel-safe dropdowns (<255 chars, no commas).
    2. Maturity Scorecard Col E averages multi-cell Column J ranges per CAP area (not single proxies).
    3. Multi-question Python import averaging prevents a single 'Run' anchor from masking 'Crawl' answers.
    4. 'Not Applicable' answers on AI/SaaS/BYOL questions evaluate to N/A and do not penalize domain maturity.
    """
    out_file = tmp_path / "finops_multi_avg.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(out_file), blank_template=True)
    wb = openpyxl.load_workbook(str(out_file))

    # 1. Verify Excel DataValidation safety across all choice-based questions (<255 chars, no internal commas)
    for tab in QUESTIONNAIRE_TABS:
        for item in tab["items"]:
            choices = item.get("choices") or []
            if choices:
                for ch in choices:
                    assert "," not in ch, f"{item['id']} choice contains comma that splits Excel dropdown: {ch!r}"
                joined = ",".join(c.replace('"', "").replace("'", "") for c in choices)
                assert len(joined) < 255, f"{item['id']} dropdown exceeds Excel 255-char limit ({len(joined)} chars)"

    # 2. Verify all 8 new questions and their exact tab & capability assignments
    expected_additions = {
        "UUC-12": ("Understand Usage & Cost", "Reporting & Analytics"),
        "OPT-RATE-08": ("Optimize - Rates & Commit", "Licensing & SaaS"),
        "OPT-RATE-09": ("Optimize - Rates & Commit", "Licensing & SaaS"),
        "OPT-RATE-10": ("Optimize - Rates & Commit", "Rate Optimization"),
        "OPT-RATE-11": ("Optimize - Rates & Commit", "Rate Optimization"),
        "OPT-RATE-12": ("Optimize - Rates & Commit", "Rate Optimization"),
        "OPT-WORK-10": ("Optimize - Workload & Waste", "Usage Optimization"),
        "OPT-TECH-08": ("Optimize - Network, Data, AI", "Architecting & Workload Placement"),
    }
    row_lookup = {}
    for qid, (tab_title, exp_cap) in expected_additions.items():
        ws = wb[tab_title]
        found = None
        for r in range(5, ws.max_row + 1):
            if str(ws.cell(row=r, column=1).value or "").strip() == qid:
                found = r
                assert ws.cell(row=r, column=2).value == exp_cap
                break
        assert found is not None, f"Expected new question {qid} on {tab_title}"
        row_lookup[qid] = (tab_title, found)

    # 3. Verify every Scorecard area aggregates multiple rows (not a single proxy cell)
    ws_sc = wb["Maturity Scorecard & Grading"]
    for sc_row in range(10, 18):
        score_f = str(ws_sc.cell(row=sc_row, column=5).value or "")
        ranges = re.findall(r"!J(\d+):J(\d+)", score_f)
        assert ranges, f"Row {sc_row} missing Column J ranges: {score_f}"
        total_cells = sum(int(end) - int(start) + 1 for start, end in ranges)
        # Every CAP area has at least 4 scored questions
        assert total_cells >= 4, f"Row {sc_row} only aggregates {total_cells} cells: {score_f}"

    # 4. Verify multi-question averaging on import: 1 Run anchor + 3 Crawl siblings -> Crawl (2.25)
    def _set(ws, qid: str, val: str):
        has_cap = ws.cell(row=4, column=2).value == "Capability"
        ans_col = 8 if has_cap else 7
        for r in range(5, ws.max_row + 1):
            if str(ws.cell(row=r, column=1).value or "").strip() == qid:
                ws.cell(row=r, column=ans_col, value=val)
                return
        raise AssertionError(f"{qid} not found on {ws.title}")

    _set(wb["Overview & Scope"], "OV-01", "Averaged FinOps Corp")
    ws_uuc = wb["Understand Usage & Cost"]
    _set(ws_uuc, "UUC-01", "95%")  # Run (4.5)
    _set(ws_uuc, "UUC-02", "40%")  # Crawl (1.5)
    _set(ws_uuc, "UUC-04", "No Enforcement")  # Crawl (1.5)
    _set(ws_uuc, "UUC-08", "Not Allocated")  # Crawl (1.5)
    _set(ws_uuc, "UUC-12", "No Business / Application Portfolio Mapping")  # Crawl (1.5)
    # Mark all AI questions Not Applicable -> must NOT produce Crawl for ai_and_data_platforms
    _set(ws_uuc, "OPT-TECH-03", "Not Applicable (No Material AI / GPU Workloads)")
    _set(wb["Quantify Business Value"], "OPT-TECH-04", "Not Applicable (No Material AI / LLM Workloads)")
    _set(wb["Optimize - Workload & Waste"], "OPT-WORK-10", "Not Applicable (No Material GPU / AI Compute)")
    _set(wb["Optimize - Network, Data, AI"], "OPT-TECH-08", "Not Applicable (No Material AI / LLM Workloads)")
    # Fill new SaaS & commercial questions
    ws_ro = wb["Optimize - Rates & Commit"]
    _set(ws_ro, "OPT-RATE-08", "Automated SaaS Spend Ingestion & BU Chargeback")
    _set(ws_ro, "OPT-RATE-09", "Automated Monthly Usage Tracking & Seat Reclamation")
    _set(ws_ro, "OPT-RATE-10", "Automated Monthly Burn-Down Forecast & Renewal Modeling")
    _set(ws_ro, "OPT-RATE-11", "Formal Marketplace Policy Integrated with Commit Strategy")
    _set(ws_ro, "OPT-RATE-12", "Centralized Shared Scope with Full Contract Flexibility")
    wb.save(str(out_file))

    res = import_finops_assessment_spreadsheet(file_path=str(out_file), persist=False, seed_from_baseline=False)
    assert res["status"] == "SUCCESS"
    domains = res["data"]["domains"]
    # 1 Run (4.5) + 4 Crawl (1.5*4) = 10.5 / 5 = 2.10 -> Crawl (NOT Run from UUC-01 alone!)
    assert domains["cost_allocation_and_metadata"]["maturity"] == "Crawl"
    assert domains["cost_allocation_and_metadata"]["tbm_product_pnl_mapping"] == "No Business / Application Portfolio Mapping"
    # Rate optimization: all 5 new SaaS/commercial answers are Run -> Run
    assert domains["rate_optimization"]["maturity"] == "Run"
    assert domains["rate_optimization"]["saas_spend_allocation"] == "Automated SaaS Spend Ingestion & BU Chargeback"
    assert domains["rate_optimization"]["enterprise_commit_drawdown"] == "Automated Monthly Burn-Down Forecast & Renewal Modeling"
    assert domains["rate_optimization"]["marketplace_spend_governance"] == "Formal Marketplace Policy Integrated with Commit Strategy"
    assert domains["rate_optimization"]["commitment_ownership_and_contract_model"] == "Centralized Shared Scope with Full Contract Flexibility"
    # All AI items were N/A -> ai_and_data_platforms maturity must NOT be set to Crawl
    assert domains["ai_and_data_platforms"].get("maturity", "") == ""
    ai_caps = [c for c in res["data"]["capabilities"] if c["id"] in ("OPT-TECH-03", "OPT-TECH-04", "OPT-WORK-10", "OPT-TECH-08")]
    assert len(ai_caps) == 4
    assert all(c["maturity_level"] == "N/A" and c["score"] is None for c in ai_caps)





