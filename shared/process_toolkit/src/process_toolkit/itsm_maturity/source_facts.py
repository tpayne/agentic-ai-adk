"""What ties the ratings of a new ITSM assessment to its intake facts; see `assessment.intake_facts`."""

from __future__ import annotations

from typing import Any, Dict, List, Set

from process_toolkit.assessment.intake_facts import Framework

from .interview import _STEP_KEYWORDS, ITSM_INTERVIEW_STEPS
from .taxonomy import ITSM_PRACTICES, derive_maturity_from_5_dimensions
from .validation import _extract_itsm_signals_from_notes, mirror_operational_kpis, saved_kpi_signals, score_to_maturity_level

_AREA_OF = {name.lower(): p.domain_data_key for p in ITSM_PRACTICES for name in (p.id, p.name, *p.aliases)}
_MORE_KEYWORDS = {"service_desk_and_experience": ("csat", "satisfaction", "request fulfillment", "service request"), "supplier_and_security_ops": ("security incident",)}


def _areas_of(row: Dict[str, Any]) -> Set[str]:
    names = (row.get("id"), row.get("practice"), row.get("name"))
    return {next((_AREA_OF[n] for n in (str(x or "").strip().lower() for x in names) if n in _AREA_OF), "")} - {""}


def _signals(data: Dict[str, Any], text: str, numbers: Set[float]) -> Dict[str, List[Dict[str, Any]]]:
    mirror_operational_kpis(data)
    signals = _extract_itsm_signals_from_notes(text)
    for area, found in saved_kpi_signals(data, stated=lambda v: v in numbers).items():
        signals.setdefault(area, found)
    return signals


def _keywords() -> Dict[str, tuple]:
    words: Dict[str, tuple] = {p.domain_data_key: _MORE_KEYWORDS.get(p.domain_data_key, ()) for p in ITSM_PRACTICES}
    for step in ITSM_INTERVIEW_STEPS:
        if step["area_key"] in words:
            words[step["area_key"]] += tuple(_STEP_KEYWORDS.get(step["step_id"], ()))
    return words


ITSM = Framework(
    "itsm_maturity", "service_management_domains", "practice_assessments", "dimension_assessments", _areas_of, _keywords(), _signals, score_to_maturity_level,
    derive_maturity_from_5_dimensions,
)
