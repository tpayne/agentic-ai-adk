"""Switchable interface for ITSM Maturity data-validation, rating, and consistency helpers.

Pure error types remain local; stateful helpers (which can auto-load the session's
saved ``itsm_maturity_data.json`` when ``data``/``json_content`` is omitted) dispatch
over MCP when ``PROCESS_TOOLKIT_MODE=mcp`` and run locally otherwise.
"""

from typing import Any, Dict, Optional

from process_toolkit.itsm_maturity.validation import (
    ItsmMaturityMissingCriticalDataError,
    suggest_itsm_maturity_rating as _toolkit_suggest_itsm_maturity_rating,
    summarize_itsm_dimension_bottlenecks as _toolkit_summarize_itsm_dimension_bottlenecks,
    validate_itsm_maturity_consistency as _toolkit_validate_itsm_maturity_consistency,
)
from process_toolkit.schema.itsm_maturity_json import (
    load_master_itsm_maturity_json as _load_local_itsm_maturity_json,
)
from process_interface import config, paths, _transport

__all__ = [
    "ItsmMaturityMissingCriticalDataError",
    "suggest_itsm_maturity_rating",
    "summarize_itsm_dimension_bottlenecks",
    "validate_itsm_maturity_consistency",
]


def summarize_itsm_dimension_bottlenecks(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "summarize_itsm_dimension_bottlenecks",
            {"data": data, "session_id": paths.current_session_id()},
        )
    if not data:
        data = _load_local_itsm_maturity_json()
    return _toolkit_summarize_itsm_dimension_bottlenecks(data)


def suggest_itsm_maturity_rating(
    json_content: Optional[Dict[str, Any]] = None,
    interview_notes: Optional[str] = None,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "suggest_itsm_maturity_rating",
            {
                "data": json_content,
                "interview_notes": interview_notes,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_suggest_itsm_maturity_rating(
        json_content=json_content,
        interview_notes=interview_notes,
    )


def validate_itsm_maturity_consistency(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "validate_itsm_maturity_consistency",
            {"data": data, "session_id": paths.current_session_id()},
        )
    if not data:
        data = _load_local_itsm_maturity_json()
    return _toolkit_validate_itsm_maturity_consistency(data)
