import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.docgen.presentation import create_executive_deck
from process_interface.nist_csf.validation import NistCsfMissingCriticalDataError


class GenerateExecutiveDeckCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        fallback_name = args.get("process_name") or "NIST CSF 2.0 Cybersecurity Maturity Assessment"
        schema_type = args.get("schema_type") or "nist_csf"
        try:
            return create_executive_deck(fallback_name, schema_type=schema_type)
        except NistCsfMissingCriticalDataError as e:
            return f"ERROR: {e}"

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
