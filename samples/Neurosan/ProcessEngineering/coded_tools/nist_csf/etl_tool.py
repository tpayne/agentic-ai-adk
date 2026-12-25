import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.nist_csf.etl import (
    etl_merge_nist_csf_extractions,
    inspect_nist_csf_directory_assets,
)


class InspectNistCsfDirectoryAssetsCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return inspect_nist_csf_directory_assets(args.get("directory") or "")

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class EtlMergeNistCsfExtractionsCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return etl_merge_nist_csf_extractions(
            extractions=args.get("extractions") or [],
            source_directory=args.get("source_directory") or "",
            source_files=args.get("source_files"),
            preparsed_xlsx_data=args.get("preparsed_xlsx_data"),
            csv_telemetry_hints=args.get("csv_telemetry_hints"),
            base_data=args.get("base_data"),
            persist=args.get("persist") is not False,
            expected_chunk_count=args.get("expected_chunk_count"),
        )

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
