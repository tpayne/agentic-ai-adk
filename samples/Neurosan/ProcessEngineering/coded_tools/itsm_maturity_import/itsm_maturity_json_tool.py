import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.assessment.agent_tools import restore_only
from process_interface.schema.itsm_maturity_json import persist_final_itsm_maturity_json

from coded_tools.itsm_maturity.itsm_maturity_json_tool import (
    LoadMasterItsmMaturityJsonCodedTool,
    ValidateItsmMaturityJsonCodedTool,
    DiagnoseItsmMaturityMissingFieldsCodedTool,
)


class PersistFinalItsmMaturityJsonCodedTool(CodedTool):
    """Restores a saved assessment. An import itself is saved by the merge, with all its checks."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return restore_only(persist_final_itsm_maturity_json)(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


__all__ = [
    "LoadMasterItsmMaturityJsonCodedTool",
    "ValidateItsmMaturityJsonCodedTool",
    "PersistFinalItsmMaturityJsonCodedTool",
    "DiagnoseItsmMaturityMissingFieldsCodedTool",
]
