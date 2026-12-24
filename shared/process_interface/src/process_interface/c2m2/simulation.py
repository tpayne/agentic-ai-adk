"""Switchable interface for C2M2 risk-reduction & SOC efficiency simulation."""

from typing import Any, Dict, Optional

from process_toolkit.c2m2.simulation import simulate_c2m2_impact as _toolkit_sim
from process_interface import config, paths, _transport

__all__ = ["simulate_c2m2_impact"]


def simulate_c2m2_impact(
    data: Optional[Dict[str, Any]] = None,
    assumptions: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "simulate_c2m2",
            {"data": data, "assumptions": assumptions, "session_id": paths.current_session_id()},
        )
    return _toolkit_sim(data, assumptions)
