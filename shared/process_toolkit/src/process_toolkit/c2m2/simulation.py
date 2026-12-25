"""C2M2 v2.1 Quantitative Risk-Reduction & SOC Efficiency Simulator API."""

from __future__ import annotations

from typing import Any, Dict, Optional

from process_toolkit.cyber_maturity.simulation import (
    DEFAULT_CYBER_ASSUMPTIONS as DEFAULT_ASSUMPTIONS,
    format_benefit_range,
    simulate_cyber_impact as _simulate,
)
from .taxonomy import C2M2_SPEC


def simulate_c2m2_impact(
    data: Optional[Dict[str, Any]] = None,
    assumptions: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return _simulate(C2M2_SPEC, data=data, assumptions=assumptions)


__all__ = ["DEFAULT_ASSUMPTIONS", "format_benefit_range", "simulate_c2m2_impact"]
