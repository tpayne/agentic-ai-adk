"""Switchable interface for NIST CSF 2.0 questionnaire spreadsheet export and import."""

from typing import Any, Dict, Optional

from process_toolkit.nist_csf.spreadsheet import (
    export_nist_csf_spreadsheet as _toolkit_export,
    import_nist_csf_spreadsheet as _toolkit_import,
)
from process_interface import config, paths, _transport

__all__ = ["export_nist_csf_spreadsheet", "import_nist_csf_spreadsheet"]


def export_nist_csf_spreadsheet(
    output_path: Optional[str] = None,
    data: Optional[Dict[str, Any]] = None,
    blank_template: bool = False,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "export_nist_csf_spreadsheet",
            {
                "output_path": output_path,
                "data": data,
                "blank_template": blank_template,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_export(data=data, output_path=output_path, blank_template=blank_template)


def import_nist_csf_spreadsheet(
    file_path: str,
    persist: bool = True,
    seed_from_baseline: bool = True,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "import_nist_csf_spreadsheet",
            {
                "file_path": file_path,
                "persist": persist,
                "seed_from_baseline": seed_from_baseline,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_import(file_path=file_path, persist=persist, seed_from_baseline=seed_from_baseline)
