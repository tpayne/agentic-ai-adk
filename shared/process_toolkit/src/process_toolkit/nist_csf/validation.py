"""NIST CSF 2.0 Validation, Confidence, Correlation & Objective Rating API."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from process_toolkit.cyber_maturity.validation import (
    CyberMaturityConsistencyError as NistCsfConsistencyError,
    CyberMaturityMissingCriticalDataError as NistCsfMissingCriticalDataError,
    compute_assessment_confidence as _compute_conf,
    correlate_capability_vs_performance as _correlate,
    detect_fragile_heroics as _detect_fh,
    enforce_consistency_gate as _enforce_gate,
    evaluate_operational_kpis as _eval_kpis,
    extract_top_risks as _extract_risks,
    get_captured_organization_name,
    has_any_captured_assessment_data as _has_any,
    has_captured_value,
    prune_uncovered_areas as _prune,
    resolve_benchmark_metadata as _resolve_bmk,
    suggest_rating as _suggest,
    summarize_dimension_bottlenecks as _summarize_dims,
    synchronize_derived_scores as _sync,
    validate_consistency as _validate_consistency,
    validate_critical_data as _validate_critical,
)
from .taxonomy import NIST_CSF_SPEC


def has_any_captured_nist_csf_data(data: Optional[Dict[str, Any]]) -> bool:
    return _has_any(NIST_CSF_SPEC, data)


def validate_nist_csf_critical_data(data: Optional[Dict[str, Any]], artifact_label: str = "NIST CSF 2.0 artifact") -> None:
    _validate_critical(NIST_CSF_SPEC, data, artifact_label=artifact_label)


def validate_nist_csf_consistency(json_content: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from process_toolkit.schema.nist_csf_json import load_master_nist_csf_json
    return _validate_consistency(NIST_CSF_SPEC, json_content if isinstance(json_content, dict) else load_master_nist_csf_json())


def enforce_nist_csf_consistency_gate(data: Dict[str, Any], *, artifact_label: str = "NIST CSF 2.0 artifact", strict: bool = True, auto_sync: bool = True) -> Dict[str, Any]:
    return _enforce_gate(NIST_CSF_SPEC, data, artifact_label=artifact_label, strict=strict, auto_sync=auto_sync)


def summarize_nist_csf_dimension_bottlenecks(json_content: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from process_toolkit.schema.nist_csf_json import load_master_nist_csf_json
    return _summarize_dims(NIST_CSF_SPEC, json_content if isinstance(json_content, dict) else load_master_nist_csf_json())


def suggest_nist_csf_rating(json_content: Optional[Dict[str, Any]] = None, interview_notes: str = "") -> Dict[str, Any]:
    return _suggest(NIST_CSF_SPEC, json_content=json_content, interview_notes=interview_notes)


def compute_nist_csf_confidence(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return _compute_conf(NIST_CSF_SPEC, data)


def evaluate_nist_csf_operational_kpis(data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return _eval_kpis(NIST_CSF_SPEC, data)


def correlate_nist_csf_capability_vs_performance(data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return _correlate(NIST_CSF_SPEC, data)


def detect_nist_csf_fragile_heroics(data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return _detect_fh(NIST_CSF_SPEC, data)


def extract_nist_csf_top_risks(data: Optional[Dict[str, Any]], limit: int = 5) -> List[Dict[str, Any]]:
    return _extract_risks(NIST_CSF_SPEC, data, limit=limit)


def resolve_nist_csf_benchmark_metadata(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return _resolve_bmk(NIST_CSF_SPEC, data)


def prune_uncovered_nist_csf_areas(data: Dict[str, Any], *, filter_uncovered: bool = False, exclude_areas: Optional[List[str]] = None, include_areas: Optional[List[str]] = None) -> Dict[str, Any]:
    return _prune(NIST_CSF_SPEC, data, filter_uncovered=filter_uncovered, exclude_areas=exclude_areas, include_areas=include_areas)


def synchronize_nist_csf_derived_scores(data: Dict[str, Any]) -> Dict[str, Any]:
    return _sync(NIST_CSF_SPEC, data)


__all__ = [
    "NistCsfConsistencyError",
    "NistCsfMissingCriticalDataError",
    "compute_nist_csf_confidence",
    "correlate_nist_csf_capability_vs_performance",
    "detect_nist_csf_fragile_heroics",
    "enforce_nist_csf_consistency_gate",
    "evaluate_nist_csf_operational_kpis",
    "extract_nist_csf_top_risks",
    "get_captured_organization_name",
    "has_any_captured_nist_csf_data",
    "has_captured_value",
    "prune_uncovered_nist_csf_areas",
    "resolve_nist_csf_benchmark_metadata",
    "suggest_nist_csf_rating",
    "summarize_nist_csf_dimension_bottlenecks",
    "synchronize_nist_csf_derived_scores",
    "validate_nist_csf_consistency",
    "validate_nist_csf_critical_data",
]
