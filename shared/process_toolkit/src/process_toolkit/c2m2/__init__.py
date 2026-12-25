"""C2M2 v2.1 Cybersecurity Capability Maturity Model assessment toolkit.

Framework & Attribution Notice:
    Independent, MIT-licensed open-source utility aligned with U.S. DOE C2M2 v2.1
    public-domain concepts (10 Domains, 43 Objectives, MIL0–MIL3). Not affiliated
    with, endorsed by, sponsored by, or certified by the U.S. DOE, CESER, or CMU SEI.
"""

from importlib import import_module
from typing import Any

_LAZY_EXPORTS = {
    "C2M2_SPEC": (".taxonomy", "C2M2_SPEC"),
    "etl_merge_c2m2_extractions": (".etl", "etl_merge_c2m2_extractions"),
    "inspect_c2m2_directory_assets": (".etl", "inspect_c2m2_directory_assets"),
    "format_benefit_range": (".simulation", "format_benefit_range"),
    "simulate_c2m2_impact": (".simulation", "simulate_c2m2_impact"),
    "export_c2m2_spreadsheet": (".spreadsheet", "export_c2m2_spreadsheet"),
    "import_c2m2_spreadsheet": (".spreadsheet", "import_c2m2_spreadsheet"),
    "next_c2m2_assessment_question": (".interview", "next_c2m2_assessment_question"),
    "record_c2m2_interview_response": (".interview", "record_c2m2_interview_response"),
    "update_c2m2_assessment": (".update", "update_c2m2_assessment"),
    "C2M2MissingCriticalDataError": (".validation", "C2M2MissingCriticalDataError"),
    "C2M2ConsistencyError": (".validation", "C2M2ConsistencyError"),
    "suggest_c2m2_rating": (".validation", "suggest_c2m2_rating"),
    "summarize_c2m2_dimension_bottlenecks": (".validation", "summarize_c2m2_dimension_bottlenecks"),
    "validate_c2m2_consistency": (".validation", "validate_c2m2_consistency"),
    "validate_c2m2_critical_data": (".validation", "validate_c2m2_critical_data"),
}

__all__ = sorted(_LAZY_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    spec = _LAZY_EXPORTS.get(name)
    if spec is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = spec
    mod = import_module(mod_name, __name__)
    return getattr(mod, attr_name)
