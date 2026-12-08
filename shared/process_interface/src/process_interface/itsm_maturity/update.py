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
    )
