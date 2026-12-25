"""Switchable interface for C2M2 validation, objective rating, and bottleneck helpers."""

from typing import Any, Dict, Optional

from process_toolkit.c2m2.validation import (
    C2M2MissingCriticalDataError,
    suggest_c2m2_rating as _toolkit_suggest,
    summarize_c2m2_dimension_bottlenecks as _toolkit_dims,
    validate_c2m2_consistency as _toolkit_consistency,
)
from process_toolkit.schema.c2m2_json import load_master_c2m2_json as _load_local
from process_interface import config, paths, _transport

__all__ = [
    "C2M2MissingCriticalDataError",
    "suggest_c2m2_rating",
    "summarize_c2m2_dimension_bottlenecks",
    "validate_c2m2_consistency",
]


def summarize_c2m2_dimension_bottlenecks(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "summarize_c2m2_dimension_bottlenecks",
            {"data": data, "session_id": paths.current_session_id()},
        )
    if not data:
        data = _load_local()
    return _toolkit_dims(data)


def suggest_c2m2_rating(
    json_content: Optional[Dict[str, Any]] = None,
    interview_notes: str = "",
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "suggest_c2m2_rating",
            {"data": json_content, "interview_notes": interview_notes, "session_id": paths.current_session_id()},
        )
    return _toolkit_suggest(json_content=json_content, interview_notes=interview_notes)


def validate_c2m2_consistency(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "validate_c2m2_consistency",
            {"data": data, "session_id": paths.current_session_id()},
        )
    if not data:
        data = _load_local()
    return _toolkit_consistency(data)
