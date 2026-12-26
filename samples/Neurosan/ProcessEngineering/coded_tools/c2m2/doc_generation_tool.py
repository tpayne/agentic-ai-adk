import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.docgen.generation import create_standard_doc_from_file
from process_interface.run_lock import release_pipeline_lock, stop_pipeline_lock_heartbeat
from process_interface.schema.c2m2_json import diagnose_c2m2_missing_fields, load_master_c2m2_json
from coded_tools.common.pipeline_lock import PIPELINE_LOCK_TOKEN_KEY
from coded_tools.common.saved_ratings import saved_ratings_note


class GenerateC2m2DocumentCodedTool(CodedTool):
    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        token = sly_data.get(PIPELINE_LOCK_TOKEN_KEY)
        try:
            fallback_name = args.get("process_name") or "C2M2 v2.1 Cybersecurity Maturity Assessment"
            result = create_standard_doc_from_file(fallback_name, schema_type="c2m2")
            if str(result).startswith("ERROR"):
                return result
            return f"{result}{saved_ratings_note(diagnose_c2m2_missing_fields(load_master_c2m2_json()), 'practice objectives')}"
        finally:
            stop_pipeline_lock_heartbeat(token)
            release_pipeline_lock(token)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
