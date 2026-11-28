import os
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

    # Check that all 7 domain tabs + 1 scorecard tab + 1 instructions tab exist
    expected_tabs = (
        [tab["title"] for tab in QUESTIONNAIRE_TABS]
        + ["Maturity Scorecard & Grading", "Instructions & Framework"]
    )
    for tab_title in expected_tabs:
        assert tab_title in wb.sheetnames, f"Tab '{tab_title}' not found in workbook"

    # Verify Overview & Scope tab
    ws_ov = wb["Overview & Scope"]
    assert "ASSESSMENT OVERVIEW" in str(ws_ov["A1"].value)
    assert ws_ov.cell(row=4, column=1).value == "ID"
    assert ws_ov.cell(row=4, column=3).value == "Granular Measurable Question"
    assert ws_ov.cell(row=4, column=4).value == "Unit / Measurement Type"
    assert "Client Metric" in str(ws_ov.cell(row=4, column=6).value)
    assert ws_ov.cell(row=5, column=1).value == "OV-01"
    assert "Organization Legal Name" in str(ws_ov.cell(row=5, column=2).value)

    # Verify Cost Allocation tab
    ws_ca = wb["Cost Allocation"]
    assert "COST ALLOCATION" in str(ws_ca["A1"].value)
    assert ws_ca.cell(row=5, column=1).value == "CA-01"
    assert "Direct Cost Center Allocation Rate" in str(ws_ca.cell(row=5, column=2).value)

    # Verify Rate Optimization tab
    ws_ro = wb["Rate Optimization"]
    assert "RATE OPTIMIZATION" in str(ws_ro["A1"].value)
    assert ws_ro.cell(row=5, column=1).value == "RO-01"
    assert "Current Compute Commitment Coverage" in str(ws_ro.cell(row=5, column=2).value)

    # Verify Maturity Scorecard & Grading tab
    ws_score = wb["Maturity Scorecard & Grading"]
    assert "FINOPS MATURITY ASSESSMENT SCORECARD" in str(ws_score["A1"].value)
    assert "OVERALL FINOPS MATURITY" in str(ws_score["A4"].value)
    assert ws_score.cell(row=13, column=1).value == "ID"
    assert ws_score.cell(row=13, column=2).value == "FinOps Capability Domain"
    assert ws_score.cell(row=14, column=1).value == "CAP-001"
    assert ws_score.cell(row=14, column=2).value == "Cost Allocation & Metadata"
    assert "GOOD" in str(ws_score.cell(row=24, column=6).value)

    # Verify Instructions tab
    ws_inst = wb["Instructions & Framework"]
    assert "FINOPS QUESTIONNAIRE REFERENCE GUIDE" in str(ws_inst["A1"].value)

    # Verify DataValidation dropdowns on domain worksheets
    assert len(ws_ca.data_validations.dataValidation) > 0
    assert len(ws_ro.data_validations.dataValidation) > 0
    assert len(ws_score.data_validations.dataValidation) >= 2

    # Verify N/A is in the maturity dropdown list
    ca_mat_dv = [dv for dv in ws_ca.data_validations.dataValidation if "Crawl" in dv.formula1][0]
    assert "N/A" in ca_mat_dv.formula1

    # Verify autopopulate formulas in Column G
    assert str(ws_ov.cell(row=5, column=7).value) == '="N/A"'
    assert str(ws_ca.cell(row=5, column=7).value).startswith("=IF")

    # Verify conditional formatting rules on domain and scorecard sheets
    assert len(ws_ca.conditional_formatting) > 0
    assert len(ws_score.conditional_formatting) >= 2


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

    # 2. Fill Cost Allocation
    ws_ca = wb["Cost Allocation"]
    # Row 5 is CA-01: Direct Allocation Rate
    ws_ca.cell(row=5, column=6, value="85%")
    # Row 7 is CA-03: Mandatory Tag Taxonomy Keys
    ws_ca.cell(row=7, column=6, value="CostCenter, Environment, Owner, ApplicationID")
    # Row 8 is CA-04: Automated Tagging Policy Enforcement
    ws_ca.cell(row=8, column=6, value="AWS SCPs & Azure Policy deny non-compliant resource creation")
    ws_ca.cell(row=5, column=7, value="Walk")

    # 3. Fill Rate Optimization
    ws_ro = wb["Rate Optimization"]
    # Row 5 is RO-01: Commitment Coverage
    ws_ro.cell(row=5, column=6, value="82%")
    ws_ro.cell(row=5, column=7, value="Walk")
    # Row 7 is RO-03: Commitment Utilization
    ws_ro.cell(row=7, column=6, value="96%")

    # 4. Fill Workload Optimization
    ws_wo = wb["Workload Optimization"]
    # Row 5 is WO-01: Average CPU Utilization
    ws_wo.cell(row=5, column=6, value="18%")
    # Row 9 is WO-05: Unattached Disks
    ws_wo.cell(row=9, column=6, value="142 unattached EBS/Managed Disks")

    wb.save(str(output_file))

    # Import completed spreadsheet
    result = import_finops_assessment_spreadsheet(file_path=str(output_file), persist=False)

    assert result["status"] == "SUCCESS"
    assert result["extracted_fields_count"] >= 7
    assert len(result["tabs_scanned"]) == 7

    data = result["data"]
    # Verify metadata & overview fields
    assert data["document_metadata"]["organization_name"] == "Acme HyperScale Logistics"
    assert data["executive_summary"]["annual_cloud_spend_estimate"] == "$18,500,000"

    # Verify domain fields
    assert data["domains"]["cost_allocation_and_metadata"]["allocation_percentage"] == "85%"
    assert data["domains"]["cost_allocation_and_metadata"]["maturity"] == "Walk"
    assert data["domains"]["rate_optimization"]["commitment_coverage_percentage"] == "82%"
    assert data["domains"]["rate_optimization"]["commitment_utilization_percentage"] == "96%"
    assert data["domains"]["rate_optimization"]["maturity"] == "Walk"
    assert data["domains"]["workload_optimization"]["average_cpu_utilization"] == "18%"
    assert data["domains"]["workload_optimization"]["unattached_disk_count"] == "142 unattached EBS/Managed Disks"

    # Verify calculated executive summary and maturity matrix
    assert "maturity_score" in data["executive_summary"]
    assert isinstance(data["executive_summary"]["maturity_score"], (int, float))
    assert data["executive_summary"]["overall_maturity"] in ("Crawl", "Walk", "Run")
