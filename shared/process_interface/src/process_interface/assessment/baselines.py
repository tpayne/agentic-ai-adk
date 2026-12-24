"""Switchable interface for saving and comparing FinOps, ITSM maturity, C2M2 and NIST CSF 2.0 assessment baselines."""

from typing import Any, Dict

from process_toolkit.assessment.baselines import (
    compare_assessment_to_baseline as _toolkit_compare,
    list_assessment_baselines as _toolkit_list,
    save_assessment_baseline as _toolkit_save,
)
from process_interface import config, paths, _transport

__all__ = [
    "compare_assessment_to_baseline",
    "list_assessment_baselines",
    "save_assessment_baseline",
]


def save_assessment_baseline(schema_type: str, label: str = "") -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "save_assessment_baseline",
            {"schema_type": schema_type, "label": label, "session_id": paths.current_session_id()},
        )
    return _toolkit_save(schema_type, label)


def list_assessment_baselines(schema_type: str) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "list_assessment_baselines",
            {"schema_type": schema_type, "session_id": paths.current_session_id()},
        )
    return _toolkit_list(schema_type)


def compare_assessment_to_baseline(schema_type: str, baseline_id: str = "") -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "compare_assessment_to_baseline",
            {"schema_type": schema_type, "baseline_id": baseline_id, "session_id": paths.current_session_id()},
        )
    return _toolkit_compare(schema_type, baseline_id)
