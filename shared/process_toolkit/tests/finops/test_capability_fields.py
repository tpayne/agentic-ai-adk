"""Capability ratings saved under other names reach the score, coverage, report and deck."""

import copy
import json

import docx
import pytest
from pptx import Presentation

from process_toolkit import paths
from process_toolkit.docgen.finops_charts import resolve_finops_framework_profile
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.docgen.presentation import create_executive_deck
from process_toolkit.finops.capability_fields import match_capability_name, with_standard_capability_fields
from process_toolkit.finops.etl import etl_merge_finops_extractions
from process_toolkit.finops.interview import record_finops_interview_response
from process_toolkit.finops.taxonomy import FINOPS_CAPABILITIES
from process_toolkit.finops.update import update_finops_assessment
from process_toolkit.finops.validation import compute_finops_coverage
from process_toolkit.schema.finops_json import (
    load_finops_template,
    load_master_finops_json,
    persist_final_finops_json,
)

# The shape found in a saved production assessment.
SAVED_ROWS = [
    {"id": "CAP-01", "capability": "Cloud Rate Optimization", "score": 1.2, "details": "Commitment coverage is minimal."},
    {"id": "CAP-02", "capability": "Forecasting", "score": 1.5, "details": "Forecasting runs every 6 months."},
    {"id": "CAP-03", "capability": "Budgeting", "score": 1.2, "details": "Budgets are used reactively."},
    {"id": "CAP-04", "capability": "Cloud Usage Optimization", "score": 2, "details": "Teams resize once a month."},
]


def _assessment(rows=SAVED_ROWS):
    data = load_finops_template()
    data["document_metadata"]["organization_name"] = "Example Org"
    data["capabilities"] = copy.deepcopy(rows)
    return data


@pytest.fixture
def out(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    return tmp_path


def _write(out, data):
    (out / "finops_data.json").write_text(json.dumps(data))


def _saved_rows(out):
    return json.loads((out / "finops_data.json").read_text())["capabilities"]


def _ratings(data):
    profile = resolve_finops_framework_profile(data)
    return {c["name"]: c["current_score"] for d in profile["domains"] for c in d["capabilities"] if c["assessed"]}


def _update(rows, **kwargs):
    return update_finops_assessment(
        "Record ratings", capability_updates=rows, regenerate_report=False, regenerate_spreadsheet=False, **kwargs
    )


def test_saved_file_renders_every_captured_rating_in_report_and_deck(out):
    _write(out, _assessment())
    assert create_standard_doc_from_file(schema_type="finops").startswith("SUCCESS:")
    [report] = out.glob("*.docx")
    text = " ".join(e.text or "" for e in docx.Document(str(report)).element.body.iter() if e.tag.endswith("}t"))
    deck = Presentation(create_executive_deck(process_name="Example Org", schema_type="finops"))
    deck_text = " ".join(
        [s.text_frame.text for slide in deck.slides for s in slide.shapes if s.has_text_frame]
        + [c.text for slide in deck.slides for s in slide.shapes if s.has_table for r in s.table.rows for c in r.cells]
    )
    for row in SAVED_ROWS:
        assert row["details"] in text
    # The deck names capabilities only inside its charts; its text scores their domain.
    assert "Quantify Business Value (1.4" in deck_text


def test_saved_file_counts_in_score_and_coverage():
    data = _assessment()
    before = copy.deepcopy(data)
    assert _ratings(data) == {
        "Rate Optimization": 1.2, "Usage Optimization": 2.0, "Forecasting": 1.5, "Budgeting": 1.2,
    }
    assert compute_finops_coverage(data)["assessed_count"] == 4
    assert data == before, "rendering must not change the saved data"


def test_chat_update_is_saved_under_the_schema_names(out):
    _write(out, _assessment([]))
    result = _update(SAVED_ROWS)
    assert result["status"] == "SUCCESS"
    assert result["consistency"]["coverage"]["assessed_count"] == 4
    forecasting = next(r for r in _saved_rows(out) if r["capability"] == "Forecasting")
    assert forecasting["current_score"] == 1.5
    assert forecasting["current_situation"] == "Forecasting runs every 6 months."
    assert not {"score", "details", "target_score", "recommendation"} & set(forecasting)


def test_a_score_below_the_scale_is_refused_not_raised_to_one(out):
    _write(out, _assessment([]))
    for field in ("current_score", "score"):
        result = _update([{"capability": "Budgeting", field: 0.4}])
        assert result["status"] == "ERROR" and "0.4" in result["message"]
    assert _saved_rows(out) == []


def test_a_later_update_changes_the_row_saved_under_the_old_names(out):
    _write(out, _assessment())
    assert _update([{"capability": "Rate Optimization", "score": 3}])["status"] == "SUCCESS"
    assert _update([{"id": "CAP-02", "score": 2.5}])["status"] == "SUCCESS"
    rows = _saved_rows(out)
    assert len(rows) == 4
    assert [(r["id"], r["current_score"]) for r in rows[:2]] == [("CAP-01", 3.0), ("CAP-02", 2.5)]


def test_a_reused_id_never_overwrites_another_capability(out):
    _write(out, _assessment())
    assert _update([{"id": "CAP-01", "capability": "Anomaly Management", "score": 2}])["status"] == "SUCCESS"
    rows = {r["capability"]: r for r in _saved_rows(out)}
    assert rows["Rate Optimization"]["current_score"] == 1.2
    assert rows["Anomaly Management"]["id"] == "1.4"


@pytest.mark.parametrize("row, reason", [
    ({"capability": "Teapots", "score": 2}, "Teapots"),
    ({"score": 2}, "names no capability"),
    ({"capability": "greenops", "score": 2}, "greenops"),
    ({"id": "3.2", "capability": "Budgeting", "score": 2}, "3.2"),
    ({"capability": "Budgeting", "score": 12}, "not a score from 1 to 5"),
    ({"capability": "Budgeting", "score": True}, "not a score from 1 to 5"),
    ({"capability": "Budgeting", "rating": "poor"}, "not a score from 1 to 5"),
    ({"capability": "Budgeting", "current_score": 9}, "current_score is '9'"),
    ({"capability": "Budgeting", "current_score": "high"}, "current_score is 'high'"),
    ({"capability": "Budgeting", "current_score": 2, "target_score": 7}, "target_score is '7'"),
    ({"capability": "Budgeting", "current_score": 2, "score": 3}, "Send one value"),
    ("Budgeting 2", "must be an object"),
])
def test_unusable_ratings_are_rejected_and_nothing_is_saved(out, row, reason):
    _write(out, _assessment())
    before = (out / "finops_data.json").read_text()
    result = _update([{"capability": "Unit Economics", "score": 2}, row])
    assert result["status"] == "ERROR" and result["json_updated"] is False
    assert reason in result["message"]
    whole = persist_final_finops_json(_assessment([*SAVED_ROWS, row]))
    assert whole.startswith("ERROR:") and reason in whole
    assert (out / "finops_data.json").read_text() == before


def test_two_different_ratings_for_one_capability_are_rejected(out):
    message = persist_final_finops_json(_assessment([
        {"capability": "Rate Optimization", "score": 1}, {"capability": "Cloud Rate Optimization", "score": 3},
    ]))
    assert message.startswith("ERROR:") and "rated more than once" in message


def test_an_old_file_with_an_unusable_row_still_accepts_other_updates(out):
    bad = {"id": "CAP-09", "capability": "Teapots", "score": 2}
    _write(out, _assessment([*SAVED_ROWS, bad]))
    assert _update([{"capability": "Budgeting", "score": 2}])["status"] == "SUCCESS"
    assert bad in _saved_rows(out)


def test_interview_reports_a_rejected_rating(out):
    _write(out, _assessment())
    result = record_finops_interview_response(
        response_status="answered", capability_updates=[{"capability": "Teapots", "score": 2}]
    )
    assert result["status"] == "ERROR" and "Teapots" in result["message"]


def test_import_keeps_good_ratings_and_reports_the_rest(out):
    result = etl_merge_finops_extractions(
        [_assessment([*SAVED_ROWS, {"capability": "Teapots", "score": 2}])], source_files=["notes.txt"]
    )
    assert result["status"] == "SUCCESS" and "Teapots" in result["message"]
    assert [r["row"]["capability"] for r in result["rejected_capabilities"]] == ["Teapots"]
    assert len(load_master_finops_json()["capabilities"]) == 4


def test_excel_question_rows_are_not_capability_ratings(out):
    question = {"id": "OPT-RATE-04", "capability": "Rate Optimization", "target_field": "domains.x", "metric_raw": "74%",
                "score": 3.0, "maturity_level": "Walk"}
    data = _assessment([question])
    assert with_standard_capability_fields(data)["capabilities"] == [question]
    assert _ratings(data) == {}
    _write(out, data)
    assert _update([{"capability": "Rate Optimization", "score": 1.2}])["status"] == "SUCCESS"
    rows = _saved_rows(out)
    assert question in rows
    assert _ratings({"capabilities": rows}) == {"Rate Optimization": 1.2}
    assert _ratings({"capabilities": rows[::-1]}) == {"Rate Optimization": 1.2}


def test_a_rating_under_the_official_name_is_not_replaced():
    rows = [{"capability": "Rate Optimization", "current_score": 3.0}, SAVED_ROWS[0]]
    assert _ratings({"capabilities": rows}) == {"Rate Optimization": 3.0}


@pytest.mark.parametrize("name, expected", [
    *[(c.name, c.name) for c in FINOPS_CAPABILITIES],
    ("cloud rate optimization", "Rate Optimization"),
    ("Workload Optimization", "Usage Optimization"),
    ("Cloud Cost Allocation", "Allocation"),
    ("KPIs and Benchmarking", "KPIs & Benchmarking"),
    ("3.2 Forecasting", "Forecasting"),
    ("3.2", "Forecasting"),
    ("Cloud Strategy", None),
    ("Cost Optimization", None),
    ("", None),
])
def test_capability_names(name, expected):
    spec = match_capability_name(name)
    assert (spec.name if spec else None) == expected
