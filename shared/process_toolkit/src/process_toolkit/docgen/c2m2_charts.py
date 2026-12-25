"""C2M2 v2.1 Matplotlib Chart Bundle Wrapper."""

from __future__ import annotations

from typing import Any, Dict, Optional

from process_toolkit.c2m2.taxonomy import C2M2_SPEC
from process_toolkit.cyber_maturity.charts import (
    clear_cyber_chart_cache as clear_c2m2_chart_cache,
    generate_chart_bundle as _gen,
    has_inherited_ratings,
    resolve_profile as _resolve,
)


def resolve_c2m2_profile(data: Dict[str, Any]) -> Dict[str, Any]:
    return _resolve(C2M2_SPEC, data)


def generate_c2m2_chart_bundle(data: Dict[str, Any], out_dir: Optional[str] = None) -> Dict[str, Any]:
    return _gen(C2M2_SPEC, data, out_dir=out_dir)


__all__ = ["clear_c2m2_chart_cache", "generate_c2m2_chart_bundle", "has_inherited_ratings", "resolve_c2m2_profile"]
