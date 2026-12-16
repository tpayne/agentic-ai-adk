"""Switchable interface for FinOps guided self-assessment interview tools."""

from typing import Any, Dict, List, Optional

from process_toolkit.finops.interview import (
    next_finops_assessment_question as _toolkit_next,
    record_finops_interview_response as _toolkit_record,
)
from process_interface import config, paths, _transport

__all__ = [
    "next_finops_assessment_question",
    "record_finops_interview_response",
]


def next_finops_assessment_question(
    scope_areas: Optional[List[str]] = None,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "next_finops_assessment_question",
            {
                "scope_areas": scope_areas,
                "data": data,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_next(scope_areas=scope_areas, data=data)


def record_finops_interview_response(
    step_id: str = "",
    response_status: str = "answered",
    answer_text: str = "",
    field_updates: Optional[Dict[str, Any]] = None,
    capability_updates: Optional[List[Dict[str, Any]]] = None,
    lens_updates: Optional[List[Dict[str, Any]]] = None,
    findings_to_add: Optional[List[Dict[str, Any]]] = None,
    scope_areas: Optional[List[str]] = None,
    organization_name: Optional[str] = None,
    finalize_and_generate: bool = False,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "record_finops_interview_response",
            {
                "step_id": step_id,
                "response_status": response_status,
                "answer_text": answer_text,
                "field_updates": field_updates,
                "capability_updates": capability_updates,
                "lens_updates": lens_updates,
                "findings_to_add": findings_to_add,
                "scope_areas": scope_areas,
                "organization_name": organization_name,
                "finalize_and_generate": finalize_and_generate,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_record(
        step_id=step_id,
        response_status=response_status,
        answer_text=answer_text,
        field_updates=field_updates,
        capability_updates=capability_updates,
        lens_updates=lens_updates,
        findings_to_add=findings_to_add,
        scope_areas=scope_areas,
        organization_name=organization_name,
        finalize_and_generate=finalize_and_generate,
    )
