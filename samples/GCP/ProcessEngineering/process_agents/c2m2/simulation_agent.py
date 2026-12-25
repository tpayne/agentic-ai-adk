# process_agents/c2m2/simulation_agent.py

from typing import Optional

from google.genai import types

from ..common.utils import (
    load_full_c2m2_context,
    simulate_c2m2_impact,
)
from ..common.agent_wrappers import ProcessLlmAgent


def simulate_c2m2_risk_reduction(
    target_critical_vuln_patch_sla_pct: Optional[float] = None,
    target_mfa_coverage_pct: Optional[float] = None,
    target_edr_siem_coverage_pct: Optional[float] = None,
    target_backup_recovery_pass_pct: Optional[float] = None,
) -> dict:
    """Runs a quantitative 12-month cybersecurity risk-reduction & SOC efficiency simulation
    over the current C2M2 assessment baseline. Pass an argument only for a what-if assumption
    the user named; the saved assessment is never modified."""
    return simulate_c2m2_impact(None, {
        "target_critical_vuln_patch_sla_pct": target_critical_vuln_patch_sla_pct,
        "target_mfa_coverage_pct": target_mfa_coverage_pct,
        "target_edr_siem_coverage_pct": target_edr_siem_coverage_pct,
        "target_backup_recovery_pass_pct": target_backup_recovery_pass_pct,
    })


c2m2_simulation_query_agent = ProcessLlmAgent(
    name="C2M2_Simulation_Query_Agent",
    description=(
        "Simulates and analyzes 12-month cybersecurity risk-reduction & SOC efficiency trajectories "
        "(Vulnerability Patch Automation, MFA/PAM Hardening, EDR/SIEM Detection, and Immutable "
        "Backup Recovery) over an existing C2M2 v2.1 assessment."
    ),
    tools=[
        load_full_c2m2_context,
        simulate_c2m2_risk_reduction,
    ],
    generate_content_config=types.GenerateContentConfig(temperature=0.2, top_p=1),
    instruction_file="c2m2/simulation_query_agent.txt",
)
