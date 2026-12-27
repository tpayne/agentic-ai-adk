"""Problems found in the live ITSM run, also checked for FinOps where both share the code."""

import copy
import json

import pytest

from process_toolkit.assessment.guards import drop_unknown_levels, record_self_assessment
from process_toolkit.feedback.iteration_feedback import save_iteration_feedback
from process_toolkit.finops.interview import record_finops_interview_response as record_finops
from process_toolkit.itsm_maturity.etl import etl_merge_itsm_maturity_extractions as merge
from process_toolkit.itsm_maturity.interview import next_itsm_maturity_assessment_question as next_question
from process_toolkit.itsm_maturity.interview import record_itsm_maturity_interview_response as record
from process_toolkit.itsm_maturity.simulation import simulate_itsm_maturity_impact
from process_toolkit.itsm_maturity.taxonomy import ITSM_PRACTICES, MATURITY_LEVELS
from process_toolkit.itsm_maturity.validation import suggest_itsm_maturity_rating, validate_itsm_maturity_consistency
from process_toolkit.schema.finops_json import diagnose_finops_missing_fields, load_master_finops_json, persist_authored_finops_json
from process_toolkit.schema.itsm_maturity_json import (
    diagnose_itsm_maturity_missing_fields, load_master_itsm_maturity_json, persist_authored_itsm_maturity_json,
)

INCIDENT = "P1 Major Incidents go through an informal Teams bridge with no fixed commander role; average P1 MTTR is around 88 minutes."
CMDB = "Not known -- nobody owns CMDB reconciliation today so I genuinely don't have an accuracy number."
SUPPLIER = "N/A -- we have no external MSPs or SIAM integration in scope for this assessment."
START = {
    "response_status": "start", "organization_name": "Meridian Health Networks",
    "scope_areas": ["Incident & Major Incident Response", "CMDB", "Supplier/SIAM & Security Ops"],
}
KPIS_ONLY = {
    "document_metadata": {"organization_name": "Apex"},
    "executive_summary": {"overall_maturity": "Basic", "maturity_score": 1.5, "annual_it_ops_spend_estimate": "$8.4M", "annual_ticket_volume": "88,000"},
    "operational_kpis": {
        "first_contact_resolution_percentage": "52%", "self_service_deflection_percentage": "19%", "change_failure_rate_percentage": "20%",
    },
}


def test_answers_go_to_their_own_question_even_when_the_start_was_lost(isolated_output_dir):
    first = record(answer_text=INCIDENT)
    assert first["recorded_step"] == "incident_ops" and "organization_name and scope_areas" in first["setup_note"]
    record(**START)  # the agent sets the interview up late; the answer is kept
    assert next_question()["next_question"]["step_id"] == "cmdb_asset"
    cmdb, supplier = record(answer_text=CMDB), record(answer_text=SUPPLIER, response_status="not_applicable")
    assert (cmdb["recorded_step"], supplier["recorded_step"], supplier["status"]) == ("cmdb_asset", "supplier_siam_security", "COMPLETE")
    assert "setup_note" not in supplier


def test_a_declined_topic_is_not_recorded_for_the_question_asked(isolated_output_dir):
    record(response_status="start", organization_name="Acme IT")
    result = record(answer_text=SUPPLIER, response_status="not_applicable")
    assert result["recorded_step"] == "supplier_siam_security" and "still open" in result["routing_note"]
    assert result["next_question"]["step_id"] == "volume_and_cost"


def test_organization_platform_and_baseline_come_from_plain_answers(isolated_output_dir):
    record(response_status="start")
    record(answer_text="Cascade Transit Authority, running Jira Service Management, please assess the full framework.")
    result = record(answer_text="About 40,000 tickets a year and $5M spend")
    saved = load_master_itsm_maturity_json()
    assert saved["document_metadata"]["organization_name"] == "Cascade Transit Authority"
    assert saved["executive_summary"]["primary_itsm_platform"] == "Jira Service Management"
    assert (saved["executive_summary"]["annual_ticket_volume"], saved["executive_summary"]["annual_it_ops_spend_estimate"]) == ("40,000", "$5M")
    assert result["question_text"].startswith("**Question 3 of 14: Incident")


@pytest.mark.parametrize("record_turn", [record, record_finops])
def test_an_answer_that_names_no_organization_is_not_saved_as_one(isolated_output_dir, record_turn):
    record_turn(response_status="start")
    assert record_turn(answer_text="it is all rather complicated and nobody has written any of it down so far")["status"] == "ORGANIZATION_NEEDED"


def test_finops_answers_go_to_their_own_question(isolated_output_dir):
    record_finops(response_status="start", organization_name="Acme Cloud")
    result = record_finops(answer_text="N/A -- we run no GPU or LLM workloads", response_status="not_applicable")
    assert result["recorded_step"] == "ai_and_data" and result["next_question"]["step_id"] == "spend_baseline"
    assert "executive_summary.annual_cloud_spend_estimate" in record_finops(answer_text="Roughly $12M, mostly Azure")["recorded_fields"]


def test_kpis_alone_rate_their_areas_and_drive_the_simulation(isolated_output_dir):
    result = merge([copy.deepcopy(KPIS_ONLY)])
    assert result["is_valid"], result["validation_issues"]
    assert "self_assessment" not in result["data"]["assessment_metadata"]  # "Basic" is no level of this framework
    rating = suggest_itsm_maturity_rating()
    assert {d["area_key"] for d in rating["domain_ratings"]} == {"service_desk_and_experience", "change_and_release"}
    assert rating["subjective_overall_rating"] is None
    assert simulate_itsm_maturity_impact()["projected_annual_savings"] > 0


@pytest.mark.parametrize("text, recorded", [("We rate ourselves Managed overall.", True), ("Ticket volumes are rising.", False)])
def test_a_self_rating_must_be_in_the_documents(tmp_path, text, recorded):
    (tmp_path / "notes.md").write_text(text)
    merged = {"executive_summary": {"overall_maturity": "Managed"}}
    drop_unknown_levels(merged, "service_management_domains", MATURITY_LEVELS)
    record_self_assessment(merged, [copy.deepcopy(merged)], "service_management_domains", MATURITY_LEVELS, str(tmp_path))
    assert ("assessment_metadata" in merged) is recorded


def test_a_new_assessment_keeps_only_ratings_the_client_supports(isolated_output_dir):
    facts = {"organization_name": "Harborview", "change_failure_rate": "13%", "cmdb_accuracy": "58%", "focus_areas": ["service ownership"]}
    save_iteration_feedback({"issues": [{"metadata": {"extracted_requirements": facts}}]}, channel="itsm_maturity_analysis")
    scores = {"1.1": 1.8, "4.1": 1.4}
    message = persist_authored_itsm_maturity_json({
        "document_metadata": {"organization_name": "Harborview"},
        "executive_summary": {},
        "operational_kpis": {"change_failure_rate_percentage": "13%", "cmdb_accuracy_percentage": "58%"},
        "practice_assessments": [
            {"id": p.id, "practice": p.name, "assessed": p.id in scores, "current_score": scores.get(p.id)} for p in ITSM_PRACTICES
        ],
    })
    assert message.startswith("SUCCESS") and "do not change them back" in message
    rated = {p.domain_data_key for p, row in zip(ITSM_PRACTICES, load_master_itsm_maturity_json()["practice_assessments"]) if row["assessed"]}
    assert rated == {"change_and_release", "cmdb_and_asset_mgmt"}


def _finops_intake(facts):
    save_iteration_feedback({"issues": [{"metadata": {"extracted_requirements": {"organization_name": "Harborlight", **facts}}}]}, channel="finops_analysis")


def test_a_new_finops_assessment_keeps_only_ratings_the_client_supports(isolated_output_dir):
    _finops_intake({"tagging_compliance": "52%", "commitment_coverage": "44%", "focus_areas": ["forecasting"]})
    rows = [("Forecasting", "Quantify Business Value", 1.2, "Crawl"), ("Rate Optimization", "Optimize Usage & Cost", 2.8, "Walk")]
    message = persist_authored_finops_json({
        "document_metadata": {"organization_name": "Harborlight"}, "executive_summary": {}, "domains": {"budgeting_and_forecasting": {"maturity": "Crawl"}},
        "capabilities": [{"capability": c, "domain": d, "assessed": True, "current_score": s, "current_maturity": m} for c, d, s, m in rows],
    })
    assert message.startswith("SUCCESS") and "do not change them back" in message
    saved = load_master_finops_json()
    assert [(c["assessed"], c.get("current_score")) for c in saved["capabilities"]] == [(False, None), (True, 2.8)]
    assert (saved["domains"]["budgeting_and_forecasting"]["maturity"], saved["domains"]["cost_allocation_and_metadata"]["maturity"]) == ("", "Crawl")


def test_an_overall_rating_without_any_supported_area_is_not_kept(isolated_output_dir):
    _finops_intake({"industry": "Shipping"})
    persist_authored_finops_json({
        "document_metadata": {"organization_name": "Harborlight"}, "executive_summary": {"maturity_score": 1.0, "overall_maturity": "Crawl"},
        "domains": {"budgeting_and_forecasting": {"maturity": "Crawl"}},
    })
    assert not load_master_finops_json()["executive_summary"].get("maturity_score")


def test_an_update_of_the_saved_finops_assessment_is_not_checked(isolated_output_dir):
    data = {
        "document_metadata": {"organization_name": "Harborlight"}, "executive_summary": {}, "domains": {"budgeting_and_forecasting": {"maturity": "Crawl"}},
    }
    assert persist_authored_finops_json(data).startswith("SUCCESS")
    _finops_intake({"tagging_compliance": "52%"})
    assert "Ratings changed" not in persist_authored_finops_json(data)


@pytest.mark.parametrize("diagnose, data", [
    (diagnose_itsm_maturity_missing_fields, {"service_management_domains": {"change_and_release": {"maturity": "Defined"}}}),
    (diagnose_finops_missing_fields, {"domains": {"rate_optimization": {"maturity": "Walk"}}}),
])
def test_charts_hold_only_rated_areas_and_coverage_is_a_table(isolated_output_dir, diagnose, data):
    result = diagnose(data)
    heatmap = json.loads(result["chart_blocks"]["heatmap"].split("\n")[1])
    assert len(heatmap["rows"]) == len(heatmap["values"]) and {len(v) for v in heatmap["values"]} == {len(heatmap["columns"])}
    assert result["unrated_items"] and not set(result["unrated_items"]) & set(heatmap["rows"])
    assert "radar" not in result["chart_blocks"]  # no 5-Dimension or 5-Lens scores are saved
    assert "| Not yet |" in result["coverage_table"]
    assert diagnose({})["chart_blocks"] == {}


def test_the_itsm_audit_separates_client_gaps_from_claims():
    data = {
        "executive_summary": {"executive_takeaway": "Change Enablement is not ITIL certified."},
        "actionable_recommendations": [{"id": "REC-01", "title": "Adopt Change Enablement"}],
    }
    audit = validate_itsm_maturity_consistency(data)
    assert audit["trademark_claims"] == [] and audit["confidence"] == "not recorded"
    assert any("REC-01" in gap for gap in audit["client_gaps"]) and any("not 0%" in gap for gap in audit["client_gaps"])
    data["executive_summary"]["executive_takeaway"] = "The desk is ITIL 4 Certified."
    assert validate_itsm_maturity_consistency(data)["trademark_claims"] == ['executive_summary.executive_takeaway: "ITIL 4 Certified"']


DIMENSIONS = "Governance & Policy=3, Process & Workflow=2, People & Culture=2, Technology & Automation=1, Metrics & Continual Improvement=2 (Total 10/20)."


def test_an_import_rates_only_what_the_files_cover(isolated_output_dir, tmp_path):
    folder = tmp_path / "source"
    folder.mkdir()
    (folder / "notes.md").write_text(f"Change failure rate is 20%.\n- Change Management (Platform team): {DIMENSIONS}\n")
    extraction = {
        "document_metadata": {"organization_name": "Apex"}, "operational_kpis": {"change_failure_rate_percentage": "20%"},
        "service_management_domains": {
            "service_strategy_and_portfolio": {"maturity": "Defined"}, "change_and_release": {"maturity": "Defined", "change_failure_rate_percentage": "20%"},
        },
        "dimension_assessments": [{"practice": "Change Management", "governance": 3}],  # not a shape that anything reads
    }
    data = merge([extraction], source_directory=str(folder))["data"]
    levels = {k: v.get("maturity") for k, v in data["service_management_domains"].items() if v.get("maturity")}
    assert levels == {"change_and_release": "Developing"}
    assert data["dimension_assessments"] == [{
        "practice": "Change Management", "target_group": "Platform team",
        "current_dimensions": {"governance": 3.0, "process": 2.0, "people": 2.0, "automation": 1.0, "metrics": 2.0},
    }]
    assert "radar" in diagnose_itsm_maturity_missing_fields()["chart_blocks"]
    assert {d["subjective_rating"] for d in suggest_itsm_maturity_rating()["domain_ratings"]} == {None}


def test_a_finalized_interview_weighs_the_answer_and_claims_no_self_rating(isolated_output_dir):
    record(**START)
    record(answer_text=INCIDENT)
    record(answer_text=CMDB, response_status="not_known")
    record(answer_text=SUPPLIER, response_status="not_applicable")
    result = record(response_status="finalize")["suggested_rating"]
    assert result["overall_suggested_rating"] == "Developing"  # an informal bridge without a commander is not "Defined"
    assert result["subjective_overall_rating"] is None and result["domain_ratings"][0]["subjective_rating"] is None
    heatmap = json.loads(diagnose_itsm_maturity_missing_fields()["chart_blocks"]["heatmap"].split("\n")[1])
    assert len(heatmap["rows"]) == 1 and heatmap["rows"][0].endswith("(area level)")


@pytest.mark.parametrize("text, issues", [("Management reports an 8% change failure rate, the logs show 20%.", 0), ("We have an 8% change failure rate.", 1)])
def test_a_claim_next_to_the_saved_figure_is_no_conflict(text, issues):
    data = {"operational_kpis": {"change_failure_rate_percentage": "20%"}, "executive_summary": {"executive_takeaway": text}}
    assert len([i for i in validate_itsm_maturity_consistency(data)["issues"] if "Narrative KPI conflict" in i]) == issues
