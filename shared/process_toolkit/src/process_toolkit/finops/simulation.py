"""FinOps financial impact, commitment coverage, and savings simulation engine.

Derives quantitative financial optimization projections directly from the
saved FinOps assessment document (`finops_data.json`):
1. Rate Optimization Sensitivity (Commitment coverage gaps vs. 75%-80% industry benchmark).
2. Workload Optimization Recapture (Waste from orphaned disks, idle non-prod, rightsizing).
3. 12-Month Financial Trajectory (Inform -> Optimize -> Operate cost curves).
4. Unit Economics Impact (Projected margin improvements).
"""

from typing import Any, Dict, List, Optional
import math
import re

from .validation import get_captured_organization_name
from process_toolkit.assessment.what_if import invalid_assumptions_result, resolve_assumptions
from process_toolkit.schema.finops_json import load_master_finops_json


def _parse_currency(val: Any) -> float:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        return float(val)
    if not val or not isinstance(val, str):
        return 0.0
    from .spreadsheet import parse_spend_to_usd
    parsed = parse_spend_to_usd(val)
    if parsed is not None and math.isfinite(parsed) and parsed > 0:
        return float(parsed)
    return 0.0


def _parse_percentage(val: Any) -> Optional[float]:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        num = float(val)
        # Handle Excel decimal percentage storage (e.g. 0.82 -> 82.0) when strictly between 0 and 1
        if 0.0 < num < 1.0:
            return round(num * 100.0, 2)
        return num
    if not val or not isinstance(val, str):
        return None
    from .update import _extract_observed_metric_number
    obs = _extract_observed_metric_number(val)
    if obs is not None and math.isfinite(obs):
        return float(obs)
    # Fallback: first numeric token (never concatenating digits across ranges like "18% - 24%")
    m = re.search(r"(\d+(?:\.\d+)?)\s*%?", val)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


DEFAULT_ASSUMPTIONS: Dict[str, float] = {
    "target_commitment_coverage_pct": 80.0,
    "blended_commitment_discount_pct": 35.0,
    "compute_pool_share_pct": 60.0,
    "workload_recapture_pct": 70.0,
}


def simulate_finops_savings_and_risk(
    data: Optional[Dict[str, Any]] = None,
    assumptions: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Simulates rate optimization, workload waste elimination, and 12-month
    cost trajectory scenarios for the active FinOps assessment baseline.

    Applies sequential netting (workload waste reduction shrinks the addressable
    compute spend pool BEFORE commitment coverage gap savings are computed) to
    prevent double counting, and skips levers already at or above target.
    Never fabricates a default organization name, annual cloud spend, commitment
    coverage, or maturity level when those values have not been captured.

    `assumptions` overrides any of `DEFAULT_ASSUMPTIONS` (percentages, 0-100) for a
    what-if run; the saved assessment is never changed.
    """
    model, overridden, problems = resolve_assumptions(DEFAULT_ASSUMPTIONS, assumptions)
    if problems:
        return invalid_assumptions_result(problems, DEFAULT_ASSUMPTIONS)
    if data is None:
        data = load_master_finops_json()

    exec_sum = data.get("executive_summary") or {}
    domains = data.get("domains") or {}

    org_name = get_captured_organization_name(data)
    typed_spend = exec_sum.get("annual_cloud_spend_usd")
    if isinstance(typed_spend, (int, float)) and not isinstance(typed_spend, bool) and math.isfinite(typed_spend) and typed_spend > 0:
        annual_spend = float(typed_spend)
    else:
        annual_spend = _parse_currency(
            exec_sum.get("annual_cloud_spend_estimate") or exec_sum.get("annual_cloud_spend")
        )

    missing: List[str] = []
    if not org_name:
        missing.append("organization name (document_metadata.organization_name)")
    if annual_spend <= 0.0:
        missing.append("annual cloud spend estimate (executive_summary.annual_cloud_spend_estimate)")
    if missing:
        return {
            "status": "ERROR",
            "error": f"Cannot run FinOps financial simulation: {', '.join(missing)} information must be provided.",
            "missing_fields": missing,
        }

    monthly_spend = annual_spend / 12.0
    simulated_recommendations: List[Dict[str, Any]] = []

    # 1. Workload Optimization Modeling FIRST (so rightsized spend shrinks the compute pool
    #    before commitment discounts are calculated -- preventing double counting!)
    workload_domain = domains.get("workload_optimization") or {}
    workload_maturity = (
        workload_domain.get("maturity_level")
        or workload_domain.get("maturity")
        or exec_sum.get("overall_maturity")
    )

    waste_rates = {"Crawl": 0.16, "Walk": 0.09, "Run": 0.04}
    projected_workload_savings_annual = 0.0
    if workload_maturity in waste_rates:
        current_waste_rate = waste_rates[workload_maturity]
        projected_workload_savings_annual = annual_spend * current_waste_rate * (model["workload_recapture_pct"] / 100.0)
        # Tailor action wording to actual captured controls (never contradict 0 unattached disks or >=80% scheduling)
        from .validation import _is_zero_disk_count

        sched_pct = _parse_percentage(workload_domain.get("non_prod_scheduling_percentage"))
        has_zero_disks = _is_zero_disk_count(workload_domain.get("unattached_disks_count"))
        has_high_sched = sched_pct is not None and sched_pct >= 80.0
        if has_zero_disks and has_high_sched:
            action_text = (
                "Execute continuous compute rightsizing, autoscaling (HPA/VPA/Karpenter), and architecture "
                "efficiency tuning across over-provisioned production workloads."
            )
            diff_text = "Medium"
            payback_text = "60–90 Days"
        elif has_zero_disks:
            action_text = (
                "Automate non-production instance scheduling and execute continuous compute rightsizing "
                "across under-utilized workloads."
            )
            diff_text = "Low / Medium"
            payback_text = "30–60 Days"
        else:
            action_text = (
                "Automate non-production instance scheduling, purge unattached block storage volumes older "
                "than 14 days, and rightsize over-provisioned compute."
            )
            diff_text = "Low / Medium"
            payback_text = "30 Days"

        simulated_recommendations.append({
            "category": "Workload Optimization",
            "action": action_text,
            "projected_annual_savings": round(projected_workload_savings_annual, 2),
            "savings_classification": "Estimated",
            "benefit_type": "Direct Spend Reduction",
            "payback_period": payback_text,
            "difficulty": diff_text,
        })

    # 2. Rate Optimization Modeling AFTER workload netting (only when coverage < target)
    rate_domain = domains.get("rate_optimization") or {}
    current_coverage = _parse_percentage(rate_domain.get("commitment_coverage_percentage"))
    target_coverage = model["target_commitment_coverage_pct"]
    projected_rate_savings_annual = 0.0
    if current_coverage is not None:
        coverage_gap = max(0.0, target_coverage - current_coverage)
        if coverage_gap > 0.0:
            # Sequential netting: apply the compute pool share to POST-rightsizing spend
            net_spend_after_workload = max(0.0, annual_spend - projected_workload_savings_annual)
            compute_pool = net_spend_after_workload * (model["compute_pool_share_pct"] / 100.0)
            uncommitted_on_demand_compute = compute_pool * (coverage_gap / 100.0)
            projected_rate_savings_annual = uncommitted_on_demand_compute * (
                model["blended_commitment_discount_pct"] / 100.0
            )
            simulated_recommendations.append({
                "category": "Rate Optimization",
                "action": (
                    f"Expand commitment coverage from {current_coverage:g}% to {target_coverage:g}% "
                    f"on post-rightsized steady-state compute using blended 1-year and 3-year commitments."
                ),
                "projected_annual_savings": round(projected_rate_savings_annual, 2),
                "savings_classification": "Estimated",
                "benefit_type": "Direct Spend Reduction",
                "payback_period": "Immediate (Month 1 onwards)",
                "difficulty": "Low / Medium",
            })

    # Total Potential Savings (netted)
    total_annual_savings = projected_rate_savings_annual + projected_workload_savings_annual
    total_monthly_savings = total_annual_savings / 12.0
    effective_savings_percentage = round((total_annual_savings / annual_spend) * 100, 1)

    # 12-Month Phased Trajectory Simulation
    trajectory: List[Dict[str, Any]] = []
    accumulated_savings = 0.0
    run_rate = monthly_spend

    for month in range(1, 13):
        if month <= 3:
            monthly_gain = (total_monthly_savings * 0.35) / 3.0
            phase = "Phase 1: Quick Wins"
        elif month <= 7:
            monthly_gain = (total_monthly_savings * 0.45) / 4.0
            phase = "Phase 2: Operational Foundations"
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

    result: Dict[str, Any] = {
        "scenario_name": (
            "Custom 12-Month What-If Efficiency Model (User-Supplied Assumptions)"
            if overridden
            else "Conservative 12-Month What-If Efficiency Model (Workload + Commitment Coverage Only)"
        ),
        "scenario_purpose": (
            "Independent bottom-up stress test covering only post-rightsized commitment coverage gaps "
            f"(to {target_coverage:g}% target) and maturity-band workload waste recapture — excludes database/licensing/network/architecture initiatives "
            "captured in the broader Executive Summary range."
        ),
        "savings_classification": "Estimated",
        "overlap_netting_applied": True,
        "assumptions": {
            "compute_pool_share_pct": model["compute_pool_share_pct"],
            "target_commitment_coverage_pct": target_coverage,
            "blended_commitment_discount_pct": model["blended_commitment_discount_pct"],
            "workload_waste_rate_by_maturity": waste_rates,
            "workload_recapture_factor": round(model["workload_recapture_pct"] / 100.0, 4),
            "phasing_ramp": "Months 1-3: 35% | Months 4-7: 45% | Months 8-12: 20%",
        },
        "overridden_assumptions": overridden,
        "organization_name": org_name,
        "baseline_annual_spend": round(annual_spend, 2),
        "baseline_monthly_spend": round(monthly_spend, 2),
        "current_commitment_coverage": f"{current_coverage:g}%" if current_coverage is not None else "Not provided",
        "target_commitment_coverage": f"{target_coverage:g}%",
        "projected_annual_savings": round(total_annual_savings, 2),
        "projected_monthly_savings": round(total_monthly_savings, 2),
        "effective_savings_percentage": f"{effective_savings_percentage}%",
        "simulated_recommendations": simulated_recommendations,
        "monthly_trajectory": trajectory,
        "projected_year_end_monthly_run_rate": round(run_rate, 2),
        "total_first_year_cash_savings": round(accumulated_savings, 2),
    }
    if not simulated_recommendations:
        result["note"] = (
            f"No actionable commitment coverage gap (below {target_coverage:g}%) or workload waste maturity input was found; "
            "what-if savings projections remain $0."
        )
    return result
