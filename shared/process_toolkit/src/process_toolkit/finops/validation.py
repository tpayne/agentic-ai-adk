"""Critical-data validation and captured-content detection for FinOps generators.

Used uniformly across the FinOps Excel (.xlsx), Word (.docx), PowerPoint (.pptx),
and chart generators so that:
1. Missing critical information stops generation with a clear, explicit error
   listing every required piece of information that must be provided.
2. Partial assessments only generate tabs, sections, slides, tables, KPIs, and
   charts for information actually captured in the JSON payload.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from process_toolkit.assessment.views import suggested_rating_views
from process_toolkit.assessment.guards import self_assessment
from process_toolkit.assessment.text_metrics import affirmed, latest_value

# Single-source-of-truth maturity thresholds (1.0–5.0 scale) & framework metadata
FINOPS_WALK_THRESHOLD: float = 2.3
FINOPS_RUN_THRESHOLD: float = 3.8
# 5-Lens 0–20 scale aligned with 0–5 (total / 4.0): Crawl 0–9 (<2.3), Walk 10–15 (2.3–3.7), Run 16–20 (>=3.8)
FINOPS_LENS_WALK_MIN_20: int = 10
FINOPS_LENS_RUN_MIN_20: int = 16

FINOPS_SAVINGS_CLASSIFICATIONS = (
    "Identified",
    "Estimated",
    "Validated",
    "Expected",
)

FINOPS_BENEFIT_TYPES = (
    "Direct Spend Reduction",
    "Cost Avoidance",
    "Allocation / Governance",
    "Operational Efficiency",
    "Risk Reduction",
    "Business Value",
)

FINOPS_BENCHMARK_METADATA: Dict[str, Any] = {
    "source": "Toolkit Framework Reference Model (Illustrative — NOT an official FinOps Foundation empirical survey)",
    "date": "2026 Reference Calibration",
    "population": "Illustrative multi-cloud enterprise baseline",
    "disclaimer": (
        "Reference benchmark scores (typically 2.0–3.0/5.0) are illustrative toolkit calibration baselines "
        "used for directional comparison only, not official FinOps Foundation peer survey percentiles."
    ),
}

FINOPS_SCORING_METHODOLOGY: Dict[str, Any] = {
    "scale": "1.0–5.0 custom toolkit composite (Crawl < 2.3 | Walk 2.3–3.7 | Run >= 3.8)",
    "questionnaire_scoring": "Scored questionnaire items map deterministically to Crawl (1.5), Walk (3.0), or Run (4.5); N/A and blank items are excluded from denominators.",
    "five_lens_role": (
        "Diagnostic & triangulation assessment across Knowledge, Process, Metrics, Adoption, and Automation (0–4 per lens, 0–20 total; "
        "mapped to 0–5 via total/4.0: Crawl 0–9, Walk 10–15, Run 16–20). Questionnaire ratings remain the primary scored baseline; "
        "5-Lens scores act as a diagnostic view and fallback only where explicit capability ratings are absent."
    ),
    "attribution": (
        "FinOps Foundation Framework domain/capability taxonomy adapted under CC BY 4.0. "
        "The 1.0–5.0 composite scale, 2.3/3.8 cutoffs, configurable percentage weighting, and financial models are "
        "custom toolkit conventions — not an official FinOps Foundation certification or scoring standard."
    ),
}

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
    "cost_allocation_and_metadata": "Cost Allocation, Tagging & Visibility",
    "budgeting_and_forecasting": "Forecasting, Budgeting & Anomaly Management",
    "unit_economics_and_kpis": "Unit Economics & Business Value KPIs",
    "rate_optimization": "Rate Optimization (RIs / Savings Plans / CUDs)",
    "workload_optimization": "Workload Rightsizing & Waste Elimination",
    "network_and_data_transfer": "Network & Data Transfer Optimization",
    "ai_and_data_platforms": "AI / GenAI & Data Platform Cost Governance",
    "organizational_governance_and_culture": "FinOps Operating Model, Governance & Culture",
    "sustainability": "Cloud Sustainability & Carbon Reporting",
}

_FINOPS_DOMAIN_ALIASES: Dict[str, Tuple[str, ...]] = {
    "cost_allocation_and_metadata": ("cost_allocation_and_metadata", "cost_allocation_and_visibility"),
    "budgeting_and_forecasting": ("budgeting_and_forecasting", "forecasting_and_budgeting"),
}

_FINOPS_RATING_SCORE: Dict[str, float] = {
    "crawl": 1.5,
    "walk": 3.0,
    "run": 4.5,
}


def _finops_score_to_rating(score: float) -> str:
    if score >= FINOPS_RUN_THRESHOLD:
        return "Run"
    if score >= FINOPS_WALK_THRESHOLD:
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


_ALWAYS_ON_RE = re.compile(
    r"(?:non[-\s]?prod\w*|dev\s*/\s*test|dev\s+and\s+test|development|test\s+environments?)[^.;\n]{0,60}(?:24\s*/\s*7|around\s+the\s+clock)", re.IGNORECASE
)
_NOT_ANY_MORE_RE = re.compile(r"\b(?:no\s+longer|not|used\s+to|stopped)\b", re.IGNORECASE)


def _runs_around_the_clock(text: str) -> bool:
    m = _ALWAYS_ON_RE.search(text or "")
    return bool(m) and not _NOT_ANY_MORE_RE.search(m.group(0))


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

    from .update import _parse_metrics_from_text

    stated = _parse_metrics_from_text(text)

    def _stated(path: str) -> Optional[float]:
        """A figure in front of its label ("61% of our spend is allocated"), which the patterns below do not find."""
        value = str(stated.get(f"domains.{path}") or "").rstrip("%")
        return float(value) if value else None

    # 1. Cost Allocation & Tagging
    m_tag = re.search(r"\b(?:tag(?:ging|ged|s)?\b|allocat(?:ed|ion))[^0-9%\n]{0,35}(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    pct = latest_value(m_tag) if m_tag else _stated("cost_allocation_and_metadata.allocation_percentage")
    if pct is not None:
        if pct >= 85:
            _add("cost_allocation_and_metadata", 4.5, f"Tagging/allocation reported at {pct:g}% (>=85% Run threshold)")
        elif pct >= 60:
            _add("cost_allocation_and_metadata", 3.0, f"Tagging/allocation reported at {pct:g}% (60–84% Walk threshold)")
        else:
            _add("cost_allocation_and_metadata", 1.5, f"Tagging/allocation reported at {pct:g}% (<60% Crawl threshold)")
    m_unalloc = re.search(r"unallocated[^0-9%\n]{0,25}(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m_unalloc:
        pct = latest_value(m_unalloc)
        if pct <= 10:
            _add("cost_allocation_and_metadata", 4.5, f"Unallocated spend is {pct:g}% (<=10% Run threshold)")
        elif pct <= 25:
            _add("cost_allocation_and_metadata", 3.0, f"Unallocated spend is {pct:g}% (11–25% Walk threshold)")
        else:
            _add("cost_allocation_and_metadata", 1.5, f"Unallocated spend is {pct:g}% (>25% Crawl threshold)")
    if re.search(r"manual(?:ly)?\s+(?:in\s+(?:an?\s+)?)?(?:excel|spreadsheets?)|spreadsheet\s+split|export\s+to\s+csv|monthly\s+pdf", low):
        _add("cost_allocation_and_metadata", 1.5, "Costs are split or reported by hand, such as in a spreadsheet (Crawl)", "Low")
    elif affirmed(r"azure\s+policy\s+(?:deny|enforce)|scp\s+deny|automated\s+showback|automated\s+chargeback|focus\s+export", low):
        _add("cost_allocation_and_metadata", 4.2, "Automated policy enforcement / automated showback-chargeback indicates Run capability", "Medium")

    # 2. Forecasting & Budgeting
    m_var = re.search(r"(?:forecast\s+)?variance[^0-9%\n]{0,25}(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    pct = latest_value(m_var) if m_var else _stated("budgeting_and_forecasting.historical_variance_percentage")
    if pct is not None:
        if pct <= 10:
            _add("budgeting_and_forecasting", 4.5, f"Forecast variance at {pct:g}% (<=10% Run threshold)")
        elif pct <= 20:
            _add("budgeting_and_forecasting", 3.0, f"Forecast variance at {pct:g}% (11–20% Walk threshold)")
        else:
            _add("budgeting_and_forecasting", 1.5, f"Forecast variance at {pct:g}% (>20% Crawl threshold)")
    if re.search(r"no\s+anomal|manual\s+anomal|email\s+alert\s+only|soft\s+alert", low):
        _add("budgeting_and_forecasting", 1.8, "Reactive/manual anomaly or soft-alert-only budget tracking (Crawl)", "Low")
    elif affirmed(r"automated\s+anomal|real[-\s]?time\s+anomal|automated\s+quota|driver[-\s]?based\s+forecast", low):
        _add("budgeting_and_forecasting", 4.2, "Automated anomaly response / driver-based forecasting (Run)", "Medium")

    # 3. Rate Optimization
    m_ri = re.search(r"\b(?:commitments?|ris?|reservations?|savings\s+plans?|cuds?)\b[^0-9%\n]{0,35}(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    pct = latest_value(m_ri) if m_ri else _stated("rate_optimization.commitment_coverage_percentage")
    if pct is not None:
        if pct >= 75:
            _add("rate_optimization", 4.5, f"Commitment coverage/utilization reported at {pct:g}% (>=75% Run threshold)")
        elif pct >= 40:
            _add("rate_optimization", 3.0, f"Commitment coverage/utilization reported at {pct:g}% (40–74% Walk threshold)")
        else:
            _add("rate_optimization", 1.5, f"Commitment coverage/utilization reported at {pct:g}% (<40% Crawl threshold)")
    elif re.search(r"on[-\s]?demand\s+only|no\s+(?:ri|reservation|savings\s+plan)", low):
        _add("rate_optimization", 1.5, "Mostly On-Demand / no active commitment portfolio (Crawl)", "Low")

    # 4. Workload Optimization
    if affirmed(r"automated\s+rightsiz|auto[-\s]?scal|spot\s+(?:instance|vm)|scheduled\s+(?:stop|shutdown)", low):
        _add("workload_optimization", 3.8, "Automated rightsizing, scheduling, or Spot adoption reported (Walk/Run)", "Medium")
    elif re.search(r"rarely\s+rightsiz|never\s+rightsiz|ignore\s+advisor|manual\s+rightsiz|idle\s+resource", low):
        _add("workload_optimization", 1.8, "Manual/infrequent rightsizing or persistent idle resources (Crawl)", "Low")

    if _runs_around_the_clock(text):
        _add("workload_optimization", 1.5, "Non-production environments run 24/7 without a schedule (Crawl)")

    # 5. Unit Economics
    if re.search(r"no\s+unit\s+(?:cost|econom)|don'?t\s+track\s+(?:unit|cogs)|not\s+tracking\s+cogs", low):
        _add("unit_economics_and_kpis", 1.5, "No unit cost / COGS per customer or transaction tracked (Crawl)", "Low")
    elif affirmed(r"cost\s+per\s+(?:user|customer|transaction|build|request)|unit\s+econom.*dashboard|automated\s+cogs", low):
        _add("unit_economics_and_kpis", 4.0, "Operational unit economics / COGS metrics actively tracked (Walk/Run)", "Medium")

    # 6. Governance & Culture
    if re.search(r"finance\s+only|engineering\s+(?:doesn'?t|never)\s+look|siloed\s+finops|one[-\s]?person\s+finops", low):
        _add("organizational_governance_and_culture", 1.7, "Siloed FinOps / low engineering engagement (Crawl)", "Low")
    elif affirmed(r"cross[-\s]?functional\s+finops|engineering\s+reviews?\s+weekly|finops\s+(?:coe|center\s+of\s+excellence)|embedded\s+champion", low):
        _add("organizational_governance_and_culture", 3.8, "Cross-functional FinOps CoE with active engineering cadence (Walk/Run)", "Medium")
    elif re.search(r"finops\s+(?:coe|center\s+of\s+excellence)", low):
        _add("organizational_governance_and_culture", 1.5, "No FinOps CoE in place (Crawl)", "Low")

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
    own_ratings = self_assessment(data)
    calculated_levels = False
    domain_ratings: List[Dict[str, Any]] = []
    unassessed_domains: List[str] = []
    weighted_pairs: List[tuple] = []

    for dom_key, dom_label in _FINOPS_DOMAIN_LABELS.items():
        alias_keys = _FINOPS_DOMAIN_ALIASES.get(dom_key, (dom_key,))
        dom_dict: Dict[str, Any] = {}
        for ak in alias_keys:
            cand = domains_blk.get(ak)
            if isinstance(cand, dict) and cand:
                dom_dict = {**dom_dict, **cand}
        subj_label = own_ratings["domains"].get(dom_key) or dom_dict.get("maturity") or dom_dict.get("maturity_level")
        subj_score = _parse_finops_subjective_score(subj_label)
        subj_clean = str(subj_label).strip() if has_captured_value(subj_label) else None
        if dom_key not in own_ratings["domains"] and dom_dict.get("evidence_confidence"):
            subj_clean = subj_score = None  # our own rating, not a claim of the client's
            calculated_levels = True

        scores: List[float] = []
        evidence_signals: List[str] = []
        empirical_count = 0
        verified_evidence_count = 0

        # Evaluate every captured question in this domain via canonical FinOps Excel formulas
        prefixes = tuple(f"domains.{ak}." for ak in alias_keys)
        seen_ids: set = set()
        for item in ID_TO_ITEM.values():
            iid = item.get("id")
            if iid in seen_ids:
                continue
            seen_ids.add(iid)
            target = str(item.get("target_field") or "")
            if not target.startswith(prefixes):
                continue
            field_leaf = target.split(".")[-1]
            answer = _get_nested_val(data, target)
            if not has_captured_value(answer) and field_leaf in dom_dict:
                answer = dom_dict.get(field_leaf)
            if not has_captured_value(answer):
                continue
            ans_str = str(answer).strip()
            mat: Optional[str] = None
            if item.get("choices"):
                mat = _eval_choice_maturity_formula(item, ans_str)
            elif "{row}" in str(item.get("maturity_formula") or ""):
                num = _extract_observed_metric_number(ans_str)
                mat = _eval_numeric_maturity_formula(item, num, raw_value=answer)
            if mat in maturity_map:
                scores.append(maturity_map[mat])
                empirical_count += 1
                q_lbl = str(item.get("topic") or field_leaf).strip()
                evidence_signals.append(f"{q_lbl}: '{ans_str}' -> {mat} ({maturity_map[mat]:.1f})")

        # Check explicit questionnaire_responses / legacy capabilities rows for verified evidence
        q_rows = data.get("questionnaire_responses") if isinstance(data.get("questionnaire_responses"), list) else []
        for row in q_rows:
            if not isinstance(row, dict):
                continue
            tf = str(row.get("target_field") or "")
            if tf.startswith(prefixes):
                c_lbl = str(row.get("confidence") or "").strip().lower()
                if c_lbl == "high" and has_captured_value(row.get("evidence")):
                    verified_evidence_count += 1

        # Incorporate any objective signals extracted from free-form interview notes
        for ns in note_signals.get(dom_key, []):
            scores.append(float(ns["score"]))
            evidence_signals.append(f"Interview Note: {ns['reason']}")

        if dom_key == "workload_optimization" and not any("24/7" in s for s in evidence_signals) and _runs_around_the_clock(
            f"{dom_dict.get('findings') or ''} {dom_dict.get('sme_interview_notes') or ''}"
        ):
            scores.append(1.5)
            evidence_signals.append("Saved finding: non-production environments run 24/7 without a schedule (Crawl)")

        if not scores:
            unassessed_domains.append(dom_label)
            continue

        obj_score = round(sum(scores) / len(scores), 2)
        obj_rating = _finops_score_to_rating(obj_score)
        delta, verdict = _compare_finops_objective_vs_subjective(obj_score, obj_rating, subj_score, subj_clean)
        w_pct = round(float(legacy_domain_effective_weight(dom_key, sc_weights)), 1)
        weighted_pairs.append((obj_score, w_pct))

        if verified_evidence_count >= 2 or (empirical_count >= 3 and verified_evidence_count >= 1):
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
            float(val)
            for val in (lens_summary.get("lens_current_averages") or {}).values()
            if isinstance(val, (int, float)) and not isinstance(val, bool)
        ]
        if lens_avgs:
            # Align with finops_charts.py: total/4.0 == avg_per_lens * 1.25 (clamped to 1.0–5.0)
            l_score = round(min(5.0, max(1.0, (sum(lens_avgs) / len(lens_avgs)) * 1.25)), 2)
            l_rating = _finops_score_to_rating(l_score)
            weighted_pairs.append((l_score, 100.0))
            domain_ratings.append({
                "area_key": "five_lens_composite",
                "area_label": "5-Lens Capability Assessment Composite (Diagnostic Fallback)",
                "weight_pct": 100.0,
                "suggested_score": l_score,
                "suggested_rating": l_rating,
                "subjective_rating": None,
                "subjective_score": None,
                "delta": None,
                "verdict": "Derived from 5-Lens Ratings",
                "confidence": "Medium",
                "evidence_count": int(lens_summary.get("capability_count") or 1),
                "evidence_signals": [
                    f"Strongest Lens: {lens_summary.get('strongest_lens')} | Bottleneck: {lens_summary.get('bottleneck_lens')}"
                ],
                "verification_needed": "Capture concrete billing/tagging/commitment KPIs to triangulate 5-Lens scores.",
            })

    if not domain_ratings:
        return {
            "has_data": False,
            "framework": "FinOps Foundation (Crawl / Walk / Run)",
            "scoring_scale": "1.0–5.0 (Crawl < 2.3 | Walk 2.3–3.7 | Run >= 3.8); 5 Lenses 0–4 each (0–20 total)",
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
    if own_ratings.get("overall_maturity") or own_ratings.get("maturity_score"):
        es = own_ratings
    elif calculated_levels:
        es = {}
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

    result = {
        "has_data": True,
        "organization_name": get_captured_organization_name(data) or "Unassigned / Interview Notes",
        "framework": "FinOps Foundation (Crawl / Walk / Run)",
        "scoring_scale": "1.0–5.0 (Crawl < 2.3 | Walk 2.3–3.7 | Run >= 3.8); 5 Lenses 0–4 each (0–20 total)",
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
    saved_score = (data.get("executive_summary") or {}).get("maturity_score") if isinstance(data.get("executive_summary"), dict) else None
    if calculated_levels and isinstance(saved_score, (int, float)) and overall_score is not None and abs(saved_score - overall_score) > 0.05:
        result["score_note"] = (
            f"The report shows {saved_score:g}, because it scores each area at its level's standard value (Crawl 1.5, Walk 3.0, Run 4.5). "
            f"{overall_score:g} averages the single pieces of evidence. Tell the user this in one sentence when you show both."
        )
    return {**result, **suggested_rating_views("FinOps", "finops", 5, lambda v: "Run" if v >= 3.8 else "Walk" if v >= 2.3 else "Crawl", result)}


# ==============================================================================
# EVIDENCE CONFIDENCE, COVERAGE, FINANCIAL RECONCILIATION & CONSISTENCY GATE
# ==============================================================================

_CONFIDENCE_WEIGHT_MAP: Dict[str, float] = {
    "high": 100.0,
    "verified": 100.0,
    "medium": 68.0,
    "stakeholder-reported": 65.0,
    "low": 35.0,
    "assumed": 20.0,
    "unverified": 25.0,
}

_NON_FINANCIAL_BENEFIT_PATTERNS = (
    "unallocated",
    "governed",
    "allocation",
    "visibility",
    "showback",
    "chargeback",
    "governance",
    "esg",
    "carbon",
    "compliance",
    "avoidance",
    "audit",
)


def _is_zero_disk_count(val: Any) -> bool:
    """True when an unattached-disk metric represents zero unattached volumes
    (handling integer/float 0 as well as '0', '0 volumes', 'none' case-insensitively)."""
    if val is None or isinstance(val, bool):
        return False
    if isinstance(val, (int, float)):
        return math.isfinite(val) and float(val) == 0.0
    return str(val).strip().lower() in ("0", "0 volumes", "0 disks", "none")


def classify_recommendation_benefit_type(rec: Dict[str, Any]) -> str:
    """Returns canonical benefit type (distinguishing direct spend reduction from
    cost avoidance, allocation/governance, or operational efficiency)."""
    explicit = str(rec.get("benefit_type") or "").strip()
    if explicit:
        return explicit
    fi = str(rec.get("financial_impact") or "").lower()
    title = str(rec.get("title") or "").lower()
    combined = f"{fi} {title}"
    if any(k in fi for k in ("unallocated", "governed", "visibility", "allocation")):
        return "Allocation / Governance"
    if "avoidance" in combined or "preventative" in combined:
        return "Cost Avoidance"
    if any(k in fi for k in ("saving", "reduction", "cut", "recapture", "lower")) and not any(
        k in fi for k in ("unallocated", "governed")
    ):
        return "Direct Spend Reduction"
    est_usd = rec.get("estimated_annual_savings_usd")
    if (
        isinstance(est_usd, (int, float))
        and not isinstance(est_usd, bool)
        and math.isfinite(est_usd)
        and float(est_usd) > 0
        and not any(k in combined for k in ("esg", "carbon", "governance", "policy", "compliance", "tagging"))
    ):
        return "Direct Spend Reduction"
    if any(k in combined for k in ("esg", "carbon", "margin", "unit economics")):
        return "Business Value"
    if any(k in combined for k in ("governance", "policy", "compliance", "tagging")):
        return "Allocation / Governance"
    return "Operational Efficiency"


def compute_finops_assessment_confidence(data: Dict[str, Any]) -> Dict[str, Any]:
    """Computes evidence-backed confidence from captured questionnaire_responses
    (and any legacy capability rows carrying confidence/evidence) without inheriting
    fake 'High' ratings from blank templates or double-counting mirrored imports."""
    if not isinstance(data, dict):
        return {"has_data": False, "overall_confidence_pct": None, "overall_confidence_label": "Unverified", "counts": {}}

    records: List[Dict[str, Any]] = []
    seen_keys: set = set()
    has_q_responses = isinstance(data.get("questionnaire_responses"), list) and len(data["questionnaire_responses"]) > 0

    def _is_answered_row(row: Dict[str, Any]) -> bool:
        if "metric_raw" in row:
            raw = str(row.get("metric_raw") or "").strip()
            if not raw:
                return False
            if str(row.get("maturity_level") or "").strip().lower() in ("n/a", "na", "not applicable"):
                return False
        return True

    if has_q_responses:
        for r in data["questionnaire_responses"]:
            if not isinstance(r, dict) or not _is_answered_row(r):
                continue
            key = (str(r.get("id") or "").strip(), str(r.get("target_field") or "").strip())
            if key != ("", ""):
                if key in seen_keys:
                    continue
                seen_keys.add(key)
            records.append(r)

    if isinstance(data.get("capabilities"), list):
        for c in data["capabilities"]:
            if not isinstance(c, dict):
                continue
            if not (c.get("confidence") or c.get("evidence") or c.get("evidence_source")):
                continue
            if not _is_answered_row(c):
                continue
            # Avoid double-counting when fresh Excel import mirrors questionnaire_responses into capabilities[]
            if has_q_responses and "metric_raw" in c and c.get("current_score") is None and c.get("current_maturity") is None:
                continue
            key = (str(c.get("id") or "").strip(), str(c.get("target_field") or "").strip())
            if key != ("", "") and key in seen_keys:
                continue
            if key != ("", ""):
                seen_keys.add(key)
            records.append(c)

    if isinstance(data.get("observations_and_findings"), list):
        for f in data["observations_and_findings"]:
            if isinstance(f, dict) and f.get("confidence"):
                records.append(f)

    counts = {"High": 0, "Medium": 0, "Low": 0, "Unverified": 0}
    weights: List[float] = []
    for rec in records:
        conf_raw = str(rec.get("confidence") or "").strip().lower()
        if conf_raw in ("n/a", "na", "not applicable"):
            continue
        ev_raw = rec.get("evidence") or rec.get("evidence_source") or ""
        has_ev = has_captured_value(ev_raw)
        if not conf_raw:
            counts["Unverified"] += 1
            weights.append(_CONFIDENCE_WEIGHT_MAP["unverified"])
            continue
        if conf_raw in ("high", "verified"):
            # Do not grant High confidence without an evidence source cited
            if has_ev:
                counts["High"] += 1
                weights.append(100.0)
            else:
                counts["Medium"] += 1
                weights.append(65.0)
        elif conf_raw in ("medium", "stakeholder-reported"):
            counts["Medium"] += 1
            weights.append(68.0)
        elif conf_raw == "low":
            counts["Low"] += 1
            weights.append(35.0)
        else:
            counts["Unverified"] += 1
            weights.append(25.0)

    if not weights:
        # Check explicit assessment_confidence override if present in JSON
        ac = data.get("assessment_confidence")
        if isinstance(ac, dict) and isinstance(ac.get("overall_confidence_pct"), (int, float)):
            pct = round(float(ac["overall_confidence_pct"]), 1)
            lbl = "High" if pct >= 80 else ("Medium" if pct >= 55 else "Low")
            return {
                "has_data": True,
                "overall_confidence_pct": pct,
                "overall_confidence_label": lbl,
                "evidence_records": int(ac["evidence_records"]) if isinstance(ac.get("evidence_records"), (int, float)) else 0,
                "counts": ac["counts"] if isinstance(ac.get("counts"), dict) and ac["counts"] else counts,
            }
        return {
            "has_data": False,
            "overall_confidence_pct": None,
            "overall_confidence_label": "Unverified (Stakeholder-Reported)",
            "evidence_records": 0,
            "counts": counts,
        }

    pct = round(sum(weights) / len(weights), 1)
    lbl = "High" if pct >= 80.0 else ("Medium" if pct >= 55.0 else "Low")
    return {
        "has_data": True,
        "overall_confidence_pct": pct,
        "overall_confidence_label": lbl,
        "evidence_records": len(weights),
        "counts": counts,
    }


def compute_finops_coverage(data: Dict[str, Any]) -> Dict[str, Any]:
    """Computes explicit assessment coverage across the 22 FinOps capabilities,
    separating Assessed, Not Applicable (N/A / zero-weight), and Not Assessed."""
    from .capability_fields import match_capability_name, with_standard_capability_fields
    from .taxonomy import FINOPS_CAPABILITIES
    from .weights import resolve_weights

    data = with_standard_capability_fields(data)
    if not isinstance(data, dict):
        return {
            "assessed_count": 0,
            "applicable_count": len(FINOPS_CAPABILITIES),
            "na_count": 0,
            "total_capabilities": len(FINOPS_CAPABILITIES),
            "weighted_coverage_pct": 0.0,
            "summary_label": f"Assessment Coverage: 0% (0/{len(FINOPS_CAPABILITIES)} applicable capabilities)",
        }

    resolved_w = resolve_weights(data)
    cap_weights = resolved_w.get("capability_weights") or {}
    domains_blk = data.get("domains") if isinstance(data.get("domains"), dict) else {}
    legacy_evidence_fields: Dict[str, Dict[str, Tuple[str, ...]]] = {
        "1.1": {
            "cost_allocation_and_metadata": (
                "focus_specification_alignment", "billing_data_normalization", "billing_data_granularity",
                "billing_data_latency", "reseller_billing_access",
            ),
        },
        "1.2": {
            "cost_allocation_and_metadata": (
                "allocation_percentage", "allocated_spend_percentage", "tagging_strategy_coverage",
                "tagging_policy_status", "mandatory_tag_keys", "tagging_compliance_percentage",
                "account_subscription_structure",
            ),
        },
        "1.3": {
            "cost_allocation_and_metadata": ("billing_data_normalization", "focus_specification_alignment"),
            "unit_economics_and_kpis": ("executive_finops_reporting_cadence",),
            "organizational_governance_and_culture": ("engineering_cost_visibility",),
        },
        "1.4": {
            "budgeting_and_forecasting": (
                "budget_alerting_mechanisms", "anomaly_detection_mechanism", "anomaly_detection_status",
                "anomaly_resolution_sla_hours",
            ),
            "organizational_governance_and_culture": ("engineering_cost_visibility",),
        },
        "2.1": {
            "workload_optimization": (
                "modern_architecture_adoption", "architecture_modernization", "managed_vs_self_hosted_data_services",
            ),
            "network_and_data_transfer": (
                "egress_spend_percentage", "cross_az_traffic_spend", "private_connectivity_status",
            ),
        },
        "2.2": {
            "workload_optimization": (
                "average_cpu_utilization", "compute_rightsizing_cadence", "idle_resource_automation",
                "idle_and_orphaned_resource_cleanup", "autoscaling_adoption", "modern_storage_volume_percentage",
                "storage_lifecycle_policies", "unattached_disks_count", "non_prod_scheduling_percentage",
            ),
        },
        "2.3": {
            "rate_optimization": (
                "license_cost_optimization", "licensing_optimization", "saas_license_reclamation",
                "saas_spend_allocation",
            ),
            "ai_and_data_platforms": (
                "data_warehouse_lakehouse_governance", "lakehouse_cost_governance",
                "managed_vs_hosted_cost_governance",
            ),
        },
        "2.4": {
            "rate_optimization": (
                "commitment_coverage_percentage", "commitment_utilization_percentage", "spot_preemptible_adoption",
                "commitment_laddering_policy", "commitment_portfolio_mix",
                "commitment_ownership_and_contract_model", "enterprise_commit_drawdown",
            ),
        },
        "2.5": {"sustainability": ("emissions_tracking_status", "green_region_policy")},
        "3.1": {
            "organizational_governance_and_culture": (
                "engineering_cost_visibility", "iac_cost_estimation_in_cicd", "deployment_cost_approval_model",
            ),
            "budgeting_and_forecasting": ("forecast_driver_inputs",),
        },
        "3.2": {
            "budgeting_and_forecasting": (
                "forecasting_cadence", "historical_variance_percentage", "variance_percentage",
                "variance_threshold_percentage", "forecast_horizon", "forecast_driver_inputs",
            ),
        },
        "3.3": {
            "budgeting_and_forecasting": (
                "budget_granularity", "budget_alert_thresholds", "budget_alerting_mechanisms",
                "budget_governance_controls", "historical_variance_percentage",
            ),
        },
        "3.4": {
            "rate_optimization": ("commitment_coverage_percentage",),
            "workload_optimization": ("average_cpu_utilization",),
            "network_and_data_transfer": ("egress_spend_percentage",),
        },
        "3.5": {
            "unit_economics_and_kpis": (
                "primary_unit_metrics", "additional_unit_metrics", "secondary_unit_metrics",
                "cogs_vs_opex_classification", "unit_cost_trend", "unit_economic_tracking_maturity",
            ),
            "ai_and_data_platforms": ("genai_unit_economics", "ai_unit_cost_metric"),
        },
        "4.1": {
            "organizational_governance_and_culture": (
                "finops_operating_model", "cross_functional_alignment",
                "dedicated_finops_function_status", "dedicated_finops_headcount",
            ),
        },
        "4.2": {
            "organizational_governance_and_culture": (
                "finops_certified_practitioners_count", "focp_certified_engineers_count",
                "enablement_and_training", "finops_operating_model",
            ),
        },
        "4.3": {
            "cost_allocation_and_metadata": (
                "enforcement_mechanism", "account_subscription_structure",
            ),
            "organizational_governance_and_culture": (
                "cloud_policy_guardrails", "service_allowlist_denylist_guardrails",
            ),
        },
        "4.4": {
            "cost_allocation_and_metadata": (
                "shared_cost_allocation_model", "unallocated_spend_treatment", "non_taggable_cost_handling",
            ),
        },
        "4.5": {
            "organizational_governance_and_culture": (
                "cross_functional_alignment", "incentive_kpi_structures", "ocm_and_federated_pacing",
            ),
        },
        "4.6": {
            "organizational_governance_and_culture": (
                "executive_reporting_cadence", "dedicated_finops_headcount", "finops_operating_model",
            ),
        },
        "4.7": {
            "cost_allocation_and_metadata": ("focus_specification_alignment",),
            "ai_and_data_platforms": ("llm_model_routing_and_token_efficiency", "llm_prompt_caching_and_gateway"),
            "organizational_governance_and_culture": ("engineering_cost_visibility", "infosec_tool_vetting_status"),
        },
        "4.8": {
            "ai_and_data_platforms": ("gpu_utilization_tracking", "gpu_cluster_cost_attribution"),
            "sustainability": ("green_region_policy",),
            "organizational_governance_and_culture": ("cross_functional_alignment",),
        },
    }

    # Identify explicitly assessed capabilities from capabilities[], lens_assessments[], or domains.*
    explicit_cap_ids: set = set()
    na_cap_ids: set = set()
    spec_by_id = {s.id: s for s in FINOPS_CAPABILITIES}
    spec_by_name: Dict[str, Any] = {}
    for spec in FINOPS_CAPABILITIES:
        spec_by_name[spec.name.lower()] = spec
        spec_by_name.update({alias.lower(): spec for alias in spec.legacy_aliases})

    def _cap_weight(spec: Any) -> float:
        w = cap_weights.get(spec.name)
        if w is None:
            w = cap_weights.get(spec.id, 0.0)
        return float(w or 0.0)

    for c in (data.get("capabilities") or []):
        if not isinstance(c, dict):
            continue
        cid = str(c.get("id") or "").strip()
        cname = str(c.get("name") or c.get("capability") or "").strip().lower()
        spec = spec_by_id.get(cid) or spec_by_name.get(cname)
        if spec is None:
            continue
        override_str = str(c.get("assessor_override_maturity") or "").strip().lower()
        status = str(c.get("status") or c.get("current_maturity") or c.get("maturity_level") or "").strip().lower()
        if override_str in ("n/a", "na", "not applicable") or status in ("n/a", "na", "not applicable"):
            na_cap_ids.add(spec.id)
        elif c.get("assessed") is False:
            continue
        elif (
            c.get("current_score") is not None
            or has_captured_value(c.get("current_maturity"))
            or has_captured_value(c.get("assessor_override_maturity"))
        ):
            explicit_cap_ids.add(spec.id)

    # Only current-state lens evidence counts; target-only or named-but-empty rows do not.
    for la in (data.get("lens_assessments") or []):
        if not isinstance(la, dict):
            continue
        cname = str(la.get("capability") or "").strip().lower()
        spec = spec_by_name.get(cname) or spec_by_id.get(cname) or match_capability_name(cname)
        if spec is None:
            continue
        current_lenses = la.get("current_lenses")
        flat_current = ("knowledge_current", "process_current", "metrics_current", "adoption_current", "automation_current")
        has_current_evidence = (
            la.get("current_score") is not None
            or (isinstance(current_lenses, dict) and has_captured_value(current_lenses))
            or any(has_captured_value(la.get(key)) for key in flat_current)
        )
        status = str(la.get("status") or "").strip().lower()
        if status in ("n/a", "na", "not applicable"):
            na_cap_ids.add(spec.id)
        elif has_current_evidence:
            explicit_cap_ids.add(spec.id)

    # Check per-capability maturity-matrix rows.
    for row in (data.get("maturity_matrix") or []):
        if not isinstance(row, dict):
            continue
        cid = str(row.get("capability_id") or row.get("id") or "").strip()
        cname = str(row.get("capability") or row.get("name") or "").strip().lower()
        spec = spec_by_id.get(cid) or spec_by_name.get(cname)
        if spec is None:
            continue
        status = str(row.get("status") or row.get("current_level") or row.get("current_maturity") or "").strip().lower()
        if status in ("n/a", "na", "not applicable"):
            na_cap_ids.add(spec.id)
        elif row.get("score") is not None or has_captured_value(row.get("current_level")) or has_captured_value(row.get("current_maturity")):
            explicit_cap_ids.add(spec.id)

    # Legacy domains can contain evidence for several capabilities. Count only fields
    # specifically associated with each capability, never every non-empty field in its
    # parent domain. Support legacy domain aliases as well.
    _legacy_domain_aliases = {
        "cost_allocation_and_metadata": ("cost_allocation_and_metadata", "cost_allocation_and_visibility"),
        "budgeting_and_forecasting": ("budgeting_and_forecasting", "forecasting_and_budgeting"),
    }
    for spec in FINOPS_CAPABILITIES:
        if _cap_weight(spec) <= 0.0:
            na_cap_ids.add(spec.id)
            continue
        field_map = legacy_evidence_fields.get(spec.id, {})
        values = []
        for domain_key, fields in field_map.items():
            for candidate_key in _legacy_domain_aliases.get(domain_key, (domain_key,)):
                domain = domains_blk.get(candidate_key)
                if isinstance(domain, dict):
                    for field in fields:
                        if field in domain:
                            values.append(domain.get(field))
        if any(has_captured_value(value) for value in values):
            explicit_cap_ids.add(spec.id)
        elif any(
            isinstance(value, str) and value.strip().lower() in ("n/a", "na", "not applicable")
            for value in values
        ):
            na_cap_ids.add(spec.id)

    assessed_applicable = [s for s in FINOPS_CAPABILITIES if s.id in explicit_cap_ids and s.id not in na_cap_ids]
    applicable = [s for s in FINOPS_CAPABILITIES if s.id not in na_cap_ids]
    app_weight = sum(_cap_weight(s) for s in applicable)
    ass_weight = sum(_cap_weight(s) for s in assessed_applicable)

    if app_weight > 0:
        w_cov_pct = round(min(100.0, (ass_weight / app_weight) * 100.0), 1)
    else:
        w_cov_pct = round((len(assessed_applicable) / len(applicable)) * 100.0, 1) if applicable else 0.0

    return {
        "assessed_count": len(assessed_applicable),
        "applicable_count": len(applicable),
        "na_count": len(na_cap_ids),
        "total_capabilities": len(FINOPS_CAPABILITIES),
        "weighted_coverage_pct": w_cov_pct,
        "summary_label": (
            f"Assessment Coverage: {w_cov_pct:.0f}% of applicable weighted capabilities "
            f"({len(assessed_applicable)}/{len(applicable)} applicable; {len(na_cap_ids)} N/A)"
        ),
    }


def reconcile_finops_financials(data: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministically checks financial baseline consistency across annual vs. monthly
    spend, allocated % vs. unallocated overhead, and Executive vs. Backlog vs. Simulation
    savings scenarios. Flags discrepancies instead of silently inventing reconciliations."""
    from .spreadsheet import parse_savings_pct_range, parse_spend_to_usd

    issues: List[Dict[str, Any]] = []
    if not isinstance(data, dict):
        return {"reconciled": True, "issues": [], "metrics": {}}

    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    domains = data.get("domains") if isinstance(data.get("domains"), dict) else {}

    typed_annual = es.get("annual_cloud_spend_usd")
    annual_from_str = parse_spend_to_usd(es.get("annual_cloud_spend_estimate") or es.get("annual_cloud_spend"))
    annual_usd = (
        float(typed_annual)
        if isinstance(typed_annual, (int, float)) and not isinstance(typed_annual, bool) and typed_annual > 0
        else annual_from_str
    )

    if typed_annual and annual_from_str and abs(float(typed_annual) - annual_from_str) / max(annual_from_str, 1.0) > 0.02:
        issues.append({
            "code": "FIN-SPEND-TYPED-MISMATCH",
            "severity": "Error",
            "message": (
                f"annual_cloud_spend_usd (${float(typed_annual):,.0f}) diverges from "
                f"annual_cloud_spend_estimate (${annual_from_str:,.0f})."
            ),
        })

    monthly_usd = parse_spend_to_usd(es.get("monthly_cloud_spend"))
    if annual_usd and monthly_usd:
        implied_annual = monthly_usd * 12.0
        diff_ratio = abs(implied_annual - annual_usd) / max(annual_usd, 1.0)
        if diff_ratio > 0.05:
            issues.append({
                "code": "FIN-MONTHLY-ANNUAL-MISMATCH",
                "severity": "Error",
                "message": (
                    f"Monthly spend (${monthly_usd:,.0f}/mo -> ${implied_annual:,.0f}/yr) "
                    f"does not reconcile with annual spend (${annual_usd:,.0f}/yr; {diff_ratio * 100:.1f}% variance)."
                ),
            })

    # Check allocated % implied unallocated spend vs stated unallocated_spend_treatment dollar amount
    alloc_dom = domains.get("cost_allocation_and_metadata") or domains.get("cost_allocation_and_visibility") or {}
    alloc_pct_str = str(alloc_dom.get("allocation_percentage") or "")
    m_alloc = re.search(r"(\d+(?:\.\d+)?)\s*%", alloc_pct_str)
    unalloc_implied_usd: Optional[float] = None
    if annual_usd and m_alloc:
        alloc_pct = float(m_alloc.group(1))
        if 0.0 <= alloc_pct <= 100.0:
            unalloc_implied_usd = round(annual_usd * ((100.0 - alloc_pct) / 100.0), 2)
            unalloc_txt = str(alloc_dom.get("unallocated_spend_treatment") or "")
            m_amt = re.search(r"\$\s*([\d,.]+)\s*([kKmM])?\s*/\s*(mo|month|yr|year)\b", unalloc_txt, re.IGNORECASE)
            if m_amt and unalloc_implied_usd > 0:
                raw_n = float(m_amt.group(1).replace(",", ""))
                mult = 1_000.0 if (m_amt.group(2) or "").lower() == "k" else (1_000_000.0 if (m_amt.group(2) or "").lower() == "m" else 1.0)
                period_mult = 12.0 if m_amt.group(3).lower().startswith("mo") else 1.0
                stated_annual = raw_n * mult * period_mult
                if abs(stated_annual - unalloc_implied_usd) / unalloc_implied_usd > 0.25 and "subset" not in unalloc_txt.lower() and "platform" not in unalloc_txt.lower():
                    issues.append({
                        "code": "FIN-UNALLOCATED-SCOPE-GAP",
                        "severity": "Warning",
                        "message": (
                            f"Allocation % implies ${unalloc_implied_usd:,.0f}/yr unallocated spend, while "
                            f"unallocated_spend_treatment cites ${stated_annual:,.0f}/yr — clarify whether the "
                            f"smaller figure is a subset (e.g. shared platform overhead) vs. total unallocated spend."
                        ),
                    })

    # Reconcile quantified direct-savings recommendations against executive summary range
    direct_rec_savings_usd = 0.0
    recs = data.get("actionable_recommendations") if isinstance(data.get("actionable_recommendations"), list) else []
    for r in recs:
        if not isinstance(r, dict):
            continue
        btype = classify_recommendation_benefit_type(r)
        if btype != "Direct Spend Reduction":
            continue
        est = r.get("estimated_annual_savings_usd")
        if isinstance(est, (int, float)) and not isinstance(est, bool) and est > 0:
            direct_rec_savings_usd += float(est)
        else:
            parsed = parse_spend_to_usd(r.get("financial_impact"))
            if parsed:
                direct_rec_savings_usd += parsed

    if annual_usd and direct_rec_savings_usd > annual_usd:
        issues.append({
            "code": "FIN-SAVINGS-EXCEEDS-SPEND",
            "severity": "Error",
            "message": f"Sum of direct recommendation savings (${direct_rec_savings_usd:,.0f}/yr) exceeds annual spend (${annual_usd:,.0f}/yr).",
        })

    pct_min, pct_max = parse_savings_pct_range(es.get("estimated_savings_percentage"))
    usd_min = es.get("estimated_savings_usd_min")
    usd_max = es.get("estimated_savings_usd_max")
    if annual_usd and pct_min is not None and isinstance(usd_min, (int, float)) and not isinstance(usd_min, bool) and usd_min > 0:
        expected_min = annual_usd * (pct_min / 100.0)
        if abs(expected_min - float(usd_min)) / max(expected_min, 1.0) > 0.08:
            issues.append({
                "code": "FIN-SAVINGS-PCT-USD-MISMATCH",
                "severity": "Warning",
                "message": (
                    f"estimated_savings_usd_min (${float(usd_min):,.0f}) does not match "
                    f"{pct_min:g}% of annual spend (${expected_min:,.0f})."
                ),
            })
    if annual_usd and pct_max is not None and isinstance(usd_max, (int, float)) and not isinstance(usd_max, bool) and usd_max > 0:
        expected_max = annual_usd * (pct_max / 100.0)
        if abs(expected_max - float(usd_max)) / max(expected_max, 1.0) > 0.08:
            issues.append({
                "code": "FIN-SAVINGS-PCT-USD-MAX-MISMATCH",
                "severity": "Warning",
                "message": (
                    f"estimated_savings_usd_max (${float(usd_max):,.0f}) does not match "
                    f"{pct_max:g}% of annual spend (${expected_max:,.0f})."
                ),
            })
    if (
        isinstance(usd_min, (int, float)) and not isinstance(usd_min, bool)
        and isinstance(usd_max, (int, float)) and not isinstance(usd_max, bool)
        and float(usd_min) > float(usd_max)
    ):
        issues.append({
            "code": "FIN-SAVINGS-RANGE-INVERTED",
            "severity": "Error",
            "message": f"estimated_savings_usd_min (${float(usd_min):,.0f}) exceeds estimated_savings_usd_max (${float(usd_max):,.0f}).",
        })

    return {
        "reconciled": not any(i["severity"] == "Error" for i in issues),
        "issues": issues,
        "metrics": {
            "annual_spend_usd": annual_usd,
            "monthly_spend_usd": monthly_usd,
            "implied_unallocated_usd": unalloc_implied_usd,
            "direct_recommendation_savings_usd": round(direct_rec_savings_usd, 2),
            "exec_savings_pct_range": (pct_min, pct_max),
            "exec_savings_usd_range": (usd_min, usd_max),
            "cost_basis": es.get("cost_basis") or "Not explicitly specified (confirm Billed vs. Amortized / EffectiveCost)",
        },
    }


def detect_overlapping_savings(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Detects overlapping optimization mechanisms across direct-savings recommendations
    (e.g., compute rightsizing + RI/SP/CUD commitments + Spot/non-prod scheduling acting
    on the same compute baseline) so gross additive totals are flagged."""
    recs = data.get("actionable_recommendations") if isinstance(data.get("actionable_recommendations"), list) else []
    buckets: Dict[str, List[str]] = {
        "compute_rightsizing": [],
        "compute_commitments": [],
        "compute_spot_or_scheduling": [],
        "storage_lifecycle": [],
        "network_egress": [],
    }
    overlaps: List[Dict[str, Any]] = []

    for r in recs:
        if not isinstance(r, dict):
            continue
        if classify_recommendation_benefit_type(r) != "Direct Spend Reduction":
            continue
        rid = str(r.get("id") or r.get("title") or "REC")
        txt = f"{r.get('title', '')} {r.get('description', '')} {r.get('financial_impact', '')}".lower()
        if any(k in txt for k in ("rightsiz", "vpa", "karpenter", "autoscal", "graviton")):
            buckets["compute_rightsizing"].append(rid)
        if any(k in txt for k in ("savings plan", "reserved instance", "commitment", "cud", "ri ")):
            buckets["compute_commitments"].append(rid)
        if any(k in txt for k in ("spot", "preemptible", "non-prod", "scheduling", "shutdown")):
            buckets["compute_spot_or_scheduling"].append(rid)
        if any(k in txt for k in ("storage", "gp3", "s3", "tiering", "snapshot", "unattached")):
            buckets["storage_lifecycle"].append(rid)
        if any(k in txt for k in ("nat gateway", "egress", "cross-az", "data transfer")):
            buckets["network_egress"].append(rid)

    compute_groups = [
        (name, ids)
        for name, ids in (
            ("Compute Rightsizing", buckets["compute_rightsizing"]),
            ("Commitments (RI/SP/CUD)", buckets["compute_commitments"]),
            ("Spot / Non-Prod Scheduling", buckets["compute_spot_or_scheduling"]),
        )
        if ids
    ]
    if len(compute_groups) >= 2:
        involved = sorted({rid for _, ids in compute_groups for rid in ids})
        overlaps.append({
            "pool": "Compute Expenditure Baseline",
            "mechanisms": [name for name, _ in compute_groups],
            "recommendation_ids": involved,
            "warning": (
                "Multiple direct-savings levers target the same compute spend pool "
                f"({', '.join(involved)}). Apply sequential netting (rightsize/schedule first, then size commitments) "
                "and check for existing commitment stranding rather than adding gross estimates."
            ),
        })
    return overlaps


def _flat_text(value: Any) -> str:
    """All the text inside a string, list or dict, joined with spaces."""
    if isinstance(value, dict):
        return " ".join(_flat_text(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return " ".join(_flat_text(v) for v in value)
    return "" if value is None else str(value)


_START_ANOMALY_DETECTION_RE = re.compile(
    r"\b(?:activate|enable|implement|deploy|introduce|switch on|turn on|set up)\s+"
    r"(?:(?:an?|the|real-time|automated|ml|ml-driven|ai|cost|spend|cloud)\s+)*anomaly detection\b"
)


def is_anomaly_detection_active(budgeting_domain: Dict[str, Any]) -> bool:
    """True when the captured answers say automated anomaly detection is running."""
    text = " ".join(
        str((budgeting_domain or {}).get(k) or "")
        for k in ("budget_alerting_mechanisms", "anomaly_detection_status", "anomaly_detection_mechanism")
    ).lower()
    if re.search(r"\b(?:no|not|none|planned|partial|pilot|disabled|manual)\b", text):
        return False
    return "anomaly" in text and bool(re.search(r"real-time|automated|\bml\b|active|enabled", text))


_BUY_COMMITMENT_RE = re.compile(
    r"\b(?:purchase|buy|commit to|expand|increase|extend|launch|acquire|add)\b[^.;]*?"
    r"\b(?:reservations?|reserved instances?|savings plans?|commitments?|cuds?|ris?)\b",
    re.IGNORECASE,
)
_RIGHTSIZE_RE = re.compile(r"right-?siz", re.IGNORECASE)
_PREPARATION_RE = re.compile(
    r"^\s*(?:pilot|plan|model|agree|review|assess|analy[sz]e|identify|define|draft|prepare|baseline)\b", re.IGNORECASE
)
_ROADMAP_PHASE_LABELS = {"phase_1": "Phase 1", "phase_2": "Phase 2", "phase_3": "Phase 3"}


def detect_roadmap_sequence_issues(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Finds a roadmap that buys commitments in an earlier phase than it rightsizes.

    Commitments sized on an oversized estate are stranded once rightsizing shrinks it.
    Preparation steps (pilot, model, review) do not count as either. The roadmap is
    reported, never reordered: only the assessor knows why it was planned that way.
    """
    first: Dict[str, Tuple[int, str, str]] = {}
    for order, (phase, items) in enumerate(get_captured_roadmap_phases(data).items()):
        for item in items:
            text = str(item.get("action") or item.get("title") or "") if isinstance(item, dict) else str(item)
            if _PREPARATION_RE.search(text):
                continue
            if _RIGHTSIZE_RE.search(text) and not _BUY_COMMITMENT_RE.search(text):
                first.setdefault("rightsize", (order, phase, text))
            elif _BUY_COMMITMENT_RE.search(text):
                first.setdefault("commit", (order, phase, text))
    if "commit" not in first or "rightsize" not in first or first["commit"][0] >= first["rightsize"][0]:
        return []
    commit, rightsize = first["commit"], first["rightsize"]
    return [{
        "code": "ROADMAP-COMMIT-BEFORE-RIGHTSIZE",
        "message": (
            f"The roadmap buys commitments in {_ROADMAP_PHASE_LABELS[commit[1]]} (\"{commit[2]}\") but rightsizes in "
            f"{_ROADMAP_PHASE_LABELS[rightsize[1]]}. Rightsize first, then size commitments on the smaller estate, "
            "or capacity may be paid for and not used."
        ),
    }]


def format_savings_usd(value: float) -> str:
    """$1.40M, $2.425M, $850k. A third decimal appears only when two would round, so the
    amounts printed for each recommendation add up to the printed total."""
    if value < 1e6:
        return f"${value / 1e3:,.0f}k"
    text = f"{value / 1e6:,.3f}"
    return f"${text[:-1] if text.endswith('0') else text}M"


def compute_savings_position(data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Splits the executive savings range into the part that recommendations quantify and
    the part nobody has scoped yet. ``None`` when no range and spend were captured."""
    from .spreadsheet import parse_savings_pct_range

    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    metrics = reconcile_finops_financials(data)["metrics"]

    def number(value: Any) -> Optional[float]:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0
        return float(value) if ok else None

    low, high = number(es.get("estimated_savings_usd_min")), number(es.get("estimated_savings_usd_max"))
    if low is None and high is None:
        spend = number(metrics.get("annual_spend_usd"))
        pct_low, pct_high = number(es.get("estimated_savings_pct_min")), number(es.get("estimated_savings_pct_max"))
        if pct_low is None and pct_high is None:
            pct_low, pct_high = parse_savings_pct_range(
                es.get("estimated_savings_percentage") or es.get("identified_savings_potential")
            )
        if spend is None or (not pct_low and not pct_high):
            return None
        low, high = (spend * p / 100.0 if p else None for p in (pct_low, pct_high))
    low, high = low or high, high or low
    low, high = min(low, high), max(low, high)
    overlapping = sorted({rid for o in detect_overlapping_savings(data) for rid in o["recommendation_ids"]})
    quantified = float(metrics.get("direct_recommendation_savings_usd") or 0.0)
    return {
        "range_low_usd": low,
        "range_high_usd": high,
        # Gross: the sum of the recommendations. No net figure is derived, because how much
        # two levers overlap on the same spend is not something the captured data says.
        "quantified_usd": quantified,
        "overlapping_recommendation_ids": overlapping,
        "unscoped_low_usd": max(0.0, low - quantified),
        "unscoped_high_usd": max(0.0, high - quantified),
    }


_ORG_WIDE_RE = re.compile(
    r"\b(?:100\s*%|all|every|(?:the\s+)?remaining|organi[sz]ation-wide|enterprise-wide|company-wide)(?![\w-])", re.IGNORECASE
)


def detect_overambitious_timing(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Roadmap items in the first 90 days that complete an organization-wide rollout."""
    out: List[Dict[str, Any]] = []
    for phase, items in get_captured_roadmap_phases(data).items():
        if phase == "phase_3":
            continue
        for item in items:
            text = str(item.get("action") or item.get("title") or "") if isinstance(item, dict) else str(item)
            if _ORG_WIDE_RE.search(text) and not _PREPARATION_RE.search(text):
                out.append({
                    "phase": phase,
                    "message": (
                        f"{_ROADMAP_PHASE_LABELS[phase]} completes an organization-wide rollout (\"{text}\"). Finish a pilot "
                        "first, and date the full deployment from the delivery capacity it shows."
                    ),
                })
    return out


def detect_ungated_commitments(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Recommendations to buy commitments that do not first check the rightsized baseline
    and the commitments already held."""
    out: List[Dict[str, Any]] = []
    for rec in data.get("actionable_recommendations") or []:
        if not isinstance(rec, dict):
            continue
        plan = _flat_text(rec.get("action_plan"))
        if not (_BUY_COMMITMENT_RE.search(str(rec.get("title") or "")) or _BUY_COMMITMENT_RE.search(plan)):
            continue
        missing = [
            label for label, pattern in (
                ("the usage baseline after rightsizing", r"baseline|post-rightsiz|after[^.;]*rightsiz"),
                ("existing commitment exposure", r"exposure|existing (?:\w+ ){0,3}(?:commitments?|reservations?|savings plans?)"),
            ) if not re.search(pattern, plan, re.IGNORECASE)
        ]
        if missing:
            rid = rec.get("id") or rec.get("recommendation_id") or rec.get("title")
            out.append({"recommendation_id": rid, "message": f"{rid} buys commitments without first validating {' or '.join(missing)}."})
    return out


_UNSUPPORTED_CLAIM_RE = re.compile(
    r"\d\s*%|\$\s*\d|\b(?:eliminat\w+|guarantee\w*|zero|never|always)\b", re.IGNORECASE
)


def detect_unsupported_benefit_claims(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Capability benefits that state a figure or an absolute ("eliminates", "zero")
    without a ``basis`` saying where it comes from."""
    out: List[Dict[str, Any]] = []
    for cap in data.get("capabilities") or []:
        for item in (cap.get("benefits") or []) if isinstance(cap, dict) else []:
            if isinstance(item, dict) and has_captured_value(item.get("basis")):
                continue
            text = f"{item.get('title') or ''}: {item.get('detail') or item.get('description') or ''}" if isinstance(item, dict) else str(item)
            if _UNSUPPORTED_CLAIM_RE.search(text):
                name = cap.get("capability") or cap.get("name") or cap.get("id")
                out.append({
                    "capability": name,
                    "claim": text.strip(": "),
                    "message": f"{name}: \"{text.strip(': ')}\" gives no source. Describe the benefit without the figure or absolute, or add a basis if the client's own material states it.",
                })
    return out


def build_finops_traceability(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One row per finding-recommendation pair, with its roadmap phase, owner and measure.

    Links come from captured references only: a recommendation's ``finding_id``, else a
    capability that has exactly one finding; a roadmap item's ``recommendation_id``, else
    the ID written in its text. Anything not captured is an empty string, so the report
    can show the gap instead of inventing an owner or a target.
    """
    def rows(key: str) -> List[Dict[str, Any]]:
        return [x for x in (data.get(key) or []) if isinstance(x, dict) and has_captured_value(x)]

    def ref(item: Dict[str, Any], *keys: str) -> str:
        return next((str(item[k]).strip() for k in keys if has_captured_value(item.get(k))), "")

    def refs(value: Any) -> List[str]:
        values = value if isinstance(value, list) else re.split(r"[,;\s]+", str(value or ""))
        return [str(v).strip() for v in values if str(v or "").strip()]

    findings, recs = rows("observations_and_findings"), rows("actionable_recommendations")
    by_id = {str(f[k]).strip(): f for k in ("id", "finding_id") for f in findings if has_captured_value(f.get(k))}
    by_cap: Dict[str, List[Dict[str, Any]]] = {}
    for f in findings:
        if ref(f, "capability_id"):
            by_cap.setdefault(ref(f, "capability_id"), []).append(f)

    out: List[Dict[str, Any]] = []
    linked: set = set()
    for rec in recs:
        rec_id = ref(rec, "id", "recommendation_id")
        phases, owners, measures = [], [], []
        for phase, items in get_captured_roadmap_phases(data).items():
            for item in items:
                if isinstance(item, dict):
                    hit = rec_id and rec_id in refs(item.get("recommendation_id") or item.get("recommendation_ids"))
                else:
                    hit = rec_id and re.search(rf"\b{re.escape(rec_id)}\b", str(item))
                if hit:
                    phases.append(_ROADMAP_PHASE_LABELS[phase])
                    if isinstance(item, dict):
                        owners.append(ref(item, "owner"))
                        measures.append(ref(item, "success_measure"))
        matches = [by_id[i] for i in refs(rec.get("finding_id")) if i in by_id]
        if not matches and len(by_cap.get(ref(rec, "capability_id"), [])) == 1:
            matches = by_cap[ref(rec, "capability_id")]
        linked.update(id(f) for f in matches)
        out.append({
            "finding_id": ", ".join(ref(f, "id", "finding_id") for f in matches),
            "recommendation_id": rec_id,
            "title": ref(rec, "title"),
            "phase": ", ".join(dict.fromkeys(phases)),
            "owner": ref(rec, "owner") or ", ".join(dict.fromkeys(o for o in owners if o)),
            "success_measure": ref(rec, "success_measure") or "; ".join(dict.fromkeys(m for m in measures if m)),
        })
    out.extend(
        {"finding_id": ref(f, "id", "finding_id"), "recommendation_id": "", "title": ref(f, "title", "description"),
         "phase": "", "owner": "", "success_measure": ""}
        for f in findings if id(f) not in linked
    )
    return out


def detect_traceability_gaps(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Traceability rows with a link missing, and which links those are."""
    labels = (
        ("finding_id", "finding"), ("recommendation_id", "recommendation"), ("phase", "roadmap activity"),
        ("owner", "owner"), ("success_measure", "success measure"),
    )
    out = []
    for row in build_finops_traceability(data):
        missing = [label for key, label in labels if not row[key]]
        if row["recommendation_id"]:
            name = row["recommendation_id"]
        else:
            name, missing = row["finding_id"] or row["title"], ["recommendation"]
        if missing:
            out.append({"id": name, "missing": missing, "message": f"{name} has no {', '.join(missing)}."})
    return out


def detect_finops_narrative_contradictions(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Deterministic detector for contradictions between captured operational controls /
    KPIs and findings or recommendations."""
    if not isinstance(data, dict):
        return []
    contradictions: List[Dict[str, Any]] = []
    domains = data.get("domains") if isinstance(data.get("domains"), dict) else {}
    recs = data.get("actionable_recommendations") if isinstance(data.get("actionable_recommendations"), list) else []
    findings = data.get("observations_and_findings") if isinstance(data.get("observations_and_findings"), list) else []

    rec_blob: List[Tuple[str, str]] = []
    for i, r in enumerate(recs):
        if not isinstance(r, dict):
            continue
        ap = r.get("action_plan")
        ap_txt = ap if isinstance(ap, str) else (" ".join(str(x) for x in ap) if isinstance(ap, list) else "")
        rec_blob.append(
            (str(r.get("id") or f"REC-{i+1}"), f"{r.get('title', '')} {r.get('description', '')} {ap_txt}".lower())
        )
    # Capability action items are recommendations too.
    for c in data.get("capabilities") or []:
        if isinstance(c, dict) and (c.get("recommendation") or c.get("action_items")):
            name = c.get("capability") or c.get("name") or c.get("id") or "A capability"
            rec_blob.append((str(name), f"{c.get('recommendation') or ''} {_flat_text(c.get('action_items'))}".lower()))

    # 1. Automated carbon reporting active vs. recommending implementing carbon reporting from scratch
    sust = domains.get("sustainability") or {}
    if "automated carbon reporting" in str(sust.get("emissions_tracking_status") or "").lower():
        for rid, txt in rec_blob:
            if any(p in txt for p in ("implement automated carbon reporting", "ingest cloud carbon telemetry", "enable carbon reporting")):
                contradictions.append({
                    "code": "CONTRADICTION-CARBON",
                    "recommendation_id": rid,
                    "message": f"{rid} recommends implementing carbon reporting/telemetry even though emissions_tracking_status is already Automated.",
                })

    # 2. Zero unattached disks vs. recommending purging unattached disks
    work = domains.get("workload_optimization") or {}
    if _is_zero_disk_count(work.get("unattached_disks_count")):
        for rid, txt in rec_blob:
            if "unattached" in txt and ("purge" in txt or "delete" in txt or "clean" in txt):
                contradictions.append({
                    "code": "CONTRADICTION-UNATTACHED-DISKS",
                    "recommendation_id": rid,
                    "message": f"{rid} recommends purging unattached disks even though unattached_disks_count is already 0.",
                })

    # 3. Kubecost/OpenCost claimed active in domains vs. findings/recs claiming it is missing
    alloc = domains.get("cost_allocation_and_metadata") or domains.get("cost_allocation_and_visibility") or {}
    if "kubecost" in str(alloc.get("shared_cost_allocation_model") or "").lower() or "opencost" in str(alloc.get("shared_cost_allocation_model") or "").lower():
        for f in findings:
            if not isinstance(f, dict):
                continue
            ftxt = f"{f.get('title', '')} {f.get('description', '')}".lower()
            if "lack automated proportional allocation" in ftxt or "no kubecost" in ftxt:
                contradictions.append({
                    "code": "CONTRADICTION-KUBECOST",
                    "finding_id": str(f.get("id") or "FIND"),
                    "message": (
                        "domains.cost_allocation_and_metadata.shared_cost_allocation_model reports Kubecost/OpenCost "
                        "proportional allocation, but a finding claims clusters lack automated proportional allocation — "
                        "clarify partial rollout coverage (e.g. non-prod/remaining clusters)."
                    ),
                })

    # 3b. Anomaly detection already running vs. recommending it be switched on
    budget = domains.get("budgeting_and_forecasting") or {}
    if is_anomaly_detection_active(budget):
        for rid, txt in rec_blob:
            if _START_ANOMALY_DETECTION_RE.search(txt):
                contradictions.append({
                    "code": "CONTRADICTION-ANOMALY-DETECTION",
                    "recommendation_id": rid,
                    "message": f"{rid} recommends switching on anomaly detection even though it is recorded as already active. Scope it to the remaining gap.",
                })

    # 4. Production tagging enforcement active vs. generic "implement tagging enforcement" without scope qualifier
    if "deny" in str(alloc.get("enforcement_mechanism") or "").lower():
        for rid, txt in rec_blob:
            if "implement tagging enforcement" in txt and not any(q in txt for q in ("non-prod", "non-production", "dev", "staging", "extend", "remaining")):
                contradictions.append({
                    "code": "CONTRADICTION-TAG-ENFORCEMENT",
                    "recommendation_id": rid,
                    "message": f"{rid} recommends generic tagging enforcement despite active preventative deny policies — scope specifically to remaining non-prod/uncovered environments.",
                })

    # 5. Claimed Run maturity paired with Crawl-level KPIs (suggest_finops_maturity_rating delta)
    rating_check = suggest_finops_maturity_rating(json_content=data)
    for dr in (rating_check.get("domain_ratings") or []):
        delta = dr.get("delta")
        if isinstance(delta, (int, float)) and delta >= 1.25:
            contradictions.append({
                "code": "CONTRADICTION-MATURITY-KPI",
                "area": dr.get("area_label"),
                "message": (
                    f"{dr.get('area_label')} self-rated as {dr.get('subjective_rating')} ({dr.get('subjective_score')}) "
                    f"conflicts with objective metric evidence ({dr.get('suggested_rating')}, {dr.get('suggested_score')})."
                ),
            })

    return contradictions


_PUBLIC_SECTOR_RE = re.compile(
    r"\b(public[- ]sector|government|govt|federal|ministry|municipal(?:ity)?|city council|county|"
    r"defen[cs]e|military|state agency|local authority|nhs)\b",
    re.IGNORECASE,
)


def has_public_sector_scope(data: Dict[str, Any]) -> bool:
    """True when the assessment is for a government or other public-sector client:
    either ``document_metadata.public_sector_scope`` says so, or, when that is not
    set, the captured industry sector names one."""
    meta = data.get("document_metadata") if isinstance(data, dict) else None
    if not isinstance(meta, dict):
        return False
    flag = meta.get("public_sector_scope")
    if isinstance(flag, bool):
        return flag
    return bool(_PUBLIC_SECTOR_RE.search(str(meta.get("industry_sector") or "")))


def with_standard_item_fields(data: Dict[str, Any]) -> Dict[str, Any]:
    """Copy of ``data`` whose findings and recommendations use the schema's field names.

    CONFIRMED AS A REAL PRODUCTION BUG: update runs save findings as ``finding`` /
    ``observation`` / ``impact`` / ``category`` and recommendations as
    ``recommendation``. The report and deck read only ``title`` / ``description`` /
    ``business_impact`` / ``domain``, so those rows printed as an ID and blank cells.
    Only moves captured text; nothing is filled in that was not captured.
    """
    def text(item: Dict[str, Any], *keys: str) -> str:
        return next((str(item[k]).strip() for k in keys if isinstance(item.get(k), str) and item[k].strip()), "")

    def filled(item: Dict[str, Any], values: Dict[str, str]) -> Dict[str, Any]:
        return {**item, **{k: v for k, v in values.items() if v and not text(item, k)}}

    def finding(item: Any) -> Any:
        if not isinstance(item, dict):
            return item
        topic, detail = text(item, "capability", "category"), text(item, "observation")
        statement = text(item, "finding")
        title = text(item, "title") or (statement if detail else topic or statement)
        description = detail or statement
        return filled(item, {
            "title": title,
            "description": description if description != title else "",
            "business_impact": text(item, "impact"),
            "domain": topic,
        })

    def recommendation(item: Any) -> Any:
        if not isinstance(item, dict):
            return item
        return filled(item, {
            "title": text(item, "recommendation", "description"),
            "domain": text(item, "capability", "category"),
        })

    out = dict(data)
    for key, convert in (("observations_and_findings", finding), ("actionable_recommendations", recommendation)):
        if isinstance(data.get(key), list):
            out[key] = [convert(item) for item in data[key]]
    return out


_MONEY_RANGE_RE = re.compile(
    r"\$\s*(\d+(?:\.\d+)?)\s*([kKmM])?\s*(?:-|–|to)\s*\$?\s*(\d+(?:\.\d+)?)\s*([kKmM])\b"
)


def _money_ranges(text: Any) -> List[tuple]:
    """Every "$150k-$200k" style range in ``text`` as (low, high) in USD."""
    scale = {"k": 1e3, "m": 1e6}
    return [
        (float(lo) * scale[(lo_unit or hi_unit).lower()], float(hi) * scale[hi_unit.lower()])
        for lo, lo_unit, hi, hi_unit in _MONEY_RANGE_RE.findall(str(text or ""))
    ]


def detect_savings_range_mismatches(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Finds a capability narrative quoting a different savings range from the one
    recommendation that covers the same capability (e.g. $150k-$220k against
    $150k-$200k). Capabilities with several recommendations are skipped: their
    ranges may legitimately differ."""
    recs_by_cap: Dict[str, List[Dict[str, Any]]] = {}
    for rec in data.get("actionable_recommendations") or []:
        if isinstance(rec, dict) and rec.get("capability_id"):
            recs_by_cap.setdefault(str(rec["capability_id"]), []).append(rec)
    out: List[Dict[str, Any]] = []
    for cap in data.get("capabilities") or []:
        if not isinstance(cap, dict):
            continue
        recs = recs_by_cap.get(str(cap.get("id") or ""), [])
        rec_ranges = _money_ranges(recs[0].get("financial_impact")) if len(recs) == 1 else []
        if len(rec_ranges) != 1:
            continue
        cap_ranges = _money_ranges([cap.get("benefits"), cap.get("recommendation")])
        if cap_ranges and rec_ranges[0] not in cap_ranges:
            lo, hi = cap_ranges[0]
            name, rec_id = cap.get("capability") or cap.get("id"), recs[0].get("id") or "its recommendation"
            out.append({
                "capability_id": cap.get("id"),
                "recommendation_id": recs[0].get("id"),
                "message": (
                    f"{name} quotes savings of ${lo:,.0f}-${hi:,.0f}, but {rec_id} says "
                    f"${rec_ranges[0][0]:,.0f}-${rec_ranges[0][1]:,.0f}. Use one range."
                ),
            })
    return out


def _split_traceability_gaps(data: Dict[str, Any], gaps: List[Dict[str, Any]]) -> tuple:
    """Traceability gaps as (links the author can add, with the IDs to use; gaps only the client can fill)."""
    def ids(key: str, *names: str) -> List[str]:
        rows = [r for r in data.get(key) or [] if isinstance(r, dict)]
        return [str(next(r[n] for n in names if r.get(n))) for r in rows if any(r.get(n) for n in names)]

    finding_ids = ids("observations_and_findings", "id", "finding_id")
    unlinked = [g["id"] for g in gaps if "finding" in g["missing"]]
    has_roadmap = any(get_captured_roadmap_phases(data).values())
    fixes: List[str] = []
    open_gaps: List[str] = []
    for gap in gaps:
        name, missing = gap["id"], gap["missing"]
        if "finding" in missing and finding_ids:
            fixes.append(f"{name} has no finding. Set its finding_id to the finding it answers: {', '.join(finding_ids)}.")
        if "roadmap activity" in missing and has_roadmap:
            fixes.append(f"{name} is not in the roadmap. Add recommendation_id \"{name}\" to the roadmap item that delivers it.")
        if "recommendation" in missing:
            text = f"{name} has no recommendation."
            if unlinked:
                fixes.append(f"{text} If one of {', '.join(unlinked)} answers it, set that recommendation's finding_id to \"{name}\".")
            else:
                open_gaps.append(text)
        unsupplied = [m for m in missing if m in ("owner", "success measure")]
        if unsupplied:
            open_gaps.append(f"{name} has no {' or '.join(unsupplied)}.")
    return fixes, open_gaps


def validate_finops_consistency(data: Dict[str, Any]) -> Dict[str, Any]:
    """Unified deterministic pre-generation consistency & quality gate for FinOps
    assessments (analogous to ITSM Maturity's consistency gate)."""
    confidence = compute_finops_assessment_confidence(data)
    coverage = compute_finops_coverage(data)
    financials = reconcile_finops_financials(data)
    overlaps = detect_overlapping_savings(data)
    contradictions = detect_finops_narrative_contradictions(data)

    errors = [i["message"] for i in financials.get("issues", []) if i.get("severity") == "Error"]
    warnings: List[str] = [i["message"] for i in financials.get("issues", []) if i.get("severity") != "Error"]
    warnings.extend(o["warning"] for o in overlaps)
    warnings.extend(c["message"] for c in contradictions)
    range_mismatches = detect_savings_range_mismatches(data)
    warnings.extend(m["message"] for m in range_mismatches)
    sequence_issues = detect_roadmap_sequence_issues(data)
    warnings.extend(i["message"] for i in sequence_issues)

    # Points for the author to settle. Kept apart from ``warnings``, which the report prints:
    # the report already shows these where they arise (savings table, traceability table).
    savings = compute_savings_position(data)
    unsupported = detect_unsupported_benefit_claims(data)
    gaps = detect_traceability_gaps(data)
    # A new assessment could never pass its review: some of these asked for an owner, a success measure or a
    # savings figure that the client had not given, which the author may not invent. Those are client_gaps.
    quality_checks: List[str] = []
    client_gaps: List[str] = []
    if savings and savings["unscoped_low_usd"] > 0:
        client_gaps.append(
            f"Recommendations quantify ${savings['quantified_usd']:,.0f}/yr of a ${savings['range_low_usd']:,.0f}-"
            f"${savings['range_high_usd']:,.0f}/yr range. The report shows the rest as unvalidated."
        )
    quality_checks.extend(u["message"] for u in unsupported)
    fixes, open_gaps = _split_traceability_gaps(data, gaps)
    quality_checks.extend(fixes)
    client_gaps.extend(open_gaps)
    timing = detect_overambitious_timing(data)
    ungated = detect_ungated_commitments(data)
    quality_checks.extend(i["message"] for i in timing + ungated)

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "confidence": confidence,
        "coverage": coverage,
        "financial_reconciliation": financials,
        "overlapping_savings": overlaps,
        "narrative_contradictions": contradictions,
        "savings_range_mismatches": range_mismatches,
        "roadmap_sequence_issues": sequence_issues,
        "savings_position": savings,
        "unsupported_benefit_claims": unsupported,
        "traceability_gaps": gaps,
        "overambitious_timing": timing,
        "ungated_commitments": ungated,
        "quality_checks": quality_checks,
        "client_gaps": client_gaps,
        "client_gaps_note": "Only the client can fill client_gaps, and the report already shows them. They are never a reason for a revision.",
    }
