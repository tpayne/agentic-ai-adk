"""Switchable interface for FinOps questionnaire spreadsheet import and export."""

from typing import Any, Dict, Optional

from process_toolkit.finops.spreadsheet import (
    export_finops_assessment_spreadsheet as _toolkit_export,
    import_finops_assessment_spreadsheet as _toolkit_import,
)
from process_interface import config, paths, _transport

__all__ = [
    "export_finops_assessment_spreadsheet",
    "import_finops_assessment_spreadsheet",
]


def export_finops_assessment_spreadsheet(
    output_path: Optional[str] = None,
    data: Optional[Dict[str, Any]] = None,
    blank_template: bool = False,
) -> str:
    if config.is_mcp_mode():
        return _transport.call(
            "export_finops_spreadsheet",
            {
                "output_path": output_path,
                "data": data,
                "blank_template": blank_template,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_export(output_path, data, blank_template=blank_template)


def import_finops_assessment_spreadsheet(
    file_path: Optional[str] = None,
    persist: bool = True,
    seed_from_baseline: bool = True,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "import_finops_spreadsheet",
            {
                "file_path": file_path,
                "persist": persist,
                "seed_from_baseline": seed_from_baseline,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_import(file_path, persist, seed_from_baseline=seed_from_baseline)
