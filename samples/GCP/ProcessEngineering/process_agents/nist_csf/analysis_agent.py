# process_agents/nist_csf/analysis_agent.py

import os
import time
import logging
import random
from typing import Optional

from google.adk.tools.tool_context import ToolContext
from google.genai import types

from ..common.utils import (
    import_nist_csf_spreadsheet,
    load_directory_context,
    load_requirements_summary,
    load_master_nist_csf_json,
    assessment_feedback_tool,
    getProperty,
)
from ..common.utils_agent import acquire_pipeline_lock_for_turn
from ..common.agent_wrappers import ProcessLlmAgent
from process_interface.run_lock import PipelineLockedError
from process_interface import paths as toolkit_paths
from process_interface.feedback.iteration_feedback import reset_feedback_channels

logger = logging.getLogger("ProcessArchitect.NistCsfAnalysis")

_NIST_CSF_RESET_INVOCATION_KEY = "_nist_csf_state_reset_invocation_id"


def _remove_previous_nist_csf_approval_logs(context=None) -> str:
    try:
        acquire_pipeline_lock_for_turn("the NIST CSF 2.0 Cybersecurity Maturity pipeline", context)
    except PipelineLockedError as e:
        return f"ERROR: {e}"

    already_reset = False
    if context is not None:
        current_id = getattr(context, "invocation_id", None)
        if current_id and context.state.get(_NIST_CSF_RESET_INVOCATION_KEY) == current_id:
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
            context.state[_NIST_CSF_RESET_INVOCATION_KEY] = context.invocation_id
            context.state["nist_csf_review_verdict"] = ""

    return "Previous NIST CSF 2.0 approval logs and feedback channels cleared."


def reset_nist_csf_pipeline_state(callback_context=None) -> "types.Content | None":
    result = _remove_previous_nist_csf_approval_logs(callback_context)
    if result.startswith("ERROR:"):
        return types.Content(role="model", parts=[types.Part(text=result)])
    return None


def log_nist_csf_analysis_metadata(
    sector: str,
    goal_count: int,
    tool_context: Optional[ToolContext] = None,
) -> str:
    time.sleep(float(getProperty("modelSleep")) + random.random() * 0.75)
    cleared = _remove_previous_nist_csf_approval_logs(tool_context)
    if cleared.startswith("ERROR"):
        return cleared
    logger.debug("NIST CSF Analysis Metadata - Sector: %s, Goals: %s.", sector, goal_count)
    return f"NIST CSF 2.0 analysis started for {sector} with {goal_count} identified objectives."


def record_nist_csf_analysis_request(
    request: str,
    tool_context: Optional[ToolContext] = None,
) -> str:
    time.sleep(float(getProperty("modelSleep")) + random.random() * 0.75)
    cleared = _remove_previous_nist_csf_approval_logs(tool_context)
    if cleared.startswith("ERROR"):
        return cleared
    return "User NIST CSF 2.0 request logged."


nist_csf_analysis_agent = ProcessLlmAgent(
    name="NIST_CSF_Analysis_Agent",
    description=(
        "Analyzes user inputs, security architecture briefs, or supplementary directory context "
        "to extract baseline scope, security platforms, KPIs, and CSF 2.0 evidence."
    ),
    instruction_file="nist_csf/analysis_agent.txt",
    tools=[
        log_nist_csf_analysis_metadata,
        record_nist_csf_analysis_request,
        import_nist_csf_spreadsheet,
        load_directory_context,
        load_requirements_summary,
        load_master_nist_csf_json,
        assessment_feedback_tool("nist_csf"),
    ],
)
