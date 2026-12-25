"""NIST CSF 2.0 Quantitative Risk-Reduction & SOC Efficiency Simulator API."""

from __future__ import annotations

from typing import Any, Dict, Optional

from process_toolkit.cyber_maturity.simulation import (
    DEFAULT_CYBER_ASSUMPTIONS as DEFAULT_ASSUMPTIONS,
    format_benefit_range,
    simulate_cyber_impact as _simulate,
)
from .taxonomy import NIST_CSF_SPEC


def simulate_nist_csf_impact(
    data: Optional[Dict[str, Any]] = None,
    assumptions: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return _simulate(NIST_CSF_SPEC, data=data, assumptions=assumptions)


__all__ = ["DEFAULT_ASSUMPTIONS", "format_benefit_range", "simulate_nist_csf_impact"]
