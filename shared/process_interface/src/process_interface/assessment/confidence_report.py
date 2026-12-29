"""Switchable interface for Assessment Confidence, Assumptions & Evidence Gaps."""

from typing import Any, Dict, Optional

from process_toolkit.assessment.confidence_report import (
    build_assessment_confidence_profile as _toolkit_build,
    get_saved_assessment_confidence_report as _toolkit_saved,
    resolve_assessment_schema_type,
)
from process_interface import config, paths, _transport

__all__ = [
    "build_assessment_confidence_profile",
    "get_saved_assessment_confidence_report",
    "resolve_assessment_schema_type",
]


def build_assessment_confidence_profile(
    schema_type: str,
    data: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "build_assessment_confidence_profile",
            {"schema_type": schema_type, "data": data},
        )
    return _toolkit_build(schema_type, data)


def get_saved_assessment_confidence_report(schema_type: str) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "get_assessment_confidence_report",
            {"schema_type": schema_type, "session_id": paths.current_session_id()},
        )
    return _toolkit_saved(schema_type)
