import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.docgen.presentation import create_executive_deck
from process_interface.finops.validation import FinOpsMissingCriticalDataError


class GenerateExecutiveDeckCodedTool(CodedTool):
    """Generates an executive-ready PowerPoint presentation deck (.pptx)
    with native charts, KPI metric cards, and structured summary tables
    from the current session's analysis data.
    Takes optional "process_name" and "schema_type".
    """

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        fallback_name = args.get("process_name") or "Process"
        schema_type = args.get("schema_type")
        try:
            return create_executive_deck(fallback_name, schema_type=schema_type)
        except FinOpsMissingCriticalDataError as e:
            return f"ERROR: {e}"

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
