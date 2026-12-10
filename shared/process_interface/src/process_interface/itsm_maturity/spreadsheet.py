"""Switchable interface for ITSM Maturity questionnaire spreadsheet import and export."""

from typing import Any, Dict, Optional

from process_toolkit.itsm_maturity.spreadsheet import (
    export_itsm_maturity_spreadsheet as _toolkit_export,
    import_itsm_maturity_spreadsheet as _toolkit_import,
)
from process_interface import config, paths, _transport

__all__ = [
    "export_itsm_maturity_spreadsheet",
    "import_itsm_maturity_spreadsheet",
]


def export_itsm_maturity_spreadsheet(
    output_path: Optional[str] = None,
    data: Optional[Dict[str, Any]] = None,
    blank_template: bool = False,
) -> str:
    if config.is_mcp_mode():
        return _transport.call(
            "export_itsm_maturity_spreadsheet",
            {
                "output_path": output_path,
                "data": data,
                "blank_template": blank_template,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_export(output_path, data, blank_template=blank_template)


def import_itsm_maturity_spreadsheet(
    file_path: Optional[str] = None,
    persist: bool = True,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "import_itsm_maturity_spreadsheet",
            {"file_path": file_path, "persist": persist, "session_id": paths.current_session_id()},
        )
    return _toolkit_import(file_path, persist)
