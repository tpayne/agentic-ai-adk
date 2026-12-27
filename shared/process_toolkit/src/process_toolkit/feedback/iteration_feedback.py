"""The generate/review loop's feedback mailbox + cumulative approval state.

Ported from the ADK sample's save_iteration_feedback/load_iteration_feedback
(utils.py) and the approval-state file shape _build_stop_if_ready reads
(utils_agent.py). Nothing here is ADK-specific -- it was always just plain
file I/O; only the orchestration that decides WHEN to call these (a
front-man's own instructions here, vs. ADK's LoopAgent there) differs. See
loop_control.py for the piece that WAS ADK-specific (tool_context.actions.
escalate) and its replacement.
"""

import json
import logging
import os
import re
from typing import Any, Dict, List, Sequence

from process_toolkit.paths import output_path

logger = logging.getLogger("ProcessArchitect.IterationFeedback")

FEEDBACK_FILENAME = "iteration_feedback.json"
APPROVAL_FILENAME = "approval.json"

# marker substring (scanned case-sensitively, matching the ADK original) ->
# (approval.json key, value) it sets when found anywhere in a saved
# feedback payload.
APPROVAL_MARKERS = {
    "COMPLIANCE APPROVED": ("compliance_status", "APPROVED"),
    "SIMULATION_ALL_APPROVED": ("simulation_status", "APPROVED"),
    "GROUNDING APPROVED": ("grounding_status", "APPROVED"),
    "CLOUDARCH APPROVED": ("cloudarch_status", "APPROVED"),
    "JSON APPROVED": ("status", "JSON APPROVED"),
    "IAC APPROVED": ("iac_status", "APPROVED"),
    # EA_Governance_Agent's approval marker (plus legacy TOGAF alias)
    "EA_GOVERNANCE_APPROVED": ("ea_governance_status", "APPROVED"),
    "TOGAF_COMPLIANCE_APPROVED": ("ea_governance_status", "APPROVED"),
    # Same reasoning as TOGAF_COMPLIANCE_APPROVED above, for ITSM_Pipeline's
    # own stop-controller gate (required={"itsm_compliance_status": "APPROVED"}).
    "ITSM_COMPLIANCE_APPROVED": ("itsm_compliance_status", "APPROVED"),
    # ITSM_Simulation_Agent's own approval marker -- ITSM_Pipeline's stop
    # gate only checks itsm_compliance_status (simulation findings are
    # informational input to Compliance's own review, not an independent
    # gate -- same shape as cloudarch/design), but this still needs
    # registering so save_iteration_feedback recognizes the marker at all
    # (an unregistered marker is silently never detected as approval).
    "ITSM_SIMULATION_ALL_APPROVED": ("itsm_simulation_status", "APPROVED"),
    # Requirements_Reviewer_Agent's approval marker for the requirements pipeline review loop.
    "REQUIREMENTS_REVIEW_APPROVED": ("requirements_review_status", "APPROVED"),
    # Portfolio_Backlog_Reviewer_Agent's approval marker for the portfolio backlog pipeline review loop.
    "PORTFOLIO_BACKLOG_REVIEW_APPROVED": ("portfolio_backlog_review_status", "APPROVED"),
    # Project_Plan_Reviewer_Agent's approval marker for the project plan export/pipeline review loop.
    "PROJECT_PLAN_REVIEW_APPROVED": ("project_plan_review_status", "APPROVED"),
    # FinOps_Reviewer_Agent's approval marker for the FinOps assessment pipeline review loop.
    "FINOPS_REVIEW_APPROVED": ("finops_review_status", "APPROVED"),
    # ITSM_Maturity_Reviewer_Agent's approval marker for the ITSM Maturity assessment pipeline review loop.
    "ITSM_MATURITY_REVIEW_APPROVED": ("itsm_maturity_review_status", "APPROVED"),
    # C2M2_Reviewer_Agent's approval marker for the C2M2 assessment pipeline review loop.
    "C2M2_REVIEW_APPROVED": ("c2m2_review_status", "APPROVED"),
    # NIST_CSF_Reviewer_Agent's approval marker for the NIST CSF 2.0 assessment pipeline review loop.
    "NIST_CSF_REVIEW_APPROVED": ("nist_csf_review_status", "APPROVED"),
}

APPROVED_STATUSES = {
    "JSON APPROVED",
    "COMPLIANCE APPROVED",
    "SIMULATION_ALL_APPROVED",
    "GROUNDING APPROVED",
    "CLOUDARCH APPROVED",
    "IAC APPROVED",
    "EA_GOVERNANCE_APPROVED",
    "TOGAF_COMPLIANCE_APPROVED",
    "ITSM_COMPLIANCE_APPROVED",
    "ITSM_SIMULATION_ALL_APPROVED",
    "REQUIREMENTS_REVIEW_APPROVED",
    "PORTFOLIO_BACKLOG_REVIEW_APPROVED",
    "PROJECT_PLAN_REVIEW_APPROVED",
    "FINOPS_REVIEW_APPROVED",
    "ITSM_MATURITY_REVIEW_APPROVED",
    "C2M2_REVIEW_APPROVED",
    "NIST_CSF_REVIEW_APPROVED",
}

# Every channel any network's instructions actually save/load (see the
# "channel=" HOCON references in registries/*.hocon) -- "" is the
# unchanneled default cloudarch uses. A loop that stops at MAX_ITERATIONS
# right after a reviewer writes fresh feedback (but before the generator's
# next call would have drained it -- the generator is never called again
# once the loop decides to stop) leaves that channel's mailbox undrained.
# reset_approval_state() alone doesn't clear these, so a later, UNRELATED
# request against the same network can load and apply that stale feedback
# the moment its own Design_Agent reads the same channel.
KNOWN_CHANNELS = (
    "",
    "analysis",
    "update",
    "compliance",
    "simulation",
    "iac",
    "ea_governance",
    "togaf_compliance",
    "itsm_analysis",
    "itsm_compliance",
    "itsm_simulation",
    "finops_analysis",
    "finops_review",
    "finops_review_status",
    "itsm_maturity_analysis",
    "itsm_maturity_review",
    "itsm_maturity_review_status",
    "c2m2_analysis",
    "c2m2_review",
    "c2m2_review_status",
    "nist_csf_analysis",
    "nist_csf_review",
    "nist_csf_review_status",
    "requirements_reviewer",
    "portfolio_backlog_reviewer",
    "project_plan_reviewer",
)


def _feedback_filename(channel: str = "") -> str:
    # Channel support: CloudArch has exactly one reviewer, so the single
    # shared mailbox never collides. A pipeline with MULTIPLE reviewers in
    # the same pass (e.g. process's Compliance_Agent + Simulation_Agent)
    # would otherwise have the second reviewer's save overwrite the
    # first's before the generator ever reads it -- the ADK original
    # avoided this by draining each reviewer's feedback immediately via a
    # dedicated refinement-clone agent before the next reviewer ran.
    # Separate channels let one generator read every reviewer's feedback
    # together instead, without needing that per-reviewer clone structure.
    return f"iteration_feedback_{channel}.json" if channel else FEEDBACK_FILENAME


def load_iteration_feedback(reset_data: bool = True, channel: str = "") -> Dict[str, Any]:
    """Reads the mailbox a reviewer step last wrote, then drains it (unless
    reset_data=False) so a later, unrelated read never sees stale content."""
    path = output_path(_feedback_filename(channel))
    if not os.path.exists(path):
        logger.debug("No feedback mailbox at %s (channel=%r) -- nothing to load.", path, channel)
        return {}

    try:
        with open(path, "r", encoding="utf-8") as f:
            feedback = json.load(f)
    except Exception:
        logger.warning("Could not read feedback mailbox %s (channel=%r).", path, channel, exc_info=True)
        return {"status": "No feedback found", "data": []}

    logger.debug(
        "Loaded feedback from channel=%r: status=%r, reset_data=%s.",
        channel, feedback.get("status") if isinstance(feedback, dict) else None, reset_data,
    )

    if reset_data and isinstance(feedback, dict):
        try:
            drained = dict(feedback)
            drained["data"] = []
            # "NONE" is an explicit sentinel distinct from "nothing new since
            # the mailbox was last drained" vs. a genuine (if terse) real
            # review outcome -- see the ADK original's save for why this
            # matters to a later reader.
            drained["status"] = "NONE"
            with open(path, "w", encoding="utf-8") as f:
                json.dump(drained, f, indent=2)
        except Exception:
            logger.warning("Could not drain feedback mailbox %s (channel=%r).", path, channel, exc_info=True)

    return feedback


def assessment_channel(pipeline: str, feedback: Any, channel: str = "") -> str:
    """The mailbox for an assessment pipeline's message. Agents have left it out, which put the client's facts or a review where nobody reads."""
    return channel or f"{pipeline}_{'analysis' if 'extracted_requirements' in str(feedback or '') else 'review'}"


def save_iteration_feedback(feedback_data: Any, channel: str = "") -> str:
    """Normalizes a reviewer's payload, updates the cumulative approval
    state for any approval marker found in it, and writes the mailbox."""
    path = output_path(_feedback_filename(channel))

    processed_data = feedback_data
    if isinstance(feedback_data, str):
        try:
            processed_data = json.loads(feedback_data.replace("'", '"'))
        except Exception:
            processed_data = feedback_data

    if channel in ("c2m2_analysis", "nist_csf_analysis"):
        from process_toolkit.cyber_maturity.source_facts import remember_source_facts
        if channel == "c2m2_analysis":
            from process_toolkit.c2m2.taxonomy import C2M2_SPEC as cyber_spec
        else:
            from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC as cyber_spec
        try:
            remember_source_facts(cyber_spec, processed_data)
        except Exception:
            logger.warning("Could not keep the intake facts (channel=%r).", channel, exc_info=True)

    if channel in ("itsm_maturity_analysis", "finops_analysis"):
        from process_toolkit.assessment.intake_facts import remember_intake_facts
        from process_toolkit.schema.finops_json import load_master_finops_json
        from process_toolkit.schema.itsm_maturity_json import load_master_itsm_maturity_json
        try:
            saved = load_master_finops_json() if channel == "finops_analysis" else load_master_itsm_maturity_json()
            remember_intake_facts(channel.removesuffix("_analysis"), processed_data, saved)
        except Exception:
            logger.warning("Could not keep the intake facts (channel=%r).", channel, exc_info=True)

    if channel in ("itsm_maturity_review", "finops_review"):
        from process_toolkit.assessment.intake_facts import settle_review
        try:
            if channel == "finops_review":
                from process_toolkit.finops.source_facts import FINOPS as framework
                from process_toolkit.schema.finops_json import load_master_finops_json as load_saved
            else:
                from process_toolkit.itsm_maturity.source_facts import ITSM as framework
                from process_toolkit.schema.itsm_maturity_json import load_master_itsm_maturity_json as load_saved
            processed_data = settle_review(framework, processed_data, f"{channel.upper()}_APPROVED", load_saved())
        except Exception:
            logger.warning("Could not check the review against the saved assessment (channel=%r).", channel, exc_info=True)

    inner_status = processed_data.get("status") if isinstance(processed_data, dict) else None

    feedback_str = json.dumps(processed_data) if not isinstance(processed_data, str) else processed_data
    matched = [key for key in APPROVAL_MARKERS if key in feedback_str]

    if matched:
        approval_path = output_path(APPROVAL_FILENAME)
        approval_state = {}
        if os.path.exists(approval_path):
            try:
                with open(approval_path, "r", encoding="utf-8") as f:
                    approval_state = json.load(f)
            except Exception:
                logger.warning("Could not read existing approval state at %s -- starting fresh.", approval_path, exc_info=True)
                approval_state = {}
        for marker in matched:
            key, value = APPROVAL_MARKERS[marker]
            approval_state[key] = value
        with open(approval_path, "w", encoding="utf-8") as f:
            json.dump(approval_state, f, indent=2)
        # INFO, not DEBUG: an approval marker is a key pipeline event (a
        # reviewer signed off) worth seeing without raising LOGLEVEL.
        logger.info("Channel=%r matched approval marker(s) %s -> approval_state now %s.", channel, matched, approval_state)

    # A reviewer may put its approval next to its notes instead of in "status". The loop stops on that marker, so the
    # mailbox must not go on saying that a revision is required.
    status = next((s for s in (inner_status, *matched) if s in APPROVED_STATUSES), "REVISION REQUIRED")

    if isinstance(processed_data, dict):
        if "issues" in processed_data:
            processed_data = processed_data["issues"]
        elif "data" in processed_data:
            processed_data = processed_data["data"]
        else:
            processed_data = {k: v for k, v in processed_data.items() if k != "status"}

    payload = {"status": status, "data": processed_data}
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        logger.debug("Saved feedback to channel=%r: status=%r.", channel, status)
        return f"SUCCESS: Feedback persisted to {path}"
    except Exception as e:
        logger.warning("Could not save feedback to %s (channel=%r).", path, channel, exc_info=True)
        return f"ERROR: Could not save feedback: {e}"


def reset_approval_state() -> None:
    """Clears stale approval/stop-counter state left over from an earlier,
    unrelated pipeline run. Call once before a fresh generate/review loop
    starts (see loop_control.py's reset_iteration_counter sibling)."""
    for filename in (APPROVAL_FILENAME,):
        path = output_path(filename)
        try:
            if os.path.exists(path):
                os.remove(path)
                logger.debug("Reset approval state at %s.", path)
        except Exception:
            logger.warning("Could not remove stale approval state at %s.", path, exc_info=True)


def reset_feedback_channels() -> None:
    """Clears every known feedback mailbox (see KNOWN_CHANNELS) left over
    from an earlier, unrelated pipeline run -- same timing as
    reset_approval_state's sibling above (call once, as the very first
    action, at the start of a NEW generate-or-refine request)."""
    from process_toolkit.cyber_maturity.source_facts import forget_source_facts
    try:
        forget_source_facts()
    except OSError:
        pass
    for channel in KNOWN_CHANNELS:
        path = output_path(_feedback_filename(channel))
        try:
            if os.path.exists(path):
                os.remove(path)
        except Exception:
            pass


# Human-readable title for each KNOWN_CHANNELS entry, for format_review_
# status_summary's own output -- channel.capitalize() alone renders
# "togaf_compliance" as "Togaf_compliance" (no underscore handling, no
# second capital) and the unchanneled "" channel as a bare "" (a dangling
# leading colon in the final "{label}: ..." line, "": APPROVED.""). The
# "" case isn't reached by any currently-wired caller (every real one
# passes an explicit channels=[...]), but "togaf_compliance" is (see
# togaf.hocon's own step 7), so this is a confirmed, live cosmetic defect,
# not just a theoretical one.
_CHANNEL_LABELS = {
    "": "Review",
    "compliance": "Compliance",
    "simulation": "Simulation",
    "iac": "IaC",
    "ea_governance": "Enterprise Architecture Governance",
    "togaf_compliance": "Enterprise Architecture Governance",
    "itsm_analysis": "ITSM Analysis",
    "itsm_compliance": "ITSM Compliance",
    "itsm_simulation": "ITSM Simulation",
    "itsm_maturity_analysis": "ITSM Maturity Analysis",
    "itsm_maturity_review": "ITSM Maturity Review",
    "c2m2_analysis": "C2M2 Analysis",
    "c2m2_review": "C2M2 Review",
    "nist_csf_analysis": "NIST CSF 2.0 Analysis",
    "nist_csf_review": "NIST CSF 2.0 Review",
    "finops_analysis": "FinOps Analysis",
    "finops_review": "FinOps Review",
    "analysis": "Analysis",
    "update": "Update",
    "requirements_reviewer": "Requirements Review",
    "portfolio_backlog_reviewer": "Portfolio Backlog Review",
    "project_plan_reviewer": "Project Plan Review",
}


def _channel_label(channel: str) -> str:
    return _CHANNEL_LABELS.get(channel, channel.replace("_", " ").title())


def _nested_findings(value: Any, name: str = "") -> List[str]:
    """The texts of findings a reviewer saved in a shape of its own, without the checks that passed."""
    if isinstance(value, dict):
        return [t for k, v in value.items() for t in _nested_findings(v, str(k))]
    if isinstance(value, list):
        return [t for v in value for t in _nested_findings(v, name)]
    text = str(value or "").strip()
    if not text or isinstance(value, bool) or re.match(r"(?:pass(?:ed)?|ok|valid|approved|compliant|none)\b", text, re.IGNORECASE):
        return []
    return [f"{name.replace('_', ' ')}: {text}" if name else text]


def format_review_status_summary(channels: Sequence[str] = ("compliance", "simulation")) -> str:
    """Deterministically renders each named channel's CURRENT mailbox state
    (APPROVED, or every open issue's own persisted "instruction" text) into
    one plain-text summary, without draining any mailbox (reset_data=False
    -- the caller's own pipeline run is already over by the time this is
    typically called, but a later, unrelated read of the same channel
    should still see this exact state until the NEXT run resets it).

    CONFIRMED AS A REAL PRODUCTION BUG this function exists to fix: a
    pipeline's own final "report the outcome in plain language" step had
    direct access to the real, specific Compliance_Agent/Simulation_Agent
    feedback (it had just called both as tool calls earlier in the SAME
    turn) and still free-paraphrased it from memory into a plausible-
    sounding but WRONG summary -- naming single-points-of-failure that
    were never in the actual data, and omitting a real, open security risk
    and a real, open latency-budget risk that were. A prose instruction
    telling the model not to do this (twice, across two live rounds) did
    not reliably stop it. This function removes the opportunity to
    misremember at all: the caller is required to relay THIS text, not
    its own recollection of what Compliance_Agent/Simulation_Agent said."""
    lines = []
    for channel in channels:
        feedback = load_iteration_feedback(reset_data=False, channel=channel)
        status = feedback.get("status") if isinstance(feedback, dict) else None
        label = _channel_label(channel)

        if not feedback or status in (None, "NONE"):
            lines.append(f"{label}: no review has run yet this turn.")
            continue
        if status in APPROVED_STATUSES:
            lines.append(f"{label}: APPROVED.")
            continue

        data = feedback.get("data") if isinstance(feedback, dict) else None
        if not data:
            lines.append(f"{label}: REVISION REQUIRED, but no specific issue detail was recorded.")
            continue

        lines.append(f"{label}: REVISION REQUIRED --")
        for issue in data if isinstance(data, list) else [data]:
            if not isinstance(issue, dict):
                continue
            instruction = issue.get("instruction") or issue.get("issue")
            if not instruction:
                nested = _nested_findings(issue)
                lines += [f"  - {text}" for text in nested]
                if nested:
                    continue
                instruction = "(no instruction text recorded)"
            location = issue.get("location")
            prefix = f"[{location}] " if location else ""
            lines.append(f"  - {prefix}{instruction}")

    return "\n".join(lines) if lines else "No review feedback recorded."
