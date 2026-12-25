"""The C2M2 practice self-evaluation: practice list, cumulative levels, and every way to record responses."""

import copy
import json
from collections import Counter

import openpyxl
import pytest

from process_toolkit import paths
from process_toolkit.c2m2.taxonomy import C2M2_SPEC as SPEC
from process_toolkit.cyber_maturity import json_store
from process_toolkit.cyber_maturity.charts import resolve_profile
from process_toolkit.cyber_maturity.etl import etl_merge_extractions
from process_toolkit.cyber_maturity.interview import next_assessment_question, record_interview_response
from process_toolkit.cyber_maturity.practice_evaluation import evaluate_practices, normalize_response, responses_from_text
from process_toolkit.cyber_maturity.spreadsheet import export_spreadsheet, import_spreadsheet
from process_toolkit.cyber_maturity.update import update_assessment
from process_toolkit.cyber_maturity.validation import resolve_assumptions_and_limitations
from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC

QUIET = {"regenerate_report": False, "regenerate_deck": False, "regenerate_spreadsheet": False}
FULL, LARGE, PART, NOT = "Fully Implemented", "Largely Implemented", "Partially Implemented", "Not Implemented"


@pytest.fixture(autouse=True)
def output_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    (tmp_path / SPEC.json_filename).write_text(json.dumps({"document_metadata": {"organization_name": "Acme Power"}}))
    return tmp_path


def answers(item_id, letters):
    options = dict(zip("FLPN", (FULL, LARGE, PART, NOT)))
    ids = [p.id for p in SPEC.sub_practices if p.item_id == item_id]
    return [{"id": i, "response": options[c]} for i, c in zip(ids, letters) if c != "-"]


def level(item_id, letters):
    return evaluate_practices(SPEC, {"practice_responses": answers(item_id, letters)})["items"][item_id]["level"]


def scores(data):
    return {p["id"]: p["current_score"] for d in resolve_profile(SPEC, data)["domains"] for p in d["practices"] if p["current_score"] is not None}


def saved():
    return json_store.load_master_json(SPEC)


def test_practice_list_matches_doe_counts():
    # Practices per domain and per level in the C2M2 v2.1 document.
    assert len(SPEC.sub_practices) == len({p.id for p in SPEC.sub_practices}) == 356
    per_domain = Counter(SPEC.practice_by_id[p.item_id].domain_key for p in SPEC.sub_practices)
    assert [per_domain[d.key] for d in SPEC.domains] == [36, 30, 39, 35, 28, 49, 25, 32, 58, 24]
    assert Counter(p.level for p in SPEC.sub_practices) == {1: 56, 2: 166, 3: 134}
    assert all(p.summary and "{" not in p.summary for p in SPEC.sub_practices)
    by_item = {i.id: [p.level for p in SPEC.sub_practices if p.item_id == i.id] for i in SPEC.practices}
    assert all(v == sorted(v) for v in by_item.values())
    assert [i for i, v in by_item.items() if 1 not in v] == [
        "ASSET-5", "THREAT-3", "RISK-5", "ACCESS-4", "SITUATION-3", "SITUATION-4", "RESPONSE-5", "THIRD-PARTIES-3", "WORKFORCE-5", "ARCHITECTURE-4", "ARCHITECTURE-6", "PROGRAM-3",
    ]


@pytest.mark.parametrize("letters, expected", [
    ("LFLLF", 3),
    ("LFLLP", 2),
    ("LFPLF", 1),  # a MIL3 practice does not make up for a missing MIL2 one
    ("PFFFF", 0),
    ("L----", None),  # nothing said about MIL2
    ("LFL--", None),
    ("LP---", 1),  # one failed MIL2 practice already settles it
    ("-P---", None),  # MIL1 is unknown, so the result could be 0 or 1
])
def test_levels_are_cumulative_and_missing_answers_stay_open(letters, expected):
    assert level("ASSET-3", letters) == expected


@pytest.mark.parametrize("letters, expected", [("NPNNNN", 0), ("LPNNNN", 1), ("LLNNNN", 2), ("NP----", None)])
def test_an_objective_without_mil1_practices_needs_something_performed(letters, expected):
    assert level("ASSET-5", letters) == expected


def test_domain_level_needs_the_whole_domain():
    rows = [r for p in SPEC.practices if p.domain_key == "threat_vulnerability" for r in answers(p.id, "F" * 20)]
    data = {"practice_responses": rows}
    assert evaluate_practices(SPEC, data)["domains"]["threat_vulnerability"]["level_label"] == "MIL3"
    data["assessment_metadata"] = {"excluded_items": ["THREAT-3"]}
    assert evaluate_practices(SPEC, data)["domains"]["threat_vulnerability"]["level"] is None
    rows[0]["response"] = PART
    del data["assessment_metadata"]
    result = evaluate_practices(SPEC, data)["domains"]["threat_vulnerability"]
    assert (result["level_label"], [g["id"] for g in result["gaps"]]) == ("MIL0", ["THREAT-1a"])


@pytest.mark.parametrize("raw, expected", [("LI", LARGE), ("fully", FULL), ("Not implemented", NOT), ("not", None), ("yes", None), ("", None)])
def test_response_names(raw, expected):
    assert normalize_response(raw) == expected


def test_responses_in_plain_words():
    text = "ASSET-1a and ASSET-1b are largely implemented; THIRD-PARTIES-2c: PI. ASSET-1c from partially to fully implemented, ASSET-1 is fully covered."
    assert responses_from_text(SPEC, text) == {"ASSET-1a": LARGE, "ASSET-1b": LARGE, "THIRD-PARTIES-2c": PART, "ASSET-1c": FULL}
    assert responses_from_text(SPEC, "ASSET-1a is not fully implemented") == {}
    assert responses_from_text(NIST_CSF_SPEC, "ASSET-1a is fully implemented") == {}


def test_update_rates_the_objective_and_reports_a_conflicting_score():
    res = update_assessment(SPEC, "ASSET-3a is fully implemented. ASSET-3b: LI, ASSET-3c: LI, ASSET-3d: LI, ASSET-3e: NI", **QUIET)
    assert res["status"] == "SUCCESS", res
    assert scores(saved()) == {"ASSET-3": 2.0}
    row = saved()["practice_assessments"][0]
    assert (row["current_score"], row["current_maturity"], row["score_source"]) == (2.0, "MIL2", "practices")

    res = update_assessment(SPEC, item_updates=[{"id": "ASSET-3", "current_score": 3.0}], **QUIET)
    assert "ASSET-3" in res["warnings"][0] and scores(saved()) == {"ASSET-3": 2.0}

    dims = dict.fromkeys(("governance", "process", "people", "automation", "metrics"), 2)
    res = update_assessment(SPEC, dimension_updates=[{"practice": "ASSET-3", **dims}], **QUIET)
    assert "ASSET-3" in res["warnings"][0] and scores(saved()) == {"ASSET-3": 2.0}

    res = update_assessment(SPEC, field_updates={"practice_responses.ASSET-3e": {"response": "Fully Implemented", "notes": "Drift alerts"}}, **QUIET)
    assert not res["warnings"] and scores(saved()) == {"ASSET-3": 3.0}
    assert saved()["practice_responses"][-1] == {"id": "ASSET-3e", "response": FULL, "notes": "Drift alerts"}

    # Without the response that settled it, the score falls back to the dimension ratings.
    assert update_assessment(SPEC, field_updates={"practice_responses.ASSET-3e": ""}, **QUIET)["status"] == "SUCCESS"
    assert scores(saved()) == {"ASSET-3": 1.5}


def test_a_score_from_responses_goes_when_they_no_longer_settle_it():
    update_assessment(SPEC, "ASSET-3a: NI", **QUIET)
    assert scores(saved()) == {"ASSET-3": 0.0}
    update_assessment(SPEC, field_updates={"practice_responses.ASSET-3a": ""}, **QUIET)
    assert scores(saved()) == {}


@pytest.mark.parametrize("updates", [{"practice_responses.ASSET-9z": FULL}, {"practice_responses.ASSET-1a": "mostly"}])
def test_bad_responses_are_refused(updates):
    res = update_assessment(SPEC, field_updates=updates, **QUIET)
    assert res["status"] == "ERROR" and "practice_responses" in res["error"]
    assert not saved().get("practice_responses")


def test_an_authored_assessment_is_rated_from_its_responses():
    data = {"document_metadata": {"organization_name": "Acme Power"}, "practice_responses": answers("ASSET-3", "LLLLN")}
    assert json_store.persist_final_json(SPEC, copy.deepcopy(data)).startswith("SUCCESS")
    assert scores(saved()) == {"ASSET-3": 2.0} and saved()["executive_summary"]["maturity_score"] == 2.0
    data["practice_responses"][0]["response"] = "sort of"
    assert "ASSET-3a" in json_store.persist_final_json(SPEC, data)


def test_interview_lists_and_records_practices():
    res = record_interview_response(SPEC, step_id="org_and_scope", answer_text="Acme Power")
    res = record_interview_response(SPEC, step_id="spend_and_exposure", response_status="not_known")
    question = res["next_question"]
    assert question["step_id"] == "asset_change_config" and len(question["practices"]) == 36
    assert question["practices"][0]["id"] == "ASSET-1a" and question["response_options"][0] == FULL
    record_interview_response(SPEC, step_id="asset_change_config", answer_text="ASSET-3a is largely implemented, ASSET-3b: not implemented")
    assert scores(saved())["ASSET-3"] == 1.0
    assert "practices" not in (next_assessment_question(NIST_CSF_SPEC)["next_question"])


def test_an_interview_field_answer_rates_only_its_objective():
    question = next(q for tab in SPEC.questionnaire_tabs for q in tab["items"] if q.get("item_id") == "ASSET-1")
    res = record_interview_response(SPEC, step_id="asset_change_config", field_updates={question["target_field"]: "MIL2"})
    assert res["saved"] and scores(saved()) == {"ASSET-1": 2.0}


def test_workbook_round_trip():
    tab = "Practice Self-Evaluation"
    path = export_spreadsheet(SPEC, blank_template=True)["file_path"]
    wb = openpyxl.load_workbook(path)
    rows = {r[0].value: r for r in wb[tab].iter_rows(min_row=4)}
    assert len(rows) == 356
    for row in answers("ASSET-3", "LFLLN"):
        rows[row["id"]][4].value = row["response"]
    rows["ASSET-3e"][6].value = "No drift detection"
    rows["ASSET-1a"][6].value = "To be confirmed"
    wb["Cover & Guide"]["B5"].value = "Acme Power"
    wb.save(path)
    res = import_spreadsheet(SPEC, path)
    assert res["persisted"], res["persist_message"]
    assert scores(res["data"]) == {"ASSET-3": 2.0} and any("ASSET-1a" in w for w in res["warnings"])

    before = saved()
    path = export_spreadsheet(SPEC)["file_path"]
    again = import_spreadsheet(SPEC, path)
    assert again["data"]["practice_responses"] == before["practice_responses"] and scores(again["data"]) == scores(before)

    wb = openpyxl.load_workbook(path)
    next(r for r in wb[tab].iter_rows(min_row=4) if r[0].value == "ASSET-3b")[4].value = "maybe"
    wb.save(path)
    assert "ASSET-3b" in import_spreadsheet(SPEC, path)["error"]


def test_a_typed_score_does_not_beat_the_responses():
    update_assessment(SPEC, field_updates={f"practice_responses.{r['id']}": r["response"] for r in answers("ASSET-3", "LLLLN")}, **QUIET)
    path = export_spreadsheet(SPEC)["file_path"]
    wb = openpyxl.load_workbook(path)
    next(r for r in wb["Weights & Practices"].iter_rows(min_row=4) if r[0].value == "ASSET-3")[4].value = 3.0
    wb.save(path)
    res = import_spreadsheet(SPEC, path)
    assert scores(res["data"]) == {"ASSET-3": 2.0} and any("ASSET-3" in w for w in res["warnings"])


def test_merging_keeps_the_first_response_and_reports_the_rest():
    first = {"document_metadata": {"organization_name": "Acme Power"}, "practice_responses": answers("ASSET-3", "LLLLN")}
    second = {"practice_responses": [{"id": "ASSET-3a", "response": "PI"}, {"id": "ASSET-3x", "response": "FI"}, {"id": "ASSET-1a", "response": "FI"}]}
    res = etl_merge_extractions(SPEC, [first, second], persist=False)
    assert {r["id"]: r["response"] for r in res["data"]["practice_responses"]} == {**{r["id"]: r["response"] for r in first["practice_responses"]}, "ASSET-1a": FULL}
    assert any("ASSET-3a" in c for c in res["discrepancies"]) and any("ASSET-3x" in c for c in res["discrepancies"])


def test_scoping_out_an_objective_drops_its_responses():
    updates = {f"practice_responses.{r['id']}": r["response"] for i in ("ASSET-3", "ASSET-4") for r in answers(i, "LLLLLLLLL")}
    update_assessment(SPEC, field_updates=updates, **QUIET)
    assert update_assessment(SPEC, exclude_areas=["ASSET-3"], **QUIET)["status"] == "SUCCESS"
    assert {r["id"][:-1] for r in saved()["practice_responses"]} == {"ASSET-4"}
    assert scores(saved()) == {"ASSET-4": 3.0}


def test_the_limitation_says_what_was_actually_done():
    def note(rows):
        return resolve_assumptions_and_limitations(SPEC, {"practice_responses": rows})["Practice Coverage"][0]

    assert "rated as a whole" in note([]) and "was not completed" in note([])
    assert "5 of 356" in note(answers("ASSET-3", "LLLLN")) and "rated as a whole" in note(answers("ASSET-3", "LLLLN"))
    everything = [{"id": p.id, "response": FULL} for p in SPEC.sub_practices]
    assert "356 of 356" in note(everything) and "rated as a whole" not in note(everything)
    assert "Practice Coverage" not in resolve_assumptions_and_limitations(NIST_CSF_SPEC, {})
