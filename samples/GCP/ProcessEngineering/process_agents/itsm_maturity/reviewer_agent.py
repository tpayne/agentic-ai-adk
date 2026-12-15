# process_agents/itsm_maturity/reviewer_agent.py

from ..common.utils import (
    diagnose_itsm_maturity_missing_fields,
    load_full_itsm_maturity_context,
    persist_final_itsm_maturity_json,
    save_iteration_feedback,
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
        validate_itsm_maturity_consistency,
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
    tools=[load_full_itsm_maturity_context, validate_itsm_maturity_consistency, save_iteration_feedback],
)
