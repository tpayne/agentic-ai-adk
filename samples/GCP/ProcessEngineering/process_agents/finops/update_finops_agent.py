# process_agents/finops/update_finops_agent.py
#
# Update-pipeline mirror of create_finops_agent.py's Full_FinOps_Pipeline --
# same flat FinOps_Agent -> FinOps_Reviewer_Agent -> stop-controller review
# loop, entered via FinOps_Update_Analyst (which diffs the change request
# against the existing baseline and writes structured deltas to
# channel="finops_analysis"), with deterministic lock acquire + stale state
# reset before Stage 1 and unconditional lock release on pipeline exit.

import logging
from google.adk.agents import LoopAgent, SequentialAgent

from ..common.utils import (
    load_master_finops_json,
    load_iteration_feedback,
    assessment_feedback_tool,
    export_finops_assessment_spreadsheet,
    getProperty,
)
from .analysis_agent import (
    log_finops_analysis_metadata,
    reset_finops_pipeline_state,
)
from .finops_agent import finops_agent
from .reviewer_agent import finops_loop_reviewer_agent
from ..common.doc_creation_agent import build_doc_creation_agent
from ..common.utils_agent import (
    stop_controller_agent,
    status_logger,
    finops_stop_if_ready,
    release_pipeline_lock_after_run,
    mute_agent,
    unmute_agent,
)
from ..common.agent_wrappers import ProcessLlmAgent, ProcessAgent

logger = logging.getLogger("ProcessArchitect.UpdateFinOpsPipeline")

SAFE_LOOP_ITERS = int(getProperty("loopIterations", default=2))

# ---------------------------------------------------------
# STAGE 1: DELTA ANALYSIS (diffs against existing assessment baseline)
# ---------------------------------------------------------
finops_update_analyst = ProcessLlmAgent(
    name="FinOps_Update_Analyst",
    description=(
        "Diffs an update or newly reported cloud telemetry against the existing FinOps assessment "
        "and produces a targeted delta instruction for FinOps_Agent."
    ),
    instruction_file="finops/update_analysis_agent.txt",
    tools=[
        load_master_finops_json,
        load_iteration_feedback,
        log_finops_analysis_metadata,
        assessment_feedback_tool("finops"),
    ],
)

# ---------------------------------------------------------
# CLONES FOR UPDATE PIPELINE
# ---------------------------------------------------------
mute_agent_update_instance = ProcessAgent(
    name=mute_agent.name + "_FinOps_Update",
    model=mute_agent.model,
    description=mute_agent.description,
    instruction=mute_agent.instruction,
    tools=mute_agent.tools,
)

unmute_agent_update_instance = ProcessAgent(
    name=unmute_agent.name + "_FinOps_Update",
    model=unmute_agent.model,
    description=unmute_agent.description,
    instruction=unmute_agent.instruction,
    tools=unmute_agent.tools,
)

finops_agent_update_instance = ProcessLlmAgent(
    name=finops_agent.name + "_Update",
    model=finops_agent.model,
    description=finops_agent.description,
    instruction=finops_agent.instruction,
    tools=finops_agent.tools,
    generate_content_config=finops_agent.generate_content_config,
    output_key=finops_agent.output_key,
    before_model_callback=finops_agent.before_model_callback,
    after_model_callback=finops_agent.after_model_callback,
)

finops_reviewer_update_instance = ProcessLlmAgent(
    name=finops_loop_reviewer_agent.name + "_Update",
    model=finops_loop_reviewer_agent.model,
    description=finops_loop_reviewer_agent.description,
    instruction=finops_loop_reviewer_agent.instruction,
    tools=finops_loop_reviewer_agent.tools,
    generate_content_config=finops_loop_reviewer_agent.generate_content_config,
    output_key=finops_loop_reviewer_agent.output_key,
    before_model_callback=finops_loop_reviewer_agent.before_model_callback,
    after_model_callback=finops_loop_reviewer_agent.after_model_callback,
)

stop_controller_update_instance = ProcessAgent(
    name=stop_controller_agent.name + "_FinOps_Update",
    model=stop_controller_agent.model,
    description=stop_controller_agent.description,
    instruction=stop_controller_agent.instruction,
    tools=[status_logger, finops_stop_if_ready],
    output_key=stop_controller_agent.output_key,
    before_model_callback=stop_controller_agent.before_model_callback,
    after_model_callback=stop_controller_agent.after_model_callback,
)

# ---------------------------------------------------------
# UPDATE REVIEW LOOP
# ---------------------------------------------------------
finops_update_review_loop = LoopAgent(
    name="FinOps_Update_Review_Loop",
    sub_agents=[
        finops_agent_update_instance,
        finops_reviewer_update_instance,
        stop_controller_update_instance,
    ],
    max_iterations=SAFE_LOOP_ITERS,
)

# ---------------------------------------------------------
# SPREADSHEET SYNCHRONIZATION AGENT
# ---------------------------------------------------------
finops_spreadsheet_export_agent = ProcessLlmAgent(
    name="FinOps_Spreadsheet_Export_Agent",
    description="Synchronizes and regenerates the multi-tab FinOps questionnaire spreadsheet (.xlsx) from the updated assessment baseline.",
    instruction=(
        "You are the FinOps Spreadsheet Synchronizer. Call export_finops_assessment_spreadsheet "
        "to ensure the Excel questionnaire workbook (.xlsx) is regenerated and synchronized with the latest FinOps assessment data."
    ),
    tools=[export_finops_assessment_spreadsheet],
)

# ---------------------------------------------------------
# FULL UPDATE PIPELINE
# ---------------------------------------------------------
update_finops_pipeline = SequentialAgent(
    name="Update_FinOps_Pipeline",
    description=(
        "Use this tool when the user wants to UPDATE, REVISE, or ADJUST an EXISTING FinOps "
        "assessment (e.g. updating commitment coverage, recalculating unit economics, adding "
        "new findings, or refining recommendations), re-evaluating improvements and re-generating "
        "the Word assessment report and Excel questionnaire spreadsheet in lockstep."
    ),
    sub_agents=[
        mute_agent_update_instance,
        finops_update_analyst,
        finops_update_review_loop,
        build_doc_creation_agent("FinOps_Update_Doc_Creation", schema_type="finops"),
        finops_spreadsheet_export_agent,
        unmute_agent_update_instance,
    ],
    before_agent_callback=reset_finops_pipeline_state,
    after_agent_callback=release_pipeline_lock_after_run,
)
