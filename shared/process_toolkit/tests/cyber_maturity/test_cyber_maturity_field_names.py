"""Assessments written with other field names, as a live agent run produced them, keep their content."""

import copy
import json
import os
import re
import shutil
from pathlib import Path

import docx
import pytest

from process_toolkit import paths
from process_toolkit.c2m2.taxonomy import C2M2_SPEC
from process_toolkit.cyber_maturity.deck import generate_cyber_deck
from process_toolkit.cyber_maturity.etl import etl_merge_extractions
from process_toolkit.cyber_maturity.field_names import maturity_level, use_standard_field_names
from process_toolkit.cyber_maturity.json_store import load_master_json, persist_final_json, validate_json
from process_toolkit.cyber_maturity.spreadsheet import export_spreadsheet, import_spreadsheet
from process_toolkit.docgen.generation import create_standard_doc_from_file
from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC

REPO = Path(__file__).resolve().parents[4]
EXAMPLES = REPO / "samples/GCP/ProcessEngineering/examples"
SPECS = [C2M2_SPEC, NIST_CSF_SPEC]
FOLDERS = {"c2m2": "C2M2", "nist_csf": "NIST_CSF"}

AS_WRITTEN_BY_AN_AGENT = {
    "document_metadata": {"organization_name": "Northstar Financial Group"},
    "executive_summary": {"overall_maturity": "Tier 2 - Risk Informed"},
    "csf_functions": {"Govern": {"maturity": "Tier 2", "findings": "Supplier review backlog."}},
    "category_assessments": [
        {"category_id": "GV.SC", "category_name": "Cybersecurity Supply Chain Risk Management", "function": "Govern",
         "maturity_score": 2.3, "implementation_tier": "Tier 2 - Risk Informed", "findings": "Supplier reviews are overdue."},
    ],
    "operational_kpis": {"mfa_coverage_pct": 86, "mttr_hours": 9.5, "edr_siem_coverage_pct": {"value": 82}, "mttd_minutes": 90, "mfa_target_pct": 99},
    "dimension_assessments": [{"dimension": "Process", "score": 2.6, "description": "Some automation."}],
    "observations_and_findings": [{"id": "FIND-05,severity:High", "title": "Recovery drills", "function": "Recover", "severity": "Medium"}],
    "actionable_recommendations": [{"id": "REC-01", "recommendation": "Monitor suppliers continuously.", "target_function": "Govern", "estimated_effort": "Medium", "priority": "High"}],
    "top_risks": [{"risk_id": "R-01", "risk_name": "Supply Chain Breach", "likelihood": "High", "impact": "High", "mitigation_status": "Partial"}],
}


@pytest.fixture(autouse=True)
def _output(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path / "out"))
    os.makedirs(tmp_path / "out")


def test_other_field_names_are_moved_to_the_ones_the_reports_read():
    message = persist_final_json(NIST_CSF_SPEC, copy.deepcopy(AS_WRITTEN_BY_AN_AGENT))
    assert message.startswith("SUCCESS")
    assert "dimension_assessments: 1 row(s)" in message and "mttd_minutes" in message
    data = load_master_json(NIST_CSF_SPEC)

    row = data["category_assessments"][0]
    assert (row["id"], row["current_score"], row["current_maturity"]) == ("GV.SC", 2.3, "Tier 2")
    assert row["current_situation"] == "Supplier reviews are overdue."
    assert data["csf_functions"]["govern"]["maturity"] == "Tier 2"
    kpis = data["operational_kpis"]
    assert (kpis["mfa_coverage_percentage"], kpis["mttr_containment_hours"], kpis["edr_siem_asset_coverage_percentage"]) == (86, 9.5, 82)
    assert "mttd_hours" not in kpis and kpis["mttd_minutes"] == 90  # never read minutes as hours
    assert data["observations_and_findings"][0]["id"] == "FIND-05"
    rec = data["actionable_recommendations"][0]
    assert (rec["title"], rec["domain"], rec["effort"]) == ("Monitor suppliers continuously", "Govern", "Medium")
    risk = data["top_risks"][0]
    assert (risk["id"], risk["title"], risk["mitigation"]) == ("R-01", "Supply Chain Breach", "Mitigation status: Partial")


def test_every_file_builds_from_an_assessment_saved_before_the_fix():
    Path(paths.output_path(NIST_CSF_SPEC.json_filename)).write_text(json.dumps(AS_WRITTEN_BY_AN_AGENT))
    message = create_standard_doc_from_file("Northstar", "nist_csf")
    assert "ERROR" not in message
    report = next(Path(paths.OUTPUT_DIR).glob("*.docx"))
    doc = docx.Document(str(report))
    text = "\n".join([p.text for p in doc.paragraphs] + [c.text for t in doc.tables for r in t.rows for c in r.cells])
    assert "Supply Chain Breach" in text and "Monitor suppliers continuously" in text
    generate_cyber_deck(NIST_CSF_SPEC, load_master_json(NIST_CSF_SPEC))
    assert export_spreadsheet(NIST_CSF_SPEC)["status"] == "SUCCESS"


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.schema_type)
@pytest.mark.parametrize("shape", ["one field per row", "lists", "text"])
def test_incomplete_or_oddly_shaped_rows_never_stop_a_report(spec, shape):
    data = json.loads((EXAMPLES / FOLDERS[spec.schema_type] / spec.json_filename).read_text())
    for section in ("top_risks", "observations_and_findings", "actionable_recommendations", "stakeholder_interviews", "maturity_matrix", "dimension_assessments", "glossary_and_references"):
        rows = data.get(section) or []
        data[section] = {
            "one field per row": [{k: v} for r in rows[:2] for k, v in r.items()],
            "lists": [{k: ["a", "b"] for k in r} for r in rows],
            "text": ["a sentence"],
        }[shape]
    if shape == "text":
        data["executive_summary"] = "The program is improving."
    Path(paths.output_path(spec.json_filename)).write_text(json.dumps(data))
    assert "ERROR" not in create_standard_doc_from_file("X", spec.schema_type)
    generate_cyber_deck(spec, load_master_json(spec))
    assert export_spreadsheet(spec)["status"] == "SUCCESS"


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.schema_type)
def test_the_examples_are_left_as_they_are(spec):
    data = json.loads((EXAMPLES / FOLDERS[spec.schema_type] / spec.json_filename).read_text())
    assert use_standard_field_names(spec, copy.deepcopy(data)) == data
    assert validate_json(spec, data)["warnings"] == []


def test_captured_values_win_and_ambiguous_kpis_are_left_alone():
    data = {"top_risks": [{"title": "Kept", "risk_name": "Other"}], "operational_kpis": {"mfa_workforce_pct": 90, "mfa_privileged_pct": 70}}
    use_standard_field_names(NIST_CSF_SPEC, data)
    assert data["top_risks"][0]["title"] == "Kept"
    assert data["operational_kpis"] == {"mfa_workforce_pct": 90, "mfa_privileged_pct": 70}


def test_maturity_level_wordings():
    assert [maturity_level(NIST_CSF_SPEC, v) for v in ("Tier 3 - Repeatable", "tier-2", 4, "Unknown")] == ["Tier 3", "Tier 2", "Tier 4", "Unknown"]
    assert [maturity_level(C2M2_SPEC, v) for v in ("MIL 2", "MIL-1 (Initiated)", 0, "MIL10")] == ["MIL2", "MIL1", "MIL0", "MIL10"]


def test_extractions_with_other_field_names_merge_into_the_same_item():
    result = etl_merge_extractions(C2M2_SPEC, [
        {"document_metadata": {"organization_name": "GridCore"}, "practice_assessments": [{"objective_id": "THREAT-1", "objective": "Reduce Cybersecurity Vulnerabilities", "maturity_score": 2}]},
    ], persist=False)
    row = next(r for r in result["data"]["practice_assessments"] if r.get("id") == "THREAT-1")
    assert row["current_score"] == 2


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.schema_type)
def test_a_folder_with_a_completed_workbook_is_imported_exactly(spec, tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    example = EXAMPLES / FOLDERS[spec.schema_type]
    shutil.copy(example / f"{spec.schema_type}_example_populated.xlsx", folder)
    shutil.copy(EXAMPLES / "FinOps/finops_assessment_example_populated.xlsx", folder)
    persist_final_json(spec, {"document_metadata": {"organization_name": "Someone Else"}, "top_risks": [{"title": "Old risk"}], "executive_summary": {"executive_takeaway": "Old"}})

    result = import_spreadsheet(spec, str(folder), seed_from_baseline=False)
    saved = json.loads((example / spec.json_filename).read_text())
    assert result["status"] == "SUCCESS" and result["persisted"] and "data" not in result
    assert result["other_files"] == ["finops_assessment_example_populated.xlsx"]
    assert result["rated_items"] == len(spec.practices)
    assert result["maturity_score"] == saved["executive_summary"]["maturity_score"]
    assert "Old risk" not in json.dumps(load_master_json(spec))


def test_a_folder_without_one_saves_nothing(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    shutil.copy(EXAMPLES / "FinOps/finops_assessment_example_populated.xlsx", folder)
    shutil.copy(EXAMPLES / "NIST_CSF/nist_csf_questionnaire.xlsx", folder)  # blank
    assert import_spreadsheet(NIST_CSF_SPEC, str(folder))["status"] == "NO_WORKBOOK"
    assert not os.path.exists(paths.output_path(NIST_CSF_SPEC.json_filename))


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.schema_type)
def test_agents_are_told_the_field_names_the_reports_read(spec):
    k = spec.schema_type
    gcp, neurosan = REPO / "samples/GCP/ProcessEngineering/instructions", REPO / "samples/Neurosan/ProcessEngineering/registries"
    for path in (gcp / k / f"{k}_agent.txt", gcp / k / "chunk_extractor_agent.txt", neurosan / f"{k}.hocon", neurosan / f"{k}_update.hocon", neurosan / f"{k}_chunk_extractor.hocon"):
        guide = re.search(r"FIELD NAMES:.*?list of sentences\)", path.read_text(), re.S).group(0)
        assert all(kpi in guide for kpi in spec.operational_kpis()), path
        assert f"{spec.items_key} rows: id" in guide and "top_risks rows: id, title, severity" in guide, path
    for path in (gcp / k / "analysis_agent.txt", neurosan / f"{k}.hocon"):
        assert f"import_{k}_spreadsheet(file_path=<directory path>, seed_from_baseline=" in path.read_text(), path
