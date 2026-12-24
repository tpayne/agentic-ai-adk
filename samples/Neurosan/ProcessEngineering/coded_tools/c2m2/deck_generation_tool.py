import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.docgen.presentation import create_executive_deck
from process_interface.c2m2.validation import C2M2MissingCriticalDataError


class GenerateExecutiveDeckCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        fallback_name = args.get("process_name") or "C2M2 v2.1 Cybersecurity Maturity Assessment"
        schema_type = args.get("schema_type") or "c2m2"
        try:
            return create_executive_deck(fallback_name, schema_type=schema_type)
        except C2M2MissingCriticalDataError as e:
            return f"ERROR: {e}"

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
