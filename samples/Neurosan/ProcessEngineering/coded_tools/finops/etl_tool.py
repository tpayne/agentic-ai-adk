import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.finops.etl import (
    etl_merge_finops_extractions,
    inspect_finops_directory_assets,
)


class InspectFinopsDirectoryAssetsCodedTool(CodedTool):
    """Reads and classifies all supported FinOps source assets in a directory
    (.txt, .md, .csv, .docx, .pptx, .pdf, .eml, .msg, .xls, .xlsx, .xml,
    .json, .vsdx, .vsdm, and images), pre-parses FinOps questionnaire
    spreadsheets, extracts deterministic billing CSV hints, and returns
    token-budgeted chunks for multi-asset ETL."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        directory = args.get("directory") or ""
        return inspect_finops_directory_assets(directory)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class EtlMergeFinopsExtractionsCodedTool(CodedTool):
    """Deterministically ETL-merges 1..N partial FinOps JSON extractions
    (questionnaire imports, billing hints, and single-pass or map-reduce chunk
    extractions) into one canonical, schema-validated finops_data.json."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        extractions = args.get("extractions") or []
        source_directory = args.get("source_directory") or ""
        source_files = args.get("source_files")
        base_data = args.get("base_data")
        persist = args.get("persist") is not False
        expected_chunk_count = args.get("expected_chunk_count")
        return etl_merge_finops_extractions(
            extractions=extractions,
            source_directory=source_directory,
            source_files=source_files,
            base_data=base_data,
            persist=persist,
            expected_chunk_count=expected_chunk_count,
        )

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
