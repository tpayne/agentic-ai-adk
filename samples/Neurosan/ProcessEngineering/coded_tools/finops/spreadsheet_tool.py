import asyncio
from typing import Any, Dict, Optional, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.finops.spreadsheet import (
    export_finops_assessment_spreadsheet,
    import_finops_assessment_spreadsheet,
)
from process_interface.finops.validation import FinOpsMissingCriticalDataError


class ExportFinopsSpreadsheetCodedTool(CodedTool):
    """Exports a structured question/answer spreadsheet (.xlsx) for the FinOps assessment.
    If no answers exist, exports questions with blank spaces for client answers.
    Takes optional 'output_path' argument."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> str:
        output_path: Optional[str] = args.get("output_path") if isinstance(args, dict) else None
        try:
            return export_finops_assessment_spreadsheet(output_path=output_path)
        except FinOpsMissingCriticalDataError as e:
            return f"ERROR: {e}"

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> str:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ImportFinopsSpreadsheetCodedTool(CodedTool):
    """Imports a completed FinOps question/answer spreadsheet (.xlsx) and updates
    or populates the FinOps assessment JSON state. Takes optional 'file_path' argument."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Dict[str, Any]:
        file_path: Optional[str] = args.get("file_path") if isinstance(args, dict) else None
        persist: bool = bool(args.get("persist", True)) if isinstance(args, dict) else True
        return import_finops_assessment_spreadsheet(file_path=file_path, persist=persist)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Dict[str, Any]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
