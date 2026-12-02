"""FinOps financial impact, commitment coverage, and savings simulation engine.

Derives quantitative financial optimization projections directly from the
saved FinOps assessment document (`finops_data.json`):
1. Rate Optimization Sensitivity (Commitment coverage gaps vs. 75%-80% industry benchmark).
2. Workload Optimization Recapture (Waste from orphaned disks, idle non-prod, rightsizing).
3. 12-Month Financial Trajectory (Inform -> Optimize -> Operate cost curves).
4. Unit Economics Impact (Projected margin improvements).
"""

from typing import Any, Dict, List, Optional
import re

from process_toolkit.schema.finops_json import load_master_finops_json


def _parse_currency(val: Any) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    if not val or not isinstance(val, str):
        return 0.0
    cleaned = re.sub(r"[^\d.]", "", val)
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def _parse_percentage(val: Any, default: float = 0.0) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    if not val or not isinstance(val, str):
        return default
    cleaned = re.sub(r"[^\d.]", "", val)
    try:
        return float(cleaned)
    except ValueError:
        return default


def simulate_finops_savings_and_risk(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Simulates rate optimization, workload waste elimination, and 12-month
    cost trajectory scenarios for the active FinOps assessment baseline."""
    if data is None:
        data = load_master_finops_json()

    exec_sum = data.get("executive_summary") or {}
    domains = data.get("domains") or {}
    metadata = data.get("document_metadata") or {}

    org_name = metadata.get("organization_name") or "Enterprise Client"
    annual_spend = _parse_currency(exec_sum.get("annual_cloud_spend_estimate") or exec_sum.get("annual_cloud_spend") or 10_000_000.0)
    if annual_spend <= 0.0:
        annual_spend = 10_000_000.0

    monthly_spend = annual_spend / 12.0

    # Rate Optimization Modeling
    rate_domain = domains.get("rate_optimization") or {}
    current_coverage = _parse_percentage(rate_domain.get("commitment_coverage_percentage"), default=40.0)
    target_coverage = 80.0
    coverage_gap = max(0.0, target_coverage - current_coverage)

    # Steady state compute is typically ~60% of total cloud spend
    compute_pool = annual_spend * 0.60
    uncommitted_on_demand_compute = compute_pool * (coverage_gap / 100.0)
    # 3-year commitment discount achieves ~35% average savings on on-demand
    projected_rate_savings_annual = uncommitted_on_demand_compute * 0.35

    # Workload Optimization Modeling (orphaned storage, idle dev/test scheduling, rightsizing)
    # Workload waste typically represents 12-18% of total cloud spend in Crawl/early Walk
    workload_domain = domains.get("workload_optimization") or {}
    workload_maturity = workload_domain.get("maturity_level") or exec_sum.get("overall_maturity") or "Crawl"

    waste_rates = {"Crawl": 0.16, "Walk": 0.09, "Run": 0.04}
    current_waste_rate = waste_rates.get(workload_maturity, 0.12)
    projected_workload_savings_annual = annual_spend * current_waste_rate * 0.70  # Recapture 70% of waste

    # Total Potential Savings
    total_annual_savings = projected_rate_savings_annual + projected_workload_savings_annual
    total_monthly_savings = total_annual_savings / 12.0
    effective_savings_percentage = round((total_annual_savings / annual_spend) * 100, 1)

    # 12-Month Phased Trajectory Simulation
    trajectory: List[Dict[str, Any]] = []
    accumulated_savings = 0.0
    run_rate = monthly_spend

    for month in range(1, 13):
        # Month 1-3: Quick wins (Workload cleanup + initial 1-yr commitments)
        if month <= 3:
            monthly_gain = (total_monthly_savings * 0.35) / 3.0
            phase = "Phase 1: Quick Wins"
        # Month 4-7: Foundations (3-year Savings Plans, automated instance scheduling)
        elif month <= 7:
            monthly_gain = (total_monthly_savings * 0.45) / 4.0
            phase = "Phase 2: Operational Foundations"
        # Month 8-12: Scale & Unit Economics optimization
        else:
            monthly_gain = (total_monthly_savings * 0.20) / 5.0
            phase = "Phase 3: Scale & Continuous Governance"

        run_rate -= monthly_gain
        month_savings = monthly_spend - run_rate
        accumulated_savings += month_savings

        trajectory.append({
            "month": month,
            "phase": phase,
            "projected_monthly_spend": round(run_rate, 2),
            "monthly_savings_achieved": round(month_savings, 2),
            "cumulative_savings": round(accumulated_savings, 2),
        })

    # Summary Recommendations Derived from Simulation
    simulated_recommendations = [
        {
            "category": "Rate Optimization",
            "action": f"Expand commitment coverage from {current_coverage}% to 80% with blended 1-year and 3-year term commitments.",
            "projected_annual_savings": round(projected_rate_savings_annual, 2),
            "payback_period": "Immediate (Month 1 onwards)",
            "difficulty": "Low / Medium",
        },
        {
            "category": "Workload Optimization",
            "action": "Automate non-production instance scheduling and purge unattached block storage volumes older than 14 days.",
            "projected_annual_savings": round(projected_workload_savings_annual, 2),
            "payback_period": "30 Days",
            "difficulty": "Low",
        },
    ]

    return {
        "organization_name": org_name,
        "baseline_annual_spend": round(annual_spend, 2),
        "baseline_monthly_spend": round(monthly_spend, 2),
        "current_commitment_coverage": f"{current_coverage}%",
        "target_commitment_coverage": f"{target_coverage}%",
        "projected_annual_savings": round(total_annual_savings, 2),
        "projected_monthly_savings": round(total_monthly_savings, 2),
        "effective_savings_percentage": f"{effective_savings_percentage}%",
        "simulated_recommendations": simulated_recommendations,
        "monthly_trajectory": trajectory,
        "projected_year_end_monthly_run_rate": round(run_rate, 2),
        "total_first_year_cash_savings": round(accumulated_savings, 2),
    }
