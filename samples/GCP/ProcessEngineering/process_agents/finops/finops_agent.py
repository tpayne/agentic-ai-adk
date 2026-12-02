# process_agents/finops/finops_agent.py

from google.genai import types

from ..common.utils import (
    load_iteration_feedback,
    load_master_finops_json,
    validate_finops_json,
    persist_final_finops_json,
)
from ..common.agent_wrappers import ProcessLlmAgent

finops_agent = ProcessLlmAgent(
    name="FinOps_Agent",
    description=(
        "Builds a comprehensive, best-of-breed FinOps assessment document (executive summary, "
        "domain evaluations across Inform/Optimize/Operate, maturity matrix, observations, prioritized "
        "recommendations, and implementation roadmap) from extracted data, or applies review feedback "
        "on a revision pass."
    ),
    instruction_file="finops/finops_agent.txt",
    tools=[
        load_master_finops_json,
        load_iteration_feedback,
        validate_finops_json,
        persist_final_finops_json,
    ],
    generate_content_config=types.GenerateContentConfig(
        temperature=0.2
    ),
)
