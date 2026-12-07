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
    assert "Capability Weights & Config" in wb.sheetnames


def test_update_finops_assessment_custom_weights_and_presets(tmp_path):
    from process_toolkit.schema.finops_json import load_finops_template, persist_final_finops_json

    sheet_file = tmp_path / "weighted_questionnaire.xlsx"

    # Seed an existing minimal assessment baseline before adjusting weights
    seed = load_finops_template()
    seed["document_metadata"]["organization_name"] = "Meridian Financial Group"
    seed["domains"]["cost_allocation_and_metadata"]["allocation_percentage"] = "72%"
    seed["domains"]["cost_allocation_and_metadata"]["maturity"] = "Walk"
    seed["domains"]["rate_optimization"]["commitment_coverage_percentage"] = "58%"
    seed["domains"]["rate_optimization"]["maturity"] = "Walk"
    assert persist_final_finops_json(seed).startswith("SUCCESS:")

    # 1. Apply named preset via natural language
    res_preset = update_finops_assessment(
        update_request="Apply regulated banking weights for this financial services assessment",
        regenerate_report=False,
        regenerate_spreadsheet=True,
        spreadsheet_output_path=str(sheet_file),
    )
    assert res_preset["status"] == "SUCCESS"
    assert "capability_weights" in res_preset["updated_fields"]
    assert "weights_note" in res_preset
    data = load_master_finops_json()
    assert data["capability_weights"]["preset"] == "regulated_banking"
    assert abs(sum(data["capability_weights"]["domain_weights"].values()) - 100.0) < 0.2
    assert data["capability_weights"]["domain_weights"]["manage_finops_practice"] == pytest.approx(30.0, abs=0.5)

    # 2. Customize specific capability weights via NL (including legacy 2024 alias -> 2026 canonical name)
    res_custom = update_finops_assessment(
        update_request="Set Rate Optimization weight to 25% and Cloud Sustainability weight to 0%",
        regenerate_report=False,
        regenerate_spreadsheet=True,
        spreadsheet_output_path=str(sheet_file),
    )
    assert res_custom["status"] == "SUCCESS"
    data2 = load_master_finops_json()
    cw = data2["capability_weights"]
    assert cw["is_custom"] is True
    assert cw["capability_weights"]["Sustainability"] == 0.0
    assert cw["capability_weights"]["Rate Optimization"] > 15.0
    assert abs(sum(cw["capability_weights"].values()) - 100.0) < 0.2

    # 3. Verify updated custom weights appear in regenerated Excel workbook
    wb = openpyxl.load_workbook(str(sheet_file))
    ws_w = wb["Capability Weights & Config"]
    cap_map = {ws_w.cell(row=r, column=2).value: ws_w.cell(row=r, column=4).value for r in range(11, 33)}
    assert cap_map["Sustainability"] == 0.0
    assert cap_map["Rate Optimization"] > 0.15


def test_update_finops_assessment_rejects_blank_uninitialized_state(tmp_path):
    res = update_finops_assessment(
        update_request="Apply regulated banking weights",
        regenerate_report=False,
        regenerate_spreadsheet=False,
    )
    assert res["status"] == "ERROR"
    assert res["json_updated"] is False
    assert "organization_name" in res["message"]


def test_update_finops_assessment_parses_weights_and_metric_in_same_sentence():
    from process_toolkit.schema.finops_json import load_finops_template, persist_final_finops_json

    seed = load_finops_template()
    seed["document_metadata"]["organization_name"] = "Northwind Cloud Logistics"
    seed["domains"]["rate_optimization"]["commitment_coverage_percentage"] = "44%"
    seed["domains"]["rate_optimization"]["maturity"] = "Crawl"
    assert persist_final_finops_json(seed).startswith("SUCCESS:")

    res = update_finops_assessment(
        update_request="Apply regulated banking weights to our FinOps assessment and update commitment coverage to 72%.",
        regenerate_report=False,
        regenerate_spreadsheet=False,
    )
    assert res["status"] == "SUCCESS"
    assert "capability_weights" in res["updated_fields"]
    assert "domains.rate_optimization.commitment_coverage_percentage" in res["updated_fields"]

    saved = load_master_finops_json()
    assert saved["capability_weights"]["preset"] == "regulated_banking"
    assert saved["domains"]["rate_optimization"]["commitment_coverage_percentage"] == "72%"
    assert saved["domains"]["rate_optimization"]["maturity"] == "Walk"


def test_recalculate_maturities_prefers_observed_over_claimed_metric():
    from process_toolkit.finops.update import _recalculate_maturities_and_score
    from process_toolkit.schema.finops_json import load_finops_template

    data = load_finops_template()
    data["document_metadata"]["organization_name"] = "Northwind Cloud Logistics"
    data["domains"]["cost_allocation_and_metadata"]["allocation_percentage"] = (
        "85% (Claimed) vs 67.5% (Observed in FOCUS CSV)"
    )
    data["domains"]["rate_optimization"]["commitment_coverage_percentage"] = (
        "75% (Claimed) vs 44.0% (Observed in FOCUS CSV)"
    )

    _recalculate_maturities_and_score(data)
    assert data["domains"]["cost_allocation_and_metadata"]["maturity"] == "Walk"
    assert data["domains"]["rate_optimization"]["maturity"] == "Crawl"
