"""C2M2 v2.1 Excel Questionnaire Export & Import API."""

from __future__ import annotations

from typing import Any, Dict, Optional

from process_toolkit.cyber_maturity.spreadsheet import (
    export_spreadsheet as _export,
    import_spreadsheet as _import,
)
from .taxonomy import C2M2_SPEC


def export_c2m2_spreadsheet(
    data: Optional[Dict[str, Any]] = None,
    output_path: Optional[str] = None,
    blank_template: bool = False,
) -> Dict[str, Any]:
    return _export(C2M2_SPEC, data=data, output_path=output_path, blank_template=blank_template)


def import_c2m2_spreadsheet(
    file_path: str,
    persist: bool = True,
    seed_from_baseline: bool = True,
) -> Dict[str, Any]:
    return _import(C2M2_SPEC, file_path=file_path, persist=persist, seed_from_baseline=seed_from_baseline)
