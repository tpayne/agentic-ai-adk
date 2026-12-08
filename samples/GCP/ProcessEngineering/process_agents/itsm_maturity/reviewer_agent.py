# process_agents/itsm_maturity/reviewer_agent.py

from ..common.utils import (
    load_full_itsm_maturity_context,
    save_iteration_feedback,
)
from ..common.agent_wrappers import ProcessLlmAgent

itsm_maturity_reviewer_agent = ProcessLlmAgent(
    name="ITSM_Maturity_Reviewer_Agent",
    description=(
        "Audits a vendor-neutral ITSM maturity assessment for evidence rigor, trademark "
        "compliance (no unauthorized ITIL v4/AXELOS endorsement claims), 1-5 maturity "
        "scoring consistency across 20 practices and 5 dimensions, and concrete prioritized improvements."
    ),
    instruction_file="itsm_maturity/reviewer_agent.txt",
    tools=[load_full_itsm_maturity_context, save_iteration_feedback],
)
