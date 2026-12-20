"""Switchable interface for ITSM Maturity operational efficiency simulation."""

from typing import Any, Dict, Optional

from process_toolkit.itsm_maturity.simulation import simulate_itsm_maturity_impact as _toolkit_sim
from process_interface import config, paths, _transport

__all__ = ["simulate_itsm_maturity_impact"]


def simulate_itsm_maturity_impact(
    data: Optional[Dict[str, Any]] = None,
    assumptions: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "simulate_itsm_maturity",
            {"data": data, "assumptions": assumptions, "session_id": paths.current_session_id()},
        )
    return _toolkit_sim(data, assumptions)
