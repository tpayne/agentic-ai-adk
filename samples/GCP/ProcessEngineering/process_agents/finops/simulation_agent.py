# process_agents/finops/simulation_agent.py

from typing import Optional

from google.genai import types

from ..common.utils import (
    load_full_finops_context,
    simulate_finops_savings_and_risk,
)
from ..common.agent_wrappers import ProcessLlmAgent


def simulate_finops_savings(
    target_commitment_coverage_pct: Optional[float] = None,
    blended_commitment_discount_pct: Optional[float] = None,
    compute_pool_share_pct: Optional[float] = None,
    workload_recapture_pct: Optional[float] = None,
) -> dict:
    """Runs a quantitative financial optimization and commitment coverage
    simulation over the current FinOps assessment baseline.

    Pass an argument only for a what-if assumption the user named. The saved
    assessment is never changed.

    Args:
        target_commitment_coverage_pct: Commitment coverage to aim for (default 80).
        blended_commitment_discount_pct: Average discount commitments achieve over on-demand (default 35).
        compute_pool_share_pct: Share of spend that is commitment-eligible compute (default 60).
        workload_recapture_pct: Share of identified waste recovered within the year (default 70).
    """
    return simulate_finops_savings_and_risk(None, {
        "target_commitment_coverage_pct": target_commitment_coverage_pct,
        "blended_commitment_discount_pct": blended_commitment_discount_pct,
        "compute_pool_share_pct": compute_pool_share_pct,
        "workload_recapture_pct": workload_recapture_pct,
    })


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
