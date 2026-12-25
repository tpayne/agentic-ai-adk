"""NIST CSF 2.0 Guided Turn-by-Turn Self-Assessment Interview API."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from process_toolkit.cyber_maturity.interview import (
    next_assessment_question as _next_q,
    record_interview_response as _record,
)
from .taxonomy import NIST_CSF_SPEC


def next_nist_csf_assessment_question(
    scope_areas: Optional[List[str]] = None,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return _next_q(NIST_CSF_SPEC, scope_areas=scope_areas, data=data)


def record_nist_csf_interview_response(
    step_id: str = "",
    response_status: str = "answered",
    answer_text: str = "",
    field_updates: Optional[Dict[str, Any]] = None,
    category_updates: Optional[List[Dict[str, Any]]] = None,
    dimension_updates: Optional[List[Dict[str, Any]]] = None,
    findings_to_add: Optional[List[Dict[str, Any]]] = None,
    interview_updates: Optional[List[Dict[str, Any]]] = None,
    scope_areas: Optional[List[str]] = None,
    organization_name: str = "",
    finalize_and_generate: bool = False,
) -> Dict[str, Any]:
    return _record(
        NIST_CSF_SPEC,
        step_id=step_id,
        response_status=response_status,
        answer_text=answer_text,
        field_updates=field_updates,
        item_updates=category_updates,
        dimension_updates=dimension_updates,
        findings_to_add=findings_to_add,
        interview_updates=interview_updates,
        scope_areas=scope_areas,
        organization_name=organization_name,
        finalize_and_generate=finalize_and_generate,
    )
