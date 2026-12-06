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

    # Check that all 7 domain tabs + 5-lens tabs + scorecard + weights + instructions + visual analytics exist
    expected_tabs = (
        [tab["title"] for tab in QUESTIONNAIRE_TABS]
        + [
            "5-Lens Rubric & Framework",
            "5-Lens Assessment",
            "Maturity Scorecard & Grading",
            "Capability Weights & Config",
            "Instructions & Framework",
            "Visual Analytics & Results",
        ]
    )
    for tab_title in expected_tabs:
        assert tab_title in wb.sheetnames, f"Tab '{tab_title}' not found in workbook"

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

    # Verify Overview & Scope tab (11 columns)
    ws_ov = wb["Overview & Scope"]
    assert "ASSESSMENT OVERVIEW" in str(ws_ov["A1"].value)
    assert ws_ov.cell(row=4, column=1).value == "ID"
    assert ws_ov.cell(row=4, column=2).value == "Capability Topic"
    assert ws_ov.cell(row=4, column=3).value == "Granular Measurable Question"
    assert ws_ov.cell(row=4, column=4).value == "Unit / Measurement Type"
    assert "Benchmark Guidance" in str(ws_ov.cell(row=4, column=5).value)
    assert "Client Metric" in str(ws_ov.cell(row=4, column=6).value)
    assert ws_ov.cell(row=4, column=7).value == "Normalized Value"
    assert ws_ov.cell(row=4, column=8).value == "Current Maturity"
    assert "Evidence" in str(ws_ov.cell(row=4, column=9).value)
    assert ws_ov.cell(row=4, column=10).value == "Data Confidence"
    assert "Scope" in str(ws_ov.cell(row=4, column=11).value)
    assert ws_ov.cell(row=4, column=12).value is None

    assert ws_ov.cell(row=5, column=1).value == "OV-01"
    assert "Organization Legal Name" in str(ws_ov.cell(row=5, column=2).value)

    # Verify Understand Usage & Cost tab
    ws_uuc = wb["Understand Usage & Cost"]
    assert "UNDERSTAND USAGE & COST" in str(ws_uuc["A1"].value)
    assert ws_uuc.cell(row=5, column=1).value == "UUC-01"
    assert "Direct Cost Center Allocation Rate" in str(ws_uuc.cell(row=5, column=2).value)

    # Verify Optimize - Rates & Commit tab
    ws_ro = wb["Optimize - Rates & Commit"]
    assert "RATES & COMMITMENT" in str(ws_ro["A1"].value)
    assert ws_ro.cell(row=5, column=1).value == "OPT-RATE-01"
    assert "Current Compute Commitment Coverage" in str(ws_ro.cell(row=5, column=2).value)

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

    # Verify Optimize - Network, Data, AI tab
    ws_tech = wb["Optimize - Network, Data, AI"]
    assert "NETWORK, AI & DATA" in str(ws_tech["A1"].value)
    assert ws_tech.cell(row=5, column=1).value == "OPT-TECH-01"
    assert "Egress" in str(ws_tech.cell(row=5, column=2).value)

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

    # Verify autopopulate formulas in Column G (Normalized) and Column H (Maturity)
    assert str(ws_ov.cell(row=5, column=8).value) == '="N/A"'
    assert str(ws_uuc.cell(row=5, column=8).value).startswith("=IF")
    assert str(ws_uuc.cell(row=5, column=7).value).startswith("=IF")

    # Verify conditional formatting rules on domain and scorecard sheets
    assert len(ws_uuc.conditional_formatting) > 0
    assert len(ws_score.conditional_formatting) >= 2

    # Verify word wrap is enabled across all columns
    for col in range(1, 12):
        cell = ws_uuc.cell(row=5, column=col)
        assert cell.alignment is not None
        assert cell.alignment.wrap_text is True, f"Cell at row 5, col {col} does not have wrap_text=True"


def test_import_finops_assessment_spreadsheet_populates_json(tmp_path):
    output_file = tmp_path / "finops_questionnaire.xlsx"
    export_finops_assessment_spreadsheet(output_path=str(output_file))

    # Simulate client filling in questions across multiple tabs
    wb = openpyxl.load_workbook(str(output_file))

    # 1. Fill Overview & Scope
    ws_ov = wb["Overview & Scope"]
    # Row 5 is OV-01: Organization Name (Col 6 is answer)
    ws_ov.cell(row=5, column=6, value="Acme HyperScale Logistics")
    # Row 8 is OV-04: Total Annual Cloud Spend
    ws_ov.cell(row=8, column=6, value="$18,500,000")

    # 2. Fill Understand Usage & Cost
    ws_uuc = wb["Understand Usage & Cost"]
    # Row 5 is UUC-01: Direct Allocation Rate
    ws_uuc.cell(row=5, column=6, value="85%")
    # Row 7 is UUC-03: Mandatory Tag Taxonomy Keys
    ws_uuc.cell(row=7, column=6, value="CostCenter, Environment, Owner, ApplicationID")
    # Row 8 is UUC-04: Automated Tagging Policy Enforcement
    ws_uuc.cell(row=8, column=6, value="Cloud Policy Deny (SCPs/Azure Policy)")
    ws_uuc.cell(row=5, column=8, value="Walk")

    # 3. Fill Optimize - Rates & Commit
    ws_ro = wb["Optimize - Rates & Commit"]
    # Row 5 is OPT-RATE-01: Commitment Coverage
    ws_ro.cell(row=5, column=6, value="82%")
    ws_ro.cell(row=5, column=8, value="Walk")
    # Row 6 is OPT-RATE-02: Commitment Utilization
    ws_ro.cell(row=6, column=6, value="96%")

    # 4. Fill Optimize - Workload & Waste
    ws_wo = wb["Optimize - Workload & Waste"]
    # Row 6 is OPT-WORK-02: Average CPU Utilization
    ws_wo.cell(row=6, column=6, value="18%")
    # Row 8 is OPT-WORK-04: Unattached Disks
    ws_wo.cell(row=8, column=6, value="142 unattached disks")

    # 5. Fill Optimize - Network, Data, AI
    ws_tech = wb["Optimize - Network, Data, AI"]
    # Row 5 is OPT-TECH-01: Egress Share
    ws_tech.cell(row=5, column=6, value="7.5%")
    # Row 7 is OPT-TECH-03: AI Spend Tracking
    ws_tech.cell(row=7, column=6, value="Per-Model / Per-Feature Token Attribution")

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
    assert "Cloud Sustainability" in cap_rows

    # Simulate assessor customizing weights in Excel:
    # Set Rate Optimization (Row 18) to 25% (0.25) and Cloud Sustainability (Row 19) to 0% (0.0)
    for r in range(11, 33):
        if ws_w.cell(row=r, column=2).value == "Rate Optimization":
            ws_w.cell(row=r, column=4, value=0.25)
        elif ws_w.cell(row=r, column=2).value == "Cloud Sustainability":
            ws_w.cell(row=r, column=4, value=0.0)

    # Also customize Scorecard CAP-005 (Rate Optimization, Row 14) to 30%
    ws_score.cell(row=14, column=9, value=0.30)
    wb.save(str(output_file))

    res = import_finops_assessment_spreadsheet(file_path=str(output_file), persist=False)
    assert res["status"] == "SUCCESS"
    cw = res["data"]["capability_weights"]
    assert cw["is_custom"] is True
    assert cw["capability_weights"]["Cloud Sustainability"] == 0.0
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

