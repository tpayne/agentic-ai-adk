import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.itsm_maturity.etl import (
    etl_merge_itsm_maturity_extractions,
    inspect_itsm_maturity_directory_assets,
)


class InspectItsmMaturityDirectoryAssetsCodedTool(CodedTool):
    """Reads and classifies heterogeneous ITSM source assets in a directory,
    pre-parses ITSM maturity workbooks, extracts deterministic ticket/change CSV
    telemetry hints, and returns token-budgeted chunks for ETL."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        directory = args.get("directory") or ""
        return inspect_itsm_maturity_directory_assets(directory)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class EtlMergeItsmMaturityExtractionsCodedTool(CodedTool):
    """Deterministically ETL-merges 1..N partial ITSM maturity JSON extractions
    into one canonical, schema-validated itsm_maturity_data.json."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return etl_merge_itsm_maturity_extractions(
            extractions=args.get("extractions") or [],
            source_directory=args.get("source_directory") or "",
            source_files=args.get("source_files"),
            base_data=args.get("base_data"),
            persist=args.get("persist") is not False,
            expected_chunk_count=args.get("expected_chunk_count"),
        )

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
