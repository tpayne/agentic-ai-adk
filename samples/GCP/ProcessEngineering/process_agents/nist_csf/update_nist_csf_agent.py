# process_agents/nist_csf/update_nist_csf_agent.py

import logging
from google.adk.agents import LoopAgent, SequentialAgent

from ..common.utils import (
    load_master_nist_csf_json,
    load_iteration_feedback,
    assessment_feedback_tool,
    export_nist_csf_spreadsheet,
    getProperty,
)
from .analysis_agent import (
    log_nist_csf_analysis_metadata,
    reset_nist_csf_pipeline_state,
)
from .nist_csf_agent import nist_csf_agent
from .reviewer_agent import nist_csf_loop_reviewer_agent
from ..common.doc_creation_agent import build_doc_creation_agent
from ..common.utils_agent import (
    stop_controller_agent,
    status_logger,
    nist_csf_stop_if_ready,
    release_pipeline_lock_after_run,
    mute_agent,
    unmute_agent,
)
from ..common.agent_wrappers import ProcessLlmAgent, ProcessAgent

logger = logging.getLogger("ProcessArchitect.UpdateNistCsfPipeline")

SAFE_LOOP_ITERS = int(getProperty("loopIterations", default=2))

nist_csf_update_analyst = ProcessLlmAgent(
    name="NIST_CSF_Update_Analyst",
    description=(
        "Diffs an update or newly reported cybersecurity telemetry (Patch SLA, MFA, PAM, EDR/SIEM, "
        "MTTD/MTTR, Backup Recovery, or category weights) against the existing NIST CSF 2.0 assessment."
    ),
    instruction_file="nist_csf/update_analysis_agent.txt",
    tools=[
        load_master_nist_csf_json,
        load_iteration_feedback,
        log_nist_csf_analysis_metadata,
        assessment_feedback_tool("nist_csf"),
    ],
)

mute_agent_update_instance = ProcessAgent(
    name=mute_agent.name + "_NistCsf_Update",
    model=mute_agent.model,
    description=mute_agent.description,
    instruction=mute_agent.instruction,
    tools=mute_agent.tools,
)

unmute_agent_update_instance = ProcessAgent(
    name=unmute_agent.name + "_NistCsf_Update",
    model=unmute_agent.model,
    description=unmute_agent.description,
    instruction=unmute_agent.instruction,
    tools=unmute_agent.tools,
)

nist_csf_agent_update_instance = ProcessLlmAgent(
    name=nist_csf_agent.name + "_Update",
    model=nist_csf_agent.model,
    description=nist_csf_agent.description,
    instruction=nist_csf_agent.instruction,
    tools=nist_csf_agent.tools,
    generate_content_config=nist_csf_agent.generate_content_config,
    output_key=nist_csf_agent.output_key,
    before_model_callback=nist_csf_agent.before_model_callback,
    after_model_callback=nist_csf_agent.after_model_callback,
)

nist_csf_reviewer_update_instance = ProcessLlmAgent(
    name=nist_csf_loop_reviewer_agent.name + "_Update",
    model=nist_csf_loop_reviewer_agent.model,
    description=nist_csf_loop_reviewer_agent.description,
    instruction=nist_csf_loop_reviewer_agent.instruction,
    tools=nist_csf_loop_reviewer_agent.tools,
    generate_content_config=nist_csf_loop_reviewer_agent.generate_content_config,
    output_key=nist_csf_loop_reviewer_agent.output_key,
    before_model_callback=nist_csf_loop_reviewer_agent.before_model_callback,
    after_model_callback=nist_csf_loop_reviewer_agent.after_model_callback,
)

stop_controller_update_instance = ProcessAgent(
    name=stop_controller_agent.name + "_NistCsf_Update",
    model=stop_controller_agent.model,
    description=stop_controller_agent.description,
    instruction=stop_controller_agent.instruction,
    tools=[status_logger, nist_csf_stop_if_ready],
    output_key=stop_controller_agent.output_key,
    before_model_callback=stop_controller_agent.before_model_callback,
    after_model_callback=stop_controller_agent.after_model_callback,
)

nist_csf_update_review_loop = LoopAgent(
    name="NIST_CSF_Update_Review_Loop",
    sub_agents=[
        nist_csf_agent_update_instance,
        nist_csf_reviewer_update_instance,
        stop_controller_update_instance,
    ],
    max_iterations=SAFE_LOOP_ITERS,
)

nist_csf_spreadsheet_export_agent = ProcessLlmAgent(
    name="NIST_CSF_Spreadsheet_Export_Agent",
    description="Synchronizes and regenerates the multi-tab NIST CSF 2.0 questionnaire workbook (.xlsx).",
    instruction=(
        "You are the NIST CSF 2.0 Spreadsheet Synchronizer. Call export_nist_csf_spreadsheet "
        "to regenerate the Excel workbook (.xlsx) synchronized with the latest NIST CSF 2.0 assessment."
    ),
    tools=[export_nist_csf_spreadsheet],
)

update_nist_csf_pipeline = SequentialAgent(
    name="Update_NIST_CSF_Pipeline",
    description=(
        "Use this tool when the user wants to UPDATE, REVISE, or ADJUST an EXISTING NIST CSF 2.0 "
        "cybersecurity maturity assessment (updating telemetry, Tier 1-4 scores, category weights, "
        "findings, or recommendations) and regenerate Word, deck, and Excel deliverables in lockstep."
    ),
    sub_agents=[
        mute_agent_update_instance,
        nist_csf_update_analyst,
        nist_csf_update_review_loop,
        build_doc_creation_agent("NIST_CSF_Update_Doc_Creation", schema_type="nist_csf"),
        nist_csf_spreadsheet_export_agent,
        unmute_agent_update_instance,
    ],
    before_agent_callback=reset_nist_csf_pipeline_state,
    after_agent_callback=release_pipeline_lock_after_run,
)
