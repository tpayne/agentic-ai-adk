# process_agents/itsm_maturity/reviewer_agent.py

from process_interface.assessment.agent_tools import saved_first

from ..common.utils import (
    load_master_itsm_maturity_json,
    diagnose_itsm_maturity_missing_fields,
    load_full_itsm_maturity_context,
    persist_final_itsm_maturity_json,
    assessment_feedback_tool,
    validate_itsm_maturity_consistency,
    validate_itsm_maturity_json,
)
from ..common.agent_wrappers import ProcessLlmAgent

# Standalone interactive reviewer wired to root_agent for explicit user audit requests
# (conversational, read-only by default, with deterministic consistency checks).
itsm_maturity_reviewer_agent = ProcessLlmAgent(
    name="ITSM_Maturity_Reviewer_Agent",
    description=(
        "Audits an existing saved vendor-neutral ITSM maturity assessment for evidence rigor, "
        "trademark compliance (no unauthorized ITIL v4/AXELOS endorsement claims), 5-dimension "
        "derived maturity consistency across 24 practices, Fragile Heroics, and concrete prioritized "
        "improvements. Read-only by default; applies fixes when explicitly requested."
    ),
    instruction_file="itsm_maturity/standalone_reviewer_agent.txt",
    tools=[
        load_full_itsm_maturity_context,
        validate_itsm_maturity_json,
        saved_first(validate_itsm_maturity_consistency, load_master_itsm_maturity_json),
        diagnose_itsm_maturity_missing_fields,
        persist_final_itsm_maturity_json,
    ],
)

# Silent pipeline-internal reviewer cloned into create/update LoopAgents.
itsm_maturity_loop_reviewer_agent = ProcessLlmAgent(
    name="ITSM_Maturity_Reviewer_Agent",
    description=(
        "Pipeline-internal ITSM maturity quality gate auditing drafts for evidence rigor, "
        "trademark compliance, and 1-5 derived maturity consistency across 24 practices and 5 dimensions."
    ),
    instruction_file="itsm_maturity/reviewer_agent.txt",
    tools=[load_full_itsm_maturity_context, saved_first(validate_itsm_maturity_consistency, load_master_itsm_maturity_json), assessment_feedback_tool("itsm_maturity")],
    output_key="itsm_maturity_review_verdict",  # read by the stop controller when the verdict was not saved
)
