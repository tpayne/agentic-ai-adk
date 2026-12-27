# process_agents/finops/reviewer_agent.py

from process_interface.assessment.agent_tools import saved_first

from ..common.utils import (
    load_master_finops_json,
    diagnose_finops_missing_fields,
    load_full_finops_context,
    persist_final_finops_json,
    assessment_feedback_tool,
    validate_finops_consistency,
    validate_finops_json,
)
from ..common.agent_wrappers import ProcessLlmAgent

# Standalone interactive reviewer wired to root_agent for explicit user audit requests
# (conversational, read-only by default, with deterministic consistency checks and
# apply-on-request persistence — matching finops_reviewer.hocon and ITSM_Reviewer_Agent).
finops_reviewer_agent = ProcessLlmAgent(
    name="FinOps_Reviewer_Agent",
    description=(
        "Audits an existing saved FinOps assessment against FinOps Foundation Framework standards, "
        "runs deterministic financial reconciliation, overlap, confidence, and narrative-contradiction "
        "checks, and reports prioritized improvements. Read-only by default; applies fixes when explicitly requested."
    ),
    instruction_file="finops/standalone_reviewer_agent.txt",
    tools=[
        load_full_finops_context,
        validate_finops_json,
        saved_first(validate_finops_consistency, load_master_finops_json),
        diagnose_finops_missing_fields,
        persist_final_finops_json,
    ],
)

# Silent pipeline-internal reviewer cloned into create/update LoopAgents (emits only
# FINOPS_REVIEW_APPROVED or REVISION REQUIRED via save_iteration_feedback).
finops_loop_reviewer_agent = ProcessLlmAgent(
    name="FinOps_Reviewer_Agent",
    description=(
        "Pipeline-internal FinOps quality gate auditing drafts against FinOps Foundation Framework "
        "standards, financial reconciliation, overlapping savings, and narrative consistency."
    ),
    instruction_file="finops/reviewer_agent.txt",
    tools=[load_full_finops_context, saved_first(validate_finops_consistency, load_master_finops_json), assessment_feedback_tool("finops")],
    output_key="finops_review_verdict",  # read by the stop controller when the verdict was not saved
)
