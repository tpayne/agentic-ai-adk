"""NIST CSF 2.0 Configurable Weighting API."""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

from process_toolkit.cyber_maturity.weights import (
    apply_weight_updates as _apply,
    compute_weighted_average,
    format_domain_weights_note as _fmt,
    resolve_weights as _resolve,
)
from .taxonomy import NIST_CSF_SPEC, NIST_CSF_WEIGHTING_PRESETS as WEIGHTING_PRESETS


def resolve_weights(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _resolve(NIST_CSF_SPEC, data)


def apply_weight_updates(
    data: Dict[str, Any],
    *,
    preset: Optional[str] = None,
    domain_updates: Optional[Mapping[str, float]] = None,
    practice_updates: Optional[Mapping[str, float]] = None,
    scorecard_updates: Optional[Mapping[str, float]] = None,
    rationale: Optional[str] = None,
) -> Dict[str, Any]:
    return _apply(
        NIST_CSF_SPEC,
        data,
        preset=preset,
        domain_updates=domain_updates,
        practice_updates=practice_updates,
        scorecard_updates=scorecard_updates,
        rationale=rationale,
    )


def format_domain_weights_note(weights: Mapping[str, Any]) -> str:
    return _fmt(NIST_CSF_SPEC, weights)


__all__ = ["WEIGHTING_PRESETS", "apply_weight_updates", "compute_weighted_average", "format_domain_weights_note", "resolve_weights"]
