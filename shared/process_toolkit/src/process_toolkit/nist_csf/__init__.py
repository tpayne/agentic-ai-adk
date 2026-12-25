"""NIST Cybersecurity Framework (CSF) 2.0 Maturity Assessment toolkit.

Framework & Attribution Notice:
    Independent, MIT-licensed open-source utility aligned with NIST CSF 2.0
    (NIST CSWP 29, Feb 2024 — 6 Functions, 22 Categories, Tiers 1–4). Not
    affiliated with, endorsed by, sponsored by, or certified by NIST or the
    U.S. Department of Commerce.
"""

from importlib import import_module
from typing import Any

_LAZY_EXPORTS = {
    "NIST_CSF_SPEC": (".taxonomy", "NIST_CSF_SPEC"),
    "etl_merge_nist_csf_extractions": (".etl", "etl_merge_nist_csf_extractions"),
    "inspect_nist_csf_directory_assets": (".etl", "inspect_nist_csf_directory_assets"),
    "format_benefit_range": (".simulation", "format_benefit_range"),
    "simulate_nist_csf_impact": (".simulation", "simulate_nist_csf_impact"),
    "export_nist_csf_spreadsheet": (".spreadsheet", "export_nist_csf_spreadsheet"),
    "import_nist_csf_spreadsheet": (".spreadsheet", "import_nist_csf_spreadsheet"),
    "next_nist_csf_assessment_question": (".interview", "next_nist_csf_assessment_question"),
    "record_nist_csf_interview_response": (".interview", "record_nist_csf_interview_response"),
    "update_nist_csf_assessment": (".update", "update_nist_csf_assessment"),
    "NistCsfMissingCriticalDataError": (".validation", "NistCsfMissingCriticalDataError"),
    "NistCsfConsistencyError": (".validation", "NistCsfConsistencyError"),
    "suggest_nist_csf_rating": (".validation", "suggest_nist_csf_rating"),
    "summarize_nist_csf_dimension_bottlenecks": (".validation", "summarize_nist_csf_dimension_bottlenecks"),
    "validate_nist_csf_consistency": (".validation", "validate_nist_csf_consistency"),
    "validate_nist_csf_critical_data": (".validation", "validate_nist_csf_critical_data"),
}

__all__ = sorted(_LAZY_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    spec = _LAZY_EXPORTS.get(name)
    if spec is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = spec
    mod = import_module(mod_name, __name__)
    return getattr(mod, attr_name)
