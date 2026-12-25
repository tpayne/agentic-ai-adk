"""NIST CSF 2.0 Excel Questionnaire Export & Import API."""

from __future__ import annotations

from typing import Any, Dict, Optional

from process_toolkit.cyber_maturity.spreadsheet import (
    export_spreadsheet as _export,
    import_spreadsheet as _import,
)
from .taxonomy import NIST_CSF_SPEC


def export_nist_csf_spreadsheet(
    data: Optional[Dict[str, Any]] = None,
    output_path: Optional[str] = None,
    blank_template: bool = False,
) -> Dict[str, Any]:
    return _export(NIST_CSF_SPEC, data=data, output_path=output_path, blank_template=blank_template)


def import_nist_csf_spreadsheet(
    file_path: str,
    persist: bool = True,
    seed_from_baseline: bool = True,
) -> Dict[str, Any]:
    return _import(NIST_CSF_SPEC, file_path=file_path, persist=persist, seed_from_baseline=seed_from_baseline)
