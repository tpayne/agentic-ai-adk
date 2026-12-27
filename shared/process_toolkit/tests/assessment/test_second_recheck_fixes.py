"""Problems found in the second live recheck of the FinOps and ITSM steps."""

import pytest

from process_toolkit.assessment.intake_facts import remember_intake_facts
from process_toolkit.finops.validation import _extract_finops_signals_from_notes, suggest_finops_maturity_rating
from process_toolkit.itsm_maturity import etl
from process_toolkit.itsm_maturity.taxonomy import derive_maturity_from_5_dimensions
from process_toolkit.itsm_maturity.validation import _extract_itsm_signals_from_notes, suggest_itsm_maturity_rating, validate_itsm_maturity_consistency
from process_toolkit.schema.itsm_maturity_json import load_master_itsm_maturity_json, persist_authored_itsm_maturity_json

FACTS = {"organization_name": "Example Health", "cfr": "13%", "p1_mttr": "92 minutes", "fcr": "61%"}


@pytest.fixture(autouse=True)
def _output(tmp_path, monkeypatch):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))


def _authored(**practice):
    return {
        "document_metadata": {"organization_name": "Example Health"},
        "practice_assessments": [{"id": "2.2", "name": "Incident Management", "assessed": True, **practice}],
        "dimension_assessments": [{"dimension": "Process", "score": 8}],
        "service_management_domains": {"incident_and_event_ops": {"maturity": "Defined"}},
    }


def _save(facts, **practice):
    remember_intake_facts("itsm_maturity", {"extracted_requirements": facts}, {})
    message = persist_authored_itsm_maturity_json(_authored(**practice))
    assert message.startswith("SUCCESS"), message
    return load_master_itsm_maturity_json()


def test_dimension_scores_the_client_did_not_give_are_left_out():
    saved = _save(FACTS, current_score=2.2, dimension_scores={"process": 8, "people": 10})
    assert not saved.get("dimension_assessments")
    row = next(r for r in saved["practice_assessments"] if r["id"] == "2.2")
    assert "dimension_scores" not in row and row["current_score"] == 2.2


def test_a_practice_rated_only_by_dimensions_keeps_a_score():
    dims = dict.fromkeys(("governance", "process", "people", "automation", "metrics"), 2)
    row = next(r for r in _save(FACTS, current_dimensions=dims)["practice_assessments"] if r["id"] == "2.2")
    assert "current_dimensions" not in row and row["current_score"] == derive_maturity_from_5_dimensions(dims)


def test_dimension_scores_the_client_gave_are_kept():
    dims = dict.fromkeys(("governance", "process", "people", "automation", "metrics"), 2)
    saved = _save({**FACTS, "dimension_scores": "2 out of 4 for each dimension"}, current_dimensions=dims)
    assert next(r for r in saved["practice_assessments"] if r["id"] == "2.2")["current_dimensions"] == dims


def test_an_area_takes_the_level_of_its_scored_practice():
    assert _save(FACTS, current_score=2.2)["service_management_domains"]["incident_and_event_ops"]["maturity"] == "Developing"


def test_the_reviewer_is_told_not_to_remove_areas_with_client_figures():
    assert "never ask for its removal" in validate_itsm_maturity_consistency(_save(FACTS, current_score=2.2))["audit_note"]


def test_an_import_keeps_workbook_answers_the_agent_left_out(tmp_path, monkeypatch):
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "answers.xlsx").write_bytes(b"")
    answers = {"cmdb_and_asset_mgmt": {"cmdb_discovery_automation": "Hybrid", "cmdb_accuracy_percentage": "90%", "maturity": "Managed"}}
    monkeypatch.setattr(etl, "import_itsm_maturity_spreadsheet", lambda **_: {"status": "SUCCESS", "data": {"service_management_domains": answers}})
    merged = {"service_management_domains": {"cmdb_and_asset_mgmt": {"cmdb_accuracy_percentage": "61%", "maturity": ""}}}
    etl._fill_from_workbooks(merged, str(folder))
    assert merged["service_management_domains"]["cmdb_and_asset_mgmt"] == {
        "cmdb_accuracy_percentage": "61%", "maturity": "", "cmdb_discovery_automation": "Hybrid",
    }


@pytest.mark.parametrize("text", ["There is no formal FinOps CoE.", "FinOps CoE: none", "We are without a FinOps center of excellence"])
def test_a_missing_coe_is_crawl(text):
    assert [s["score"] for s in _extract_finops_signals_from_notes(text)["organizational_governance_and_culture"]] == [1.5]


def test_denied_capabilities_do_not_count():
    assert _extract_finops_signals_from_notes("A FinOps CoE meets weekly")["organizational_governance_and_culture"][0]["score"] == 3.8
    assert not _extract_finops_signals_from_notes("There is no automated anomaly detection")
    assert not _extract_itsm_signals_from_notes("We have no automated triage")
    assert _extract_itsm_signals_from_notes("No CAB backlog. Automated triage is live")["incident_and_event_ops"][0]["score"] == 3.8


def test_a_suggested_score_explains_the_reports_score():
    data = {
        "document_metadata": {"organization_name": "Example"},
        "domains": {"cost_allocation_and_metadata": {"allocation_percentage": "61%", "maturity": "Crawl", "evidence_confidence": "Medium"}},
        "executive_summary": {"maturity_score": 1.5, "overall_maturity": "Crawl"},
    }
    assert "The report shows 1.5" in suggest_finops_maturity_rating(data, "61% of our spend is allocated")["score_note"]
    itsm = {
        "document_metadata": {"organization_name": "Example"},
        "service_management_domains": {"change_and_release": {"change_failure_rate_percentage": "20%", "maturity": "Developing", "evidence_confidence": "Low"}},
        "executive_summary": {"maturity_score": 2.0, "overall_maturity": "Developing"},
    }
    assert "The report shows 2," in suggest_itsm_maturity_rating(itsm)["score_note"]
