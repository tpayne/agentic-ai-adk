# process_agents/nist_csf/create_nist_csf_agent.py

import logging
from google.adk.agents import LoopAgent, SequentialAgent

from ..common.utils import getProperty
from .analysis_agent import nist_csf_analysis_agent, reset_nist_csf_pipeline_state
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
from ..common.agent_wrappers import ProcessAgent, ProcessLlmAgent

logger = logging.getLogger("ProcessArchitect.CreateNistCsfPipeline")

SAFE_LOOP_ITERS = int(getProperty("loopIterations", default=2))

mute_agent_instance = ProcessAgent(
    name=mute_agent.name + "_NistCsf",
    model=mute_agent.model,
    description=mute_agent.description,
    instruction=mute_agent.instruction,
    tools=mute_agent.tools,
)

unmute_agent_instance = ProcessAgent(
    name=unmute_agent.name + "_NistCsf",
    model=unmute_agent.model,
    description=unmute_agent.description,
    instruction=unmute_agent.instruction,
    tools=unmute_agent.tools,
)

stop_controller_agent_instance = ProcessAgent(
    name=stop_controller_agent.name + "_NistCsf",
    model=stop_controller_agent.model,
    description=stop_controller_agent.description,
    instruction=stop_controller_agent.instruction,
    tools=[status_logger, nist_csf_stop_if_ready],
    output_key=stop_controller_agent.output_key,
    before_model_callback=stop_controller_agent.before_model_callback,
    after_model_callback=stop_controller_agent.after_model_callback,
)

nist_csf_reviewer_loop_instance = ProcessLlmAgent(
    name=nist_csf_loop_reviewer_agent.name + "_Loop_Inst",
    model=nist_csf_loop_reviewer_agent.model,
    description=nist_csf_loop_reviewer_agent.description,
    instruction=nist_csf_loop_reviewer_agent.instruction,
    tools=nist_csf_loop_reviewer_agent.tools,
    generate_content_config=nist_csf_loop_reviewer_agent.generate_content_config,
    output_key=nist_csf_loop_reviewer_agent.output_key,
    before_model_callback=nist_csf_loop_reviewer_agent.before_model_callback,
    after_model_callback=nist_csf_loop_reviewer_agent.after_model_callback,
)

nist_csf_review_loop = LoopAgent(
    name="NIST_CSF_Review_Loop",
    sub_agents=[
        nist_csf_agent,
        nist_csf_reviewer_loop_instance,
        stop_controller_agent_instance,
    ],
    # The stop controller ends the loop at SAFE_LOOP_ITERS. The spare pass is for an author that saved nothing and is asked once more.
    max_iterations=SAFE_LOOP_ITERS + 1,
)

nist_csf_doc_agent = build_doc_creation_agent("NIST_CSF_Doc_Creation", schema_type="nist_csf")

full_nist_csf_pipeline = SequentialAgent(
    name="Full_NIST_CSF_Pipeline",
    description=(
        "Use this tool ONLY when the user wants to CREATE or CONDUCT a NIST CSF 2.0 cybersecurity "
        "maturity assessment (scoring 6 CSF 2.0 functions / 22 official categories on Implementation "
        "Tiers 1-4, 5 orthogonal dimensions, separated security KPIs, and generating a client-ready "
        "Word report, executive deck, and Excel workbook)."
    ),
    sub_agents=[
        mute_agent_instance,
        nist_csf_analysis_agent,
        nist_csf_review_loop,
        nist_csf_doc_agent,
        unmute_agent_instance,
    ],
    before_agent_callback=reset_nist_csf_pipeline_state,
    after_agent_callback=release_pipeline_lock_after_run,
)
