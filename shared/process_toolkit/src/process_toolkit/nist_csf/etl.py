"""NIST CSF 2.0 Multi-Asset ETL Ingestion & Merge API."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from process_toolkit.cyber_maturity.etl import (
    etl_merge_extractions as _merge,
    inspect_directory_assets as _inspect,
)
from .taxonomy import NIST_CSF_SPEC


def inspect_nist_csf_directory_assets(
    directory: str,
    max_chars: int = 60000,
    chunk_max_tokens: int = 2000,
    chunk_overlap_tokens: int = 120,
    max_chunks: int = 20,
) -> Dict[str, Any]:
    return _inspect(
        NIST_CSF_SPEC,
        directory=directory,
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
    read_source_directory: bool = True,
) -> Dict[str, Any]:
    return _merge(
        NIST_CSF_SPEC,
        extractions=extractions,
        source_directory=source_directory,
        source_files=source_files,
        preparsed_xlsx_data=preparsed_xlsx_data,
        csv_telemetry_hints=csv_telemetry_hints,
        base_data=base_data,
        persist=persist,
        expected_chunk_count=expected_chunk_count,
        read_source_directory=read_source_directory,
    )
