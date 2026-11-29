import os
import openpyxl
import pytest

from process_toolkit.finops.update import update_finops_assessment
from process_toolkit.schema.finops_json import load_master_finops_json


def test_update_finops_assessment_applies_changes_and_regenerates_artifacts(tmp_path):
    sheet_file = tmp_path / "updated_questionnaire.xlsx"

    # Call update_finops_assessment with specific metric requests
    res = update_finops_assessment(
        update_request="Increase commitment coverage to 86%, allocation to 92%, and company name to CyberDyne Systems",
        field_updates={"domains.budgeting_and_forecasting.historical_variance_percentage": "4.2%"},
        regenerate_report=False,  # Skip docx build in unit test for speed
        regenerate_spreadsheet=True,
        spreadsheet_output_path=str(sheet_file),
    )

    assert res["status"] == "SUCCESS"
    assert res["json_updated"] is True
    assert "domains.rate_optimization.commitment_coverage_percentage" in res["updated_fields"]
    assert "domains.cost_allocation_and_metadata.allocation_percentage" in res["updated_fields"]
    assert "document_metadata.organization_name" in res["updated_fields"]
    assert "domains.budgeting_and_forecasting.historical_variance_percentage" in res["updated_fields"]

    # Verify updated JSON data
    data = load_master_finops_json()
    assert data["document_metadata"]["organization_name"] == "CyberDyne Systems"
    assert data["domains"]["rate_optimization"]["commitment_coverage_percentage"] == "86%"
    assert data["domains"]["rate_optimization"]["maturity"] == "Run"
    assert data["domains"]["cost_allocation_and_metadata"]["allocation_percentage"] == "92%"
    assert data["domains"]["cost_allocation_and_metadata"]["maturity"] == "Run"
    assert data["domains"]["budgeting_and_forecasting"]["historical_variance_percentage"] == "4.2%"
    assert data["domains"]["budgeting_and_forecasting"]["maturity"] == "Run"
    assert data["executive_summary"]["overall_maturity"] in ("Run", "Walk")

    # Verify spreadsheet was regenerated
    assert os.path.isfile(str(sheet_file))
    wb = openpyxl.load_workbook(str(sheet_file))
    assert "Understand Usage & Cost" in wb.sheetnames
    assert "Maturity Scorecard & Grading" in wb.sheetnames
