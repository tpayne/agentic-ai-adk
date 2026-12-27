"""What ties the ratings of a new FinOps assessment to its intake facts; see `assessment.intake_facts`."""

from __future__ import annotations

from typing import Any, Dict, List, Set

from process_toolkit.assessment.intake_facts import Framework

from .interview import _STEP_KEYWORDS, FINOPS_INTERVIEW_STEPS
from .taxonomy import FINOPS_CAPABILITIES, FINOPS_SCORECARD_AREAS, LEGACY_DOMAIN_ROUTING
from .validation import _extract_finops_signals_from_notes, _finops_score_to_rating

_MORE_KEYWORDS = {
    "cost_allocation_and_metadata": ("allocated", "focus", "cur", "billing export", "kubecost"),
    "budgeting_and_forecasting": ("anomalies", "overspend"),
    "rate_optimization": ("reservation", "on demand", "byol", "saas", "licens"),
    "workload_optimization": ("utilization", "waste", "unattached", "kubernetes", "oversized"),
    "unit_economics_and_kpis": ("cogs", "kpi", "unit metric"),
    "organizational_governance_and_culture": ("engineers", "engineering", "center of excellence", "coe", "focp", "stakeholder"),
}


def _capability_areas() -> Dict[str, Set[str]]:
    domains: Dict[str, Set[str]] = {}
    for route in LEGACY_DOMAIN_ROUTING:
        domains.setdefault(route.scorecard_area_id, set()).add(route.domain_key)
    domains["CAP-002"] = {"cost_allocation_and_metadata", "budgeting_and_forecasting"}  # ingestion and anomalies have no domain of their own
    names = {name.lower(): domains.get(area.id, set()) for area in FINOPS_SCORECARD_AREAS for name in area.capability_names}
    for capability in FINOPS_CAPABILITIES:
        for alias in (capability.id, *capability.legacy_aliases):
            names.setdefault(str(alias).lower(), names.get(capability.name.lower(), set()))
    return names


_AREAS_OF = _capability_areas()


def _areas_of(row: Dict[str, Any]) -> Set[str]:
    names = (str(row.get(k) or "").strip().lower() for k in ("capability", "name", "id"))
    return next((_AREAS_OF[n] for n in names if n in _AREAS_OF), set())


def _signals(data: Dict[str, Any], text: str, numbers: Set[float]) -> Dict[str, List[Dict[str, Any]]]:
    return _extract_finops_signals_from_notes(text)


def _keywords() -> Dict[str, tuple]:
    words = {route.domain_key: _MORE_KEYWORDS.get(route.domain_key, ()) for route in LEGACY_DOMAIN_ROUTING}
    for step in FINOPS_INTERVIEW_STEPS:
        if step["area_key"] in words:
            words[step["area_key"]] += tuple(_STEP_KEYWORDS.get(step["step_id"], ()))
    return words


FINOPS = Framework("finops", "domains", "capabilities", "lens_assessments", _areas_of, _keywords(), _signals, _finops_score_to_rating)
