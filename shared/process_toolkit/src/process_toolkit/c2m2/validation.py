"""C2M2 v2.1 Validation, Confidence, Correlation & Objective Rating API."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from process_toolkit.cyber_maturity.validation import (
    CyberMaturityConsistencyError as C2M2ConsistencyError,
    CyberMaturityMissingCriticalDataError as C2M2MissingCriticalDataError,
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
from .taxonomy import C2M2_SPEC


def has_any_captured_c2m2_data(data: Optional[Dict[str, Any]]) -> bool:
    return _has_any(C2M2_SPEC, data)


def validate_c2m2_critical_data(data: Optional[Dict[str, Any]], artifact_label: str = "C2M2 artifact") -> None:
    _validate_critical(C2M2_SPEC, data, artifact_label=artifact_label)


def validate_c2m2_consistency(json_content: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from process_toolkit.schema.c2m2_json import load_master_c2m2_json
    return _validate_consistency(C2M2_SPEC, json_content if isinstance(json_content, dict) else load_master_c2m2_json())


def enforce_c2m2_consistency_gate(data: Dict[str, Any], *, artifact_label: str = "C2M2 artifact", strict: bool = True, auto_sync: bool = True) -> Dict[str, Any]:
    return _enforce_gate(C2M2_SPEC, data, artifact_label=artifact_label, strict=strict, auto_sync=auto_sync)


def summarize_c2m2_dimension_bottlenecks(json_content: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from process_toolkit.schema.c2m2_json import load_master_c2m2_json
    return _summarize_dims(C2M2_SPEC, json_content if isinstance(json_content, dict) else load_master_c2m2_json())


def suggest_c2m2_rating(json_content: Optional[Dict[str, Any]] = None, interview_notes: str = "") -> Dict[str, Any]:
    return _suggest(C2M2_SPEC, json_content=json_content, interview_notes=interview_notes)


def compute_c2m2_confidence(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return _compute_conf(C2M2_SPEC, data)


def evaluate_c2m2_operational_kpis(data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return _eval_kpis(C2M2_SPEC, data)


def correlate_c2m2_capability_vs_performance(data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return _correlate(C2M2_SPEC, data)


def detect_c2m2_fragile_heroics(data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return _detect_fh(C2M2_SPEC, data)


def extract_c2m2_top_risks(data: Optional[Dict[str, Any]], limit: int = 5) -> List[Dict[str, Any]]:
    return _extract_risks(C2M2_SPEC, data, limit=limit)


def resolve_c2m2_benchmark_metadata(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return _resolve_bmk(C2M2_SPEC, data)


def prune_uncovered_c2m2_areas(data: Dict[str, Any], *, filter_uncovered: bool = False, exclude_areas: Optional[List[str]] = None, include_areas: Optional[List[str]] = None) -> Dict[str, Any]:
    return _prune(C2M2_SPEC, data, filter_uncovered=filter_uncovered, exclude_areas=exclude_areas, include_areas=include_areas)


def synchronize_c2m2_derived_scores(data: Dict[str, Any]) -> Dict[str, Any]:
    return _sync(C2M2_SPEC, data)


__all__ = [
    "C2M2ConsistencyError",
    "C2M2MissingCriticalDataError",
    "compute_c2m2_confidence",
    "correlate_c2m2_capability_vs_performance",
    "detect_c2m2_fragile_heroics",
    "enforce_c2m2_consistency_gate",
    "evaluate_c2m2_operational_kpis",
    "extract_c2m2_top_risks",
    "get_captured_organization_name",
    "has_any_captured_c2m2_data",
    "has_captured_value",
    "prune_uncovered_c2m2_areas",
    "resolve_c2m2_benchmark_metadata",
    "suggest_c2m2_rating",
    "summarize_c2m2_dimension_bottlenecks",
    "synchronize_c2m2_derived_scores",
    "validate_c2m2_consistency",
    "validate_c2m2_critical_data",
]
