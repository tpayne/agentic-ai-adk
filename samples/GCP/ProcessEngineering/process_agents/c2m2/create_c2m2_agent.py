# process_agents/c2m2/create_c2m2_agent.py

import logging
from google.adk.agents import LoopAgent, SequentialAgent

from ..common.utils import getProperty
from .analysis_agent import c2m2_analysis_agent, reset_c2m2_pipeline_state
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
from ..common.agent_wrappers import ProcessAgent, ProcessLlmAgent

logger = logging.getLogger("ProcessArchitect.CreateC2M2Pipeline")

SAFE_LOOP_ITERS = int(getProperty("loopIterations", default=2))

mute_agent_instance = ProcessAgent(
    name=mute_agent.name + "_C2M2",
    model=mute_agent.model,
    description=mute_agent.description,
    instruction=mute_agent.instruction,
    tools=mute_agent.tools,
)

unmute_agent_instance = ProcessAgent(
    name=unmute_agent.name + "_C2M2",
    model=unmute_agent.model,
    description=unmute_agent.description,
    instruction=unmute_agent.instruction,
    tools=unmute_agent.tools,
)

stop_controller_agent_instance = ProcessAgent(
    name=stop_controller_agent.name + "_C2M2",
    model=stop_controller_agent.model,
    description=stop_controller_agent.description,
    instruction=stop_controller_agent.instruction,
    tools=[status_logger, c2m2_stop_if_ready],
    output_key=stop_controller_agent.output_key,
    before_model_callback=stop_controller_agent.before_model_callback,
    after_model_callback=stop_controller_agent.after_model_callback,
)

c2m2_reviewer_loop_instance = ProcessLlmAgent(
    name=c2m2_loop_reviewer_agent.name + "_Loop_Inst",
    model=c2m2_loop_reviewer_agent.model,
    description=c2m2_loop_reviewer_agent.description,
    instruction=c2m2_loop_reviewer_agent.instruction,
    tools=c2m2_loop_reviewer_agent.tools,
    generate_content_config=c2m2_loop_reviewer_agent.generate_content_config,
    output_key=c2m2_loop_reviewer_agent.output_key,
    before_model_callback=c2m2_loop_reviewer_agent.before_model_callback,
    after_model_callback=c2m2_loop_reviewer_agent.after_model_callback,
)

c2m2_review_loop = LoopAgent(
    name="C2M2_Review_Loop",
    sub_agents=[
        c2m2_agent,
        c2m2_reviewer_loop_instance,
        stop_controller_agent_instance,
    ],
    # The stop controller ends the loop at SAFE_LOOP_ITERS. The spare pass is for an author that saved nothing and is asked once more.
    max_iterations=SAFE_LOOP_ITERS + 1,
)

c2m2_doc_agent = build_doc_creation_agent("C2M2_Doc_Creation", schema_type="c2m2")

full_c2m2_pipeline = SequentialAgent(
    name="Full_C2M2_Pipeline",
    description=(
        "Use this tool ONLY when the user wants to CREATE or CONDUCT a C2M2 v2.1 cybersecurity "
        "capability maturity assessment (scoring 10 C2M2 domains / 43 objectives on the "
        "MIL0-MIL3 scale, 5 orthogonal dimensions, separated security KPIs, and generating a "
        "client-ready Word report, executive deck, and Excel workbook)."
    ),
    sub_agents=[
        mute_agent_instance,
        c2m2_analysis_agent,
        c2m2_review_loop,
        c2m2_doc_agent,
        unmute_agent_instance,
    ],
    before_agent_callback=reset_c2m2_pipeline_state,
    after_agent_callback=release_pipeline_lock_after_run,
)
