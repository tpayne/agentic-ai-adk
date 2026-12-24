import asyncio
from typing import Any, Dict, Optional

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.nist_csf.spreadsheet import (
    export_nist_csf_spreadsheet,
    import_nist_csf_spreadsheet,
)
from process_interface.nist_csf.validation import NistCsfMissingCriticalDataError


class ExportNistCsfSpreadsheetCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Dict[str, Any]:
        output_path: Optional[str] = args.get("output_path") if isinstance(args, dict) else None
        blank_template: bool = bool(args.get("blank_template", False)) if isinstance(args, dict) else False
        try:
            return export_nist_csf_spreadsheet(output_path=output_path, blank_template=blank_template)
        except NistCsfMissingCriticalDataError as e:
            return {"status": "ERROR", "error": str(e)}

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Dict[str, Any]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ImportNistCsfSpreadsheetCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Dict[str, Any]:
        file_path: str = (args.get("file_path") or "") if isinstance(args, dict) else ""
        persist: bool = bool(args.get("persist", True)) if isinstance(args, dict) else True
        # Models may send null for an option they leave out.
        seed_from_baseline: bool = not (isinstance(args, dict) and args.get("seed_from_baseline") is False)
        return import_nist_csf_spreadsheet(file_path=file_path, persist=persist, seed_from_baseline=seed_from_baseline)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Dict[str, Any]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
