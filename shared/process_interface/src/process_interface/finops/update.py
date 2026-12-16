"""Switchable interface for FinOps assessment update and synchronization."""

from typing import Any, Dict, List, Optional

from process_toolkit.finops.update import (
    update_finops_assessment as _toolkit_update,
)
from process_interface import config, paths, _transport

__all__ = [
    "update_finops_assessment",
]


def update_finops_assessment(
    update_request: str,
    field_updates: Optional[Dict[str, Any]] = None,
    regenerate_report: bool = True,
    regenerate_spreadsheet: bool = True,
    spreadsheet_output_path: Optional[str] = None,
    regenerate_deck: Optional[bool] = None,
    capability_updates: Optional[List[Dict[str, Any]]] = None,
    lens_updates: Optional[List[Dict[str, Any]]] = None,
    findings_to_add: Optional[List[Dict[str, Any]]] = None,
    recommendations_to_add: Optional[List[Dict[str, Any]]] = None,
    apply_suggested_ratings: bool = False,
    interview_notes: Optional[str] = None,
    exclude_areas: Optional[List[str]] = None,
    include_areas: Optional[List[str]] = None,
    filter_uncovered: bool = False,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "update_finops_assessment",
            {
                "update_request": update_request,
                "field_updates": field_updates,
                "regenerate_report": regenerate_report,
                "regenerate_spreadsheet": regenerate_spreadsheet,
                "spreadsheet_output_path": spreadsheet_output_path,
                "regenerate_deck": regenerate_deck,
                "capability_updates": capability_updates,
                "lens_updates": lens_updates,
                "findings_to_add": findings_to_add,
                "recommendations_to_add": recommendations_to_add,
                "apply_suggested_ratings": apply_suggested_ratings,
                "interview_notes": interview_notes,
                "exclude_areas": exclude_areas,
                "include_areas": include_areas,
                "filter_uncovered": filter_uncovered,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_update(
        update_request=update_request,
        field_updates=field_updates,
        regenerate_report=regenerate_report,
        regenerate_spreadsheet=regenerate_spreadsheet,
        spreadsheet_output_path=spreadsheet_output_path,
        regenerate_deck=regenerate_deck,
        capability_updates=capability_updates,
        lens_updates=lens_updates,
        findings_to_add=findings_to_add,
        recommendations_to_add=recommendations_to_add,
        apply_suggested_ratings=apply_suggested_ratings,
        interview_notes=interview_notes,
        exclude_areas=exclude_areas,
        include_areas=include_areas,
        filter_uncovered=filter_uncovered,
    )
