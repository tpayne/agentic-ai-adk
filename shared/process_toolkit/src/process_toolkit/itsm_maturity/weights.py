"""Configurable Percentage Weighting Model for Vendor-Neutral ITSM Maturity Assessments (v2.0).

Supports:
- All 24 canonical ITSM practices (4 Domains x 6 Practices) normalized to 100.0%.
- All 4 domains automatically roll up from their constituent practices.
- All 8 Scorecard areas (SMM-001..SMM-008) normalize to 100.0%.
- Industry-specific presets:
  * `enterprise_default` — balanced enterprise baseline
  * `regulated_banking` — higher Change, GRC, Security, Continuity, Data & Reporting
  * `public_sector` — higher Governance, Supplier/SIAM, Auditability/GRC, Service Ownership
  * `healthcare` — higher SRE/Availability, Continuity/DR, Security & Access, Incident/MIM, Service Design/ORR
  * `saas_digital_native` — higher SRE, CI/CD Release, AI & Automation, Product Operating Model; lower traditional CAB
  * `high_velocity_devops` — alias/compatible preset aligned with digital/DevOps velocity
  * `equal` — equal unweighted share across all 24 practices
"""

from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .taxonomy import (
    DEFAULT_PRACTICE_WEIGHTS,
    DEFAULT_SCORECARD_AREA_WEIGHTS,
    DOMAIN_DISPLAY_NAMES,
    DOMAIN_TO_PRACTICES,
    ITSM_SCORECARD_AREAS,
    PRACTICE_ALIASES,
    SCORECARD_AREA_LABELS,
    _EQUAL_SCORECARD_AREA_WEIGHT,
    canonical_practice_lookup,
)


def _normalize_weights(raw: Mapping[str, float], keys: List[str]) -> Dict[str, float]:
    """Normalizes non-negative weights across `keys` so they sum to exactly 100.0."""
    cleaned: Dict[str, float] = {}
    for k in keys:
        try:
            v = float(raw.get(k, 0.0))
        except (TypeError, ValueError):
            v = 0.0
        if not math.isfinite(v):
            v = 0.0
        cleaned[k] = max(0.0, v)

    total = sum(cleaned.values())
    if total <= 0.0:
        eq = round(100.0 / len(keys), 2) if keys else 0.0
        out = {k: eq for k in keys}
        if keys:
            diff = round(100.0 - sum(out.values()), 2)
            out[keys[0]] = round(out[keys[0]] + diff, 2)
        return out

    out = {k: round((cleaned[k] / total) * 100.0, 2) for k in keys}
    diff = round(100.0 - sum(out.values()), 2)
    if abs(diff) > 0.0 and keys:
        max_k = max(keys, key=lambda x: out[x])
        out[max_k] = round(out[max_k] + diff, 2)
    return out


def _rollup_domain_weights(practice_weights: Mapping[str, float]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for d_key, practices in DOMAIN_TO_PRACTICES.items():
        out[d_key] = round(sum(float(practice_weights.get(p, 0.0)) for p in practices), 2)
    return out


def _rollup_scorecard_weights(practice_weights: Mapping[str, float]) -> Dict[str, float]:
    raw: Dict[str, float] = {}
    for area in ITSM_SCORECARD_AREAS:
        raw[area.id] = sum(float(practice_weights.get(p, 0.0)) for p in area.practice_names)
    return _normalize_weights(raw, list(DEFAULT_SCORECARD_AREA_WEIGHTS.keys()))


def _make_preset(
    name: str,
    rationale: str,
    practice_weights: Dict[str, float],
    scorecard_weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    norm_p = _normalize_weights(practice_weights, list(DEFAULT_PRACTICE_WEIGHTS.keys()))
    norm_d = _rollup_domain_weights(norm_p)
    norm_s = (
        _normalize_weights(scorecard_weights, list(DEFAULT_SCORECARD_AREA_WEIGHTS.keys()))
        if scorecard_weights
        else _rollup_scorecard_weights(norm_p)
    )
    return {
        "preset": name,
        "rationale": rationale,
        "practice_weights": norm_p,
        "domain_weights": norm_d,
        "scorecard_area_weights": norm_s,
    }


_SAAS_DIGITAL_WEIGHTS: Dict[str, float] = {
    "Service Strategy & Portfolio Governance": 3.0,
    "Service Ownership & Accountability": 4.5,
    "Service Catalog & Demand Management": 3.0,
    "Service Financial & Value Management": 3.0,
    "Governance, Risk & Compliance (GRC)": 2.0,
    "Product Operating Model, Workforce & Continual Improvement": 5.5,
    "Service Desk & Omnichannel Experience": 4.0,
    "Incident Management & Major Incident Response": 6.5,
    "Problem Management & Root-Cause Elimination": 4.5,
    "Request Fulfillment & Workflow Automation": 5.0,
    "Monitoring, Event Management & AIOps": 5.5,
    "AI & Automation Maturity in Service Operations": 6.5,
    "Service Design & Service Introduction (ORR)": 4.5,
    "Change Management & Risk Governance": 3.5,
    "Release & Deployment Management": 7.0,
    "Service Configuration, CMDB & Service Data Model": 4.0,
    "IT Asset Management (ITAM / HAM / SAM)": 2.0,
    "Knowledge Management & Shift-Left Deflection": 4.0,
    "Service Level & Experience Management (SLA / XLA / DEX)": 5.0,
    "SRE, Availability, Capacity & Reliability Engineering": 7.5,
    "Service Continuity & Disaster Recovery": 3.5,
    "ITSM Data, Analytics & Reporting Management": 4.0,
    "Supplier, SIAM & Vendor Ecosystem Management": 1.5,
    "Information Security & Access Operations": 3.5,
}


WEIGHTING_PRESETS: Dict[str, Dict[str, Any]] = {
    "enterprise_default": _make_preset(
        "enterprise_default",
        "Balanced enterprise IT Service Management weighting prioritizing operational stability (Operations 28%), transition & design discipline (25%), assurance, SRE & data insights (25%), and strategy, ownership & value (22%).",
        DEFAULT_PRACTICE_WEIGHTS,
        DEFAULT_SCORECARD_AREA_WEIGHTS,
    ),
    "regulated_banking": _make_preset(
        "regulated_banking",
        "Banking & Financial Services profile emphasizing Change Management, GRC & Audit controls, Security & Access Operations, Service Continuity & DR, CMDB accuracy, and governed ITSM Data & Reporting.",
        {
            "Service Strategy & Portfolio Governance": 3.0,
            "Service Ownership & Accountability": 4.5,
            "Service Catalog & Demand Management": 3.0,
            "Service Financial & Value Management": 3.0,
            "Governance, Risk & Compliance (GRC)": 6.5,
            "Product Operating Model, Workforce & Continual Improvement": 2.5,
            "Service Desk & Omnichannel Experience": 3.5,
            "Incident Management & Major Incident Response": 6.0,
            "Problem Management & Root-Cause Elimination": 4.5,
            "Request Fulfillment & Workflow Automation": 3.0,
            "Monitoring, Event Management & AIOps": 3.5,
            "AI & Automation Maturity in Service Operations": 1.5,
            "Service Design & Service Introduction (ORR)": 5.5,
            "Change Management & Risk Governance": 8.5,
            "Release & Deployment Management": 3.5,
            "Service Configuration, CMDB & Service Data Model": 6.0,
            "IT Asset Management (ITAM / HAM / SAM)": 3.5,
            "Knowledge Management & Shift-Left Deflection": 2.0,
            "Service Level & Experience Management (SLA / XLA / DEX)": 3.5,
            "SRE, Availability, Capacity & Reliability Engineering": 4.5,
            "Service Continuity & Disaster Recovery": 6.5,
            "ITSM Data, Analytics & Reporting Management": 4.5,
            "Supplier, SIAM & Vendor Ecosystem Management": 3.5,
            "Information Security & Access Operations": 6.0,
        },
    ),
    "public_sector": _make_preset(
        "public_sector",
        "Public Sector / Government profile emphasizing Governance, Auditability & GRC, Supplier / SIAM multi-vendor accountability, Service Ownership, Service Continuity, and transparent Data & Reporting.",
        {
            "Service Strategy & Portfolio Governance": 4.5,
            "Service Ownership & Accountability": 5.5,
            "Service Catalog & Demand Management": 4.0,
            "Service Financial & Value Management": 4.0,
            "Governance, Risk & Compliance (GRC)": 7.0,
            "Product Operating Model, Workforce & Continual Improvement": 3.0,
            "Service Desk & Omnichannel Experience": 4.5,
            "Incident Management & Major Incident Response": 5.0,
            "Problem Management & Root-Cause Elimination": 4.0,
            "Request Fulfillment & Workflow Automation": 4.0,
            "Monitoring, Event Management & AIOps": 2.5,
            "AI & Automation Maturity in Service Operations": 1.5,
            "Service Design & Service Introduction (ORR)": 5.0,
            "Change Management & Risk Governance": 6.0,
            "Release & Deployment Management": 2.5,
            "Service Configuration, CMDB & Service Data Model": 4.0,
            "IT Asset Management (ITAM / HAM / SAM)": 3.5,
            "Knowledge Management & Shift-Left Deflection": 2.5,
            "Service Level & Experience Management (SLA / XLA / DEX)": 4.0,
            "SRE, Availability, Capacity & Reliability Engineering": 3.0,
            "Service Continuity & Disaster Recovery": 5.0,
            "ITSM Data, Analytics & Reporting Management": 5.0,
            "Supplier, SIAM & Vendor Ecosystem Management": 6.5,
            "Information Security & Access Operations": 4.5,
        },
    ),
    "healthcare": _make_preset(
        "healthcare",
        "Healthcare & Life Sciences profile prioritizing clinical Availability & SRE, Service Continuity & DR, Information Security & Access Operations, Major Incident Response, and Service Design / ORR safety gates.",
        {
            "Service Strategy & Portfolio Governance": 3.0,
            "Service Ownership & Accountability": 4.5,
            "Service Catalog & Demand Management": 3.0,
            "Service Financial & Value Management": 2.5,
            "Governance, Risk & Compliance (GRC)": 5.5,
            "Product Operating Model, Workforce & Continual Improvement": 2.5,
            "Service Desk & Omnichannel Experience": 5.0,
            "Incident Management & Major Incident Response": 7.0,
            "Problem Management & Root-Cause Elimination": 4.5,
            "Request Fulfillment & Workflow Automation": 3.5,
            "Monitoring, Event Management & AIOps": 4.0,
            "AI & Automation Maturity in Service Operations": 1.5,
            "Service Design & Service Introduction (ORR)": 6.0,
            "Change Management & Risk Governance": 6.0,
            "Release & Deployment Management": 3.0,
            "Service Configuration, CMDB & Service Data Model": 4.5,
            "IT Asset Management (ITAM / HAM / SAM)": 3.0,
            "Knowledge Management & Shift-Left Deflection": 2.5,
            "Service Level & Experience Management (SLA / XLA / DEX)": 4.0,
            "SRE, Availability, Capacity & Reliability Engineering": 6.5,
            "Service Continuity & Disaster Recovery": 7.0,
            "ITSM Data, Analytics & Reporting Management": 4.0,
            "Supplier, SIAM & Vendor Ecosystem Management": 3.0,
            "Information Security & Access Operations": 6.5,
        },
    ),
    "saas_digital_native": _make_preset(
        "saas_digital_native",
        "SaaS / Digital Native profile emphasizing SRE & Reliability Engineering, CI/CD Release & Deployment, AI & Automation Maturity, Product Operating Model, and Request Automation while reducing traditional manual CAB weight.",
        _SAAS_DIGITAL_WEIGHTS,
    ),
    "high_velocity_devops": _make_preset(
        "high_velocity_devops",
        "High-velocity DevOps & SRE-aligned profile prioritizing SRE/SLO engineering, CI/CD Release & Deployment, AIOps & AI Automation, Product Operating Model, and self-service workflow automation.",
        _SAAS_DIGITAL_WEIGHTS,
    ),
    "equal": _make_preset(
        "equal",
        "Equal unweighted baseline giving every one of the 24 ITSM practices an identical ~4.17% share (normalized to 100.0%).",
        {p: round(100.0 / len(DEFAULT_PRACTICE_WEIGHTS), 4) for p in DEFAULT_PRACTICE_WEIGHTS},
        {k: _EQUAL_SCORECARD_AREA_WEIGHT for k in DEFAULT_SCORECARD_AREA_WEIGHTS},
    ),
}

PRESET_ALIASES: Dict[str, str] = {
    "default": "enterprise_default",
    "enterprise": "enterprise_default",
    "banking": "regulated_banking",
    "financial_services": "regulated_banking",
    "gov": "public_sector",
    "government": "public_sector",
    "health": "healthcare",
    "saas": "saas_digital_native",
    "digital_native": "saas_digital_native",
    "devops": "high_velocity_devops",
}


def resolve_preset_name(preset: Optional[str]) -> Optional[str]:
    key = str(preset or "").strip().lower().replace("-", "_").replace(" ", "_")
    if key in WEIGHTING_PRESETS:
        return key
    if key in PRESET_ALIASES:
        return PRESET_ALIASES[key]
    return None


def default_practice_weights_block(preset: str = "enterprise_default") -> Dict[str, Any]:
    """Returns a fresh normalized `practice_weights` JSON block for the requested preset."""
    canon = resolve_preset_name(preset) or "enterprise_default"
    p = WEIGHTING_PRESETS[canon]
    return {
        "weighting_method": "percentage_normalized",
        "preset": p["preset"],
        "is_custom": False,
        "is_scorecard_custom": False,
        "rationale": p["rationale"],
        "domain_weights": copy.deepcopy(p["domain_weights"]),
        "practice_weights": copy.deepcopy(p["practice_weights"]),
        "scorecard_area_weights": copy.deepcopy(p["scorecard_area_weights"]),
    }


def resolve_weights(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Resolves active percentage weights from `data['practice_weights']`, normalizing safely to 100.0%."""
    raw_block = (data or {}).get("practice_weights") if isinstance(data, dict) else None
    if not isinstance(raw_block, dict) or not raw_block:
        return default_practice_weights_block("enterprise_default")

    raw_preset = str(raw_block.get("preset") or "enterprise_default").strip().lower()
    canon_preset = resolve_preset_name(raw_preset)
    base = default_practice_weights_block(canon_preset or "enterprise_default")

    lookup = canonical_practice_lookup()
    raw_pw = raw_block.get("practice_weights")
    if isinstance(raw_pw, dict) and raw_pw:
        merged_pw = dict(base["practice_weights"])
        for k, v in raw_pw.items():
            canon = lookup.get(str(k).strip().lower())
            if canon:
                try:
                    vf = float(v)
                    if math.isfinite(vf):
                        merged_pw[canon] = max(0.0, vf)
                except (TypeError, ValueError):
                    pass
        base["practice_weights"] = _normalize_weights(merged_pw, list(DEFAULT_PRACTICE_WEIGHTS.keys()))
        base["domain_weights"] = _rollup_domain_weights(base["practice_weights"])
        base["scorecard_area_weights"] = _rollup_scorecard_weights(base["practice_weights"])

    raw_sc = raw_block.get("scorecard_area_weights")
    if isinstance(raw_sc, dict) and raw_sc and raw_block.get("is_scorecard_custom"):
        merged_sc = dict(base["scorecard_area_weights"])
        for k, v in raw_sc.items():
            if k in DEFAULT_SCORECARD_AREA_WEIGHTS:
                try:
                    vf = float(v)
                    if math.isfinite(vf):
                        merged_sc[k] = max(0.0, vf)
                except (TypeError, ValueError):
                    pass
        base["scorecard_area_weights"] = _normalize_weights(merged_sc, list(DEFAULT_SCORECARD_AREA_WEIGHTS.keys()))

    if raw_block.get("rationale"):
        base["rationale"] = str(raw_block["rationale"])
    if "is_custom" in raw_block:
        base["is_custom"] = bool(raw_block["is_custom"])
    if "is_scorecard_custom" in raw_block:
        base["is_scorecard_custom"] = bool(raw_block["is_scorecard_custom"])
    if raw_preset:
        base["preset"] = canon_preset or raw_preset
    return base


def compute_weighted_average(pairs: List[Tuple[float, float]]) -> Optional[float]:
    """Computes weighted average of `(score, weight)` pairs, returning None if no valid pairs."""
    valid: List[Tuple[float, float]] = []
    for s, w in pairs:
        if s is None or isinstance(s, bool):
            continue
        try:
            sf = float(s)
            wf = float(w)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(sf) or not math.isfinite(wf):
            continue
        valid.append((sf, max(0.0, wf)))
    if not valid:
        return None
    w_sum = sum(w for _, w in valid)
    if w_sum <= 0.0:
        return round(sum(s for s, _ in valid) / len(valid), 2)
    return round(sum(s * w for s, w in valid) / w_sum, 2)


def apply_weight_updates(
    data: Dict[str, Any],
    *,
    preset: Optional[str] = None,
    practice_updates: Optional[Mapping[str, float]] = None,
    domain_updates: Optional[Mapping[str, float]] = None,
    scorecard_updates: Optional[Mapping[str, float]] = None,
    rationale: Optional[str] = None,
) -> Dict[str, Any]:
    """Applies preset or custom percentage weight updates to `data['practice_weights']`."""
    canon_preset = resolve_preset_name(preset)
    if canon_preset:
        current = default_practice_weights_block(canon_preset)
    else:
        current = resolve_weights(data)

    modified = False
    lookup = canonical_practice_lookup()

    if domain_updates:
        pw = dict(current["practice_weights"])
        for dom_key, target_dom_w in domain_updates.items():
            if dom_key not in DOMAIN_TO_PRACTICES:
                continue
            practices = DOMAIN_TO_PRACTICES[dom_key]
            cur_dom_sum = sum(pw.get(p, 0.0) for p in practices)
            try:
                t_w = float(target_dom_w)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(t_w):
                continue
            t_w = max(0.0, t_w)
            if cur_dom_sum > 0:
                scale = t_w / cur_dom_sum
                for p in practices:
                    pw[p] = round(pw[p] * scale, 4)
            else:
                share = t_w / len(practices)
                for p in practices:
                    pw[p] = round(share, 4)
            modified = True
        current["practice_weights"] = _normalize_weights(pw, list(DEFAULT_PRACTICE_WEIGHTS.keys()))
        current["domain_weights"] = _rollup_domain_weights(current["practice_weights"])
        if not current.get("is_scorecard_custom"):
            current["scorecard_area_weights"] = _rollup_scorecard_weights(current["practice_weights"])

    if practice_updates:
        pw = dict(current["practice_weights"])
        for k, v in practice_updates.items():
            canon = lookup.get(str(k).strip().lower())
            if canon:
                try:
                    vf = float(v)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(vf):
                    continue
                pw[canon] = max(0.0, vf)
                modified = True
        current["practice_weights"] = _normalize_weights(pw, list(DEFAULT_PRACTICE_WEIGHTS.keys()))
        current["domain_weights"] = _rollup_domain_weights(current["practice_weights"])
        if not current.get("is_scorecard_custom"):
            current["scorecard_area_weights"] = _rollup_scorecard_weights(current["practice_weights"])

    if scorecard_updates:
        sc = dict(current["scorecard_area_weights"])
        for k, v in scorecard_updates.items():
            if k in DEFAULT_SCORECARD_AREA_WEIGHTS:
                try:
                    vf = float(v)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(vf):
                    continue
                sc[k] = max(0.0, vf)
                modified = True
        current["scorecard_area_weights"] = _normalize_weights(sc, list(DEFAULT_SCORECARD_AREA_WEIGHTS.keys()))
        current["is_scorecard_custom"] = True

    if modified:
        current["is_custom"] = True
        current["preset"] = "custom"
    if rationale:
        current["rationale"] = rationale

    data["practice_weights"] = current
    return current


def format_weights_summary_note(resolved: Mapping[str, Any]) -> str:
    """Human-readable one-line weighting summary for Word reports and PowerPoint slides."""
    preset = str(resolved.get("preset") or "enterprise_default")
    dw = resolved.get("domain_weights") or {}
    parts = [
        f"{DOMAIN_DISPLAY_NAMES.get(dk, dk)} {float(dw.get(dk, 0.0)):.0f}%"
        for dk in DOMAIN_TO_PRACTICES
    ]
    return f"Weighting Profile: {preset} ({', '.join(parts)})"


# Backward-compatible alias used by docgen & update modules
format_domain_weights_note = format_weights_summary_note


# ==============================================================================
# INDUSTRY PROFILE POLICIES (ITEM 4: WEIGHTS + TARGETS + RISKS + RECOMMENDATIONS)
# ==============================================================================

INDUSTRY_PROFILE_POLICIES: Dict[str, Dict[str, Any]] = {
    "enterprise_default": {
        "display_name": "Enterprise Default",
        "target_overrides": {},
        "risk_priority_practices": ("2.2", "3.1", "3.2", "3.4", "2.3"),
        "recommendation_focus_practices": ("3.2", "3.1", "3.4", "2.4", "3.6", "2.3"),
        "risk_severity_threshold": 2.3,
        "profile_guidance": "Balanced enterprise targets (~3.8–4.0) prioritizing Change stability, ORR, CMDB accuracy, and shift-left Service Desk deflection.",
        "regulatory_recommendations": (),
    },
    "regulated_banking": {
        "display_name": "Banking & Financial Services",
        "target_overrides": {
            "1.5": 4.5,  # GRC
            "3.2": 4.4,  # Change Management
            "4.3": 4.4,  # Service Continuity & DR
            "4.6": 4.5,  # Security & Access Ops
            "3.4": 4.2,  # CMDB & Service Data Model
            "3.1": 4.2,  # Service Design & ORR
            "4.4": 4.2,  # ITSM Data & Reporting
        },
        "risk_priority_practices": ("1.5", "3.2", "4.3", "4.6", "3.4", "3.1"),
        "recommendation_focus_practices": ("1.5", "3.2", "4.6", "4.3", "3.4", "4.4"),
        "risk_severity_threshold": 2.8,
        "profile_guidance": "Raises target maturity (4.2–4.5), risk escalation sensitivity, and recommendation priority on GRC, Change Controls, Security/Access, Continuity/DR, and CMDB auditability.",
        "regulatory_recommendations": (
            "Implement automated Segregation of Duties (SoD) and immutable audit trails across CI/CD Change approvals to support general IT control readiness (e.g., SOX / DORA / FFIEC alignment; advisory guidance only — not a regulatory compliance attestation).",
            "Execute bi-annual live DR and operational resilience failover tests with auditable RTO/RPO evidence for Tier-0 payment and core financial services.",
            "Automate continuous privileged access recertification and HR-to-IdP Joiner-Mover-Leaver de-provisioning within 24 hours.",
        ),
    },
    "public_sector": {
        "display_name": "Public Sector / Government",
        "target_overrides": {
            "1.5": 4.4,  # GRC
            "4.5": 4.3,  # Supplier / SIAM
            "1.2": 4.2,  # Service Ownership
            "1.1": 4.1,  # Strategy & Portfolio
            "4.4": 4.2,  # Data & Reporting
            "4.3": 4.2,  # Continuity & DR
        },
        "risk_priority_practices": ("1.5", "4.5", "1.2", "4.4", "3.2", "4.3"),
        "recommendation_focus_practices": ("1.5", "4.5", "1.2", "4.4", "3.1"),
        "risk_severity_threshold": 2.6,
        "profile_guidance": "Raises targets and risk escalation for Auditability/GRC, multi-vendor SIAM governance, named Service Ownership, and transparent Data & Reporting.",
        "regulatory_recommendations": (
            "Enforce SIAM eBonding and contractual Underpinning Contract (UC) SLA verification across all external system integrators.",
            "Publish transparent public-auditability KPI packs with named agency Service Owners and automated GRC control evidence.",
        ),
    },
    "healthcare": {
        "display_name": "Healthcare & Life Sciences",
        "target_overrides": {
            "2.2": 4.5,  # Incident & MIM
            "4.2": 4.4,  # SRE & Availability
            "4.3": 4.5,  # Continuity & DR
            "4.6": 4.5,  # Security & Access Ops
            "3.1": 4.3,  # Service Design & ORR
            "1.5": 4.3,  # GRC
        },
        "risk_priority_practices": ("2.2", "4.2", "4.3", "4.6", "3.1", "1.5"),
        "recommendation_focus_practices": ("2.2", "4.3", "4.6", "4.2", "3.1"),
        "risk_severity_threshold": 2.8,
        "profile_guidance": "Raises clinical-safety targets (4.3–4.5) and escalates risk ratings on Major Incident recovery, Availability/SRE, Continuity/DR, Security/Access, and ORR release safety.",
        "regulatory_recommendations": (
            "Establish clinical-safety Operational Readiness Reviews (ORR) and low-downtime release verification for EHR and patient-care systems.",
            "Implement automated access provisioning, immutable audit logging, and semi-annual clinical failover drills to support healthcare privacy and security readiness (advisory guidance only — not a HIPAA compliance attestation).",
        ),
    },
    "saas_digital_native": {
        "display_name": "SaaS / Digital Native",
        "target_overrides": {
            "4.2": 4.5,  # SRE & Reliability
            "3.3": 4.5,  # Release & CI/CD
            "2.5": 4.3,  # Monitoring & Observability
            "2.6": 4.3,  # AI & Automation
            "1.6": 4.2,  # Product Operating Model
            "3.2": 3.8,  # Lightweight automated change (lower traditional CAB)
            "4.5": 3.3,  # Lower traditional MSP SIAM emphasis
        },
        "risk_priority_practices": ("4.2", "3.3", "2.5", "2.2", "2.6", "1.6"),
        "recommendation_focus_practices": ("4.2", "3.3", "2.5", "2.6", "1.6", "2.4"),
        "risk_severity_threshold": 2.6,
        "profile_guidance": "Raises targets and recommendation priority for SRE/Error Budgets, CI/CD Release automation, Observability/AIOps, AI Operations, and Product Operating Model while relaxing traditional CAB targets.",
        "regulatory_recommendations": (
            "Replace manual CAB gates with automated CI/CD policy-as-code checks, canary rollouts, and SLO error-budget release freezes.",
            "Instrument governed AI incident triage and self-healing runbooks aligned to product engineering squads.",
        ),
    },
    "high_velocity_devops": {
        "display_name": "High-Velocity DevOps & SRE",
        "target_overrides": {
            "4.2": 4.5,
            "3.3": 4.5,
            "2.5": 4.3,
            "2.6": 4.2,
            "1.6": 4.2,
            "3.2": 3.8,
        },
        "risk_priority_practices": ("4.2", "3.3", "2.5", "2.2", "3.2"),
        "recommendation_focus_practices": ("4.2", "3.3", "2.5", "2.6", "1.6"),
        "risk_severity_threshold": 2.6,
        "profile_guidance": "Emphasizes SRE reliability, CI/CD release velocity, automated policy-as-code change gates, and observability.",
        "regulatory_recommendations": (
            "Automate progressive delivery (blue/green & canary) with telemetry-driven automated rollback and SLO error budgets.",
        ),
    },
    "equal": {
        "display_name": "Equal / Unweighted Baseline",
        "target_overrides": {},
        "risk_priority_practices": (),
        "recommendation_focus_practices": (),
        "risk_severity_threshold": 2.3,
        "profile_guidance": "Uniform ~4.17% weighting and neutral target/risk calibration across all 24 practices.",
        "regulatory_recommendations": (),
    },
}


def resolve_industry_profile(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Resolves the complete Industry Profile policy (weights, target overrides,
    risk escalation rules, and recommendation focus) for the active preset."""
    resolved_w = resolve_weights(data)
    preset = str(resolved_w.get("preset") or "enterprise_default")
    canon = resolve_preset_name(preset) or "enterprise_default"
    policy = INDUSTRY_PROFILE_POLICIES.get(canon, INDUSTRY_PROFILE_POLICIES["enterprise_default"])
    return {
        "preset": preset,
        "canonical_profile": canon,
        "display_name": policy["display_name"],
        "target_overrides": dict(policy["target_overrides"]),
        "risk_priority_practices": tuple(policy["risk_priority_practices"]),
        "recommendation_focus_practices": tuple(policy["recommendation_focus_practices"]),
        "risk_severity_threshold": float(policy["risk_severity_threshold"]),
        "profile_guidance": policy["profile_guidance"],
        "regulatory_recommendations": tuple(policy.get("regulatory_recommendations") or ()),
        "weights": resolved_w,
    }
