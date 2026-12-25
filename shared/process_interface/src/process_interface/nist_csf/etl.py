"""Switchable interface for NIST CSF 2.0 multi-asset directory inspection and ETL merging."""

from typing import Any, Dict, List, Optional

from process_toolkit.nist_csf.etl import (
    etl_merge_nist_csf_extractions as _toolkit_merge,
    inspect_nist_csf_directory_assets as _toolkit_inspect,
)
from process_interface import config, paths, _transport

__all__ = ["inspect_nist_csf_directory_assets", "etl_merge_nist_csf_extractions"]


def inspect_nist_csf_directory_assets(
    directory: str,
    max_chars: int = 150000,
    chunk_max_tokens: int = 30000,
    chunk_overlap_tokens: int = 200,
    max_chunks: int = 20,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "inspect_nist_csf_directory_assets",
            {
                "directory": directory,
                "max_chars": max_chars,
                "chunk_max_tokens": chunk_max_tokens,
                "chunk_overlap_tokens": chunk_overlap_tokens,
                "max_chunks": max_chunks,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_inspect(
        directory,
        max_chars=max_chars,
        chunk_max_tokens=chunk_max_tokens,
        chunk_overlap_tokens=chunk_overlap_tokens,
        max_chunks=max_chunks,
    )


def etl_merge_nist_csf_extractions(
    extractions: List[Dict[str, Any]],
    source_directory: str = "",
    source_files: Optional[List[str]] = None,
    preparsed_xlsx_data: Optional[Dict[str, Any]] = None,
    csv_telemetry_hints: Optional[Dict[str, Any]] = None,
    base_data: Optional[Dict[str, Any]] = None,
    persist: bool = True,
    expected_chunk_count: Optional[int] = None,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "etl_merge_nist_csf_extractions",
            {
                "extractions": extractions,
                "source_directory": source_directory,
                "source_files": source_files,
                "preparsed_xlsx_data": preparsed_xlsx_data,
                "csv_telemetry_hints": csv_telemetry_hints,
                "base_data": base_data,
                "persist": persist,
                "expected_chunk_count": expected_chunk_count,
                "session_id": paths.current_session_id(),
            },
        )
    return _toolkit_merge(
        extractions=extractions,
        source_directory=source_directory,
        source_files=source_files,
        preparsed_xlsx_data=preparsed_xlsx_data,
        csv_telemetry_hints=csv_telemetry_hints,
        base_data=base_data,
        persist=persist,
        expected_chunk_count=expected_chunk_count,
    )
