"""Switchable interface for ITSM Maturity guided self-assessment interview tools."""

from typing import Any, Dict, List, Optional

from process_toolkit.itsm_maturity.interview import (
    next_itsm_maturity_assessment_question as _toolkit_next,
    record_itsm_maturity_interview_response as _toolkit_record,
)
from process_interface import config, paths, _transport

__all__ = [
    "next_itsm_maturity_assessment_question",
    "record_itsm_maturity_interview_response",
]


def next_itsm_maturity_assessment_question(
    scope_areas: Optional[List[str]] = None,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "next_itsm_maturity_assessment_question",
            {
                "scope_areas": scope_areas,
                "data": data,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_next(scope_areas=scope_areas, data=data)


def record_itsm_maturity_interview_response(
    step_id: str = "",
    response_status: str = "answered",
    answer_text: str = "",
    field_updates: Optional[Dict[str, Any]] = None,
    practice_updates: Optional[List[Dict[str, Any]]] = None,
    dimension_updates: Optional[List[Dict[str, Any]]] = None,
    findings_to_add: Optional[List[Dict[str, Any]]] = None,
    interview_updates: Optional[List[Dict[str, Any]]] = None,
    scope_areas: Optional[List[str]] = None,
    organization_name: Optional[str] = None,
    finalize_and_generate: bool = False,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "record_itsm_maturity_interview_response",
            {
                "step_id": step_id,
                "response_status": response_status,
                "answer_text": answer_text,
                "field_updates": field_updates,
                "practice_updates": practice_updates,
                "dimension_updates": dimension_updates,
                "findings_to_add": findings_to_add,
                "interview_updates": interview_updates,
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
        practice_updates=practice_updates,
        dimension_updates=dimension_updates,
        findings_to_add=findings_to_add,
        interview_updates=interview_updates,
        scope_areas=scope_areas,
        organization_name=organization_name,
        finalize_and_generate=finalize_and_generate,
    )
