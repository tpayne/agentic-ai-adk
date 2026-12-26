"""Standalone "regenerate just the document" support -- developed in
tandem with the ADK port's own Create_Doc_Agent
(process_agents/common/doc_creation_agent.py): re-render the flow diagram
and final Word document from whatever process/design JSON is ALREADY
saved on disk, with no re-analysis, no design regeneration, and no
compliance/simulation review.

Unlike coded_tools/process/doc_generation_tool.py and
coded_tools/design/doc_generation_tool.py -- which each hardcode their own
schema_type since they only ever run inside their own network's pipeline,
where the domain is already known -- this one accepts an optional
caller-supplied schema_type (Regenerate_Document_Agent passes it when the
user's own request names a domain, e.g. "regenerate the DESIGN
document"). Only when the request is genuinely generic ("regenerate the
document") does this fall through to schema_type=None, so
create_standard_doc_from_file auto-detects which JSON file is actually on
disk (process_toolkit.schema.process_json.detect_schema_type_from_disk) --
correct only when at most one of process_data.json/design_data.json
exists, since that auto-detect always resolves to "process" whenever both
do (confirmed directly: a generic regenerate request against an output/
directory holding both files silently regenerated the process document
even when the user's immediately preceding turns were all about the
design document).
"""

import asyncio
import os
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface import paths
from process_interface.docgen.generation import create_standard_doc_from_file
from process_interface.run_lock import release_pipeline_lock, stop_pipeline_lock_heartbeat
from coded_tools.common.pipeline_lock import PIPELINE_LOCK_TOKEN_KEY


class RegenerateDocumentCodedTool(CodedTool):
    """Regenerates the final Word document from whichever process/design
    JSON is already saved on disk. "process_name" is an optional fallback
    title -- the saved JSON's own name/title field takes precedence. Pass
    {"schema_type": "process"|"design"} when the caller already knows
    which one the user asked for; omit it to auto-detect from whichever
    file is actually on disk -- correct only when at most one of the two
    exists, since the auto-detect fallback always resolves to "process"
    whenever both do. Returns "ERROR: ..." (containing "No such file") if
    the resolved file doesn't exist yet -- there is nothing to regenerate.

    "design_variant" ("hld"|"lld"|"both", default "both") is only
    meaningful when schema_type is (or resolves to) "design" -- harmless/
    ignored otherwise. Selects which of the two separate design documents
    to regenerate (see process_toolkit.docgen.generation's own
    _build_design_documents). "ea_variant" ("vision"|"definition"|
    "both", default "both") is the same idea for schema_type="enterprise_architecture" --
    see _build_ea_documents."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        # Unconditional release in `finally`, even though this tool's own
        # network normally never acquires a lock in the first place
        # (release_pipeline_lock(None)/stop_pipeline_lock_heartbeat(None)
        # are documented safe no-ops) -- matches every other pipeline's
        # own finalize-tool fix (see design/doc_generation_tool.py's
        # docstring for the confirmed stuck-lock bug a success-only
        # release caused) rather than relying on this tool being the one
        # exception to the rule.
        token = sly_data.get(PIPELINE_LOCK_TOKEN_KEY)
        try:
            name = args.get("process_name") or "Process"
            result = create_standard_doc_from_file(
                name, schema_type=args.get("schema_type"), design_variant=args.get("design_variant"),
                ea_variant=args.get("ea_variant") or args.get("togaf_variant"),
            )
            if args.get("schema_type") in ("c2m2", "nist_csf") and isinstance(result, str) and not result.startswith("ERROR"):
                # The agent repeats what it is given, and a full disk path means nothing to the user.
                result = result.replace(os.path.join(os.path.abspath(paths.output_path("")), ""), "").replace(paths.output_path(""), "")
            return result
        finally:
            stop_pipeline_lock_heartbeat(token)
            release_pipeline_lock(token)

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
