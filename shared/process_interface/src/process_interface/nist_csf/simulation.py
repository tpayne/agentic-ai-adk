"""Switchable interface for NIST CSF 2.0 risk-reduction & SOC efficiency simulation."""

from typing import Any, Dict, Optional

from process_toolkit.nist_csf.simulation import simulate_nist_csf_impact as _toolkit_sim
from process_interface import config, paths, _transport

__all__ = ["simulate_nist_csf_impact"]


def simulate_nist_csf_impact(
    data: Optional[Dict[str, Any]] = None,
    assumptions: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if config.is_mcp_mode():
        return _transport.call(
            "simulate_nist_csf",
            {"data": data, "assumptions": assumptions, "session_id": paths.current_session_id()},
        )
    return _toolkit_sim(data, assumptions)
