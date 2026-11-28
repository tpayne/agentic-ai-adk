# process_agents/finops/simulation_agent.py

from google.genai import types

from ..common.utils import (
    load_full_finops_context,
    simulate_finops_savings_and_risk,
)
from ..common.agent_wrappers import ProcessLlmAgent


def simulate_finops_savings() -> dict:
    """Runs a quantitative financial optimization and commitment coverage
    simulation over the current FinOps assessment baseline."""
    return simulate_finops_savings_and_risk(None)


finops_simulation_query_agent = ProcessLlmAgent(
    name="FinOps_Simulation_Query_Agent",
    description=(
        "Simulates and analyzes cloud cost trajectories, commitment coverage sensitivity, "
        "workload waste reclamation (idle resources, orphaned storage), and multi-phase financial "
        "scenarios for an existing FinOps assessment."
    ),
    tools=[
        load_full_finops_context,
        simulate_finops_savings,
    ],
    generate_content_config=types.GenerateContentConfig(
        temperature=0.2,
        top_p=1,
    ),
    instruction_file="finops/simulation_query_agent.txt",
)
