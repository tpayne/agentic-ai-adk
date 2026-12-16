"""Switchable interface for FinOps data-validation, rating, and consistency helpers.

Pure error types remain local; stateful helpers (which can auto-load the session's
saved ``finops_data.json`` when ``data``/``json_content`` is omitted) dispatch over
MCP when ``PROCESS_TOOLKIT_MODE=mcp`` and run locally otherwise.
"""

from typing import Any, Dict, Optional

from process_toolkit.finops.validation import (
    FinOpsMissingCriticalDataError,
    classify_recommendation_benefit_type,
    compute_finops_assessment_confidence,
    compute_finops_coverage,
    detect_finops_narrative_contradictions,
    detect_overlapping_savings,
    reconcile_finops_financials,
    suggest_finops_maturity_rating as _toolkit_suggest_finops_maturity_rating,
    summarize_finops_lens_bottlenecks as _toolkit_summarize_finops_lens_bottlenecks,
    validate_finops_consistency as _toolkit_validate_finops_consistency,
)
from process_toolkit.schema.finops_json import load_master_finops_json as _load_local_finops_json
from process_interface import config, paths, _transport

__all__ = [
    "FinOpsMissingCriticalDataError",
    "classify_recommendation_benefit_type",
    "compute_finops_assessment_confidence",
    "compute_finops_coverage",
    "detect_finops_narrative_contradictions",
    "detect_overlapping_savings",
    "reconcile_finops_financials",
    "suggest_finops_maturity_rating",
    "summarize_finops_lens_bottlenecks",
    "validate_finops_consistency",
]


def summarize_finops_lens_bottlenecks(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "summarize_finops_lens_bottlenecks",
            {"data": data, "session_id": paths.current_session_id()},
        )
    if not data:
        data = _load_local_finops_json()
    return _toolkit_summarize_finops_lens_bottlenecks(data)


def suggest_finops_maturity_rating(
    json_content: Optional[Dict[str, Any]] = None,
    interview_notes: Optional[str] = None,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "suggest_finops_maturity_rating",
            {
                "data": json_content,
                "interview_notes": interview_notes,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_suggest_finops_maturity_rating(
        json_content=json_content,
        interview_notes=interview_notes,
    )


def validate_finops_consistency(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "validate_finops_consistency",
            {"data": data, "session_id": paths.current_session_id()},
        )
    if not data:
        data = _load_local_finops_json()
    return _toolkit_validate_finops_consistency(data)
