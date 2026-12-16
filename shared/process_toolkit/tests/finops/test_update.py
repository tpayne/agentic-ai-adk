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


def test_update_finops_assessment_from_chat_results_and_regenerates_all_assets(tmp_path):
    from process_toolkit import paths
    from process_toolkit.docgen.edge_inference import generate_clean_diagram
    from process_toolkit.schema.finops_json import load_finops_template, persist_final_finops_json

    old_out = paths.OUTPUT_DIR
    paths.OUTPUT_DIR = str(tmp_path)
    try:
        # 1. Verify edge_inference safely skips finops instead of generating a stray process diagram
        skip_msg = generate_clean_diagram(schema_type="finops")
        assert skip_msg.startswith("SKIPPED:")

        # 2. Seed baseline FinOps assessment
        seed = load_finops_template()
        seed["document_metadata"]["organization_name"] = "Contoso Cloud Ops"
        seed["domains"]["cost_allocation_and_metadata"]["allocation_percentage"] = "70%"
        seed["domains"]["rate_optimization"]["commitment_coverage_percentage"] = "50%"
        assert persist_final_finops_json(seed).startswith("SUCCESS:")

        # 3. Record structured chat results (capabilities, 5-Lens scores, findings, recommendations,
        #    accepted objective ratings, scope exclusion) and regenerate Word + PowerPoint + Excel
        res = update_finops_assessment(
            update_request="Record interview results for Rate Optimization and Cost Allocation and regenerate all assets",
            capability_updates=[
                {
                    "capability": "Rate Optimization",
                    "current_score": 3.4,
                    "target_score": 4.2,
                    "confidence": "High",
                    "evidence_source": "Azure Reservation Portal Walkthrough",
                }
            ],
            lens_updates=[
                {
                    "capability": "Cost Allocation",
                    "target_group": "Cloud Engineering",
                    "knowledge": 3,
                    "process": 2,
                    "metrics": 3,
                    "adoption": 2,
                    "automation": 1,
                }
            ],
            findings_to_add=[
                {
                    "title": "Non-prod tagging policy unenforced",
                    "description": "Dev/test subscriptions lack Azure Policy deny rules.",
                    "severity": "High",
                }
            ],
            recommendations_to_add=[
                {
                    "title": "Enforce mandatory cost-center tags in CI/CD",
                    "priority": "P1",
                    "effort": "Medium",
                    "impact": "High",
                }
            ],
            apply_suggested_ratings=True,
            interview_notes="Observed 74% commitment coverage and 82% allocation in portal.",
            exclude_areas=["sustainability"],
            regenerate_report=True,
            regenerate_deck=True,
            regenerate_spreadsheet=True,
        )

        assert res["status"] == "SUCCESS"
        assert res["json_updated"] is True
        assert res["report_path"] and res["report_path"].startswith("SUCCESS:")
        assert res["deck_path"] and os.path.isfile(res["deck_path"]) and res["deck_path"].endswith(".pptx")
        assert res["spreadsheet_path"] and os.path.isfile(res["spreadsheet_path"])
        assert "sustainability" in (res["scope_filter_summary"] or {}).get("removed_domains", [])

        # Confirm persisted JSON reflects all chat-derived updates
        saved = load_master_finops_json()
        assert any(c.get("capability") == "Rate Optimization" and c.get("current_score") == 3.4 for c in saved["capabilities"])
        lens_row = next(r for r in saved["lens_assessments"] if r["capability"] == "Cost Allocation")
        assert lens_row["current_lenses"]["total"] == 11
        assert len(saved["observations_and_findings"]) == 1
        assert len(saved["actionable_recommendations"]) == 1
        assert "sustainability" not in saved["domains"]

        # Confirm deduplication when same finding/recommendation is submitted again
        res_dup = update_finops_assessment(
            update_request="Re-confirm finding",
            findings_to_add=[{"title": "Non-prod tagging policy unenforced", "severity": "Critical"}],
            regenerate_report=False,
            regenerate_spreadsheet=False,
        )
        assert res_dup["status"] == "SUCCESS"
        saved2 = load_master_finops_json()
        assert len(saved2["observations_and_findings"]) == 1
        assert saved2["observations_and_findings"][0]["severity"] == "Critical"
    finally:
        paths.OUTPUT_DIR = old_out
