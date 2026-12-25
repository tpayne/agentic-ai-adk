"""Switchable interface for NIST CSF 2.0 assessment update and synchronization."""

from typing import Any, Dict, List, Optional

from process_toolkit.nist_csf.update import update_nist_csf_assessment as _toolkit_update
from process_interface import config, paths, _transport

__all__ = ["update_nist_csf_assessment"]


def update_nist_csf_assessment(
    update_request: str = "",
    field_updates: Optional[Dict[str, Any]] = None,
    category_updates: Optional[List[Dict[str, Any]]] = None,
    dimension_updates: Optional[List[Dict[str, Any]]] = None,
    findings_to_add: Optional[List[Dict[str, Any]]] = None,
    recommendations_to_add: Optional[List[Dict[str, Any]]] = None,
    interview_updates: Optional[List[Dict[str, Any]]] = None,
    apply_suggested_ratings: bool = False,
    interview_notes: str = "",
    exclude_areas: Optional[List[str]] = None,
    include_areas: Optional[List[str]] = None,
    filter_uncovered: bool = False,
    regenerate_report: bool = True,
    regenerate_deck: bool = True,
    regenerate_spreadsheet: bool = True,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "update_nist_csf_assessment",
            {
                "update_request": update_request,
                "field_updates": field_updates,
                "category_updates": category_updates,
                "dimension_updates": dimension_updates,
                "findings_to_add": findings_to_add,
                "recommendations_to_add": recommendations_to_add,
                "interview_updates": interview_updates,
                "apply_suggested_ratings": apply_suggested_ratings,
                "interview_notes": interview_notes,
                "exclude_areas": exclude_areas,
                "include_areas": include_areas,
                "filter_uncovered": filter_uncovered,
                "regenerate_report": regenerate_report,
                "regenerate_deck": regenerate_deck,
                "regenerate_spreadsheet": regenerate_spreadsheet,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_update(
        update_request=update_request,
        field_updates=field_updates,
        category_updates=category_updates,
        dimension_updates=dimension_updates,
        findings_to_add=findings_to_add,
        recommendations_to_add=recommendations_to_add,
        interview_updates=interview_updates,
        apply_suggested_ratings=apply_suggested_ratings,
        interview_notes=interview_notes,
        exclude_areas=exclude_areas,
        include_areas=include_areas,
        filter_uncovered=filter_uncovered,
        regenerate_report=regenerate_report,
        regenerate_deck=regenerate_deck,
        regenerate_spreadsheet=regenerate_spreadsheet,
    )
