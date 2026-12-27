"""The generate/review loop's stop decision -- the one piece of the ADK
original that WAS framework-specific (tool_context.actions.escalate, which
ends an ADK LoopAgent's iteration immediately) and has no neuro-san
primitive equivalent. The pure decision logic lives in
process_toolkit.loop_control (shared with the ADK port); this is just the
neuro-san CodedTool adapter around it.

A front-man agent's instructions should say, verbatim in spirit: "call
Generator, then call Reviewer, then call loop_control with the required
approval key(s) for this pipeline and max_iterations; if verdict is
CONTINUE, call Generator again with the reviewer's feedback attached; if
verdict is STOP, do not call Generator or Reviewer again this turn."
"""

import asyncio
import logging
import os
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.loop_control import (
    ask_for_assessment_once,
    ask_for_review_once,
    unsaved_review,
    evaluate_loop_stop,
    load_counter,
    save_counter,
    reset_counter as reset_iteration_counter,
    load_approval_state,
)

logger = logging.getLogger("ProcessArchitect.LoopControl")


class LoopControlCodedTool(CodedTool):
    """Decides whether a pipeline's generate/review loop should continue or
    stop. Hard-stops via LOOP_HARD_STOP=true env var; otherwise stops on
    either full approval or hitting max_iterations, else says continue."""

    default_required: Dict[str, str] = {}

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        required: Dict[str, str] = args.get("required") or dict(self.default_required)
        max_iterations = int(args.get("max_iterations") or 2)  # models may send null

        loop_count = load_counter() + 1

        hard_stop = os.getenv("LOOP_HARD_STOP", "").strip().lower() in ("1", "true", "yes", "on")
        if not hard_stop and ask_for_assessment_once(required, loop_count - 1):
            return {
                "verdict": "ASSESSMENT_NOT_SAVED",
                "next_step": (
                    "The author agent saved no assessment, so there was nothing to review. Its facts are in its mailbox again. Call the author agent "
                    "again now and tell it to save the assessment before it replies. Then call the reviewer agent, then loop_control with the same arguments."
                ),
            }

        approval_state = load_approval_state()
        decision = evaluate_loop_stop(
            loop_count=loop_count,
            max_iterations=max_iterations,
            hard_stop=hard_stop,
            approval_state=approval_state,
            required_approvals=required,
        )

        logger.info(
            "LoopControl: iteration=%d/%d verdict=%s (required=%s, approval_state=%s, reason=%s)",
            loop_count, max_iterations, decision.verdict, required, approval_state, decision.reason,
        )

        channel = "" if decision.reason in ("APPROVED", "HARD_STOP") else unsaved_review(required)
        if channel and ask_for_review_once(loop_count - 1):
            logger.warning("LoopControl: no review was saved to channel=%s; asking for it once more", channel)
            return {
                "verdict": "REVIEW_NOT_SAVED",
                "next_step": (
                    f"The reviewer saved nothing to channel '{channel}'. Call the reviewer agent again now, not the author, and tell it to call "
                    "save_iteration_feedback before it replies. Then call loop_control again with the same arguments."
                ),
            }

        save_counter(loop_count)
        if decision.verdict == "STOP":
            reset_iteration_counter()
            return {"verdict": "STOP", "reason": decision.reason}

        return {"verdict": "CONTINUE", "iteration": decision.iteration, "max_iterations": decision.max_iterations}

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
