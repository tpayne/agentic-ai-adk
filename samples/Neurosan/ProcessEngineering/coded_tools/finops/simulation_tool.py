import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.finops.simulation import simulate_finops_savings_and_risk


class SimulateFinopsSavingsCodedTool(CodedTool):
    """Runs the FinOps financial optimization and savings simulation
    over the current FinOps assessment (rate optimization sensitivity,
    workload waste elimination, 12-month spend trajectory, and ROI)."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return simulate_finops_savings_and_risk()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
