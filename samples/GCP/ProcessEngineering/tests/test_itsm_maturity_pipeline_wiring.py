"""Wiring & isolation tests for the GCP ADK Vendor-Neutral ITSM Maturity pipeline."""

from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parents[4]
GCP_ROOT = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering"


def _names(tools):
    """Some tools are wrapped, so they are compared by the name an agent sees."""
    return sorted(t.__name__ for t in tools)


def test_gcp_itsm_maturity_files_and_instructions_exist():
    agent_files = [
        "__init__.py",
        "analysis_agent.py",
        "itsm_maturity_agent.py",
        "reviewer_agent.py",
        "create_itsm_maturity_agent.py",
        "update_itsm_maturity_agent.py",
        "chunk_extractor_agent.py",
        "import_agent.py",
        "consultant_agent.py",
        "simulation_agent.py",
    ]
    for fn in agent_files:
        p = GCP_ROOT / "process_agents" / "itsm_maturity" / fn
        assert p.is_file(), f"Missing GCP agent file: {p}"
        src = p.read_text(encoding="utf-8")
        assert "import process_toolkit" not in src and "from process_toolkit" not in src, (
            f"{p} must import via process_interface, not process_toolkit directly"
        )

    instr_files = [
        "analysis_agent.txt",
        "itsm_maturity_agent.txt",
        "reviewer_agent.txt",
        "update_analysis_agent.txt",
        "chunk_extractor_agent.txt",
        "import_agent.txt",
        "consultant_agent.txt",
        "simulation_query_agent.txt",
    ]
    for fn in instr_files:
        p = GCP_ROOT / "instructions" / "itsm_maturity" / fn
        assert p.is_file(), f"Missing GCP instruction file: {p}"
        txt = p.read_text(encoding="utf-8")
        assert len(txt.strip()) > 100


def test_gcp_common_wiring_references_itsm_maturity():
    agent_py = (GCP_ROOT / "process_agents" / "common" / "agent.py").read_text(encoding="utf-8")
    for sym in (
        "full_itsm_maturity_pipeline",
        "update_itsm_maturity_pipeline",
        "itsm_maturity_import_agent",
        "itsm_maturity_consultant_agent",
        "itsm_maturity_reviewer_agent",
        "itsm_maturity_simulation_query_agent",
        '"itsm_maturity": "itsm_maturity_data.json"',
    ):
        assert sym in agent_py, f"Missing {sym} in GCP agent.py"

    utils_py = (GCP_ROOT / "process_agents" / "common" / "utils.py").read_text(encoding="utf-8")
    assert '"itsm_maturity": ("itsm_maturity_data.json"' in utils_py
    assert 'data.get("assessment_type") == "itsm_maturity"' in utils_py

    utils_agent_py = (GCP_ROOT / "process_agents" / "common" / "utils_agent.py").read_text(encoding="utf-8")
    assert "itsm_maturity_stop_if_ready" in utils_agent_py

    router_txt = (GCP_ROOT / "instructions" / "common" / "agent.txt").read_text(encoding="utf-8")
    assert "Full_ITSM_Maturity_Pipeline" in router_txt
    assert "ITSM_Maturity_Consultant_Agent" in router_txt
    assert "ITSM_Maturity_Import_Agent" in router_txt
    assert not re.search(r"\bOfficial\s+ITIL\b|\bAXELOS\s+Certified\b", router_txt, re.IGNORECASE)

    cons_txt = (GCP_ROOT / "instructions" / "itsm_maturity" / "consultant_agent.txt").read_text(encoding="utf-8")
    assert "PRACTICAL CLIENT INTERVIEW PREP" in cons_txt
    assert "suggest_itsm_maturity_rating" in cons_txt


def test_itsm_maturity_consultant_and_reviewer_agents_register_expected_tools():
    import os
    os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
    from process_agents.itsm_maturity.consultant_agent import itsm_maturity_consultant_agent
    from process_agents.itsm_maturity.reviewer_agent import (
        itsm_maturity_loop_reviewer_agent,
        itsm_maturity_reviewer_agent,
    )
    from process_agents.common.utils import (
        save_itsm_maturity_baseline,
        list_itsm_maturity_baselines,
        compare_itsm_maturity_to_baseline,
        get_itsm_maturity_confidence_report,
        create_executive_deck,
        diagnose_itsm_maturity_missing_fields,
        export_itsm_maturity_spreadsheet,
        import_itsm_maturity_spreadsheet,
        load_full_itsm_maturity_context,
        next_itsm_maturity_assessment_question,
        persist_final_itsm_maturity_json,
        record_itsm_maturity_interview_response,
        assessment_feedback_tool,
        suggest_itsm_maturity_rating,
        summarize_itsm_dimension_bottlenecks,
        update_itsm_maturity_assessment,
        validate_itsm_maturity_consistency,
        validate_itsm_maturity_json,
    )

    assert _names(itsm_maturity_consultant_agent.tools) == _names([
        load_full_itsm_maturity_context,
        diagnose_itsm_maturity_missing_fields,
        summarize_itsm_dimension_bottlenecks,
        suggest_itsm_maturity_rating,
        validate_itsm_maturity_consistency,
        export_itsm_maturity_spreadsheet,
        import_itsm_maturity_spreadsheet,
        next_itsm_maturity_assessment_question,
        record_itsm_maturity_interview_response,
        update_itsm_maturity_assessment,
        create_executive_deck,
        save_itsm_maturity_baseline,
        list_itsm_maturity_baselines,
        compare_itsm_maturity_to_baseline,
        get_itsm_maturity_confidence_report,
    ])
    assert _names(itsm_maturity_reviewer_agent.tools) == _names([
        load_full_itsm_maturity_context,
        validate_itsm_maturity_json,
        validate_itsm_maturity_consistency,
        diagnose_itsm_maturity_missing_fields,
        persist_final_itsm_maturity_json,
    ])
    assert "DO NOT chat" not in itsm_maturity_reviewer_agent.instruction
    assert _names(itsm_maturity_loop_reviewer_agent.tools) == _names([
        load_full_itsm_maturity_context,
        validate_itsm_maturity_consistency,
        assessment_feedback_tool("itsm_maturity"),
    ])


def test_itsm_maturity_what_if_and_baselines_are_wired(monkeypatch):
    from pathlib import Path

    from process_agents.itsm_maturity import simulation_agent

    sent = []
    monkeypatch.setattr(simulation_agent, "simulate_itsm_maturity_impact", lambda data, assumptions: sent.append(assumptions) or {})
    simulation_agent.simulate_itsm_maturity_efficiency(target_self_service_deflection_pct=90)
    assert {k: v for k, v in sent[0].items() if v is not None} == {"target_self_service_deflection_pct": 90}

    instructions = Path(__file__).resolve().parents[1] / "instructions"
    consultant = (instructions / "itsm_maturity/consultant_agent.txt").read_text(encoding="utf-8")
    for tool in ("save_itsm_maturity_baseline", "list_itsm_maturity_baselines", "compare_itsm_maturity_to_baseline"):
        assert tool in consultant
    assert "WHAT-IF ASSUMPTIONS" in (instructions / "itsm_maturity/simulation_query_agent.txt").read_text(encoding="utf-8")
