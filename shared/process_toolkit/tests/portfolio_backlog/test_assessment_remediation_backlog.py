"""End-to-end tests for generating Portfolio Backlogs (.xlsx + .json) and
MS Project / PERT-CPM plans from saved FinOps and ITSM Maturity assessments."""

import json
import os
import shutil
from pathlib import Path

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


def test_assessment_role_benchmarks_resolve_cleanly_without_breaking_existing_roles():
    finops_rate, _ = get_role_benchmark("FinOps Lead")
    itsm_rate, _ = get_role_benchmark("ITSM Process Architect")
    swe_rate, _ = get_role_benchmark("Software Engineer")
    assert finops_rate == 1300.0
    assert itsm_rate == 1400.0
    assert swe_rate == 1275.0
