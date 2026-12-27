# process_agents/c2m2/update_c2m2_agent.py

import logging
from google.adk.agents import LoopAgent, SequentialAgent

from ..common.utils import (
    load_master_c2m2_json,
    load_iteration_feedback,
    assessment_feedback_tool,
    export_c2m2_spreadsheet,
    getProperty,
)
from .analysis_agent import (
    log_c2m2_analysis_metadata,
    reset_c2m2_pipeline_state,
)
from .c2m2_agent import c2m2_agent
from .reviewer_agent import c2m2_loop_reviewer_agent
from ..common.doc_creation_agent import build_doc_creation_agent
from ..common.utils_agent import (
    stop_controller_agent,
    status_logger,
    c2m2_stop_if_ready,
    release_pipeline_lock_after_run,
    mute_agent,
    unmute_agent,
)
from ..common.agent_wrappers import ProcessLlmAgent, ProcessAgent

logger = logging.getLogger("ProcessArchitect.UpdateC2M2Pipeline")

SAFE_LOOP_ITERS = int(getProperty("loopIterations", default=2))

c2m2_update_analyst = ProcessLlmAgent(
    name="C2M2_Update_Analyst",
    description=(
        "Diffs an update or newly reported cybersecurity telemetry (Patch SLA, MFA, PAM, EDR/SIEM, "
        "MTTD/MTTR, Backup Recovery, or practice weights) against the existing C2M2 assessment."
    ),
    instruction_file="c2m2/update_analysis_agent.txt",
    tools=[
        load_master_c2m2_json,
        load_iteration_feedback,
        log_c2m2_analysis_metadata,
        assessment_feedback_tool("c2m2"),
    ],
)

mute_agent_update_instance = ProcessAgent(
    name=mute_agent.name + "_C2M2_Update",
    model=mute_agent.model,
    description=mute_agent.description,
    instruction=mute_agent.instruction,
    tools=mute_agent.tools,
)

unmute_agent_update_instance = ProcessAgent(
    name=unmute_agent.name + "_C2M2_Update",
    model=unmute_agent.model,
    description=unmute_agent.description,
    instruction=unmute_agent.instruction,
    tools=unmute_agent.tools,
)

c2m2_agent_update_instance = ProcessLlmAgent(
    name=c2m2_agent.name + "_Update",
    model=c2m2_agent.model,
    description=c2m2_agent.description,
    instruction=c2m2_agent.instruction,
    tools=c2m2_agent.tools,
    generate_content_config=c2m2_agent.generate_content_config,
    output_key=c2m2_agent.output_key,
    before_model_callback=c2m2_agent.before_model_callback,
    after_model_callback=c2m2_agent.after_model_callback,
)

c2m2_reviewer_update_instance = ProcessLlmAgent(
    name=c2m2_loop_reviewer_agent.name + "_Update",
    model=c2m2_loop_reviewer_agent.model,
    description=c2m2_loop_reviewer_agent.description,
    instruction=c2m2_loop_reviewer_agent.instruction,
    tools=c2m2_loop_reviewer_agent.tools,
    generate_content_config=c2m2_loop_reviewer_agent.generate_content_config,
    output_key=c2m2_loop_reviewer_agent.output_key,
    before_model_callback=c2m2_loop_reviewer_agent.before_model_callback,
    after_model_callback=c2m2_loop_reviewer_agent.after_model_callback,
)

stop_controller_update_instance = ProcessAgent(
    name=stop_controller_agent.name + "_C2M2_Update",
    model=stop_controller_agent.model,
    description=stop_controller_agent.description,
    instruction=stop_controller_agent.instruction,
    tools=[status_logger, c2m2_stop_if_ready],
    output_key=stop_controller_agent.output_key,
    before_model_callback=stop_controller_agent.before_model_callback,
    after_model_callback=stop_controller_agent.after_model_callback,
)

c2m2_update_review_loop = LoopAgent(
    name="C2M2_Update_Review_Loop",
    sub_agents=[
        c2m2_agent_update_instance,
        c2m2_reviewer_update_instance,
        stop_controller_update_instance,
    ],
    max_iterations=SAFE_LOOP_ITERS,
)

c2m2_spreadsheet_export_agent = ProcessLlmAgent(
    name="C2M2_Spreadsheet_Export_Agent",
    description="Synchronizes and regenerates the multi-tab C2M2 questionnaire workbook (.xlsx).",
    instruction=(
        "You are the C2M2 Spreadsheet Synchronizer. Call export_c2m2_spreadsheet "
        "to regenerate the Excel workbook (.xlsx) synchronized with the latest C2M2 assessment."
    ),
    tools=[export_c2m2_spreadsheet],
)

update_c2m2_pipeline = SequentialAgent(
    name="Update_C2M2_Pipeline",
    description=(
        "Use this tool when the user wants to UPDATE, REVISE, or ADJUST an EXISTING C2M2 v2.1 "
        "cybersecurity maturity assessment (updating telemetry, MIL scores, practice weights, "
        "findings, or recommendations) and regenerate Word, deck, and Excel deliverables in lockstep."
    ),
    sub_agents=[
        mute_agent_update_instance,
        c2m2_update_analyst,
        c2m2_update_review_loop,
        build_doc_creation_agent("C2M2_Update_Doc_Creation", schema_type="c2m2"),
        c2m2_spreadsheet_export_agent,
        unmute_agent_update_instance,
    ],
    before_agent_callback=reset_c2m2_pipeline_state,
    after_agent_callback=release_pipeline_lock_after_run,
)
