"""Critical-data validation and captured-content detection for FinOps generators.

Used uniformly across the FinOps Excel (.xlsx), Word (.docx), PowerPoint (.pptx),
and chart generators so that:
1. Missing critical information stops generation with a clear, explicit error
   listing every required piece of information that must be provided.
2. Partial assessments only generate tabs, sections, slides, tables, KPIs, and
   charts for information actually captured in the JSON payload.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

_PLACEHOLDER_STRINGS = frozenset({
    "",
    "n/a",
    "na",
    "none",
    "null",
    "tbd",
    "todo",
    "unknown",
    "not evaluated",
    "not assessed",
    "not provided",
    "-",
    "—",
})


class FinOpsMissingCriticalDataError(ValueError):
    """Raised when critical FinOps assessment information is missing."""

    def __init__(self, missing_fields: List[str], artifact_label: str = "FinOps output") -> None:
        self.missing_fields = list(missing_fields)
        self.artifact_label = artifact_label
        if len(self.missing_fields) == 1:
            missing_text = self.missing_fields[0]
        elif len(self.missing_fields) == 2:
            missing_text = f"{self.missing_fields[0]} and {self.missing_fields[1]}"
        else:
            missing_text = ", ".join(self.missing_fields[:-1]) + f", and {self.missing_fields[-1]}"
        super().__init__(f"Cannot generate {artifact_label}: {missing_text} information must be provided.")


def has_captured_value(value: Any) -> bool:
    """Returns True if `value` represents a real captured datum (not empty/placeholder)."""
    if value is None:
        return False
    if isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return True
    if isinstance(value, str):
        return value.strip().lower() not in _PLACEHOLDER_STRINGS
    if isinstance(value, list):
        return any(has_captured_value(item) for item in value)
    if isinstance(value, dict):
        return any(has_captured_value(v) for v in value.values())
    return True


def normalize_captured_domains(data: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Normalizes `data['domains']` (dict or list) into a dict of non-empty captured domains."""
    raw = data.get("domains") if isinstance(data, dict) else None
    result: Dict[str, Dict[str, Any]] = {}
    if isinstance(raw, dict):
        for key, val in raw.items():
            if isinstance(val, dict) and has_captured_value(val):
                result[str(key)] = val
    elif isinstance(raw, list):
        for idx, item in enumerate(raw):
            if isinstance(item, dict) and has_captured_value(item):
                key = str(item.get("domain_key") or item.get("key") or item.get("domain_name") or item.get("name") or f"domain_{idx}")
                result[key] = item
    return result


def get_captured_organization_name(data: Dict[str, Any]) -> Optional[str]:
    """Returns the captured `document_metadata.organization_name` (or None if missing)."""
    if not isinstance(data, dict):
        return None
    meta = data.get("document_metadata")
    if isinstance(meta, dict):
        org = meta.get("organization_name")
        if isinstance(org, str) and has_captured_value(org):
            return org.strip()
    assess_meta = data.get("assessment_metadata")
    if isinstance(assess_meta, dict):
        org = assess_meta.get("organization_name")
        if isinstance(org, str) and has_captured_value(org):
            return org.strip()
    return None


def has_captured_executive_summary(data: Dict[str, Any]) -> bool:
    es = data.get("executive_summary") if isinstance(data, dict) else None
    if not isinstance(es, dict):
        return False
    # Exclude formatting-only metadata like `currency` so a bare template/currency code
    # is never mistaken for a captured Executive Summary.
    substantive = {k: v for k, v in es.items() if k != "currency"}
    return has_captured_value(substantive)


def has_captured_domains(data: Dict[str, Any]) -> bool:
    return bool(normalize_captured_domains(data))


def has_captured_capabilities(data: Dict[str, Any]) -> bool:
    caps = data.get("capabilities") if isinstance(data, dict) else None
    if not isinstance(caps, list):
        return False
    return any(
        isinstance(c, dict)
        and c.get("assessed") is not False
        and has_captured_value({k: v for k, v in c.items() if k not in ("id", "name", "capability", "domain", "assessed")})
        for c in caps
    )


def has_captured_lens_assessments(data: Dict[str, Any]) -> bool:
    lenses = data.get("lens_assessments") if isinstance(data, dict) else None
    return isinstance(lenses, list) and any(isinstance(item, dict) and has_captured_value(item) for item in lenses)


_LENS_KEYS_TO_LABELS = {
    "knowledge": "Knowledge",
    "process": "Process",
    "metrics": "Metrics",
    "adoption": "Adoption",
    "automation": "Automation",
}


def summarize_finops_lens_bottlenecks(data: Dict[str, Any]) -> Dict[str, Any]:
    """Computes real per-lens (Knowledge/Process/Metrics/Adoption/Automation)
    current vs. target averages across all captured `lens_assessments`
    entries, and identifies the lowest-scoring ("bottleneck") and
    highest-scoring ("strongest") lens -- the same averaging
    docgen/finops_charts.py's render_5lens_radar_dashboard chart uses,
    exposed here as plain data so a Q&A answer can be grounded in real
    numbers instead of the model eyeballing/paraphrasing the raw
    lens_assessments array itself (a real source of hallucinated
    "5-Lens bottleneck" answers otherwise).

    Returns {"has_data": False} if no per-lens scores were captured --
    callers must report that plainly rather than inventing a bottleneck.
    """
    lens_assessments = [la for la in (data.get("lens_assessments") or []) if isinstance(la, dict)]
    if not lens_assessments:
        return {"has_data": False}

    cur_avgs: Dict[str, float] = {}
    tgt_avgs: Dict[str, float] = {}
    uncaptured_lenses: List[str] = []
    for key, label in _LENS_KEYS_TO_LABELS.items():
        c_vals: List[float] = []
        t_vals: List[float] = []
        for la in lens_assessments:
            c_lenses = la.get("current_lenses") if isinstance(la.get("current_lenses"), dict) else {}
            t_lenses = la.get("target_lenses") if isinstance(la.get("target_lenses"), dict) else {}
            cv = c_lenses.get(key) if c_lenses.get(key) is not None else la.get(f"{key}_current")
            tv = t_lenses.get(key) if t_lenses.get(key) is not None else la.get(f"{key}_target")
            if cv is not None:
                c_vals.append(float(cv))
            if tv is not None:
                t_vals.append(float(tv))
        if c_vals:
            cur_avgs[label] = round(sum(c_vals) / len(c_vals), 2)
        else:
            uncaptured_lenses.append(label)
        if t_vals:
            tgt_avgs[label] = round(sum(t_vals) / len(t_vals), 2)

    if not cur_avgs:
        return {"has_data": False}

    bottleneck_label = min(cur_avgs, key=lambda k: cur_avgs[k])
    strongest_label = max(cur_avgs, key=lambda k: cur_avgs[k])
    bottleneck_target = tgt_avgs.get(bottleneck_label)

    return {
        "has_data": True,
        "capability_count": len(lens_assessments),
        "lens_current_averages": cur_avgs,
        "lens_target_averages": tgt_avgs,
        "uncaptured_lenses": uncaptured_lenses,
        "bottleneck_lens": bottleneck_label,
        "bottleneck_current_score": cur_avgs[bottleneck_label],
        "bottleneck_target_score": bottleneck_target,
        "bottleneck_gap": round(bottleneck_target - cur_avgs[bottleneck_label], 2) if bottleneck_target is not None else None,
        "strongest_lens": strongest_label,
        "strongest_current_score": cur_avgs[strongest_label],
    }


def has_captured_maturity_matrix(data: Dict[str, Any]) -> bool:
    mm = data.get("maturity_matrix") if isinstance(data, dict) else None
    return isinstance(mm, list) and any(isinstance(item, dict) and has_captured_value(item) for item in mm)


def has_captured_findings(data: Dict[str, Any]) -> bool:
    findings = data.get("observations_and_findings") if isinstance(data, dict) else None
    return isinstance(findings, list) and any(isinstance(item, dict) and has_captured_value(item) for item in findings)


def has_captured_recommendations(data: Dict[str, Any]) -> bool:
    recs = data.get("actionable_recommendations") if isinstance(data, dict) else None
    return isinstance(recs, list) and any(isinstance(item, dict) and has_captured_value(item) for item in recs)


def get_captured_roadmap_phases(data: Dict[str, Any]) -> Dict[str, List[Any]]:
    """Returns only the roadmap phases that actually contain captured items."""
    rm = data.get("roadmap") if isinstance(data, dict) else None
    if not isinstance(rm, dict):
        return {}
    phase_aliases = (
        ("phase_1", ("phase_1_quick_wins", "phase_1_quick_wins_30d", "phase_1_30_days", "phase_1")),
        ("phase_2", ("phase_2_foundations", "phase_2_foundational_capabilities_90d", "phase_2_90_days", "phase_2")),
        ("phase_3", ("phase_3_scale_and_culture", "phase_3_scale_and_culture_180d", "phase_3_180_days", "phase_3")),
    )
    captured: Dict[str, List[Any]] = {}
    for canonical, keys in phase_aliases:
        for k in keys:
            val = rm.get(k)
            if isinstance(val, list):
                cleaned = [item for item in val if has_captured_value(item)]
                if cleaned:
                    captured[canonical] = cleaned
                    break
            elif isinstance(val, str) and has_captured_value(val):
                captured[canonical] = [val.strip()]
                break
    return captured


def has_captured_roadmap(data: Dict[str, Any]) -> bool:
    return bool(get_captured_roadmap_phases(data))


def has_captured_adoption_playbook(data: Dict[str, Any]) -> bool:
    ap = data.get("adoption_playbook") if isinstance(data, dict) else None
    return isinstance(ap, dict) and has_captured_value(ap)


def has_captured_glossary(data: Dict[str, Any]) -> bool:
    gl = data.get("glossary_and_references") if isinstance(data, dict) else None
    return isinstance(gl, list) and any(isinstance(item, dict) and has_captured_value(item) for item in gl)


def has_any_captured_assessment_data(data: Dict[str, Any]) -> bool:
    """Returns True if at least one assessment data section has captured content."""
    if not isinstance(data, dict):
        return False
    return any((
        has_captured_executive_summary(data),
        has_captured_domains(data),
        has_captured_capabilities(data),
        has_captured_lens_assessments(data),
        has_captured_maturity_matrix(data),
        has_captured_findings(data),
        has_captured_recommendations(data),
        has_captured_roadmap(data),
        has_captured_adoption_playbook(data),
        has_captured_glossary(data),
    ))


def validate_finops_critical_data(
    data: Any,
    artifact_label: str = "FinOps output",
) -> None:
    """Validates that the minimum critical FinOps fields are present before generation.

    Critical requirements:
    - ``document_metadata.organization_name`` (non-empty string)
    - At least one captured assessment section (``executive_summary``, ``domains``,
      ``capabilities``, ``lens_assessments``, ``maturity_matrix``,
      ``observations_and_findings``, ``actionable_recommendations``, ``roadmap``,
      ``adoption_playbook``, or ``glossary_and_references``).

    Raises:
        FinOpsMissingCriticalDataError: Lists all missing critical items in the form
            ``Cannot generate <artifact_label>: <XXX> information must be provided.``
    """
    missing: List[str] = []
    if not isinstance(data, dict):
        missing.append("document_metadata.organization_name")
        missing.append(
            "at least one captured assessment section (executive_summary, domains, capabilities, "
            "lens_assessments, maturity_matrix, observations_and_findings, actionable_recommendations, or roadmap)"
        )
        raise FinOpsMissingCriticalDataError(missing, artifact_label=artifact_label)

    if not get_captured_organization_name(data):
        missing.append("document_metadata.organization_name")

    if not has_any_captured_assessment_data(data):
        missing.append(
            "at least one captured assessment section (executive_summary, domains, capabilities, "
            "lens_assessments, maturity_matrix, observations_and_findings, actionable_recommendations, or roadmap)"
        )

    if missing:
        raise FinOpsMissingCriticalDataError(missing, artifact_label=artifact_label)


# ==============================================================================
# OBJECTIVE SUGGESTED MATURITY RATING ENGINE (CRAWL / WALK / RUN)
# ==============================================================================

_FINOPS_DOMAIN_LABELS: Dict[str, str] = {
    "cost_allocation_and_visibility": "Cost Allocation, Tagging & Visibility",
    "forecasting_and_budgeting": "Forecasting, Budgeting & Anomaly Management",
    "unit_economics_and_kpis": "Unit Economics & Business Value KPIs",
    "rate_optimization": "Rate Optimization (RIs / Savings Plans / CUDs)",
    "workload_optimization": "Workload Rightsizing & Waste Elimination",
    "network_and_data_transfer": "Network & Data Transfer Optimization",
    "ai_and_data_platforms": "AI / GenAI & Data Platform Cost Governance",
    "organizational_governance_and_culture": "FinOps Operating Model, Governance & Culture",
    "sustainability": "Cloud Sustainability & Carbon Reporting",
}

_FINOPS_RATING_SCORE: Dict[str, float] = {
    "crawl": 1.5,
    "walk": 3.0,
    "run": 4.5,
}


def _finops_score_to_rating(score: float) -> str:
    if score >= 3.8:
        return "Run"
    if score >= 2.3:
        return "Walk"
    return "Crawl"


def _parse_finops_subjective_score(label: Any) -> Optional[float]:
    if not has_captured_value(label):
        return None
    s = str(label).strip().lower()
    for key, val in _FINOPS_RATING_SCORE.items():
        if key in s:
            return val
    try:
        v = float(s)
        if math.isfinite(v) and 1.0 <= v <= 5.0:
            return round(v, 2)
    except ValueError:
        pass
    return None


def _compare_finops_objective_vs_subjective(
    obj_score: float,
    obj_rating: str,
    subj_score: Optional[float],
    subj_rating: Optional[str],
) -> tuple:
    if subj_score is None:
        return None, "No Self-Rating Provided"
    delta = round(subj_score - obj_score, 2)
    if subj_rating and subj_rating.strip().lower() == obj_rating.strip().lower() and abs(delta) < 0.75:
        return delta, "Confirmed (Aligned)"
    if delta >= 0.75:
        return delta, f"Likely Over-Rated / Optimism Bias (+{delta:.2f} vs. objective evidence)"
    if delta <= -0.75:
        return delta, f"Likely Under-Rated ({delta:.2f} vs. objective evidence)"
    return delta, "Broadly Aligned (Minor Variance)"


def _extract_finops_signals_from_notes(notes: str) -> Dict[str, List[Dict[str, Any]]]:
    """Extracts conservative, rubric-backed evidence signals from free-form interview notes
    so consultants can get an objective Crawl/Walk/Run rating even before persisting JSON."""
    if not notes or not isinstance(notes, str) or not notes.strip():
        return {}
    text = notes.strip()
    low = text.lower()
    signals: Dict[str, List[Dict[str, Any]]] = {}

    def _add(dom: str, score: float, reason: str, conf: str = "Medium") -> None:
        signals.setdefault(dom, []).append({"score": score, "reason": reason, "confidence": conf})

    # 1. Cost Allocation & Tagging
    m_tag = re.search(r"(?:tag(?:ging|ged)?|allocat(?:ed|ion))[^0-9%\n]{0,35}(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m_tag:
        pct = float(m_tag.group(1))
        if pct >= 85:
            _add("cost_allocation_and_visibility", 4.5, f"Tagging/allocation reported at {pct:g}% (>=85% Run threshold)")
        elif pct >= 60:
            _add("cost_allocation_and_visibility", 3.0, f"Tagging/allocation reported at {pct:g}% (60–84% Walk threshold)")
        else:
            _add("cost_allocation_and_visibility", 1.5, f"Tagging/allocation reported at {pct:g}% (<60% Crawl threshold)")
    m_unalloc = re.search(r"unallocated[^0-9%\n]{0,25}(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m_unalloc:
        pct = float(m_unalloc.group(1))
        if pct <= 10:
            _add("cost_allocation_and_visibility", 4.5, f"Unallocated spend is {pct:g}% (<=10% Run threshold)")
        elif pct <= 25:
            _add("cost_allocation_and_visibility", 3.0, f"Unallocated spend is {pct:g}% (11–25% Walk threshold)")
        else:
            _add("cost_allocation_and_visibility", 1.5, f"Unallocated spend is {pct:g}% (>25% Crawl threshold)")
    if re.search(r"manual(?:ly)?\s+(?:in\s+)?excel|spreadsheet\s+split|export\s+to\s+csv|monthly\s+pdf", low):
        _add("cost_allocation_and_visibility", 1.5, "Manual Excel/CSV/PDF cost reporting indicates Crawl-level automation", "Low")
    elif re.search(r"azure\s+policy\s+(?:deny|enforce)|scp\s+deny|automated\s+showback|automated\s+chargeback|focus\s+export", low):
        _add("cost_allocation_and_visibility", 4.2, "Automated policy enforcement / automated showback-chargeback indicates Run capability", "Medium")

    # 2. Forecasting & Budgeting
    m_var = re.search(r"(?:forecast\s+)?variance[^0-9%\n]{0,25}(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m_var:
        pct = float(m_var.group(1))
        if pct <= 10:
            _add("forecasting_and_budgeting", 4.5, f"Forecast variance at {pct:g}% (<=10% Run threshold)")
        elif pct <= 20:
            _add("forecasting_and_budgeting", 3.0, f"Forecast variance at {pct:g}% (11–20% Walk threshold)")
        else:
            _add("forecasting_and_budgeting", 1.5, f"Forecast variance at {pct:g}% (>20% Crawl threshold)")
    if re.search(r"no\s+anomal|manual\s+anomal|email\s+alert\s+only|soft\s+alert", low):
        _add("forecasting_and_budgeting", 1.8, "Reactive/manual anomaly or soft-alert-only budget tracking (Crawl)", "Low")
    elif re.search(r"automated\s+anomal|real[-\s]?time\s+anomal|automated\s+quota|driver[-\s]?based\s+forecast", low):
        _add("forecasting_and_budgeting", 4.2, "Automated anomaly response / driver-based forecasting (Run)", "Medium")

    # 3. Rate Optimization
    m_ri = re.search(r"(?:commitment|ri|reservation|savings\s+plan|cud)[^0-9%\n]{0,35}(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m_ri:
        pct = float(m_ri.group(1))
        if pct >= 70:
            _add("rate_optimization", 4.5, f"Commitment coverage/utilization reported at {pct:g}% (>=70% Run threshold)")
        elif pct >= 40:
            _add("rate_optimization", 3.0, f"Commitment coverage/utilization reported at {pct:g}% (40–69% Walk threshold)")
        else:
            _add("rate_optimization", 1.5, f"Commitment coverage/utilization reported at {pct:g}% (<40% Crawl threshold)")
    elif re.search(r"on[-\s]?demand\s+only|no\s+(?:ri|reservation|savings\s+plan)", low):
        _add("rate_optimization", 1.5, "Mostly On-Demand / no active commitment portfolio (Crawl)", "Low")

    # 4. Workload Optimization
    if re.search(r"automated\s+rightsiz|auto[-\s]?scal|spot\s+(?:instance|vm)|scheduled\s+(?:stop|shutdown)", low):
        _add("workload_optimization", 3.8, "Automated rightsizing, scheduling, or Spot adoption reported (Walk/Run)", "Medium")
    elif re.search(r"rarely\s+rightsiz|never\s+rightsiz|ignore\s+advisor|manual\s+rightsiz|idle\s+resource", low):
        _add("workload_optimization", 1.8, "Manual/infrequent rightsizing or persistent idle resources (Crawl)", "Low")

    # 5. Unit Economics
    if re.search(r"no\s+unit\s+(?:cost|econom)|don'?t\s+track\s+(?:unit|cogs)|not\s+tracking\s+cogs", low):
        _add("unit_economics_and_kpis", 1.5, "No unit cost / COGS per customer or transaction tracked (Crawl)", "Low")
    elif re.search(r"cost\s+per\s+(?:user|customer|transaction|build|request)|unit\s+econom.*dashboard|automated\s+cogs", low):
        _add("unit_economics_and_kpis", 4.0, "Operational unit economics / COGS metrics actively tracked (Walk/Run)", "Medium")

    # 6. Governance & Culture
    if re.search(r"finance\s+only|engineering\s+(?:doesn'?t|never)\s+look|siloed\s+finops|one[-\s]?person\s+finops", low):
        _add("organizational_governance_and_culture", 1.7, "Siloed FinOps / low engineering engagement (Crawl)", "Low")
    elif re.search(r"cross[-\s]?functional\s+finops|engineering\s+reviews?\s+weekly|finops\s+coe|embedded\s+champion", low):
        _add("organizational_governance_and_culture", 3.8, "Cross-functional FinOps CoE with active engineering cadence (Walk/Run)", "Medium")

    return signals


def suggest_finops_maturity_rating(
    json_content: Optional[Dict[str, Any]] = None,
    interview_notes: Optional[str] = None,
) -> Dict[str, Any]:
    """Deterministically computes an objective suggested FinOps Foundation maturity rating
    (Crawl / Walk / Run on 1.0–5.0 scale) from captured assessment data (partial or full)
    and/or free-form interview notes, comparing objective evidence against any subjective
    self-assessed ratings to highlight optimism bias or under-rating.

    Never fabricates ratings for domains with no captured evidence.
    """
    from ..schema.finops_json import load_master_finops_json
    from .spreadsheet import (
        ID_TO_ITEM,
        _eval_choice_maturity_formula,
        _eval_numeric_maturity_formula,
        _get_nested_val,
    )
    from .taxonomy import legacy_domain_effective_weight
    from .update import _extract_observed_metric_number
    from .weights import compute_weighted_average, resolve_weights

    data: Dict[str, Any] = {}
    if isinstance(json_content, dict) and json_content:
        data = json_content
    else:
        persisted = load_master_finops_json()
        if isinstance(persisted, dict):
            data = persisted

    note_signals = _extract_finops_signals_from_notes(interview_notes or "")
    resolved_w = resolve_weights(data)
    sc_weights = resolved_w.get("scorecard_area_weights") or {}
    domains_blk = data.get("domains") if isinstance(data.get("domains"), dict) else {}

    maturity_map = {"Crawl": 1.5, "Walk": 3.0, "Run": 4.5}
    domain_ratings: List[Dict[str, Any]] = []
    unassessed_domains: List[str] = []
    weighted_pairs: List[tuple] = []

    for dom_key, dom_label in _FINOPS_DOMAIN_LABELS.items():
        dom_dict = domains_blk.get(dom_key) if isinstance(domains_blk.get(dom_key), dict) else {}
        subj_label = dom_dict.get("maturity") or dom_dict.get("maturity_level")
        subj_score = _parse_finops_subjective_score(subj_label)
        subj_clean = str(subj_label).strip() if has_captured_value(subj_label) else None

        scores: List[float] = []
        evidence_signals: List[str] = []
        empirical_count = 0

        # Evaluate every captured question in this domain via canonical FinOps Excel formulas
        prefix = f"domains.{dom_key}."
        seen_ids: set = set()
        for item in ID_TO_ITEM.values():
            iid = item.get("id")
            if iid in seen_ids:
                continue
            seen_ids.add(iid)
            target = str(item.get("target_field") or "")
            if not target.startswith(prefix):
                continue
            answer = _get_nested_val(data, target)
            if not has_captured_value(answer):
                continue
            ans_str = str(answer).strip()
            mat: Optional[str] = None
            if item.get("choices"):
                mat = _eval_choice_maturity_formula(item, ans_str)
            elif "{row}" in str(item.get("maturity_formula") or ""):
                num = _extract_observed_metric_number(ans_str)
                mat = _eval_numeric_maturity_formula(item, num)
            if mat in maturity_map:
                scores.append(maturity_map[mat])
                empirical_count += 1
                q_lbl = str(item.get("topic") or target.split(".")[-1]).strip()
                evidence_signals.append(f"{q_lbl}: '{ans_str}' -> {mat} ({maturity_map[mat]:.1f})")

        # Incorporate any objective signals extracted from free-form interview notes
        for ns in note_signals.get(dom_key, []):
            scores.append(float(ns["score"]))
            evidence_signals.append(f"Interview Note: {ns['reason']}")

        if not scores:
            unassessed_domains.append(dom_label)
            continue

        obj_score = round(sum(scores) / len(scores), 2)
        obj_rating = _finops_score_to_rating(obj_score)
        delta, verdict = _compare_finops_objective_vs_subjective(obj_score, obj_rating, subj_score, subj_clean)
        w_pct = round(float(legacy_domain_effective_weight(dom_key, sc_weights)), 1)
        weighted_pairs.append((obj_score, w_pct))

        if empirical_count >= 3:
            conf = "High"
        elif empirical_count >= 1 or len(scores) >= 2:
            conf = "Medium"
        else:
            conf = "Low"

        verif = (
            "Cross-check claimed figures against raw FOCUS/billing export or live cloud portal view."
            if conf != "High" or (delta is not None and abs(delta) >= 0.75)
            else "Evidence-backed; re-verify at next quarterly FinOps review."
        )
        domain_ratings.append({
            "area_key": dom_key,
            "area_label": dom_label,
            "weight_pct": w_pct,
            "suggested_score": obj_score,
            "suggested_rating": obj_rating,
            "subjective_rating": subj_clean,
            "subjective_score": subj_score,
            "delta": delta,
            "verdict": verdict,
            "confidence": conf,
            "evidence_count": len(scores),
            "evidence_signals": evidence_signals[:5],
            "verification_needed": verif,
        })

    # Include 5-Lens summary if captured
    lens_summary = summarize_finops_lens_bottlenecks(data) if has_captured_lens_assessments(data) else {"has_data": False}

    # If no domain metrics or notes were captured, fall back to lens_assessments if available
    if not domain_ratings and lens_summary.get("has_data"):
        lens_avgs = [
            float(info["current_avg"])
            for info in (lens_summary.get("lenses") or {}).values()
            if isinstance(info, dict) and info.get("current_avg") is not None
        ]
        if lens_avgs:
            # Map 0-4 lens avg onto 1.0-5.0 scale cleanly (1.0 + avg)
            l_score = round(min(5.0, max(1.0, 1.0 + (sum(lens_avgs) / len(lens_avgs)))), 2)
            l_rating = _finops_score_to_rating(l_score)
            weighted_pairs.append((l_score, 100.0))
            domain_ratings.append({
                "area_key": "five_lens_composite",
                "area_label": "5-Lens Capability Assessment Composite",
                "weight_pct": 100.0,
                "suggested_score": l_score,
                "suggested_rating": l_rating,
                "subjective_rating": None,
                "subjective_score": None,
                "delta": None,
                "verdict": "Derived from 5-Lens Ratings",
                "confidence": "Medium",
                "evidence_count": lens_summary.get("assessed_records", 1),
                "evidence_signals": [
                    f"Strongest Lens: {lens_summary.get('strongest_lens')} | Bottleneck: {lens_summary.get('bottleneck_lens')}"
                ],
                "verification_needed": "Capture concrete billing/tagging/commitment KPIs to triangulate 5-Lens scores.",
            })

    if not domain_ratings:
        return {
            "has_data": False,
            "framework": "FinOps Foundation (Crawl / Walk / Run)",
            "scoring_scale": "1.0–5.0 (Crawl < 2.3 | Walk 2.3–3.79 | Run >= 3.8); 5 Lenses 0–4 each (0–20 total)",
            "message": (
                "No ratable FinOps metrics, questionnaire answers, 5-Lens scores, or interview notes have been "
                "captured yet. Share partial interview notes or persist assessment inputs to generate an objective rating."
            ),
            "domain_ratings": [],
            "unassessed_domains": list(_FINOPS_DOMAIN_LABELS.values()),
        }

    overall_score = compute_weighted_average(weighted_pairs)
    overall_rating = _finops_score_to_rating(overall_score) if overall_score is not None else "Crawl"
    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    subj_ov_label = str(es["overall_maturity"]).strip() if has_captured_value(es.get("overall_maturity")) else None
    subj_ov_score: Optional[float] = None
    if isinstance(es.get("maturity_score"), (int, float)) and not isinstance(es.get("maturity_score"), bool):
        subj_ov_score = round(float(es["maturity_score"]), 2)
    elif subj_ov_label:
        subj_ov_score = _parse_finops_subjective_score(subj_ov_label)

    ov_delta, ov_verdict = _compare_finops_objective_vs_subjective(
        overall_score or 1.5, overall_rating, subj_ov_score, subj_ov_label
    )

    high_cnt = sum(1 for d in domain_ratings if d["confidence"] == "High")
    med_cnt = sum(1 for d in domain_ratings if d["confidence"] == "Medium")
    overall_conf = "High" if high_cnt >= max(1, len(domain_ratings) * 0.6) else ("Medium" if (high_cnt + med_cnt) >= max(1, len(domain_ratings) * 0.5) else "Low")
    cov_pct = round((len(domain_ratings) / len(_FINOPS_DOMAIN_LABELS)) * 100.0, 1)

    return {
        "has_data": True,
        "organization_name": get_captured_organization_name(data) or "Unassigned / Interview Notes",
        "framework": "FinOps Foundation (Crawl / Walk / Run)",
        "scoring_scale": "1.0–5.0 (Crawl < 2.3 | Walk 2.3–3.79 | Run >= 3.8); 5 Lenses 0–4 each (0–20 total)",
        "overall_suggested_score": overall_score,
        "overall_suggested_rating": overall_rating,
        "overall_confidence": overall_conf,
        "assessed_area_count": len(domain_ratings),
        "total_area_count": len(_FINOPS_DOMAIN_LABELS),
        "coverage_percentage": cov_pct,
        "subjective_overall_rating": subj_ov_label,
        "subjective_overall_score": subj_ov_score,
        "overall_delta": ov_delta,
        "overall_verdict": ov_verdict,
        "domain_ratings": domain_ratings,
        "unassessed_domains": unassessed_domains,
        "lens_summary": lens_summary,
    }
