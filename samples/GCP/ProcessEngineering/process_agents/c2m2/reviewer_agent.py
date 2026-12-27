# process_agents/c2m2/reviewer_agent.py

from process_interface.assessment.agent_tools import saved_first

from ..common.utils import (
    load_master_c2m2_json,
    diagnose_c2m2_missing_fields,
    load_full_c2m2_context,
    persist_final_c2m2_json,
    assessment_feedback_tool,
    validate_c2m2_consistency,
    validate_saved_c2m2_json,
)
from ..common.agent_wrappers import ProcessLlmAgent

c2m2_reviewer_agent = ProcessLlmAgent(
    name="C2M2_Reviewer_Agent",
    description=(
        "Audits an existing saved C2M2 v2.1 cybersecurity maturity assessment for evidence rigor, "
        "DOE/CESER/SEI non-endorsement compliance, MIL0-MIL3 scale consistency across 10 domains "
        "and 43 objectives, Fragile Heroics / Paper Compliance, and prioritized improvements."
    ),
    instruction_file="c2m2/standalone_reviewer_agent.txt",
    tools=[
        load_full_c2m2_context,
        validate_saved_c2m2_json,
        saved_first(validate_c2m2_consistency, load_master_c2m2_json),
        diagnose_c2m2_missing_fields,
        persist_final_c2m2_json,
    ],
)

c2m2_loop_reviewer_agent = ProcessLlmAgent(
    name="C2M2_Reviewer_Agent",
    description=(
        "Pipeline-internal C2M2 quality gate auditing drafts for evidence rigor, non-endorsement "
        "compliance, and 0-3 MIL / 0-4 5-dimension scoring integrity."
    ),
    instruction_file="c2m2/reviewer_agent.txt",
    tools=[load_full_c2m2_context, saved_first(validate_c2m2_consistency, load_master_c2m2_json), assessment_feedback_tool("c2m2")],
    output_key="c2m2_review_verdict",  # read by the stop controller when the verdict was not saved
)
