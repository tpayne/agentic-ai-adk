# process_agents/itsm_maturity/update_itsm_maturity_agent.py

import logging
from google.adk.agents import LoopAgent, SequentialAgent

from ..common.utils import (
    load_master_itsm_maturity_json,
    load_iteration_feedback,
    assessment_feedback_tool,
    export_itsm_maturity_spreadsheet,
    getProperty,
)
from .analysis_agent import (
    log_itsm_maturity_analysis_metadata,
    reset_itsm_maturity_pipeline_state,
)
from .itsm_maturity_agent import itsm_maturity_agent
from .reviewer_agent import itsm_maturity_loop_reviewer_agent
from ..common.doc_creation_agent import build_doc_creation_agent
from ..common.utils_agent import (
    stop_controller_agent,
    status_logger,
    itsm_maturity_stop_if_ready,
    release_pipeline_lock_after_run,
    mute_agent,
    unmute_agent,
)
from ..common.agent_wrappers import ProcessLlmAgent, ProcessAgent

logger = logging.getLogger("ProcessArchitect.UpdateItsmMaturityPipeline")

SAFE_LOOP_ITERS = int(getProperty("loopIterations", default=2))

itsm_maturity_update_analyst = ProcessLlmAgent(
    name="ITSM_Maturity_Update_Analyst",
    description=(
        "Diffs an update or newly reported service desk telemetry (FCR, MTTR, CFR, CMDB "
        "accuracy, SLA compliance, or practice weights) against the existing ITSM maturity "
        "assessment and produces a targeted delta instruction for ITSM_Maturity_Agent."
    ),
    instruction_file="itsm_maturity/update_analysis_agent.txt",
    tools=[
        load_master_itsm_maturity_json,
        load_iteration_feedback,
        log_itsm_maturity_analysis_metadata,
        assessment_feedback_tool("itsm_maturity"),
    ],
)

mute_agent_update_instance = ProcessAgent(
    name=mute_agent.name + "_ItsmMaturity_Update",
    model=mute_agent.model,
    description=mute_agent.description,
    instruction=mute_agent.instruction,
    tools=mute_agent.tools,
)

unmute_agent_update_instance = ProcessAgent(
    name=unmute_agent.name + "_ItsmMaturity_Update",
    model=unmute_agent.model,
    description=unmute_agent.description,
    instruction=unmute_agent.instruction,
    tools=unmute_agent.tools,
)

itsm_maturity_agent_update_instance = ProcessLlmAgent(
    name=itsm_maturity_agent.name + "_Update",
    model=itsm_maturity_agent.model,
    description=itsm_maturity_agent.description,
    instruction=itsm_maturity_agent.instruction,
    tools=itsm_maturity_agent.tools,
    generate_content_config=itsm_maturity_agent.generate_content_config,
    output_key=itsm_maturity_agent.output_key,
    before_model_callback=itsm_maturity_agent.before_model_callback,
    after_model_callback=itsm_maturity_agent.after_model_callback,
)

itsm_maturity_reviewer_update_instance = ProcessLlmAgent(
    name=itsm_maturity_loop_reviewer_agent.name + "_Update",
    model=itsm_maturity_loop_reviewer_agent.model,
    description=itsm_maturity_loop_reviewer_agent.description,
    instruction=itsm_maturity_loop_reviewer_agent.instruction,
    tools=itsm_maturity_loop_reviewer_agent.tools,
    generate_content_config=itsm_maturity_loop_reviewer_agent.generate_content_config,
    output_key=itsm_maturity_loop_reviewer_agent.output_key,
    before_model_callback=itsm_maturity_loop_reviewer_agent.before_model_callback,
    after_model_callback=itsm_maturity_loop_reviewer_agent.after_model_callback,
)

stop_controller_update_instance = ProcessAgent(
    name=stop_controller_agent.name + "_ItsmMaturity_Update",
    model=stop_controller_agent.model,
    description=stop_controller_agent.description,
    instruction=stop_controller_agent.instruction,
    tools=[status_logger, itsm_maturity_stop_if_ready],
    output_key=stop_controller_agent.output_key,
    before_model_callback=stop_controller_agent.before_model_callback,
    after_model_callback=stop_controller_agent.after_model_callback,
)

itsm_maturity_update_review_loop = LoopAgent(
    name="ITSM_Maturity_Update_Review_Loop",
    sub_agents=[
        itsm_maturity_agent_update_instance,
        itsm_maturity_reviewer_update_instance,
        stop_controller_update_instance,
    ],
    max_iterations=SAFE_LOOP_ITERS,
)

itsm_maturity_spreadsheet_export_agent = ProcessLlmAgent(
    name="ITSM_Maturity_Spreadsheet_Export_Agent",
    description="Synchronizes and regenerates the multi-tab ITSM Maturity questionnaire spreadsheet (.xlsx) from the updated assessment baseline.",
    instruction=(
        "You are the ITSM Maturity Spreadsheet Synchronizer. Call export_itsm_maturity_spreadsheet "
        "to ensure the Excel questionnaire workbook (.xlsx) is regenerated and synchronized with the latest ITSM maturity assessment data."
    ),
    tools=[export_itsm_maturity_spreadsheet],
)

update_itsm_maturity_pipeline = SequentialAgent(
    name="Update_ITSM_Maturity_Pipeline",
    description=(
        "Use this tool when the user wants to UPDATE, REVISE, or ADJUST an EXISTING vendor-neutral "
        "ITSM maturity assessment (e.g. updating FCR, P1 MTTR, Change Failure Rate, CMDB accuracy, "
        "practice weights, adding findings, or refining recommendations), re-evaluating maturity scores "
        "and regenerating the Word assessment report and Excel workbook in lockstep."
    ),
    sub_agents=[
        mute_agent_update_instance,
        itsm_maturity_update_analyst,
        itsm_maturity_update_review_loop,
        build_doc_creation_agent("ITSM_Maturity_Update_Doc_Creation", schema_type="itsm_maturity"),
        itsm_maturity_spreadsheet_export_agent,
        unmute_agent_update_instance,
    ],
    before_agent_callback=reset_itsm_maturity_pipeline_state,
    after_agent_callback=release_pipeline_lock_after_run,
)
