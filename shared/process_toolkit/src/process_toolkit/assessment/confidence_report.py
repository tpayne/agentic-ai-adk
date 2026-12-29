"""Unified deterministic Assessment Confidence, Assumptions & Evidence Gaps engine.

Produces a consistent, zero-fabrication confidence analysis across all four
maturity assessment frameworks (``finops``, ``itsm_maturity``, ``c2m2``,
``nist_csf``):

- **Current confidence level & why** (score, band, evidence count, scope/KPI
  grounding, and concrete data-backed rationale bullets).
- **Assumptions made during the assessment** (assessor-recorded assumptions,
  run-specific derived assumptions such as inherited domain ratings, partial
  scope weight normalization, deferred 'Not known' interview topics, and
  framework methodology assumptions).
- **Gaps to increase confidence & resulting confidence level** (up to 5
  prioritized verification actions with exact integer-point uplift summing
  cleanly to ``projected - current`` and monotonic resulting confidence levels).

Consumed by:
- Word (.docx) builders (`finops_sections`, `itsm_maturity_sections`,
  `cyber_maturity/docgen_sections`)
- PowerPoint (.pptx) builders (`presentation`, `cyber_maturity/deck`)
- REST API (`GET /artifacts/<name>/confidence`) and WebClient UI
- Consultant agents & MCP server (`get_assessment_confidence_report`)
"""

from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Optional, Tuple


SCHEMA_ALIASES: Dict[str, str] = {
    "finops": "finops",
    "finops_assessment": "finops",
    "itsm_maturity": "itsm_maturity",
    "smm": "itsm_maturity",
    "itsm_assessment": "itsm_maturity",
    "c2m2": "c2m2",
    "c2m2_maturity": "c2m2",
    "c2m2_assessment": "c2m2",
    "cyber_c2m2": "c2m2",
    "nist_csf": "nist_csf",
    "nist_csf_2": "nist_csf",
    "nist_csf_2_0": "nist_csf",
    "nist_csf_maturity": "nist_csf",
    "csf": "nist_csf",
    "csf_2": "nist_csf",
    "nist_csf_assessment": "nist_csf",
}

FRAMEWORK_LABELS: Dict[str, str] = {
    "finops": "FinOps Maturity Assessment",
    "itsm_maturity": "ITSM Maturity Assessment",
    "c2m2": "C2M2 v2.1 Cybersecurity Maturity Assessment",
    "nist_csf": "NIST CSF 2.0 Cybersecurity Maturity Assessment",
}

_MAX_GAPS = 5
_MAX_ASSUMPTIONS = 8


def resolve_assessment_schema_type(name: str) -> Optional[str]:
    """Maps a canonical name or alias to one of the four assessment schemas, or None."""
    key = str(name or "").strip().lower().replace("-", "_").replace(" ", "_")
    return SCHEMA_ALIASES.get(key)


def confidence_label_for_pct(pct: float, schema_type: str = "") -> str:
    """Maps a 0–100 confidence percentage to its canonical band label."""
    medium_floor = 60.0 if schema_type == "itsm_maturity" else 55.0
    if pct >= 80.0:
        return "High"
    if pct >= medium_floor:
        return "Medium"
    if pct >= 35.0:
        return "Low"
    return "Assumed"


def _has_value(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    if isinstance(val, (int, float)):
        return True
    if isinstance(val, str):
        cleaned = val.strip().lower()
        return bool(cleaned) and cleaned not in (
            "", "n/a", "na", "none", "null", "tbd", "not captured", "unknown", "—", "-"
        )
    if isinstance(val, (list, tuple, set)):
        return any(_has_value(x) for x in val)
    if isinstance(val, dict):
        return any(_has_value(v) for v in val.values())
    return False


def _clean_text(val: Any) -> str:
    return " ".join(str(val or "").strip().split())


def _number(val: Any) -> float:
    """A saved figure as a number; 0 for text, a missing value or NaN."""
    try:
        number = float(val)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _md_cell(val: Any) -> str:
    """Text for one Markdown table cell: a "|" in it would start another column."""
    return _clean_text(val).replace("|", "\\|")


def _extract_custom_assumptions(data: Dict[str, Any]) -> List[Dict[str, str]]:
    """Extracts any explicitly recorded assumptions from the assessment JSON."""
    out: List[Dict[str, str]] = []
    seen: set = set()

    def _add(category: str, text: str, impact: str = "") -> None:
        cleaned = _clean_text(text)
        if not cleaned or not _has_value(cleaned):
            return
        sig = cleaned.lower()
        if sig in seen:
            return
        seen.add(sig)
        out.append({
            "category": _clean_text(category) or "Assessment Assumption",
            "assumption": cleaned,
            "impact": _clean_text(impact) or "Shapes interpretation of scores and recommendations until verified.",
        })

    def _add_item(default_category: str, item: Any) -> None:
        if isinstance(item, dict):
            _add(
                str(item.get("category") or default_category),
                str(item.get("assumption") or item.get("text") or item.get("description") or item.get("limitation") or ""),
                str(item.get("impact") or ""),
            )
        elif isinstance(item, (list, tuple)):
            for sub in item:
                _add_item(default_category, sub)
        else:
            _add(default_category, str(item))

    # 1. Explicit assessment_confidence.assumptions
    ac = data.get("assessment_confidence")
    if isinstance(ac, dict) and ac.get("assumptions"):
        _add_item("Assessor Assumption", ac["assumptions"])

    # 2. Explicit assumptions_and_limitations dict or list
    al = data.get("assumptions_and_limitations")
    if isinstance(al, dict):
        for cat, vals in al.items():
            _add_item(str(cat), vals)
    elif al:
        _add_item("Scope & Methodology", al)

    # 3. executive_summary.assumptions / document_metadata.assumptions
    for parent_key, cat_label in (("executive_summary", "Executive Summary"), ("document_metadata", "Scope")):
        parent = data.get(parent_key)
        if isinstance(parent, dict) and parent.get("assumptions"):
            _add_item(cat_label, parent["assumptions"])

    return out


def _extract_interview_unknowns(data: Dict[str, Any]) -> List[str]:
    """Returns any topic/step labels marked 'Not known' during a guided interview."""
    unknowns: List[str] = []
    for key in ("assessment_interview_state", "guided_interview_state"):
        st = data.get(key)
        if not isinstance(st, dict):
            continue
        for field in ("unknown_steps", "not_known_steps", "not_known", "unknown"):
            vals = st.get(field)
            if isinstance(vals, dict):  # the guided interviews save {step id: {"area_label": ..., "note": ...}}
                vals = [(v.get("area_label") if isinstance(v, dict) else None) or k for k, v in vals.items()]
            if isinstance(vals, list):
                for v in vals:
                    s = _clean_text(v).replace("_", " ")
                    if s and s not in unknowns:
                        unknowns.append(s)
    return unknowns


def _merge_assumptions(
    custom: List[Dict[str, str]],
    derived: List[Dict[str, str]],
    defaults: List[Dict[str, str]],
    limit: int = _MAX_ASSUMPTIONS,
) -> List[Dict[str, str]]:
    """Orders assumptions by priority so run-specific derived assumptions are never
    crowded out by generic framework defaults:
    1. Explicit assessor/custom assumptions
    2. Run-specific data-derived assumptions (inherited scores, scope normalization, unknowns)
    3. Framework methodology defaults, only while there are fewer than `limit` in all.
    Assumptions of the first two kinds are never left out."""
    merged: List[Dict[str, str]] = []
    seen: set = set()
    for bucket in (custom, derived, defaults):
        for a in bucket:
            if bucket is defaults and len(merged) >= limit:
                return merged
            text = _clean_text(a.get("assumption"))
            if not text:
                continue
            sig = text.lower()
            if sig in seen:
                continue
            seen.add(sig)
            merged.append({
                "category": _clean_text(a.get("category")) or "Assumption",
                "assumption": text,
                "impact": _clean_text(a.get("impact")) or "Defines scope boundaries and interpretation.",
            })
    return merged


def _allocate_gap_uplifts(
    current_pct: float,
    raw_gaps: List[Dict[str, Any]],
    schema_type: str,
) -> Tuple[List[Dict[str, Any]], int, int]:
    """Computes deterministic, whole-percentage monotonic uplifts per gap.

    Uses whole-point integers so every displayed number reconciles exactly by hand:
    - ``current_int = int(round(current_pct))``
    - ``projected_int >= current_int``
    - ``sum(g['confidence_gain_pct']) == projected_int - current_int``
    - Final row's ``resulting_confidence_pct == projected_int``
    """
    current_int = max(0, min(100, int(round(current_pct))))
    # The most important first, so that the ones left out are the least important.
    gaps_trimmed = sorted(raw_gaps, key=lambda g: -float(g.get("_weight") or 1.0))[:_MAX_GAPS]

    # Never report 0 gaps when confidence is still below High (< 80%).
    if not gaps_trimmed and current_int < 80:
        gaps_trimmed.append({
            "area": "Evidence Verification",
            "gap": f"Current confidence is {current_int}% ({confidence_label_for_pct(current_int, schema_type)}) with incomplete documentary or telemetry verification.",
            "action_to_close": "Attach verified system telemetry exports, audit logs, and documentary artifacts for assessed domains.",
            "current_confidence_pct": float(current_int),
            "current_confidence_label": confidence_label_for_pct(current_int, schema_type),
            "_weight": 2.0,
        })

    if not gaps_trimmed:
        return [], current_int, current_int

    if current_int >= 99:
        ceiling = min(100, current_int)
    elif current_int >= 92:
        ceiling = min(99, max(current_int + 2, 98))
    elif current_int >= 80:
        ceiling = 95
    else:
        total_weight = sum(float(g.get("_weight") or 1.0) for g in gaps_trimmed)
        achievable = min(95, int(round(current_int + min(65.0, max(12.0, total_weight * 8.5)))))
        ceiling = max(min(92, achievable), min(95, current_int + 6))

    total_uplift = max(0, ceiling - current_int)

    if total_uplift == 0:
        out: List[Dict[str, Any]] = []
        for idx, g in enumerate(gaps_trimmed, 1):
            area_pct = int(round(float(g.get("current_confidence_pct", current_int))))
            out.append({
                "id": f"CG-{idx:02d}",
                "area": g["area"],
                "gap": g["gap"],
                "action_to_close": g["action_to_close"],
                "current_confidence_pct": float(area_pct),
                "current_confidence_label": g.get("current_confidence_label") or confidence_label_for_pct(area_pct, schema_type),
                "confidence_gain_pct": 0.0,
                "resulting_confidence_pct": float(current_int),
                "resulting_confidence_label": confidence_label_for_pct(current_int, schema_type),
            })
        return out, current_int, current_int

    weights = [max(0.5, float(g.get("_weight") or 1.0)) for g in gaps_trimmed]
    w_sum = sum(weights)
    # Largest-remainder integer allocation so gains sum EXACTLY to total_uplift.
    exact = [total_uplift * (w / w_sum) for w in weights]
    gains = [int(x) for x in exact]
    remainder = total_uplift - sum(gains)
    if remainder > 0:
        order = sorted(range(len(exact)), key=lambda i: (exact[i] - gains[i], weights[i]), reverse=True)
        for i in order[:remainder]:
            gains[i] += 1

    # Ensure every listed gap has at least +1 pt when total_uplift >= len(gaps)
    if total_uplift >= len(gains):
        for i in range(len(gains)):
            if gains[i] == 0:
                donor = max(range(len(gains)), key=lambda j: gains[j])
                if gains[donor] > 1:
                    gains[donor] -= 1
                    gains[i] += 1

    out = []
    running = current_int
    for idx, (g, gain) in enumerate(zip(gaps_trimmed, gains), 1):
        running += gain
        area_pct = int(round(float(g.get("current_confidence_pct", current_int))))
        out.append({
            "id": f"CG-{idx:02d}",
            "area": g["area"],
            "gap": g["gap"],
            "action_to_close": g["action_to_close"],
            "current_confidence_pct": float(area_pct),
            "current_confidence_label": g.get("current_confidence_label") or confidence_label_for_pct(area_pct, schema_type),
            "confidence_gain_pct": float(gain),
            "resulting_confidence_pct": float(running),
            "resulting_confidence_label": confidence_label_for_pct(running, schema_type),
        })

    return out, current_int, running


def _build_finops_profile(data: Dict[str, Any]) -> Dict[str, Any]:
    from process_toolkit.docgen.finops_charts import resolve_finops_framework_profile
    from process_toolkit.finops.taxonomy import FINOPS_CAPABILITIES
    from process_toolkit.finops.validation import (
        compute_finops_assessment_confidence,
        validate_finops_consistency,
    )

    conf = compute_finops_assessment_confidence(data)
    profile = resolve_finops_framework_profile(data)
    consistency = validate_finops_consistency(data)
    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}

    all_caps = [c for d in (profile.get("domains") or []) for c in (d.get("capabilities") or [])]
    assessed_caps = [c for c in all_caps if c.get("assessed")]
    inherited_caps = [c for c in assessed_caps if c.get("rating_inherited")]
    unassessed_caps = [c for c in all_caps if not c.get("assessed")]
    total_caps = len(FINOPS_CAPABILITIES)

    has_conf_data = bool(conf.get("has_data") and isinstance(conf.get("overall_confidence_pct"), (int, float)))
    counts = conf.get("counts") if isinstance(conf.get("counts"), dict) else {}
    evidence_count = int(conf.get("evidence_records") or sum(int(_number(v)) for v in counts.values()))

    if has_conf_data:
        raw_current_pct = float(conf["overall_confidence_pct"])
    else:
        raw_current_pct = 30.0 if assessed_caps else 25.0

    current_int_preview = int(round(raw_current_pct))
    current_label = (
        str(conf.get("overall_confidence_label"))
        if has_conf_data and conf.get("overall_confidence_label") in ("High", "Medium", "Low", "Assumed")
        else confidence_label_for_pct(current_int_preview, "finops")
    )

    # Rationale ("Why")
    rationale: List[str] = []
    if has_conf_data:
        high_n = int(_number(counts.get("High")))
        med_n = int(_number(counts.get("Medium")))
        low_n = int(_number(counts.get("Low")))
        unv_n = int(_number(counts.get("Unverified")))
        parts = []
        if high_n:
            parts.append(f"{high_n} High (verified)")
        if med_n:
            parts.append(f"{med_n} Medium (stakeholder/sampled)")
        if low_n:
            parts.append(f"{low_n} Low")
        if unv_n:
            parts.append(f"{unv_n} Unverified")
        breakdown = ", ".join(parts) if parts else f"{evidence_count} evidence record(s)"
        rationale.append(
            f"Overall confidence is {current_int_preview}% ({current_label}) across {evidence_count} evidenced record(s): {breakdown}."
        )
    else:
        rationale.append(
            f"Overall confidence is {current_int_preview}% ({current_label}), this tool's starting value for an assessment without recorded evidence, because no verified billing telemetry or cited documentary evidence has been attached yet; ratings are stakeholder-reported or narrative-derived."
        )

    individually_rated = len(assessed_caps) - len(inherited_caps)
    rationale.append(
        f"Scope coverage: {len(assessed_caps)} of {total_caps} FinOps capabilities were assessed ({individually_rated} rated individually"
        + (f", {len(inherited_caps)} inherited from domain scores" if inherited_caps else "")
        + (f", {len(unassessed_caps)} not assessed" if unassessed_caps else "")
        + ")."
    )

    has_spend = _has_value(es.get("annual_cloud_spend_usd")) or _has_value(es.get("annual_cloud_spend_estimate"))
    if has_spend:
        rationale.append("Baseline annual cloud spend is captured, grounding savings and commitment opportunity sizing.")
    else:
        rationale.append("Annual cloud spend baseline is not yet captured, limiting financial reconciliation and savings sizing confidence.")

    if consistency.get("warnings"):
        rationale.append(
            f"Automated consistency checks flagged {len(consistency['warnings'])} advisory warning(s) that warrant verification."
        )

    # Assumptions (custom -> derived -> framework defaults)
    custom_assumptions = _extract_custom_assumptions(data)
    derived_assumptions: List[Dict[str, str]] = []
    default_assumptions: List[Dict[str, str]] = []
    unknowns = _extract_interview_unknowns(data)

    if inherited_caps:
        sample = ", ".join(c["name"] for c in inherited_caps[:4])
        extra_n = len(inherited_caps) - 4
        sample_desc = f"including {sample}, and {extra_n} more" if extra_n > 0 else sample
        derived_assumptions.append({
            "category": "Inherited Capability Scores",
            "assumption": f"{len(inherited_caps)} capability rating(s) ({sample_desc}) inherit their parent domain maturity score rather than individual capability evaluation.",
            "impact": "Assumes sub-capabilities perform uniformly within the domain until individually validated.",
        })
    if unassessed_caps:
        derived_assumptions.append({
            "category": "Scope & Weight Normalization",
            "assumption": f"{len(unassessed_caps)} of {total_caps} FinOps capabilities were not assessed; capability weights are normalized to 100% across the {len(assessed_caps)} assessed capabilities.",
            "impact": "Overall maturity reflects assessed scope only and leaves the others out rather than scoring them zero.",
        })
    if unknowns:
        derived_assumptions.append({
            "category": "Deferred Interview Areas",
            "assumption": f"Guided interview areas marked 'Not known' ({', '.join(unknowns[:5])}) are treated as verification gaps rather than zero maturity.",
            "impact": "Scores exclude unknown areas until follow-up discovery is completed.",
        })
    if not has_conf_data or int(_number(counts.get("Low"))) + int(_number(counts.get("Unverified"))) + int(_number(counts.get("Medium"))) > 0:
        default_assumptions.append({
            "category": "Evidence & Self-Reporting",
            "assumption": "Non-verified and stakeholder-reported ratings assume described FinOps practices operate consistently across production accounts and business units.",
            "impact": "Unverified practices carry wider maturity uncertainty until corroborated against billing/CUR exports and governance artifacts.",
        })
    default_assumptions.append({
        "category": "Benchmarks & Savings Estimates",
        "assumption": "Industry maturity benchmarks are illustrative references, and modeled savings ranges represent indicative planning estimates rather than audited financial commitments.",
        "impact": "Confirm savings and commitment coverage assumptions against actual FOCUS/CUR billing data and vendor discount terms before budget sign-off.",
    })
    assumptions = _merge_assumptions(custom_assumptions, derived_assumptions, default_assumptions)

    # Confidence gaps
    raw_gaps: List[Dict[str, Any]] = []
    if not has_conf_data:
        raw_gaps.append({
            "area": "Cloud Billing & Telemetry Evidence",
            "gap": "No verified billing exports (FOCUS/CUR/Azure Cost Management) or documentary evidence attached.",
            "action_to_close": "Ingest 3–12 months of FOCUS/billing CSV exports, tagging compliance reports, and RI/Savings Plan utilization dashboards.",
            "current_confidence_pct": float(current_int_preview),
            "current_confidence_label": current_label,
            "_weight": 3.0,
        })
    else:
        low_unv = int(_number(counts.get("Low"))) + int(_number(counts.get("Unverified")))
        med_n = int(_number(counts.get("Medium")))
        if low_unv > 0:
            low_names: List[str] = []
            for src_key in ("questionnaire_responses", "capabilities"):
                for rec in (data.get(src_key) or []):
                    if not isinstance(rec, dict):
                        continue
                    c_str = str(rec.get("confidence") or "").strip().lower()
                    is_low = c_str in ("low", "unverified") or (
                        src_key == "questionnaire_responses" and not c_str and _has_value(rec.get("metric_raw"))
                    )
                    if is_low:
                        nm = _clean_text(rec.get("capability") or rec.get("name") or rec.get("domain") or rec.get("target_field"))
                        if nm and nm not in low_names:
                            low_names.append(nm)
            area_lbl = ", ".join(low_names[:3]) if low_names else "Low-Confidence Capabilities"
            raw_gaps.append({
                "area": area_lbl,
                "gap": f"{low_unv} evidenced record(s) are rated Low or Unverified confidence.",
                "action_to_close": "Validate these capabilities directly against live cloud billing exports, allocation tag coverage reports, and FinOps artifacts.",
                "current_confidence_pct": 35.0,
                "current_confidence_label": "Low",
                "_weight": 2.5 * min(3, low_unv),
            })
        if med_n > 0:
            raw_gaps.append({
                "area": "Stakeholder-Reported Capabilities",
                "gap": f"{med_n} record(s) rely on Medium confidence (interviews or sampled artifacts without telemetry verification).",
                "action_to_close": "Corroborate stakeholder claims with automated FinOps platform telemetry (FOCUS exports, commitment utilization, anomaly logs).",
                "current_confidence_pct": 68.0,
                "current_confidence_label": "Medium",
                "_weight": 1.5 * min(3, med_n),
            })

    if inherited_caps:
        raw_gaps.append({
            "area": "Individually Unrated Capabilities",
            "gap": f"{len(inherited_caps)} capability rating(s) currently inherit parent domain scores instead of capability-level evidence.",
            "action_to_close": "Complete capability-level 5-Lens scoring and attach supporting artifacts for each inherited capability.",
            "current_confidence_pct": 50.0,
            "current_confidence_label": "Low",
            "_weight": 1.8,
        })

    if not has_spend:
        raw_gaps.append({
            "area": "Cloud Spend & Rate Baseline",
            "gap": "Annual cloud spend baseline and commitment coverage figures are missing.",
            "action_to_close": "Capture trailing 12-month cloud spend by provider, effective savings rate (ESR), and commitment coverage %.",
            "current_confidence_pct": 30.0,
            "current_confidence_label": "Low",
            "_weight": 2.0,
        })

    if unassessed_caps:
        sample = ", ".join(c["name"] for c in unassessed_caps[:3])
        raw_gaps.append({
            "area": f"Unassessed Scope ({len(unassessed_caps)} Capabilities)",
            "gap": f"{len(unassessed_caps)} of {total_caps} FinOps capabilities have not been evaluated yet (e.g., {sample}).",
            "action_to_close": "Conduct targeted SME interviews and questionnaire capture for in-scope unassessed capabilities.",
            "current_confidence_pct": 25.0,
            "current_confidence_label": "Assumed",
            "_weight": 1.4,
        })

    if unknowns:
        raw_gaps.append({
            "area": "Deferred 'Not Known' Interview Topics",
            "gap": f"Follow-up required for topics marked 'Not known': {', '.join(unknowns[:4])}.",
            "action_to_close": "Confirm actual practices and metrics with cloud engineering, procurement, and finance owners.",
            "current_confidence_pct": 25.0,
            "current_confidence_label": "Assumed",
            "_weight": 1.5,
        })

    gaps, current_int, projected_int = _allocate_gap_uplifts(raw_current_pct, raw_gaps, "finops")

    # Build per-domain confidence breakdown when records carry domain/confidence metadata
    conf_weights_map = {"high": 100.0, "verified": 100.0, "medium": 68.0, "stakeholder-reported": 68.0, "low": 35.0, "unverified": 25.0}
    dom_scores: Dict[str, List[float]] = {}
    for src_key in ("questionnaire_responses", "capabilities"):
        for rec in (data.get(src_key) or []):
            if not isinstance(rec, dict):
                continue
            c_str = str(rec.get("confidence") or "").strip().lower()
            if c_str not in conf_weights_map:
                continue
            dom_name = _clean_text(rec.get("domain") or "")
            if dom_name:
                dom_scores.setdefault(dom_name.lower(), []).append(conf_weights_map[c_str])

    by_area: List[Dict[str, Any]] = []
    for d in (profile.get("domains") or []):
        if not d.get("assessed"):
            continue
        title = str(d.get("title") or d.get("key") or "Domain")
        scores = dom_scores.get(title.lower())
        if not scores:  # the overall figure is not this domain's own
            continue
        d_pct = int(round(sum(scores) / len(scores)))
        d_lbl = confidence_label_for_pct(d_pct, "finops")
        by_area.append({
            "area": title,
            "confidence_pct": float(d_pct),
            "confidence_label": d_lbl,
            "evidence_quality": "Verified / Sampled" if d_pct >= 80 else ("Stakeholder-Reported" if d_pct >= 55 else "Unverified"),
            "evidence_source": f"{len([c for c in (d.get('capabilities') or []) if c.get('assessed')])} capabilities assessed",
        })

    return {
        "schema_type": "finops",
        "framework_name": FRAMEWORK_LABELS["finops"],
        "has_explicit_evidence": has_conf_data,
        "current_confidence": {
            "pct": float(current_int),
            "label": current_label,
            "evidence_count": evidence_count,
            "assessed_items_count": len(assessed_caps),
            "total_items_count": total_caps,
            "item_label": "capabilities",
            "rationale": rationale,
        },
        "by_area": by_area,
        "assumptions": assumptions,
        "confidence_gaps": gaps,
        "projected_confidence": {
            "pct": float(projected_int),
            "label": confidence_label_for_pct(projected_int, "finops"),
            "delta_pct": float(projected_int - current_int),
        },
    }


def _build_itsm_maturity_profile(data: Dict[str, Any]) -> Dict[str, Any]:
    from process_toolkit.docgen.itsm_maturity_charts import resolve_itsm_maturity_profile
    from process_toolkit.itsm_maturity.taxonomy import ITSM_PRACTICES
    from process_toolkit.itsm_maturity.validation import (
        compute_assessment_confidence,
        detect_fragile_heroics,
        extract_low_confidence_practices,
        resolve_assumptions_and_limitations,
    )

    conf = compute_assessment_confidence(data)
    profile = resolve_itsm_maturity_profile(data)
    heroics = detect_fragile_heroics(data)
    low_practices = extract_low_confidence_practices(profile, include_medium_if_none=False)

    all_practices = [p for d in (profile.get("domains") or []) for p in (d.get("practices") or [])]
    assessed_practices = [p for p in all_practices if p.get("assessed")]
    inherited_practices = [p for p in assessed_practices if p.get("rating_inherited")]
    unassessed_practices = [p for p in all_practices if not p.get("assessed")]
    total_practices = len(ITSM_PRACTICES)

    has_conf_data = bool(conf.get("has_data"))
    by_area_raw = conf.get("by_area") or []
    evidence_count = int(conf.get("evidence_count") or 0)

    if has_conf_data:
        raw_current_pct = float(conf["overall_confidence_pct"])
    else:
        raw_current_pct = 30.0 if assessed_practices else 25.0

    current_int_preview = int(round(raw_current_pct))
    current_label = (
        str(conf.get("overall_confidence_label"))
        if has_conf_data and conf.get("overall_confidence_label") in ("High", "Medium", "Low", "Assumed")
        else confidence_label_for_pct(current_int_preview, "itsm_maturity")
    )

    # Rationale ("Why")
    rationale: List[str] = []
    if has_conf_data:
        high_a = sum(1 for a in by_area_raw if a.get("confidence") == "High")
        med_a = sum(1 for a in by_area_raw if a.get("confidence") == "Medium")
        low_a = sum(1 for a in by_area_raw if a.get("confidence") in ("Low", "Assumed"))
        rationale.append(
            f"Overall confidence is {current_int_preview}% ({current_label}) across {evidence_count} evidence item(s): "
            f"{high_a} High-confidence area(s), {med_a} Medium-confidence area(s), and {low_a} Low/Assumed area(s)."
        )
    else:
        rationale.append(
            f"Overall confidence is {current_int_preview}% ({current_label}), this tool's starting value for an assessment without recorded evidence, because no platform telemetry (ticket/change logs, CMDB audits) or cited evidence sources have been attached yet."
        )

    individually = len(assessed_practices) - len(inherited_practices)
    rationale.append(
        f"Scope coverage: {len(assessed_practices)} of {total_practices} ITSM practices assessed ({individually} individually rated"
        + (f", {len(inherited_practices)} inherited from domain scores" if inherited_practices else "")
        + (f", {len(unassessed_practices)} not assessed" if unassessed_practices else "")
        + ")."
    )

    kpis = data.get("operational_kpis") if isinstance(data.get("operational_kpis"), dict) else {}
    captured_kpis = [k for k, v in kpis.items() if _has_value(v)]
    if captured_kpis:
        rationale.append(f"Operational telemetry grounding: {len(captured_kpis)} operational KPI(s) captured for cross-checking against capability maturity.")
    else:
        rationale.append("Operational KPIs (FCR, MTTR, CFR, CMDB accuracy, self-service deflection) are not yet captured to triangulate self-ratings.")

    if heroics:
        rationale.append(
            f"Fragile Heroics detected in {len(heroics)} area(s) (e.g., {heroics[0].get('practice', 'Service Ops')}), indicating strong KPIs masking immature underlying processes."
        )

    # Assumptions: custom -> run-specific derived -> framework defaults
    custom_assumptions = _extract_custom_assumptions(data)
    derived_assumptions: List[Dict[str, str]] = []
    default_assumptions: List[Dict[str, str]] = []
    unknowns = _extract_interview_unknowns(data)

    if inherited_practices:
        derived_assumptions.append({
            "category": "Inherited Practice Scores",
            "assumption": f"{len(inherited_practices)} practice rating(s) inherit their parent domain maturity score rather than practice-level evidence.",
            "impact": "Assumes sub-practices share domain maturity until individually verified.",
        })
    if unassessed_practices:
        derived_assumptions.append({
            "category": "Scope & Weight Normalization",
            "assumption": f"{len(unassessed_practices)} of {total_practices} ITSM practices were not assessed; weights are normalized to 100% across assessed practices.",
            "impact": "Overall maturity reflects the assessed practices only.",
        })
    if unknowns:
        derived_assumptions.append({
            "category": "Deferred Interview Areas",
            "assumption": f"Guided interview areas marked 'Not known' ({', '.join(unknowns[:5])}) are treated as unverified gaps rather than zero maturity.",
            "impact": "Follow-up verification is required before relying on these areas for investment decisions.",
        })
    for cat, items in resolve_assumptions_and_limitations(data).items():
        for it in (items if isinstance(items, (list, tuple)) else [items])[:2]:
            default_assumptions.append({
                "category": str(cat),
                "assumption": str(it),
                "impact": "Applies across scored domains and modeled recommendations.",
            })
    assumptions = _merge_assumptions(custom_assumptions, derived_assumptions, default_assumptions)

    # Confidence gaps
    raw_gaps: List[Dict[str, Any]] = []
    if not has_conf_data:
        raw_gaps.append({
            "area": "ITSM Platform Telemetry & Audits",
            "gap": "No ITSM platform exports (incident/change/problem logs, CMDB reconciliation reports) have been verified.",
            "action_to_close": "Extract 6–12 months of ITSM ticket, change failure, P1 post-mortem, and CMDB health telemetry to replace self-declared ratings.",
            "current_confidence_pct": float(current_int_preview),
            "current_confidence_label": current_label,
            "_weight": 3.0,
        })
    else:
        for a in sorted(by_area_raw, key=lambda x: _number(x.get("confidence_pct"))):
            a_pct = _number(a.get("confidence_pct"))
            if a_pct >= 80.0:
                continue
            conf_lbl = str(a.get("confidence") or confidence_label_for_pct(a_pct, "itsm_maturity"))
            ev_q = str(a.get("evidence_quality") or "Self-Declared")
            raw_gaps.append({
                "area": str(a.get("area") or "Service Area"),
                "gap": f"Rated {conf_lbl} ({a_pct:.0f}%) based on {ev_q} ({a.get('evidence_source') or 'limited evidence'}).",
                "action_to_close": f"Verify '{a.get('area')}' against system telemetry exports, audit logs, and sampled operational tickets.",
                "current_confidence_pct": a_pct,
                "current_confidence_label": conf_lbl,
                "_weight": 2.5 if a_pct < 60.0 else 1.5,
            })

    if low_practices and len(raw_gaps) < _MAX_GAPS:
        names = ", ".join(p.get("practice", "") for p in low_practices[:3] if p.get("practice"))
        raw_gaps.append({
            "area": f"Low-Confidence Practices ({len(low_practices)})",
            "gap": f"Weak evidence carries a ±0.4 uncertainty band on {names or 'key practices'}.",
            "action_to_close": low_practices[0].get("verification_action") or "Sample live operational records and validate 5-dimension evidence before Phase 2 spend.",
            "current_confidence_pct": float(low_practices[0].get("confidence_pct") or 40.0),
            "current_confidence_label": "Low",
            "_weight": 2.0,
        })

    if not captured_kpis:
        raw_gaps.append({
            "area": "Operational KPI Baseline",
            "gap": "Core ITSM operational KPIs (MTTR, FCR, CFR, CMDB accuracy, self-service deflection) are missing.",
            "action_to_close": "Capture trailing 90-day ITSM platform KPIs to enable Fragile Heroics detection and efficiency simulation.",
            "current_confidence_pct": 30.0,
            "current_confidence_label": "Low",
            "_weight": 1.8,
        })

    if inherited_practices:
        raw_gaps.append({
            "area": "Inherited Practice Ratings",
            "gap": f"{len(inherited_practices)} practice(s) inherited parent domain scores without individual 5-dimension scoring.",
            "action_to_close": "Complete individual 5-dimension assessments for inherited practices with process owners.",
            "current_confidence_pct": 50.0,
            "current_confidence_label": "Low",
            "_weight": 1.4,
        })

    if unassessed_practices:
        raw_gaps.append({
            "area": f"Unassessed Scope ({len(unassessed_practices)} Practices)",
            "gap": f"{len(unassessed_practices)} of {total_practices} ITSM practices were not assessed in this run.",
            "action_to_close": "Expand discovery interviews and workbook capture to cover remaining in-scope practices.",
            "current_confidence_pct": 25.0,
            "current_confidence_label": "Assumed",
            "_weight": 1.2,
        })

    if unknowns:
        raw_gaps.append({
            "area": "Deferred 'Not Known' Interview Topics",
            "gap": f"Follow-up required for topics marked 'Not known': {', '.join(unknowns[:4])}.",
            "action_to_close": "Confirm actual practices and operational telemetry with service desk, problem, and change leads.",
            "current_confidence_pct": 25.0,
            "current_confidence_label": "Assumed",
            "_weight": 1.5,
        })

    gaps, current_int, projected_int = _allocate_gap_uplifts(raw_current_pct, raw_gaps, "itsm_maturity")

    by_area = [
        {
            "area": str(a.get("area") or ""),
            "confidence_pct": float(int(round(_number(a.get("confidence_pct"))))),
            "confidence_label": str(a.get("confidence") or confidence_label_for_pct(_number(a.get("confidence_pct")), "itsm_maturity")),
            "evidence_quality": str(a.get("evidence_quality") or ""),
            "evidence_source": str(a.get("evidence_source") or ""),
        }
        for a in by_area_raw
    ]

    return {
        "schema_type": "itsm_maturity",
        "framework_name": FRAMEWORK_LABELS["itsm_maturity"],
        "has_explicit_evidence": has_conf_data,
        "current_confidence": {
            "pct": float(current_int),
            "label": current_label,
            "evidence_count": evidence_count,
            "assessed_items_count": len(assessed_practices),
            "total_items_count": total_practices,
            "item_label": "practices",
            "rationale": rationale,
        },
        "by_area": by_area,
        "assumptions": assumptions,
        "confidence_gaps": gaps,
        "projected_confidence": {
            "pct": float(projected_int),
            "label": confidence_label_for_pct(projected_int, "itsm_maturity"),
            "delta_pct": float(projected_int - current_int),
        },
    }


def _build_cyber_profile(schema_type: str, data: Dict[str, Any]) -> Dict[str, Any]:
    from process_toolkit.c2m2.taxonomy import C2M2_SPEC
    from process_toolkit.cyber_maturity.charts import resolve_profile
    from process_toolkit.cyber_maturity.practice_evaluation import evaluate_practices
    from process_toolkit.cyber_maturity.validation import (
        compute_assessment_confidence,
        correlate_capability_vs_performance,
        evaluate_operational_kpis,
        extract_low_confidence_items,
        resolve_assumptions_and_limitations,
    )
    from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC

    spec = C2M2_SPEC if schema_type == "c2m2" else NIST_CSF_SPEC
    conf = compute_assessment_confidence(spec, data)
    profile = resolve_profile(spec, data)
    low_items = extract_low_confidence_items(profile)
    kpis = evaluate_operational_kpis(spec, data)
    corr = correlate_capability_vs_performance(spec, data, profile)
    sub_eval = evaluate_practices(spec, data) if spec.sub_practices else {"answered": 0, "total": 0}

    all_items = [it for d in (profile.get("domains") or []) for it in (d.get("practices") or d.get("items") or [])]
    assessed_items = [it for it in all_items if it.get("assessed")]
    inherited_items = [it for it in assessed_items if it.get("rating_inherited")]
    unassessed_items = [it for it in all_items if not it.get("assessed")]
    total_items = len(spec.practices)

    has_conf_data = bool(conf.get("has_data") and isinstance(conf.get("overall_confidence_pct"), (int, float)))
    by_area_raw = conf.get("by_area") or []
    evidence_count = int(conf.get("evidence_count") or 0)

    if has_conf_data:
        raw_current_pct = float(conf["overall_confidence_pct"])
    else:
        raw_current_pct = 30.0 if assessed_items else 25.0

    current_int_preview = int(round(raw_current_pct))
    current_label = (
        str(conf.get("overall_confidence_label"))
        if has_conf_data and conf.get("overall_confidence_label") in ("High", "Medium", "Low", "Assumed")
        else confidence_label_for_pct(current_int_preview, schema_type)
    )

    # Rationale ("Why")
    rationale: List[str] = []
    if has_conf_data:
        high_a = sum(1 for a in by_area_raw if _number(a.get("confidence_pct")) >= 80.0)
        med_a = sum(1 for a in by_area_raw if 55.0 <= _number(a.get("confidence_pct")) < 80.0)
        low_a = sum(1 for a in by_area_raw if _number(a.get("confidence_pct")) < 55.0)
        rationale.append(
            f"Overall confidence is {current_int_preview}% ({current_label}) across {evidence_count} evidence record(s) in "
            f"{len(by_area_raw)} {spec.group_label_plural.lower()}: {high_a} High, {med_a} Medium, and {low_a} Low/Assumed."
        )
    else:
        rationale.append(
            f"Overall confidence is {current_int_preview}% ({current_label}), this tool's starting value for an assessment without recorded evidence, because no verified security telemetry (SIEM/EDR/IAM/vulnerability scans) or audit artifacts have been attached yet."
        )

    individually = len(assessed_items) - len(inherited_items)
    rationale.append(
        f"Scope coverage: {len(assessed_items)} of {total_items} {spec.items_text} assessed ({individually} individually rated"
        + (f", {len(inherited_items)} inherited from {spec.group_label_singular.lower()} scores" if inherited_items else "")
        + (f", {len(unassessed_items)} not assessed" if unassessed_items else "")
        + ")."
    )

    if sub_eval.get("total"):
        answered_sub = int(sub_eval.get("answered") or 0)
        total_sub = int(sub_eval["total"])
        rationale.append(
            f"{spec.sub_practice_label} self-evaluation depth: {answered_sub} of {total_sub} {spec.sub_practice_label_plural.lower()} answered."
        )

    if kpis:
        rationale.append(f"Security telemetry grounding: {len(kpis)} operational security KPI(s) captured and correlated against capability ratings.")
    else:
        rationale.append("Operational security KPIs (MFA coverage, EDR coverage, critical patch SLA, MTTD/MTTR, immutable backups) are not yet captured.")

    flags = [c for c in corr if c.get("classification") in ("Fragile Heroics", "Paper Compliance / Execution Lag")]
    if flags:
        rationale.append(
            f"{len(flags)} KPI-vs-capability divergence(s) detected ({flags[0].get('classification')}: {flags[0].get('kpi_label')}), requiring control validation."
        )

    # Assumptions: custom -> run-specific derived -> framework defaults
    custom_assumptions = _extract_custom_assumptions(data)
    derived_assumptions: List[Dict[str, str]] = []
    default_assumptions: List[Dict[str, str]] = []
    unknowns = _extract_interview_unknowns(data)

    if inherited_items:
        derived_assumptions.append({
            "category": f"Inherited {spec.item_label_singular} Scores",
            "assumption": f"{len(inherited_items)} {spec.items_text} inherit their parent {spec.group_label_singular.lower()} score instead of individual {spec.item_text} evaluation.",
            "impact": f"Assumes uniform maturity across inherited {spec.items_text} until individually tested.",
        })
    if unassessed_items:
        derived_assumptions.append({
            "category": "Scope & Weight Normalization",
            "assumption": f"{len(unassessed_items)} of {total_items} {spec.items_text} were not assessed; weights are normalized to 100% across assessed {spec.items_text}.",
            "impact": "Overall maturity reflects the assessed areas only; the others are left out rather than scored zero.",
        })
    if unknowns:
        derived_assumptions.append({
            "category": "Deferred Interview Areas",
            "assumption": f"Guided interview areas marked 'Not known' ({', '.join(unknowns[:5])}) are recorded as verification gaps rather than zero maturity.",
            "impact": "Confirm actual security controls before finalizing remediation priorities.",
        })
    for cat, items in resolve_assumptions_and_limitations(spec, data).items():
        for it in (items if isinstance(items, (list, tuple)) else [items])[:2]:
            default_assumptions.append({
                "category": str(cat),
                "assumption": str(it),
                "impact": "Defines scope boundaries and interpretation of maturity ratings.",
            })
    assumptions = _merge_assumptions(custom_assumptions, derived_assumptions, default_assumptions)

    # Confidence gaps
    raw_gaps: List[Dict[str, Any]] = []
    if not has_conf_data:
        raw_gaps.append({
            "area": "Security Telemetry & Control Evidence",
            "gap": "No verified SOC/IAM/vulnerability telemetry or audit artifacts have been attached.",
            "action_to_close": "Ingest MFA/PAM coverage reports, EDR/SIEM telemetry exports, vulnerability scan SLA logs, and backup/IR test results.",
            "current_confidence_pct": float(current_int_preview),
            "current_confidence_label": current_label,
            "_weight": 3.0,
        })
    else:
        for a in sorted(by_area_raw, key=lambda x: _number(x.get("confidence_pct"))):
            a_pct = _number(a.get("confidence_pct"))
            if a_pct >= 80.0:
                continue
            conf_lbl = str(a.get("confidence_label") or confidence_label_for_pct(a_pct, schema_type))
            raw_gaps.append({
                "area": str(a.get("area") or spec.group_label_singular),
                "gap": f"{a.get('area')} is currently {conf_lbl} confidence ({a_pct:.0f}%) based on partial or interview-only evidence.",
                "action_to_close": f"Validate '{a.get('area')}' controls against live security telemetry, audit logs, and test artifacts.",
                "current_confidence_pct": a_pct,
                "current_confidence_label": conf_lbl,
                "_weight": 2.4 if a_pct < 55.0 else 1.4,
            })

    if low_items and len(raw_gaps) < _MAX_GAPS:
        names = ", ".join(p.get("id") or p.get("name", "") for p in low_items[:4])
        raw_gaps.append({
            "area": f"Low-Confidence {spec.item_label_plural} ({len(low_items)})",
            "gap": f"Weak evidence carries a wider uncertainty band for {names}.",
            "action_to_close": "Verify technical control operation and documentary evidence before committing Phase 2 remediation spend.",
            "current_confidence_pct": 40.0,
            "current_confidence_label": "Low",
            "_weight": 2.0,
        })

    if sub_eval.get("total") and int(sub_eval.get("answered") or 0) < int(sub_eval["total"]):
        rem = int(sub_eval["total"]) - int(sub_eval.get("answered") or 0)
        raw_gaps.append({
            "area": f"{spec.sub_practice_label} Self-Evaluation",
            "gap": f"{rem} of {sub_eval['total']} {spec.sub_practice_label_plural.lower()} have not been evaluated yet.",
            "action_to_close": f"Complete the {spec.sub_practice_label} Self-Evaluation workbook tab or guided interview for remaining in-scope {spec.sub_practice_label_plural.lower()}.",
            "current_confidence_pct": 45.0 if sub_eval.get("answered") else 30.0,
            "current_confidence_label": "Low",
            "_weight": 1.6,
        })

    if not kpis:
        raw_gaps.append({
            "area": "Operational Security KPIs",
            "gap": "Security telemetry KPIs (MFA, EDR, patch SLA, MTTD/MTTR, immutable backups) are not yet captured.",
            "action_to_close": "Collect trailing 90-day SOC, IAM, and vulnerability management metrics to cross-check control effectiveness.",
            "current_confidence_pct": 30.0,
            "current_confidence_label": "Low",
            "_weight": 1.8,
        })

    if flags:
        raw_gaps.append({
            "area": "KPI vs. Control Reconciliation",
            "gap": f"{len(flags)} {flags[0].get('classification')} alert(s) show KPIs out of step with documented capability ratings.",
            "action_to_close": "Audit control execution samples to verify whether outcomes reflect repeatable capability or ad-hoc heroics.",
            "current_confidence_pct": 55.0,
            "current_confidence_label": "Medium",
            "_weight": 1.4,
        })

    if inherited_items:
        raw_gaps.append({
            "area": f"Inherited {spec.item_label_singular} Ratings",
            "gap": f"{len(inherited_items)} {spec.items_text} inherited parent {spec.group_label_singular.lower()} scores without individual verification.",
            "action_to_close": f"Complete individual 5-dimension evaluation and evidence collection for inherited {spec.items_text}.",
            "current_confidence_pct": 50.0,
            "current_confidence_label": "Low",
            "_weight": 1.4,
        })

    if unassessed_items:
        raw_gaps.append({
            "area": f"Unassessed Scope ({len(unassessed_items)} {spec.item_label_plural})",
            "gap": f"{len(unassessed_items)} of {total_items} {spec.items_text} were not evaluated in this run.",
            "action_to_close": f"Assess remaining in-scope {spec.items_text} with domain owners and technical leads.",
            "current_confidence_pct": 25.0,
            "current_confidence_label": "Assumed",
            "_weight": 1.2,
        })

    if unknowns:
        raw_gaps.append({
            "area": "Deferred 'Not Known' Interview Topics",
            "gap": f"Follow-up required for topics marked 'Not known': {', '.join(unknowns[:4])}.",
            "action_to_close": "Verify security controls and telemetry with SOC, IAM, infrastructure, and GRC owners.",
            "current_confidence_pct": 25.0,
            "current_confidence_label": "Assumed",
            "_weight": 1.5,
        })

    gaps, current_int, projected_int = _allocate_gap_uplifts(raw_current_pct, raw_gaps, schema_type)

    by_area = [
        {
            "area": str(a.get("area") or ""),
            "confidence_pct": float(int(round(_number(a.get("confidence_pct"))))),
            "confidence_label": str(a.get("confidence_label") or confidence_label_for_pct(_number(a.get("confidence_pct")), schema_type)),
            "evidence_quality": f"{int(a.get('evidence_count') or 0)} evidence item(s)" if a.get("evidence_count") else "",
            "evidence_source": str(a.get("evidence_source") or ""),
        }
        for a in by_area_raw
    ]

    return {
        "schema_type": schema_type,
        "framework_name": FRAMEWORK_LABELS[schema_type],
        "has_explicit_evidence": has_conf_data,
        "current_confidence": {
            "pct": float(current_int),
            "label": current_label,
            "evidence_count": evidence_count,
            "assessed_items_count": len(assessed_items),
            "total_items_count": total_items,
            "item_label": spec.items_text,
            "rationale": rationale,
        },
        "by_area": by_area,
        "assumptions": assumptions,
        "confidence_gaps": gaps,
        "projected_confidence": {
            "pct": float(projected_int),
            "label": confidence_label_for_pct(projected_int, schema_type),
            "delta_pct": float(projected_int - current_int),
        },
    }


def _format_markdown_summary(report: Dict[str, Any]) -> str:
    cur = report["current_confidence"]
    proj = report["projected_confidence"]
    delta = int(round(proj["delta_pct"]))
    delta_str = f" (+{delta} pts)" if delta > 0 else " (already at verified ceiling)"
    lines: List[str] = [
        f"### {report['framework_name']} — Confidence, Assumptions & Evidence Gaps",
        "",
        f"- **Current Confidence:** **{cur['pct']:.0f}% ({cur['label']})** "
        f"({cur['assessed_items_count']} of {cur['total_items_count']} {cur['item_label']} assessed; "
        f"{cur['evidence_count']} evidence record(s))",
        f"- **Projected Confidence (if gaps closed):** **{proj['pct']:.0f}% ({proj['label']})**{delta_str}",
        "",
        "#### Why This Confidence Level",
        *(f"- {r}" for r in cur.get("rationale") or []),
    ]
    if report.get("assumptions"):
        lines.extend([
            "",
            "#### Key Assumptions Made",
            "| Category | Assumption | Impact |",
            "| :--- | :--- | :--- |",
            *(
                f"| {_md_cell(a['category'])} | {_md_cell(a['assumption'])} | {_md_cell(a['impact'])} |"
                for a in report["assumptions"]
            ),
        ])
    if report.get("confidence_gaps"):
        lines.extend([
            "",
            "#### Gaps to Increase Confidence",
            "| ID | Area | Gap | Action to Close | Uplift | Resulting Confidence |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
            *(
                f"| {g['id']} | {_md_cell(g['area'])} | {_md_cell(g['gap'])} | {_md_cell(g['action_to_close'])} | "
                f"+{g['confidence_gain_pct']:.0f} pts | **{g['resulting_confidence_pct']:.0f}% ({g['resulting_confidence_label']})** |"
                for g in report["confidence_gaps"]
            ),
        ])
    else:
        lines.extend([
            "",
            f"No material evidence gaps remain — periodic re-verification is sufficient to sustain {cur['label']} confidence.",
        ])
    return "\n".join(lines)


def build_assessment_confidence_profile(
    schema_type: str,
    data: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Builds the unified confidence, assumptions & evidence-gap analysis for any assessment."""
    canonical = resolve_assessment_schema_type(schema_type)
    if not canonical:
        raise ValueError(
            f"Unsupported assessment schema '{schema_type}'. "
            "Expected one of: finops, itsm_maturity, c2m2, nist_csf."
        )
    payload = data if isinstance(data, dict) else {}
    if canonical == "finops":
        report = _build_finops_profile(payload)
    elif canonical == "itsm_maturity":
        report = _build_itsm_maturity_profile(payload)
    else:
        report = _build_cyber_profile(canonical, payload)

    cur = report["current_confidence"]
    proj = report["projected_confidence"]
    gaps = report["confidence_gaps"]
    delta = int(round(proj["delta_pct"]))
    if gaps and delta > 0:
        proj["summary"] = (
            f"Closing these {len(gaps)} evidence gap(s) is estimated to raise overall assessment confidence "
            f"from {cur['pct']:.0f}% ({cur['label']}) to {proj['pct']:.0f}% ({proj['label']}) "
            f"(+{delta} pts). The uplift is a planning estimate, not a measurement."
        )
    elif gaps:
        proj["summary"] = (
            f"Assessed areas are already at {cur['pct']:.0f}% ({cur['label']}) confidence; "
            f"completing the {len(gaps)} scope/maintenance item(s) below expands coverage and sustains verification rigor."
        )
    else:
        proj["summary"] = (
            f"Assessment confidence is already at {cur['pct']:.0f}% ({cur['label']}); "
            "periodic telemetry refresh and control re-verification will sustain this level."
        )
    report["markdown_summary"] = _format_markdown_summary(report)
    return report


def get_saved_assessment_confidence_report(schema_type: str) -> Dict[str, Any]:
    """Loads the active session's saved assessment JSON and computes its confidence report."""
    from process_toolkit import paths

    canonical = resolve_assessment_schema_type(schema_type)
    if not canonical:
        return {
            "status": "error",
            "error": f"Unsupported assessment schema '{schema_type}'. Expected finops, itsm_maturity, c2m2, or nist_csf.",
        }

    filename_map = {
        "finops": "finops_data.json",
        "itsm_maturity": "itsm_maturity_data.json",
        "c2m2": "c2m2_data.json",
        "nist_csf": "nist_csf_data.json",
    }
    path = paths.output_path(filename_map[canonical])
    if not os.path.isfile(path):
        return {
            "status": "not_found",
            "schema_type": canonical,
            "error": f"No {filename_map[canonical]} found yet — run the {canonical} assessment first.",
        }
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "status": "error",
            "schema_type": canonical,
            "error": f"Could not read {filename_map[canonical]}: {exc}",
        }
    if not isinstance(data, dict):
        return {
            "status": "error",
            "schema_type": canonical,
            "error": f"{filename_map[canonical]} does not contain a JSON object.",
        }
    report = build_assessment_confidence_profile(canonical, data)
    return {
        "status": "ok",
        "schema_type": canonical,
        **report,
    }
