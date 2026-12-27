"""Problems found when the fixed FinOps and ITSM steps were run live again."""

import copy

import pytest

from process_toolkit.assessment.guards import restore_only, saved_first
from process_toolkit.assessment.intake_facts import recommendations_from_roadmap, remember_intake_facts
from process_toolkit.c2m2.interview import next_c2m2_assessment_question, record_c2m2_interview_response
from process_toolkit.finops.interview import next_finops_assessment_question, record_finops_interview_response
from process_toolkit.itsm_maturity.etl import etl_merge_itsm_maturity_extractions
from process_toolkit.itsm_maturity.interview import next_itsm_maturity_assessment_question, record_itsm_maturity_interview_response
from process_toolkit.itsm_maturity.taxonomy import align_practice_ids, practice_named
from process_toolkit.itsm_maturity.validation import suggest_itsm_maturity_rating
from process_toolkit.nist_csf.interview import next_nist_csf_assessment_question, record_nist_csf_interview_response
from process_toolkit.schema.itsm_maturity_json import load_master_itsm_maturity_json, persist_authored_itsm_maturity_json

INTERVIEWS = [
    (record_finops_interview_response, next_finops_assessment_question, ["Cost Allocation", "Sustainability"]),
    (record_itsm_maturity_interview_response, next_itsm_maturity_assessment_question, ["Incident", "CMDB"]),
    (record_c2m2_interview_response, next_c2m2_assessment_question, ["ASSET", "RESPONSE"]),
    (record_nist_csf_interview_response, next_nist_csf_assessment_question, ["GV", "RS"]),
]


def _total(answer):
    return answer.get("total_steps") or answer["next_question"]["total_steps"]


@pytest.mark.parametrize("record, ask, scope", INTERVIEWS)
@pytest.mark.parametrize("sent", [None, [], ["Full framework"]])
def test_asking_what_is_left_does_not_widen_the_scope(record, ask, scope, sent, isolated_output_dir):
    record(response_status="start", organization_name="Galloway", scope_areas=scope)
    total = _total(ask())
    assert _total(ask(scope_areas=sent)) == total
    assert _total(record(response_status="start", organization_name="Galloway", scope_areas=sent)) == total
    widened = record(response_status="start", answer_text="Change the scope to the full framework", scope_areas=["Full framework"])
    assert _total(widened) > total


def test_a_level_calculated_from_an_answer_is_not_a_self_rating(isolated_output_dir):
    record = record_finops_interview_response
    record(response_status="start", organization_name="Galloway", scope_areas=["Cost Allocation"])
    record(answer_text="$4M a year")
    record(answer_text="About 61% of our spend is allocated to teams via AWS tags; shared costs are split manually in a spreadsheet.")
    result = record(response_status="finalize")
    for rating in (result["suggested_rating"], result["update_result"].get("suggested_rating") or {}):
        assert all(d["subjective_rating"] is None for d in rating.get("domain_ratings") or [])


PRACTICES = [
    {"id": "2.1", "name": "Incident Management", "assessed": True, "current_score": 2.3},
    {"id": "2.2", "name": "Service Desk", "assessed": True, "current_score": 1.9},
    {"id": "4.1", "name": "Change Enablement", "assessed": True, "current_score": 1.8},
    {"id": "4.3", "name": "Service Configuration Management", "assessed": True, "current_score": 1.5},
    {"id": "4.6", "name": "IT Service Continuity Management", "assessed": False},
]


def test_practices_numbered_by_the_author_get_this_frameworks_ids():
    data = {"practice_assessments": copy.deepcopy(PRACTICES)}
    assert align_practice_ids(data)
    assert [p["id"] for p in data["practice_assessments"]] == ["2.2", "2.1", "3.2", "3.4", "4.3"]
    assert align_practice_ids(data) == []
    assert practice_named("Sandwich making") is None


def test_an_authored_itsm_assessment_keeps_the_ratings_that_the_facts_support(isolated_output_dir):
    facts = {"organization_name": "Harborview", "cfr": "13%", "cmdb_accuracy": "58%", "fcr": "61%", "p1_mttr": "92 minutes"}
    remember_intake_facts("itsm_maturity", {"extracted_requirements": facts}, {})
    message = persist_authored_itsm_maturity_json({
        "document_metadata": {"organization_name": "Harborview"},
        "practice_assessments": copy.deepcopy(PRACTICES),
        "service_management_domains": {
            "change_and_release": {"maturity": "Defined", "score": 1.8, "findings": "Manual CAB."},
            "strategy_and_governance": {"maturity": "Developing", "score": 2},
        },
        "roadmap": {"phase_1_quick_wins": ["REC-01: Map critical servers."], "phase_2_foundations": ["REC-02: Automate standard changes."]},
    })
    assert message.startswith("SUCCESS"), message
    saved = load_master_itsm_maturity_json()
    assert {p["id"] for p in saved["practice_assessments"] if p.get("assessed")} == {"2.1", "2.2", "3.2", "3.4"}
    assert saved["service_management_domains"]["change_and_release"]["maturity"] == "Developing"
    assert not saved["service_management_domains"]["strategy_and_governance"].get("maturity")
    assert [(r["id"], r["priority"]) for r in saved["actionable_recommendations"]] == [("REC-01", "P1"), ("REC-02", "P2")]
    assert all(d["subjective_rating"] is None for d in suggest_itsm_maturity_rating()["domain_ratings"])


def test_recommendations_the_author_wrote_are_left_alone():
    own = {"actionable_recommendations": [{"id": "REC-09"}], "roadmap": {"phase_1_quick_wins": ["REC-01: Map servers."]}}
    recommendations_from_roadmap(own)
    assert own["actionable_recommendations"] == [{"id": "REC-09"}]
    no_ids = {"roadmap": {"phase_1_quick_wins": ["Map servers."]}}
    recommendations_from_roadmap(no_ids)
    assert "actionable_recommendations" not in no_ids


def test_an_import_with_two_values_for_a_figure_saves_the_measured_one(isolated_output_dir, tmp_path):
    folder = tmp_path / "source"
    folder.mkdir()
    (folder / "changes.csv").write_text("change_id,change_failed\n" + "".join(f"C{i},{'yes' if i < 2 else 'no'}\n" for i in range(10)))
    result = etl_merge_itsm_maturity_extractions([{
        "document_metadata": {"organization_name": "Apex"},
        "operational_kpis": {"change_failure_rate_percentage": 8, "cmdb_accuracy_percentage": 61},
        "service_management_domains": {"change_and_release": {"change_failure_rate_percentage": 12}, "cmdb_and_asset_mgmt": {"cmdb_accuracy_percentage": 64}},
    }], source_directory=str(folder))
    assert result["status"] == "SUCCESS", result["persist_message"]
    saved = load_master_itsm_maturity_json()
    assert saved["operational_kpis"]["change_failure_rate_percentage"] == saved["service_management_domains"]["change_and_release"]["change_failure_rate_percentage"] == 20
    assert saved["operational_kpis"]["cmdb_accuracy_percentage"] == saved["service_management_domains"]["cmdb_and_asset_mgmt"]["cmdb_accuracy_percentage"] == 64
    assert {c["field"] for c in result["conflicts_detected"]} >= {"operational_kpis.change_failure_rate_percentage", "operational_kpis.cmdb_accuracy_percentage"}


def test_a_merge_that_was_not_saved_says_so(isolated_output_dir, monkeypatch):
    monkeypatch.setattr("process_toolkit.itsm_maturity.etl.persist_final_itsm_maturity_json", lambda data: "ERROR: refused")
    result = etl_merge_itsm_maturity_extractions([{"document_metadata": {"organization_name": "Apex"}, "operational_kpis": {"p1_mttr_minutes": 95}}])
    assert result["status"] == "ERROR" and "merge again" in result["next_step"]


def test_an_import_agent_can_only_restore():
    saved = []

    def persist_final_x_json(json_content):
        saved.append(json_content)
        return "SUCCESS"

    tool = restore_only(persist_final_x_json)
    assert tool.__name__ == "persist_final_x_json"
    for typed in ({"document_metadata": {}}, "{}", None):
        assert tool(typed).startswith("ERROR")
    assert saved == []
    assert tool({"literal_json_path": "/a.json"}) == tool('{"literal_json_path": "/a.json"}') == "SUCCESS"


def test_a_check_reads_the_saved_assessment_before_a_typed_copy():
    saved = {"document_metadata": {"organization_name": "Apex"}}
    typed = {"document_metadata": {"organization_name": "Typed"}}
    assert saved_first(lambda d: d, lambda: saved)(typed) is saved
    assert saved_first(lambda d: d, lambda: {})(typed) is typed
