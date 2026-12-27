"""Reviews of a new assessment that could never pass, and details the author made up."""

import json

import pytest

from process_toolkit.feedback.iteration_feedback import APPROVAL_FILENAME, load_iteration_feedback, reset_approval_state, save_iteration_feedback
from process_toolkit.schema.finops_json import load_master_finops_json, persist_authored_finops_json
from process_toolkit.schema.itsm_maturity_json import load_master_itsm_maturity_json, persist_authored_itsm_maturity_json

FACTS = {"organization_name": "Example Health", "cfr": "13%", "fcr": "61%", "spend": "$6.8M"}
DIMENSIONS = {"location": "Dimension Assessments", "instruction": "A score of 2.2 with a total of 11 exceeds the 20-point limit."}
SERVICE_DESK = {"location": "Practice Assessments", "instruction": 'Omit "Service Desk"; the request focuses on change management.'}
DETAILS = {"location": "Actionable Recommendations", "instruction": 'Remove the fabricated "Owner", "Success Measure" and "Savings" amounts.'}
REAL = {"location": "executive_summary.executive_takeaway", "instruction": "The takeaway calls the failure rate low; correct it."}


@pytest.fixture(autouse=True)
def _output(tmp_path, monkeypatch):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    return tmp_path


def _assessment(**extra):
    return {
        "document_metadata": {"organization_name": "Example Health", "assessment_date": "2025-05-15", "assessor": "Lead Author"},
        "practice_assessments": [
            {"id": "2.1", "name": "Service Desk", "assessed": True, "current_score": 2.0},
            {"id": "3.2", "name": "Change Management", "assessed": True, "current_score": 1.5},
        ],
        "actionable_recommendations": [{
            "id": "REC-01", "title": "Automate standard changes", "priority": "P1", "owner": "Change Manager",
            "success_measure": "Failure rate below 5%", "benefit_low_usd": 150000, "financial_impact": "Fewer failed changes",
        }],
        "executive_summary": {"annual_it_ops_spend_usd": 6800000, "estimated_annual_savings_usd_expected": 1088000},
        "benchmark_metadata": {"source": "Benchmark Database"},
        **extra,
    }


def _save(facts=FACTS, **extra):
    save_iteration_feedback({"status": "REVISION REQUIRED", "issues": [{"metadata": {"extracted_requirements": facts}}]}, "itsm_maturity_analysis")
    message = persist_authored_itsm_maturity_json(_assessment(**extra))
    assert message.startswith("SUCCESS"), message
    return load_master_itsm_maturity_json(), message


def _review(tmp_path, *issues, channel="itsm_maturity_review"):
    reset_approval_state()
    save_iteration_feedback({"status": "REVISION REQUIRED", "issues": list(issues)}, channel)
    state = tmp_path / APPROVAL_FILENAME
    return load_iteration_feedback(False, channel), json.loads(state.read_text()) if state.exists() else {}


def test_details_the_client_did_not_give_are_left_out():
    saved, message = _save()
    rec = saved["actionable_recommendations"][0]
    assert not {"owner", "success_measure", "benefit_low_usd"} & set(rec) and rec["financial_impact"] == "Fewer failed changes"
    summary = saved["executive_summary"]
    assert summary["annual_it_ops_spend_usd"] == 6800000 and not summary.get("estimated_annual_savings_usd_expected")
    assert not saved["document_metadata"]["assessment_date"] and "benchmark_metadata" not in saved
    assert "savings figures" in message


def test_details_the_client_gave_are_kept():
    facts = {**FACTS, "owner": "Change Manager", "savings_target": "$1.088 million", "date": "2025-05-15"}
    saved, _ = _save(facts)
    assert saved["actionable_recommendations"][0]["owner"] == "Change Manager"
    assert saved["executive_summary"]["estimated_annual_savings_usd_expected"] == 1088000
    assert saved["document_metadata"]["assessment_date"] == "2025-05-15"


def test_an_assessment_without_a_saved_request_is_left_alone():
    assert persist_authored_itsm_maturity_json(_assessment()).startswith("SUCCESS")
    assert load_master_itsm_maturity_json()["actionable_recommendations"][0]["owner"] == "Change Manager"


def test_a_review_with_only_wrong_issues_is_approved(_output):
    _save()
    feedback, state = _review(_output, DIMENSIONS, SERVICE_DESK, DETAILS)
    assert feedback["status"] == "ITSM_MATURITY_REVIEW_APPROVED" and state == {"itsm_maturity_review_status": "APPROVED"}


@pytest.mark.parametrize("ask", [
    "Omit \"Service Desk\" and \"Change Management\" practice assessments.",
    "The assessment includes Service Desk. Revise to focus only on Change Management.",
    "Remove the ratings for Service Desk.",
])
def test_a_request_to_remove_a_supported_area_is_left_out(_output, ask):
    _save()
    assert _review(_output, {"location": "practice_assessments", "instruction": ask})[0]["status"] == "ITSM_MATURITY_REVIEW_APPROVED"


@pytest.mark.parametrize("issue", [
    REAL,
    {"location": "practice_assessments", "instruction": "Remove Supplier Management, the client said nothing about it."},
    {"location": "actionable_recommendations", "instruction": "Remove the Service Desk recommendation, no finding supports it."},
    {"location": "observations_and_findings", "instruction": "Remove the invented finding about Service Desk staffing."},
    {"location": "practice_assessments", "instruction": "Remove the proprietary ITIL 4 term 'Enablement' from 'Change Management/Enablement'."},
    {"location": "practice_assessments", "instruction": "Remove the certification claim in the Service Desk notes."},
    "Fix the summary",
])
def test_an_issue_that_cannot_be_checked_stays(_output, issue):
    _save()
    feedback, state = _review(_output, DIMENSIONS, issue)
    assert feedback == {"status": "REVISION REQUIRED", "data": [issue]} and not state


def test_a_complaint_about_saved_dimensions_stays(_output):
    dims = dict.fromkeys(("governance", "process", "people", "automation", "metrics"), 2)
    _save({**FACTS, "dimension_scores": "2 of 4 each"}, dimension_assessments=[{"practice": "Change Management", "current_dimensions": dims}])
    assert _review(_output, DIMENSIONS)[0]["data"] == [DIMENSIONS]


def test_a_review_without_a_new_assessment_is_unchanged(_output):
    persist_authored_itsm_maturity_json(_assessment())
    assert _review(_output, DIMENSIONS)[0]["data"] == [DIMENSIONS]


def test_finops_follows_the_same_rules(_output):
    facts = {"organization_name": "Example Retail", "allocation": "58% allocated by tags"}
    save_iteration_feedback({"status": "REVISION REQUIRED", "issues": [{"metadata": {"extracted_requirements": facts}}]}, "finops_analysis")
    message = persist_authored_finops_json({
        "document_metadata": {"organization_name": "Example Retail"},
        "domains": {"cost_allocation_and_metadata": {"allocation_percentage": "58%", "maturity": "Crawl"}},
        "actionable_recommendations": [{"id": "REC-1", "title": "Tag policy", "priority": "P1", "owner": "Cloud Lead"}],
        "executive_summary": {"estimated_savings_usd_max": 900000},
    })
    assert message.startswith("SUCCESS"), message
    saved = load_master_finops_json()
    assert not saved["actionable_recommendations"][0].get("owner") and not saved["executive_summary"].get("estimated_savings_usd_max")
    feedback, state = _review(_output, DETAILS, channel="finops_review")
    assert feedback["status"] == "FINOPS_REVIEW_APPROVED" and state == {"finops_review_status": "APPROVED"}
