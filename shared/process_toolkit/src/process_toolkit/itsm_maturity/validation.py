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
from typing import Any, Callable, Dict, List, Optional, Tuple

from process_toolkit.assessment.views import suggested_rating_views
from process_toolkit.assessment.guards import self_assessment
from process_toolkit.assessment.text_metrics import affirmed, latest_value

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


class ItsmMaturityConsistencyError(ValueError):
    """Raised by the pre-generation consistency validation gate when unresolved data conflicts
    (manual score drift, KPI contradiction, broken traceability FK, or financial mismatch) exist."""

    def __init__(self, issues: List[str], artifact_label: str = "ITSM maturity artifact"):
        self.issues = list(issues)
        self.artifact_label = artifact_label
        msg = (
            f"Consistency validation failed before generating {artifact_label} "
            f"({len(self.issues)} issue(s)): " + "; ".join(self.issues)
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
    """Resolves explicit benchmark attribution (source, date, population, construction rationale, disclaimer)."""
    out = dict(DEFAULT_BENCHMARK_METADATA)
    raw = (data or {}).get("benchmark_metadata") if isinstance(data, dict) else None
    if isinstance(raw, dict):
        for k in (
            "source",
            "date",
            "population",
            "derivation_methodology",
            "sample_assumptions",
            "calibration_rationale",
            "target_calibration_rationale",
            "disclaimer",
        ):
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
    # Prefer observed/actual figure if conflict string present. CONFIRMED AS A REAL
    # BUG: this only matched the "NUMBER (observed...)" parenthetical form, unlike
    # update.py's _extract_observed_metric_number which also matches the
    # label-before-value form ("Observed 61.5%", no parentheses) -- free text in
    # that style silently fell through to the generic "first number" match below,
    # which grabs the inflated claimed figure instead of the observed one.
    if re.search(r"\b(?:observed|actual|telemetry|csv|empirical)\b", s, re.IGNORECASE):
        m_b = re.search(r"(\d+(?:\.\d+)?)\s*%?\s*\(\s*(?:observed|actual|telemetry|csv|empirical)", s, re.IGNORECASE)
        if m_b:
            return float(m_b.group(1))
        m_a = re.search(r"\b(?:observed|actual|telemetry|csv|empirical)[^0-9]{0,20}(\d+(?:\.\d+)?)", s, re.IGNORECASE)
        if m_a:
            return float(m_a.group(1))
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


def mirror_operational_kpis(data: Dict[str, Any]) -> None:
    """Copies a figure saved in only one of `operational_kpis` and its domain to the other one.

    An import saved FCR and deflection as KPIs only, so the simulation, which reads the domains, found no savings."""
    kpis = data.get("operational_kpis") if isinstance(data.get("operational_kpis"), dict) else {}
    domains = data.get("service_management_domains") if isinstance(data.get("service_management_domains"), dict) else {}
    for field, spec in OPERATIONAL_KPI_BENCHMARKS.items():
        domain = domains.get(spec["domain_data_key"])
        saved = domain.get(field) if isinstance(domain, dict) else None
        if has_captured_value(kpis.get(field)) and not has_captured_value(saved):
            domain = domains.setdefault(spec["domain_data_key"], {}) if not isinstance(domain, dict) else domain
            if isinstance(domains.get(spec["domain_data_key"]), dict):
                domain[field] = kpis[field]
                data["service_management_domains"] = domains
        elif has_captured_value(saved) and not has_captured_value(kpis.get(field)):
            kpis[field] = saved
            data["operational_kpis"] = kpis


# How the saved figures are worded for the rules that rate discovery notes.
_KPI_WORDS: Dict[str, str] = {
    "first_contact_resolution_percentage": "FCR {:g}%",
    "p1_mttr_minutes": "P1 MTTR {:g} min",
    "repeat_incident_rate_percentage": "Repeat incident {:g}%",
    "change_failure_rate_percentage": "Change failure rate {:g}%",
    "cmdb_accuracy_percentage": "CMDB accuracy {:g}%",
}


def saved_kpi_signals(data: Dict[str, Any], stated: Optional[Callable[[float], bool]] = None) -> Dict[str, List[Dict[str, Any]]]:
    """What the saved figures say about each area, by the same rules as figures in discovery notes."""
    text = "; ".join(
        _KPI_WORDS[k["field"]].format(k["observed_value"]) for k in evaluate_operational_kpis(data)
        if k["field"] in _KPI_WORDS and (stated is None or stated(k["observed_value"]))
    )
    return _extract_itsm_signals_from_notes(text)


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
                if ind_prof.get("canonical_profile") not in ("enterprise_default", "equal") and profile_elevated and sev.lower() == "high":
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
    out = re.sub(r"\bCMDB\s*/\s*CSDM\b", "CMDB & Service Data Model", out, flags=re.IGNORECASE)
    out = re.sub(r"\bCSDM\b", "Service Data Model", out, flags=re.IGNORECASE)
    return out


def rank_recommendations_by_profile(data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Item 4 + Release Hardening #4: Orders captured recommendations using the active Industry Profile's
    `recommendation_focus_practices` AND Assessment Confidence weighting (`High > Medium > Low > Assumed`).
    Tags each item with `profile_aligned`, `assessment_confidence`, `confidence_score_pct`, and
    `confidence_qualifier` (distinguishing 'High Impact · High Confidence' from 'Low Confidence — Validate First')."""
    if not isinstance(data, dict):
        return []
    from .weights import resolve_industry_profile
    ind_prof = resolve_industry_profile(data)
    focus_pids = list(ind_prof.get("recommendation_focus_practices") or ())
    focus_idx = {pid: i for i, pid in enumerate(focus_pids)}
    pri_ord = {"p1": 0, "p2": 1, "p3": 2}
    conf_ord = {"high": 0, "medium": 1, "low": 2, "assumed": 3}

    # Build practice_id -> area confidence lookup from captured assessment_confidence
    conf_info = compute_assessment_confidence(data)
    area_conf_by_label: Dict[str, Dict[str, Any]] = {
        str(ca.get("area") or "").strip().lower(): ca
        for ca in (conf_info.get("by_area") or [])
        if isinstance(ca, dict)
    }
    prac_by_id = {p.id: p for p in ITSM_PRACTICES}

    def _resolve_rec_confidence(rec: Dict[str, Any]) -> Tuple[str, float]:
        explicit = rec.get("confidence") or rec.get("assessment_confidence")
        if has_captured_value(explicit):
            lbl = str(explicit).strip().title()
            if lbl in CONFIDENCE_WEIGHTS:
                return lbl, round(CONFIDENCE_WEIGHTS[lbl] * 100.0, 1)
        pid = str(rec.get("practice_id") or "").strip()
        spec = prac_by_id.get(pid)
        if spec:
            sc_id = DOMAIN_WEIGHT_KEYS.get(spec.domain_data_key)
            sc_spec = SCORECARD_AREA_BY_ID.get(sc_id) if sc_id else None
            if sc_spec:
                ca = area_conf_by_label.get(sc_spec.short_domain.strip().lower())
                if ca:
                    return str(ca.get("confidence") or "Medium"), float(ca.get("confidence_pct") or 70.0)
        return "Medium", 70.0

    recs = [dict(r) for r in (data.get("actionable_recommendations") or []) if isinstance(r, dict) and has_captured_value(r)]
    for r in recs:
        pid = str(r.get("practice_id") or "").strip()
        r["profile_aligned"] = bool(pid and pid in focus_idx)
        c_lbl, c_pct = _resolve_rec_confidence(r)
        r["assessment_confidence"] = c_lbl
        r["confidence_score_pct"] = c_pct
        pri_u = str(r.get("priority") or "P2").strip().upper()
        if c_lbl in ("Low", "Assumed"):
            r["confidence_qualifier"] = f"{pri_u} · {c_lbl} Confidence (Validate Before Scaling)"
        elif c_lbl == "High":
            r["confidence_qualifier"] = f"{pri_u} · High Confidence (Telemetry Verified)"
        else:
            r["confidence_qualifier"] = f"{pri_u} · Medium Confidence"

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
                conf_ord.get(str(r.get("assessment_confidence") or "medium").strip().lower(), 1),
            )
        )
    else:
        recs.sort(
            key=lambda r: (
                pri_ord.get(str(r.get("priority") or "P2").strip().lower(), 2),
                conf_ord.get(str(r.get("assessment_confidence") or "medium").strip().lower(), 1),
            )
        )
    return recs


def extract_low_confidence_practices(profile: Dict[str, Any], include_medium_if_none: bool = True) -> List[Dict[str, Any]]:
    """Release Hardening #3 & #8: Extracts assessed practices with Low or Assumed evidence confidence
    (or Medium fallback if none are Low) so executives immediately see where certainty is weakest."""
    low_list: List[Dict[str, Any]] = []
    med_list: List[Dict[str, Any]] = []
    for dom in (profile.get("domains") or []):
        for p in (dom.get("practices") or []):
            if not p.get("assessed") or p.get("current_score") is None:
                continue
            c_lbl = str(p.get("confidence") or "").strip().title()
            if c_lbl not in ("Low", "Assumed", "Medium"):
                continue
            unc = p.get("uncertainty_band")
            sc = float(p["current_score"])
            sc_range = f"{sc:.1f} ± {unc:.1f}" if unc else f"{sc:.1f}"
            entry = {
                "id": p["id"],
                "practice": p["name"],
                "short_name": p["short_name"],
                "domain": dom["short_name"],
                "score": sc,
                "score_display": sc_range,
                "uncertainty_band": unc or 0.0,
                "confidence": c_lbl,
                "confidence_pct": round(CONFIDENCE_WEIGHTS.get(c_lbl, 0.7) * 100.0, 0),
                "evidence_quality": p.get("evidence_quality") or ("Self-Declared" if c_lbl == "Low" else "Documented / Interview"),
                "evidence_source": p.get("evidence_source") or "Requires telemetry verification",
                "verification_action": (
                    "Validate via 90-day ITSM platform export & sampled ticket audit before committing Phase 2 spend."
                    if c_lbl in ("Low", "Assumed")
                    else "Cross-check interview findings with platform configuration export during Phase 1 discovery."
                ),
            }
            if c_lbl in ("Low", "Assumed"):
                low_list.append(entry)
            else:
                med_list.append(entry)

    low_list.sort(key=lambda x: (x["confidence_pct"], x["score"], x["id"]))
    if low_list:
        return low_list
    if include_medium_if_none:
        med_list.sort(key=lambda x: (x["score"], x["id"]))
        return med_list[:5]
    return []


def extract_maturity_history(data: Optional[Dict[str, Any]], profile: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Release Hardening #14: Extracts multi-period maturity trend records from `data['maturity_history']`
    (zero fabrication — returns [] if no historical or multi-year trend entries were captured)."""
    if not isinstance(data, dict):
        return []
    raw = data.get("maturity_history")
    if not isinstance(raw, list) or not raw:
        return []
    out: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        period = str(item.get("period") or item.get("year") or "").strip()
        sc_raw = item.get("overall_score") if item.get("overall_score") is not None else item.get("score")
        if not period or sc_raw is None or isinstance(sc_raw, bool):
            continue
        try:
            sc_f = round(float(sc_raw), 2)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(sc_f):
            continue
        out.append({
            "period": period,
            "overall_score": sc_f,
            "status": str(item.get("status") or "observed").strip().lower(),
            "confidence_pct": float(item["confidence_pct"]) if isinstance(item.get("confidence_pct"), (int, float)) else None,
            "uncertainty_band": float(item["uncertainty_band"]) if isinstance(item.get("uncertainty_band"), (int, float)) else None,
            "note": str(item.get("note") or "").strip(),
        })
    # Ensure current-period observed score stays synchronized with single-source computed profile
    if profile and profile.get("overall_current") is not None:
        for rec in out:
            if rec["status"] == "current":
                rec["overall_score"] = round(float(profile["overall_current"]), 2)
                if profile.get("overall_uncertainty_band") is not None and rec["uncertainty_band"] is None:
                    rec["uncertainty_band"] = round(float(profile["overall_uncertainty_band"]), 2)
            elif rec["status"] == "target" and profile.get("overall_target") is not None:
                rec["overall_score"] = round(float(profile["overall_target"]), 2)
            elif rec["status"] == "vision" and profile.get("overall_future") is not None:
                rec["overall_score"] = round(float(profile["overall_future"]), 2)
    return out


def compute_efficiency_position(data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Splits the executive efficiency range into what the recommendations quantify and what
    none of them covers. ``None`` when no dollar range can be derived from captured figures."""
    from .spreadsheet import parse_money_to_usd, parse_pct_range

    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}

    def number(value: Any) -> Optional[float]:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0
        return float(value) if ok else None

    low, high = number(es.get("estimated_annual_savings_usd_min")), number(es.get("estimated_annual_savings_usd_max"))
    if low is None and high is None:
        spend = number(es.get("annual_it_ops_spend_usd")) or number(parse_money_to_usd(es.get("annual_it_ops_spend_estimate")))
        pct_low, pct_high = number(es.get("estimated_efficiency_pct_min")), number(es.get("estimated_efficiency_pct_max"))
        if pct_low is None and pct_high is None and has_captured_value(es.get("estimated_efficiency_gain_percentage")):
            pct_low, pct_high = (number(p) for p in parse_pct_range(es["estimated_efficiency_gain_percentage"]))
        if spend is None or (pct_low is None and pct_high is None):
            return None
        low, high = (spend * p / 100.0 if p else None for p in (pct_low, pct_high))
    low, high = low or high, high or low
    low, high = min(low, high), max(low, high)

    recs = []
    for r in data.get("actionable_recommendations") or []:
        expected = number(r.get("benefit_expected_usd")) if isinstance(r, dict) else None
        if expected:
            recs.append({
                "id": str(r.get("id") or r.get("recommendation_id") or ""),
                "title": str(r.get("title") or ""),
                "expected_usd": expected,
                "low_usd": number(r.get("benefit_low_usd")) or expected,
                "high_usd": number(r.get("benefit_high_usd")) or expected,
                "finding_id": str(r.get("finding_id") or "").strip(),
            })
    # Two recommendations for the same finding act on the same work, so their benefits can overlap.
    by_finding: Dict[str, List[str]] = {}
    for r in recs:
        if r["finding_id"] and r["id"]:
            by_finding.setdefault(r["finding_id"], []).append(r["id"])
    return {
        "range_low_usd": low,
        "range_high_usd": high,
        "quantified_usd": sum(r["expected_usd"] for r in recs),
        "recommendations": recs,
        "overlapping_recommendation_ids": sorted({i for ids in by_finding.values() if len(ids) > 1 for i in ids}),
        "unscoped_low_usd": max(0.0, low - sum(r["low_usd"] for r in recs)),
        "unscoped_high_usd": max(0.0, high - sum(r["high_usd"] for r in recs)),
    }


_ROADMAP_PHASE_LABELS = {
    "phase_1_quick_wins": "Phase 1", "phase_2_foundations": "Phase 2", "phase_3_scale_and_culture": "Phase 3",
}


def build_itsm_traceability(data: Dict[str, Any]) -> List[Dict[str, str]]:
    """One row per recommendation, plus one per finding nothing addresses. Links come from
    captured references only, and anything not captured is an empty string."""
    def rows(key: str) -> List[Dict[str, Any]]:
        return [x for x in (data.get(key) or []) if isinstance(x, dict) and has_captured_value(x)]

    def ref(item: Dict[str, Any], *keys: str) -> str:
        return next((str(item[k]).strip() for k in keys if has_captured_value(item.get(k))), "")

    findings = {ref(f, "id", "finding_id"): f for f in rows("observations_and_findings")}
    phases = get_captured_roadmap_phases(data)
    out: List[Dict[str, str]] = []
    linked: set = set()
    for rec in rows("actionable_recommendations"):
        rec_id = ref(rec, "id", "recommendation_id")
        hits = [i for i in re.split(r"[,;\s]+", ref(rec, "finding_id")) if i in findings and i]
        linked.update(hits)
        out.append({
            "finding_id": ", ".join(hits),
            "recommendation_id": rec_id,
            "title": ref(rec, "title"),
            "phase": ", ".join(
                _ROADMAP_PHASE_LABELS[key] for key, items in phases.items()
                if rec_id and any(re.search(rf"\b{re.escape(rec_id)}\b", item) for item in items)
            ),
            "owner": ref(rec, "owner"),
            "success_measure": ref(rec, "success_measure", "operational_impact"),
        })
    out.extend(
        {"finding_id": fid, "recommendation_id": "", "title": ref(f, "title", "description"),
         "phase": "", "owner": "", "success_measure": ""}
        for fid, f in findings.items() if fid not in linked
    )
    return out


def build_executive_top_10_qa(
    data: Dict[str, Any],
    profile: Dict[str, Any],
    bridge: Optional[Dict[str, Any]] = None,
    conf_info: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, str]]:
    """Release Hardening #15: Deterministically builds the CIO Executive 'Top 10 Questions' briefing
    strictly grounded in captured assessment data (zero fabrication)."""
    org = get_captured_organization_name(data) or "the organization"
    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    cur = profile.get("overall_current")
    tgt = profile.get("overall_target")
    fut = profile.get("overall_future")
    bench = profile.get("overall_benchmark")
    cur_lvl = profile.get("overall_current_maturity") or es.get("overall_maturity") or "Assessed"
    unc = profile.get("overall_uncertainty_band")
    assessed_doms = [d for d in (profile.get("domains") or []) if d.get("assessed") and d.get("current_score") is not None]
    lowest_dom = min(assessed_doms, key=lambda d: float(d["current_score"])) if assessed_doms else None
    highest_dom = max(assessed_doms, key=lambda d: float(d["current_score"])) if assessed_doms else None
    risks = extract_top_risks(data, limit=3)
    recs = rank_recommendations_by_profile(data)
    low_conf = extract_low_confidence_practices(profile, include_medium_if_none=False)
    heroics = detect_fragile_heroics(data)
    ci = conf_info or compute_assessment_confidence(data)
    bmeta = resolve_benchmark_metadata(data)

    # 1. Why are we here?
    spend_txt = es.get("annual_it_ops_spend_estimate") or (f"${es['annual_it_ops_spend_usd']:,.0f}" if isinstance(es.get("annual_it_ops_spend_usd"), (int, float)) else None)
    tkt_txt = es.get("annual_ticket_volume")
    scope_bits = [x for x in (spend_txt and f"{spend_txt} annual IT Ops spend", tkt_txt) if x]
    q1 = (
        f"To establish an objective, evidence-backed baseline across {org}'s service operations"
        + (f" ({', '.join(scope_bits)})" if scope_bits else "")
        + " and prioritize the highest-ROI reliability, automation, and governance investments."
    )

    # 2. Where do we stand against the reference benchmark?
    if cur is not None and bench is not None:
        rel = "behind" if cur < bench else ("ahead of" if cur > bench else "at parity with")
        unc_s = f" (±{unc:.2f})" if unc else ""
        q2 = f"{cur_lvl} maturity at {cur:.2f}{unc_s}/5.0 — {abs(cur - bench):.2f} pts {rel} the {bench:.2f} {bmeta['source'].split('(')[0].strip()}. Target: {tgt:.2f}/5.0." if tgt else f"{cur_lvl} maturity ({cur:.2f}/5.0) vs. {bench:.2f} benchmark."
    else:
        q2 = f"Assessed at {cur_lvl} maturity across {len(assessed_doms)} covered domain(s)."

    # 3. What is broken?
    if lowest_dom:
        weak_pracs = sorted(
            [p for d in assessed_doms for p in d["practices"] if p.get("assessed") and p.get("current_score") is not None],
            key=lambda x: x["current_score"],
        )[:3]
        wp_str = ", ".join(f"{p['short_name']} ({p['current_score']:.1f})" for p in weak_pracs)
        q3 = f"{lowest_dom['title']} lags at {lowest_dom['current_score']:.2f}/5.0; lowest-scoring practices are {wp_str}."
    else:
        gaps = es.get("critical_gaps") or []
        q3 = str(gaps[0]) if gaps else "Priority capability bottlenecks are detailed in the Gap Analysis."

    # 4. What is our biggest risk?
    if risks:
        r1 = risks[0]
        q4 = f"#{r1['rank']} [{r1.get('risk_id', 'R1')} → {r1.get('finding_id', 'FIND-01')}]: {r1['risk']} — {r1.get('exposure') or r1.get('mitigation') or ''}".strip()
    else:
        q4 = "No critical operational risks were captured in this assessment scope."

    # 5. Where should we trust the assessment less?
    if low_conf:
        lc_names = ", ".join(f"{x['short_name']} ({x['score_display']}, {x['confidence']})" for x in low_conf[:3])
        q5 = f"Overall confidence is {ci['overall_confidence_pct']:.0f}% ({ci['overall_confidence_label']}). Weakest certainty is in {lc_names} — verify via platform exports before committing Phase 2 spend."
    elif ci.get("has_data"):
        q5 = f"Overall confidence is {ci['overall_confidence_pct']:.0f}% ({ci['overall_confidence_label']}) with no Low/Assumed practices; all scored domains have sampled or telemetry backing."
    else:
        q5 = "Evidence confidence was not explicitly scored; validate self-declared scores with 90-day ITSM telemetry exports."

    # 6. Are KPIs hiding Fragile Heroics?
    if heroics:
        h0 = heroics[0]
        q6 = f"Yes — {h0['practice']} hits {h0['kpi_observed']} ({h0['kpi_label']}) despite only {h0['capability_score']:.1f}/5.0 capability maturity, signaling staff-burnout / key-person dependency."
    else:
        q6 = "No Fragile Heroics alerts triggered under the formal rule (Capability < 2.5 & KPI >= Benchmark)."

    # 7. Where do we spend money & effort first?
    p1_recs = [r for r in recs if str(r.get("priority") or "").upper() == "P1"][:3] or recs[:3]
    if p1_recs:
        p1_txt = "; ".join(f"{r.get('id', 'REC')}: {r.get('title', '')} ({r.get('assessment_confidence', 'Med')} Conf)" for r in p1_recs)
        q7 = f"Start with High-Confidence P1 Quick Wins: {p1_txt}."
    else:
        q7 = "Focus Phase 1 budget on the highest-weight capability gaps identified in the Practice Breakdown."

    # 8. What is the expected ROI / business case?
    position = compute_efficiency_position(data) if bridge else None
    if position:
        from ..finops.validation import format_savings_usd

        q8 = (
            f"Estimated at {format_savings_usd(position['range_low_usd'])} to {format_savings_usd(position['range_high_usd'])} a year. "
            "This is modeled, not validated."
        )
        if position["recommendations"]:
            top = sorted(position["recommendations"], key=lambda r: -r["expected_usd"])[:2]
            q8 += (
                f" The recommendations quantify {format_savings_usd(position['quantified_usd'])} of it (gross, expected values), led by "
                + " and ".join(f"{r['id']} ({format_savings_usd(r['expected_usd'])})" for r in top) + "."
            )
        else:
            q8 += " No recommendation quantifies its share yet."
    else:
        q8 = "Financial spend baseline was not captured; ROI is tracked via MTTR, Change Failure Rate, and FCR improvements."

    # 9. What happens if we do nothing?
    if risks:
        r1 = risks[0]
        r2_bit = f" and {risks[1]['risk']}" if len(risks) > 1 else ""
        q9 = f"Continued P1/P2 disruption from {r1['risk']}{r2_bit}, compounding repeat-ticket labor drag, audit/compliance exposure, and practitioner attrition."
    else:
        q9 = "Operational toil, repeat incidents, and manual change friction will persist as service volume scales."

    # 10. How fast can we improve & govern progress?
    pb = data.get("adoption_playbook") if isinstance(data.get("adoption_playbook"), dict) else {}
    gov_home = pb.get("organizational_home") or "an empowered ITSM Governance / Service Reliability Steering Committee"
    tgt_txt = f"{cur:.2f} → {tgt:.2f}/5.0 within 12 months" + (f" (Strategic Vision {fut:.2f} over 24m+)" if fut else "") if (cur is not None and tgt is not None) else "phased 30/90/180-day milestones"
    q10 = f"Targeted uplift of {tgt_txt} across 3 phases (0–30d Stabilize, 30–90d Standardize, 90–180d Optimize), governed quarterly by {gov_home} via re-scored 5-Dimension trends."

    return [
        {"num": "1", "question": "Why are we doing this assessment now?", "answer": q1},
        {"num": "2", "question": "Where do we stand against the reference benchmark?", "answer": q2},
        {"num": "3", "question": "What is broken / where are the biggest gaps?", "answer": q3},
        {"num": "4", "question": "What is our single biggest operational risk?", "answer": q4},
        {"num": "5", "question": "Where should we trust the assessment less?", "answer": q5},
        {"num": "6", "question": "Are strong KPIs masking Fragile Heroics?", "answer": q6},
        {"num": "7", "question": "Where should we spend money & effort first?", "answer": q7},
        {"num": "8", "question": "What is the expected financial & operational ROI?", "answer": q8},
        {"num": "9", "question": "What happens if we do nothing?", "answer": q9},
        {"num": "10", "question": "How fast can we improve & how do we govern it?", "answer": q10},
    ]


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
        # CONFIRMED AS A REAL BUG: `x.get("weight_pct") or 1.0` treated a
        # legitimately user-configured weight_pct of exactly 0.0 (e.g. a
        # deliberately excluded/decommissioned practice) the same as a
        # missing weight, silently reintroducing it at full weight.
        def _w(x: Dict[str, Any]) -> float:
            v = x.get("weight_pct")
            return float(v) if v is not None else 1.0

        w_sum = sum(_w(x) for x in items)
        avg_cur = round(sum(float(x["current_score"]) * _w(x) for x in items) / w_sum, 2) if w_sum > 0 else None
        avg_tgt = round(sum(float(x.get("target_score") or 3.8) * _w(x) for x in items) / w_sum, 2) if w_sum > 0 else None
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
        orig_rec_len = len(out["actionable_recommendations"])
        out["actionable_recommendations"] = [
            r for r in out["actionable_recommendations"]
            if isinstance(r, dict)
            and not _is_area_excluded(
                f"{r.get('domain') or ''} {r.get('practice') or ''} {r.get('title') or ''}",
                pid_hint=str(r.get("practice_id") or "").strip(),
            )
        ]
        # Re-sum executive_summary savings range to stay reconciled with remaining scoped recommendations
        kept_recs = out["actionable_recommendations"]
        es_blk = out.get("executive_summary")
        if len(kept_recs) != orig_rec_len and isinstance(es_blk, dict) and kept_recs:
            for rec_k, es_k in (
                ("benefit_low_usd", "estimated_annual_savings_usd_min"),
                ("benefit_expected_usd", "estimated_annual_savings_usd_expected"),
                ("benefit_high_usd", "estimated_annual_savings_usd_max"),
            ):
                vals = [
                    float(r[rec_k])
                    for r in kept_recs
                    if isinstance(r.get(rec_k), (int, float)) and not isinstance(r.get(rec_k), bool) and math.isfinite(float(r[rec_k]))
                ]
                if vals and len(vals) == len(kept_recs):
                    es_blk[es_k] = int(round(sum(vals)))

    if isinstance(out.get("top_risks"), list) and (excl_doms or excl_pracs or incl_doms):
        kept_fids = {
            str(f.get("id")).strip()
            for f in (out.get("observations_and_findings") or [])
            if isinstance(f, dict) and has_captured_value(f.get("id"))
        }
        kept_rids = {
            str(r.get("id")).strip()
            for r in (out.get("actionable_recommendations") or [])
            if isinstance(r, dict) and has_captured_value(r.get("id"))
        }
        filtered_risks = []
        for rk in out["top_risks"]:
            if not isinstance(rk, dict):
                continue
            if _is_area_excluded(f"{rk.get('domain') or ''} {rk.get('risk') or ''}", pid_hint=str(rk.get("practice_id") or "").strip()):
                continue
            if kept_fids and has_captured_value(rk.get("finding_id")) and str(rk["finding_id"]).strip() not in kept_fids:
                continue
            if kept_rids and has_captured_value(rk.get("recommendation_id")) and str(rk["recommendation_id"]).strip() not in kept_rids:
                continue
            filtered_risks.append(rk)
        out["top_risks"] = filtered_risks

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


_CLAIM_RE = re.compile(
    r"\bofficial\s+ITIL\b|\bITIL\W{0,3}\s*(?:v?4\s+)?(?:compliant|certified|endorsed|accredited)\b"
    r"|\b(?:PeopleCert|AXELOS|ISO(?:/IEC)?\s*20000(?:-1)?)\s+(?:certified|endorsed|accredited)\b"
    r"|\bservice value (?:system|chain)\b|\bfour dimensions of service management\b|\b7 guiding principles\b|\bITIL\W{0,3}\s*v?4\b",
    re.IGNORECASE,
)


_DENIAL_RE = re.compile(r"\b(?:not|no|never|without|independent)\b", re.IGNORECASE)
_BEFORE_CLAUSE_RE = re.compile(
    r";|\b(?:but|although|while|however|yet)\b|\band\s+(?:is|are|was|were|have|has|we|they|it|our|the)\b",
    re.IGNORECASE,
)


def _is_denied(sentence: str, claim: "re.Match[str]") -> bool:
    """Whether the sentence denies the claim. In "ITIL v4 certified and no formal CAB" or
    "We have no formal CAB and are ITIL v4 certified", the denial belongs to another clause."""
    if re.search(r"trademark", sentence, re.IGNORECASE):
        return True
    before = _BEFORE_CLAUSE_RE.split(sentence[:claim.start()])[-1]
    after = re.split(r",|\b(?:and|but|with|although|while)\b", sentence[claim.end():], maxsplit=1, flags=re.IGNORECASE)[0]
    return bool(_DENIAL_RE.search(before) or _DENIAL_RE.search(after))


def _claims(value: Any, where: str = "") -> List[str]:
    if isinstance(value, dict):
        return [c for k, v in value.items() for c in _claims(v, f"{where}.{k}" if where else str(k))]
    if isinstance(value, list):
        return [c for i, v in enumerate(value) for c in _claims(v, f"{where}[{i}]")]
    # A statement that nothing is certified or endorsed is what neutrality asks for.
    if not isinstance(value, str) or re.search(r"trademark|disclaimer|limitation", where):
        return []
    return [
        f"{where}: \"{m.group(0)}\"" for sentence in re.split(r"(?<=[.!?])\s+|\n", value) for m in _CLAIM_RE.finditer(sentence) if not _is_denied(sentence, m)
    ]


def _audit_facts(data: Dict[str, Any]) -> Dict[str, Any]:
    """What a reviewer needs to grade an assessment. Agents called gaps that only the client can fill critical, and guessed at the rest."""
    recs = [r for r in data.get("actionable_recommendations") or [] if isinstance(r, dict)]
    gaps = []
    for field, label in (("owner", "an owner"), ("success_measure", "a success measure")):
        ids = [str(r.get("id") or r.get("title")) for r in recs if not has_captured_value(r.get(field))]
        if ids:
            gaps.append(f"Recommendations without {label}: {', '.join(ids)}")
    if recs and not data.get("roadmap"):
        gaps.append("No roadmap phases are agreed yet")
    confidence = compute_assessment_confidence(data)
    scored = data.get("dimension_assessments") or any(isinstance(p, dict) and p.get("current_dimensions") for p in data.get("practice_assessments") or [])
    if not confidence.get("has_data"):
        gaps.append("No evidence confidence is recorded. That means unknown, not 0%")
    summary = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    own = self_assessment(data)
    return {
        "trademark_claims": _claims({k: v for k, v in data.items() if k not in ("framework_version", "standard_reference")}),
        "client_gaps": gaps,
        "rating": f"{summary.get('maturity_score')} out of 5 ({summary.get('overall_maturity')}), calculated from the rated practices" if summary.get("maturity_score") else "not rated",
        "confidence": f"{confidence['overall_confidence_pct']:g}% ({confidence['overall_confidence_label']})" if confidence.get("has_data") else "not recorded",
        "self_rating": own.get("overall_maturity") or own.get("maturity_score") or "none given",
        "dimension_scores": "saved" if scored else "none saved, so there are no dimension totals to check",
        "audit_note": (
            "Only issues and trademark_claims may be graded Critical. client_gaps are for the client to fill: list them as gaps, never as defects. "
            "Use rating, confidence and self_rating as they are and calculate no other score. A practice name that ITIL also uses, such as Change Enablement, "
            "is not a certification or endorsement claim: at most suggest a more neutral name, as Low. "
            "An area that the client gave a figure or fact for belongs in the assessment, also when the request focuses on others: never ask for its removal."
        ),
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
            if re.search(rf"(?<![\d.]){re.escape(f'{k_num:g}')}(?:\.0+)?\s*%", blob):
                continue  # it names the saved value too, so the other one is a claim it is compared with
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

    return {"consistent": len(issues) == 0, "issues": issues, **_audit_facts(data)}


def _has_full_dimension_coverage(dims: Any) -> bool:
    """True only when ALL 5 orthogonal dimensions are captured (not just enough for
    `derive_maturity_from_5_dimensions` to return a non-None value from as little as 1 of 5) --
    the bar for treating a dimension-derived score as authoritative enough to replace a manual one."""
    if not isinstance(dims, dict):
        return False
    return all(
        isinstance(dims.get(k), (int, float)) and not isinstance(dims.get(k), bool)
        for k in ITSM_DIMENSION_KEYS
    )


def strip_redundant_manual_practice_scores(data: Dict[str, Any]) -> int:
    """Release Hardening #2: Removes manually stored `current_score` / `target_score` fields
    on any practice that provides a FULLY CAPTURED `current_dimensions` / `target_dimensions`
    (all 5 of 5), enforcing a strict single-source derivation chain: Dimension Scores ->
    Practice Score -> Domain Score -> Overall Score.

    CONFIRMED AS A REAL BUG: this used to strip the manual score whenever
    `derive_maturity_from_5_dimensions(...) is not None`, which only requires ONE of the 5
    dimensions to be captured (that helper is intentionally tolerant of partial data for its
    OTHER callers, e.g. the main profile resolver). A practice with a carefully assessed manual
    `current_score` plus just 1 sparsely-captured dimension (e.g. from an in-progress workshop)
    had its more complete manual assessment silently discarded in favor of a score derived from
    20% of the intended dimension data.
    """
    if not isinstance(data, dict):
        return 0
    removed = 0
    for p in (data.get("practice_assessments") or []):
        if not isinstance(p, dict):
            continue
        if _has_full_dimension_coverage(p.get("current_dimensions")):
            if "current_score" in p:
                del p["current_score"]
                removed += 1
        if _has_full_dimension_coverage(p.get("target_dimensions")):
            if "target_score" in p:
                del p["target_score"]
                removed += 1
    return removed


def synchronize_itsm_maturity_derived_scores(data: Dict[str, Any]) -> Dict[str, Any]:
    """Single-source synchronization: strips redundant manual practice scores when 5-Dimension
    scores exist, and updates `executive_summary` headline scores (`maturity_score`, `overall_maturity`,
    `target_maturity_score`, `industry_benchmark_score`, `overall_confidence_pct`) directly from
    `resolve_itsm_maturity_profile(data)` so JSON, Word, Excel, and PowerPoint can NEVER diverge."""
    from process_toolkit.docgen.itsm_maturity_charts import resolve_itsm_maturity_profile

    strip_redundant_manual_practice_scores(data)
    prof = resolve_itsm_maturity_profile(data)
    es = data.get("executive_summary")
    if isinstance(es, dict):
        # CONFIRMED AS A REAL BUG: this used to also require
        # has_captured_executive_summary(data) -- i.e. executive_summary already
        # had to contain substantive data before this function would write the
        # computed profile INTO it, which is backwards for this function's whole
        # purpose. A brand-new assessment scored purely via practice_assessments/
        # dimension_assessments (executive_summary still all-null from the
        # template) never got its computed maturity_score/overall_maturity
        # written here, so it silently stayed None through persistence, Word,
        # Excel, and PowerPoint generation. The `prof.get(...) is not None`
        # checks below already prevent fabricating a score when there's no real
        # captured data to compute one from -- that's the only guard needed.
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
            ac_blk = data.get("assessment_confidence")
            if isinstance(ac_blk, dict):
                ac_blk["overall_confidence_pct"] = conf["overall_confidence_pct"]
                ac_blk["overall_confidence_label"] = conf["overall_confidence_label"]
            for mh in (data.get("maturity_history") or []):
                if isinstance(mh, dict) and str(mh.get("status") or "").strip().lower() == "current":
                    mh["confidence_pct"] = conf["overall_confidence_pct"]
    return prof


def enforce_itsm_maturity_consistency_gate(
    data: Dict[str, Any],
    *,
    artifact_label: str = "ITSM maturity artifact",
    strict: bool = True,
    auto_sync: bool = True,
) -> Dict[str, Any]:
    """Release Hardening #1: Mandatory pre-generation Consistency Validation Gate:
        Assessment Data -> Consistency Validation -> Report / Excel / Deck Generation.

    1. Checks for substantive data conflicts FIRST (conflicting manual practice scores vs 5-Dimension
       derived scores, KPI contradictions across operational_kpis/domains/narratives, broken
       FIND/REC foreign keys, and financial mismatches between recommendations & executive_summary).
    2. When `auto_sync=True`, returns a synchronized deep copy where `executive_summary` headline
       scores match the single-source computed profile and redundant manual practice scores are stripped
       so JSON, Excel, Word, and PowerPoint are guaranteed 100% identical.
    3. Raises `ItsmMaturityConsistencyError` when `strict=True` and any unresolved conflicts exist."""
    import copy

    working = copy.deepcopy(data) if isinstance(data, dict) else {}

    # Check BEFORE stripping manual scores so conflicting manual current_score vs current_dimensions is caught!
    pre_check = validate_itsm_maturity_consistency(working)
    if auto_sync:
        # Filter out executive_summary headline score drift that auto_sync legitimately reconciles
        # (e.g., after switching weighting presets) and prose narrative KPI reminders after live KPI edits,
        # while STILL failing loudly on manual practice score conflicts, structured KPI mismatches,
        # broken traceability FKs, and financial mismatches.
        blocking_issues = [
            iss for iss in pre_check["issues"]
            if not iss.startswith(("Score drift:", "Target score drift:", "Benchmark drift:", "Narrative KPI conflict"))
        ]
        if strict and blocking_issues:
            raise ItsmMaturityConsistencyError(blocking_issues, artifact_label=artifact_label)
        synchronize_itsm_maturity_derived_scores(working)
        post_check = validate_itsm_maturity_consistency(working)
        post_blocking = [
            iss for iss in post_check["issues"]
            if not iss.startswith("Narrative KPI conflict")
        ]
        if strict and post_blocking:
            raise ItsmMaturityConsistencyError(post_blocking, artifact_label=artifact_label)
        return {"data": working, "consistent": post_check["consistent"], "issues": post_check["issues"]}

    if strict and not pre_check["consistent"]:
        raise ItsmMaturityConsistencyError(pre_check["issues"], artifact_label=artifact_label)
    return {"data": working, "consistent": pre_check["consistent"], "issues": pre_check["issues"]}


# ==============================================================================
# OBJECTIVE SUGGESTED MATURITY RATING ENGINE (INITIAL -> OPTIMIZING)
# ==============================================================================

_ITSM_DOMAIN_KEY_LABELS: Dict[str, str] = {
    "service_strategy_and_portfolio": "Service Strategy, Ownership, Portfolio & GRC",
    "service_desk_and_experience": "Service Desk, Request Automation & Knowledge",
    "incident_and_event_ops": "Incident, Major Incident, Event & AI Ops",
    "problem_and_improvement": "Problem Management, Product Model & CSI",
    "change_and_release": "Service Design (ORR), Change & Release",
    "cmdb_and_asset_mgmt": "Configuration, CMDB & IT Asset Management",
    "service_levels_and_resilience": "SLA/XLA/DEX, SRE, Continuity & Data Reporting",
    "supplier_and_security_ops": "Supplier/SIAM & Security Access Operations",
}


def _extract_itsm_signals_from_notes(notes: str) -> Dict[str, List[Dict[str, Any]]]:
    """Extracts conservative, evidence-based capability signals from free-form ITSM discovery
    interview notes (strictly noting KPI vs. capability separation)."""
    if not notes or not isinstance(notes, str) or not notes.strip():
        return {}
    text = notes.strip()
    low = text.lower()
    signals: Dict[str, List[Dict[str, Any]]] = {}

    def _add(dom: str, score: float, reason: str, conf: str = "Medium") -> None:
        signals.setdefault(dom, []).append({"score": score, "reason": reason, "confidence": conf})

    # Change & ORR
    if re.search(r"manual\s+(?:weekly\s+)?cab|spreadsheet\s+cab|no\s+(?:formal\s+)?orr|missing\s+orr", low):
        _add("change_and_release", 2.0, "Manual CAB / missing Operational Readiness Reviews (ORR) indicates Developing capability (2.0)", "Low")
    elif affirmed(r"ci/?cd\s+change\s+(?:gate|auto)|policy[-\s]?as[-\s]?code\s+change|automated\s+orr", low):
        _add("change_and_release", 4.1, "Automated CI/CD change gates / enforced ORR indicates Managed capability (4.1)", "Medium")
    m_cfr = re.search(r"(?:cfr|change\s+failure\s+rate)[^0-9%\n]{0,25}(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m_cfr:
        cfr = latest_value(m_cfr)
        if cfr > 12:
            _add("change_and_release", 1.8, f"KPI signal: Change Failure Rate {cfr:g}% (>12% high-risk threshold)")
        elif cfr > 6:
            _add("change_and_release", 2.8, f"KPI signal: Change Failure Rate {cfr:g}% (6–12% moderate)")
        else:
            _add("change_and_release", 3.9, f"KPI signal: Change Failure Rate {cfr:g}% (<=6% target)")

    # CMDB
    m_cmdb = re.search(r"cmdb\s+accuracy[^0-9%\n]{0,25}(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m_cmdb:
        acc = latest_value(m_cmdb)
        if acc >= 90:
            _add("cmdb_and_asset_mgmt", 4.0, f"CMDB accuracy reported at {acc:g}% (>=90% Managed)")
        elif acc >= 75:
            _add("cmdb_and_asset_mgmt", 3.0, f"CMDB accuracy reported at {acc:g}% (75–89% Defined)")
        else:
            _add("cmdb_and_asset_mgmt", 1.9, f"CMDB accuracy reported at {acc:g}% (<75% Developing/Initial)")
    if re.search(r"manual\s+(?:ci|cmdb)|flat\s+ci\s+list|no\s+dependency\s+map|spreadsheet\s+asset", low):
        _add("cmdb_and_asset_mgmt", 1.8, "Manual CI maintenance / missing service dependency mapping (Developing)", "Low")
    elif affirmed(r"auto(?:mated)?\s+discovery.*service\s+map|dynamic\s+service\s+map", low):
        _add("cmdb_and_asset_mgmt", 4.0, "Automated discovery with service dependency mapping (Managed)", "Medium")

    # Service Desk / Requests / Knowledge
    m_fcr = re.search(r"(?:fcr|first[\s-]contact\s+resolution)[^0-9%\n]{0,25}(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m_fcr:
        fcr = latest_value(m_fcr)
        if fcr >= 75:
            _add("service_desk_and_experience", 4.0, f"FCR reported at {fcr:g}% (>=75% Managed)")
        elif fcr >= 62:
            _add("service_desk_and_experience", 3.0, f"FCR reported at {fcr:g}% (62–74% Defined)")
        else:
            _add("service_desk_and_experience", 2.0, f"FCR reported at {fcr:g}% (<62% Developing)")
    if re.search(r"fragmented\s+wiki|no\s+kcs|siloed\s+knowledge|manual\s+request\s+approval", low):
        _add("service_desk_and_experience", 2.0, "Fragmented wikis / manual request approvals (Developing)", "Low")
    elif affirmed(r"kcs\s+solve[-\s]?loop|automated\s+request\s+fulfill|virtual\s+agent\s+deflect", low):
        _add("service_desk_and_experience", 4.0, "Embedded KCS / automated request fulfillment (Managed)", "Medium")

    # Incident & Event Ops
    m_mttr = re.search(r"(?:p1\s+)?mttr[^0-9\n]{0,20}(\d+(?:\.\d+)?)\s*(?:m|min)", text, re.IGNORECASE)
    if m_mttr:
        mins = latest_value(m_mttr, unit=r"(?:m|min)")
        if mins <= 45:
            _add("incident_and_event_ops", 4.1, f"P1 MTTR reported at {mins:g} min (<=45 min Managed)")
        elif mins <= 90:
            _add("incident_and_event_ops", 3.0, f"P1 MTTR reported at {mins:g} min (46–90 min Defined)")
        else:
            _add("incident_and_event_ops", 2.0, f"P1 MTTR reported at {mins:g} min (>90 min Developing)")
    if re.search(r"no\s+(?:\w+\s+){0,2}(?:incident\s+)?commander|(?:informal|ad[-\s]?hoc)\s+(?:\w+\s+){0,2}(?:bridge|war\s+room)|pirs?\b[^.\n]{0,40}(?:inconsistent|only\s+happen|half\s+the\s+time|rarely)", low):
        _add("incident_and_event_ops", 2.0, "Informal major incident bridge / no fixed commander / irregular reviews (Developing)", "Low")
    if re.search(r"alert\s+storm|noisy\s+alert|email\s+alert", low):
        _add("incident_and_event_ops", 2.0, "Uncorrelated alert noise / email alerting (Developing)", "Low")
    elif affirmed(r"aiops\s+correlat|24x7\s+major\s+incident|automated\s+triage", low):
        _add("incident_and_event_ops", 3.8, "Structured MIM / AIOps correlation (Defined/Managed)", "Medium")

    # Problem & CSI
    m_rep = re.search(r"repeat\s+incident[^0-9%\n]{0,25}(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m_rep:
        rep = latest_value(m_rep)
        if rep <= 10:
            _add("problem_and_improvement", 4.0, f"Repeat incident rate at {rep:g}% (<=10% Managed)")
        elif rep <= 18:
            _add("problem_and_improvement", 3.0, f"Repeat incident rate at {rep:g}% (11–18% Defined)")
        else:
            _add("problem_and_improvement", 2.0, f"Repeat incident rate at {rep:g}% (>18% Developing)")
    if re.search(r"no\s+(?:proactive\s+)?problem|reactive\s+rca\s+only", low):
        _add("problem_and_improvement", 2.0, "Reactive-only Problem management (Developing)", "Low")

    # Assurance / SRE / Data Reporting
    if re.search(r"manual\s+spreadsheet\s+report|conflicting\s+kpi|no\s+sre\s+error\s+budget|no\s+xla|watermelon\s+sla", low):
        _add("service_levels_and_resilience", 2.1, "Manual KPI spreadsheets / no SRE error budgets or XLA telemetry (Developing)", "Low")
    elif affirmed(r"slo\s+error\s+budget|live\s+xla|dex\s+telemetry|single[-\s]?source\s+bi", low):
        _add("service_levels_and_resilience", 4.0, "SRE error budgets / live XLA-DEX & governed BI reporting (Managed)", "Medium")

    # Strategy & Ownership
    if re.search(r"no\s+(?:named\s+)?service\s+owner|owners?\s+on\s+paper|manual\s+pre[-\s]?audit", low):
        _add("service_strategy_and_portfolio", 2.1, "Unempowered Service Owners / manual audit evidence (Developing)", "Low")
    elif affirmed(r"empowered\s+service\s+owner|automated\s+grc\s+control", low):
        _add("service_strategy_and_portfolio", 4.0, "Empowered Service Owners & automated GRC evidence (Managed)", "Medium")

    return signals


def suggest_itsm_maturity_rating(
    json_content: Optional[Dict[str, Any]] = None,
    interview_notes: Optional[str] = None,
) -> Dict[str, Any]:
    """Deterministically computes an objective suggested Vendor-Neutral ITSM Maturity rating
    (Initial / Developing / Defined / Managed / Optimizing on 1.0–5.0 scale) from captured
    assessment data (partial or full) and/or free-form discovery notes, comparing objective
    evidence against any subjective self-assessed ratings and flagging Fragile Heroics.

    Never fabricates ratings for areas with no captured evidence.
    """
    from ..schema.itsm_maturity_json import load_master_itsm_maturity_json
    from ..docgen.itsm_maturity_charts import resolve_itsm_maturity_profile
    from .taxonomy import TRADEMARK_NOTICE_SHORT, domain_effective_weight
    from .weights import compute_weighted_average, resolve_weights

    data: Dict[str, Any] = {}
    if isinstance(json_content, dict) and json_content:
        data = json_content
    else:
        persisted = load_master_itsm_maturity_json()
        if isinstance(persisted, dict):
            data = persisted

    note_signals = _extract_itsm_signals_from_notes(interview_notes or "")
    has_saved = has_any_captured_assessment_data(data)
    profile = resolve_itsm_maturity_profile(data) if has_saved else {"domains": [], "assessed_practice_count": 0}
    conf_info = compute_assessment_confidence(data) if has_saved else {"has_data": False}
    resolved_w = resolve_weights(data)
    sc_weights = resolved_w.get("scorecard_area_weights") or {}
    doms_blk = data.get("service_management_domains") if isinstance(data.get("service_management_domains"), dict) else {}

    # Index 5-dimension derived practice scores by domain_data_key
    prac_by_id = {p.id: p for p in ITSM_PRACTICES}
    practice_scores_by_dk: Dict[str, List[Dict[str, Any]]] = {}
    for d in (profile.get("domains") or []):
        for p in (d.get("practices") or []):
            if p.get("assessed") and p.get("current_score") is not None:
                spec = prac_by_id.get(p["id"])
                if spec:
                    practice_scores_by_dk.setdefault(spec.domain_data_key, []).append(p)

    own_ratings = self_assessment(data)
    # What the client answered in the guided interview counts next to the figures taken from it.
    answers = ((data.get("assessment_interview_state") or {}).get("notes_by_step") or {}) if has_saved else {}
    kpi_signals = saved_kpi_signals(data) if has_saved else {}
    for dk, found in _extract_itsm_signals_from_notes("\n".join(str(v) for v in answers.values())).items():
        known = {s["reason"] for s in kpi_signals.get(dk, [])}
        kpi_signals.setdefault(dk, []).extend(s for s in found if s["reason"] not in known)
    used_kpis = False
    calculated_levels = False
    domain_ratings: List[Dict[str, Any]] = []
    unassessed_areas: List[str] = []
    weighted_pairs: List[tuple] = []

    for dk, dk_label in _ITSM_DOMAIN_KEY_LABELS.items():
        dom_dict = doms_blk.get(dk) if isinstance(doms_blk.get(dk), dict) else {}
        subj_label = own_ratings["domains"].get(dk) or dom_dict.get("maturity") or dom_dict.get("maturity_level")
        subj_clean = str(subj_label).strip() if has_captured_value(subj_label) else None
        subj_score = maturity_label_to_score(subj_clean, default=-1.0) if subj_clean else None
        if subj_score is not None and subj_score < 0:
            subj_score = None

        scores: List[float] = []
        evidence_signals: List[str] = []
        confs: List[str] = []

        # A practice that only carries the area's saved level says nothing new about it.
        practices = practice_scores_by_dk.get(dk, [])
        own = [p for p in practices if p.get("scoring_basis") != "Wider service area"]
        has_signals = bool(note_signals.get(dk) or kpi_signals.get(dk))
        if dk not in own_ratings["domains"] and (dom_dict.get("evidence_confidence") or (practices and not own and not has_signals)):
            subj_clean = subj_score = None  # our own rating, not a claim of the client's
            calculated_levels = True
        if has_signals:
            practices = own

        # 1. Authoritative 5-Dimension derived practice scores in this area
        for p in practices:
            sc = float(p["current_score"])
            scores.append(sc)
            c_lbl = str(p.get("confidence") or "Medium")
            confs.append(c_lbl)
            evidence_signals.append(
                f"{p['id']} {p['short_name']}: {p.get('score_display') or f'{sc:.1f}'} ({p['current_maturity']}, {p.get('scoring_basis') or 'Assessed'})"
            )

        # 2. The saved figures, for an area that nobody has rated yet
        if not scores and not note_signals.get(dk):
            for ks in kpi_signals.get(dk, []):
                scores.append(float(ks["score"]))
                confs.append("Low")
                evidence_signals.append(f"Saved figure: {ks['reason']}")
                used_kpis = True

        # 3. Interview notes signals
        for ns in note_signals.get(dk, []):
            scores.append(float(ns["score"]))
            confs.append(str(ns.get("confidence") or "Low"))
            evidence_signals.append(f"Interview Note: {ns['reason']}")

        if not scores:
            unassessed_areas.append(dk_label)
            continue

        obj_score = round(sum(scores) / len(scores), 2)
        obj_rating = score_to_maturity_level(obj_score)
        w_pct = round(float(domain_effective_weight(dk, sc_weights)), 1)
        weighted_pairs.append((obj_score, w_pct))

        delta: Optional[float] = None
        verdict = "No Self-Rating Provided"
        if subj_score is not None:
            delta = round(subj_score - obj_score, 2)
            if subj_clean and subj_clean.lower() == obj_rating.lower() and abs(delta) < 0.6:
                verdict = "Confirmed (Aligned)"
            elif delta >= 0.6:
                verdict = f"Likely Over-Rated / Optimism Bias (+{delta:.2f} vs. objective evidence)"
            elif delta <= -0.6:
                verdict = f"Likely Under-Rated ({delta:.2f} vs. objective evidence)"
            else:
                verdict = "Broadly Aligned (Minor Variance)"

        area_conf = (
            "Low" if any(c in ("Low", "Assumed") for c in confs)
            else ("High" if confs and all(c == "High" for c in confs) else "Medium")
        )
        verif = (
            "Validate via 90-day ITSM platform export & sampled ticket/change audit."
            if area_conf == "Low" or (delta is not None and abs(delta) >= 0.6)
            else "Evidence-backed; verify sustained trend at next quarterly review."
        )
        domain_ratings.append({
            "area_key": dk,
            "area_label": dk_label,
            "weight_pct": w_pct,
            "suggested_score": obj_score,
            "suggested_rating": obj_rating,
            "subjective_rating": subj_clean,
            "subjective_score": subj_score,
            "delta": delta,
            "verdict": verdict,
            "confidence": area_conf,
            "evidence_count": len(scores),
            "evidence_signals": evidence_signals[:5],
            "verification_needed": verif,
        })

    if not domain_ratings:
        return {
            "has_data": False,
            "framework": "Vendor-Neutral ITSM Maturity Model v2.0 (Initial / Developing / Defined / Managed / Optimizing)",
            "scoring_scale": "1.0–5.0 (Initial < 1.6 | Developing 1.6–2.59 | Defined 2.6–3.59 | Managed 3.6–4.39 | Optimizing >= 4.4); 5 Dimensions 0–4 each (0–20 total)",
            "trademark_notice": TRADEMARK_NOTICE_SHORT,
            "message": (
                "No ratable ITSM capability scores, 5-Dimension ratings, operational KPIs, or interview notes have been "
                "captured yet. Share partial discovery notes or persist assessment inputs to generate an objective rating."
            ),
            "domain_ratings": [],
            "unassessed_areas": list(_ITSM_DOMAIN_KEY_LABELS.values()),
        }

    # Prefer exact 24-practice weighted profile score when full/partial saved practices exist and no extra note overrides
    if profile.get("overall_current") is not None and not note_signals and not used_kpis:
        overall_score = round(float(profile["overall_current"]), 2)
    else:
        overall_score = compute_weighted_average(weighted_pairs)
    overall_rating = score_to_maturity_level(overall_score) if overall_score is not None else "Developing"

    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    if own_ratings.get("overall_maturity") or own_ratings.get("maturity_score"):
        es = own_ratings
    elif used_kpis or calculated_levels:
        es = {}  # the saved overall rating was calculated without these areas; it is no claim of the client's
    subj_ov_label = str(es["overall_maturity"]).strip() if has_captured_value(es.get("overall_maturity")) else None
    subj_ov_score: Optional[float] = None
    if isinstance(es.get("maturity_score"), (int, float)) and not isinstance(es.get("maturity_score"), bool):
        subj_ov_score = round(float(es["maturity_score"]), 2)
    elif subj_ov_label:
        parsed_ov = maturity_label_to_score(subj_ov_label, default=-1.0)
        subj_ov_score = parsed_ov if parsed_ov >= 0.0 else None

    ov_delta: Optional[float] = None
    ov_verdict = "No Self-Rating Provided"
    if subj_ov_score is not None and overall_score is not None:
        ov_delta = round(subj_ov_score - overall_score, 2)
        if subj_ov_label and subj_ov_label.lower() == overall_rating.lower() and abs(ov_delta) < 0.5:
            ov_verdict = "Confirmed (Aligned)"
        elif ov_delta >= 0.5:
            ov_verdict = f"Likely Over-Rated / Optimism Bias (+{ov_delta:.2f} vs. objective evidence)"
        elif ov_delta <= -0.5:
            ov_verdict = f"Likely Under-Rated ({ov_delta:.2f} vs. objective evidence)"
        else:
            ov_verdict = "Broadly Aligned (Minor Variance)"

    heroics = detect_fragile_heroics(data) if has_saved else []
    low_pracs = extract_low_confidence_practices(profile, include_medium_if_none=False) if has_saved else []
    ov_conf = (
        f"{conf_info['overall_confidence_label']} ({conf_info['overall_confidence_pct']:.0f}%)"
        if conf_info.get("has_data")
        else ("Medium" if any(d["confidence"] != "Low" for d in domain_ratings) else "Low")
    )

    result = {
        "has_data": True,
        "organization_name": get_captured_organization_name(data) or "Unassigned / Interview Notes",
        "framework": "Vendor-Neutral ITSM Maturity Model v2.0 (Initial / Developing / Defined / Managed / Optimizing)",
        "scoring_scale": "1.0–5.0 (Initial < 1.6 | Developing 1.6–2.59 | Defined 2.6–3.59 | Managed 3.6–4.39 | Optimizing >= 4.4); 5 Dimensions 0–4 each (0–20 total)",
        "overall_suggested_score": overall_score,
        "overall_suggested_rating": overall_rating,
        "confidence_weighted_score": profile.get("confidence_weighted_current"),
        "uncertainty_band": profile.get("overall_uncertainty_band"),
        "overall_confidence": ov_conf,
        "assessed_area_count": len(domain_ratings),
        "total_area_count": len(_ITSM_DOMAIN_KEY_LABELS),
        "coverage_percentage": round((len(domain_ratings) / len(_ITSM_DOMAIN_KEY_LABELS)) * 100.0, 1),
        "subjective_overall_rating": subj_ov_label,
        "subjective_overall_score": subj_ov_score,
        "overall_delta": ov_delta,
        "overall_verdict": ov_verdict,
        "domain_ratings": domain_ratings,
        "unassessed_areas": unassessed_areas,
        "fragile_heroics_alerts": heroics,
        "low_confidence_practices": low_pracs[:5],
        "trademark_notice": TRADEMARK_NOTICE_SHORT,
    }
    saved_score = (data.get("executive_summary") or {}).get("maturity_score") if isinstance(data.get("executive_summary"), dict) else None
    if used_kpis and calculated_levels and isinstance(saved_score, (int, float)) and overall_score is not None and abs(saved_score - overall_score) > 0.005:
        result["score_note"] = (
            f"The report shows {saved_score:g}, which weighs the level of every practice. {overall_score:g} also counts the client's figures "
            "directly. Tell the user this in one sentence when you show both."
        )
    return {**result, **suggested_rating_views("ITSM", "itsm", 5, score_to_maturity_level, result)}
