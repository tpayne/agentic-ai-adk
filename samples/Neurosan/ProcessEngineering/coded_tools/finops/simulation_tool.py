import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.finops.simulation import simulate_finops_savings_and_risk

_ASSUMPTION_ARGS = (
    "target_commitment_coverage_pct",
    "blended_commitment_discount_pct",
    "compute_pool_share_pct",
    "workload_recapture_pct",
)


class SimulateFinopsSavingsCodedTool(CodedTool):
    """Runs the FinOps financial optimization and savings simulation
    over the current FinOps assessment (rate optimization sensitivity,
    workload waste elimination, 12-month spend trajectory, and ROI)."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return simulate_finops_savings_and_risk(assumptions={k: args[k] for k in _ASSUMPTION_ARGS if args.get(k) is not None})

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
