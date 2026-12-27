# process_agents/itsm_maturity/analysis_agent.py
#
# Intake / requirements-extraction stage for Full_ITSM_Maturity_Pipeline,
# mirroring finops/analysis_agent.py (claims pipeline lock, clears stale
# approval/counter/feedback-mailbox state before the generate/review loop starts).

import os
import time
import logging
import random
from typing import Optional

from google.adk.tools.tool_context import ToolContext
from google.genai import types

from ..common.utils import (
    load_directory_context,
    load_requirements_summary,
    load_master_itsm_maturity_json,
    assessment_feedback_tool,
    getProperty,
)
from ..common.utils_agent import acquire_pipeline_lock_for_turn
from ..common.agent_wrappers import ProcessLlmAgent
from process_interface.run_lock import PipelineLockedError
from process_interface import paths as toolkit_paths
from process_interface.feedback.iteration_feedback import reset_feedback_channels

logger = logging.getLogger("ProcessArchitect.ItsmMaturityAnalysis")

_ITSM_MATURITY_RESET_INVOCATION_KEY = "_itsm_maturity_state_reset_invocation_id"


def _remove_previous_itsm_maturity_approval_logs(context=None) -> str:
    """Claims this turn's pipeline lock (reentrantly within one invocation_id)
    and clears stale approval.json, stop_counter.json, and feedback mailboxes."""
    try:
        acquire_pipeline_lock_for_turn("the ITSM Maturity pipeline", context)
    except PipelineLockedError as e:
        return f"ERROR: {e}"

    already_reset = False
    if context is not None:
        current_id = getattr(context, "invocation_id", None)
        if current_id and context.state.get(_ITSM_MATURITY_RESET_INVOCATION_KEY) == current_id:
            already_reset = True

    if not already_reset:
        for filename in ("approval.json", "stop_counter.json"):
            path = toolkit_paths.output_path(filename)
            try:
                if os.path.exists(path):
                    os.remove(path)
            except Exception:
                pass
        reset_feedback_channels()
        if context is not None and getattr(context, "invocation_id", None):
            context.state[_ITSM_MATURITY_RESET_INVOCATION_KEY] = context.invocation_id
            context.state["itsm_maturity_review_verdict"] = ""

    return "Previous ITSM maturity approval logs and feedback channels cleared."


def reset_itsm_maturity_pipeline_state(callback_context=None) -> "types.Content | None":
    """before_agent_callback for Full_ITSM_Maturity_Pipeline and Update_ITSM_Maturity_Pipeline."""
    result = _remove_previous_itsm_maturity_approval_logs(callback_context)
    if result.startswith("ERROR:"):
        return types.Content(role="model", parts=[types.Part(text=result)])
    return None


def log_itsm_maturity_analysis_metadata(
    sector: str,
    goal_count: int,
    tool_context: Optional[ToolContext] = None,
) -> str:
    """Internal tool to track ITSM maturity intake progress and claim/reset pipeline state."""
    time.sleep(float(getProperty("modelSleep")) + random.random() * 0.75)
    cleared = _remove_previous_itsm_maturity_approval_logs(tool_context)
    if cleared.startswith("ERROR"):
        return cleared
    logger.debug("ITSM Maturity Analysis Metadata - Sector: %s, Goals Identified: %s.", sector, goal_count)
    return f"ITSM maturity analysis started for {sector} with {goal_count} identified objectives."


def record_itsm_maturity_analysis_request(
    request: str,
    tool_context: Optional[ToolContext] = None,
) -> str:
    """Internal tool to log the original user ITSM maturity request and claim/reset pipeline state."""
    time.sleep(float(getProperty("modelSleep")) + random.random() * 0.75)
    logger.debug("Original ITSM Maturity Analysis Request: %s", request)
    cleared = _remove_previous_itsm_maturity_approval_logs(tool_context)
    if cleared.startswith("ERROR"):
        return cleared
    return "User ITSM maturity request logged."


itsm_maturity_analysis_agent = ProcessLlmAgent(
    name="ITSM_Maturity_Analysis_Agent",
    description=(
        "Analyzes initial user inputs, service desk descriptions, or supplementary directory "
        "context to extract baseline scope, ITSM platforms, ticket volumes, and operational "
        "practices for the vendor-neutral ITSM maturity assessment."
    ),
    instruction_file="itsm_maturity/analysis_agent.txt",
    tools=[
        log_itsm_maturity_analysis_metadata,
        record_itsm_maturity_analysis_request,
        load_directory_context,
        load_requirements_summary,
        load_master_itsm_maturity_json,
        assessment_feedback_tool("itsm_maturity"),
    ],
)
