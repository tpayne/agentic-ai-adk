import asyncio
from typing import Any, Dict, Optional

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.itsm_maturity.spreadsheet import (
    export_itsm_maturity_spreadsheet,
    import_itsm_maturity_spreadsheet,
)
from process_interface.itsm_maturity.validation import ItsmMaturityMissingCriticalDataError


class ExportItsmMaturitySpreadsheetCodedTool(CodedTool):
    """Exports a bidirectional 13-tab ITSM Maturity questionnaire spreadsheet (.xlsx)."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> str:
        output_path: Optional[str] = args.get("output_path") if isinstance(args, dict) else None
        blank_template: bool = bool(args.get("blank_template", False)) if isinstance(args, dict) else False
        try:
            return export_itsm_maturity_spreadsheet(output_path=output_path, blank_template=blank_template)
        except ItsmMaturityMissingCriticalDataError as e:
            return f"ERROR: {e}"

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> str:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ImportItsmMaturitySpreadsheetCodedTool(CodedTool):
    """Imports a completed ITSM Maturity questionnaire workbook (.xlsx) into itsm_maturity_data.json."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Dict[str, Any]:
        file_path: Optional[str] = args.get("file_path") if isinstance(args, dict) else None
        persist: bool = bool(args.get("persist", True)) if isinstance(args, dict) else True
        seed_from_baseline: bool = not (isinstance(args, dict) and args.get("seed_from_baseline") is False)
        return import_itsm_maturity_spreadsheet(file_path=file_path, persist=persist, seed_from_baseline=seed_from_baseline)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Dict[str, Any]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
