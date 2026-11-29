"""Switchable interface for FinOps assessment update and synchronization."""

from typing import Any, Dict, Optional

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
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_update(
        update_request=update_request,
        field_updates=field_updates,
        regenerate_report=regenerate_report,
        regenerate_spreadsheet=regenerate_spreadsheet,
        spreadsheet_output_path=spreadsheet_output_path,
    )
