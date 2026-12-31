"""Guards the rules both ports' prompts must share.

The two ports word and split their prompts differently (tool names, housekeeping tools, front-man
agents), so the text is not compared as a whole. These tests cover what went missing when prompts were
shortened: field names and scales the validators and renderers depend on, and the review checks the
update networks need as much as the create ones.
"""

import re
from pathlib import Path

import pytest
from pyhocon import ConfigFactory

ROOT = Path(__file__).resolve().parents[1]
REGISTRIES = ROOT / "registries"
GCP = ROOT.parents[1] / "GCP/ProcessEngineering/instructions"


def tools_of(network: str) -> list:
    text = (REGISTRIES / f"{network}.hocon").read_text(encoding="utf-8")
    return ConfigFactory.parse_string(text, basedir=str(ROOT))["tools"]


def instructions(network: str, agent: str) -> str:
    return next(t["instructions"] for t in tools_of(network) if t.get("name") == agent)


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[`*()]", "", text))


@pytest.mark.parametrize("agent", ["Compliance_Agent", "Simulation_Agent"])
def test_design_update_reviews_as_strictly_as_design(agent):
    assert instructions("design_update", agent) == instructions("design", agent)


def test_design_update_author_has_the_same_field_rules_as_design():
    def rules(network):
        text = instructions(network, "Design_Doc_Agent")
        return text[text.index("# ANTI-FABRICATION RULES"):text.index("# SEQUENCE")]

    assert rules("design_update") == rules("design")


SHARED_TERMS = [
    # (GCP prompt, network, agent, terms both must contain)
    ("finops/consultant_agent.txt", "finops_consultant", "FinOps_Consultant_Agent",
     ["Crawl 0-9, Walk 10-15, Run 16-20",
      "{capability, target_group, knowledge, process, metrics, adoption, automation}"]),
    ("finops/finops_agent.txt", "finops", "FinOps_Agent",
     ["cost_allocation_and_metadata", "budgeting_and_forecasting", "rate_optimization", "workload_optimization",
      "unit_economics_and_kpis", "network_and_data_transfer", "ai_and_data_platforms",
      "organizational_governance_and_culture", "sustainability"]),
    ("finops/analysis_agent.txt", "finops", "FinOps_Analysis_Agent",
     ["recipient_name", "industry_sector", "annual_cloud_spend_estimate", "load_requirements_summary"]),
    ("itsm_maturity/itsm_maturity_agent.txt", "itsm_maturity", "ITSM_Maturity_Agent",
     ["service_strategy_and_portfolio", "service_desk_and_experience", "incident_and_event_ops",
      "problem_and_improvement", "change_and_release", "cmdb_and_asset_mgmt", "service_levels_and_resilience",
      "supplier_and_security_ops", "action_plan", "phase_1_quick_wins", "phase_2_foundations",
      "phase_3_scale_and_culture"]),
    ("c2m2/analysis_agent.txt", "c2m2", "C2M2_Analysis_Agent",
     ["annual_security_spend_estimate", "annual_cyber_risk_exposure_estimate", "annual_security_incidents"]),
    ("nist_csf/analysis_agent.txt", "nist_csf", "NIST_CSF_Analysis_Agent",
     ["annual_security_spend_estimate", "annual_cyber_risk_exposure_estimate", "annual_security_incidents"]),
    ("cloudarch/cloudarch_reviewer_agent.txt", "cloudarch", "CloudArch_Reviewer_Agent",
     ["verticalAlign=top", "spacingTop", "html=1"]),
    ("common/portfolio_backlog_agent.txt", "portfolio_backlog", "Portfolio_Backlog_Agent",
     ["cost_notes", "written out as an object"]),
]


@pytest.mark.parametrize("gcp_file,network,agent,terms", SHARED_TERMS, ids=[f"{n}-{a}" for _, n, a, _ in SHARED_TERMS])
def test_both_ports_name_the_same_fields_and_scales(gcp_file, network, agent, terms):
    gcp, neurosan = flat((GCP / gcp_file).read_text(encoding="utf-8")), flat(instructions(network, agent))
    assert [t for t in terms if t not in gcp] == [], f"missing in GCP {gcp_file}"
    assert [t for t in terms if t not in neurosan] == [], f"missing in Neuro SAN {network}::{agent}"


ASSESSMENTS = [("finops", "FinOps"), ("c2m2", "C2M2"), ("nist_csf", "NIST_CSF"), ("itsm_maturity", "ITSM_Maturity")]


@pytest.mark.parametrize("suffix", ["", "_update"])
@pytest.mark.parametrize("network,prefix", ASSESSMENTS)
def test_every_assessment_pipeline_handles_an_unsaved_assessment(network, prefix, suffix):
    front_man = tools_of(network + suffix)[0]["instructions"]
    assert f'"ASSESSMENT_NOT_SAVED": go back to step 3 and call {prefix}_Agent again' in front_man


@pytest.mark.parametrize("network,prefix", ASSESSMENTS[1:3])
def test_cyber_update_reviewer_keeps_the_create_reviewers_level_rules(network, prefix):
    for suffix in ("", "_update"):
        text = instructions(network + suffix, f"{prefix}_Reviewer_Agent")
        for rule in ("level_check", "dimensions_note", "a captured fact behind every", "only ratings are limited"):
            assert rule in text, (network + suffix, rule)


def test_project_plan_export_worker_has_feedback_tool():
    worker = next(t for t in tools_of("project_plan_export") if t.get("name") == "Project_Plan_Export_Agent")
    assert "load_iteration_feedback" in worker["tools"]


def test_itsm_chunk_extractor_uses_canonical_practice_id_key():
    gcp = (GCP / "itsm_maturity/chunk_extractor_agent.txt").read_text(encoding="utf-8")
    ns = instructions("itsm_maturity_chunk_extractor", "ITSM_Maturity_Chunk_Extractor_Agent")
    assert '"practice_id"' not in gcp and '"id": "1.1"' in gcp
    assert '"practice_id"' not in ns and '"id": "1.1"' in ns
