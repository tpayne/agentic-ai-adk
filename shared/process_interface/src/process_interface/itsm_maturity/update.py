"""Switchable interface for ITSM Maturity assessment update and synchronization."""

from typing import Any, Dict, List, Optional

from process_toolkit.itsm_maturity.update import (
    update_itsm_maturity_assessment as _toolkit_update,
)
from process_interface import config, paths, _transport

__all__ = [
    "update_itsm_maturity_assessment",
]


def update_itsm_maturity_assessment(
    update_request: str,
    field_updates: Optional[Dict[str, Any]] = None,
    regenerate_report: bool = True,
    regenerate_spreadsheet: bool = True,
    spreadsheet_output_path: Optional[str] = None,
    exclude_areas: Optional[List[str]] = None,
    include_areas: Optional[List[str]] = None,
    filter_uncovered: bool = False,
    regenerate_deck: Optional[bool] = None,
    practice_updates: Optional[List[Dict[str, Any]]] = None,
    dimension_updates: Optional[List[Dict[str, Any]]] = None,
    findings_to_add: Optional[List[Dict[str, Any]]] = None,
    recommendations_to_add: Optional[List[Dict[str, Any]]] = None,
    interview_updates: Optional[List[Dict[str, Any]]] = None,
    apply_suggested_ratings: bool = False,
    interview_notes: Optional[str] = None,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "update_itsm_maturity_assessment",
            {
                "update_request": update_request,
                "field_updates": field_updates,
                "regenerate_report": regenerate_report,
                "regenerate_spreadsheet": regenerate_spreadsheet,
                "spreadsheet_output_path": spreadsheet_output_path,
                "exclude_areas": exclude_areas,
                "include_areas": include_areas,
                "filter_uncovered": filter_uncovered,
                "regenerate_deck": regenerate_deck,
                "practice_updates": practice_updates,
                "dimension_updates": dimension_updates,
                "findings_to_add": findings_to_add,
                "recommendations_to_add": recommendations_to_add,
                "interview_updates": interview_updates,
                "apply_suggested_ratings": apply_suggested_ratings,
                "interview_notes": interview_notes,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_update(
        update_request=update_request,
        field_updates=field_updates,
        regenerate_report=regenerate_report,
        regenerate_spreadsheet=regenerate_spreadsheet,
        spreadsheet_output_path=spreadsheet_output_path,
        exclude_areas=exclude_areas,
        include_areas=include_areas,
        filter_uncovered=filter_uncovered,
        regenerate_deck=regenerate_deck,
        practice_updates=practice_updates,
        dimension_updates=dimension_updates,
        findings_to_add=findings_to_add,
        recommendations_to_add=recommendations_to_add,
        interview_updates=interview_updates,
        apply_suggested_ratings=apply_suggested_ratings,
        interview_notes=interview_notes,
    )
