"""Switchable -- every function here reads or writes a review-feedback
mailbox or approval-state file in the session's own output directory, so
all five follow PROCESS_TOOLKIT_MODE. Approval state is kept on the same
side as document generation deliberately (see the plan's "feedback =
switchable" reasoning): if docgen is remoted but approval state stayed
local, a reviewer's sign-off could get out of sync with which side
actually holds the document it's signing off on.

In MCP mode each save, drain and reset is repeated on the local copy: the loop's stop decision always runs locally, and it reads these
files. Without the copy it never saw an approval, and it replaced a saved review with an empty one.
"""

import logging

from typing import Any, Dict, Optional, Sequence

from process_toolkit.feedback import iteration_feedback as _toolkit
from process_toolkit.feedback.iteration_feedback import assessment_channel

from process_interface import config, paths, _transport

logger = logging.getLogger("ProcessArchitect.IterationFeedback")

# The server takes issues out of these reviews that the assessment it holds proves wrong.
_SETTLED_ON_SERVER = ("finops_review", "itsm_maturity_review")

__all__ = [
    "assessment_channel",
    "load_iteration_feedback",
    "save_iteration_feedback",
    "reset_approval_state",
    "reset_feedback_channels",
    "format_review_status_summary",
]


def load_iteration_feedback(reset_data: bool = True, channel: str = "") -> Dict[str, Any]:
    if config.is_mcp_mode():
        feedback = _load_from_server(reset_data, channel)
        if reset_data:
            _toolkit.load_iteration_feedback(channel=channel)
        return feedback
    return _toolkit.load_iteration_feedback(reset_data=reset_data, channel=channel)


def _load_from_server(reset_data: bool, channel: str) -> Dict[str, Any]:
    return _transport.call(
        "load_feedback",
        {"reset_data": reset_data, "channel": channel, "session_id": paths.current_session_id()},
    )


def save_iteration_feedback(feedback_data: Any, channel: str = "") -> str:
    if config.is_mcp_mode():
        result = _transport.call(
            "save_feedback",
            {"feedback_data": feedback_data, "channel": channel, "session_id": paths.current_session_id()},
        )
        message = result["message"]
        if message.startswith("SUCCESS"):
            if channel in _SETTLED_ON_SERVER:
                saved = _load_from_server(False, channel)
                if saved.get("status"):
                    feedback_data = {"status": saved["status"], "issues": saved.get("data") or []}
            local = _toolkit.save_iteration_feedback(feedback_data, channel=channel)
            if not local.startswith("SUCCESS"):
                logger.warning("The local copy of channel %r was not saved: %s", channel, local)
        return message
    return _toolkit.save_iteration_feedback(feedback_data, channel=channel)


def reset_approval_state() -> None:
    if config.is_mcp_mode():
        _transport.call("reset_approval_state", {"session_id": paths.current_session_id()})
    _toolkit.reset_approval_state()


def reset_feedback_channels() -> None:
    if config.is_mcp_mode():
        _transport.call("reset_feedback_channels", {"session_id": paths.current_session_id()})
    _toolkit.reset_feedback_channels()


def format_review_status_summary(channels: Optional[Sequence[str]] = None) -> str:
    if config.is_mcp_mode():
        args: Dict[str, Any] = {"session_id": paths.current_session_id()}
        if channels is not None:
            args["channels"] = list(channels)
        return _transport.call("review_status_summary", args)
    if channels is None:
        return _toolkit.format_review_status_summary()
    return _toolkit.format_review_status_summary(channels)
