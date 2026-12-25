import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.c2m2.simulation import simulate_c2m2_impact

_ASSUMPTION_ARGS = (
    "target_critical_vuln_patch_sla_pct",
    "target_mfa_coverage_pct",
    "target_edr_siem_coverage_pct",
    "target_backup_recovery_pass_pct",
)


class SimulateC2m2CodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return simulate_c2m2_impact(assumptions={k: args[k] for k in _ASSUMPTION_ARGS if args.get(k) is not None})

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
