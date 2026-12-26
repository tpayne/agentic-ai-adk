"""End-to-end tests for generating Portfolio Backlogs (.xlsx + .json) and
MS Project / PERT-CPM plans from saved FinOps, ITSM Maturity, C2M2 and NIST CSF 2.0 assessments."""

import json
import re
import shutil
from pathlib import Path

import pytest
from openpyxl import load_workbook

from process_toolkit import paths
from process_toolkit.docgen.project_plan_export import build_portfolio_backlog_project_plan
from process_toolkit.portfolio_backlog.portfolio_backlog import (
    get_role_benchmark,
    load_portfolio_backlog,
    save_portfolio_backlog,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
FINOPS_EXAMPLE = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples" / "FinOps" / "finops_data.json"
ITSM_EXAMPLE = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "examples" / "ITSM_Maturity" / "itsm_maturity_data.json"


def _sample_assessment_backlog(source_artifact: str, source_name: str, traces_epic1, traces_epic2, roles):
    return {
        "name": f"{source_name} Remediation Backlog",
        "summary": f"Prioritized implementation backlog grounded in {source_name}.",
        "source_artifact": source_artifact,
        "source_name": source_name,
        "timescale_weeks": 12,
        "roles": [{"name": r, "allocation_percent": 50} for r in roles],
        "epics": [
            {
                "id": "EPIC-001",
                "title": "Phase 1: Immediate Stabilization & Quick Wins",
                "description": "Address critical findings and quick-win recommendations.",
                "strategic_theme": "Stabilization",
                "traces_to": list(traces_epic1),
                "dependencies": [],
                "timing": "Weeks 1-4",
                "priority_components": {"user_business_value": 13, "time_criticality": 13, "risk_reduction": 13},
                "job_size": 8,
                "features": [
                    {
                        "id": "FEAT-001",
                        "title": "Governance & Baseline Controls",
                        "description": "Establish immediate governance guardrails.",
                        "strategic_theme": "Stabilization",
                        "traces_to": list(traces_epic1),
                        "dependencies": [],
                        "timing": "Weeks 1-4",
                        "priority_components": {"user_business_value": 13, "time_criticality": 13, "risk_reduction": 13},
                        "job_size": 5,
                        "stories": [
                            {
                                "id": "STORY-001",
                                "title": "Define and ratify remediation policy and ownership charter",
                                "description": "Establish clear executive ownership and baseline KPIs.",
                                "strategic_theme": "Stabilization",
                                "traces_to": [traces_epic1[0]],
                                "dependencies": [],
                                "timing": "Weeks 1-2",
                                "duration_days": 5,
                                "priority_components": {"user_business_value": 8, "time_criticality": 13, "risk_reduction": 8},
                                "job_size": 3,
                                "resources": [{"name": roles[0], "allocation_percent": 60}, {"name": roles[1], "allocation_percent": 40}],
                                "acceptance_criteria": [
                                    "Policy document ratified by steering committee",
                                    "Named owners assigned for every priority finding",
                                    "Baseline KPI dashboard published",
                                ],
                            },
                            {
                                "id": "STORY-002",
                                "title": "Deploy automated enforcement guardrails and reporting",
                                "description": "Implement automated checks to prevent regression.",
                                "strategic_theme": "Stabilization",
                                "traces_to": [traces_epic1[-1]],
                                "dependencies": ["STORY-001"],
                                "timing": "Weeks 3-4",
                                "duration_days": 5,
                                "priority_components": {"user_business_value": 13, "time_criticality": 8, "risk_reduction": 13},
                                "job_size": 3,
                                "resources": [{"name": roles[1], "allocation_percent": 70}, {"name": roles[0], "allocation_percent": 30}],
                                "acceptance_criteria": [
                                    "Automated checks run in CI/CD or platform workflows",
                                    "Non-compliant items trigger actionable alerts",
                                    "Weekly compliance trend published",
                                ],
                            },
                        ],
                    }
                ],
            },
            {
                "id": "EPIC-002",
                "title": "Phase 2: Automation & Scale-Up",
                "description": "Scale process maturity and automation across teams.",
                "strategic_theme": "Scale & Optimization",
                "traces_to": list(traces_epic2),
                "dependencies": ["EPIC-001"],
                "timing": "Weeks 5-12",
                "priority_components": {"user_business_value": 13, "time_criticality": 8, "risk_reduction": 8},
                "job_size": 8,
                "features": [
                    {
                        "id": "FEAT-002",
                        "title": "Operational Automation & Continuous Improvement",
                        "description": "Roll out automated workflows and operational cadences.",
                        "strategic_theme": "Scale & Optimization",
                        "traces_to": list(traces_epic2),
                        "dependencies": ["FEAT-001"],
                        "timing": "Weeks 5-12",
                        "priority_components": {"user_business_value": 8, "time_criticality": 8, "risk_reduction": 8},
                        "job_size": 5,
                        "stories": [
                            {
                                "id": "STORY-003",
                                "title": "Implement target workflow automation and telemetry integration",
                                "description": "Automate recurring remediation and operational reviews.",
                                "strategic_theme": "Scale & Optimization",
                                "traces_to": [traces_epic2[0]],
                                "dependencies": ["STORY-002"],
                                "timing": "Weeks 5-8",
                                "duration_days": 5,
                                "priority_components": {"user_business_value": 8, "time_criticality": 8, "risk_reduction": 8},
                                "job_size": 5,
                                "resources": [{"name": roles[1], "allocation_percent": 80}, {"name": roles[0], "allocation_percent": 20}],
                                "acceptance_criteria": [
                                    "Automated workflow deployed across production scope",
                                    "Telemetry feeds executive scorecard with zero manual CSV exports",
                                    "Runbook handed over to operations team",
                                ],
                            }
                        ],
                    }
                ],
            },
        ],
    }


def test_finops_assessment_backlog_and_project_plan_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    shutil.copyfile(FINOPS_EXAMPLE, tmp_path / "finops_data.json")

    with open(FINOPS_EXAMPLE, encoding="utf-8") as f:
        finops_data = json.load(f)
    rec_ids = [r["id"] for r in finops_data["actionable_recommendations"][:2]]
    find_ids = [r["id"] for r in finops_data["observations_and_findings"][:1]]

    backlog = _sample_assessment_backlog(
        source_artifact="finops_assessment",
        source_name="Acme FinOps Assessment",
        traces_epic1=[rec_ids[0], find_ids[0]],
        traces_epic2=[rec_ids[1]],
        roles=["FinOps Lead", "Cloud FinOps Architect"],
    )

    state = {}
    save_msg = save_portfolio_backlog(backlog, state)
    assert save_msg.startswith("SUCCESS"), save_msg

    loaded = load_portfolio_backlog(state)
    assert loaded["status"] == "OK"
    assert loaded["source_artifact"] == "finops_assessment"
    assert "requirements_reference" in loaded
    assert rec_ids[0] in loaded["requirements_reference"]
    assert find_ids[0] in loaded["requirements_reference"]
    assert "unresolved_traces" not in loaded
    # Unreferenced capability IDs must NOT be auto-sprayed onto Epics
    assert loaded["epics"][0]["traces_to"] == [rec_ids[0], find_ids[0]]
    assert set(loaded["requirements_reference"]) == {rec_ids[0], rec_ids[1], find_ids[0]}

    xlsx_path = tmp_path / "portfolio_backlog.xlsx"
    assert xlsx_path.is_file()
    wb = load_workbook(xlsx_path, data_only=False)
    assert "Assumptions" in wb.sheetnames
    backlog_sheet = wb["Enterprise Agile Backlog"]
    assert backlog_sheet["B6"].alignment.wrap_text is True
    assert backlog_sheet["C6"].alignment.wrap_text is True
    assert backlog_sheet.row_dimensions[6].height >= 48

    # Export MSPDI XML + PERT/CPM directly from the saved FinOps remediation backlog
    plan_result = build_portfolio_backlog_project_plan()
    assert "successfully exported" in plan_result.lower(), plan_result
    assert (tmp_path / "portfolio_backlog_project_plan.xml").is_file()
    assert (tmp_path / "portfolio_backlog_pert_cpm.png").is_file()


def test_itsm_maturity_assessment_backlog_and_project_plan_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    shutil.copyfile(ITSM_EXAMPLE, tmp_path / "itsm_maturity_data.json")

    with open(ITSM_EXAMPLE, encoding="utf-8") as f:
        itsm_data = json.load(f)
    rec_ids = [r["id"] for r in itsm_data["actionable_recommendations"][:2]]
    risk_ids = [r["risk_id"] for r in itsm_data["top_risks"][:1]]

    backlog = _sample_assessment_backlog(
        source_artifact="itsm_maturity_assessment",
        source_name="Global ITSM Maturity Assessment",
        traces_epic1=[rec_ids[0], risk_ids[0]],
        traces_epic2=[rec_ids[1]],
        roles=["ITSM Process Architect", "ITSM Platform Engineer"],
    )

    state = {}
    save_msg = save_portfolio_backlog(backlog, state)
    assert save_msg.startswith("SUCCESS"), save_msg

    loaded = load_portfolio_backlog(state)
    assert loaded["status"] == "OK"
    assert loaded["source_artifact"] == "itsm_maturity_assessment"
    assert "requirements_reference" in loaded
    assert rec_ids[0] in loaded["requirements_reference"]
    assert risk_ids[0] in loaded["requirements_reference"]
    assert "unresolved_traces" not in loaded
    # Unreferenced practice IDs must NOT be auto-sprayed onto Epics
    assert loaded["epics"][0]["traces_to"] == [rec_ids[0], risk_ids[0]]
    assert set(loaded["requirements_reference"]) == {rec_ids[0], rec_ids[1], risk_ids[0]}

    plan_result = build_portfolio_backlog_project_plan()
    assert "successfully exported" in plan_result.lower(), plan_result
    assert (tmp_path / "portfolio_backlog_project_plan.xml").is_file()
    assert (tmp_path / "portfolio_backlog_pert_cpm.png").is_file()


CYBER_CASES = [
    ("c2m2_assessment", "C2M2", "c2m2_data.json", "ACCESS-2", "U.S. Department of Energy"),
    ("nist_csf_assessment", "NIST_CSF", "nist_csf_data.json", "PR.AA", "endorsed by, or certified by NIST"),
]


@pytest.mark.parametrize("source, folder, data_file, item_id, notice", CYBER_CASES)
def test_cyber_assessment_backlog_and_project_plan_end_to_end(tmp_path, monkeypatch, source, folder, data_file, item_id, notice):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    shutil.copyfile(FINOPS_EXAMPLE.parents[1] / folder / data_file, tmp_path / data_file)
    backlog = _sample_assessment_backlog(source, f"{folder} Assessment", ["REC-01", "R1", item_id], ["REC-02", "FIND-01"], ["CISO", "IAM Engineer"])
    state = {}
    assert save_portfolio_backlog(backlog, state).startswith("SUCCESS")
    loaded = load_portfolio_backlog(state)
    assert loaded["source_artifact"] == source and "unresolved_traces" not in loaded
    assert set(loaded["requirements_reference"]) == {"REC-01", "R1", item_id, "REC-02", "FIND-01"}
    assert "successfully exported" in build_portfolio_backlog_project_plan().lower()
    assert notice in (tmp_path / "portfolio_backlog_project_plan.xml").read_text(encoding="utf-8")
    assert (tmp_path / "portfolio_backlog_pert_cpm.png").is_file()


@pytest.mark.parametrize("source, folder, data_file, item_id, notice", CYBER_CASES)
def test_committed_cyber_example_backlogs_trace_to_their_assessment(source, folder, data_file, item_id, notice):
    example = FINOPS_EXAMPLE.parents[1] / folder
    backlog = json.loads((example / "portfolio_backlog.json").read_text(encoding="utf-8"))
    data = json.loads((example / data_file).read_text(encoding="utf-8"))
    known = {r["id"] for key in ("actionable_recommendations", "observations_and_findings", "top_risks") for r in data[key]}
    known |= {r["id"] for r in data.get("practice_assessments") or data["category_assessments"]}
    features = [f for e in backlog["epics"] for f in e["features"]]
    stories = [s for f in features for s in f["stories"]]
    assert (backlog["source_artifact"], len(backlog["epics"]), len(features), len(stories)) == (source, 3, 6, 18)
    traced = {t for row in [*backlog["epics"], *features, *stories] for t in row["traces_to"]}
    assert traced <= known
    assert {r["id"] for r in data["actionable_recommendations"]} <= traced
    assert notice in (example / "portfolio_backlog_project_plan.xml").read_text(encoding="utf-8")


def test_parallel_features_with_overlapping_timing_do_not_chain_serially(tmp_path, monkeypatch):
    import xml.etree.ElementTree as ET

    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    backlog = {
        "name": "Parallel Phase Plan",
        "summary": "Verify overlapping explicit feature windows run in parallel.",
        "source_artifact": "itsm_maturity_assessment",
        "source_name": "ITSM Test",
        "timescale_weeks": 8,
        "epics": [
            {
                "id": "EPIC-001",
                "title": "Phase 1: Parallel Tracks",
                "description": "Two independent tracks in Weeks 1-4.",
                "strategic_theme": "Stabilization",
                "traces_to": ["REC-01"],
                "dependencies": [],
                "timing": "Weeks 1-4",
                "priority_components": {"user_business_value": 13, "time_criticality": 13, "risk_reduction": 13},
                "job_size": 13,
                "features": [
                    {
                        "id": "FEAT-001",
                        "title": "Track A",
                        "description": "Track A workstream.",
                        "strategic_theme": "Stabilization",
                        "traces_to": ["REC-01"],
                        "dependencies": [],
                        "timing": "Weeks 1-4",
                        "priority_components": {"user_business_value": 13, "time_criticality": 13, "risk_reduction": 13},
                        "job_size": 8,
                        "stories": [
                            {
                                "id": "STORY-001",
                                "title": "Track A Story 1",
                                "description": "d",
                                "strategic_theme": "Stabilization",
                                "traces_to": ["REC-01"],
                                "dependencies": [],
                                "timing": "Weeks 1-4",
                                "duration_days": 20,
                                "priority_components": {"user_business_value": 13, "time_criticality": 13, "risk_reduction": 13},
                                "job_size": 13,
                                "acceptance_criteria": ["done"],
                            }
                        ],
                    },
                    {
                        "id": "FEAT-002",
                        "title": "Track B",
                        "description": "Track B workstream running in parallel.",
                        "strategic_theme": "Stabilization",
                        "traces_to": ["REC-01"],
                        "dependencies": [],
                        "timing": "Weeks 1-4",
                        "priority_components": {"user_business_value": 13, "time_criticality": 13, "risk_reduction": 13},
                        "job_size": 8,
                        "stories": [
                            {
                                "id": "STORY-002",
                                "title": "Track B Story 1",
                                "description": "d",
                                "strategic_theme": "Stabilization",
                                "traces_to": ["REC-01"],
                                "dependencies": [],
                                "timing": "Weeks 1-4",
                                "duration_days": 20,
                                "priority_components": {"user_business_value": 13, "time_criticality": 13, "risk_reduction": 13},
                                "job_size": 13,
                                "acceptance_criteria": ["done"],
                            }
                        ],
                    },
                ],
            }
        ],
    }
    assert save_portfolio_backlog(backlog).startswith("SUCCESS")
    assert "successfully exported" in build_portfolio_backlog_project_plan(start_date="2027-01-04").lower()

    ns = {"p": "http://schemas.microsoft.com/project"}
    root = ET.parse(tmp_path / "portfolio_backlog_project_plan.xml").getroot()
    tasks = {t.find("p:Name", ns).text: t for t in root.findall(".//p:Task", ns)}
    # Both parallel tracks must start on 2027-01-04 and finish on 2027-01-29 (4 weeks, not 8!)
    assert tasks["Track A Story 1"].find("p:Start", ns).text.startswith("2027-01-04")
    assert tasks["Track B Story 1"].find("p:Start", ns).text.startswith("2027-01-04")
    assert tasks["Phase 1: Parallel Tracks"].find("p:Finish", ns).text.startswith("2027-01-29")


def test_unequal_parallel_features_gate_downstream_epic_and_phase_milestone(tmp_path, monkeypatch):
    import xml.etree.ElementTree as ET
    from process_toolkit.docgen.project_plan_export import validate_mspdi_xml

    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    backlog = {
        "name": "Unequal Parallel Tracks Plan",
        "summary": "Downstream epic and phase gate must wait for the longest parallel track.",
        "source_artifact": "finops_assessment",
        "source_name": "FinOps Test",
        "timescale_weeks": 12,
        "epics": [
            {
                "id": "EPIC-001",
                "title": "Phase 1",
                "description": "Long track A (30d) + short track B (5d).",
                "strategic_theme": "Stabilization",
                "traces_to": ["REC-001"],
                "dependencies": [],
                "timing": "Weeks 1-6",
                "priority_components": {"user_business_value": 13, "time_criticality": 13, "risk_reduction": 13},
                "job_size": 13,
                "features": [
                    {
                        "id": "FEAT-001",
                        "title": "Long Track A",
                        "description": "30-day track.",
                        "strategic_theme": "Stabilization",
                        "traces_to": ["REC-001"],
                        "dependencies": [],
                        "timing": "Weeks 1-6",
                        "priority_components": {"user_business_value": 13, "time_criticality": 13, "risk_reduction": 13},
                        "job_size": 13,
                        "stories": [
                            {
                                "id": "STORY-001",
                                "title": "Long Story A",
                                "description": "d",
                                "strategic_theme": "Stabilization",
                                "traces_to": ["REC-001"],
                                "dependencies": [],
                                "timing": "Weeks 1-6",
                                "duration_days": 30,
                                "priority_components": {"user_business_value": 13, "time_criticality": 13, "risk_reduction": 13},
                                "job_size": 20,
                                "acceptance_criteria": ["done"],
                            }
                        ],
                    },
                    {
                        "id": "FEAT-002",
                        "title": "Short Track B",
                        "description": "5-day track.",
                        "strategic_theme": "Stabilization",
                        "traces_to": ["REC-001"],
                        "dependencies": [],
                        "timing": "Weeks 1-2",
                        "priority_components": {"user_business_value": 8, "time_criticality": 8, "risk_reduction": 8},
                        "job_size": 5,
                        "stories": [
                            {
                                "id": "STORY-002",
                                "title": "Short Story B",
                                "description": "d",
                                "strategic_theme": "Stabilization",
                                "traces_to": ["REC-001"],
                                "dependencies": [],
                                "timing": "Weeks 1-1",
                                "duration_days": 5,
                                "priority_components": {"user_business_value": 8, "time_criticality": 8, "risk_reduction": 8},
                                "job_size": 3,
                                "acceptance_criteria": ["done"],
                            }
                        ],
                    },
                ],
            },
            {
                "id": "EPIC-002",
                "title": "Phase 2",
                "description": "Depends on Phase 1.",
                "strategic_theme": "Scale",
                "traces_to": ["REC-002"],
                "dependencies": ["EPIC-001"],
                "timing": "Weeks 7-8",
                "priority_components": {"user_business_value": 13, "time_criticality": 8, "risk_reduction": 8},
                "job_size": 8,
                "features": [
                    {
                        "id": "FEAT-003",
                        "title": "Phase 2 Track",
                        "description": "Starts only after all Phase 1 tracks finish.",
                        "strategic_theme": "Scale",
                        "traces_to": ["REC-002"],
                        "dependencies": [],
                        "timing": "Weeks 7-8",
                        "priority_components": {"user_business_value": 13, "time_criticality": 8, "risk_reduction": 8},
                        "job_size": 8,
                        "stories": [
                            {
                                "id": "STORY-003",
                                "title": "Phase 2 Story",
                                "description": "d",
                                "strategic_theme": "Scale",
                                "traces_to": ["REC-002"],
                                "dependencies": [],
                                "timing": "Weeks 7-8",
                                "duration_days": 10,
                                "priority_components": {"user_business_value": 13, "time_criticality": 8, "risk_reduction": 8},
                                "job_size": 8,
                                "acceptance_criteria": ["done"],
                            }
                        ],
                    }
                ],
            },
        ],
    }
    assert save_portfolio_backlog(backlog).startswith("SUCCESS")
    assert "successfully exported" in build_portfolio_backlog_project_plan(
        start_date="2027-01-04", include_phase_gates=True
    ).lower()

    xml_path = tmp_path / "portfolio_backlog_project_plan.xml"
    assert validate_mspdi_xml(str(xml_path)) == []

    ns = {"p": "http://schemas.microsoft.com/project"}
    root = ET.parse(xml_path).getroot()
    tasks = {t.find("p:Name", ns).text: t for t in root.findall(".//p:Task", ns)}
    long_finish = tasks["Long Story A"].find("p:Finish", ns).text[:10]
    gate_finish = tasks["Phase 1 - Sign-Off & Gate"].find("p:Finish", ns).text[:10]
    phase2_start = tasks["Phase 2 Story"].find("p:Start", ns).text[:10]
    assert long_finish == "2027-02-12"
    assert gate_finish == "2027-02-12"
    assert phase2_start == "2027-02-15"


def test_assessment_source_normalization_and_stale_unresolved_traces_clearing(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    shutil.copyfile(FINOPS_EXAMPLE, tmp_path / "finops_data.json")
    with open(FINOPS_EXAMPLE, encoding="utf-8") as f:
        finops_data = json.load(f)
    rec_id = finops_data["actionable_recommendations"][0]["id"]

    # 1. source_artifact containing "design" alongside "finops" must normalize to finops_assessment
    #    and caller-supplied extra requirements_reference must NOT spray onto epics
    backlog = _sample_assessment_backlog(
        source_artifact="FinOps Design Remediation",
        source_name="Acme FinOps",
        traces_epic1=[rec_id, "BOGUS-999"],
        traces_epic2=[rec_id],
        roles=["FinOps Lead", "Cloud FinOps Architect"],
    )
    backlog["requirements_reference"] = {
        "EXTRA-1": {"id": "EXTRA-1", "title": "Stabilization quick wins unrelated", "statement": "do not spray"},
    }
    state = {}
    assert save_portfolio_backlog(backlog, state).startswith("SUCCESS")
    loaded = load_portfolio_backlog(state)
    assert loaded["source_artifact"] == "finops_assessment"
    assert loaded.get("unresolved_traces")
    assert "EXTRA-1" not in loaded["epics"][0]["traces_to"]
    assert isinstance(loaded["requirements_reference"][rec_id]["statement"], str)

    # 2. Fixing the invalid trace and re-saving MUST clear stale unresolved_traces
    loaded.pop("status", None)
    loaded["epics"][0]["traces_to"] = [rec_id]
    loaded["epics"][0]["features"][0]["traces_to"] = [rec_id]
    loaded["epics"][0]["features"][0]["stories"][1]["traces_to"] = [rec_id]
    assert save_portfolio_backlog(loaded, state).startswith("SUCCESS")
    reloaded = load_portfolio_backlog(state)
    assert "unresolved_traces" not in reloaded


def test_assessment_role_benchmarks_resolve_cleanly_without_breaking_existing_roles():
    finops_rate, _ = get_role_benchmark("FinOps Lead")
    itsm_rate, _ = get_role_benchmark("ITSM Process Architect")
    swe_rate, _ = get_role_benchmark("Software Engineer")
    assert finops_rate == 1300.0
    assert itsm_rate == 1400.0
    assert swe_rate == 1275.0


@pytest.mark.parametrize("source, own_feature", [("nist_csf_assessment", True), ("c2m2_assessment", False), ("itsm_maturity_assessment", True)])
def test_milestones_fall_at_the_end_of_their_phase(tmp_path, monkeypatch, source, own_feature):
    """A milestone the author wrote used to land on the first day and pull the phase's start back to it."""
    import xml.etree.ElementTree as ET

    from process_toolkit.docgen.project_plan_export import build_portfolio_backlog_project_plan, validate_mspdi_xml

    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    rank = {"priority_components": {"user_business_value": 13, "time_criticality": 8, "risk_reduction": 8}, "job_size": 8}

    def story(sid, title, **extra):
        return {"id": sid, "title": title, "description": "d", "strategic_theme": "Scale", "traces_to": ["REC-001"], "dependencies": [],
                "duration_days": 10, "acceptance_criteria": ["done"], **rank, **extra}

    def feature(fid, title, stories, **extra):
        return {"id": fid, "title": title, "description": "d", "strategic_theme": "Scale", "traces_to": ["REC-001"], "dependencies": [], "stories": stories, **rank, **extra}

    epics = []
    for n in (1, 2):
        work = feature(f"FEAT-{n}1", f"Work {n}", [story(f"STORY-{n}1", f"Build {n}")])
        done = story(f"STORY-{n}2", f"Phase {n} complete", is_milestone=True, duration_days=0)
        if own_feature:
            features = [work, feature(f"FEAT-{n}2", f"Governance {n}", [done], dependencies=[f"FEAT-{n}1"])]
        else:
            work["stories"].append(done)
            features = [work]
        epics.append({"id": f"EPIC-{n}", "title": f"Phase {n}: Step", "description": "d", "strategic_theme": "Scale", "traces_to": ["REC-001"],
                      "dependencies": [f"EPIC-{n - 1}"] if n > 1 else [], "features": features, **rank})
    assert save_portfolio_backlog({"name": "Plan", "source_artifact": source, "epics": epics}).startswith("SUCCESS")
    result = build_portfolio_backlog_project_plan(start_date="2027-01-04")
    assert "Milestones: 2." in result

    xml_path = tmp_path / "portfolio_backlog_project_plan.xml"
    assert validate_mspdi_xml(str(xml_path)) == []
    ns = {"p": "http://schemas.microsoft.com/project"}
    tasks = {t.find("p:Name", ns).text: t for t in ET.parse(xml_path).getroot().findall(".//p:Task", ns)}

    def at(name, field):
        return tasks[name].find(f"p:{field}", ns).text

    for n in (1, 2):
        assert at(f"Phase {n} complete", "Finish") == at(f"Build {n}", "Finish") == at(f"Phase {n}: Step", "Finish")
        assert at(f"Phase {n}: Step", "Start") == at(f"Build {n}", "Start")
    assert at("Phase 2: Step", "Start") > at("Phase 1 complete", "Finish")


@pytest.mark.parametrize("summary, kept", [("Remediation plan.", False), ("Remediation plan for our UK offices.", True)])
def test_uk_holidays_need_a_reason(tmp_path, monkeypatch, summary, kept):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    backlog = _sample_assessment_backlog("nist_csf_assessment", "Northstar", ["GV.OC", "PR.AA"], ["PR.AT", "RC.RP"], ["Security Architect", "SOC Analyst"])
    backlog.update(summary=summary, holiday_calendar="uk", currency="USD")
    result = save_portfolio_backlog(backlog)
    assert result.startswith("SUCCESS") and ("UK bank holidays were left out" in result) is not kept
    assert (load_portfolio_backlog().get("holiday_calendar") == "uk") is kept


def test_milestones_end_the_work_and_roles_cover_their_stories(tmp_path, monkeypatch):
    import xml.etree.ElementTree as ET

    from process_toolkit.docgen.project_plan_export import build_portfolio_backlog_project_plan

    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    backlog = _sample_assessment_backlog("nist_csf_assessment", "Northstar", ["GV.OC", "PR.AA"], ["PR.AT", "RC.RP"], ["Security Architect", "SOC Analyst"])
    backlog["resources"] = [{"name": "Security Architect", "allocation_percent": 15}, {"name": "SOC Analyst", "allocation_percent": 15}]
    base = {"description": "d", "job_size": 0, "is_milestone": True, "acceptance_criteria": ["Signed."],
            "priority_components": {"user_business_value": 1, "time_criticality": 1, "risk_reduction": 1}}
    for epic, week in zip(backlog["epics"], (4, 12)):
        epic["features"][0]["stories"].append({**base, "id": f"STORY-M{week}", "title": f"Sign-off {week}", "timing": f"Week {week}", "traces_to": epic["traces_to"][:1]})
    assert save_portfolio_backlog(backlog).startswith("SUCCESS")
    saved = load_portfolio_backlog()
    assert min(r["allocation_percent"] for r in saved["resources"]) >= 60 and saved["team_fte"] > 1

    build_portfolio_backlog_project_plan(start_date="2027-01-11")
    ns = {"p": "http://schemas.microsoft.com/project"}
    tasks = {t.findtext("p:Name", namespaces=ns): t for t in ET.parse(next(tmp_path.rglob("*project_plan.xml"))).iterfind(".//p:Task", ns)}
    for week in (4, 12):
        start = tasks[f"Sign-off {week}"].findtext("p:Start", namespaces=ns)
        assert start > "2027-01-12"
    phase2 = next(t for n, t in tasks.items() if n and n.startswith("Phase 2"))
    assert phase2.findtext("p:Start", namespaces=ns) > "2027-01-12"


def test_titles_under_another_name_and_missing_parent_sizes_are_filled(tmp_path, monkeypatch):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    backlog = _sample_assessment_backlog("c2m2_assessment", "GridCore", ["ACCESS-1"], ["ASSET-1"], ["Security Architect", "SOC Analyst"])
    epic = backlog["epics"][0]
    title = epic.pop("title")
    epic["name"] = title
    del epic["job_size"]
    story = epic["features"][0]["stories"][0]
    story["story_title"] = story.pop("title")
    assert save_portfolio_backlog(backlog).startswith("SUCCESS")
    saved = load_portfolio_backlog()["epics"][0]
    assert saved["title"] == title and saved["job_size"] > 0 and saved["features"][0]["stories"][0]["title"] == story["story_title"]
    broken = _sample_assessment_backlog("c2m2_assessment", "GridCore", ["ACCESS-1"], ["ASSET-1"], ["Security Architect", "SOC Analyst"])
    broken["name"] = "Another backlog"
    broken["epics"][0]["features"][0]["stories"][0].update(title="", description="")
    assert "fields sent:" in save_portfolio_backlog(broken)


def _stories(backlog):
    return [s for e in backlog["epics"] for f in e["features"] for s in f["stories"]]


def test_titles_left_out_of_a_revision_come_from_the_saved_backlog(tmp_path, monkeypatch):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))

    def sample(**over):
        backlog = _sample_assessment_backlog("c2m2_assessment", "GridCore", ["ACCESS-1"], ["ASSET-1"], ["Security Architect", "SOC Analyst"])
        backlog.update(over)
        return backlog

    assert save_portfolio_backlog(sample()).startswith("SUCCESS")
    titles = [s["title"] for s in _stories(load_portfolio_backlog())]
    revised = sample()
    for story in _stories(revised):
        del story["title"]
        story["description"] = "Reworded. More detail."
    assert save_portfolio_backlog(revised).startswith("SUCCESS")
    assert [s["title"] for s in _stories(load_portfolio_backlog())] == titles
    other = sample(name="A different backlog")
    for story in _stories(other):
        del story["title"]
        story["description"] = "Deploy PAM on jump hosts. More detail."
    assert save_portfolio_backlog(other).startswith("SUCCESS")
    assert {s["title"] for s in _stories(load_portfolio_backlog())} == {"Deploy PAM on jump hosts"}


def test_a_problem_in_many_items_is_one_message_and_one_short_log_line(tmp_path, monkeypatch, caplog):
    from process_toolkit.portfolio_backlog.portfolio_backlog import _group_problems

    many = [f"epics[0].features[0].stories[{i}].title must be a non-empty string (fields sent: id, f{i})." for i in range(5)]
    assert _group_problems(many + ["Duplicate work item id: X."]) == [
        "title must be a non-empty string in 5 items: " + ", ".join(f"epics[0].features[0].stories[{i}]" for i in range(5)) + ".", "Duplicate work item id: X."]
    assert _group_problems(many[:3]) == many[:3]
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    broken = _sample_assessment_backlog("c2m2_assessment", "GridCore", ["ACCESS-1"], ["ASSET-1"], ["Security Architect", "SOC Analyst"])
    for story in _stories(broken):
        story.update(title="", description="")
    with caplog.at_level("WARNING"):
        assert save_portfolio_backlog(broken).startswith("ERROR")
    assert caplog.records and all(len(r.getMessage()) < 240 for r in caplog.records)


def test_source_references_the_assessment_does_not_have_are_replaced(tmp_path, monkeypatch):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    from process_toolkit.c2m2.taxonomy import C2M2_SPEC
    from process_toolkit.cyber_maturity.json_store import load_template

    (tmp_path / "c2m2_data.json").write_text(json.dumps(load_template(C2M2_SPEC)), encoding="utf-8")
    backlog = _sample_assessment_backlog("c2m2_assessment", "GridCore", ["ACCESS-1"], ["ASSET-1"], ["Security Architect", "SOC Analyst"])
    feature = backlog["epics"][0]["features"][0]
    feature["traces_to"] = ["ACCESS-1"]
    feature["stories"][0]["traces_to"] = ["SIT-LOG"]
    result = save_portfolio_backlog(backlog)
    saved = load_portfolio_backlog()
    assert saved["epics"][0]["features"][0]["stories"][0]["traces_to"] == ["ACCESS-1"] and "SIT-LOG -> ACCESS-1" in result
    assert "unresolved_traces" not in saved


def test_items_sent_as_json_text_are_read_and_bare_names_get_one_message(tmp_path, monkeypatch):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))

    def sample():
        return _sample_assessment_backlog("c2m2_assessment", "GridCore", ["ACCESS-1"], ["ASSET-1"], ["Security Architect", "SOC Analyst"])

    backlog = sample()
    epic = backlog["epics"][0]
    epic["features"] = [json.dumps(f) for f in epic["features"]]
    epic["priority_components"] = json.dumps(epic["priority_components"])
    assert save_portfolio_backlog(backlog).startswith("SUCCESS")
    names = sample()
    names["epics"][0]["features"] = ["FEAT-001", "FEAT-002", "FEAT-003"]
    result = save_portfolio_backlog(names)
    assert "epics[0].features holds 3 entries that are not objects, such as 'FEAT-001'" in result and "1 problem(s)" in result


def test_plan_says_when_it_shortened_tasks_and_when_nothing_changed(tmp_path, monkeypatch):
    from process_toolkit.docgen.project_plan_export import build_portfolio_backlog_project_plan

    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    backlog = _sample_assessment_backlog("c2m2_assessment", "GridCore", ["ACCESS-1"], ["ASSET-1"], ["Security Architect", "SOC Analyst"])
    for epic in backlog["epics"]:
        for feature in epic["features"]:
            for story in feature["stories"]:
                story["duration_days"] = 40
    assert save_portfolio_backlog(backlog).startswith("SUCCESS")
    first = build_portfolio_backlog_project_plan(start_date="2027-01-04", target_duration_weeks=2)
    assert "shortened to fit" in first and "Scheduled effort:" in first and "identical" not in first
    plan = tmp_path / "portfolio_backlog_project_plan.xml"
    plan.write_text(re.sub(r"(<(?:CreationDate|CreateDate|LastSaved)>)\d{4}", r"\g<1>2020", plan.read_text()))  # exported at another time
    assert "identical to the one exported before" in build_portfolio_backlog_project_plan(start_date="2027-01-04", target_duration_weeks=2)
    changed = build_portfolio_backlog_project_plan(start_date="2027-02-01", target_duration_weeks=400)
    assert "identical" not in changed and "shortened" not in changed
