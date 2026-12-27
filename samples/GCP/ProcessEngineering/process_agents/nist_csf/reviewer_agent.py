# process_agents/nist_csf/reviewer_agent.py

from process_interface.assessment.agent_tools import saved_first

from ..common.utils import (
    load_master_nist_csf_json,
    diagnose_nist_csf_missing_fields,
    load_full_nist_csf_context,
    persist_final_nist_csf_json,
    assessment_feedback_tool,
    validate_nist_csf_consistency,
    validate_saved_nist_csf_json,
)
from ..common.agent_wrappers import ProcessLlmAgent

nist_csf_reviewer_agent = ProcessLlmAgent(
    name="NIST_CSF_Reviewer_Agent",
    description=(
        "Audits an existing saved NIST CSF 2.0 cybersecurity maturity assessment for evidence rigor, "
        "NIST non-endorsement compliance, Tier 1-4 scale consistency across 6 functions and 22 categories, "
        "Fragile Heroics / Paper Compliance, and prioritized improvements."
    ),
    instruction_file="nist_csf/standalone_reviewer_agent.txt",
    tools=[
        load_full_nist_csf_context,
        validate_saved_nist_csf_json,
        saved_first(validate_nist_csf_consistency, load_master_nist_csf_json),
        diagnose_nist_csf_missing_fields,
        persist_final_nist_csf_json,
    ],
)

nist_csf_loop_reviewer_agent = ProcessLlmAgent(
    name="NIST_CSF_Reviewer_Agent",
    description=(
        "Pipeline-internal NIST CSF 2.0 quality gate auditing drafts for evidence rigor, non-endorsement "
        "compliance, and 1-4 Tier / 0-4 5-dimension scoring integrity."
    ),
    instruction_file="nist_csf/reviewer_agent.txt",
    tools=[load_full_nist_csf_context, saved_first(validate_nist_csf_consistency, load_master_nist_csf_json), assessment_feedback_tool("nist_csf")],
    output_key="nist_csf_review_verdict",  # read by the stop controller when the verdict was not saved
)
