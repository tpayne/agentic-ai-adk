# process_agents/itsm_maturity/create_itsm_maturity_agent.py

import logging
from google.adk.agents import LoopAgent, SequentialAgent

from ..common.utils import getProperty
from .analysis_agent import itsm_maturity_analysis_agent, reset_itsm_maturity_pipeline_state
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
from ..common.agent_wrappers import ProcessAgent, ProcessLlmAgent

logger = logging.getLogger("ProcessArchitect.CreateItsmMaturityPipeline")

SAFE_LOOP_ITERS = int(getProperty("loopIterations", default=2))

mute_agent_instance = ProcessAgent(
    name=mute_agent.name + "_ItsmMaturity",
    model=mute_agent.model,
    description=mute_agent.description,
    instruction=mute_agent.instruction,
    tools=mute_agent.tools,
)

unmute_agent_instance = ProcessAgent(
    name=unmute_agent.name + "_ItsmMaturity",
    model=unmute_agent.model,
    description=unmute_agent.description,
    instruction=unmute_agent.instruction,
    tools=unmute_agent.tools,
)

stop_controller_agent_instance = ProcessAgent(
    name=stop_controller_agent.name + "_ItsmMaturity",
    model=stop_controller_agent.model,
    description=stop_controller_agent.description,
    instruction=stop_controller_agent.instruction,
    tools=[status_logger, itsm_maturity_stop_if_ready],
    output_key=stop_controller_agent.output_key,
    before_model_callback=stop_controller_agent.before_model_callback,
    after_model_callback=stop_controller_agent.after_model_callback,
)

itsm_maturity_reviewer_loop_instance = ProcessLlmAgent(
    name=itsm_maturity_loop_reviewer_agent.name + "_Loop_Inst",
    model=itsm_maturity_loop_reviewer_agent.model,
    description=itsm_maturity_loop_reviewer_agent.description,
    instruction=itsm_maturity_loop_reviewer_agent.instruction,
    tools=itsm_maturity_loop_reviewer_agent.tools,
    generate_content_config=itsm_maturity_loop_reviewer_agent.generate_content_config,
    output_key=itsm_maturity_loop_reviewer_agent.output_key,
    before_model_callback=itsm_maturity_loop_reviewer_agent.before_model_callback,
    after_model_callback=itsm_maturity_loop_reviewer_agent.after_model_callback,
)

itsm_maturity_review_loop = LoopAgent(
    name="ITSM_Maturity_Review_Loop",
    sub_agents=[
        itsm_maturity_agent,
        itsm_maturity_reviewer_loop_instance,
        stop_controller_agent_instance,
    ],
    # The stop controller ends the loop at SAFE_LOOP_ITERS. The spare pass is for an author that saved nothing and is asked once more.
    max_iterations=SAFE_LOOP_ITERS + 1,
)

itsm_maturity_doc_agent = build_doc_creation_agent("ITSM_Maturity_Doc_Creation", schema_type="itsm_maturity")

full_itsm_maturity_pipeline = SequentialAgent(
    name="Full_ITSM_Maturity_Pipeline",
    description=(
        "Use this tool ONLY when the user wants to CREATE or CONDUCT a vendor-neutral "
        "ITSM / Service Management maturity assessment or discovery (evaluating service "
        "operations maturity, scoring 4 domains / 24 practices / 5 dimensions, suggesting "
        "modernization improvements, and generating a client-ready Word report, executive deck, "
        "and Excel maturity workbook). "
        "Do NOT confuse with Full_ITSM_Pipeline (which authors operational ITSM SOP/process docs)."
    ),
    sub_agents=[
        mute_agent_instance,
        itsm_maturity_analysis_agent,
        itsm_maturity_review_loop,
        itsm_maturity_doc_agent,
        unmute_agent_instance,
    ],
    before_agent_callback=reset_itsm_maturity_pipeline_state,
    after_agent_callback=release_pipeline_lock_after_run,
)
