"""The NIST CSF 2.0 subcategory self-evaluation: the list, the averaging rule, and every way to record responses."""

import json
from collections import Counter

import docx
import openpyxl
import pytest

from process_toolkit import paths
from process_toolkit.c2m2.taxonomy import C2M2_SPEC
from process_toolkit.cyber_maturity import json_store
from process_toolkit.cyber_maturity.charts import resolve_profile
from process_toolkit.cyber_maturity.docgen_sections import build_cyber_document
from process_toolkit.cyber_maturity.etl import etl_merge_extractions
from process_toolkit.cyber_maturity.field_names import use_standard_field_names
from process_toolkit.cyber_maturity.interview import next_assessment_question, record_interview_response
from process_toolkit.cyber_maturity.practice_evaluation import evaluate_practices, responses_from_text
from process_toolkit.cyber_maturity.spreadsheet import export_spreadsheet, import_spreadsheet
from process_toolkit.cyber_maturity.update import update_assessment
from process_toolkit.cyber_maturity.validation import resolve_assumptions_and_limitations
from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC as SPEC

QUIET = {"regenerate_report": False, "regenerate_deck": False, "regenerate_spreadsheet": False}
FULL, LARGE, PART, NOT = "Fully Implemented", "Largely Implemented", "Partially Implemented", "Not Implemented"
KEY = "subcategory_responses"


@pytest.fixture(autouse=True)
def output_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    (tmp_path / SPEC.json_filename).write_text(json.dumps({"document_metadata": {"organization_name": "Acme Bank"}}))
    return tmp_path


def answers(item_id, letters):
    options = dict(zip("FLPN", (FULL, LARGE, PART, NOT)))
    ids = [p.id for p in SPEC.sub_practices if p.item_id == item_id]
    return [{"id": i, "response": options[c]} for i, c in zip(ids, letters) if c != "-"]


def score(data, item_id):
    return next(p["current_score"] for d in resolve_profile(SPEC, data)["domains"] for p in d["practices"] if p["id"] == item_id)


def saved():
    return json_store.load_master_json(SPEC)


def test_list_matches_nist_csf_2_0():
    # Counts and gaps in NIST CSWP 29, Appendix A.
    ids = [p.id for p in SPEC.sub_practices]
    assert len(ids) == len(set(ids)) == 106
    assert Counter(p.item_id for p in SPEC.sub_practices) == {
        "GV.OC": 5, "GV.RM": 7, "GV.RR": 4, "GV.PO": 2, "GV.OV": 3, "GV.SC": 10, "ID.AM": 7, "ID.RA": 10, "ID.IM": 4,
        "PR.AA": 6, "PR.AT": 2, "PR.DS": 4, "PR.PS": 6, "PR.IR": 4, "DE.CM": 5, "DE.AE": 6,
        "RS.MA": 5, "RS.AN": 4, "RS.CO": 2, "RS.MI": 2, "RC.RP": 6, "RC.CO": 2,
    }
    assert [i for i in ids if i[:5] in ("PR.DS", "DE.CM", "RS.AN", "RC.CO")] == [
        "PR.DS-01", "PR.DS-02", "PR.DS-10", "PR.DS-11", "DE.CM-01", "DE.CM-02", "DE.CM-03", "DE.CM-06", "DE.CM-09",
        "RS.AN-03", "RS.AN-06", "RS.AN-07", "RS.AN-08", "RC.CO-03", "RC.CO-04",
    ]
    assert not {"ID.AM-06", "DE.AE-01", "DE.AE-05", "RS.CO-01"} & set(ids)
    assert all(p.summary for p in SPEC.sub_practices)


@pytest.mark.parametrize("letters, expected", [("NN", 1.0), ("PP", 2.0), ("LL", 3.0), ("FF", 4.0), ("FL", 3.5), ("F-", None), ("N-", None)])
def test_category_is_the_average_once_every_subcategory_is_answered(letters, expected):
    assert evaluate_practices(SPEC, {KEY: answers("PR.AT", letters)})["items"]["PR.AT"]["score"] == expected


def test_partial_answers_leave_the_captured_score_alone():
    data = {"category_assessments": [{"id": "PR.AT", "category": "Awareness and Training", "assessed": True, "current_score": 2.4}]}
    assert score({**data, KEY: answers("PR.AT", "F-")}, "PR.AT") == 2.4
    assert score({**data, KEY: answers("PR.AT", "FF")}, "PR.AT") == 4.0


def test_update_records_text_fields_and_refuses_unknown_ids():
    res = update_assessment(SPEC, update_request="PR.AT-01 is fully implemented and PR.AT-02 is largely implemented.", **QUIET)
    assert res["status"] == "SUCCESS", res
    assert saved()[KEY] == [{"id": "PR.AT-01", "response": FULL}, {"id": "PR.AT-02", "response": LARGE}]
    row = next(r for r in saved()["category_assessments"] if r["id"] == "PR.AT")
    assert (row["current_score"], row["current_maturity"]) == (3.5, "Tier 4")

    res = update_assessment(SPEC, item_updates=[{"id": "PR.AT", "current_score": 2.0}], **QUIET)
    assert any("PR.AT" in w and "subcategory responses" in w for w in res["warnings"]) and score(saved(), "PR.AT") == 3.5

    res = update_assessment(SPEC, field_updates={f"{KEY}.PR.AT-02": {"response": "PI", "notes": "Only the SOC"}}, **QUIET)
    assert res["status"] == "SUCCESS" and saved()[KEY][1] == {"id": "PR.AT-02", "response": PART, "notes": "Only the SOC"}
    for bad in ({f"{KEY}.ID.AM-06": FULL}, {f"{KEY}.PR.AT-01": "mostly"}):
        assert update_assessment(SPEC, field_updates=bad, **QUIET)["status"] == "ERROR"
    assert len(saved()[KEY]) == 2
    update_assessment(SPEC, field_updates={f"{KEY}.PR.AT-02": ""}, **QUIET)
    assert [r["id"] for r in saved()[KEY]] == ["PR.AT-01"]


def test_text_with_metrics_is_not_mistaken_for_responses():
    assert responses_from_text(SPEC, "GV.OC-01: LI; DE.CM-09 from not implemented to partially implemented") == {"GV.OC-01": LARGE, "DE.CM-09": PART}
    assert responses_from_text(SPEC, "GV.OC is fully implemented. MFA is 95%.") == {}


def test_interview_lists_and_records_subcategories():
    record_interview_response(SPEC, response_status="start", scope_areas=["Protect"])
    question = next_assessment_question(SPEC)["next_question"]
    while question["area_key"] != "protect":
        record_interview_response(SPEC, step_id=question["step_id"], response_status="answered", answer_text="Acme Bank, all offices")
        question = next_assessment_question(SPEC)["next_question"]
    assert len(question["practices"]) == 22 and set(question["practices"][0]) == {"id", "practice", "response"}
    res = record_interview_response(SPEC, step_id=question["step_id"], answer_text="PR.AT-01 and PR.AT-02 are partially implemented")
    assert res["status"] != "ERROR" and score(saved(), "PR.AT") == 2.0


def test_workbook_round_trip(tmp_path):
    json_store.persist_final_json(SPEC, {"document_metadata": {"organization_name": "Acme Bank"}, KEY: answers("PR.AT", "FL")})
    path = export_spreadsheet(SPEC, output_path=str(tmp_path / "a.xlsx"))["file_path"]
    wb = openpyxl.load_workbook(path)
    ws = wb["Subcategory Self-Evaluation"]
    rows = {r[0].value: r for r in ws.iter_rows(min_row=4)}
    assert len(rows) == 106 and rows["PR.AT-02"][4].value == LARGE and ws["C3"].value == "Function"
    rows["RS.MI-01"][4].value = rows["RS.MI-02"][4].value = FULL
    wb.save(path)
    res = import_spreadsheet(SPEC, file_path=path, persist=True)
    assert res["status"] == "SUCCESS" and score(res["data"], "RS.MI") == 4.0 and score(res["data"], "PR.AT") == 3.5


def test_extractions_merge_and_field_names():
    merged = etl_merge_extractions(SPEC, extractions=[
        {"document_metadata": {"organization_name": "Acme Bank"}, KEY: answers("PR.AT", "FL")},
        {"practice_responses": [{"subcategory_id": "RS.MI-01", "status": "Fully"}, {"id": "PR.AT-01", "response": "NI"}]},
    ], persist=False)
    assert {r["id"]: r["response"] for r in merged["data"][KEY]} == {"PR.AT-01": FULL, "PR.AT-02": LARGE, "RS.MI-01": FULL}
    data = use_standard_field_names(SPEC, {"practice_responses": [{"subcategory": "GV.OC-01", "answer": "LI", "evidence": "Charter"}]})
    assert data == {KEY: [{"id": "GV.OC-01", "response": "LI", "notes": "Charter"}]}


def test_excluding_a_category_drops_its_responses():
    update_assessment(SPEC, field_updates={f"{KEY}.{r['id']}": r["response"] for i in ("PR.AT", "RS.MI") for r in answers(i, "LL")}, **QUIET)
    update_assessment(SPEC, exclude_areas=["PR.AT"], **QUIET)
    assert {r["id"] for r in saved()[KEY]} == {"RS.MI-01", "RS.MI-02"}


def test_report_shows_the_method_and_what_is_left(tmp_path):
    data = {"document_metadata": {"organization_name": "Acme Bank"}, KEY: answers("PR.AT", "FN") + answers("GV.OC", "L----")}
    note = resolve_assumptions_and_limitations(SPEC, data)["Subcategory Coverage"][0]
    assert "3 of 106" in note and "sets no rule" in note and "averages" in note
    assert "was not completed" in resolve_assumptions_and_limitations(SPEC, {})["Subcategory Coverage"][0]
    json_store.persist_final_json(SPEC, data)
    out = str(tmp_path / "r.docx")
    build_cyber_document(SPEC, docx.Document(), saved(), "Acme Bank", output_path=out)
    doc = docx.Document(out)
    text = "\n".join(p.text for p in doc.paragraphs)
    cells = {c.text for t in doc.tables for r in t.rows for c in r.cells}
    assert "Subcategory Self-Evaluation" in text and "sets no rule" in text and "Practices to complete" not in text
    assert "PR.AT-02" in cells and "PR.AT-01" not in cells


@pytest.mark.parametrize("spec, known, unknown", [(SPEC, "PR.AT-01", "ID.AM-06"), (C2M2_SPEC, "ASSET-1a", "ASSET-9z")])
def test_text_that_cannot_be_used_is_reported(spec, known, unknown, tmp_path):
    (tmp_path / spec.json_filename).write_text(json.dumps({"document_metadata": {"organization_name": "Acme"}}))
    res = update_assessment(spec, update_request=f"Record {known} as fully implemented.", **QUIET)
    assert res["status"] == "SUCCESS" and res["warnings"] == []
    assert json_store.load_master_json(spec)[spec.responses_key] == [{"id": known, "response": FULL}]
    res = update_assessment(spec, update_request=f"Record {unknown} as fully implemented.", **QUIET)
    assert res["status"] == "ERROR" and unknown in res["error"] and res["saved"] is False
    assert len(json_store.load_master_json(spec)[spec.responses_key]) == 1
    res = record_interview_response(spec, answer_text=f"{unknown} is fully implemented")
    assert res["status"] == "ERROR" and unknown in res["error"] and res["saved"] is False
    assert update_assessment(spec, update_request="Update MFA coverage to 91%", **QUIET)["warnings"] == []
