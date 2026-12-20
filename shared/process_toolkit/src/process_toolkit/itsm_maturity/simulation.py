"""Quantitative Operational Efficiency, Benefit-Range (Low/Expected/High) & 12-Month
Trajectory Simulator for Vendor-Neutral IT Service Management (ITSM) Maturity Assessments.

Models strictly from captured baseline metrics (zero fabrication) and reports
defensible Low / Expected / High benefit ranges rather than false point precision:
1. Self-Service Deflection & Request Automation Labor Recapture
2. First-Contact Resolution (FCR) Shift-Left Escalation Savings
3. Change Failure Rate (CFR) & Repeat-Incident Elimination Avoidance
4. 12-Month Operational Cost & Capacity Trajectory (Quick Wins -> Foundations -> Scale)
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from process_toolkit.assessment.what_if import invalid_assumptions_result, resolve_assumptions
from process_toolkit.schema.itsm_maturity_json import load_master_itsm_maturity_json

from .spreadsheet import parse_money_to_usd, parse_ticket_count
from .update import _extract_observed_metric_number
from .validation import get_captured_organization_name


def format_benefit_range(low_usd: float, high_usd: float) -> str:
    """Formats a defensible executive benefit range (e.g. '$400K - $800K/yr' or '$1.4M - $2.6M/yr')."""
    def _fmt(val: float) -> str:
        if val >= 995_000:
            millions = f"{val / 1_000_000:.2f}".rstrip("0").rstrip(".")
            return f"${millions}M"
        # Two significant figures: coarse enough to avoid false precision, fine enough that
        # a range such as 15.1K-24K does not collapse to a single value.
        if val >= 100_000:
            return f"${round(val / 10_000) * 10}K"
        if val >= 10_000:
            return f"${round(val / 1_000)}K"
        return f"${round(val / 1_000) * 1_000:,}" if val >= 1_000 else f"${round(val):,}"

    return f"{_fmt(min(low_usd, high_usd))} - {_fmt(max(low_usd, high_usd))}/yr"


DEFAULT_ASSUMPTIONS: Dict[str, float] = {
    "target_self_service_deflection_pct": 40.0,
    "target_first_contact_resolution_pct": 80.0,
    "target_repeat_incident_pct": 10.0,
    "target_change_failure_rate_pct": 5.0,
}

_FALLBACK_COST_PER_TICKET_USD = 28.0
_TICKET_SHARE_OF_OPS_SPEND = 0.55


def simulate_itsm_maturity_impact(
    data: Optional[Dict[str, Any]] = None,
    assumptions: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Simulates ITSM modernization labor recapture, incident reduction, and 12-month
    operational trajectory from captured `itsm_maturity_data.json` metrics using
    Low (0.70x) / Expected (1.00x) / High (1.30x) benefit ranges.

    `assumptions` overrides any of `DEFAULT_ASSUMPTIONS` (percentages, 0-100) for a
    what-if run; the saved assessment is never changed. The default run limits how far each
    KPI moves in a year, while an overridden target is modelled in full."""
    model, overridden, problems = resolve_assumptions(DEFAULT_ASSUMPTIONS, assumptions)
    if problems:
        return invalid_assumptions_result(problems, DEFAULT_ASSUMPTIONS)
    if data is None:
        data = load_master_itsm_maturity_json()

    exec_sum = data.get("executive_summary") or {}
    domains = data.get("service_management_domains") or {}

    org_name = get_captured_organization_name(data)

    # Resolve annual ticket volume & operational cost baseline
    typed_tickets = exec_sum.get("annual_ticket_volume_count")
    if isinstance(typed_tickets, (int, float)) and not isinstance(typed_tickets, bool) and math.isfinite(typed_tickets) and typed_tickets > 0:
        annual_tickets = int(round(typed_tickets))
    else:
        annual_tickets = parse_ticket_count(exec_sum.get("annual_ticket_volume")) or 0

    typed_cpt = exec_sum.get("avg_cost_per_ticket_usd")
    if isinstance(typed_cpt, (int, float)) and not isinstance(typed_cpt, bool) and math.isfinite(typed_cpt) and typed_cpt > 0:
        cost_per_ticket = float(typed_cpt)
    else:
        cost_per_ticket = parse_money_to_usd(exec_sum.get("avg_cost_per_ticket")) or 0.0

    typed_spend = exec_sum.get("annual_it_ops_spend_usd")
    if isinstance(typed_spend, (int, float)) and not isinstance(typed_spend, bool) and math.isfinite(typed_spend) and typed_spend > 0:
        annual_ops_spend = float(typed_spend)
    else:
        annual_ops_spend = parse_money_to_usd(exec_sum.get("annual_it_ops_spend_estimate")) or 0.0

    ops_spend_basis = "captured" if annual_ops_spend > 0 else "derived (ticket volume x cost per ticket)"
    cost_per_ticket_basis = (
        "captured" if cost_per_ticket > 0 else f"model default (${_FALLBACK_COST_PER_TICKET_USD:g}; not captured)"
    )
    ticket_volume_basis = (
        "captured" if annual_tickets > 0 else "derived (55% of captured IT Ops spend / cost per ticket)"
    )
    if annual_ops_spend <= 0.0 and annual_tickets > 0 and cost_per_ticket > 0.0:
        annual_ops_spend = round(annual_tickets * cost_per_ticket, 2)
    elif cost_per_ticket <= 0.0 and annual_ops_spend > 0.0 and annual_tickets > 0:
        cost_per_ticket = round((annual_ops_spend * _TICKET_SHARE_OF_OPS_SPEND) / annual_tickets, 2)
        cost_per_ticket_basis = "derived (55% of captured IT Ops spend / captured ticket volume)"

    missing: List[str] = []
    if not org_name:
        missing.append("organization name (document_metadata.organization_name)")
    if annual_ops_spend <= 0.0 and annual_tickets <= 0:
        missing.append(
            "operational volume or cost baseline "
            "(executive_summary.annual_it_ops_spend_estimate or executive_summary.annual_ticket_volume)"
        )
    if missing:
        return {
            "status": "INSUFFICIENT_DATA",
            "error": f"Cannot run ITSM maturity simulation: {', '.join(missing)} information must be provided.",
            "missing_fields": missing,
        }

    effective_cpt = cost_per_ticket if cost_per_ticket > 0 else _FALLBACK_COST_PER_TICKET_USD
    effective_tickets = annual_tickets if annual_tickets > 0 else int(round((annual_ops_spend * _TICKET_SHARE_OF_OPS_SPEND) / effective_cpt))
    effective_spend = annual_ops_spend if annual_ops_spend > 0 else round(effective_tickets * effective_cpt, 2)

    sd = domains.get("service_desk_and_experience") or {}
    inc = domains.get("incident_and_event_ops") or {}
    prb = domains.get("problem_and_improvement") or {}
    chg = domains.get("change_and_release") or {}

    simulated_levers: List[Dict[str, Any]] = []
    total_annual_savings = 0.0
    total_tickets_deflected = 0

    def _append_lever(category: str, action: str, sav_expected: float, payback: str, difficulty: str, extra: Optional[Dict[str, Any]] = None) -> None:
        nonlocal total_annual_savings
        sav_exp = round(sav_expected, 2)
        sav_low = round(sav_exp * 0.70, 2)
        sav_high = round(sav_exp * 1.30, 2)
        total_annual_savings += sav_exp
        rec: Dict[str, Any] = {
            "category": category,
            "action": action,
            "projected_annual_savings": sav_exp,
            "projected_annual_savings_low": sav_low,
            "projected_annual_savings_expected": sav_exp,
            "projected_annual_savings_high": sav_high,
            "benefit_range_label": format_benefit_range(sav_low, sav_high),
            "payback_period": payback,
            "difficulty": difficulty,
        }
        if extra:
            rec.update(extra)
        simulated_levers.append(rec)

    # Lever 1: Self-Service Deflection & Request Automation
    target_defl = model["target_self_service_deflection_pct"]
    cur_defl = _extract_observed_metric_number(sd.get("self_service_deflection_percentage"))
    if cur_defl is not None and cur_defl < target_defl:
        uplift_pct = target_defl - cur_defl
        if "target_self_service_deflection_pct" not in overridden:
            uplift_pct = min(20.0, uplift_pct)
        deflected = int(round(effective_tickets * (uplift_pct / 100.0)))
        sav = deflected * effective_cpt * 0.85
        total_tickets_deflected += deflected
        _append_lever(
            "Self-Service & Request Automation",
            f"Raise self-service deflection from {cur_defl:g}% to {cur_defl + uplift_pct:g}% via catalog automation & virtual agent.",
            sav, "3-6 Months", "Low / Medium", {"projected_tickets_deflected": deflected},
        )

    # Lever 2: First-Contact Resolution (FCR) Shift-Left
    target_fcr = model["target_first_contact_resolution_pct"]
    cur_fcr = _extract_observed_metric_number(sd.get("first_contact_resolution_percentage"))
    if cur_fcr is not None and cur_fcr < target_fcr:
        fcr_gain = target_fcr - cur_fcr
        if "target_first_contact_resolution_pct" not in overridden:
            fcr_gain = min(15.0, fcr_gain)
        shifted_tickets = int(round(effective_tickets * 0.65 * (fcr_gain / 100.0)))
        sav = shifted_tickets * max(12.0, effective_cpt * 0.65)
        _append_lever(
            "Service Desk FCR & KCS Shift-Left",
            f"Lift First-Contact Resolution from {cur_fcr:g}% to {cur_fcr + fcr_gain:g}% via embedded KCS knowledge & L1 runbooks.",
            sav, "2-4 Months", "Low", {"projected_tickets_shifted": shifted_tickets},
        )

    # Lever 3: Proactive Problem Management (Repeat Incident Reduction)
    target_repeat = model["target_repeat_incident_pct"]
    cur_repeat = _extract_observed_metric_number(prb.get("repeat_incident_rate_percentage"))
    if cur_repeat is not None and cur_repeat > target_repeat:
        cut_pct = cur_repeat - target_repeat
        if "target_repeat_incident_pct" not in overridden:
            cut_pct = min(14.0, cut_pct * 0.65)
        eliminated = int(round(effective_tickets * 0.55 * (cut_pct / 100.0)))
        sav = eliminated * effective_cpt * 1.15
        total_tickets_deflected += eliminated
        _append_lever(
            "Problem Management & Root-Cause Elimination",
            f"Cut repeat incident rate from {cur_repeat:g}% toward {cur_repeat - cut_pct:.1f}% via proactive RCA & KEDB.",
            sav, "3-6 Months", "Medium", {"projected_tickets_eliminated": eliminated},
        )

    # Lever 4: Change Failure Rate (CFR) Reduction
    target_cfr = model["target_change_failure_rate_pct"]
    cur_cfr = _extract_observed_metric_number(chg.get("change_failure_rate_percentage"))
    if cur_cfr is not None and cur_cfr > target_cfr:
        cfr_drop = cur_cfr - target_cfr
        sav = effective_spend * min(0.08, (cfr_drop / 100.0) * 0.55)
        _append_lever(
            "Change Management & CI/CD Gates",
            f"Lower Change Failure Rate from {cur_cfr:g}% to {target_cfr:.1f}% via pre-approved standard changes & automated CI/CD risk gates.",
            sav, "3-9 Months", "Medium",
        )

    # Cap modeled expected efficiency recapture at 35% of baseline ops spend for realism
    max_cap = round(effective_spend * 0.35, 2)
    cap_applied = total_annual_savings > max_cap and total_annual_savings > 0
    if cap_applied:
        scale = max_cap / total_annual_savings
        for lv in simulated_levers:
            exp_v = round(lv["projected_annual_savings_expected"] * scale, 2)
            low_v = round(exp_v * 0.70, 2)
            high_v = round(exp_v * 1.30, 2)
            lv["projected_annual_savings"] = exp_v
            lv["projected_annual_savings_expected"] = exp_v
            lv["projected_annual_savings_low"] = low_v
            lv["projected_annual_savings_high"] = high_v
            lv["benefit_range_label"] = format_benefit_range(low_v, high_v)
        total_annual_savings = round(sum(lv["projected_annual_savings_expected"] for lv in simulated_levers), 2)
    else:
        total_annual_savings = round(total_annual_savings, 2)

    total_low = round(total_annual_savings * 0.70, 2)
    total_high = round(min(effective_spend * 0.42, total_annual_savings * 1.30), 2)
    efficiency_pct = round((total_annual_savings / effective_spend) * 100.0, 1) if effective_spend > 0 else 0.0
    eff_low_pct = round((total_low / effective_spend) * 100.0, 1) if effective_spend > 0 else 0.0
    eff_high_pct = round((total_high / effective_spend) * 100.0, 1) if effective_spend > 0 else 0.0

    monthly_spend = effective_spend / 12.0
    monthly_savings = total_annual_savings / 12.0

    ramps = [0.05, 0.12, 0.22, 0.34, 0.48, 0.62, 0.74, 0.84, 0.91, 0.96, 0.99, 1.00]
    trajectory: List[Dict[str, Any]] = []
    cum_sav = 0.0
    for m_idx, r_frac in enumerate(ramps, start=1):
        phase = "Phase 1: Quick Wins" if m_idx <= 3 else ("Phase 2: Foundations" if m_idx <= 6 else "Phase 3: Scale & Culture")
        m_sav = round(monthly_savings * r_frac, 2)
        cum_sav = round(cum_sav + m_sav, 2)
        trajectory.append({
            "month": m_idx,
            "phase": phase,
            "projected_monthly_ops_cost": round(monthly_spend - m_sav, 2),
            "monthly_savings_achieved": m_sav,
            "cumulative_savings": cum_sav,
        })

    p1_mttr = _extract_observed_metric_number(inc.get("p1_mttr_minutes"))
    result: Dict[str, Any] = {
        "status": "SUCCESS",
        "assumptions": {
            **model,
            "benefit_range_factors": "Low 0.70x | Expected 1.00x | High 1.30x",
            "savings_cap_pct_of_ops_spend": 35.0,
            "ops_spend_basis": ops_spend_basis,
            "ticket_volume_basis": ticket_volume_basis,
            "cost_per_ticket_basis": cost_per_ticket_basis,
        },
        "overridden_assumptions": overridden,
        "savings_cap_applied": cap_applied,
        "organization_name": org_name,
        "baseline_annual_ops_spend": round(effective_spend, 2),
        "baseline_annual_tickets": effective_tickets,
        "effective_cost_per_ticket": round(effective_cpt, 2),
        "current_p1_mttr_minutes": p1_mttr,
        "projected_annual_savings": total_annual_savings,
        "projected_annual_savings_low": total_low,
        "projected_annual_savings_expected": total_annual_savings,
        "projected_annual_savings_high": total_high,
        "projected_savings_range_label": format_benefit_range(total_low, total_high) if total_annual_savings > 0 else "$0/yr",
        "projected_efficiency_percentage": f"{efficiency_pct}%",
        "projected_efficiency_range": f"{eff_low_pct}% - {eff_high_pct}%",
        "projected_annual_tickets_deflected_or_eliminated": total_tickets_deflected,
        "simulated_levers": simulated_levers,
        "monthly_trajectory": trajectory,
        "total_first_year_cash_savings": cum_sav,
    }
    if not simulated_levers:
        result["note"] = (
            "No operational gap metrics (FCR %, self-service deflection %, repeat incident %, or CFR %) "
            "below target thresholds were captured yet; savings remain $0 until diagnostic inputs are provided."
        )
    return result
