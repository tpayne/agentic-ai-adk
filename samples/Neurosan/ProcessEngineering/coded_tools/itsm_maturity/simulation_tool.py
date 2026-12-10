import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.itsm_maturity.simulation import simulate_itsm_maturity_impact


class SimulateItsmMaturityCodedTool(CodedTool):
    """Runs the 12-month ITSM operational efficiency simulation over the current baseline."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return simulate_itsm_maturity_impact()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
