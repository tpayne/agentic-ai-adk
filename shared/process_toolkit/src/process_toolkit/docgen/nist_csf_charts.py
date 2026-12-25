"""NIST CSF 2.0 Matplotlib Chart Bundle Wrapper."""

from __future__ import annotations

from typing import Any, Dict, Optional

from process_toolkit.cyber_maturity.charts import (
    clear_cyber_chart_cache as clear_nist_csf_chart_cache,
    generate_chart_bundle as _gen,
    has_inherited_ratings,
    resolve_profile as _resolve,
)
from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC


def resolve_nist_csf_profile(data: Dict[str, Any]) -> Dict[str, Any]:
    return _resolve(NIST_CSF_SPEC, data)


def generate_nist_csf_chart_bundle(data: Dict[str, Any], out_dir: Optional[str] = None) -> Dict[str, Any]:
    return _gen(NIST_CSF_SPEC, data, out_dir=out_dir)


__all__ = ["clear_nist_csf_chart_cache", "generate_nist_csf_chart_bundle", "has_inherited_ratings", "resolve_nist_csf_profile"]
