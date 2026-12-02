import os
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")


def test_finops_analysis_agent_registers_expected_tools():
    from process_agents.finops.analysis_agent import finops_analysis_agent
    from process_agents.common.utils import (
        load_directory_context,
        load_requirements_summary,
        load_master_finops_json,
        save_iteration_feedback,
    )

    assert set(finops_analysis_agent.tools) == {
        load_directory_context,
        load_requirements_summary,
        load_master_finops_json,
        save_iteration_feedback,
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
        load_full_finops_context,
        diagnose_finops_missing_fields,
        export_finops_assessment_spreadsheet,
        import_finops_assessment_spreadsheet,
        update_finops_assessment,
        create_executive_deck,
    )

    assert set(finops_consultant_agent.tools) == {
        load_full_finops_context,
        diagnose_finops_missing_fields,
        export_finops_assessment_spreadsheet,
        import_finops_assessment_spreadsheet,
        update_finops_assessment,
        create_executive_deck,
    }


def test_finops_import_agent_registers_directory_and_schema_tools():
    from process_agents.finops.import_agent import finops_import_agent
    from process_agents.common.utils import (
        load_directory_context,
        load_master_finops_json,
        validate_finops_json,
        persist_final_finops_json,
        import_finops_assessment_spreadsheet,
    )

    assert set(finops_import_agent.tools) == {
        load_directory_context,
        load_master_finops_json,
        validate_finops_json,
        persist_final_finops_json,
        import_finops_assessment_spreadsheet,
    }


def test_finops_reviewer_agent_registers_context_and_feedback_tools():
    from process_agents.finops.reviewer_agent import finops_reviewer_agent
    from process_agents.common.utils import (
        load_full_finops_context,
        save_iteration_feedback,
    )

    assert set(finops_reviewer_agent.tools) == {
        load_full_finops_context,
        save_iteration_feedback,
    }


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
