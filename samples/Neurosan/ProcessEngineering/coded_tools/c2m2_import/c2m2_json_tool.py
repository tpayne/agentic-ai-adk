import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.assessment.agent_tools import restore_only
from process_interface.schema.c2m2_json import persist_final_c2m2_json

from coded_tools.c2m2.c2m2_json_tool import *  # noqa: F401,F403


class PersistFinalC2m2JsonCodedTool(CodedTool):
    """Restores a saved assessment. An import itself is saved by the merge, with all its checks."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return restore_only(persist_final_c2m2_json)(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
