# process_agents/finops/reviewer_agent.py

from ..common.utils import (
    load_full_finops_context,
    save_iteration_feedback,
)
from ..common.agent_wrappers import ProcessLlmAgent

finops_reviewer_agent = ProcessLlmAgent(
    name="FinOps_Reviewer_Agent",
    description=(
        "Audits a FinOps assessment against FinOps Foundation Framework best-of-breed standards, "
        "evaluates capability maturity scores (Crawl/Walk/Run), identifies gaps in rate/workload optimization, "
        "and suggests concrete, prioritized improvements."
    ),
    instruction_file="finops/reviewer_agent.txt",
    tools=[load_full_finops_context, save_iteration_feedback],
)
