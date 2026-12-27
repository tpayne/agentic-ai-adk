import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.docgen.generation import create_standard_doc_from_file
from process_interface.run_lock import release_pipeline_lock, stop_pipeline_lock_heartbeat
from process_interface.schema.itsm_maturity_json import diagnose_itsm_maturity_missing_fields, load_master_itsm_maturity_json
from coded_tools.common.pipeline_lock import PIPELINE_LOCK_TOKEN_KEY
from coded_tools.common.saved_ratings import saved_ratings_note


class GenerateItsmMaturityDocumentCodedTool(CodedTool):
    """Generates the Vendor-Neutral ITSM Maturity Assessment Word document (.docx)
    from output/itsm_maturity_data.json and unconditionally releases the pipeline lock."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        token = sly_data.get(PIPELINE_LOCK_TOKEN_KEY)
        try:
            fallback_name = args.get("process_name") or "ITSM Maturity Assessment"
            result = create_standard_doc_from_file(fallback_name, schema_type="itsm_maturity")
            if str(result).startswith("ERROR"):
                return result
            return f"{result}{saved_ratings_note(diagnose_itsm_maturity_missing_fields(load_master_itsm_maturity_json()), 'practice domains')}"
        finally:
            stop_pipeline_lock_heartbeat(token)
            release_pipeline_lock(token)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
