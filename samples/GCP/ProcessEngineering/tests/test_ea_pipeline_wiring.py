import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")


def _read(relative_path):
    with open(os.path.join(ROOT, relative_path), encoding="utf-8") as file:
        return file.read()


def test_reset_ea_approval_state_clears_the_stale_governance_feedback_mailbox(tmp_path, monkeypatch):
    # Regression for a real finding: _reset_ea_approval_state cleared approval.json/
    # stop_counter.json but never the togaf_compliance feedback mailbox itself. A run that ends
    # right after ea_governance_agent writes feedback would leave that feedback sitting in the
    # mailbox; a LATER, unrelated TOGAF request would then have ea_agent's own REVISION MODE
    # check (load_iteration_feedback channel="togaf_compliance") find that stale feedback and
    # incorrectly treat a fresh request as a revision pass.
    import json
    from types import SimpleNamespace

    from process_toolkit import paths

    monkeypatch.setattr(paths, "OUTPUT_DIR", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    os.makedirs("output", exist_ok=True)

    stale_path = paths.output_path("iteration_feedback_ea_governance.json")
    with open(stale_path, "w", encoding="utf-8") as f:
        json.dump({"status": "EA_GOVERNANCE_APPROVED", "data": []}, f)

    from process_agents.common.ea_pipeline_agent import _reset_ea_approval_state

    context = SimpleNamespace(state={}, invocation_id="test-invocation")
    assert _reset_ea_approval_state(context) is None
    assert not os.path.exists(stale_path)


def test_ea_agent_registers_source_and_persistence_tools():
    from process_agents.common.ea_agent import ea_agent
    from process_agents.common.utils import (
        load_full_design_context,
        load_iteration_feedback,
        load_master_ea_json,
        load_requirements_summary,
        persist_final_ea_json,
    )

    assert {
        load_master_ea_json,
        load_requirements_summary,
        load_full_design_context,
        load_iteration_feedback,
        persist_final_ea_json,
    } <= set(ea_agent.tools)


def test_ea_pipeline_has_compliance_loop_and_doc_creation_stage():
    from process_agents.common.ea_agent import ea_agent
    from process_agents.common.ea_governance_agent import ea_governance_agent
    from process_agents.common.ea_pipeline_agent import (
        ea_pipeline,
        ea_review_loop,
        stop_controller_agent_instance,
    )

    assert ea_review_loop in ea_pipeline.sub_agents
    assert ea_agent in ea_review_loop.sub_agents
    assert ea_governance_agent in ea_review_loop.sub_agents
    assert stop_controller_agent_instance in ea_review_loop.sub_agents

    # A real render stage follows the review loop -- structurally distinct
    # from CloudArch_Pipeline, which has nothing after its own loop.
    stage_names = [agent.name for agent in ea_pipeline.sub_agents]
    assert any("Doc_Creation" in name for name in stage_names)


def test_stop_controller_clone_uses_togaf_specific_approval_key():
    from process_agents.common.ea_pipeline_agent import stop_controller_agent_instance
    from process_agents.common.utils_agent import ea_stop_if_ready, status_logger

    assert set(stop_controller_agent_instance.tools) == {status_logger, ea_stop_if_ready}


def test_ea_governance_agent_registers_load_and_save_tools_only():
    from process_agents.common.ea_governance_agent import ea_governance_agent
    from process_agents.common.utils import load_master_ea_json, save_iteration_feedback

    assert set(ea_governance_agent.tools) == {load_master_ea_json, save_iteration_feedback}


def test_togaf_compliance_instructions_have_the_four_item_checklist_and_approved_marker():
    text = _read("instructions/common/ea_governance_agent.txt")

    assert "TRACEABILITY CHAIN INTEGRITY" in text
    assert "GROUNDED GAPS" in text
    assert "ANTI-FABRICATION ON MIGRATION PLANNING" in text
    assert "DOCUMENT METADATA NAMING HYGIENE" in text
    assert "EA_GOVERNANCE_APPROVED" in text


def test_approval_marker_is_registered_in_the_shared_feedback_module():
    # Regression for the exact gap this pipeline would otherwise hit: the
    # literal "status" value ea_governance_agent.txt instructs the LLM
    # to save must be a registered marker, or loop_control's own
    # ea_stop_if_ready would never detect approval.
    from process_toolkit.feedback.iteration_feedback import APPROVAL_MARKERS, APPROVED_STATUSES

    assert "EA_GOVERNANCE_APPROVED" in APPROVAL_MARKERS
    assert APPROVAL_MARKERS["EA_GOVERNANCE_APPROVED"] == ("ea_governance_status", "APPROVED")
    assert "EA_GOVERNANCE_APPROVED" in APPROVED_STATUSES


def test_ea_agent_instructions_carry_naming_hygiene_and_anti_fabrication_rules():
    text = _read("instructions/common/ea_agent.txt")

    assert 'NEVER embed "Architecture Vision Document"' in text
    assert "NEVER add a date, budget figure, team-capacity number" in text


def test_scenario_tester_has_no_save_or_persist_tool_at_all():
    from process_agents.common.ea_scenario_tester_agent import ea_scenario_tester_agent
    from process_agents.common.utils import load_full_ea_context, load_requirements_summary

    assert set(ea_scenario_tester_agent.tools) == {load_full_ea_context, load_requirements_summary}

    # Structural guarantee against mutation, same convention as
    # design_scenario_tester_agent: no save/persist tool exists on this
    # agent's own tool list at all.
    tool_names = {getattr(tool, "__name__", "") for tool in ea_scenario_tester_agent.tools}
    assert not any(name.startswith("save_") or name.startswith("persist_") for name in tool_names)


def test_ea_consultant_agent_registers_source_tools_only():
    from process_agents.common.ea_consultant_agent import ea_consultant_agent
    from process_agents.common.utils import load_full_ea_context, load_requirements_summary

    assert set(ea_consultant_agent.tools) == {load_full_ea_context, load_requirements_summary}

    # Structural guarantee against mutation: no save/persist tool exists on this agent's own
    # tool list at all -- it is read-only, same as ea_scenario_tester_agent.
    tool_names = {getattr(tool, "__name__", "") for tool in ea_consultant_agent.tools}
    assert not any(name.startswith("save_") or name.startswith("persist_") for name in tool_names)


def test_togaf_consultant_answers_general_questions_without_requiring_a_saved_artifact_set():
    # CONFIRMED AS A REAL GAP on the sibling neuro-san port (identical agent logic, developed in
    # tandem with this one), on every other saved-document consultant agent on that port before
    # this pattern existed: a purely general TOGAF question used to be refused outright for lack
    # of a saved artifact set, even though answering it needs no artifact set at all.
    text = _read("instructions/common/ea_consultant_agent.txt")
    assert "GENERAL: asks about Enterprise Architecture (ADM Phase A-G) concepts" in text
    assert "SPECIFIC: references the user's OWN saved artifact set" in text
    assert "Do NOT CALL the\n'load_full_ea_context' tool for a purely general question" in text


def test_root_router_routes_togaf_consultant_requests():
    text = _read("instructions/common/agent.txt")

    assert "### 4l. ENTERPRISE ARCHITECTURE (ADM PHASE A-G) EXPLANATION, REVIEW, OR GENERAL QUESTION" in text
    assert "→ Call: EA_Consultant_Agent" in text
    assert "EVEN IF nothing has ever been saved" in text


def test_togaf_consultant_registry_and_root_wiring():
    registry = _read("process_agents/common/agent_registry.py")
    root = _read("process_agents/common/agent.py")

    assert "from .ea_consultant_agent import ea_consultant_agent" in registry
    assert root.count("ea_consultant_agent,") == 2


def test_root_router_routes_togaf_requests():
    text = _read("instructions/common/agent.txt")

    assert "### 1h. ENTERPRISE ARCHITECTURE (ADM PHASE A-G) GENERATION OR UPDATE" in text
    assert "→ Call: EA_Pipeline" in text
    assert "### 5c. ENTERPRISE ARCHITECTURE WHAT-IF SCENARIOS" in text
    assert "→ Call: EA_Scenario_Tester" in text
    assert "Enterprise Architecture artifact creation or update → EA_Pipeline" in text
    assert "Enterprise Architecture artifacts → EA_Scenario_Tester" in text


def test_router_sends_bare_togaf_regenerate_requests_to_create_doc_agent():
    # Regression for a real live-run bug on the sibling neuro-san port: "Please regenerate just
    # the TOGAF architecture vision document" matched 1h's own TOGAF signal words ("TOGAF",
    # "architecture vision document") and got routed to EA_Pipeline, which rebuilt the entire
    # artifact set from source and ran a full compliance loop instead of just re-rendering the
    # already-saved JSON.
    text = _read("instructions/common/agent.txt")

    section_6_start = text.index("## 6. DOCUMENT REGENERATION")
    section_6_text = text[section_6_start:text.index("## 7.", section_6_start)]
    assert '"Regenerate the Enterprise Architecture documents"' in section_6_text
    assert "CONFIRMED AS A REAL PRODUCTION BUG" in section_6_text

    section_1h_start = text.index("### 1h. ENTERPRISE ARCHITECTURE (ADM PHASE A-G) GENERATION OR UPDATE")
    section_1h_text = text[section_1h_start:section_6_start]
    assert "is Section 6 (DOCUMENT REGENERATION) instead" in section_1h_text


def test_togaf_scope_documents_phase_h_exclusion_in_the_router():
    text = _read("instructions/common/agent.txt")

    assert "Phase H" in text and "deliberately out of" in text


def test_registry_and_root_wiring():
    registry = _read("process_agents/common/agent_registry.py")
    root = _read("process_agents/common/agent.py")

    assert "from .ea_pipeline_agent import ea_pipeline" in registry
    assert "from .ea_scenario_tester_agent import ea_scenario_tester_agent" in registry
    assert root.count("ea_pipeline,") == 2
    assert root.count("ea_scenario_tester_agent,") == 2


def test_web_artifact_routes_expose_togaf_json():
    text = _read("process_agents/common/agent.py")

    assert text.count('"enterprise_architecture": "ea_data.json"') == 2


def test_doc_creation_pinning_exposes_ea_variant():
    text = _read("process_agents/common/doc_creation_agent.py")

    assert 'if schema_type in ("enterprise_architecture", "ea", "togaf")' in text
    assert "ea_variant" in text


def test_doc_generation_instructions_mention_ea_variant():
    text = _read("instructions/common/doc_generation_agent.txt")

    assert "ea_variant" in text
    assert 'schema_type="enterprise_architecture"' in text
