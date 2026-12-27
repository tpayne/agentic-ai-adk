"""Validation, Capability-vs-KPI Correlation, Confidence Model, Risk Extraction &
Anti-Fabrication Guardrails for Cybersecurity Maturity Assessments (C2M2 v2.1 & NIST CSF 2.0).
"""

from __future__ import annotations

import copy
import logging
import math
import json
import re
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from process_toolkit.assessment.text_metrics import latest_value, leading_value

from .areas import find_domain, find_item, record_area, resolve_areas, step_item_ids
from .parsing import kpi_range_issue, parse_kpi_value, parse_money_to_usd, parse_numeric_kpi, to_hours, TIME_UNIT  # noqa: F401
from .practice_evaluation import apply_practice_ratings, captured_responses, evaluate_practices
from .spec import (
    CONFIDENCE_SCORE_FACTORS,
    CONFIDENCE_UNCERTAINTY_BANDS,
    CONFIDENCE_WEIGHTS,
    CYBER_DIMENSION_KEYS,
    CYBER_DIMENSIONS,
    CYBER_OPERATIONAL_KPI_BENCHMARKS,
    DEFAULT_SCORING_METHODOLOGY,
    EVIDENCE_QUALITY_DEFAULT_CONFIDENCE,
    CyberFrameworkSpec,
)
from .weights import compute_weighted_average, resolve_industry_profile, resolve_weights

logger = logging.getLogger("ProcessArchitect.CyberMaturityValidation")


class CyberMaturityMissingCriticalDataError(ValueError):
    """Raised when critical minimum cybersecurity maturity assessment data is missing."""

    def __init__(self, missing_fields: List[str], artifact_label: str = "cybersecurity maturity artifact"):
        self.missing_fields = list(missing_fields)
        self.artifact_label = artifact_label
        msg = (
            f"Cannot generate {artifact_label}: missing required critical data — "
            f"{', '.join(self.missing_fields)} information must be provided."
        )
        super().__init__(msg)


class CyberMaturityConsistencyError(ValueError):
    """Raised by the pre-generation consistency validation gate when unresolved data conflicts exist."""

    def __init__(self, issues: List[str], artifact_label: str = "cybersecurity maturity artifact"):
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


_SAYS_NOT_ASSESSED = re.compile(
    r"\s*(?:(?:was|is|were|are)\s+)?not\s+(?:(?:been|formally|yet|currently)\s+)*(?:assessed|rated|evaluated|covered|audited|in\s+scope)\b[^,;%\d]*$|\s*unassessed\W*$",
    re.IGNORECASE,
)


def _holds_evidence(value: Any) -> bool:
    """Whether an area holds more than remarks such as "Not assessed in this phase."."""
    if isinstance(value, dict):
        return any(_holds_evidence(v) for v in value.values())
    if isinstance(value, list):
        return any(_holds_evidence(v) for v in value)
    return has_captured_value(value) and not (isinstance(value, str) and _SAYS_NOT_ASSESSED.match(value))


def normalize_captured_domains(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    if not isinstance(data, dict):
        return {}
    raw = data.get(spec.domains_key)
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for k, v in raw.items():
        if isinstance(v, dict) and has_captured_value(v) and _holds_evidence(v):
            out[k] = v
    return out


def has_captured_executive_summary(data: Optional[Dict[str, Any]]) -> bool:
    es = data.get("executive_summary") if isinstance(data, dict) else None
    if not isinstance(es, dict):
        return False
    substantive = {k: v for k, v in es.items() if k != "currency"}
    return has_captured_value(substantive)


def has_captured_domains(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]]) -> bool:
    return bool(normalize_captured_domains(spec, data))


def has_captured_items(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]]) -> bool:
    items = data.get(spec.items_key) if isinstance(data, dict) else None
    if not isinstance(items, list):
        return False
    id_keys = {"id", "name", spec.item_name_field, "practice", "category", "domain", "function", "assessed"}
    return any(
        isinstance(p, dict)
        and p.get("assessed") is not False
        and has_captured_value({k: v for k, v in p.items() if k not in id_keys})
        for p in items
    )


def has_captured_dimension_assessments(data: Optional[Dict[str, Any]]) -> bool:
    dims = data.get("dimension_assessments") if isinstance(data, dict) else None
    if not isinstance(dims, list):
        return False
    id_keys = {"practice", "category", "target_group", "date", "comments", "notes"}
    return any(
        isinstance(item, dict)
        and has_captured_value({k: v for k, v in item.items() if k not in id_keys})
        for item in dims
    )


def has_captured_maturity_matrix(data: Optional[Dict[str, Any]]) -> bool:
    mat = data.get("maturity_matrix") if isinstance(data, dict) else None
    if not isinstance(mat, list):
        return False
    id_keys = {"domain", "function", "id", "name"}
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


def has_any_captured_assessment_data(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(data, dict):
        return False
    return any((
        has_captured_executive_summary(data),
        has_captured_domains(spec, data),
        has_captured_items(spec, data),
        has_captured_dimension_assessments(data),
        has_captured_maturity_matrix(data),
        has_captured_findings(data),
        has_captured_recommendations(data),
        bool(get_captured_roadmap_phases(data)),
        has_captured_adoption_playbook(data),
        has_captured_stakeholder_interviews(data),
        bool(captured_responses(spec, data)),
    ))


def validate_critical_data(
    spec: CyberFrameworkSpec,
    data: Optional[Dict[str, Any]],
    artifact_label: Optional[str] = None,
) -> None:
    label = artifact_label or f"{spec.display_name} artifact"
    missing: List[str] = []
    if not get_captured_organization_name(data):
        missing.append("organization name (document_metadata.organization_name)")
    if not has_any_captured_assessment_data(spec, data):
        missing.append(
            f"at least one captured assessment section ({spec.domains_key}, {spec.items_key}, "
            "dimension_assessments, executive_summary, observations_and_findings, "
            "actionable_recommendations, stakeholder_interviews, or roadmap)"
        )
    if missing:
        raise CyberMaturityMissingCriticalDataError(missing, artifact_label=label)


def resolve_benchmark_metadata(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out = dict(spec.benchmark_metadata)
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


def resolve_assumptions_and_limitations(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]]) -> Dict[str, Tuple[str, ...]]:
    out = dict(spec.assumptions_and_limitations)
    if spec.sub_practices:
        done = evaluate_practices(spec, data or {})
        rated = sum(r["score"] is not None for r in done["items"].values())
        one, many = spec.sub_practice_label, spec.sub_practice_label_plural.lower()
        items = spec.items_text
        if not done["answered"]:
            note = f"{spec.item_label_plural} are rated as a whole. The {one.lower()} self-evaluation ({done['total']} {many}) was not completed, so ratings do not show that every individual {one.lower()} was checked."
        else:
            note = f"{one} self-evaluation: {done['answered']} of {done['total']} {many} have a response, and {rated} of {len(spec.practices)} {items} are rated from them. "
            if rated < len(spec.practices):
                note += f"Any other rated {items} are rated as a whole. "
            if not spec.cumulative_levels:
                note += (
                    f"{spec.short_name} sets no rule for rating a {spec.item_text} from its {many}, so this utility averages the responses "
                    "(Not = 1, Partially = 2, Largely = 3, Fully = 4) once all of them are given. "
                )
            note += f"{spec.sub_practice_label_plural} are shown as short summaries; the framework's own text is authoritative."
        out[f"{one} Coverage"] = (note,)
    return out


def resolve_scoring_methodology(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    meth = dict(DEFAULT_SCORING_METHODOLOGY)
    span = spec.score_max - spec.score_min
    meth["five_dimension_formula"] = (
        f"{spec.item_label_singular} Maturity ({spec.scale_label}) = "
        f"{spec.score_min:g} + ((Policy + Process + Workforce + Automation + Verification) / 20) × {span:g}, "
        "where each orthogonal dimension is scored 0–4."
    )
    return meth


def extract_dimension_scores_0_to_20(rec: Dict[str, Any], item_name_field: str = "practice") -> Dict[str, Any]:
    c_nested = rec.get("current_dimensions") if isinstance(rec.get("current_dimensions"), dict) else {}
    t_nested = rec.get("target_dimensions") if isinstance(rec.get("target_dimensions"), dict) else {}
    cur: Dict[str, Optional[float]] = {}
    tgt: Dict[str, Optional[float]] = {}
    for k in CYBER_DIMENSION_KEYS:
        cv = rec.get(f"{k}_current")
        if cv is None:
            cv = c_nested.get(k)
        cur[k] = float(cv) if isinstance(cv, (int, float)) and not isinstance(cv, bool) else None
        tv = rec.get(f"{k}_target")
        if tv is None:
            tv = t_nested.get(k)
        tgt[k] = float(tv) if isinstance(tv, (int, float)) and not isinstance(tv, bool) else None

    c_vals = [v for v in cur.values() if v is not None]
    t_vals = [v for v in tgt.values() if v is not None]
    c_tot = round(sum(c_vals), 1) if c_vals else None
    t_tot = round(sum(t_vals), 1) if t_vals else None
    if c_tot is None and isinstance(rec.get("current_score"), (int, float)):
        c_tot = round(float(rec["current_score"]), 1)
    if t_tot is None and isinstance(rec.get("target_score"), (int, float)):
        t_tot = round(float(rec["target_score"]), 1)
    label = str(rec.get(item_name_field) or rec.get("practice") or rec.get("category") or "Item").strip()
    return {
        "practice": label,
        "target_group": str(rec.get("target_group") or "").strip(),
        "current": cur,
        "target": tgt,
        "current_total": c_tot,
        "target_total": t_tot,
        "gap": round(c_tot - t_tot, 1) if (c_tot is not None and t_tot is not None) else None,
    }


def summarize_dimension_bottlenecks(
    spec: CyberFrameworkSpec,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Computes per-dimension averages (0-4 scale) from captured dimension_assessments."""
    if not isinstance(data, dict):
        return {"has_data": False, "dimensions": [], "weakest_dimension": None, "strongest_dimension": None}

    rows = [r for r in (data.get("dimension_assessments") or []) if isinstance(r, dict)]
    if not rows:
        # Also inspect embedded current_dimensions inside practice/category assessments
        for item in (data.get(spec.items_key) or []):
            if isinstance(item, dict) and isinstance(item.get("current_dimensions"), dict):
                rows.append({
                    spec.item_name_field: item.get(spec.item_name_field) or item.get("name") or item.get("id"),
                    "current_dimensions": item["current_dimensions"],
                    "target_dimensions": item.get("target_dimensions") or {},
                })

    if not rows:
        return {"has_data": False, "dimensions": [], "weakest_dimension": None, "strongest_dimension": None}

    cur_buckets: Dict[str, List[float]] = {k: [] for k in CYBER_DIMENSION_KEYS}
    tgt_buckets: Dict[str, List[float]] = {k: [] for k in CYBER_DIMENSION_KEYS}
    for r in rows:
        parsed = extract_dimension_scores_0_to_20(r, spec.item_name_field)
        for k in CYBER_DIMENSION_KEYS:
            if parsed["current"].get(k) is not None:
                cur_buckets[k].append(float(parsed["current"][k]))
            if parsed["target"].get(k) is not None:
                tgt_buckets[k].append(float(parsed["target"][k]))

    dim_summary: List[Dict[str, Any]] = []
    for k, label in CYBER_DIMENSIONS:
        cv = cur_buckets[k]
        tv = tgt_buckets[k]
        if not cv:
            continue
        c_avg = round(sum(cv) / len(cv), 2)
        t_avg = round(sum(tv) / len(tv), 2) if tv else None
        dim_summary.append({
            "key": k,
            "dimension": label,
            "current_avg": c_avg,
            "target_avg": t_avg,
            "gap": round(t_avg - c_avg, 2) if t_avg is not None else None,
            "sample_count": len(cv),
        })

    if not dim_summary:
        return {"has_data": False, "dimensions": [], "weakest_dimension": None, "strongest_dimension": None}

    weakest = min(dim_summary, key=lambda d: d["current_avg"])
    strongest = max(dim_summary, key=lambda d: d["current_avg"])
    return {
        "has_data": True,
        "record_count": len(rows),
        "dimensions": dim_summary,
        "weakest_dimension": weakest["dimension"],
        "weakest_avg": weakest["current_avg"],
        "strongest_dimension": strongest["dimension"],
        "strongest_avg": strongest["current_avg"],
    }


def _merge_confidence_areas(spec: CyberFrameworkSpec, areas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Evidence is recorded against a domain's key, code or full name; this gives each domain one row."""
    merged: Dict[str, List[Dict[str, Any]]] = {}
    for a in areas:
        key = find_domain(spec, a.get("area"))
        merged.setdefault(spec.domain_display_names.get(key, key) if key else str(a.get("area") or "General"), []).append(a)
    out = []
    for name, rows in merged.items():
        row = {**rows[0], "area": name}
        rated = [r for r in rows if isinstance(r.get("confidence_pct"), (int, float))]
        if len(rows) > 1 and rated:
            counts = [int(r.get("evidence_count") or 1) for r in rated]
            row["confidence_pct"] = round(sum(r["confidence_pct"] * n for r, n in zip(rated, counts)) / sum(counts), 1)
            row["confidence_label"] = _pct_to_confidence_label(row["confidence_pct"])
            row["evidence_count"] = sum(int(r.get("evidence_count") or 1) for r in rows)
        out.append(row)
    return out


def compute_assessment_confidence(
    spec: CyberFrameworkSpec,
    data: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Computes overall and per-area Assessment Confidence % from captured evidence quality."""
    if not isinstance(data, dict):
        return {"has_data": False, "overall_confidence_pct": None, "overall_confidence_label": "", "evidence_count": 0, "by_area": []}

    explicit = data.get("assessment_confidence")
    if isinstance(explicit, dict) and isinstance(explicit.get("by_area"), list) and explicit["by_area"]:
        by_area = [a for a in explicit["by_area"] if isinstance(a, dict)]
        pcts = [float(a["confidence_pct"]) for a in by_area if isinstance(a.get("confidence_pct"), (int, float))]
        overall_pct = (
            float(explicit["overall_confidence_pct"])
            if isinstance(explicit.get("overall_confidence_pct"), (int, float))
            else (round(sum(pcts) / len(pcts), 1) if pcts else None)
        )
        if overall_pct is not None:
            label = explicit.get("overall_confidence_label") or _pct_to_confidence_label(overall_pct)
            return {
                "has_data": True,
                "overall_confidence_pct": round(overall_pct, 1),
                "overall_confidence_label": label,
                "evidence_count": sum(int(a.get("evidence_count") or 1) for a in by_area),
                "by_area": _merge_confidence_areas(spec, by_area),
            }

    area_weights: Dict[str, List[float]] = {}
    evidence_count = 0

    for item in (data.get(spec.items_key) or []):
        if not isinstance(item, dict) or item.get("assessed") is False:
            continue
        conf_lbl = str(item.get("evidence_confidence") or item.get("confidence") or "").strip()
        eq = str(item.get("evidence_quality") or "").strip()
        if not conf_lbl and eq in EVIDENCE_QUALITY_DEFAULT_CONFIDENCE:
            conf_lbl = EVIDENCE_QUALITY_DEFAULT_CONFIDENCE[eq]
        if conf_lbl in CONFIDENCE_WEIGHTS:
            area = str(item.get("domain") or item.get("function") or item.get(spec.item_name_field) or "General")
            area_weights.setdefault(area, []).append(CONFIDENCE_WEIGHTS[conf_lbl])
            evidence_count += 1

    for q in (data.get("questionnaire_responses") or []):
        if not isinstance(q, dict):
            continue
        conf_lbl = str(q.get("confidence") or "").strip()
        eq = str(q.get("evidence_quality") or "").strip()
        if not conf_lbl and eq in EVIDENCE_QUALITY_DEFAULT_CONFIDENCE:
            conf_lbl = EVIDENCE_QUALITY_DEFAULT_CONFIDENCE[eq]
        if conf_lbl in CONFIDENCE_WEIGHTS:
            area = str(q.get("domain") or q.get("area") or "Questionnaire")
            area_weights.setdefault(area, []).append(CONFIDENCE_WEIGHTS[conf_lbl])
            evidence_count += 1

    for d_key, d_val in normalize_captured_domains(spec, data).items():
        conf_lbl = str(d_val.get("evidence_confidence") or "").strip()
        if conf_lbl in CONFIDENCE_WEIGHTS:
            disp = spec.domain_display_names.get(d_key, d_key)
            area_weights.setdefault(disp, []).append(CONFIDENCE_WEIGHTS[conf_lbl])
            evidence_count += 1

    if not area_weights:
        return {"has_data": False, "overall_confidence_pct": None, "overall_confidence_label": "", "evidence_count": 0, "by_area": []}

    by_area_out: List[Dict[str, Any]] = []
    all_w: List[float] = []
    for area, ws in area_weights.items():
        avg_pct = round((sum(ws) / len(ws)) * 100.0, 1)
        all_w.extend(ws)
        by_area_out.append({
            "area": area,
            "confidence_pct": avg_pct,
            "confidence_label": _pct_to_confidence_label(avg_pct),
            "evidence_count": len(ws),
        })

    overall = round((sum(all_w) / len(all_w)) * 100.0, 1)
    return {
        "has_data": True,
        "overall_confidence_pct": overall,
        "overall_confidence_label": _pct_to_confidence_label(overall),
        "evidence_count": evidence_count,
        "by_area": _merge_confidence_areas(spec, by_area_out),
    }


def _pct_to_confidence_label(pct: float) -> str:
    if pct >= 80.0:
        return "High"
    if pct >= 55.0:
        return "Medium"
    if pct >= 35.0:
        return "Low"
    return "Assumed"


def evaluate_operational_kpis(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Evaluates captured cybersecurity operational KPIs strictly separated from capability maturity."""
    if not isinstance(data, dict):
        return []
    kpis_meta = spec.operational_kpis()
    op_block = data.get("operational_kpis") if isinstance(data.get("operational_kpis"), dict) else {}
    domains = data.get(spec.domains_key) if isinstance(data.get(spec.domains_key), dict) else {}

    rows: List[Dict[str, Any]] = []
    for k_key, meta in kpis_meta.items():
        raw_val = op_block.get(k_key)
        if not has_captured_value(raw_val):
            d_key = meta.get("domain_data_key")
            if d_key and isinstance(domains.get(d_key), dict):
                raw_val = domains[d_key].get(k_key)
        if not has_captured_value(raw_val):
            # Scan all domains as fallback
            for dv in domains.values():
                if isinstance(dv, dict) and has_captured_value(dv.get(k_key)):
                    raw_val = dv.get(k_key)
                    break
        if not has_captured_value(raw_val):
            continue

        num = parse_kpi_value(k_key, raw_val)
        if num is None or kpi_range_issue(k_key, raw_val):
            continue

        higher = bool(meta["higher_is_better"])
        lead_t = float(meta["leading_threshold"])
        tgt_t = float(meta["target_threshold"])
        warn_t = float(meta["warning_threshold"])

        if higher:
            if num >= lead_t:
                status = "Leading"
            elif num >= tgt_t:
                status = "On Target"
            elif num >= warn_t:
                status = "Below Target"
            else:
                status = "Critical Gap"
        else:
            if num <= lead_t:
                status = "Leading"
            elif num <= tgt_t:
                status = "On Target"
            elif num <= warn_t:
                status = "Below Target"
            else:
                status = "Critical Gap"

        rows.append({
            "kpi_id": meta["kpi_id"],
            "field": k_key,
            "label": meta["label"],
            "domain_data_key": meta["domain_data_key"],
            "practice_id": meta["practice_id"],
            "raw_value": str(raw_val),
            "numeric_value": num,
            "unit": meta["unit"],
            "higher_is_better": higher,
            "benchmark_value": meta["benchmark_value"],
            "status": status,
        })
    return rows


def correlate_capability_vs_performance(
    spec: CyberFrameworkSpec,
    data: Optional[Dict[str, Any]],
    profile: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Correlates capability maturity against operational KPIs to flag Fragile Heroics
    and Paper Compliance / Execution Lag."""
    if not isinstance(data, dict):
        return []
    kpis = evaluate_operational_kpis(spec, data)
    if not kpis:
        return []

    if profile is None:
        from .charts import resolve_profile
        profile = resolve_profile(spec, data)

    p_by_id: Dict[str, Dict[str, Any]] = {}
    for d in profile.get("domains") or []:
        for p in d.get("practices") or []:
            if p.get("assessed") and p.get("current_score") is not None:
                p_by_id[str(p["id"])] = p

    out: List[Dict[str, Any]] = []
    for kpi in kpis:
        p = p_by_id.get(str(kpi.get("practice_id") or ""))
        cap_score = p["current_score"] if p else None
        kpi_ok = kpi["status"] in ("Leading", "On Target")
        classification = "Unmatched"
        note = "Related capability not yet scored individually."
        if cap_score is not None:
            if cap_score < spec.fragile_heroics_low_cap and kpi_ok:
                classification = "Fragile Heroics"
                note = "Strong security metric sustained despite low repeatable maturity — high key-person & audit fragility."
            elif cap_score >= spec.execution_lag_high_cap and not kpi_ok:
                classification = "Paper Compliance / Execution Lag"
                note = "High documented maturity is not translating into operational security KPIs — inspect control enforcement."
            elif cap_score >= spec.execution_lag_high_cap and kpi_ok:
                classification = "Aligned (Strong)"
                note = "Mature, repeatable capability reliably sustains target security telemetry."
            elif kpi_ok:
                classification = "Aligned (Developing)"
                note = "Moderate capability currently meets target telemetry; institutionalize automation to sustain at scale."
            else:
                classification = "Aligned (Priority Gap)"
                note = "Low capability maturity directly drives underperforming security KPI — prioritize remediation."
        out.append({
            "kpi_id": kpi["kpi_id"],
            "kpi_label": kpi["label"],
            "kpi_value": kpi["raw_value"],
            "kpi_status": kpi["status"],
            "practice_id": kpi["practice_id"],
            "practice_name": p["name"] if p else kpi["practice_id"],
            "capability_score": cap_score,
            "classification": classification,
            "interpretation": note,
        })
    return out


def detect_fragile_heroics(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    corr = correlate_capability_vs_performance(spec, data)
    return [c for c in corr if c["classification"] in ("Fragile Heroics", "Paper Compliance / Execution Lag")]


def extract_top_risks(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]], limit: int = 5) -> List[Dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    explicit = [r for r in (data.get("top_risks") or []) if isinstance(r, dict) and has_captured_value(r)]
    if explicit:
        return [
            {**r, "title": r.get("title") or r.get("impact") or f"Risk {n}", "severity": r.get("severity") or ""}
            for n, r in enumerate(explicit[:limit], start=1)
        ]
    # Derive from Critical / High findings
    severity_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    findings = [f for f in (data.get("observations_and_findings") or []) if isinstance(f, dict) and has_captured_value(f)]
    findings.sort(key=lambda f: severity_rank.get(str(f.get("severity") or "medium").strip().lower(), 2))
    out: List[Dict[str, Any]] = []
    for idx, f in enumerate(findings[:limit], start=1):
        out.append({
            "id": f"RISK-{idx:02d}",
            "title": f.get("title") or f.get("description") or "Security Risk",
            "domain": f.get("domain") or f.get("function") or spec.short_name,
            "severity": f.get("severity") or "",
            "impact": f.get("business_impact") or f.get("description") or "",
            "finding_id": f.get("id") or f.get("finding_id") or "",
        })
    return out


def extract_low_confidence_items(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for d in profile.get("domains") or []:
        for p in d.get("practices") or []:
            if p.get("assessed") and str(p.get("confidence_label") or "") in ("Low", "Assumed"):
                out.append(p)
    return out


def rank_recommendations_by_profile(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    recs = [r for r in (data.get("actionable_recommendations") or []) if isinstance(r, dict) and has_captured_value(r)]
    pri_rank = {"p1": 0, "critical": 0, "high": 1, "p2": 1, "medium": 2, "p3": 2, "low": 3}
    recs.sort(key=lambda r: (
        pri_rank.get(str(r.get("priority") or "P2").strip().lower(), 2),
        -(parse_money_to_usd(r.get("benefit_expected_usd")) or 0.0),
    ))
    return recs


def build_traceability(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    findings = {
        str(f.get("id") or f.get("finding_id") or ""): f
        for f in (data.get("observations_and_findings") or [])
        if isinstance(f, dict)
    }
    roadmap = get_captured_roadmap_phases(data)
    phase_labels = {
        "phase_1_quick_wins": "Phase 1 (0-90d)",
        "phase_2_foundations": "Phase 2 (3-6m)",
        "phase_3_scale_and_culture": "Phase 3 (6-12m)",
    }

    rows: List[Dict[str, Any]] = []
    for idx, rec in enumerate(data.get("actionable_recommendations") or [], start=1):
        if not isinstance(rec, dict) or not has_captured_value(rec):
            continue
        rid = str(rec.get("id") or rec.get("recommendation_id") or f"REC-{idx:02d}")
        fid = str(rec.get("finding_id") or "")
        f_obj = findings.get(fid)
        phase = "—"
        for pk, items in roadmap.items():
            if any(re.search(rf"(?<![\w-]){re.escape(rid)}(?![\w-])", it, re.IGNORECASE) for it in items):
                phase = phase_labels.get(pk, pk)
                break
        rows.append({
            "recommendation_id": rid,
            "priority": rec.get("priority") or "P2",
            "title": rec.get("title") or "",
            "practice": rec.get(spec.item_name_field) or rec.get("practice") or rec.get("category") or rec.get("domain") or "—",
            "finding_id": fid or "—",
            "finding_title": (f_obj.get("title") if isinstance(f_obj, dict) else "") or "—",
            "roadmap_phase": phase,
            "owner": rec.get("owner") or "Not assigned",
            "success_measure": rec.get("success_measure") or "Not defined",
        })
    return rows


def compute_benefit_position(data: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Computes gross/unvalidated benefit/risk-reduction reconciliation across executive summary & recommendations."""
    if not isinstance(data, dict):
        return None
    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    low = es.get("estimated_annual_savings_usd_min")
    high = es.get("estimated_annual_savings_usd_max")
    recs = [r for r in (data.get("actionable_recommendations") or []) if isinstance(r, dict)]
    quant_usd = sum(parse_money_to_usd(r.get("benefit_expected_usd")) or 0.0 for r in recs)
    if not (isinstance(low, (int, float)) and isinstance(high, (int, float))) and quant_usd <= 0:
        return None
    r_low = float(low) if isinstance(low, (int, float)) else round(quant_usd * 0.70, 2)
    r_high = float(high) if isinstance(high, (int, float)) else round(quant_usd * 1.30, 2)

    by_finding: Dict[str, List[str]] = {}
    for idx, r in enumerate(recs, start=1):
        fid = str(r.get("finding_id") or "").strip()
        rid = str(r.get("id") or r.get("recommendation_id") or f"REC-{idx:02d}")
        if fid and parse_money_to_usd(r.get("benefit_expected_usd")):
            by_finding.setdefault(fid, []).append(rid)
    overlapping = [rid for rids in by_finding.values() if len(rids) > 1 for rid in rids]

    return {
        "range_low_usd": min(r_low, r_high),
        "range_high_usd": max(r_low, r_high),
        "quantified_usd": round(quant_usd, 2),
        "unscoped_low_usd": max(0.0, round(min(r_low, r_high) - quant_usd, 2)),
        "unscoped_high_usd": max(0.0, round(max(r_low, r_high) - quant_usd, 2)),
        "overlapping_recommendation_ids": overlapping,
    }


def build_executive_top_10_qa(
    spec: CyberFrameworkSpec,
    data: Dict[str, Any],
    profile: Dict[str, Any],
    conf_info: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Generates up to 10 concise board-level Q&As grounded strictly in captured assessment facts."""
    org = get_captured_organization_name(data) or "the organization"
    cur = profile.get("overall_current")
    tgt = profile.get("overall_target")
    bmk = profile.get("overall_benchmark")
    assessed_domains = [d for d in (profile.get("domains") or []) if d.get("assessed") and d.get("current_score") is not None]
    assessed_items = [p for d in assessed_domains for p in (d.get("practices") or []) if p.get("assessed")]
    weakest_dom = min(assessed_domains, key=lambda d: d["current_score"]) if assessed_domains else None
    strongest_dom = max(assessed_domains, key=lambda d: d["current_score"]) if assessed_domains else None
    bottlenecks = summarize_dimension_bottlenecks(spec, data)
    risks = extract_top_risks(spec, data, limit=3)
    recs = rank_recommendations_by_profile(spec, data)
    heroics = detect_fragile_heroics(spec, data)

    qa: List[Dict[str, Any]] = []
    if cur is not None:
        lvl = profile.get("overall_current_maturity") or spec.score_to_level_fn(cur)
        qa.append({
            "num": len(qa) + 1,
            "question": f"What is {org}'s overall {spec.short_name} cybersecurity maturity?",
            "answer": (
                f"{cur:.2f} / {spec.score_max:g} ({lvl}) across {len(assessed_items)} rated {spec.items_text}"
                + (f", against a 12-month target of {tgt:.2f}" if tgt is not None else "")
                + (f" and an illustrative reference benchmark of {bmk:.2f}." if bmk is not None else ".")
            ),
        })
    if weakest_dom:
        qa.append({
            "num": len(qa) + 1,
            "question": f"Which {spec.group_label_singular.lower()} represents the largest maturity gap?",
            "answer": f"{weakest_dom['display_name']} at {weakest_dom['current_score']:.2f}/{spec.score_max:g} ({weakest_dom['current_maturity']}).",
        })
    if strongest_dom and strongest_dom != weakest_dom:
        qa.append({
            "num": len(qa) + 1,
            "question": f"Where are {org}'s strongest cybersecurity capabilities today?",
            "answer": f"{strongest_dom['display_name']} at {strongest_dom['current_score']:.2f}/{spec.score_max:g} ({strongest_dom['current_maturity']}).",
        })
    if conf_info.get("has_data"):
        qa.append({
            "num": len(qa) + 1,
            "question": "How reliable is the evidence behind these scores?",
            "answer": f"Evidence confidence is {conf_info['overall_confidence_label']} ({conf_info['overall_confidence_pct']:.0f}% across {conf_info['evidence_count']} evidence items).",
        })
    if bottlenecks.get("has_data"):
        qa.append({
            "num": len(qa) + 1,
            "question": "What is the primary 5-Dimension systemic bottleneck?",
            "answer": f"{bottlenecks['weakest_dimension']} ({bottlenecks['weakest_avg']:.1f}/4.0), compared with strongest dimension {bottlenecks['strongest_dimension']} ({bottlenecks['strongest_avg']:.1f}/4.0).",
        })
    if heroics:
        labels = ", ".join(f"{h['kpi_label']} ({h['classification']})" for h in heroics[:2])
        qa.append({
            "num": len(qa) + 1,
            "question": "Are any security metrics masking fragile processes or paper compliance?",
            "answer": f"Yes — {len(heroics)} signal(s) detected: {labels}.",
        })
    if risks:
        qa.append({
            "num": len(qa) + 1,
            "question": "What are the top cybersecurity risks requiring executive attention?",
            "answer": "; ".join(f"{r['title']} ({r['severity']})" if r["severity"] else str(r["title"]) for r in risks[:3]) + ".",
        })
    if recs:
        qa.append({
            "num": len(qa) + 1,
            "question": "What are the highest-priority remediation actions for the next 90 days?",
            "answer": "; ".join(f"{r.get('id', 'REC')}: {r.get('title', '')}" for r in recs[:3]) + ".",
        })
    from process_toolkit.docgen.finops_sections import _usd_per_year

    pos = compute_benefit_position(data)
    if pos and pos.get("range_high_usd"):
        qa.append({
            "num": len(qa) + 1,
            "question": "What is the remediation plan worth?",
            "answer": f"A modeled {_usd_per_year(pos['range_low_usd'], pos['range_high_usd'])} in reduced risk and released capacity. This is gross and has not been validated.",
        })
    owners = list(dict.fromkeys(str(r["owner"]) for r in recs if has_captured_value(r.get("owner"))))
    unowned = [str(r.get("id") or r.get("title")) for r in recs if not has_captured_value(r.get("owner"))]
    if recs:
        qa.append({
            "num": len(qa) + 1,
            "question": "Who is accountable for delivery?",
            "answer": (f"{'; '.join(owners)}. " if owners else "") + (f"No owner is recorded for {', '.join(unowned)}." if unowned else "Every recommendation has a named owner."),
        })
    return qa[:10]


def synchronize_derived_scores(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Dict[str, Any]:
    """Computes canonical profile and synchronizes executive_summary derived scores."""
    from .charts import resolve_profile

    apply_practice_ratings(spec, data)
    profile = resolve_profile(spec, data)
    es = data.setdefault("executive_summary", {})
    if profile.get("overall_current") is not None:
        es["maturity_score"] = profile["overall_current"]
        es["overall_maturity"] = profile["overall_current_maturity"]
    if profile.get("overall_target") is not None:
        es["target_maturity_score"] = profile["overall_target"]
    if profile.get("overall_benchmark") is not None:
        es["industry_benchmark_score"] = profile["overall_benchmark"]
    conf = compute_assessment_confidence(spec, data)
    if conf.get("has_data") and conf.get("overall_confidence_pct") is not None:
        es["overall_confidence_pct"] = conf["overall_confidence_pct"]
    return profile


_NEGATION_RE = re.compile(r"\b(?:not|never|no|nor|neither|without|cannot|non)\b|n['’]t\b", re.IGNORECASE)


def _iter_strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _iter_strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _iter_strings(v)


def _claims(phrase: str, text: str) -> bool:
    """True when `text` makes the claim, rather than disclaiming it ("we are not NIST Certified")."""
    for m in re.finditer(re.escape(phrase), text, re.IGNORECASE):
        sentence_so_far = re.split(r"[.;!?\n]", text[:m.start()])[-1]
        if not _NEGATION_RE.search(sentence_so_far):
            return True
    return False


def extract_maturity_history(
    spec: CyberFrameworkSpec,
    data: Optional[Dict[str, Any]],
    profile: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Captured maturity scores by period, oldest first as captured. Returns [] when none were captured."""
    raw = data.get("maturity_history") if isinstance(data, dict) else None
    current = {"current": "overall_current", "target": "overall_target"}
    out: List[Dict[str, Any]] = []
    for row in raw if isinstance(raw, list) else []:
        if not isinstance(row, dict):
            continue
        period = str(row.get("period") or row.get("year") or "").strip()
        status = str(row.get("status") or "observed").strip().lower()
        score = row.get("overall_score", row.get("score"))
        computed = (profile or {}).get(current.get(status, ""))
        if computed is not None:
            score = computed  # the saved figure for this period goes stale as ratings change
        if period and isinstance(score, (int, float)) and not isinstance(score, bool) and math.isfinite(score):
            out.append({
                "period": period,
                "overall_score": round(float(score), 2),
                "level": spec.score_to_level_fn(float(score)),
                "status": status,
                "note": str(row.get("note") or "").strip(),
            })
    return out


_NO_HEROICS = (
    "No Fragile Heroics or Paper Compliance pattern was found: that check needs dimension scores. "
    "Claimed values that differ from telemetry are reporting gaps and can be named as such."
)


def score_ranges(spec: CyberFrameworkSpec) -> str:
    """Which scores each level covers, e.g. "MIL1 (Initiated) 0.50 to 1.49"."""
    ranges: Dict[str, List[float]] = {}
    for step in range(round(spec.score_min * 100), round(spec.score_max * 100) + 1):
        ranges.setdefault(spec.score_to_level_fn(step / 100), []).append(step / 100)
    return ", ".join(f"{spec.level_title(level)} {scores[0]:.2f} to {scores[-1]:.2f}" for level, scores in ranges.items())


def _level_check(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> str:
    """Compares every saved level with its score. A reviewer without the ranges has called 0.64 a MIL0 score."""
    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    pairs = [("overall", es.get("maturity_score"), es.get("overall_maturity"))]
    pairs += [(str(r.get("id") or r.get(spec.item_name_field)), r.get("current_score"), r.get("current_maturity")) for r in data.get(spec.items_key) or [] if isinstance(r, dict)]
    wrong = [
        f"{name}: {score:g} is {spec.score_to_level_fn(float(score))}, not {level}" for name, score, level in pairs
        if isinstance(score, (int, float)) and not isinstance(score, bool) and str(level or "").strip() and str(level).strip().lower() != spec.score_to_level_fn(float(score)).lower()
    ]
    found = f"These levels do not match their scores: {'; '.join(wrong)}." if wrong else "Every saved level matches its score."
    return f"{found} A level covers these scores: {score_ranges(spec)}."


def validate_consistency(spec: CyberFrameworkSpec, data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Deterministic consistency and compliance audit for C2M2 or NIST CSF 2.0 assessments."""
    if not isinstance(data, dict):
        return {"valid": False, "issues": ["Assessment data must be a JSON object."], "warnings": []}

    issues: List[str] = []
    warnings: List[str] = []

    if not get_captured_organization_name(data):
        issues.append("Missing required organization name (document_metadata.organization_name).")
    if not has_any_captured_assessment_data(spec, data):
        issues.append("No assessment evidence or domain/function data captured.")

    # Check non-endorsement / compliance language across serialized JSON
    texts = list(_iter_strings(data))
    for phrase in spec.forbidden_endorsement_phrases:
        if any(_claims(phrase, t) for t in texts):
            issues.append(f"Prohibited certification/endorsement claim detected: '{phrase}'.")

    # Strict scale range checks
    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    for sk in ("maturity_score", "target_maturity_score", "future_maturity_score", "industry_benchmark_score"):
        sv = es.get(sk)
        if sv is not None:
            if not isinstance(sv, (int, float)) or isinstance(sv, bool) or not (spec.score_min <= float(sv) <= spec.score_max):
                issues.append(f"executive_summary.{sk} ({sv!r}) is outside the {spec.scale_label} range ({spec.scale_range_hint}).")

    valid_levels = {lvl.lower() for lvl in spec.maturity_levels}
    domains = data.get(spec.domains_key)
    if isinstance(domains, dict):
        for dk, dv in domains.items():
            if not isinstance(dv, dict):
                continue
            mat = dv.get("maturity")
            if isinstance(mat, str) and mat.strip() and mat.strip().lower() not in valid_levels:
                issues.append(f"{spec.domains_key}.{dk}.maturity ({mat!r}) is not one of {', '.join(spec.maturity_levels)}.")

    for row in (data.get(spec.items_key) or []):
        if not isinstance(row, dict):
            continue
        lbl = row.get(spec.item_name_field) or row.get("name") or row.get("id") or "item"
        for sk in ("current_score", "target_score", "industry_benchmark"):
            sv = row.get(sk)
            if sv is not None and (
                not isinstance(sv, (int, float)) or isinstance(sv, bool) or not (spec.score_min <= float(sv) <= spec.score_max)
            ):
                issues.append(f"{spec.items_key} '{lbl}' {sk}={sv!r} is outside valid range {spec.scale_range_hint}.")
        for dim_block in ("current_dimensions", "target_dimensions"):
            db = row.get(dim_block)
            if isinstance(db, dict):
                for dk in CYBER_DIMENSION_KEYS:
                    dv = db.get(dk)
                    if dv is not None and (
                        not isinstance(dv, (int, float)) or isinstance(dv, bool) or not (0.0 <= float(dv) <= 4.0)
                    ):
                        issues.append(f"{spec.items_key} '{lbl}' {dim_block}.{dk}={dv!r} must be between 0 and 4.")

    for row in (data.get("dimension_assessments") or []):
        if not isinstance(row, dict):
            continue
        lbl = row.get(spec.item_name_field) or row.get("domain") or "dimension row"
        for dk in CYBER_DIMENSION_KEYS:
            for suffix in ("_current", "_target"):
                dv = row.get(f"{dk}{suffix}")
                if dv is not None and (
                    not isinstance(dv, (int, float)) or isinstance(dv, bool) or not (0.0 <= float(dv) <= 4.0)
                ):
                    issues.append(f"dimension_assessments '{lbl}' {dk}{suffix}={dv!r} must be between 0 and 4.")
        for dim_block in ("current_dimensions", "target_dimensions"):
            db = row.get(dim_block)
            if isinstance(db, dict):
                for dk in CYBER_DIMENSION_KEYS:
                    dv = db.get(dk)
                    if dv is not None and (
                        not isinstance(dv, (int, float)) or isinstance(dv, bool) or not (0.0 <= float(dv) <= 4.0)
                    ):
                        issues.append(f"dimension_assessments '{lbl}' {dim_block}.{dk}={dv!r} must be between 0 and 4.")

    for row in (data.get("maturity_history") or []):
        if isinstance(row, dict):
            sv = row.get("overall_score", row.get("score"))
            if sv is not None and (
                not isinstance(sv, (int, float)) or isinstance(sv, bool) or not (spec.score_min <= float(sv) <= spec.score_max)
            ):
                issues.append(f"maturity_history '{row.get('period') or row.get('year')}' score={sv!r} is outside valid range {spec.scale_range_hint}.")

    kpi_blocks = [data.get("operational_kpis"), *(domains.values() if isinstance(domains, dict) else ())]
    kpi_issues = [
        kpi_range_issue(k, block.get(k))
        for block in kpi_blocks if isinstance(block, dict)
        for k in CYBER_OPERATIONAL_KPI_BENCHMARKS
    ]
    issues.extend(f"{i}." for i in dict.fromkeys(filter(None, kpi_issues)))

    # Traceability FK check
    finding_ids = {
        str(f.get("id") or f.get("finding_id") or "").strip()
        for f in (data.get("observations_and_findings") or [])
        if isinstance(f, dict) and (f.get("id") or f.get("finding_id"))
    }
    for rec in (data.get("actionable_recommendations") or []):
        if not isinstance(rec, dict):
            continue
        fid = str(rec.get("finding_id") or "").strip()
        if fid and finding_ids and fid not in finding_ids:
            warnings.append(f"Recommendation '{rec.get('id') or rec.get('title')}' references unknown finding_id '{fid}'.")

    # Fragile heroics & paper compliance advisories
    heroics = detect_fragile_heroics(spec, data)
    for h in heroics:
        warnings.append(f"{h['classification']}: {h['kpi_label']} ({h['kpi_value']}) vs capability score {h['capability_score']}.")

    return {
        "valid": len(issues) == 0,
        "status": "PASSED" if not issues else "FAILED",
        "issues": issues,
        "warnings": warnings,
        "level_check": _level_check(spec, data),
        "dimensions_note": "5-Dimension scores are optional. When none are saved, the client gave none: that is not a defect, so do not ask for them.",
        "fragile_heroics_summary": f"{len(heroics)} alert(s), listed in warnings." if heroics else _NO_HEROICS,
    }


def enforce_consistency_gate(
    spec: CyberFrameworkSpec,
    data: Dict[str, Any],
    *,
    artifact_label: Optional[str] = None,
    strict: bool = True,
    auto_sync: bool = True,
) -> Dict[str, Any]:
    from .json_store import fill_empty_sections

    working = fill_empty_sections(spec, copy.deepcopy(data))
    # Check raw out-of-range scores BEFORE auto_sync can overwrite executive_summary values
    pre_check = validate_consistency(spec, working)
    if strict and not pre_check["valid"]:
        raise CyberMaturityConsistencyError(pre_check["issues"], artifact_label=artifact_label or spec.display_name)
    if auto_sync and has_any_captured_assessment_data(spec, working):
        try:
            synchronize_derived_scores(spec, working)
        except Exception as e:
            logger.warning("Could not synchronize derived %s scores: %s", spec.display_name, e)
    check = validate_consistency(spec, working)
    if strict and not check["valid"]:
        raise CyberMaturityConsistencyError(check["issues"], artifact_label=artifact_label or spec.display_name)
    return {"data": working, "issues": check["issues"], "warnings": check["warnings"], "valid": check["valid"]}


def prune_uncovered_areas(
    spec: CyberFrameworkSpec,
    data: Dict[str, Any],
    *,
    filter_uncovered: bool = False,
    exclude_areas: Optional[List[str]] = None,
    include_areas: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Removes unassessed, excluded or out-of-scope areas in-place, with every record that belongs to them.

    Terms that match no domain or item are returned in `unresolved_areas` and remove nothing.
    """
    ex_domains, ex_items, unresolved = resolve_areas(spec, exclude_areas)
    in_domains, in_items, in_unresolved = resolve_areas(spec, include_areas)
    unresolved += in_unresolved

    all_items = {p.id: p.domain_key for p in spec.practices}
    gone_items: Set[str] = {i for i, d in all_items.items() if i in ex_items or d in ex_domains}
    if in_domains or in_items:
        gone_items |= {i for i, d in all_items.items() if i not in in_items and d not in in_domains}
    gone_domains = {d.key for d in spec.domains if all(i in gone_items for i, dk in all_items.items() if dk == d.key)}

    def _out_of_scope(rec: Any) -> bool:
        if not isinstance(rec, dict):
            return False
        d_key, item_ids = record_area(spec, rec)
        return item_ids <= gone_items if item_ids else d_key in gone_domains

    # A domain whose own fields are blank is still covered when any of its items is rated or answered.
    covered = {
        item.domain_key for r in data.get(spec.items_key) or []
        if isinstance(r, dict) and r.get("assessed") is not False and has_captured_value(r.get("current_score"))
        for item in [find_item(spec, r.get("id") or r.get(spec.item_name_field))] if item
    }
    answered = {r.get("id") for r in data.get(spec.responses_key) or [] if isinstance(r, dict) and r.get("response")}
    covered |= {spec.practice_by_id[p.item_id].domain_key for p in spec.sub_practices if p.id in answered}

    removed_domains: List[str] = []
    domains = data.get(spec.domains_key)
    if isinstance(domains, dict):
        for d_key in list(domains):
            if (find_domain(spec, d_key) or d_key) in gone_domains or (
                filter_uncovered and d_key not in covered and not has_captured_value(domains[d_key])
            ):
                del domains[d_key]
                removed_domains.append(d_key)

    removed_items: List[str] = []
    items = data.get(spec.items_key)
    if isinstance(items, list):
        kept = []
        for item in items:
            if not isinstance(item, dict):
                continue
            by_id = {**item, spec.item_name_field: item.get("id") or item.get(spec.item_name_field) or item.get("name")}
            if (gone_items and _out_of_scope(by_id)) or (filter_uncovered and item.get("assessed") is False):
                removed_items.append(str(item.get(spec.item_name_field) or item.get("name") or item.get("id") or ""))
            else:
                kept.append(item)
        data[spec.items_key] = kept

    if exclude_areas or include_areas:
        # Without this an excluded item would come back, inheriting the rating of a domain that stays.
        meta = data.get("assessment_metadata")
        if not isinstance(meta, dict):
            meta = data["assessment_metadata"] = {}
        brought_back = in_items | {i for i, d in all_items.items() if d in in_domains}
        still_excluded = (set(meta.get("excluded_items") or []) - brought_back) | gone_items
        meta["excluded_items"] = [i for i in all_items if i in still_excluded]

    if gone_items:
        _prune_records(spec, data, gone_items, gone_domains, _out_of_scope)

    return {"removed_domains": removed_domains, "removed_items": removed_items, "unresolved_areas": unresolved}


def _prune_records(spec: CyberFrameworkSpec, data: Dict[str, Any], gone_items: Set[str], gone_domains: Set[str], out_of_scope: Any) -> None:
    """Drops the KPIs, answers, findings, recommendations and evidence of areas that left the scope."""
    if isinstance(data.get(spec.responses_key), list):
        gone = {p.id for p in spec.sub_practices if p.item_id in gone_items}
        data[spec.responses_key] = [r for r in data[spec.responses_key] if not (isinstance(r, dict) and r.get("id") in gone)]
    gone_fields: Set[str] = set()
    for step in spec.interview_steps:
        ids = step_item_ids(spec, step)
        if ids and set(ids) <= gone_items:
            gone_fields.update(f for f in step.get("target_fields") or () if f.startswith(f"{spec.domains_key}."))
    for field, (d_key, item_id) in spec.kpi_domain_map.items():
        if item_id in gone_items:
            gone_fields.add(f"{spec.domains_key}.{d_key}.{field}")
            if isinstance(data.get("operational_kpis"), dict):
                data["operational_kpis"].pop(field, None)
    for path in gone_fields:
        _, d_key, leaf = path.split(".", 2)
        block = (data.get(spec.domains_key) or {}).get(d_key)
        if isinstance(block, dict):
            block.pop(leaf, None)

    old_rec_ids = _record_ids(data.get("actionable_recommendations"))
    for key in ("observations_and_findings", "actionable_recommendations", "top_risks", "dimension_assessments"):
        if isinstance(data.get(key), list):
            data[key] = [r for r in data[key] if not out_of_scope(r)]
    gone_recs = old_rec_ids - _record_ids(data.get("actionable_recommendations"))
    roadmap = data.get("roadmap")
    if gone_recs and isinstance(roadmap, dict):
        for phase, lines in roadmap.items():
            if isinstance(lines, list):
                roadmap[phase] = [ln for ln in lines if not _mentions_only(str(ln), gone_recs, old_rec_ids)]

    if isinstance(data.get("questionnaire_responses"), list):
        targets = {str(q["id"]): str(q.get("target_field") or "") for tab in spec.questionnaire_tabs for q in tab.get("items") or []}
        gone_prefixes = tuple(f"{spec.domains_key}.{d}." for d in gone_domains)
        data["questionnaire_responses"] = [
            q for q in data["questionnaire_responses"]
            if not isinstance(q, dict)
            or not (targets.get(str(q.get("id")), "") in gone_fields or targets.get(str(q.get("id")), "").startswith(gone_prefixes or ("\0",)))
        ]

    conf = data.get("assessment_confidence")
    if isinstance(conf, dict) and isinstance(conf.get("by_area"), list):
        kept = [a for a in conf["by_area"] if not (isinstance(a, dict) and out_of_scope({"area": a.get("area"), "practice": a.get("area")}))]
        if len(kept) != len(conf["by_area"]):
            data["assessment_confidence"] = {"by_area": kept}


def _record_ids(rows: Any) -> Set[str]:
    return {str(r["id"]) for r in rows or [] if isinstance(r, dict) and r.get("id")}


def _mentions_only(line: str, gone: Set[str], known: Set[str]) -> bool:
    mentioned = {i for i in known if re.search(rf"(?<![\w-]){re.escape(i)}(?![\w-])", line, re.IGNORECASE)}
    return bool(mentioned) and mentioned <= gone


def _suggested_gauge(spec: CyberFrameworkSpec, suggested: float, own: Any) -> str:
    """A chat gauge of the suggested score. Agents that wrote their own gave it a target nobody had set."""
    chart: Dict[str, Any] = {
        "type": "gauge", "title": f"Suggested {spec.short_name} Rating", "value": suggested, "min": spec.score_min, "max": spec.score_max, "scale": spec.schema_type,
        "unit": f" / {spec.score_max:g}", "label": spec.score_to_level_fn(suggested), "subtitle": "Based on the evidence provided",
    }
    if isinstance(own, (int, float)) and not isinstance(own, bool):
        chart.update(target=own, targetLabel="Self-rating", subtitle="Marker: current self-rating")
    return "```chart\n" + json.dumps(chart) + "\n```"


def suggest_rating(
    spec: CyberFrameworkSpec,
    json_content: Optional[Dict[str, Any]] = None,
    interview_notes: str = "",
) -> Dict[str, Any]:
    """Computes an objective suggested maturity rating from saved assessment data and/or raw
    interview notes, comparing objective evidence against self-ratings and flagging Fragile Heroics
    and Paper Compliance."""
    from .json_store import load_master_json

    data = json_content if (isinstance(json_content, dict) and json_content) else load_master_json(spec)
    notes = str(interview_notes or "").strip()

    has_saved = has_any_captured_assessment_data(spec, data)
    if not has_saved and not notes:
        return {
            "status": "INSUFFICIENT_DATA",
            "message": f"No saved {spec.display_name} assessment data or interview notes were provided.",
            "scale": spec.scale_label,
            "area_ratings": [],
        }

    # Parse objective KPI signals from notes if supplied
    note_signals: Dict[str, float] = {}
    if notes:
        patterns = [
            ("critical_vuln_patch_sla_percentage", r"(?:critical\s+vuln(?:erability)?|patch)\s+(?:sla|remediation)[^0-9]{0,20}(\d+(?:\.\d+)?)\s*%"),
            ("mfa_coverage_percentage", r"\bmfa\b[^0-9]{0,20}(\d+(?:\.\d+)?)\s*%"),
            ("edr_siem_asset_coverage_percentage", r"(?:edr|siem|endpoint\s+telemetry)[^0-9]{0,20}(\d+(?:\.\d+)?)\s*%"),
            ("privileged_access_pam_percentage", r"(?:pam|privileged\s+access)[^0-9]{0,20}(\d+(?:\.\d+)?)\s*%"),
            ("mttd_hours", rf"\bmttd\b[^0-9]{{0,20}}(\d+(?:\.\d+)?)\s*{TIME_UNIT}"),
            ("mttr_containment_hours", rf"\bmttr\b[^0-9]{{0,20}}(\d+(?:\.\d+)?)\s*{TIME_UNIT}"),
            ("phishing_simulation_click_rate_percentage", r"phishing[^0-9]{0,20}(\d+(?:\.\d+)?)\s*%"),
            ("backup_recovery_test_success_percentage", r"(?:backup|recovery\s+test)[^0-9]{0,35}(\d+(?:\.\d+)?)\s*%"),
            ("asset_inventory_completeness_percentage", r"asset\s+inventory[^0-9]{0,20}(\d+(?:\.\d+)?)\s*%"),
            ("third_party_tier1_assessed_percentage", r"(?:third[\s-]party|vendor|supply\s+chain)[^0-9]{0,24}(\d+(?:\.\d+)?)\s*%"),
        ]
        for field_k, pat in patterns:
            is_pct = "percentage" in field_k
            # "64% patch SLA, 78% MFA": without this the label takes the number of the next phrase.
            ahead = leading_value(pat.split("[^0-9]")[0], notes, unit="%" if is_pct else TIME_UNIT)
            if ahead:
                number = float(ahead.group(1))
                note_signals[field_k] = number if is_pct else to_hours(number, re.search(TIME_UNIT, ahead.string[ahead.end(1):], re.IGNORECASE).group(0))
                continue
            m = re.search(pat, notes, re.IGNORECASE)
            if m:
                if "percentage" in field_k:
                    note_signals[field_k] = latest_value(m)
                else:
                    # "3 days" and "6 hours to 45 minutes" both have to end up in hours.
                    changed_to = re.match(rf"\s*(?:to|->|→)\s*(\d+(?:\.\d+)?)\s*({TIME_UNIT})", notes[m.end():], re.IGNORECASE)
                    value, unit = changed_to.groups() if changed_to else (m.group(1), re.search(r"[a-z]+$", m.group(0), re.IGNORECASE).group(0))
                    note_signals[field_k] = to_hours(float(value), unit)

    # Merge temporary view with note signals for evaluation
    working = copy.deepcopy(data) if has_saved else {"document_metadata": {"organization_name": "Draft"}, spec.domains_key: {}}
    op_kpis = working.setdefault("operational_kpis", {})
    for k, v in note_signals.items():
        if not has_captured_value(op_kpis.get(k)):
            op_kpis[k] = f"{v}%" if "percentage" in k else f"{v} hrs"

    kpi_rows = evaluate_operational_kpis(spec, working)
    area_ratings: List[Dict[str, Any]] = []
    span = spec.score_max - spec.score_min

    # Score from captured KPIs mapped to domains
    kpi_status_ratio = {"Critical Gap": 0.15, "Below Target": 0.42, "On Target": 0.72, "Leading": 0.95}
    domain_scores: Dict[str, List[float]] = {}
    domain_evidence: Dict[str, List[str]] = {}
    for row in kpi_rows:
        dk = row.get("domain_data_key") or "general"
        sc = round(spec.score_min + kpi_status_ratio[row["status"]] * span, 2)
        domain_scores.setdefault(dk, []).append(sc)
        domain_evidence.setdefault(dk, []).append(f"{row['label']}: {row['raw_value']} ({row['status']})")

    # Include saved domain / practice ratings
    from .charts import resolve_profile
    profile = resolve_profile(spec, working) if has_saved else {"domains": []}
    self_by_domain = {d["key"]: d for d in (profile.get("domains") or []) if d.get("assessed")}

    # Check qualitative cues in notes (ad-hoc, spreadsheet, manual, automated, zero-trust, tabletop)
    neg_cues = len(re.findall(r"\b(?:ad[\s-]hoc|manual|spreadsheet|no\s+(?:formal|annual|regular|periodic)|overdue|backlog|informal|untracked|inconsistent|untested|siloed)\b", notes, re.IGNORECASE))
    pos_cues = len(re.findall(r"\b(?:automated|zero[\s-]trust|continuous|tested\s+quarterly|24x7\s+soc|immutable\s+backup|policy[\s-]as[\s-]code)\b", notes, re.IGNORECASE))
    qual_adj = max(-0.4, min(0.4, (pos_cues - neg_cues) * 0.12))
    if has_saved and not json_content:
        # The notes sent along with a saved assessment are usually an agent's own summary of it. Its choice of words
        # must not move the rating, or the same data gets a different one each time.
        qual_adj = 0.0

    # Extract any self-rated score mentioned in notes (prefer explicit decimal / fraction over MIL2 or Tier 3 digit)
    self_note_score: Optional[float] = None
    m_self = (
        re.search(r"self[\s-]*rat(?:ed|ing)[^;\n]{0,45}?\b(\d+\.\d+)(?:\s*/\s*[34](?:\.0)?)?", notes, re.IGNORECASE)
        or re.search(r"self[\s-]*rat(?:ed|ing)[^;\n]{0,45}?\b(\d+(?:\.\d+)?)\s*/\s*[34](?:\.0)?", notes, re.IGNORECASE)
        or re.search(r"self[\s-]*rat(?:ed|ing)[^0-9]{0,25}(\d+(?:\.\d+)?)", notes, re.IGNORECASE)
    )
    if m_self:
        sv = float(m_self.group(1))
        if spec.score_min <= sv <= spec.score_max:
            self_note_score = sv

    all_domain_keys = list(dict.fromkeys([*domain_scores.keys(), *self_by_domain.keys()]))
    suggested_scores: List[float] = []
    for dk in all_domain_keys:
        disp = spec.domain_display_names.get(dk, dk.replace("_", " ").title())
        self_info = self_by_domain.get(dk)
        self_score = self_info.get("current_score") if self_info else None
        ev_scores = domain_scores.get(dk) or []
        if ev_scores:
            obj_sc = round(max(spec.score_min, min(spec.score_max, (sum(ev_scores) / len(ev_scores)) + qual_adj)), 2)
        elif self_score is not None:
            obj_sc = round(max(spec.score_min, min(spec.score_max, float(self_score) + qual_adj)), 2)
        else:
            continue
        suggested_scores.append(obj_sc)
        delta = round(obj_sc - float(self_score), 2) if self_score is not None else None
        verdict = "Aligned" if delta is not None else "No Self-Rating"
        if delta is not None:
            if delta <= -0.4:
                verdict = "Self-Rating Overstated"
            elif delta >= 0.4:
                verdict = "Self-Rating Conservative"
        area_ratings.append({
            "domain_key": dk,
            "area": disp,
            "suggested_score": obj_sc,
            "suggested_level": spec.score_to_level_fn(obj_sc),
            "self_score": self_score,
            "self_level": spec.score_to_level_fn(self_score) if self_score is not None else None,
            "delta": delta,
            "verdict": verdict,
            "evidence": domain_evidence.get(dk) or ["Derived from captured assessment fields"],
            "confidence": "Medium" if ev_scores else "Low",
        })

    if not suggested_scores and (neg_cues or pos_cues or self_note_score is not None):
        # Pure qualitative notes with no numeric KPIs
        base = spec.score_min + (0.30 if neg_cues > pos_cues else (0.70 if pos_cues > neg_cues else 0.48)) * span
        suggested_scores = [round(base, 2)]
        area_ratings.append({
            "domain_key": "overall",
            "area": f"Overall {spec.short_name} Program (Qualitative Notes)",
            "suggested_score": suggested_scores[0],
            "suggested_level": spec.score_to_level_fn(suggested_scores[0]),
            "self_score": self_note_score,
            "self_level": spec.score_to_level_fn(self_note_score) if self_note_score is not None else None,
            "delta": round(suggested_scores[0] - self_note_score, 2) if self_note_score is not None else None,
            "verdict": (
                "Self-Rating Overstated"
                if self_note_score is not None and (suggested_scores[0] - self_note_score) <= -0.4
                else "Directional Baseline"
            ),
            "evidence": ["Derived from qualitative interview notes; verify with empirical telemetry."],
            "confidence": "Low",
        })

    overall_suggested = round(sum(suggested_scores) / len(suggested_scores), 2) if suggested_scores else None
    saved_overall = (data.get("executive_summary") or {}).get("maturity_score") if has_saved else None
    if saved_overall is None:
        saved_overall = self_note_score
    heroics = detect_fragile_heroics(spec, working)
    if overall_suggested is not None and not any(a["domain_key"] == "overall" for a in area_ratings):
        shown = [{"area": "Overall", "suggested_score": overall_suggested, "self_score": saved_overall}, *area_ratings]
    else:
        shown = area_ratings

    def _cell(score: Any) -> str:
        return f"{float(score):.2f} ({spec.score_to_level_fn(float(score))})" if isinstance(score, (int, float)) else "Not rated"

    def _gap(row: Dict[str, Any]) -> str:
        both = isinstance(row.get("self_score"), (int, float)) and isinstance(row.get("suggested_score"), (int, float))
        return f"{row['suggested_score'] - row['self_score']:+.2f}" if both else "n/a"

    comparison = "\n".join([
        "| Area | Self-rating | Evidence suggests | Gap |", "| :--- | :--- | :--- | :--- |",
        *(f"| {r['area']} | {_cell(r.get('self_score'))} | {_cell(r.get('suggested_score'))} | {_gap(r)} |" for r in shown),
    ])

    return {
        "status": "SUCCESS",
        "framework": spec.display_name,
        "scale": spec.scale_label,
        "overall_suggested_score": overall_suggested,
        "overall_suggested_level": spec.score_to_level_fn(overall_suggested) if overall_suggested is not None else "",
        "self_reported_score": saved_overall,
        "overall_delta": (
            round(overall_suggested - float(saved_overall), 2)
            if overall_suggested is not None and isinstance(saved_overall, (int, float))
            else None
        ),
        "area_ratings": area_ratings,
        "comparison_table": comparison,
        **({"chart_block": _suggested_gauge(spec, overall_suggested, saved_overall), "chart_note": "Copy chart_block as it is, and write no other chart."} if overall_suggested is not None else {}),
        "fragile_heroics_alerts": heroics,
        "fragile_heroics_summary": (
            f"{len(heroics)} alert(s), listed in fragile_heroics_alerts." if heroics else
            _NO_HEROICS
        ),
        "uncovered_domains": [
            d.display_name for d in spec.domains if d.key not in set(all_domain_keys)
        ],
        "uncovered_domains_note": f"These are not rated, for lack of evidence. They are not at {spec.level_title(spec.score_to_level_fn(spec.score_min))}.",
    }
