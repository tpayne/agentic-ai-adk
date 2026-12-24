"""The C2M2 objective list follows DOE's v2.1 document, and older saved assessments are converted to it."""

import copy
import json

import openpyxl
import pytest

from process_toolkit import paths
from process_toolkit.c2m2.taxonomy import C2M2_FORMER_ITEMS, C2M2_SPEC
from process_toolkit.cyber_maturity import json_store
from process_toolkit.cyber_maturity.charts import resolve_profile
from process_toolkit.cyber_maturity.etl import etl_merge_extractions
from process_toolkit.cyber_maturity.spreadsheet import export_spreadsheet, import_spreadsheet
from process_toolkit.cyber_maturity.update import update_assessment
from process_toolkit.cyber_maturity.weights import resolve_weights

_ARCH = " as an Element of the Cybersecurity Architecture"
# Titles as printed in C2M2 v2.1 (June 2022), section 6. Every domain then ends with "Management Activities".
DOE_OBJECTIVES = {
    "ASSET": ["Manage IT and OT Asset Inventory", "Manage Information Asset Inventory", "Manage IT and OT Asset Configuration", "Manage Changes to IT and OT Assets"],
    "THREAT": ["Reduce Cybersecurity Vulnerabilities", "Respond to Threats and Share Threat Information"],
    "RISK": ["Establish and Maintain Cyber Risk Management Strategy and Program", "Identify Cyber Risk", "Analyze Cyber Risk", "Respond to Cyber Risk"],
    "ACCESS": ["Establish Identities and Manage Authentication", "Control Logical Access", "Control Physical Access"],
    "SITUATION": ["Perform Logging", "Perform Monitoring", "Establish and Maintain Situational Awareness"],
    "RESPONSE": ["Detect Cybersecurity Events", "Analyze Cybersecurity Events and Declare Incidents", "Respond to Cybersecurity Incidents", "Address Cybersecurity in Continuity of Operations"],
    "THIRD-PARTIES": ["Identify and Prioritize Third Parties", "Manage Third-Party Risk"],
    "WORKFORCE": ["Implement Workforce Controls", "Increase Cybersecurity Awareness", "Assign Cybersecurity Responsibilities", "Develop Cybersecurity Workforce"],
    "ARCHITECTURE": [
        "Establish and Maintain Cybersecurity Architecture Strategy and Program",
        f"Implement Network Protections{_ARCH}", f"Implement IT and OT Asset Security{_ARCH}", f"Implement Software Security{_ARCH}", f"Implement Data Security{_ARCH}",
    ],
    "PROGRAM": ["Establish Cybersecurity Program Strategy", "Establish and Maintain Cybersecurity Program"],
}


@pytest.fixture(autouse=True)
def output_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    return tmp_path


def former_assessment(**extra):
    rows = [{"id": old, "practice": name, "current_score": round(0.1 * i, 1)} for i, (name, (old, _)) in enumerate(C2M2_FORMER_ITEMS.items(), 1)]
    return {"document_metadata": {"organization_name": "Acme Power"}, "practice_assessments": rows, **extra}


def scores(data):
    return {p["id"]: p["current_score"] for d in resolve_profile(C2M2_SPEC, data)["domains"] for p in d["practices"]}


def test_objectives_match_the_doe_document():
    expected = {}
    for code, titles in DOE_OBJECTIVES.items():
        for n, title in enumerate([*titles, f"Management Activities for the {code} domain"], 1):
            expected[f"{code}-{n}"] = title
    assert len(expected) == 43
    assert {p.id: p.name for p in C2M2_SPEC.practices} == expected
    assert sum(p.default_weight for p in C2M2_SPEC.practices) == pytest.approx(100)


def test_every_objective_has_one_rated_question():
    asked = [q["item_id"] for tab in C2M2_SPEC.questionnaire_tabs for q in tab["items"] if q.get("item_id")]
    assert sorted(asked) == sorted(p.id for p in C2M2_SPEC.practices)


def test_a_former_assessment_is_converted_by_name(output_dir):
    data = former_assessment(
        actionable_recommendations=[{"id": "REC-01", "practice": "THREAT-2", "title": "Patch faster (THREAT-2, ARCH-1)"}],
        practice_weights={"preset": "enterprise_default", "is_custom": False, "practice_weights": {"Asset Configuration Management": 3.5}},
    )
    (output_dir / C2M2_SPEC.json_filename).write_text(json.dumps(data))
    loaded = json_store.load_master_json(C2M2_SPEC)
    got = scores(loaded)
    for i, (_, new) in enumerate(C2M2_FORMER_ITEMS.values(), 1):
        assert got[new] == round(0.1 * i, 1)
    assert sum(v is not None for v in got.values()) == 23, "objectives split off from a former one are not rated"
    rec = loaded["actionable_recommendations"][0]
    assert (rec["practice"], rec["title"]) == ("THREAT-1", "Patch faster (THREAT-1, ARCHITECTURE-2)")
    assert resolve_weights(C2M2_SPEC, loaded)["is_custom"] is False
    assert json_store.fill_empty_sections(C2M2_SPEC, copy.deepcopy(loaded)) == loaded, "converting twice changes nothing"


def test_custom_domain_weights_survive_the_conversion():
    former = {name: 100 / 23 for name in C2M2_FORMER_ITEMS}
    data = former_assessment(practice_weights={"preset": "enterprise_default", "is_custom": True, "practice_weights": former})
    weights = resolve_weights(C2M2_SPEC, json_store.fill_empty_sections(C2M2_SPEC, data))
    assert weights["is_custom"] and weights["domain_weights"]["asset_change_config"] == pytest.approx(300 / 23, abs=0.1)


def test_a_current_assessment_is_left_alone():
    data = {"practice_assessments": [{"id": "ASSET-3", "practice": "Asset Configuration Management", "current_score": 2.0}]}
    assert json_store.fill_empty_sections(C2M2_SPEC, copy.deepcopy(data)) == data


def _answer(path, answers):
    wb = openpyxl.load_workbook(path)
    left = dict(answers)
    for tab in C2M2_SPEC.questionnaire_tabs:
        for row in wb[tab["title"][:31]].iter_rows(min_row=4):
            if row[0].value in left:
                row[5].value = left.pop(row[0].value)
    assert not left
    wb.save(path)


def test_questionnaire_answers_rate_the_objectives():
    question = {q["item_id"]: q["id"] for tab in C2M2_SPEC.questionnaire_tabs for q in tab["items"] if q.get("item_id")}
    path = export_spreadsheet(C2M2_SPEC, blank_template=True)["file_path"]
    _answer(path, {"C2-OV-01": "Acme Power", question["ASSET-2"]: "MIL2 - Performed", question["RISK-5"]: "MIL0 - Not Performed", question["ACCESS-3"]: "N/A"})
    res = import_spreadsheet(C2M2_SPEC, path)
    assert res["persisted"], res["persist_message"]
    got = scores(res["data"])
    assert (got["ASSET-2"], got["RISK-5"], got["ACCESS-3"], got["ASSET-1"]) == (2.0, 0.0, None, None)

    # Changing an answer later changes the rating; leaving it alone keeps a score set elsewhere.
    path = export_spreadsheet(C2M2_SPEC)["file_path"]
    _answer(path, {question["ASSET-2"]: "MIL3 - Managed"})
    assert scores(import_spreadsheet(C2M2_SPEC, path)["data"])["ASSET-2"] == 3.0


def test_a_workbook_from_the_former_list_is_read_by_name():
    path = export_spreadsheet(C2M2_SPEC, blank_template=True)["file_path"]
    wb = openpyxl.load_workbook(path)
    row = next(r for r in wb["Weights & Practices"].iter_rows(min_row=4) if r[0].value == "THREAT-2")
    row[2].value, row[4].value = "Vulnerability Identification & Remediation", 2.5
    wb.save(path)
    _answer(path, {"C2-OV-01": "Acme Power"})
    got = scores(import_spreadsheet(C2M2_SPEC, path)["data"])
    assert (got["THREAT-1"], got["THREAT-2"]) == (2.5, None)


def test_former_extractions_and_workbook_data_are_converted_before_merging():
    expected = {new: round(0.1 * i, 1) for i, (_, new) in enumerate(C2M2_FORMER_ITEMS.values(), 1)}
    for kwargs in ({"extractions": [former_assessment()]}, {"extractions": [], "preparsed_xlsx_data": former_assessment()}):
        got = scores(etl_merge_extractions(C2M2_SPEC, persist=False, **kwargs)["data"])
        assert {k: v for k, v in got.items() if v is not None} == expected


def test_current_rows_keep_their_ids_next_to_former_ones():
    data = {"practice_assessments": [
        {"id": "THREAT-1", "practice": "Reduce Cybersecurity Vulnerabilities", "current_score": 2.0, "recommendation": "Finish THREAT-1"},
        {"id": "ASSET-2", "practice": "Asset Configuration Management", "current_score": 1.0},
    ]}
    rows = json_store.fill_empty_sections(C2M2_SPEC, data)["practice_assessments"]
    assert [(r["id"], r["current_score"]) for r in rows] == [("THREAT-1", 2.0), ("ASSET-3", 1.0)]
    assert rows[0]["recommendation"] == "Finish THREAT-1"


def test_an_answer_given_as_an_update_rates_only_its_objective(output_dir):
    (output_dir / C2M2_SPEC.json_filename).write_text(json.dumps({"document_metadata": {"organization_name": "Acme Power"}}))
    question = next(q for tab in C2M2_SPEC.questionnaire_tabs for q in tab["items"] if q.get("item_id") == "ASSET-1")
    quiet = {"regenerate_report": False, "regenerate_deck": False, "regenerate_spreadsheet": False}
    for level, score in (("MIL2", 2.0), ("MIL3", 3.0)):
        res = update_assessment(C2M2_SPEC, field_updates={question["target_field"]: level}, **quiet)
        assert res["status"] == "SUCCESS", res
        got = scores(json_store.load_master_json(C2M2_SPEC))
        assert {k: v for k, v in got.items() if v is not None} == {"ASSET-1": score}
