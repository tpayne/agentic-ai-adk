# process_agents/itsm_maturity/simulation_agent.py

from google.genai import types

from ..common.utils import (
    load_full_itsm_maturity_context,
    simulate_itsm_maturity_impact,
)
from ..common.agent_wrappers import ProcessLlmAgent


def simulate_itsm_maturity_efficiency() -> dict:
    """Runs a quantitative 12-month operational efficiency and service-reliability
    simulation over the current ITSM maturity assessment baseline."""
    return simulate_itsm_maturity_impact(None)


itsm_maturity_simulation_query_agent = ProcessLlmAgent(
    name="ITSM_Maturity_Simulation_Query_Agent",
    description=(
        "Simulates and analyzes 12-month IT Service Management operational efficiency trajectories "
        "(Self-Service Deflection, FCR/KCS Shift-Left, Proactive Problem Repeat Reduction, and "
        "Change Failure Rate Reduction) over an existing ITSM maturity assessment."
    ),
    tools=[
        load_full_itsm_maturity_context,
        simulate_itsm_maturity_efficiency,
    ],
    generate_content_config=types.GenerateContentConfig(temperature=0.2, top_p=1),
    instruction_file="itsm_maturity/simulation_query_agent.txt",
)
