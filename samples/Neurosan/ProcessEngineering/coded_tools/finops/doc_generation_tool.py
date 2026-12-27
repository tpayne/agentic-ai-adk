import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.docgen.generation import create_standard_doc_from_file
from process_interface.run_lock import release_pipeline_lock, stop_pipeline_lock_heartbeat
from process_interface.schema.finops_json import diagnose_finops_missing_fields, load_master_finops_json
from coded_tools.common.pipeline_lock import PIPELINE_LOCK_TOKEN_KEY
from coded_tools.common.saved_ratings import saved_ratings_note


class GenerateFinopsDocumentCodedTool(CodedTool):
    """Generates the FinOps assessment Word document from the current
    FinOps JSON. "process_name" is an optional fallback title -- the FinOps JSON's
    own document_metadata.title/organization_name takes precedence.

    This is finops.hocon's own genuine last step (reset_loop_state ->
    generate/review loop -> THIS) -- releases the shared output/
    directory's pipeline lock UNCONDITIONALLY, success or failure, in a
    `finally` block."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        token = sly_data.get(PIPELINE_LOCK_TOKEN_KEY)
        try:
            fallback_name = args.get("process_name") or "FinOps Assessment"
            result = create_standard_doc_from_file(fallback_name, schema_type="finops")
            if str(result).startswith("ERROR"):
                return result
            return f"{result}{saved_ratings_note(diagnose_finops_missing_fields(load_master_finops_json()), 'capability domains')}"
        finally:
            stop_pipeline_lock_heartbeat(token)
            release_pipeline_lock(token)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
