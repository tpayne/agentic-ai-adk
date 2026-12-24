"""Quantitative Cybersecurity Risk-Reduction & SOC Efficiency Simulator (Low / Expected / High)
with 12-Month Phased Trajectory for C2M2 v2.1 and NIST CSF 2.0 Assessments.

Models strictly from captured baseline spend / cyber risk exposure and observed operational
security KPIs (zero fabrication), reporting defensible Low (0.70x) / Expected (1.00x) /
High (1.30x) ranges and supporting what-if assumption overrides without mutating saved data.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

from process_toolkit.assessment.what_if import invalid_assumptions_result, resolve_assumptions

from .json_store import load_master_json
from .spec import CyberFrameworkSpec
from .validation import get_captured_organization_name, parse_numeric_kpi


def format_benefit_range(low_usd: float, high_usd: float) -> str:
    """Formats a defensible executive risk-reduction / efficiency range (e.g. '$400K - $800K/yr')."""
    def _fmt(val: float) -> str:
        if val >= 995_000:
            millions = f"{val / 1_000_000:.2f}".rstrip("0").rstrip(".")
            return f"${millions}M"
        if val >= 100_000:
            return f"${round(val / 10_000) * 10}K"
        if val >= 10_000:
            return f"${round(val / 1_000)}K"
        return f"${round(val / 1_000) * 1_000:,}" if val >= 1_000 else f"${round(val):,}"

    return f"{_fmt(min(low_usd, high_usd))} - {_fmt(max(low_usd, high_usd))}/yr"


def parse_money_to_usd(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(float(val)) and float(val) >= 0 else None
    s = str(val).strip()
    if not s:
        return None
    m = re.search(r"\$?\s*([\d,]+(?:\.\d+)?)\s*(billion|bn|b|million|mn|m|thousand|k)?\b", s, re.IGNORECASE)
    if not m:
        return None
    try:
        num = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    unit = (m.group(2) or "").lower()
    mult = 1.0
    if unit in ("billion", "bn", "b"):
        mult = 1_000_000_000.0
    elif unit in ("million", "mn", "m"):
        mult = 1_000_000.0
    elif unit in ("thousand", "k"):
        mult = 1_000.0
    out = num * mult
    return round(out, 2) if math.isfinite(out) and out >= 0 else None


def parse_incident_count(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return int(round(val)) if math.isfinite(float(val)) and float(val) > 0 else None
    s = str(val).strip()
    if not s:
        return None
    m = re.search(r"([\d,]+(?:\.\d+)?)\s*(k|thousand|m|million)?", s, re.IGNORECASE)
    if not m:
        return None
    try:
        num = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    unit = (m.group(2) or "").lower()
    if unit in ("k", "thousand"):
        num *= 1_000.0
    elif unit in ("m", "million"):
        num *= 1_000_000.0
    return int(round(num)) if num > 0 else None


DEFAULT_CYBER_ASSUMPTIONS: Dict[str, float] = {
    "target_critical_vuln_patch_sla_pct": 95.0,
    "target_mfa_coverage_pct": 99.0,
    "target_edr_siem_coverage_pct": 96.0,
    "target_backup_recovery_pass_pct": 98.0,
}

_FALLBACK_COST_PER_INCIDENT_USD = 8_500.0


def _lookup_kpi(spec: CyberFrameworkSpec, data: Dict[str, Any], field: str) -> Optional[float]:
    op = data.get("operational_kpis") if isinstance(data.get("operational_kpis"), dict) else {}
    v = parse_numeric_kpi(op.get(field))
    if v is not None:
        return v
    domains = data.get(spec.domains_key) if isinstance(data.get(spec.domains_key), dict) else {}
    for dv in domains.values():
        if isinstance(dv, dict):
            v = parse_numeric_kpi(dv.get(field))
            if v is not None:
                return v
    return None


def simulate_cyber_impact(
    spec: CyberFrameworkSpec,
    data: Optional[Dict[str, Any]] = None,
    assumptions: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Simulates cybersecurity risk-exposure reduction & SOC operational efficiency from captured
    assessment metrics using Low (0.70x) / Expected (1.00x) / High (1.30x) ranges."""
    model, overridden, problems = resolve_assumptions(DEFAULT_CYBER_ASSUMPTIONS, assumptions)
    if problems:
        return invalid_assumptions_result(problems, DEFAULT_CYBER_ASSUMPTIONS)

    if data is None:
        data = load_master_json(spec)

    exec_sum = data.get("executive_summary") or {}
    org_name = get_captured_organization_name(data)

    typed_spend = exec_sum.get("annual_security_spend_usd")
    annual_sec_spend = (
        float(typed_spend)
        if isinstance(typed_spend, (int, float)) and not isinstance(typed_spend, bool) and math.isfinite(typed_spend) and typed_spend > 0
        else (parse_money_to_usd(exec_sum.get("annual_security_spend_estimate")) or 0.0)
    )

    typed_ale = exec_sum.get("annual_cyber_risk_exposure_usd")
    annual_ale = (
        float(typed_ale)
        if isinstance(typed_ale, (int, float)) and not isinstance(typed_ale, bool) and math.isfinite(typed_ale) and typed_ale > 0
        else (parse_money_to_usd(exec_sum.get("annual_cyber_risk_exposure_estimate")) or 0.0)
    )

    typed_inc = exec_sum.get("annual_security_incidents_count")
    annual_incidents = (
        int(round(typed_inc))
        if isinstance(typed_inc, (int, float)) and not isinstance(typed_inc, bool) and math.isfinite(typed_inc) and typed_inc > 0
        else (parse_incident_count(exec_sum.get("annual_security_incidents")) or 0)
    )

    missing: List[str] = []
    if not org_name:
        missing.append("organization name (document_metadata.organization_name)")
    if annual_sec_spend <= 0.0 and annual_ale <= 0.0 and annual_incidents <= 0:
        missing.append(
            "cybersecurity baseline (executive_summary.annual_security_spend_estimate, "
            "annual_cyber_risk_exposure_estimate, or annual_security_incidents)"
        )
    if missing:
        return {
            "status": "INSUFFICIENT_DATA",
            "error": f"Cannot run {spec.display_name} simulation: {', '.join(missing)} information must be provided.",
            "missing_fields": missing,
        }

    # Effective modeled risk & operations base
    effective_spend = (
        annual_sec_spend
        if annual_sec_spend > 0
        else (round(annual_incidents * _FALLBACK_COST_PER_INCIDENT_USD, 2) if annual_incidents > 0 else round(annual_ale * 0.45, 2))
    )
    effective_exposure = annual_ale if annual_ale > 0 else round(effective_spend * 1.4, 2)
    spend_basis = "captured" if annual_sec_spend > 0 else "derived (from incident volume or cyber exposure)"
    exposure_basis = "captured" if annual_ale > 0 else "derived (1.4x annual security spend; illustrative ALE)"

    simulated_levers: List[Dict[str, Any]] = []
    total_annual_benefit = 0.0

    def _append_lever(category: str, action: str, exp_usd: float, payback: str, difficulty: str) -> None:
        nonlocal total_annual_benefit
        ev = round(exp_usd, 2)
        lv = round(ev * 0.70, 2)
        hv = round(ev * 1.30, 2)
        total_annual_benefit += ev
        simulated_levers.append({
            "category": category,
            "action": action,
            "projected_annual_savings": ev,
            "projected_annual_savings_low": lv,
            "projected_annual_savings_expected": ev,
            "projected_annual_savings_high": hv,
            "benefit_range_label": format_benefit_range(lv, hv),
            "payback_period": payback,
            "difficulty": difficulty,
        })

    # Lever 1: Critical Vulnerability Remediation SLA Automation
    cur_vuln = _lookup_kpi(spec, data, "critical_vuln_patch_sla_percentage")
    tgt_vuln = model["target_critical_vuln_patch_sla_pct"]
    if cur_vuln is not None and cur_vuln < tgt_vuln:
        gap = tgt_vuln - cur_vuln
        if "target_critical_vuln_patch_sla_pct" not in overridden:
            gap = min(25.0, gap)
        val = effective_exposure * min(0.14, (gap / 100.0) * 0.42)
        _append_lever(
            "Vulnerability & Patch Automation",
            f"Raise critical vulnerability SLA remediation from {cur_vuln:g}% to {cur_vuln + gap:g}% via risk-based automated patching.",
            val,
            "3-6 Months",
            "Medium",
        )

    # Lever 2: Identity & MFA / PAM Hardening
    cur_mfa = _lookup_kpi(spec, data, "mfa_coverage_percentage")
    tgt_mfa = model["target_mfa_coverage_pct"]
    if cur_mfa is not None and cur_mfa < tgt_mfa:
        gap = tgt_mfa - cur_mfa
        if "target_mfa_coverage_pct" not in overridden:
            gap = min(25.0, gap)
        val = effective_exposure * min(0.16, (gap / 100.0) * 0.50)
        _append_lever(
            "Identity, MFA & Privileged Access Hardening",
            f"Expand phishing-resistant MFA coverage from {cur_mfa:g}% to {cur_mfa + gap:g}% and vault privileged accounts in PAM.",
            val,
            "2-4 Months",
            "Low / Medium",
        )

    # Lever 3: EDR & SIEM Telemetry + SOC Containment Acceleration
    cur_edr = _lookup_kpi(spec, data, "edr_siem_asset_coverage_percentage")
    tgt_edr = model["target_edr_siem_coverage_pct"]
    if cur_edr is not None and cur_edr < tgt_edr:
        gap = tgt_edr - cur_edr
        if "target_edr_siem_coverage_pct" not in overridden:
            gap = min(25.0, gap)
        val = (effective_exposure * 0.6 + effective_spend * 0.4) * min(0.14, (gap / 100.0) * 0.40)
        _append_lever(
            "Detection, EDR/SIEM & SOAR Containment",
            f"Lift EDR/SIEM asset coverage from {cur_edr:g}% to {cur_edr + gap:g}% with automated SOAR containment playbooks.",
            val,
            "3-6 Months",
            "Medium",
        )

    # Lever 4: Immutable Backup & Cyber Recovery Readiness
    cur_bkp = _lookup_kpi(spec, data, "backup_recovery_test_success_percentage")
    tgt_bkp = model["target_backup_recovery_pass_pct"]
    if cur_bkp is not None and cur_bkp < tgt_bkp:
        gap = tgt_bkp - cur_bkp
        if "target_backup_recovery_pass_pct" not in overridden:
            gap = min(25.0, gap)
        val = effective_exposure * min(0.12, (gap / 100.0) * 0.38)
        _append_lever(
            "Cyber Recovery & Immutable Backup Assurance",
            f"Improve tested immutable backup recovery pass rate from {cur_bkp:g}% to {cur_bkp + gap:g}% to compress ransomware downtime.",
            val,
            "3-9 Months",
            "Medium",
        )

    # Cap total expected modeled annual benefit at 40% of effective cyber exposure for realism
    max_cap = round(effective_exposure * 0.40, 2)
    cap_applied = total_annual_benefit > max_cap and total_annual_benefit > 0
    if cap_applied:
        scale = max_cap / total_annual_benefit
        for lv in simulated_levers:
            ev = round(lv["projected_annual_savings_expected"] * scale, 2)
            lo = round(ev * 0.70, 2)
            hi = round(ev * 1.30, 2)
            lv["projected_annual_savings"] = ev
            lv["projected_annual_savings_expected"] = ev
            lv["projected_annual_savings_low"] = lo
            lv["projected_annual_savings_high"] = hi
            lv["benefit_range_label"] = format_benefit_range(lo, hi)
        total_annual_benefit = round(sum(lv["projected_annual_savings_expected"] for lv in simulated_levers), 2)
    else:
        total_annual_benefit = round(total_annual_benefit, 2)

    total_low = round(total_annual_benefit * 0.70, 2)
    total_high = round(min(effective_exposure * 0.50, total_annual_benefit * 1.30), 2)
    red_pct = round((total_annual_benefit / effective_exposure) * 100.0, 1) if effective_exposure > 0 else 0.0
    red_low_pct = round((total_low / effective_exposure) * 100.0, 1) if effective_exposure > 0 else 0.0
    red_high_pct = round((total_high / effective_exposure) * 100.0, 1) if effective_exposure > 0 else 0.0

    monthly_exposure = effective_exposure / 12.0
    monthly_benefit = total_annual_benefit / 12.0
    ramps = [0.05, 0.12, 0.22, 0.34, 0.48, 0.62, 0.74, 0.84, 0.91, 0.96, 0.99, 1.00]
    trajectory: List[Dict[str, Any]] = []
    cum_benefit = 0.0
    for m_idx, r_frac in enumerate(ramps, start=1):
        phase = (
            "Phase 1: Quick Wins"
            if m_idx <= 3
            else ("Phase 2: Core Control Foundations" if m_idx <= 6 else "Phase 3: Resilient Operations")
        )
        m_ben = round(monthly_benefit * r_frac, 2)
        cum_benefit = round(cum_benefit + m_ben, 2)
        trajectory.append({
            "month": m_idx,
            "phase": phase,
            "projected_monthly_risk_exposure": round(monthly_exposure - m_ben, 2),
            "monthly_risk_reduction_achieved": m_ben,
            "cumulative_risk_reduction": cum_benefit,
        })

    result: Dict[str, Any] = {
        "status": "SUCCESS",
        "framework": spec.display_name,
        "assumptions": {
            **model,
            "benefit_range_factors": "Low 0.70x | Expected 1.00x | High 1.30x",
            "risk_reduction_cap_pct": 40.0,
            "security_spend_basis": spend_basis,
            "risk_exposure_basis": exposure_basis,
        },
        "overridden_assumptions": overridden,
        "cap_applied": cap_applied,
        "organization_name": org_name,
        "baseline_annual_security_spend": round(effective_spend, 2),
        "baseline_annual_cyber_risk_exposure": round(effective_exposure, 2),
        "baseline_annual_incidents": annual_incidents,
        "current_mttd_hours": _lookup_kpi(spec, data, "mttd_hours"),
        "current_mttr_containment_hours": _lookup_kpi(spec, data, "mttr_containment_hours"),
        "projected_annual_risk_reduction": total_annual_benefit,
        "projected_annual_risk_reduction_low": total_low,
        "projected_annual_risk_reduction_expected": total_annual_benefit,
        "projected_annual_risk_reduction_high": total_high,
        "projected_benefit_range_label": format_benefit_range(total_low, total_high) if total_annual_benefit > 0 else "$0/yr",
        "projected_risk_reduction_percentage": f"{red_pct}%",
        "projected_risk_reduction_range": f"{red_low_pct}% - {red_high_pct}%",
        "simulated_levers": simulated_levers,
        "monthly_trajectory": trajectory,
        "total_first_year_risk_reduction": cum_benefit,
    }
    if not simulated_levers:
        result["note"] = (
            "No cybersecurity gap KPIs (Critical Vuln Patch SLA %, MFA %, EDR/SIEM %, or Backup Recovery %) "
            "below target thresholds were captured yet; modeled risk reduction remains $0 until diagnostic inputs are provided."
        )
    return result
