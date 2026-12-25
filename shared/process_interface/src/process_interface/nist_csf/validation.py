"""Switchable interface for NIST CSF 2.0 validation, objective rating, and bottleneck helpers."""

from typing import Any, Dict, Optional

from process_toolkit.nist_csf.validation import (
    NistCsfMissingCriticalDataError,
    suggest_nist_csf_rating as _toolkit_suggest,
    summarize_nist_csf_dimension_bottlenecks as _toolkit_dims,
    validate_nist_csf_consistency as _toolkit_consistency,
)
from process_toolkit.schema.nist_csf_json import load_master_nist_csf_json as _load_local
from process_interface import config, paths, _transport

__all__ = [
    "NistCsfMissingCriticalDataError",
    "suggest_nist_csf_rating",
    "summarize_nist_csf_dimension_bottlenecks",
    "validate_nist_csf_consistency",
]


def summarize_nist_csf_dimension_bottlenecks(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "summarize_nist_csf_dimension_bottlenecks",
            {"data": data, "session_id": paths.current_session_id()},
        )
    if not data:
        data = _load_local()
    return _toolkit_dims(data)


def suggest_nist_csf_rating(
    json_content: Optional[Dict[str, Any]] = None,
    interview_notes: str = "",
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "suggest_nist_csf_rating",
            {"data": json_content, "interview_notes": interview_notes, "session_id": paths.current_session_id()},
        )
    return _toolkit_suggest(json_content=json_content, interview_notes=interview_notes)


def validate_nist_csf_consistency(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "validate_nist_csf_consistency",
            {"data": data, "session_id": paths.current_session_id()},
        )
    if not data:
        data = _load_local()
    return _toolkit_consistency(data)
