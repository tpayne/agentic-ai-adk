import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.assessment.agent_tools import restore_only
from process_interface.schema.finops_json import persist_final_finops_json

from coded_tools.finops.finops_json_tool import (
    LoadMasterFinopsJsonCodedTool,
    ValidateFinopsJsonCodedTool,
    DiagnoseFinopsMissingFieldsCodedTool,
)


class PersistFinalFinopsJsonCodedTool(CodedTool):
    """Restores a saved assessment. An import itself is saved by the merge, with all its checks."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return restore_only(persist_final_finops_json)(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


__all__ = [
    "LoadMasterFinopsJsonCodedTool",
    "PersistFinalFinopsJsonCodedTool",
    "ValidateFinopsJsonCodedTool",
    "DiagnoseFinopsMissingFieldsCodedTool",
]
