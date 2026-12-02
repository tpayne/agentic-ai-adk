# process_agents/finops/analysis_agent.py

from ..common.utils import (
    load_directory_context,
    load_requirements_summary,
    load_master_finops_json,
    save_iteration_feedback,
)
from ..common.agent_wrappers import ProcessLlmAgent

finops_analysis_agent = ProcessLlmAgent(
    name="FinOps_Analysis_Agent",
    description=(
        "Analyzes initial user inputs, cloud environment descriptions, or supplementary directory "
        "context to extract baseline scope, spend magnitude, cloud providers, and key operational "
        "practices for the FinOps assessment."
    ),
    instruction_file="finops/analysis_agent.txt",
    tools=[
        load_directory_context,
        load_requirements_summary,
        load_master_finops_json,
        save_iteration_feedback,
    ],
)
