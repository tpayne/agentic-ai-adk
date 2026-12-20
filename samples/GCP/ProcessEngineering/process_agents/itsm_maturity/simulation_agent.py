# process_agents/itsm_maturity/simulation_agent.py

from typing import Optional

from google.genai import types

from ..common.utils import (
    load_full_itsm_maturity_context,
    simulate_itsm_maturity_impact,
)
from ..common.agent_wrappers import ProcessLlmAgent


def simulate_itsm_maturity_efficiency(
    target_self_service_deflection_pct: Optional[float] = None,
    target_first_contact_resolution_pct: Optional[float] = None,
    target_repeat_incident_pct: Optional[float] = None,
    target_change_failure_rate_pct: Optional[float] = None,
) -> dict:
    """Runs a quantitative 12-month operational efficiency and service-reliability
    simulation over the current ITSM maturity assessment baseline.

    Pass an argument only for a what-if assumption the user named. The saved
    assessment is never changed.

    Args:
        target_self_service_deflection_pct: Self-service deflection to reach (default 40).
        target_first_contact_resolution_pct: First-contact resolution to reach (default 80).
        target_repeat_incident_pct: Repeat incident rate to fall to (default 10).
        target_change_failure_rate_pct: Change failure rate to fall to (default 5).
    """
    return simulate_itsm_maturity_impact(None, {
        "target_self_service_deflection_pct": target_self_service_deflection_pct,
        "target_first_contact_resolution_pct": target_first_contact_resolution_pct,
        "target_repeat_incident_pct": target_repeat_incident_pct,
        "target_change_failure_rate_pct": target_change_failure_rate_pct,
    })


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
