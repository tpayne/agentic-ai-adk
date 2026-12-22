"""Scores off their scale are refused, never pulled into range and saved as a different rating."""
import json

import pytest

from process_toolkit import paths
from process_toolkit.itsm_maturity.interview import record_itsm_maturity_interview_response
from process_toolkit.itsm_maturity.update import update_itsm_maturity_assessment
from process_toolkit.schema.itsm_maturity_json import (
    load_itsm_maturity_template,
    persist_final_itsm_maturity_json,
)

PRACTICE = "Service Strategy & Portfolio Governance"
DIMENSIONS = {"governance": 2, "process": 3, "people": 0, "automation": 1, "metrics": 4}


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    data = load_itsm_maturity_template()
    data["document_metadata"]["organization_name"] = "Example Org"
    data["practice_assessments"] = [{"id": "1.1", "practice": PRACTICE, "current_score": 2.0, "assessed": True}]
    assert persist_final_itsm_maturity_json(data).startswith("SUCCESS")
    return tmp_path / "itsm_maturity_data.json"


def _update(**kwargs):
    return update_itsm_maturity_assessment(
        "Record scores", regenerate_report=False, regenerate_spreadsheet=False, regenerate_deck=False, **kwargs
    )


BAD = [
    ({"practice_updates": [{"practice": PRACTICE, "current_score": 9}]}, "current_score is '9'"),
    ({"practice_updates": [{"practice": PRACTICE, "current_score": 0.4}]}, "current_score is '0.4'"),
    ({"practice_updates": [{"practice": PRACTICE, "current_score": "high"}]}, "current_score is 'high'"),
    ({"practice_updates": [{"practice": PRACTICE, "target_score": 7}]}, "target_score is '7'"),
    ({"practice_updates": [{"practice": PRACTICE, "current_score": True}]}, "current_score is 'True'"),
    ({"dimension_updates": [{"practice": PRACTICE, **DIMENSIONS, "process": 8}]}, "process is '8'"),
    ({"dimension_updates": [{"practice": PRACTICE, **DIMENSIONS, "people": "high"}]}, "people is 'high'"),
    ({"dimension_updates": [{"practice": PRACTICE, "target_dimensions": {"metrics": -1}}]}, "target metrics is '-1'"),
]


@pytest.mark.parametrize("updates, reason", BAD)
def test_update_refuses_a_score_off_its_scale(saved, updates, reason):
    before = saved.read_text()
    result = _update(**updates)
    assert result["status"] == "ERROR" and result["json_updated"] is False
    assert reason in result["message"] and PRACTICE in result["message"]
    assert saved.read_text() == before


@pytest.mark.parametrize("updates, reason", BAD)
def test_interview_refuses_a_score_off_its_scale(saved, updates, reason):
    before = saved.read_text()
    result = record_itsm_maturity_interview_response(step_id="incident_ops", answer_text="Noted.", **updates)
    assert result["status"] == "ERROR" and reason in result["message"]
    assert saved.read_text() == before


def test_valid_scores_are_saved_as_given(saved):
    assert _update(practice_updates=[{"practice": "Incident Management", "current_score": "3.5"}])["status"] == "SUCCESS"
    assert _update(dimension_updates=[{"practice": PRACTICE, **DIMENSIONS}])["status"] == "SUCCESS"
    data = json.loads(saved.read_text())
    row = data["dimension_assessments"][0]["current_dimensions"]
    assert {k: row[k] for k in DIMENSIONS} == DIMENSIONS and row["total"] == 10
    assert 3.5 in [r.get("current_score") for r in data["practice_assessments"]]


def test_a_blank_dimension_does_not_overwrite_a_captured_one(saved):
    assert _update(dimension_updates=[{"practice": PRACTICE, **DIMENSIONS}])["status"] == "SUCCESS"
    assert _update(dimension_updates=[{"practice": PRACTICE, "governance": 3, "process": None}])["status"] == "SUCCESS"
    row = json.loads(saved.read_text())["dimension_assessments"][0]["current_dimensions"]
    assert (row["governance"], row["process"]) == (3, 3)


def test_whole_assessment_save_refuses_a_practice_score_off_the_scale(saved):
    data = json.loads(saved.read_text())
    data["practice_assessments"][0]["current_score"] = 9
    message = persist_final_itsm_maturity_json(data)
    assert message.startswith("ERROR") and "current_score is 9" in message
