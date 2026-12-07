"""Critical-data validation and captured-content detection for FinOps generators.

Used uniformly across the FinOps Excel (.xlsx), Word (.docx), PowerPoint (.pptx),
and chart generators so that:
1. Missing critical information stops generation with a clear, explicit error
   listing every required piece of information that must be provided.
2. Partial assessments only generate tabs, sections, slides, tables, KPIs, and
   charts for information actually captured in the JSON payload.
"""

from __future__ import annotations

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
