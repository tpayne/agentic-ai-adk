"""The generate/review loop's stop decision.

ADK's `tool_context.actions.escalate` (which ends an ADK LoopAgent's
iteration immediately) has no neuro-san primitive equivalent, so each
backend needs its own thin adapter around this pure decision -- ADK's
sets `tool_context.actions.escalate`; neuro-san's returns a verdict dict
a front-man's own instructions are told to treat as authoritative. Both
adapters resolve their own config (hard-stop flag, max_iterations) into
plain arguments and call evaluate_loop_stop below; this module has no
opinion on where that config comes from.

Checked in this exact order -- approval BEFORE max-iterations -- because
a genuine approval on the final allowed iteration must report as
approved, not exhausted.
"""

import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, Literal

from process_toolkit import paths

logger = logging.getLogger("ProcessArchitect.LoopControl")

STOP_COUNTER_FILENAME = "stop_counter.json"
APPROVAL_FILENAME = "approval.json"

Verdict = Literal["STOP", "CONTINUE"]
Reason = Literal["HARD_STOP", "APPROVED", "MAX_ITERATIONS", "CONTINUE"]


@dataclass(frozen=True)
class LoopDecision:
    verdict: Verdict
    reason: Reason
    iteration: int
    max_iterations: int


def _plain_approvals(required: Any) -> Dict[str, str]:
    """{"x_review_status": "APPROVED"}, also when a model wrapped it, e.g. {"target": "x_review_status: APPROVED"}.

    Read literally, a wrapped condition never matches and an approved document goes through another revision."""
    out: Dict[str, str] = {}
    for key, value in (required or {}).items():
        if isinstance(value, dict):
            out.update(_plain_approvals(value))
            continue
        pair = re.fullmatch(r"\W*(\w+_status)\W+([A-Z][A-Z _]*[A-Z])\W*", value) if isinstance(value, str) and not str(key).endswith("_status") else None
        out.update({pair.group(1): pair.group(2)} if pair else {key: value})
    return out


def evaluate_loop_stop(
    *,
    loop_count: int,
    max_iterations: int,
    hard_stop: bool,
    approval_state: Dict[str, Any],
    required_approvals: Dict[str, str],
) -> LoopDecision:
    required_approvals = _plain_approvals(required_approvals)
    decision = _evaluate_loop_stop(
        loop_count=loop_count, max_iterations=max_iterations, hard_stop=hard_stop,
        approval_state=approval_state, required_approvals=required_approvals,
    )
    # INFO, not DEBUG: this is the single decision governing whether the
    # pipeline revises again or finalizes -- exactly the kind of thing that
    # otherwise only surfaces as "why did it stop/keep going" guesswork.
    logger.info(
        "Loop decision: %s/%s at iteration %d/%d (approval_state=%s, required=%s).",
        decision.verdict, decision.reason, decision.iteration, decision.max_iterations,
        approval_state, required_approvals,
    )
    return decision


def _evaluate_loop_stop(
    *,
    loop_count: int,
    max_iterations: int,
    hard_stop: bool,
    approval_state: Dict[str, Any],
    required_approvals: Dict[str, str],
) -> LoopDecision:
    if hard_stop:
        return LoopDecision("STOP", "HARD_STOP", loop_count, max_iterations)

    status = str(approval_state.get("status", "")).strip().upper()
    if status == "JSON APPROVED":
        return LoopDecision("STOP", "APPROVED", loop_count, max_iterations)
    if any(approval_state.get(k) == "JSON APPROVED" for k in required_approvals):
        return LoopDecision("STOP", "APPROVED", loop_count, max_iterations)
    if required_approvals and all(approval_state.get(k) == v for k, v in required_approvals.items()):
        return LoopDecision("STOP", "APPROVED", loop_count, max_iterations)

    if loop_count >= max_iterations:
        return LoopDecision("STOP", "MAX_ITERATIONS", loop_count, max_iterations)

    return LoopDecision("CONTINUE", "CONTINUE", loop_count, max_iterations)


def unsaved_review(required: Any) -> str:
    """The reviewer's mailbox when it holds no verdict although a review should just have run, else "".

    A reviewer that only answered "REVISION REQUIRED" left the author nothing to fix, and the client no open items."""
    from process_toolkit.feedback.iteration_feedback import KNOWN_CHANNELS, load_iteration_feedback

    for key in _plain_approvals(required):
        channel = str(key).removesuffix("_status")
        if channel.endswith("_review") and channel in KNOWN_CHANNELS:
            if load_iteration_feedback(reset_data=False, channel=channel).get("status") in (None, "", "NONE"):
                return channel
    return ""


def ask_for_review_once(count: int) -> bool:
    """Whether to ask for the missing review now; each pass asks once. A pass that is asked again does not count."""
    return _ask_once("review_asked", count)


_ASSESSMENTS = ("finops", "itsm_maturity", "c2m2", "nist_csf")


def ask_for_assessment_once(required: Any, count: int) -> str:
    """The assessment that the author still has to save, once per pass, else "".

    CONFIRMED AS A REAL PRODUCTION BUG: the author saved nothing, so both reviews read an empty assessment, and the second pass had
    nothing to write from because the first had already read the intake facts. They are put back in its mailbox."""
    from process_toolkit.cyber_maturity.source_facts import _kept, _organization
    from process_toolkit.feedback.iteration_feedback import load_iteration_feedback, save_iteration_feedback

    kept = _kept() or {}
    name, facts, theirs = kept.get("schema_type"), kept.get("facts"), str(kept.get("organization") or "")
    if name not in _ASSESSMENTS or not facts or not theirs or f"{name}_review_status" not in _plain_approvals(required):
        return ""
    try:
        with open(paths.output_path(f"{name}_data.json"), "r", encoding="utf-8") as f:
            ours = _organization(json.load(f))
    except (OSError, ValueError):
        ours = ""
    if (ours and (f" {ours} " in f" {theirs} " or f" {theirs} " in f" {ours} ")) or not _ask_once("author_asked", count):
        return ""
    if isinstance(facts, dict) and not any(k in facts for k in ("organization_name", "organization", "company", "client", "document_metadata")):
        facts = {"organization_name": theirs, **facts}
    save_iteration_feedback({"issues": [{"metadata": {"extracted_requirements": facts}}]}, channel=f"{name}_analysis")
    load_iteration_feedback(channel=f"{name}_review")  # drained: that review read an empty assessment
    approvals = load_approval_state()
    if approvals.pop(f"{name}_review_status", None) is not None:
        with open(paths.output_path(APPROVAL_FILENAME), "w", encoding="utf-8") as f:
            json.dump(approvals, f)
    logger.warning("The author saved no %s assessment; the intake facts are back in its mailbox and it is asked once more", name)
    return str(name)


def _ask_once(flag: str, count: int) -> bool:
    path = paths.output_path(STOP_COUNTER_FILENAME)
    asked: Dict[str, Any] = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        asked = loaded if isinstance(loaded, dict) else {}
    except (OSError, ValueError):
        pass
    if asked.get(flag):
        return False
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({**asked, "count": count, flag: True}, f)
    except OSError:
        return False
    return True


def load_counter() -> int:
    path = paths.output_path(STOP_COUNTER_FILENAME)
    if not os.path.exists(path):
        return 0
    try:
        with open(path, "r", encoding="utf-8") as f:
            return int(json.load(f).get("count", 0))
    except Exception:
        logger.warning("Could not read %s -- treating loop_count as 0.", path, exc_info=True)
        return 0


def save_counter(count: int) -> None:
    try:
        with open(paths.output_path(STOP_COUNTER_FILENAME), "w", encoding="utf-8") as f:
            json.dump({"count": count}, f)
    except Exception:
        logger.warning("Could not persist loop counter (count=%d) -- next call will re-read a stale value.", count, exc_info=True)


def reset_counter() -> None:
    """Call once before a fresh generate/review loop starts, so a stale
    counter from an earlier run doesn't short-circuit a new one."""
    path = paths.output_path(STOP_COUNTER_FILENAME)
    try:
        if os.path.exists(path):
            os.remove(path)
            logger.debug("Reset loop counter at %s.", path)
    except Exception:
        logger.warning("Could not remove stale loop counter at %s.", path, exc_info=True)


def load_approval_state() -> Dict[str, Any]:
    path = paths.output_path(APPROVAL_FILENAME)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        logger.warning("Could not read %s -- treating approval_state as empty.", path, exc_info=True)
        return {}
