# process_agents/nist_csf/simulation_agent.py

from typing import Optional

from google.genai import types

from ..common.utils import (
    load_full_nist_csf_context,
    simulate_nist_csf_impact,
)
from ..common.agent_wrappers import ProcessLlmAgent


def simulate_nist_csf_risk_reduction(
    target_critical_vuln_patch_sla_pct: Optional[float] = None,
    target_mfa_coverage_pct: Optional[float] = None,
    target_edr_siem_coverage_pct: Optional[float] = None,
    target_backup_recovery_pass_pct: Optional[float] = None,
) -> dict:
    """Runs a quantitative 12-month cybersecurity risk-reduction & SOC efficiency simulation
    over the current NIST CSF 2.0 assessment baseline. Pass an argument only for a what-if
    assumption the user named; the saved assessment is never modified."""
    return simulate_nist_csf_impact(None, {
        "target_critical_vuln_patch_sla_pct": target_critical_vuln_patch_sla_pct,
        "target_mfa_coverage_pct": target_mfa_coverage_pct,
        "target_edr_siem_coverage_pct": target_edr_siem_coverage_pct,
        "target_backup_recovery_pass_pct": target_backup_recovery_pass_pct,
    })


nist_csf_simulation_query_agent = ProcessLlmAgent(
    name="NIST_CSF_Simulation_Query_Agent",
    description=(
        "Simulates and analyzes 12-month cybersecurity risk-reduction & SOC efficiency trajectories "
        "(Vulnerability Patch Automation, MFA/PAM Hardening, EDR/SIEM Detection, and Immutable "
        "Backup Recovery) over an existing NIST CSF 2.0 assessment."
    ),
    tools=[
        load_full_nist_csf_context,
        simulate_nist_csf_risk_reduction,
    ],
    generate_content_config=types.GenerateContentConfig(temperature=0.2, top_p=1),
    instruction_file="nist_csf/simulation_query_agent.txt",
)
