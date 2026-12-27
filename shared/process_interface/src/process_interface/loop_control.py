"""Always local -- the stop decision NEVER runs on the MCP server, by explicit user
decision: the generate/review loop's iteration counter and approval-state
files live alongside this process's own pipeline lock, not as an
independent remote concern. In MCP mode process_interface.feedback keeps the
local copy of each review and approval that is read here.
"""

from typing import Any

from process_toolkit import loop_control as _toolkit
from process_toolkit.feedback.iteration_feedback import load_iteration_feedback as _load_local
from process_toolkit.loop_control import (
    APPROVAL_FILENAME,
    STOP_COUNTER_FILENAME,
    ask_for_review_once,
    evaluate_loop_stop,
    load_approval_state,
    load_counter,
    reset_counter,
    save_counter,
    unsaved_review,
)

from process_interface import config
from process_interface.feedback import iteration_feedback

__all__ = [
    "APPROVAL_FILENAME",
    "STOP_COUNTER_FILENAME",
    "ask_for_assessment_once",
    "ask_for_review_once",
    "evaluate_loop_stop",
    "load_approval_state",
    "load_counter",
    "reset_counter",
    "save_counter",
    "unsaved_review",
]


def ask_for_assessment_once(required: Any, count: int) -> str:
    """See process_toolkit.loop_control. The intake facts also go back in the mailbox that the author reads in MCP mode."""
    name = _toolkit.ask_for_assessment_once(required, count)
    if name and config.is_mcp_mode():
        facts = _load_local(reset_data=False, channel=f"{name}_analysis")
        iteration_feedback.reset_approval_state()
        iteration_feedback.save_iteration_feedback({"issues": facts.get("data") or []}, channel=f"{name}_analysis")
        iteration_feedback.load_iteration_feedback(channel=f"{name}_review")
    return name
