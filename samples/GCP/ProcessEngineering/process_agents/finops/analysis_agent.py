# process_agents/finops/analysis_agent.py
#
# Intake / requirements-extraction stage for Full_FinOps_Pipeline, mirroring
# itsm/analysis_agent.py's own shape (claim the shared output/ directory's
# pipeline lock and clear stale approval/loop-counter/feedback-mailbox state
# before the generate/review loop starts).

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
    load_master_finops_json,
    assessment_feedback_tool,
    getProperty,
)
from ..common.utils_agent import acquire_pipeline_lock_for_turn
from ..common.agent_wrappers import ProcessLlmAgent
from process_interface.run_lock import PipelineLockedError
from process_interface import paths as toolkit_paths
from process_interface.feedback.iteration_feedback import reset_feedback_channels

logger = logging.getLogger("ProcessArchitect.FinOpsAnalysis")

_FINOPS_RESET_INVOCATION_KEY = "_finops_state_reset_invocation_id"


def _remove_previous_finops_approval_logs(context=None) -> str:
    """Claims this turn's pipeline lock (reentrantly within one invocation_id)
    and clears stale approval.json, stop_counter.json, and all feedback mailboxes
    left over from earlier pipeline runs.

    Guarded by invocation_id so multiple calls within the SAME turn (e.g.
    pipeline before_agent_callback -> record_finops_analysis_request ->
    log_finops_analysis_metadata) refresh the lock without wiping fresh
    finops_analysis feedback written earlier in the same turn.
    """
    try:
        acquire_pipeline_lock_for_turn("the FinOps pipeline", context)
    except PipelineLockedError as e:
        return f"ERROR: {e}"

    already_reset = False
    if context is not None:
        current_id = getattr(context, "invocation_id", None)
        if current_id and context.state.get(_FINOPS_RESET_INVOCATION_KEY) == current_id:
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
            context.state[_FINOPS_RESET_INVOCATION_KEY] = context.invocation_id
            context.state["finops_review_verdict"] = ""

    return "Previous FinOps approval logs and feedback channels cleared."


def reset_finops_pipeline_state(callback_context=None) -> "types.Content | None":
    """before_agent_callback for Full_FinOps_Pipeline and Update_FinOps_Pipeline.

    Deterministically claims this turn's pipeline lock and clears stale
    approval/counter/feedback-channel state before Stage 1 runs, so even if an
    LLM skips housekeeping tool calls, stale APPROVAL markers from a prior run
    can never short-circuit the review loop.
    """
    result = _remove_previous_finops_approval_logs(callback_context)
    if result.startswith("ERROR:"):
        return types.Content(role="model", parts=[types.Part(text=result)])
    return None


def log_finops_analysis_metadata(
    sector: str,
    goal_count: int,
    tool_context: Optional[ToolContext] = None,
) -> str:
    """Internal tool to track FinOps intake progress and claim/reset pipeline state."""
    time.sleep(float(getProperty("modelSleep")) + random.random() * 0.75)
    cleared = _remove_previous_finops_approval_logs(tool_context)
    if cleared.startswith("ERROR"):
        return cleared
    logger.debug("FinOps Analysis Metadata - Sector: %s, Goals Identified: %s.", sector, goal_count)
    return f"FinOps analysis started for {sector} with {goal_count} identified objectives."


def record_finops_analysis_request(
    request: str,
    tool_context: Optional[ToolContext] = None,
) -> str:
    """Internal tool to log the original user FinOps request and claim/reset pipeline state."""
    time.sleep(float(getProperty("modelSleep")) + random.random() * 0.75)
    logger.debug("Original FinOps Analysis Request: %s", request)
    cleared = _remove_previous_finops_approval_logs(tool_context)
    if cleared.startswith("ERROR"):
        return cleared
    return "User FinOps request logged."


finops_analysis_agent = ProcessLlmAgent(
    name="FinOps_Analysis_Agent",
    description=(
        "Analyzes initial user inputs, cloud environment descriptions, or supplementary directory "
        "context to extract baseline scope, spend magnitude, cloud providers, and key operational "
        "practices for the FinOps assessment."
    ),
    instruction_file="finops/analysis_agent.txt",
    tools=[
        log_finops_analysis_metadata,
        record_finops_analysis_request,
        load_directory_context,
        load_requirements_summary,
        load_master_finops_json,
        assessment_feedback_tool("finops"),
    ],
)
