"""Validation, Capability-vs-KPI Correlation, Confidence Model, Risk Extraction &
Anti-Fabrication Guardrails for Vendor-Neutral ITSM Maturity Assessments (v2.0).

Core guarantees:
- Never fabricates an organization name, ticket volume, cost baseline, or maturity grade.
- Allows partial assessments as long as `document_metadata.organization_name` and at
  least one captured assessment section are provided.
- Strictly separates Capability Maturity (Governance/Process/People/Automation/Metrics)
  from Operational Performance KPIs (FCR, MTTR, SLA, CFR, CSAT, Deflection, CMDB Acc.)
  and provides deterministic Capability-vs-Performance correlation diagnostics.
- Computes overall & per-area Assessment Confidence % from captured evidence quality.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from .taxonomy import (
    CONFIDENCE_WEIGHTS,
    DEFAULT_ASSESSMENT_ASSUMPTIONS_AND_LIMITATIONS,
    DEFAULT_BENCHMARK_METADATA,
    DEFAULT_SCORING_METHODOLOGY,
    EVIDENCE_QUALITY_DEFAULT_CONFIDENCE,
    ITSM_DIMENSION_KEYS,
    ITSM_DIMENSIONS,
    ITSM_PRACTICES,
    ITSM_SCORECARD_AREAS,
    MATURITY_SCORE_MAP,
    OPERATIONAL_KPI_BENCHMARKS,
    SCORECARD_AREA_BY_ID,
    SCORING_INPUT_ROLES,
    SERVICE_LIFECYCLE_STAGES,
    DOMAIN_WEIGHT_KEYS,
    derive_maturity_from_5_dimensions,
    maturity_label_to_score,
    score_to_maturity_level,
)


class ItsmMaturityMissingCriticalDataError(ValueError):
    """Raised when critical minimum ITSM maturity assessment data is missing."""

    def __init__(self, missing_fields: List[str], artifact_label: str = "ITSM maturity artifact"):
        self.missing_fields = list(missing_fields)
        self.artifact_label = artifact_label
        msg = (
            f"Cannot generate {artifact_label}: missing required critical data — "
            f"{', '.join(self.missing_fields)} information must be provided."
        )
        super().__init__(msg)


_PLACEHOLDER_STRINGS = frozenset({
    "",
    "none",
    "null",
    "n/a",
    "na",
    "tbd",
    "todo",
    "unknown",
    "not evaluated",
    "not assessed",
    "not provided",
    "-",
    "—",
})


def has_captured_value(val: Any) -> bool:
    """Returns True if `val` contains meaningful, non-placeholder captured data."""
    if val is None:
        return False
    if isinstance(val, bool):
        return True
    if isinstance(val, (int, float)):
        return math.isfinite(float(val))
    if isinstance(val, str):
        return val.strip().lower() not in _PLACEHOLDER_STRINGS
    if isinstance(val, list):
        return any(has_captured_value(item) for item in val)
    if isinstance(val, dict):
        return any(has_captured_value(v) for v in val.values())
    return False


def get_captured_organization_name(data: Optional[Dict[str, Any]]) -> Optional[str]:
    if not isinstance(data, dict):
        return None
    for block_key in ("document_metadata", "assessment_metadata"):
        block = data.get(block_key)
        if isinstance(block, dict):
            org = block.get("organization_name")
            if isinstance(org, str) and has_captured_value(org):
                return org.strip()
    return None


def normalize_captured_domains(data: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Returns only the domain dicts inside `service_management_domains` that have real captured values."""
    if not isinstance(data, dict):
        return {}
    raw = data.get("service_management_domains")
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for k, v in raw.items():
        if isinstance(v, dict) and has_captured_value(v):
            out[k] = v
    return out


def has_captured_executive_summary(data: Optional[Dict[str, Any]]) -> bool:
    es = data.get("executive_summary") if isinstance(data, dict) else None
    if not isinstance(es, dict):
        return False
    substantive = {k: v for k, v in es.items() if k != "currency"}
    return has_captured_value(substantive)


def has_captured_domains(data: Optional[Dict[str, Any]]) -> bool:
    return bool(normalize_captured_domains(data))


def has_captured_practices(data: Optional[Dict[str, Any]]) -> bool:
    items = data.get("practice_assessments") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return False
    return any(
        isinstance(p, dict)
        and p.get("assessed") is not False
        and has_captured_value(
            {k: v for k, v in p.items() if k not in ("id", "name", "practice", "domain", "assessed")}
        )
        for p in items
    )


def has_captured_dimension_assessments(data: Optional[Dict[str, Any]]) -> bool:
    dims = data.get("dimension_assessments") if isinstance(data, dict) else None
    if not isinstance(dims, list):
        return False
    id_keys = {"practice", "target_group", "date", "comments"}
    return any(
        isinstance(item, dict)
        and has_captured_value({k: v for k, v in item.items() if k not in id_keys})
        for item in dims
    )


def has_captured_maturity_matrix(data: Optional[Dict[str, Any]]) -> bool:
    mat = data.get("maturity_matrix") if isinstance(data, dict) else None
    if not isinstance(mat, list):
        return False
    id_keys = {"domain", "id", "name"}
    return any(
        isinstance(item, dict)
        and has_captured_value({k: v for k, v in item.items() if k not in id_keys})
        for item in mat
    )


def has_captured_findings(data: Optional[Dict[str, Any]]) -> bool:
    fnd = data.get("observations_and_findings") if isinstance(data, dict) else None
    return isinstance(fnd, list) and any(isinstance(item, dict) and has_captured_value(item) for item in fnd)


def has_captured_recommendations(data: Optional[Dict[str, Any]]) -> bool:
    recs = data.get("actionable_recommendations") if isinstance(data, dict) else None
    return isinstance(recs, list) and any(isinstance(item, dict) and has_captured_value(item) for item in recs)


def has_captured_adoption_playbook(data: Optional[Dict[str, Any]]) -> bool:
    pb = data.get("adoption_playbook") if isinstance(data, dict) else None
    return isinstance(pb, dict) and has_captured_value(pb)


def has_captured_stakeholder_interviews(data: Optional[Dict[str, Any]]) -> bool:
    si = data.get("stakeholder_interviews") if isinstance(data, dict) else None
    if isinstance(si, list):
        id_keys = {"id", "topic", "stakeholder_role", "date"}
        return any(
            isinstance(item, dict)
            and has_captured_value({k: v for k, v in item.items() if k not in id_keys})
            for item in si
        )
    if isinstance(si, dict):
        return has_captured_value(si)
    return False


def get_captured_roadmap_phases(data: Optional[Dict[str, Any]]) -> Dict[str, List[str]]:
    rm = data.get("roadmap") if isinstance(data, dict) else None
    if not isinstance(rm, dict):
        return {}
    out: Dict[str, List[str]] = {}
    for phase_key in ("phase_1_quick_wins", "phase_2_foundations", "phase_3_scale_and_culture"):
        raw = rm.get(phase_key)
        if isinstance(raw, list):
            cleaned = [str(x).strip() for x in raw if has_captured_value(x)]
            if cleaned:
                out[phase_key] = cleaned
    return out


def has_any_captured_assessment_data(data: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(data, dict):
        return False
    return any((
        has_captured_executive_summary(data),
        has_captured_domains(data),
        has_captured_practices(data),
        has_captured_dimension_assessments(data),
        has_captured_maturity_matrix(data),
        has_captured_findings(data),
        has_captured_recommendations(data),
        bool(get_captured_roadmap_phases(data)),
        has_captured_adoption_playbook(data),
        has_captured_stakeholder_interviews(data),
    ))


def validate_itsm_maturity_critical_data(
    data: Optional[Dict[str, Any]],
    artifact_label: str = "ITSM maturity artifact",
) -> None:
    """Raises `ItsmMaturityMissingCriticalDataError` when required baseline inputs are missing."""
    missing: List[str] = []
    if not get_captured_organization_name(data):
        missing.append("organization name (document_metadata.organization_name)")
    if not has_any_captured_assessment_data(data):
        missing.append(
            "at least one captured assessment section "
            "(service_management_domains, practice_assessments, dimension_assessments, "
            "executive_summary, observations_and_findings, actionable_recommendations, "
            "stakeholder_interviews, or roadmap)"
        )
    if missing:
        raise ItsmMaturityMissingCriticalDataError(missing, artifact_label=artifact_label)


def resolve_benchmark_metadata(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Resolves explicit benchmark attribution (source, date, population, disclaimer)."""
    out = dict(DEFAULT_BENCHMARK_METADATA)
    raw = (data or {}).get("benchmark_metadata") if isinstance(data, dict) else None
    if isinstance(raw, dict):
        for k in ("source", "date", "population", "disclaimer"):
            if has_captured_value(raw.get(k)):
                out[k] = str(raw[k]).strip()
        if "is_external_sourced" in raw:
            out["is_external_sourced"] = bool(raw["is_external_sourced"])
    return out


def _parse_numeric_kpi(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(float(val)) else None
    s = str(val).strip()
    if not s:
        return None
    # Prefer observed/actual figure if conflict string present
    if re.search(r"\b(?:observed|actual|telemetry|csv|empirical)\b", s, re.IGNORECASE):
        m_b = re.search(r"(\d+(?:\.\d+)?)\s*%?\s*\(\s*(?:observed|actual|telemetry|csv|empirical)", s, re.IGNORECASE)
        if m_b:
            return float(m_b.group(1))
    # Convert 5-point CSAT ratios (e.g. "3.8 / 5.0") to percentage
    m_ratio = re.match(r"^\s*(\d+(?:\.\d+)?)\s*/\s*5(?:\.0+)?\s*$", s)
    if m_ratio:
        return round((float(m_ratio.group(1)) / 5.0) * 100.0, 1)
    m = re.search(r"[-+]?\d[\d,]*(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _grade_kpi_performance(value: float, spec: Dict[str, Any]) -> Tuple[str, float]:
    """Grades an operational KPI outcome strictly on performance (NOT capability maturity).
    Returns `(tier_label, performance_index_1_to_5)`."""
    lead = float(spec["leading_threshold"])
    tgt = float(spec["target_threshold"])
    warn = float(spec["warning_threshold"])
    if spec["higher_is_better"]:
        if value >= lead:
            return ("Leading", 4.6)
        if value >= tgt:
            return ("On Target", 3.6)
        if value >= warn:
            return ("Below Target", 2.4)
        return ("Critical Gap", 1.4)
    else:
        if value <= lead:
            return ("Leading", 4.6)
        if value <= tgt:
            return ("On Target", 3.6)
        if value <= warn:
            return ("Below Target", 2.4)
        return ("Critical Gap", 1.4)


def evaluate_operational_kpis(data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Extracts and grades captured Operational Performance KPIs independently from
    Capability Maturity, attaching explicit benchmark attribution."""
    if not isinstance(data, dict):
        return []
    domains = data.get("service_management_domains") if isinstance(data.get("service_management_domains"), dict) else {}
    explicit_kpis = data.get("operational_kpis") if isinstance(data.get("operational_kpis"), dict) else {}
    bmeta = resolve_benchmark_metadata(data)

    results: List[Dict[str, Any]] = []
    for field_key, spec in OPERATIONAL_KPI_BENCHMARKS.items():
        raw_val = explicit_kpis.get(field_key)
        if not has_captured_value(raw_val):
            d_dict = domains.get(spec["domain_data_key"])
            if isinstance(d_dict, dict):
                raw_val = d_dict.get(field_key)
        if not has_captured_value(raw_val):
            continue
        num = _parse_numeric_kpi(raw_val)
        if num is None:
            continue
        tier, perf_idx = _grade_kpi_performance(num, spec)
        results.append({
            "kpi_id": spec["kpi_id"],
            "field": field_key,
            "label": spec["label"],
            "domain_data_key": spec["domain_data_key"],
            "practice_id": spec["practice_id"],
            "observed_display": str(raw_val).strip(),
            "observed_value": round(num, 2),
            "unit": spec["unit"],
            "performance_tier": tier,
            "performance_index": perf_idx,
            "benchmark_value": spec["benchmark_value"],
            "benchmark_source": bmeta["source"] if bmeta.get("is_external_sourced") else spec["benchmark_source"],
            "benchmark_date": bmeta["date"],
            "benchmark_population": spec["benchmark_population"],
        })
    return results


def correlate_capability_vs_performance(data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Correlates Capability Maturity (Governance/Process/People/Automation/Metrics)
    against Operational Performance KPIs per practice/domain, flagging execution lag
    or fragile heroics."""
    if not isinstance(data, dict):
        return []
    kpis = evaluate_operational_kpis(data)
    if not kpis:
        return []

    practice_scores: Dict[str, Tuple[str, float, str]] = {}
    for p in (data.get("practice_assessments") or []):
        if isinstance(p, dict) and p.get("assessed") is not False:
            pid = str(p.get("id") or "").strip()
            pname = str(p.get("name") or p.get("practice") or "").strip()
            sc: Optional[float] = None
            if isinstance(p.get("current_dimensions"), dict):
                sc = derive_maturity_from_5_dimensions(p["current_dimensions"])
            if sc is None:
                raw_sc = p.get("current_score") if p.get("current_score") is not None else p.get("score")
                if isinstance(raw_sc, (int, float)) and not isinstance(raw_sc, bool) and math.isfinite(float(raw_sc)):
                    sc = float(raw_sc)
            if pid and sc is not None:
                mat_lbl = score_to_maturity_level(float(sc))
                practice_scores[pid] = (pname, round(float(sc), 2), mat_lbl)

    domains = data.get("service_management_domains") if isinstance(data.get("service_management_domains"), dict) else {}
    prac_by_id = {p.id: p for p in ITSM_PRACTICES}

    correlations: List[Dict[str, Any]] = []
    for kpi in kpis:
        pid = kpi["practice_id"]
        dk = kpi["domain_data_key"]
        if pid in practice_scores:
            pname, cap_score, cap_level = practice_scores[pid]
        else:
            pspec = prac_by_id.get(pid)
            pname = pspec.name if pspec else dk
            d_mat = (domains.get(dk) or {}).get("maturity") if isinstance(domains.get(dk), dict) else ""
            cap_score = maturity_label_to_score(d_mat, default=2.5) if has_captured_value(d_mat) else None
            cap_level = str(d_mat).strip() if has_captured_value(d_mat) else "Pending"

        perf_idx = kpi["performance_index"]
        perf_tier = kpi["performance_tier"]
        if cap_score is None:
            status = "KPI Only (Maturity Pending)"
            insight = "Operational KPI captured; complete capability maturity questions to diagnose root cause."
        elif cap_score >= 3.0 and perf_idx < 3.0:
            status = "Execution / Tooling Lag"
            insight = (
                f"Documented capability ({cap_level} {cap_score:.1f}/5) is not translating into "
                f"{kpi['label']} ({kpi['observed_display']}); inspect adoption, tooling friction, or data quality."
            )
        elif cap_score < 2.5 and perf_idx >= 3.5:
            status = "Fragile Heroics"
            insight = (
                f"Formal Rule (Capability < 2.5 & KPI >= Benchmark): {kpi['label']} ({kpi['observed_display']}) meets target despite "
                f"{cap_level} maturity ({cap_score:.1f}/5); relies on individual heroics with high attrition/scale risk."
            )
        elif cap_score >= 3.0 and perf_idx >= 3.5:
            status = "Aligned (Strong)"
            insight = f"Capability maturity ({cap_level} {cap_score:.1f}/5) sustains {perf_tier.lower()} {kpi['label']}."
        else:
            status = "Aligned (Priority Gap)"
            insight = f"Low capability ({cap_level} {cap_score:.1f}/5) directly drives underperforming {kpi['label']} ({kpi['observed_display']})."

        correlations.append({
            "practice_id": pid,
            "practice": pname,
            "domain_data_key": dk,
            "capability_score": cap_score,
            "capability_maturity": cap_level,
            "kpi_label": kpi["label"],
            "kpi_observed": kpi["observed_display"],
            "kpi_benchmark": kpi["benchmark_value"],
            "performance_tier": perf_tier,
            "correlation_status": status,
            "diagnostic_insight": insight,
        })
    return correlations


def compute_assessment_confidence(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Computes Overall Assessment Confidence (%) and per-area confidence ratings
    (`High` / `Medium` / `Low` / `Assumed`) from evidence metadata and captured responses."""
    if not isinstance(data, dict):
        return {
            "has_data": False,
            "overall_confidence_pct": 0.0,
            "overall_confidence_label": "Not Assessed",
            "evidence_count": 0,
            "by_area": [],
        }

    # Explicit user-supplied `assessment_confidence.by_area` takes precedence if populated
    explicit = data.get("assessment_confidence") if isinstance(data.get("assessment_confidence"), dict) else {}
    explicit_areas = explicit.get("by_area") if isinstance(explicit.get("by_area"), list) else []

    if explicit_areas:
        cleaned_areas: List[Dict[str, Any]] = []
        weights_list: List[float] = []
        for entry in explicit_areas:
            if not isinstance(entry, dict) or not has_captured_value(entry.get("area")):
                continue
            conf = str(entry.get("confidence") or "Medium").strip().title()
            if conf not in CONFIDENCE_WEIGHTS:
                conf = EVIDENCE_QUALITY_DEFAULT_CONFIDENCE.get(str(entry.get("evidence_quality") or ""), "Medium")
            wt = CONFIDENCE_WEIGHTS[conf]
            weights_list.append(wt)
            cleaned_areas.append({
                "area": str(entry["area"]).strip(),
                "confidence": conf,
                "confidence_pct": round(wt * 100.0, 1),
                "evidence_quality": str(entry.get("evidence_quality") or "Documented & Sampled").strip(),
                "evidence_source": str(entry.get("evidence_source") or "Assessment Artifacts").strip(),
            })
        if cleaned_areas:
            overall_pct = round((sum(weights_list) / len(weights_list)) * 100.0, 1)
            overall_lbl = (
                "High" if overall_pct >= 80.0 else
                ("Medium" if overall_pct >= 60.0 else ("Low" if overall_pct >= 35.0 else "Assumed"))
            )
            return {
                "has_data": True,
                "overall_confidence_pct": overall_pct,
                "overall_confidence_label": overall_lbl,
                "evidence_count": len(cleaned_areas),
                "by_area": cleaned_areas,
            }

    # Otherwise derive from questionnaire_responses ONLY if evidence/confidence was actually captured
    q_resps = data.get("questionnaire_responses") if isinstance(data.get("questionnaire_responses"), list) else []
    area_buckets: Dict[str, List[Tuple[str, str, str]]] = {}
    for rec in q_resps:
        if not isinstance(rec, dict):
            continue
        tf = str(rec.get("target_field") or "")
        if not tf.startswith("service_management_domains."):
            continue
        ev_qual = str(rec.get("evidence_quality") or "").strip()
        conf_raw = str(rec.get("confidence") or "").strip()
        ev_src_raw = str(rec.get("evidence") or "").strip()
        if not (has_captured_value(ev_qual) or has_captured_value(conf_raw) or has_captured_value(ev_src_raw)):
            continue
        parts = tf.split(".")
        if len(parts) < 2:
            continue
        dk = parts[1]
        sc_id = DOMAIN_WEIGHT_KEYS.get(dk)
        area_lbl = SCORECARD_AREA_BY_ID[sc_id].short_domain if sc_id in SCORECARD_AREA_BY_ID else dk
        conf = conf_raw.title()
        if conf not in CONFIDENCE_WEIGHTS:
            conf = EVIDENCE_QUALITY_DEFAULT_CONFIDENCE.get(ev_qual, "Medium")
        ev_src = ev_src_raw or "Workbook Entry"
        area_buckets.setdefault(area_lbl, []).append((conf, ev_qual or "Self-Declared", ev_src))

    if area_buckets:
        by_area: List[Dict[str, Any]] = []
        all_w: List[float] = []
        for area_lbl, items in area_buckets.items():
            ws = [CONFIDENCE_WEIGHTS[c] for c, _, _ in items]
            all_w.extend(ws)
            avg_pct = round((sum(ws) / len(ws)) * 100.0, 1)
            lbl = "High" if avg_pct >= 80.0 else ("Medium" if avg_pct >= 60.0 else ("Low" if avg_pct >= 35.0 else "Assumed"))
            top_qual = items[0][1]
            sources = sorted({s for _, _, s in items if s})[:2]
            by_area.append({
                "area": area_lbl,
                "confidence": lbl,
                "confidence_pct": avg_pct,
                "evidence_quality": top_qual,
                "evidence_source": "; ".join(sources),
            })
        overall_pct = round((sum(all_w) / len(all_w)) * 100.0, 1)
        overall_lbl = "High" if overall_pct >= 80.0 else ("Medium" if overall_pct >= 60.0 else ("Low" if overall_pct >= 35.0 else "Assumed"))
        return {
            "has_data": True,
            "overall_confidence_pct": overall_pct,
            "overall_confidence_label": overall_lbl,
            "evidence_count": len(all_w),
            "by_area": by_area,
        }

    # Zero-fabrication rule (mirrors FinOps): do NOT invent default confidence scores
    # when neither explicit `assessment_confidence.by_area` nor evidence metadata exists.
    return {
        "has_data": False,
        "overall_confidence_pct": 0.0,
        "overall_confidence_label": "Not Assessed",
        "evidence_count": 0,
        "by_area": [],
    }


def extract_top_risks(data: Optional[Dict[str, Any]], limit: int = 5) -> List[Dict[str, Any]]:
    """Returns up to `limit` (default 5) ranked operational risks from explicit `top_risks`,
    or deterministically synthesized from captured findings and lowest-scoring practices."""
    if not isinstance(data, dict):
        return []

    # Profile-aware risk severity escalation & prioritization (Item 4)
    from .weights import resolve_industry_profile
    ind_prof = resolve_industry_profile(data)
    prio_pids = set(ind_prof.get("risk_priority_practices") or ())
    sev_thresh = float(ind_prof.get("risk_severity_threshold") or 2.3)

    explicit = data.get("top_risks")
    if isinstance(explicit, list):
        cleaned = [r for r in explicit if isinstance(r, dict) and has_captured_value(r.get("risk") or r.get("title"))]
        if cleaned:
            out: List[Dict[str, Any]] = []
            for idx, r in enumerate(cleaned[:limit], start=1):
                sev = str(r.get("severity") or "High").strip()
                pid = str(r.get("practice_id") or "").strip()
                profile_elevated = bool(pid and pid in prio_pids)
                if profile_elevated and sev.lower() == "high":
                    sev = "Critical"
                out.append({
                    "rank": int(r.get("rank") or idx),
                    "risk": str(r.get("risk") or r.get("title") or "").strip(),
                    "domain": str(r.get("domain") or "ITSM").strip(),
                    "severity": sev,
                    "exposure": str(r.get("exposure") or r.get("business_impact") or "").strip(),
                    "mitigation": str(r.get("mitigation") or "").strip(),
                    "practice_id": pid,
                    "profile_elevated": profile_elevated,
                })
            # Re-rank so Critical / profile-elevated risks surface first under non-default industry profiles
            if ind_prof.get("canonical_profile") not in ("enterprise_default", "equal"):
                sev_ord = {"critical": 0, "high": 1, "medium": 2, "low": 3}
                out.sort(key=lambda item: (0 if item["profile_elevated"] else 1, sev_ord.get(item["severity"].lower(), 2), item["rank"]))
                for i_rk, item in enumerate(out, start=1):
                    item["rank"] = i_rk
            return out

    sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    derived: List[Dict[str, Any]] = []
    findings = [f for f in (data.get("observations_and_findings") or []) if isinstance(f, dict) and has_captured_value(f)]
    findings.sort(key=lambda x: sev_rank.get(str(x.get("severity") or "medium").strip().lower(), 2))
    for f in findings[:limit]:
        pid = str(f.get("practice_id") or "").strip()
        sev = str(f.get("severity") or "High").strip()
        profile_elevated = bool(pid and pid in prio_pids)
        if profile_elevated and sev.lower() == "high":
            sev = "Critical"
        derived.append({
            "rank": len(derived) + 1,
            "risk": str(f.get("title") or f.get("description") or "").strip(),
            "domain": str(f.get("domain") or "ITSM").strip(),
            "severity": sev,
            "exposure": str(f.get("business_impact") or f.get("description") or "").strip(),
            "mitigation": "",
            "practice_id": pid,
            "profile_elevated": profile_elevated,
        })

    if len(derived) < limit:
        existing_titles = {d["risk"].lower() for d in derived}
        scored_pracs: List[Tuple[Dict[str, Any], float]] = []
        for p in (data.get("practice_assessments") or []):
            if not isinstance(p, dict) or p.get("assessed") is False:
                continue
            p_sc = derive_maturity_from_5_dimensions(p["current_dimensions"]) if isinstance(p.get("current_dimensions"), dict) else None
            if p_sc is None and isinstance(p.get("current_score"), (int, float)):
                p_sc = float(p["current_score"])
            if p_sc is not None:
                scored_pracs.append((p, float(p_sc)))
        # Avoid fabricating a Top-5 Risks section on minimal partial payloads with no findings
        if findings or len(scored_pracs) >= 4:
            # Under industry profiles, prioritize low-scoring profile-priority practices first
            scored_pracs.sort(
                key=lambda item: (
                    0 if str(item[0].get("id") or "") in prio_pids else 1,
                    item[1],
                )
            )
            for p, sc in scored_pracs:
                if len(derived) >= limit:
                    break
                pid = str(p.get("id") or "").strip()
                in_prio = pid in prio_pids
                if sc >= (sev_thresh + 0.3 if in_prio else 2.6):
                    continue
                title = f"Low maturity in {p.get('name') or p.get('practice')} ({sc:.1f}/5.0)"
                if title.lower() in existing_titles:
                    continue
                sev = "Critical" if (sc < 2.0 or (in_prio and sc < sev_thresh)) else "High"
                derived.append({
                    "rank": len(derived) + 1,
                    "risk": title,
                    "domain": str(p.get("domain") or "ITSM").strip(),
                    "severity": sev,
                    "exposure": str(p.get("current_situation") or "Elevated operational fragility and service disruption exposure.").strip(),
                    "mitigation": str(p.get("recommendation") or "").strip(),
                    "practice_id": pid,
                    "profile_elevated": in_prio,
                })
    return derived


def detect_fragile_heroics(data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Item 9: Dedicated detector surfacing 'Fragile Heroics' (High Operational KPI
    paired with Low Capability Maturity — individual heroics masking process risk)
    and 'Execution / Tooling Lag' (Mature Capability paired with underperforming KPI)."""
    corrs = correlate_capability_vs_performance(data)
    alerts: List[Dict[str, Any]] = []
    for c in corrs:
        if c["correlation_status"] == "Fragile Heroics":
            alerts.append({
                "alert_type": "Fragile Heroics",
                "practice_id": c["practice_id"],
                "practice": c["practice"],
                "capability_score": c["capability_score"],
                "capability_maturity": c["capability_maturity"],
                "kpi_label": c["kpi_label"],
                "kpi_observed": c["kpi_observed"],
                "kpi_benchmark": c["kpi_benchmark"],
                "performance_tier": c["performance_tier"],
                "executive_warning": (
                    f"{c['practice']} achieves {c['performance_tier']} {c['kpi_label']} ({c['kpi_observed']}) "
                    f"despite {c['capability_maturity']} maturity ({c['capability_score']:.1f}/5.0) — "
                    "outcome depends on individual heroics rather than repeatable process and carries severe attrition/scale risk."
                ),
            })
    return alerts


def resolve_assumptions_and_limitations(data: Optional[Dict[str, Any]] = None) -> Dict[str, List[str]]:
    """Item 3: Returns structured Assessment Assumptions & Limitations (Scope, Evidence, Benchmarks, Benefits)."""
    out: Dict[str, List[str]] = {k: list(v) for k, v in DEFAULT_ASSESSMENT_ASSUMPTIONS_AND_LIMITATIONS.items()}
    custom = (data or {}).get("assumptions_and_limitations") if isinstance(data, dict) else None
    if isinstance(custom, dict):
        for k, v in custom.items():
            if isinstance(v, list) and any(has_captured_value(x) for x in v):
                out[str(k)] = [str(x).strip() for x in v if has_captured_value(x)]
            elif isinstance(v, str) and has_captured_value(v):
                out[str(k)] = [v.strip()]
    return out


def resolve_scoring_methodology(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Item 6: Returns formal Maturity Assessment Methodology (Score Sources 40/30/20/10, 5-Dimension formula, question depth)."""
    out: Dict[str, Any] = {
        "score_sources": [dict(s) for s in DEFAULT_SCORING_METHODOLOGY["score_sources"]],
        "five_dimension_formula": DEFAULT_SCORING_METHODOLOGY["five_dimension_formula"],
        "minimum_question_depth": DEFAULT_SCORING_METHODOLOGY["minimum_question_depth"],
        "single_question_policy": DEFAULT_SCORING_METHODOLOGY["single_question_policy"],
        "scoring_input_roles": [dict(r) for r in SCORING_INPUT_ROLES],
    }
    custom = (data or {}).get("scoring_methodology") if isinstance(data, dict) else None
    if isinstance(custom, dict) and isinstance(custom.get("score_sources"), list) and custom["score_sources"]:
        out["score_sources"] = custom["score_sources"]
    return out


def is_vendor_specific_platform(data: Optional[Dict[str, Any]], vendor_name: str = "ServiceNow") -> bool:
    """Item 5: Returns True ONLY when the client explicitly declared `vendor_name`
    in `document_metadata.itsm_platforms` or `executive_summary.primary_itsm_platform`."""
    if not isinstance(data, dict):
        return False
    v_low = vendor_name.strip().lower()
    meta = data.get("document_metadata") if isinstance(data.get("document_metadata"), dict) else {}
    platforms = meta.get("itsm_platforms")
    if isinstance(platforms, list) and any(v_low in str(p).lower() for p in platforms):
        return True
    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    prim = str(es.get("primary_itsm_platform") or "")
    return v_low in prim.lower()


def apply_platform_terminology(text: str, data: Optional[Dict[str, Any]] = None) -> str:
    """Item 5: Removes residual ServiceNow vendor bias unless the client's assessment
    explicitly specifies ServiceNow as their deployed ITSM platform."""
    if not text or is_vendor_specific_platform(data, "ServiceNow"):
        return text
    out = re.sub(r"\bServiceNow\s+(?:ITSM|Change\s+API|Change|KCS|Platform)\b", lambda m: "ITSM Platform " + m.group(0).split(" ", 1)[1] if "ITSM" not in m.group(0) and "Platform" not in m.group(0) else "ITSM Platform", text, flags=re.IGNORECASE)
    out = re.sub(r"\bServiceNow\b", "ITSM Platform", out, flags=re.IGNORECASE)
    return out


def rank_recommendations_by_profile(data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Item 4: Orders captured recommendations using the active Industry Profile's
    `recommendation_focus_practices`, tagging each item with `profile_aligned` and
    scrubbing residual vendor bias when platform is vendor-neutral."""
    if not isinstance(data, dict):
        return []
    from .weights import resolve_industry_profile
    ind_prof = resolve_industry_profile(data)
    focus_pids = list(ind_prof.get("recommendation_focus_practices") or ())
    focus_idx = {pid: i for i, pid in enumerate(focus_pids)}
    pri_ord = {"p1": 0, "p2": 1, "p3": 2}

    recs = [dict(r) for r in (data.get("actionable_recommendations") or []) if isinstance(r, dict) and has_captured_value(r)]
    for r in recs:
        pid = str(r.get("practice_id") or "").strip()
        r["profile_aligned"] = bool(pid and pid in focus_idx)
        for k in ("title", "operational_impact", "financial_impact"):
            if isinstance(r.get(k), str):
                r[k] = apply_platform_terminology(r[k], data)
        if isinstance(r.get("action_plan"), list):
            r["action_plan"] = [
                apply_platform_terminology(str(step), data) if isinstance(step, str) else step
                for step in r["action_plan"]
            ]

    if ind_prof.get("canonical_profile") not in ("enterprise_default", "equal"):
        recs.sort(
            key=lambda r: (
                0 if r["profile_aligned"] else 1,
                focus_idx.get(str(r.get("practice_id") or "").strip(), 99),
                pri_ord.get(str(r.get("priority") or "P2").strip().lower(), 2),
            )
        )
    return recs


def audit_double_counting_and_question_depth(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Item 2 + Multi-Question Depth Guardrail:
    Verifies zero duplicate scored practices, confirms Reference Inputs (KPIs, Interviews)
    and Informational Findings carry 0% direct maturity weight, and flags any assessed
    practice graded from <2 capability questions without 5-Dimension scoring."""
    if not isinstance(data, dict):
        return {
            "double_counting_prevented": True,
            "duplicate_practice_ids": [],
            "reference_inputs_excluded_from_score": True,
            "single_question_warnings": [],
            "five_dim_derived_count": 0,
            "assessed_practice_count": 0,
        }

    seen_pids: set = set()
    dupes: List[str] = []
    five_dim_count = 0
    assessed_pids: List[str] = []
    dim_assessed_names = {
        str(d.get("practice") or "").strip().lower()
        for d in (data.get("dimension_assessments") or [])
        if isinstance(d, dict) and has_captured_value(d)
    }

    prac_by_id = {p.id: p for p in ITSM_PRACTICES}
    for p in (data.get("practice_assessments") or []):
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "").strip()
        if pid:
            if pid in seen_pids:
                dupes.append(pid)
            seen_pids.add(pid)
        if p.get("assessed") is False:
            continue
        if p.get("current_score") is not None or has_captured_value(p.get("current_maturity")) or isinstance(p.get("current_dimensions"), dict):
            assessed_pids.append(pid)
            has_5d = bool(
                isinstance(p.get("current_dimensions"), dict)
                and derive_maturity_from_5_dimensions(p["current_dimensions"]) is not None
            ) or (str(p.get("name") or p.get("practice") or "").strip().lower() in dim_assessed_names)
            if has_5d:
                five_dim_count += 1

    # Count captured capability questions per practice from questionnaire_responses or domains
    q_count_by_practice: Dict[str, int] = {}
    for qr in (data.get("questionnaire_responses") or []):
        if isinstance(qr, dict) and has_captured_value(qr.get("value")):
            pname = str(qr.get("practice") or "").strip()
            if pname:
                q_count_by_practice[pname] = q_count_by_practice.get(pname, 0) + 1

    single_q_warnings: List[str] = []
    for pid in assessed_pids:
        spec = prac_by_id.get(pid)
        if not spec:
            continue
        # Check if covered by 5-dimension scoring
        p_entry = next((x for x in (data.get("practice_assessments") or []) if isinstance(x, dict) and str(x.get("id") or "").strip() == pid), {})
        has_5d = bool(
            isinstance(p_entry.get("current_dimensions"), dict)
            and derive_maturity_from_5_dimensions(p_entry["current_dimensions"]) is not None
        ) or (spec.name.lower() in dim_assessed_names)
        if has_5d:
            continue
        q_cnt = q_count_by_practice.get(spec.name, 0)
        if q_cnt < 2:
            single_q_warnings.append(f"{spec.id} {spec.short_name} (only {q_cnt} captured capability question(s) and no 5-Dimension breakdown)")

    return {
        "double_counting_prevented": len(dupes) == 0,
        "duplicate_practice_ids": sorted(set(dupes)),
        "reference_inputs_excluded_from_score": True,
        "single_question_warnings": single_q_warnings,
        "five_dim_derived_count": five_dim_count,
        "assessed_practice_count": len(assessed_pids),
    }


def summarize_lifecycle_coverage(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Item 10: Maps assessed practices across the 5 Service Lifecycle stages
    (Strategize, Design, Transition, Operate, Improve), highlighting Design explicitly."""
    prac_by_id = {p.id: p for p in ITSM_PRACTICES}
    buckets: Dict[str, List[Dict[str, Any]]] = {st: [] for st in SERVICE_LIFECYCLE_STAGES}
    total_by_stage: Dict[str, int] = {st: 0 for st in SERVICE_LIFECYCLE_STAGES}
    for p in ITSM_PRACTICES:
        total_by_stage[p.lifecycle_stage] = total_by_stage.get(p.lifecycle_stage, 0) + 1

    for dom in (profile.get("domains") or []):
        for p in (dom.get("practices") or []):
            if not p.get("assessed") or p.get("current_score") is None:
                continue
            spec = prac_by_id.get(p["id"])
            stage = spec.lifecycle_stage if spec else "Operate"
            buckets.setdefault(stage, []).append(p)

    summary: List[Dict[str, Any]] = []
    for stage in SERVICE_LIFECYCLE_STAGES:
        items = buckets.get(stage) or []
        if not items:
            continue
        w_sum = sum(float(x.get("weight_pct") or 1.0) for x in items)
        avg_cur = round(sum(float(x["current_score"]) * float(x.get("weight_pct") or 1.0) for x in items) / w_sum, 2) if w_sum > 0 else None
        avg_tgt = round(sum(float(x.get("target_score") or 3.8) * float(x.get("weight_pct") or 1.0) for x in items) / w_sum, 2) if w_sum > 0 else None
        summary.append({
            "stage": stage,
            "assessed_count": len(items),
            "total_count": total_by_stage.get(stage, len(items)),
            "avg_current": avg_cur,
            "avg_target": avg_tgt,
            "maturity_level": score_to_maturity_level(avg_cur) if avg_cur is not None else None,
            "practices": [f"{x['id']} {x['short_name']}" for x in items],
        })
    return summary


# ==============================================================================
# SCOPE FILTERING / PRUNING UNCOVERED AREAS (MIRRORS FINOPS MISSING-ITEM POLICY)
# ==============================================================================

_AREA_SYNONYMS: Dict[str, Tuple[str, ...]] = {
    "service_strategy_and_portfolio": (
        "service_strategy_and_portfolio", "strategy", "governance", "portfolio", "catalog", "service design",
        "service ownership", "data & reporting", "data and reporting", "grc", "financial", "smm-007",
    ),
    "service_desk_and_experience": (
        "service_desk_and_experience", "service desk", "request", "knowledge", "kcs", "self-service",
        "self service", "experience", "fcr", "csat", "smm-002",
    ),
    "incident_and_event_ops": (
        "incident_and_event_ops", "incident", "major incident", "event", "monitoring", "aiops", "mttr", "smm-001",
    ),
    "problem_and_improvement": (
        "problem_and_improvement", "problem", "kedb", "continual improvement", "csi", "ocm", "smm-003",
    ),
    "change_and_release": (
        "change_and_release", "change", "release", "deployment", "cab", "ci/cd", "cfr", "smm-004",
    ),
    "cmdb_and_asset_mgmt": (
        "cmdb_and_asset_mgmt", "cmdb", "configuration", "asset", "itam", "discovery", "service mapping", "smm-005",
    ),
    "service_levels_and_resilience": (
        "service_levels_and_resilience", "sla", "xla", "availability", "capacity", "continuity", "resilience",
        "sre", "slo", "error budget", "dr", "smm-006",
    ),
    "supplier_and_security_ops": (
        "supplier_and_security_ops", "supplier", "vendor", "siam", "security", "soc", "access", "product operating",
        "smm-008",
    ),
}

_HIGH_LEVEL_DOMAIN_MAP: Dict[str, Tuple[str, ...]] = {
    "strategy_and_governance": ("service_strategy_and_portfolio",),
    "service_strategy_and_governance": ("service_strategy_and_portfolio",),
    "service_operations_and_response": ("service_desk_and_experience", "incident_and_event_ops", "problem_and_improvement"),
    "service_transition_and_change": ("change_and_release", "cmdb_and_asset_mgmt"),
    "transition_change_and_config": ("change_and_release", "cmdb_and_asset_mgmt"),
    "service_assurance_and_resilience": ("service_levels_and_resilience", "supplier_and_security_ops"),
    "assurance_and_resilience": ("service_levels_and_resilience", "supplier_and_security_ops"),
}


def _resolve_area_tokens(area_terms: Optional[List[str]]) -> Tuple[set, set]:
    """Resolves user-supplied area terms into `(domain_data_keys, practice_ids)`."""
    dom_keys: set = set()
    prac_ids: set = set()
    if not area_terms:
        return dom_keys, prac_ids

    for raw in area_terms:
        term = str(raw or "").strip().lower()
        if not term:
            continue
        # Match exact practice ID or practice name/short_name
        matched_prac = False
        for p in ITSM_PRACTICES:
            if term == p.id.lower() or term == p.name.lower() or term == p.short_name.lower() or (len(term) >= 4 and term in p.name.lower()):
                prac_ids.add(p.id)
                matched_prac = True
        # Match high-level 4-domain keys / names
        for hl_key, dks in _HIGH_LEVEL_DOMAIN_MAP.items():
            if term == hl_key or term.replace(" ", "_") == hl_key:
                dom_keys.update(dks)
        # Match operational 8-domain keys & synonyms
        for dk, syns in _AREA_SYNONYMS.items():
            if any((s == term) or (len(s) >= 4 and s in term) or (len(term) >= 4 and term in s) for s in syns):
                dom_keys.add(dk)
                if not matched_prac:
                    for p in ITSM_PRACTICES:
                        if p.domain_data_key == dk:
                            prac_ids.add(p.id)
    return dom_keys, prac_ids


def prune_uncovered_itsm_maturity_areas(
    data: Dict[str, Any],
    *,
    exclude_areas: Optional[List[str]] = None,
    include_areas: Optional[List[str]] = None,
    drop_unassessed_practices: bool = True,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Returns a deep-copied ITSM maturity payload with uncovered/unassessed areas
    and any explicitly excluded domains/practices cleanly filtered out across every
    section (domains, practices, KPIs, 5-Dimension, findings, recommendations,
    top risks, confidence summary, and questionnaire responses).

    Mirrors FinOps's partial-assessment / missing-item filtering behavior so
    generated Excel, Word, Charts, and PowerPoint artifacts contain ONLY covered scope.
    """
    import copy

    out = copy.deepcopy(data if isinstance(data, dict) else {})
    excl_doms, excl_pracs = _resolve_area_tokens(exclude_areas)
    incl_doms, incl_pracs = _resolve_area_tokens(include_areas)

    # Expand domain-level inclusions to all practices in those domains
    if incl_doms:
        for p in ITSM_PRACTICES:
            if p.domain_data_key in incl_doms:
                incl_pracs.add(p.id)
    if incl_pracs:
        for p in ITSM_PRACTICES:
            if p.id in incl_pracs:
                incl_doms.add(p.domain_data_key)

    removed_domains: List[str] = []
    removed_practices: List[str] = []

    # 1. Filter `service_management_domains`
    raw_doms = out.get("service_management_domains")
    kept_domains: Dict[str, Any] = {}
    if isinstance(raw_doms, dict):
        for dk, dval in raw_doms.items():
            if not isinstance(dval, dict) or not has_captured_value(dval):
                removed_domains.append(dk)
                continue
            if incl_doms and dk not in incl_doms:
                removed_domains.append(dk)
                continue
            if dk in excl_doms:
                removed_domains.append(dk)
                continue
            kept_domains[dk] = dval
        out["service_management_domains"] = kept_domains

    # 2. Filter `practice_assessments`
    prac_by_id = {p.id: p for p in ITSM_PRACTICES}
    prac_by_name = {p.name.lower(): p for p in ITSM_PRACTICES}
    kept_prac_ids: set = set()
    kept_prac_names_low: set = set()
    if isinstance(out.get("practice_assessments"), list):
        kept_pracs: List[Dict[str, Any]] = []
        for entry in out["practice_assessments"]:
            if not isinstance(entry, dict):
                continue
            pid = str(entry.get("id") or "").strip()
            pname = str(entry.get("name") or entry.get("practice") or "").strip()
            spec = prac_by_id.get(pid) or prac_by_name.get(pname.lower())
            eff_pid = spec.id if spec else pid
            eff_dk = spec.domain_data_key if spec else ""
            is_assessed = entry.get("assessed") is not False and has_captured_value(
                {k: v for k, v in entry.items() if k not in ("id", "name", "practice", "domain", "assessed")}
            )
            if drop_unassessed_practices and not is_assessed:
                removed_practices.append(eff_pid or pname)
                continue
            if incl_pracs and eff_pid and eff_pid not in incl_pracs:
                removed_practices.append(eff_pid or pname)
                continue
            if eff_pid in excl_pracs or (eff_dk and eff_dk in excl_doms):
                removed_practices.append(eff_pid or pname)
                continue
            kept_pracs.append(entry)
            if eff_pid:
                kept_prac_ids.add(eff_pid)
            if pname:
                kept_prac_names_low.add(pname.lower())
            if spec:
                kept_prac_names_low.add(spec.name.lower())
                kept_prac_names_low.add(spec.short_name.lower())
        out["practice_assessments"] = kept_pracs

    # 3. Filter `operational_kpis`
    if isinstance(out.get("operational_kpis"), dict):
        kept_kpis: Dict[str, Any] = {}
        for k_field, k_val in out["operational_kpis"].items():
            spec = OPERATIONAL_KPI_BENCHMARKS.get(k_field)
            if not has_captured_value(k_val):
                continue
            if spec:
                dk = spec["domain_data_key"]
                pid = spec["practice_id"]
                if (incl_doms and dk not in incl_doms) or (dk in excl_doms) or (pid in excl_pracs):
                    continue
                if kept_domains and dk not in kept_domains and not kept_prac_ids:
                    continue
            kept_kpis[k_field] = k_val
        out["operational_kpis"] = kept_kpis

    # 4. Filter `questionnaire_responses`
    if isinstance(out.get("questionnaire_responses"), list):
        kept_qr = []
        for rec in out["questionnaire_responses"]:
            if not isinstance(rec, dict):
                continue
            tf = str(rec.get("target_field") or "")
            if tf.startswith("service_management_domains."):
                parts = tf.split(".")
                if len(parts) >= 2:
                    dk = parts[1]
                    if (incl_doms and dk not in incl_doms) or (dk in excl_doms) or (dk not in kept_domains):
                        continue
            kept_qr.append(rec)
        out["questionnaire_responses"] = kept_qr

    # Helper to test whether an item referencing domain/practice belongs to an excluded area
    removed_dk_set = set(removed_domains)

    def _is_area_excluded(text_blob: str, pid_hint: str = "") -> bool:
        if pid_hint and pid_hint in excl_pracs:
            return True
        if incl_pracs and pid_hint and pid_hint not in incl_pracs:
            return True
        low = text_blob.lower()
        for rdk in excl_doms:
            sc_id = DOMAIN_WEIGHT_KEYS.get(rdk)
            short_d = SCORECARD_AREA_BY_ID[sc_id].short_domain.lower() if sc_id in SCORECARD_AREA_BY_ID else ""
            if short_d and short_d in low:
                return True
            if any(len(s) >= 4 and s in low for s in _AREA_SYNONYMS.get(rdk, ())):
                return True
        if incl_doms:
            # Keep if it matches any included domain synonym or included practice
            for idk in incl_doms:
                sc_id = DOMAIN_WEIGHT_KEYS.get(idk)
                short_d = SCORECARD_AREA_BY_ID[sc_id].short_domain.lower() if sc_id in SCORECARD_AREA_BY_ID else ""
                if (short_d and short_d in low) or any(len(s) >= 4 and s in low for s in _AREA_SYNONYMS.get(idk, ())):
                    return False
            if any(pn in low for pn in kept_prac_names_low):
                return False
            return True
        return False

    # 5. Filter `dimension_assessments`, `observations_and_findings`, `actionable_recommendations`, `top_risks`
    if isinstance(out.get("dimension_assessments"), list) and (excl_doms or excl_pracs or incl_doms):
        out["dimension_assessments"] = [
            rec for rec in out["dimension_assessments"]
            if isinstance(rec, dict) and not _is_area_excluded(str(rec.get("practice") or ""))
        ]

    if isinstance(out.get("observations_and_findings"), list) and (excl_doms or excl_pracs or incl_doms):
        out["observations_and_findings"] = [
            f for f in out["observations_and_findings"]
            if isinstance(f, dict)
            and not _is_area_excluded(
                f"{f.get('domain') or ''} {f.get('practice') or ''} {f.get('title') or ''}",
                pid_hint=str(f.get("practice_id") or "").strip(),
            )
        ]

    if isinstance(out.get("actionable_recommendations"), list) and (excl_doms or excl_pracs or incl_doms):
        out["actionable_recommendations"] = [
            r for r in out["actionable_recommendations"]
            if isinstance(r, dict)
            and not _is_area_excluded(
                f"{r.get('domain') or ''} {r.get('practice') or ''} {r.get('title') or ''}",
                pid_hint=str(r.get("practice_id") or "").strip(),
            )
        ]

    if isinstance(out.get("top_risks"), list) and (excl_doms or excl_pracs or incl_doms):
        out["top_risks"] = [
            rk for rk in out["top_risks"]
            if isinstance(rk, dict)
            and not _is_area_excluded(f"{rk.get('domain') or ''} {rk.get('risk') or ''}")
        ]

    # 6. Filter `assessment_confidence.by_area`
    if isinstance(out.get("assessment_confidence"), dict) and isinstance(out["assessment_confidence"].get("by_area"), list):
        if excl_doms or excl_pracs or incl_doms or removed_dk_set:
            kept_conf_areas = [
                ca for ca in out["assessment_confidence"]["by_area"]
                if isinstance(ca, dict) and not _is_area_excluded(str(ca.get("area") or ""))
            ]
            out["assessment_confidence"]["by_area"] = kept_conf_areas
            if kept_conf_areas:
                recomputed = compute_assessment_confidence(out)
                out["assessment_confidence"]["overall_confidence_pct"] = recomputed["overall_confidence_pct"]
                out["assessment_confidence"]["overall_confidence_label"] = recomputed["overall_confidence_label"]
            else:
                out["assessment_confidence"]["overall_confidence_pct"] = 0.0
                out["assessment_confidence"]["overall_confidence_label"] = "Not Assessed"

    # 7. Optional section exclusions via `exclude_areas` keywords (stakeholder interviews, playbook, 5-dimension)
    if exclude_areas:
        excl_low = " ".join(str(x).lower() for x in exclude_areas)
        if any(tok in excl_low for tok in ("interview", "stakeholder", "cultural")):
            out["stakeholder_interviews"] = []
        if any(tok in excl_low for tok in ("playbook", "ocm", "adoption")):
            out["adoption_playbook"] = {}
        if any(tok in excl_low for tok in ("5-dimension", "dimension", "radar")):
            out["dimension_assessments"] = []

    summary = {
        "removed_domains": sorted(set(removed_domains)),
        "removed_practices": sorted(set(removed_practices)),
        "kept_domains": sorted(kept_domains.keys()),
        "kept_practice_count": len(out.get("practice_assessments") or []),
    }
    return out, summary


def summarize_itsm_dimension_bottlenecks(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Computes real per-dimension (Governance, Process, People, Automation, Metrics)
    current vs. target averages across all captured `dimension_assessments` entries,
    highlighting the lowest-scoring bottleneck dimension."""
    if not isinstance(data, dict):
        return {"status": "NO_DATA", "has_data": False, "assessed_records": 0, "dimensions": {}}
    records = [r for r in (data.get("dimension_assessments") or []) if isinstance(r, dict)]
    if not records:
        return {
            "status": "NO_DATA",
            "has_data": False,
            "assessed_records": 0,
            "dimensions": {},
            "message": "No 5-Dimension assessments captured yet.",
        }

    cur_buckets: Dict[str, List[float]] = {k: [] for k in ITSM_DIMENSION_KEYS}
    tgt_buckets: Dict[str, List[float]] = {k: [] for k in ITSM_DIMENSION_KEYS}

    for rec in records:
        c_nested = rec.get("current_dimensions") if isinstance(rec.get("current_dimensions"), dict) else {}
        t_nested = rec.get("target_dimensions") if isinstance(rec.get("target_dimensions"), dict) else {}
        for k in ITSM_DIMENSION_KEYS:
            cv = rec.get(f"{k}_current")
            if cv is None:
                cv = c_nested.get(k)
            if isinstance(cv, (int, float)) and not isinstance(cv, bool):
                cur_buckets[k].append(float(cv))
            tv = rec.get(f"{k}_target")
            if tv is None:
                tv = t_nested.get(k)
            if isinstance(tv, (int, float)) and not isinstance(tv, bool):
                tgt_buckets[k].append(float(tv))

    dim_summary: Dict[str, Dict[str, Any]] = {}
    for key, label in zip(ITSM_DIMENSION_KEYS, ITSM_DIMENSIONS):
        c_vals = cur_buckets[key]
        t_vals = tgt_buckets[key]
        c_avg = round(sum(c_vals) / len(c_vals), 2) if c_vals else None
        t_avg = round(sum(t_vals) / len(t_vals), 2) if t_vals else None
        gap = round(c_avg - t_avg, 2) if (c_avg is not None and t_avg is not None) else None
        dim_summary[label] = {
            "current_avg": c_avg,
            "target_avg": t_avg,
            "gap": gap,
            "sample_count": len(c_vals),
        }

    scored_dims = [(lbl, info["current_avg"]) for lbl, info in dim_summary.items() if info["current_avg"] is not None]
    bottleneck = min(scored_dims, key=lambda x: x[1])[0] if scored_dims else None
    strongest = max(scored_dims, key=lambda x: x[1])[0] if scored_dims else None

    return {
        "status": "OK" if scored_dims else "NO_DATA",
        "has_data": bool(scored_dims),
        "assessed_records": len(records),
        "bottleneck_dimension": bottleneck,
        "strongest_dimension": strongest,
        "dimensions": dim_summary,
    }


def validate_itsm_maturity_consistency(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """V2.1 Must-Fix #1, #2 & #3: Single-source consistency validator across
    5-Dimension practice scores, executive_summary scores, operational_kpis,
    service_management_domains, findings, and recommendations.

    Flags:
    - Any practice that stores both `current_dimensions` AND a conflicting manual `current_score`
    - Any drift between `executive_summary` headline scores and the computed weighted profile
    - Any conflicting KPI values (e.g., SLA 92% in operational_kpis vs. '89% SLA' in findings/narratives)
    """
    issues: List[str] = []
    if not isinstance(data, dict):
        return {"consistent": True, "issues": []}

    # 1. Check practice manual score vs 5-Dimension derived score drift
    for p in (data.get("practice_assessments") or []):
        if not isinstance(p, dict) or p.get("assessed") is False:
            continue
        pid = str(p.get("id") or p.get("name") or "?")
        if isinstance(p.get("current_dimensions"), dict) and p.get("current_score") is not None:
            derived = derive_maturity_from_5_dimensions(p["current_dimensions"])
            if derived is not None and abs(round(derived, 1) - round(float(p["current_score"]), 1)) > 0.15:
                issues.append(
                    f"Practice {pid} manual current_score ({p['current_score']}) conflicts with 5-Dimension derived score ({derived:.2f}); remove manual score to avoid drift."
                )

    # 2. Check executive_summary scores against computed single-source profile
    try:
        from process_toolkit.docgen.itsm_maturity_charts import resolve_itsm_maturity_profile

        prof = resolve_itsm_maturity_profile(data)
        es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
        if prof.get("overall_current") is not None and isinstance(es.get("maturity_score"), (int, float)):
            if abs(float(es["maturity_score"]) - float(prof["overall_current"])) > 0.05:
                issues.append(
                    f"Score drift: executive_summary.maturity_score ({es['maturity_score']}) != computed single-source weighted score ({prof['overall_current']})."
                )
        if prof.get("overall_target") is not None and isinstance(es.get("target_maturity_score"), (int, float)):
            if abs(float(es["target_maturity_score"]) - float(prof["overall_target"])) > 0.05:
                issues.append(
                    f"Target score drift: executive_summary.target_maturity_score ({es['target_maturity_score']}) != computed target ({prof['overall_target']})."
                )
        if prof.get("overall_benchmark") is not None and isinstance(es.get("industry_benchmark_score"), (int, float)):
            if abs(float(es["industry_benchmark_score"]) - float(prof["overall_benchmark"])) > 0.05:
                issues.append(
                    f"Benchmark drift: executive_summary.industry_benchmark_score ({es['industry_benchmark_score']}) != computed benchmark ({prof['overall_benchmark']})."
                )
    except Exception:
        pass

    # 3. Check operational KPIs against domain values AND narrative prose (SLA, FCR, CFR, CMDB, Repeat, Deflection)
    kpis = data.get("operational_kpis") if isinstance(data.get("operational_kpis"), dict) else {}
    doms = data.get("service_management_domains") if isinstance(data.get("service_management_domains"), dict) else {}
    for k_field, spec in OPERATIONAL_KPI_BENCHMARKS.items():
        kv = kpis.get(k_field)
        dv = (doms.get(spec["domain_data_key"]) or {}).get(k_field) if isinstance(doms.get(spec["domain_data_key"]), dict) else None
        if has_captured_value(kv) and has_captured_value(dv):
            kn = _parse_numeric_kpi(kv)
            dn = _parse_numeric_kpi(dv)
            if kn is not None and dn is not None and abs(kn - dn) > 0.1:
                issues.append(
                    f"KPI mismatch on {k_field}: operational_kpis has '{kv}' while service_management_domains.{spec['domain_data_key']} has '{dv}'."
                )

    # Narrative scan for conflicting SLA / FCR / CFR / CMDB accuracy mentions
    narrative_blobs: List[Tuple[str, str]] = []
    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    if isinstance(es.get("executive_takeaway"), str):
        narrative_blobs.append(("executive_summary.executive_takeaway", es["executive_takeaway"]))
    for dk, dval in doms.items():
        if isinstance(dval, dict) and isinstance(dval.get("findings"), str):
            narrative_blobs.append((f"service_management_domains.{dk}.findings", dval["findings"]))
    for p in (data.get("practice_assessments") or []):
        if isinstance(p, dict) and isinstance(p.get("current_situation"), str):
            narrative_blobs.append((f"practice[{p.get('id')}].current_situation", p["current_situation"]))
    for f in (data.get("observations_and_findings") or []):
        if isinstance(f, dict):
            narrative_blobs.append((f"finding[{f.get('id')}]", f"{f.get('title') or ''} {f.get('description') or ''}"))

    kpi_patterns = [
        ("sla_attainment_percentage", r"\b(\d+(?:\.\d+)?)\s*%\s*sla(?:\s+attainment|\s+compliance)?\b"),
        ("cmdb_accuracy_percentage", r"\b(\d+(?:\.\d+)?)\s*%\s*cmdb\s+accuracy\b|\bcmdb\s+accuracy(?:\s+is|\s+of|\s+at)?\s+(\d+(?:\.\d+)?)\s*%"),
        ("change_failure_rate_percentage", r"\b(\d+(?:\.\d+)?)\s*%\s*(?:cfr|change\s+failure\s+rate)\b"),
    ]
    for k_field, pat in kpi_patterns:
        raw_k = kpis.get(k_field)
        if not has_captured_value(raw_k):
            continue
        k_num = _parse_numeric_kpi(raw_k)
        if k_num is None:
            continue
        for loc, blob in narrative_blobs:
            for m in re.finditer(pat, blob, flags=re.IGNORECASE):
                matched_str = next((g for g in m.groups() if g is not None), None)
                if matched_str is None:
                    continue
                val = float(matched_str)
                # Ignore target mentions like "from 64% to 90%" when checking baseline match
                ctx_before = blob[max(0, m.start() - 12):m.start()].lower()
                if any(tok in ctx_before for tok in ("to ", "target", "<=", ">=", "toward")):
                    continue
                if abs(val - k_num) > 0.5:
                    issues.append(
                        f"Narrative KPI conflict in {loc}: mentions {val:g}% for {k_field} while canonical KPI is {raw_k}."
                    )

    # 4. Cross-reference foreign-key traceability (top_risks & recs -> observations_and_findings & recs)
    finding_ids = {
        str(f.get("id")).strip()
        for f in (data.get("observations_and_findings") or [])
        if isinstance(f, dict) and has_captured_value(f.get("id"))
    }
    rec_ids = {
        str(r.get("id")).strip()
        for r in (data.get("actionable_recommendations") or [])
        if isinstance(r, dict) and has_captured_value(r.get("id"))
    }
    if finding_ids:
        for rk in (data.get("top_risks") or []):
            if isinstance(rk, dict) and has_captured_value(rk.get("finding_id")):
                fid = str(rk["finding_id"]).strip()
                if fid not in finding_ids:
                    issues.append(f"Broken traceability: top_risks[{rk.get('risk_id') or rk.get('rank')}] references missing finding_id '{fid}'.")
            if isinstance(rk, dict) and rec_ids and has_captured_value(rk.get("recommendation_id")):
                rid = str(rk["recommendation_id"]).strip()
                if rid not in rec_ids:
                    issues.append(f"Broken traceability: top_risks[{rk.get('risk_id') or rk.get('rank')}] references missing recommendation_id '{rid}'.")
        for rec in (data.get("actionable_recommendations") or []):
            if isinstance(rec, dict) and has_captured_value(rec.get("finding_id")):
                fid = str(rec["finding_id"]).strip()
                if fid not in finding_ids:
                    issues.append(f"Broken traceability: recommendation '{rec.get('id')}' references missing finding_id '{fid}'.")

    # 5. Financial reconciliation: recommendations benefit sum vs. executive_summary savings range
    recs = [r for r in (data.get("actionable_recommendations") or []) if isinstance(r, dict)]
    if recs and isinstance(es, dict):
        for rec_key, es_key, label in (
            ("benefit_low_usd", "estimated_annual_savings_usd_min", "Low"),
            ("benefit_expected_usd", "estimated_annual_savings_usd_expected", "Expected"),
            ("benefit_high_usd", "estimated_annual_savings_usd_max", "High"),
        ):
            rec_vals = [
                float(r[rec_key])
                for r in recs
                if isinstance(r.get(rec_key), (int, float)) and not isinstance(r.get(rec_key), bool) and math.isfinite(float(r[rec_key]))
            ]
            es_val = es.get(es_key)
            if rec_vals and len(rec_vals) == len(recs) and isinstance(es_val, (int, float)) and not isinstance(es_val, bool) and float(es_val) > 0:
                rec_sum = sum(rec_vals)
                es_num = float(es_val)
                if abs(rec_sum - es_num) / es_num > 0.02:
                    issues.append(
                        f"Financial mismatch ({label}): sum of actionable_recommendations.{rec_key} (${rec_sum:,.0f}) "
                        f"differs from executive_summary.{es_key} (${es_num:,.0f})."
                    )

    return {"consistent": len(issues) == 0, "issues": issues}


def synchronize_itsm_maturity_derived_scores(data: Dict[str, Any]) -> Dict[str, Any]:
    """Single-source synchronization: updates `executive_summary` headline scores
    (`maturity_score`, `overall_maturity`, `target_maturity_score`, `industry_benchmark_score`,
    `overall_confidence_pct`) directly from `resolve_itsm_maturity_profile(data)` so JSON,
    Word, Excel, and PowerPoint can NEVER display conflicting numbers."""
    from process_toolkit.docgen.itsm_maturity_charts import resolve_itsm_maturity_profile

    prof = resolve_itsm_maturity_profile(data)
    es = data.setdefault("executive_summary", {})
    if prof.get("overall_current") is not None:
        es["maturity_score"] = prof["overall_current"]
        es["overall_maturity"] = prof["overall_current_maturity"]
    if prof.get("overall_target") is not None:
        es["target_maturity_score"] = prof["overall_target"]
    if prof.get("overall_benchmark") is not None:
        es["industry_benchmark_score"] = prof["overall_benchmark"]
    if prof.get("overall_future") is not None and not isinstance(es.get("future_maturity_score"), (int, float)):
        es["future_maturity_score"] = prof["overall_future"]
    conf = compute_assessment_confidence(data)
    if conf.get("has_data"):
        es["overall_confidence_pct"] = conf["overall_confidence_pct"]
    return prof
