"""Validation and anti-fabrication guardrails for ITSM Maturity Assessments.

Mirrors the strict partial-assessment rules of `finops/validation.py`:
- Never fabricates an organization name, ticket volume, cost baseline, or maturity grade.
- Allows partial assessments (e.g., only Incident & Change captured) as long as
  `document_metadata.organization_name` and at least one assessment section are provided.
- Excludes formatting-only metadata (`currency`) from captured Executive Summary checks.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from .taxonomy import ITSM_DIMENSION_KEYS, ITSM_DIMENSIONS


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
    """Returns True if `val` contains meaningful, non-placeholder captured data.

    A real `False` boolean answer is still captured data (e.g. "has a Major
    Incident review process been documented: false") -- CONFIRMED AS A REAL
    BUG: this used to treat every bool as not-captured, so `_deep_merge_non_empty`
    in etl.py silently dropped legitimately captured true/false answers. Matches
    the sibling FinOps validation.py convention.
    """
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
            "executive_summary, observations_and_findings, actionable_recommendations, or roadmap)"
        )
    if missing:
        raise ItsmMaturityMissingCriticalDataError(missing, artifact_label=artifact_label)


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
