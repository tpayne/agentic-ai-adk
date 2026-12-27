# process_agents/finops/create_finops_agent.py
#
# Generate/review loop + final document-render stage for a NEW FinOps
# assessment. Mirrors create_itsm_agent.py / ea_pipeline_agent.py's flat
# generate -> review -> stop-controller loop shape, with deterministic
# pipeline lock acquire + stale approval/counter/mailbox reset before
# Stage 1 and unconditional lock release on pipeline exit.

import logging
from google.adk.agents import LoopAgent, SequentialAgent

from ..common.utils import getProperty
from .analysis_agent import finops_analysis_agent, reset_finops_pipeline_state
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
from ..common.agent_wrappers import ProcessAgent, ProcessLlmAgent

logger = logging.getLogger("ProcessArchitect.CreateFinOpsPipeline")

SAFE_LOOP_ITERS = int(getProperty("loopIterations", default=2))

# Fresh clones of utility singletons (each ADK BaseAgent instance can only have one parent)
mute_agent_instance = ProcessAgent(
    name=mute_agent.name + "_FinOps",
    model=mute_agent.model,
    description=mute_agent.description,
    instruction=mute_agent.instruction,
    tools=mute_agent.tools,
)

unmute_agent_instance = ProcessAgent(
    name=unmute_agent.name + "_FinOps",
    model=unmute_agent.model,
    description=unmute_agent.description,
    instruction=unmute_agent.instruction,
    tools=unmute_agent.tools,
)

stop_controller_agent_instance = ProcessAgent(
    name=stop_controller_agent.name + "_FinOps",
    model=stop_controller_agent.model,
    description=stop_controller_agent.description,
    instruction=stop_controller_agent.instruction,
    tools=[status_logger, finops_stop_if_ready],
    output_key=stop_controller_agent.output_key,
    before_model_callback=stop_controller_agent.before_model_callback,
    after_model_callback=stop_controller_agent.after_model_callback,
)

# Loop clone of reviewer agent so standalone finops_reviewer_agent can remain
# a direct child of root_agent without multiple-parent conflict.
finops_reviewer_loop_instance = ProcessLlmAgent(
    name=finops_loop_reviewer_agent.name + "_Loop_Inst",
    model=finops_loop_reviewer_agent.model,
    description=finops_loop_reviewer_agent.description,
    instruction=finops_loop_reviewer_agent.instruction,
    tools=finops_loop_reviewer_agent.tools,
    generate_content_config=finops_loop_reviewer_agent.generate_content_config,
    output_key=finops_loop_reviewer_agent.output_key,
    before_model_callback=finops_loop_reviewer_agent.before_model_callback,
    after_model_callback=finops_loop_reviewer_agent.after_model_callback,
)

# Review Loop: FinOps_Agent -> FinOps_Reviewer_Agent_Loop_Inst -> stop_controller
finops_review_loop = LoopAgent(
    name="FinOps_Review_Loop",
    sub_agents=[
        finops_agent,
        finops_reviewer_loop_instance,
        stop_controller_agent_instance,
    ],
    # The stop controller ends the loop at SAFE_LOOP_ITERS. The spare pass is for an author that saved nothing and is asked once more.
    max_iterations=SAFE_LOOP_ITERS + 1,
)

finops_doc_agent = build_doc_creation_agent("FinOps_Doc_Creation", schema_type="finops")

# Full Pipeline: Analysis -> Review Loop -> Doc Creation
full_finops_pipeline = SequentialAgent(
    name="Full_FinOps_Pipeline",
    description=(
        "Use this tool ONLY when the user wants to CREATE or CONDUCT a FinOps assessment, "
        "evaluating cloud financial management practices against FinOps Foundation Framework "
        "standards, scoring maturity, suggesting optimization improvements, and generating a "
        "client-ready Word report, PowerPoint executive deck, and Excel maturity workbook."
    ),
    sub_agents=[
        mute_agent_instance,
        finops_analysis_agent,
        finops_review_loop,
        finops_doc_agent,
        unmute_agent_instance,
    ],
    before_agent_callback=reset_finops_pipeline_state,
    after_agent_callback=release_pipeline_lock_after_run,
)
