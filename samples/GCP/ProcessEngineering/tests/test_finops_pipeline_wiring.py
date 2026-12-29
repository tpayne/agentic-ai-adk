import os
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")


def _names(tools):
    """Some tools are wrapped, so they are compared by the name an agent sees."""
    return sorted(t.__name__ for t in tools)


def test_finops_analysis_agent_registers_expected_tools():
    from process_agents.finops.analysis_agent import (
        finops_analysis_agent,
        log_finops_analysis_metadata,
        record_finops_analysis_request,
    )
    from process_agents.common.utils import (
        load_directory_context,
        load_requirements_summary,
        load_master_finops_json,
        assessment_feedback_tool,
    )

    assert set(finops_analysis_agent.tools) == {
        log_finops_analysis_metadata,
        record_finops_analysis_request,
        load_directory_context,
        load_requirements_summary,
        load_master_finops_json,
        assessment_feedback_tool("finops"),
    }


def test_finops_agent_registers_load_validate_persist_tools():
    from process_agents.finops.finops_agent import finops_agent
    from process_agents.common.utils import (
        load_master_finops_json,
        load_iteration_feedback,
        validate_finops_json,
        persist_final_finops_json,
    )

    assert set(finops_agent.tools) == {
        load_master_finops_json,
        load_iteration_feedback,
        validate_finops_json,
        persist_final_finops_json,
    }


def test_finops_consultant_agent_registers_context_and_diagnostic_tools():
    from process_agents.finops.consultant_agent import finops_consultant_agent
    from process_agents.common.utils import (
        save_finops_baseline,
        list_finops_baselines,
        compare_finops_to_baseline,
        get_finops_confidence_report,
        load_full_finops_context,
        diagnose_finops_missing_fields,
        summarize_finops_lens_bottlenecks,
        suggest_finops_maturity_rating,
        validate_finops_consistency,
        export_finops_assessment_spreadsheet,
        import_finops_assessment_spreadsheet,
        next_finops_assessment_question,
        record_finops_interview_response,
        update_finops_assessment,
        create_executive_deck,
    )

    assert _names(finops_consultant_agent.tools) == _names([
        load_full_finops_context,
        diagnose_finops_missing_fields,
        summarize_finops_lens_bottlenecks,
        suggest_finops_maturity_rating,
        validate_finops_consistency,
        export_finops_assessment_spreadsheet,
        import_finops_assessment_spreadsheet,
        next_finops_assessment_question,
        record_finops_interview_response,
        update_finops_assessment,
        create_executive_deck,
        save_finops_baseline,
        list_finops_baselines,
        compare_finops_to_baseline,
        get_finops_confidence_report,
    ])


def test_finops_consultant_agent_instructions_ground_lens_bottleneck_answers_in_real_data():
    instructions_path = os.path.join(ROOT, "instructions", "finops", "consultant_agent.txt")
    with open(instructions_path, "r", encoding="utf-8") as f:
        text = f.read()
    assert "summarize_finops_lens_bottlenecks" in text
    assert "suggest_finops_maturity_rating" in text
    assert "PRACTICAL CLIENT INTERVIEW PREP" in text
    assert "has_data" in text
    assert "never estimate, average," in text.lower()
    assert "bottleneck_lens" in text


def test_finops_import_agent_registers_directory_and_schema_tools():
    from google.adk.tools import AgentTool
    from process_agents.finops.import_agent import finops_import_agent
    from process_agents.finops.chunk_extractor_agent import finops_chunk_extractor_agent
    from process_agents.common.utils import (
        inspect_finops_directory_assets,
        load_directory_context,
        load_master_finops_json,
        validate_finops_json,
        persist_final_finops_json,
        diagnose_finops_missing_fields,
        import_finops_assessment_spreadsheet,
        etl_merge_finops_extractions,
    )

    fn_tools = [t for t in finops_import_agent.tools if not isinstance(t, AgentTool)]
    agent_tools = [t for t in finops_import_agent.tools if isinstance(t, AgentTool)]

    assert _names(fn_tools) == _names([
        inspect_finops_directory_assets,
        load_directory_context,
        load_master_finops_json,
        validate_finops_json,
        persist_final_finops_json,
        diagnose_finops_missing_fields,
        import_finops_assessment_spreadsheet,
        etl_merge_finops_extractions,
    ])
    assert any(t.agent is finops_chunk_extractor_agent for t in agent_tools)


def test_finops_reviewer_agent_registers_context_and_feedback_tools():
    from process_agents.finops.reviewer_agent import (
        finops_loop_reviewer_agent,
        finops_reviewer_agent,
    )
    from process_agents.common.utils import (
        diagnose_finops_missing_fields,
        load_full_finops_context,
        persist_final_finops_json,
        assessment_feedback_tool,
        validate_finops_consistency,
        validate_finops_json,
    )

    # Standalone interactive reviewer (child of root_agent)
    assert _names(finops_reviewer_agent.tools) == _names([
        load_full_finops_context,
        validate_finops_json,
        validate_finops_consistency,
        diagnose_finops_missing_fields,
        persist_final_finops_json,
    ])
    assert "DO NOT chat" not in finops_reviewer_agent.instruction

    # Pipeline-internal silent loop reviewer
    assert _names(finops_loop_reviewer_agent.tools) == _names([
        load_full_finops_context,
        validate_finops_consistency,
        assessment_feedback_tool("finops"),
    ])
    assert "FINOPS_REVIEW_APPROVED" in finops_loop_reviewer_agent.instruction


def test_full_finops_pipeline_steps_and_subagents():
    from process_agents.finops.create_finops_agent import (
        full_finops_pipeline,
        finops_review_loop,
        finops_analysis_agent,
    )

    assert finops_analysis_agent in full_finops_pipeline.sub_agents
    assert finops_review_loop in full_finops_pipeline.sub_agents
    doc_agents = [a for a in full_finops_pipeline.sub_agents if "Doc_Creation" in a.name]
    assert len(doc_agents) == 1


def test_update_finops_pipeline_steps_and_subagents():
    from process_agents.finops.update_finops_agent import (
        update_finops_pipeline,
        finops_update_analyst,
        finops_update_review_loop,
        finops_spreadsheet_export_agent,
    )

    assert finops_update_analyst in update_finops_pipeline.sub_agents
    assert finops_update_review_loop in update_finops_pipeline.sub_agents
    doc_agents = [a for a in update_finops_pipeline.sub_agents if "Doc_Creation" in a.name]
    assert len(doc_agents) == 1
    assert finops_spreadsheet_export_agent in update_finops_pipeline.sub_agents


def test_root_agent_registers_finops_subagents():
    from process_agents.common.agent import root_agent
    from process_agents.finops.create_finops_agent import full_finops_pipeline
    from process_agents.finops.consultant_agent import finops_consultant_agent
    from process_agents.finops.import_agent import finops_import_agent
    from process_agents.finops.reviewer_agent import finops_reviewer_agent
    from process_agents.finops.update_finops_agent import update_finops_pipeline
    from process_agents.finops.simulation_agent import finops_simulation_query_agent

    registered = root_agent.sub_agents
    assert full_finops_pipeline in registered
    assert finops_consultant_agent in registered
    assert finops_import_agent in registered
    assert finops_reviewer_agent in registered
    assert update_finops_pipeline in registered
    assert finops_simulation_query_agent in registered


def test_finops_update_analyst_and_pipeline_callbacks_match_other_pipelines():
    from process_agents.finops.analysis_agent import (
        log_finops_analysis_metadata,
        reset_finops_pipeline_state,
    )
    from process_agents.finops.create_finops_agent import full_finops_pipeline
    from process_agents.finops.update_finops_agent import (
        finops_update_analyst,
        update_finops_pipeline,
    )
    from process_agents.common.utils import (
        load_master_finops_json,
        load_iteration_feedback,
        assessment_feedback_tool,
    )
    from process_agents.common.utils_agent import release_pipeline_lock_after_run

    assert set(finops_update_analyst.tools) == {
        load_master_finops_json,
        load_iteration_feedback,
        log_finops_analysis_metadata,
        assessment_feedback_tool("finops"),
    }
    assert full_finops_pipeline.before_agent_callback is reset_finops_pipeline_state
    assert full_finops_pipeline.after_agent_callback is release_pipeline_lock_after_run
    assert update_finops_pipeline.before_agent_callback is reset_finops_pipeline_state
    assert update_finops_pipeline.after_agent_callback is release_pipeline_lock_after_run


def test_finops_instruction_files_align_review_channels_and_markers():
    def _read(rel: str) -> str:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            return f.read()

    analysis_txt = _read("instructions/finops/analysis_agent.txt")
    update_txt = _read("instructions/finops/update_analysis_agent.txt")
    author_txt = _read("instructions/finops/finops_agent.txt")
    reviewer_txt = _read("instructions/finops/reviewer_agent.txt")

    assert 'channel="finops_analysis"' in analysis_txt
    assert "log_finops_analysis_metadata" in analysis_txt
    assert "record_finops_analysis_request" in analysis_txt
    assert "REQUIREMENTS EXTRACTION FAILED" in analysis_txt

    assert 'channel="finops_analysis"' in update_txt
    assert "log_finops_analysis_metadata" in update_txt
    assert "NO BASELINE TO UPDATE" in update_txt

    assert 'channel="finops_analysis"' in author_txt
    assert 'channel="finops_review"' in author_txt

    assert 'channel="finops_review"' in reviewer_txt
    assert "finops_review_status" not in reviewer_txt
    assert "FINOPS_REVIEW_APPROVED" in reviewer_txt
    assert "REVISION REQUIRED" in reviewer_txt


def test_finops_review_iteration_loop_reset_continue_and_approve(tmp_path, monkeypatch):
    import json
    import uuid
    from types import SimpleNamespace
    from process_toolkit import paths as tk_paths
    from process_toolkit.feedback.iteration_feedback import (
        load_iteration_feedback,
        save_iteration_feedback,
    )
    from process_agents.finops.analysis_agent import (
        reset_finops_pipeline_state,
        log_finops_analysis_metadata,
    )
    from process_agents.common.utils_agent import (
        finops_stop_if_ready,
        release_pipeline_lock_after_run,
    )

    monkeypatch.setattr(tk_paths, "OUTPUT_DIR", str(tmp_path))

    # Seed stale approval + stale feedback from a prior unrelated run
    with open(tk_paths.output_path("approval.json"), "w", encoding="utf-8") as f:
        json.dump({"finops_review_status": "APPROVED"}, f)
    save_iteration_feedback({"status": "REVISION REQUIRED", "issues": [{"instruction": "stale"}]}, channel="finops_review")

    turn_ctx = SimpleNamespace(state={}, invocation_id=uuid.uuid4().hex)
    try:
        # Pipeline before_agent_callback claims lock and wipes stale approval & mailboxes
        assert reset_finops_pipeline_state(turn_ctx) is None
        assert not os.path.exists(tk_paths.output_path("approval.json"))
        assert load_iteration_feedback(reset_data=False, channel="finops_review") == {}

        # Stage 1 writes finops_analysis feedback; a reentrant metadata call in the SAME turn must not wipe it
        save_iteration_feedback(
            {"status": "REVISION REQUIRED", "issues": [{"instruction": "intake", "metadata": {"extracted_requirements": {"organization_name": "Acme"}}}]},
            channel="finops_analysis",
        )
        res_meta = log_finops_analysis_metadata("Finance", 2, tool_context=turn_ctx)
        assert not res_meta.startswith("ERROR:")
        assert load_iteration_feedback(reset_data=False, channel="finops_analysis").get("data")

        # Stage 2: FinOps_Agent saves the assessment
        with open(tk_paths.output_path("finops_data.json"), "w", encoding="utf-8") as f:
            json.dump({"document_metadata": {"organization_name": "Acme"}}, f)

        # Iteration 1: reviewer requests revision -> stop controller continues
        save_iteration_feedback(
            {"status": "REVISION REQUIRED", "issues": [{"location": "domains.rate_optimization", "instruction": "Add 3-yr Savings Plan target"}]},
            channel="finops_review",
        )
        tool_ctx_1 = SimpleNamespace(actions=SimpleNamespace(escalate=False))
        msg1 = finops_stop_if_ready(tool_ctx_1)
        assert "Continue" in msg1
        assert tool_ctx_1.actions.escalate is False

        # Iteration 2: FinOps_Agent reads finops_review feedback, fixes, reviewer approves -> stop controller escalates
        fb = load_iteration_feedback(reset_data=True, channel="finops_review")
        assert fb["data"][0]["instruction"] == "Add 3-yr Savings Plan target"
        save_iteration_feedback({"status": "FINOPS_REVIEW_APPROVED", "notes": "All checks passed."}, channel="finops_review")

        tool_ctx_2 = SimpleNamespace(actions=SimpleNamespace(escalate=False))
        msg2 = finops_stop_if_ready(tool_ctx_2)
        assert "All approvals present" in msg2
        assert tool_ctx_2.actions.escalate is True
    finally:
        release_pipeline_lock_after_run(turn_ctx)


def test_root_router_and_consultant_prioritize_advisory_planning_over_import():
    from pathlib import Path

    root_dir = Path(__file__).resolve().parents[1]
    router_text = (root_dir / "instructions" / "common" / "agent.txt").read_text(encoding="utf-8")
    consultant_text = (root_dir / "instructions" / "finops" / "consultant_agent.txt").read_text(encoding="utf-8")

    # Domain-agnostic advisory/planning precedence over import & creation
    assert 'ADVISORY / PLANNING / "HOW DO I..." QUESTIONS vs. EXECUTION' in router_text
    assert "BACKGROUND CONTEXT IS NOT AN EXECUTION COMMAND" in router_text
    assert "### 1j. FINOPS ASSESSMENT CREATION OR UPDATE" in router_text
    assert "### 4p. FINOPS ASSESSMENT GUIDANCE, PLANNING, INTERVIEW & Q&A" in router_text
    assert "### 4q. FINOPS ASSESSMENT QUALITY AUDIT & REVIEW" in router_text

    # Consultant handles engagement planning & baseline confirmation directly
    assert "ASSESSMENT PLANNING & ENGAGEMENT APPROACH" in consultant_text


def test_gcp_router_routes_5_lens_bottlenecks_and_weights_to_consultant_and_update_preserves_lenses():
    from pathlib import Path

    root_dir = Path(__file__).resolve().parents[1]
    router_text = (root_dir / "instructions" / "common" / "agent.txt").read_text(encoding="utf-8")
    finops_agent_text = (root_dir / "instructions" / "finops" / "finops_agent.txt").read_text(encoding="utf-8")
    import_text = (root_dir / "instructions" / "finops" / "import_agent.txt").read_text(encoding="utf-8")

    s3h = router_text.index("### 3h. FINOPS COST OPTIMIZATION & COMMITMENT SIMULATION")
    s4a = router_text.index("### 4a. PROCESS EXPLANATION / REVIEW", s3h)
    sec_3h = router_text[s3h:s4a]
    assert "5-Lens bottlenecks" in sec_3h
    assert "FinOps_Consultant_Agent" in sec_3h

    s1j = router_text.index("### 1j. FINOPS ASSESSMENT CREATION OR UPDATE")
    s2 = router_text.index("## 2. MODIFICATION REQUESTS", s1j)
    sec_1j = router_text[s1j:s2]
    assert "capability weighting preset" in sec_1j
    assert "update_finops_assessment" in sec_1j

    assert "Never drop `lens_assessments`" in finops_agent_text
    assert 'NEVER write\n     "NOT evaluated"' in import_text or '"NOT evaluated"' in import_text

    # Regression: import_agent.txt's canonical schema mapping list used to omit
    # lens_assessments entirely, so explicit per-stakeholder-cohort 5-Lens scores
    # in source documents (e.g. "Finance rated Process 2/4, Engineering rated it
    # 1/4") were silently dropped during import despite being correctly narrated
    # in the chat response -- confirmed via a live CLI functional test.
    assert "lens_assessments" in import_text
    assert "current_lenses" in import_text
    assert "target_group" in import_text
    assert "SEPARATE" in import_text


def test_finops_chunk_extractor_instructions_shape_lens_assessments_entries():
    instructions_path = os.path.join(ROOT, "instructions", "finops", "chunk_extractor_agent.txt")
    with open(instructions_path, "r", encoding="utf-8") as f:
        text = f.read()
    assert "current_lenses" in text
    assert "target_group" in text
    assert "SEPARATE" in text


def test_finops_what_if_and_baselines_are_wired(monkeypatch):
    from pathlib import Path

    from process_agents.finops import simulation_agent

    sent = []
    monkeypatch.setattr(simulation_agent, "simulate_finops_savings_and_risk", lambda data, assumptions: sent.append(assumptions) or {})
    simulation_agent.simulate_finops_savings(target_commitment_coverage_pct=90)
    assert {k: v for k, v in sent[0].items() if v is not None} == {"target_commitment_coverage_pct": 90}

    instructions = Path(__file__).resolve().parents[1] / "instructions"
    consultant = (instructions / "finops/consultant_agent.txt").read_text(encoding="utf-8")
    for tool in ("save_finops_baseline", "list_finops_baselines", "compare_finops_to_baseline"):
        assert tool in consultant
    assert "WHAT-IF ASSUMPTIONS" in (instructions / "finops/simulation_query_agent.txt").read_text(encoding="utf-8")
