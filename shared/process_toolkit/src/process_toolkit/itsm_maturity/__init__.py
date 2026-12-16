"""Vendor-Neutral Enterprise IT Service Management (ITSM) Maturity Assessment toolkit.

Framework & Trademark Notice:
    Independent, MIT-licensed open-source utility structured around vendor-neutral
    IT Service Management (ITSM) best practices (informed by general service-management
    principles and ISO/IEC 20000-1 concepts). ITIL(R) is a registered trademark of
    PeopleCert / AXELOS Limited; ISO(R) is a registered trademark of ISO. Not affiliated
    with, endorsed by, sponsored by, or certified by PeopleCert, AXELOS Limited, or ISO.
"""

from importlib import import_module
from typing import Any

_LAZY_EXPORTS = {
    "etl_merge_itsm_maturity_extractions": (".etl", "etl_merge_itsm_maturity_extractions"),
    "inspect_itsm_maturity_directory_assets": (".etl", "inspect_itsm_maturity_directory_assets"),
    "format_benefit_range": (".simulation", "format_benefit_range"),
    "simulate_itsm_maturity_impact": (".simulation", "simulate_itsm_maturity_impact"),
    "export_itsm_maturity_spreadsheet": (".spreadsheet", "export_itsm_maturity_spreadsheet"),
    "import_itsm_maturity_spreadsheet": (".spreadsheet", "import_itsm_maturity_spreadsheet"),
    "next_itsm_maturity_assessment_question": (".interview", "next_itsm_maturity_assessment_question"),
    "record_itsm_maturity_interview_response": (".interview", "record_itsm_maturity_interview_response"),
    "update_itsm_maturity_assessment": (".update", "update_itsm_maturity_assessment"),
    "ItsmMaturityMissingCriticalDataError": (".validation", "ItsmMaturityMissingCriticalDataError"),
    "compute_assessment_confidence": (".validation", "compute_assessment_confidence"),
    "correlate_capability_vs_performance": (".validation", "correlate_capability_vs_performance"),
    "evaluate_operational_kpis": (".validation", "evaluate_operational_kpis"),
    "extract_top_risks": (".validation", "extract_top_risks"),
    "resolve_benchmark_metadata": (".validation", "resolve_benchmark_metadata"),
    "suggest_itsm_maturity_rating": (".validation", "suggest_itsm_maturity_rating"),
    "summarize_itsm_dimension_bottlenecks": (".validation", "summarize_itsm_dimension_bottlenecks"),
    "validate_itsm_maturity_consistency": (".validation", "validate_itsm_maturity_consistency"),
    "validate_itsm_maturity_critical_data": (".validation", "validate_itsm_maturity_critical_data"),
}

__all__ = sorted(_LAZY_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    spec = _LAZY_EXPORTS.get(name)
    if spec is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = spec
    mod = import_module(mod_name, __name__)
    return getattr(mod, attr_name)
