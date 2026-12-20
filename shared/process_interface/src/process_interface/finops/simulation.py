"""Switchable interface for FinOps financial and savings simulation."""

from typing import Any, Dict, Optional

from process_toolkit.finops.simulation import simulate_finops_savings_and_risk as _toolkit_sim
from process_interface import config, paths, _transport

__all__ = ["simulate_finops_savings_and_risk"]


def simulate_finops_savings_and_risk(
    data: Optional[Dict[str, Any]] = None,
    assumptions: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "simulate_finops",
            {"data": data, "assumptions": assumptions, "session_id": paths.current_session_id()},
        )
    return _toolkit_sim(data, assumptions)
