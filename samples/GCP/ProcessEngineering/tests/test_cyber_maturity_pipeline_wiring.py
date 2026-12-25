"""Wiring & isolation tests for the GCP ADK C2M2 v2.1 and NIST CSF 2.0 pipelines."""

from pathlib import Path
import os
import re

REPO_ROOT = Path(__file__).resolve().parents[4]
GCP_ROOT = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering"


def test_gcp_c2m2_and_nist_csf_files_and_instructions_exist():
    for pkg, agent_file in (("c2m2", "c2m2_agent.py"), ("nist_csf", "nist_csf_agent.py")):
        agent_files = [
            "__init__.py",
            "analysis_agent.py",
            agent_file,
            "reviewer_agent.py",
            f"create_{pkg}_agent.py",
            f"update_{pkg}_agent.py",
            "chunk_extractor_agent.py",
            "import_agent.py",
            "consultant_agent.py",
            "simulation_agent.py",
        ]
        for fn in agent_files:
            p = GCP_ROOT / "process_agents" / pkg / fn
            assert p.is_file(), f"Missing GCP agent file: {p}"
            src = p.read_text(encoding="utf-8")
            assert "import process_toolkit" not in src and "from process_toolkit" not in src, (
                f"{p} must import via process_interface, not process_toolkit directly"
            )

        instr_files = [
            "analysis_agent.txt",
            f"{pkg}_agent.txt",
            "reviewer_agent.txt",
            "standalone_reviewer_agent.txt",
            "update_analysis_agent.txt",
            "chunk_extractor_agent.txt",
            "import_agent.txt",
            "consultant_agent.txt",
            "simulation_query_agent.txt",
        ]
        for fn in instr_files:
            p = GCP_ROOT / "instructions" / pkg / fn
            assert p.is_file(), f"Missing GCP instruction file: {p}"
            assert len(p.read_text(encoding="utf-8").strip()) > 100


def test_gcp_common_wiring_references_c2m2_and_nist_csf():
    agent_py = (GCP_ROOT / "process_agents" / "common" / "agent.py").read_text(encoding="utf-8")
    for sym in (
        "full_c2m2_pipeline",
        "update_c2m2_pipeline",
        "c2m2_import_agent",
        "c2m2_consultant_agent",
        "c2m2_reviewer_agent",
        "c2m2_simulation_query_agent",
        "full_nist_csf_pipeline",
        "update_nist_csf_pipeline",
        "nist_csf_import_agent",
        "nist_csf_consultant_agent",
        "nist_csf_reviewer_agent",
        "nist_csf_simulation_query_agent",
        '"c2m2": "c2m2_data.json"',
        '"nist_csf": "nist_csf_data.json"',
    ):
        assert sym in agent_py, f"Missing {sym} in GCP agent.py"

    utils_py = (GCP_ROOT / "process_agents" / "common" / "utils.py").read_text(encoding="utf-8")
    assert '"c2m2": ("c2m2_data.json"' in utils_py
    assert '"nist_csf": ("nist_csf_data.json"' in utils_py

    router_txt = (GCP_ROOT / "instructions" / "common" / "agent.txt").read_text(encoding="utf-8")
    for name in (
        "Full_C2M2_Pipeline",
        "C2M2_Consultant_Agent",
        "C2M2_Import_Agent",
        "Full_NIST_CSF_Pipeline",
        "NIST_CSF_Consultant_Agent",
        "NIST_CSF_Import_Agent",
    ):
        assert name in router_txt
    assert not re.search(r"\bDOE\s+Certified\b|\bNIST\s+Certified\b", router_txt, re.IGNORECASE)


def test_gcp_cyber_agents_import_and_what_if_wiring(monkeypatch):
    os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
    from process_agents.c2m2.consultant_agent import c2m2_consultant_agent
    from process_agents.c2m2 import simulation_agent as c2m2_sim
    from process_agents.nist_csf.consultant_agent import nist_csf_consultant_agent
    from process_agents.nist_csf import simulation_agent as nist_sim

    assert len(c2m2_consultant_agent.tools) >= 12
    assert len(nist_csf_consultant_agent.tools) >= 12

    sent = []
    monkeypatch.setattr(c2m2_sim, "simulate_c2m2_impact", lambda data, assumptions: sent.append(assumptions) or {})
    c2m2_sim.simulate_c2m2_risk_reduction(target_mfa_coverage_pct=98)
    assert {k: v for k, v in sent[0].items() if v is not None} == {"target_mfa_coverage_pct": 98}

    sent_n = []
    monkeypatch.setattr(nist_sim, "simulate_nist_csf_impact", lambda data, assumptions: sent_n.append(assumptions) or {})
    nist_sim.simulate_nist_csf_risk_reduction(target_critical_vuln_patch_sla_pct=95)
    assert {k: v for k, v in sent_n[0].items() if v is not None} == {"target_critical_vuln_patch_sla_pct": 95}


def test_gcp_cyber_parity_guards_aliases_and_objective_rating():
    from process_agents.c2m2.consultant_agent import c2m2_consultant_agent
    from process_agents.nist_csf.consultant_agent import nist_csf_consultant_agent
    from process_agents.common import utils
    from process_interface.c2m2.validation import suggest_c2m2_rating
    from process_interface.nist_csf.validation import suggest_nist_csf_rating

    # Update analysts must enforce NO BASELINE TO UPDATE guard (matching NS)
    for pkg in ("c2m2", "nist_csf"):
        txt = (GCP_ROOT / "instructions" / pkg / "update_analysis_agent.txt").read_text(encoding="utf-8")
        assert "NO BASELINE TO UPDATE" in txt
        assert f"log_{pkg}_analysis_metadata" in txt

    # Schema aliases resolve consistently
    for alias, expected_file in (
        ("cyber_c2m2", "c2m2_data.json"),
        ("nist_csf_assessment", "nist_csf_data.json"),
        ("nist_csf_maturity", "nist_csf_data.json"),
        ("csf_2", "nist_csf_data.json"),
    ):
        assert utils._paths_for_schema(alias)["data_file"].endswith(expected_file)

    # Consultant baseline tools wired
    c2_tool_names = {getattr(t, "__name__", getattr(t, "name", "")) for t in c2m2_consultant_agent.tools}
    csf_tool_names = {getattr(t, "__name__", getattr(t, "name", "")) for t in nist_csf_consultant_agent.tools}
    assert {"save_c2m2_baseline", "list_c2m2_baselines", "compare_c2m2_to_baseline"} <= c2_tool_names
    assert {"save_nist_csf_baseline", "list_nist_csf_baselines", "compare_nist_csf_to_baseline"} <= csf_tool_names

    # Objective rating mirror of NS test
    c_res = suggest_c2m2_rating(interview_notes="Critical patch SLA is 52%, MFA coverage is 70%, MTTD is 28 hours.")
    assert c_res["status"] == "SUCCESS" and 0.0 <= c_res["overall_suggested_score"] <= 3.0
    n_res = suggest_nist_csf_rating(interview_notes="Critical patch SLA is 60%, MFA coverage is 82%, backup restore verification is 75%.")
    assert n_res["status"] == "SUCCESS" and 1.0 <= n_res["overall_suggested_score"] <= 4.0

    # Consultant instructions document responses syntax & warnings relay
    for pkg, key in (("c2m2", "practice_responses"), ("nist_csf", "subcategory_responses")):
        cons_txt = (GCP_ROOT / "instructions" / pkg / "consultant_agent.txt").read_text(encoding="utf-8")
        assert key in cons_txt and "warnings" in cons_txt


def test_gcp_create_executive_deck_catches_cyber_missing_data(monkeypatch, tmp_path):
    from process_agents.common import utils
    from process_interface import paths as iface_paths

    monkeypatch.setattr(iface_paths, "output_dir", lambda: str(tmp_path))
    monkeypatch.setattr(iface_paths, "output_path", lambda name: str(tmp_path / name))
    import process_toolkit.paths as tk_paths
    monkeypatch.setattr(tk_paths, "OUTPUT_DIR", str(tmp_path))

    for schema in ("c2m2", "nist_csf"):
        res = utils.create_executive_deck("Empty Org", schema_type=schema)
        assert isinstance(res, str) and res.startswith("ERROR:"), res


def test_nist_csf_agents_know_the_subcategory_self_evaluation():
    for name in ("nist_csf_agent", "chunk_extractor_agent"):
        text = (GCP_ROOT / "instructions" / "nist_csf" / f"{name}.txt").read_text(encoding="utf-8")
        assert "`subcategory_responses`" in text and "GV.OC-01" in text
    text = (GCP_ROOT / "instructions" / "nist_csf" / "consultant_agent.txt").read_text(encoding="utf-8")
    assert "SUBCATEGORY SELF-EVALUATION" in text and "NIST sets no rule" in text
