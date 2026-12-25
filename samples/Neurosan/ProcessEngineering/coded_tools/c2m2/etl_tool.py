import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.c2m2.etl import (
    etl_merge_c2m2_extractions,
    inspect_c2m2_directory_assets,
)


class InspectC2m2DirectoryAssetsCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return inspect_c2m2_directory_assets(args.get("directory") or "")

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class EtlMergeC2m2ExtractionsCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return etl_merge_c2m2_extractions(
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
