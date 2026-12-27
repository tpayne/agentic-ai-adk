# process_agents/doc_generation_agent.py
#
# Generates a structured, ISO-formatted Word document from the master
# process or design-document JSON. Logic lives in
# process_toolkit.docgen.generation (shared with the neuro-san port) --
# this file is just the ADK agent wrapper.

import logging
from typing import Optional

from google.adk.tools.tool_context import ToolContext

from process_interface.assessment.saved_ratings import saved_ratings_note_for
from process_interface.docgen.generation import create_standard_doc_from_file as _shared_create_standard_doc_from_file
from process_interface.docgen.presentation import create_executive_deck as _shared_create_executive_deck
from process_interface.finops.validation import FinOpsMissingCriticalDataError
from process_interface.itsm_maturity.validation import ItsmMaturityMissingCriticalDataError
from process_interface.c2m2.validation import C2M2MissingCriticalDataError
from process_interface.nist_csf.validation import NistCsfMissingCriticalDataError

from .agent_wrappers import ProcessAgent
from .utils_agent import release_pipeline_lock_for_turn

logger = logging.getLogger("ProcessArchitect.DocGeneration")


def create_standard_doc_from_file(
    process_name: str = "Process",
    schema_type: Optional[str] = None,
    design_variant: Optional[str] = None,
    ea_variant: Optional[str] = None,
    tool_context: Optional[ToolContext] = None,
    togaf_variant: Optional[str] = None,
) -> str:
    """Same contract as process_toolkit.docgen.generation's own function of
    this name (kept here under the identical name so this module's own
    instruction file, which tells the LLM to call "create_standard_doc_from_file"
    by that exact name, keeps working unchanged) -- plus one addition: on
    success, releases the shared output/ directory's pipeline lock (see
    process_toolkit.run_lock).

    CONFIRMED AS A REAL BUG: this used to also call create_executive_deck
    explicitly right here, even though _shared_create_standard_doc_from_file
    already triggers it internally as a side effect -- every call built and
    saved the full pptx deck twice. The companion deck (.pptx) is still
    generated automatically; it just isn't triggered a second time here.
    """
    result = _shared_create_standard_doc_from_file(process_name, schema_type, design_variant, ea_variant if ea_variant is not None else togaf_variant)
    if isinstance(result, str) and result.startswith("SUCCESS:"):
        try:
            result += saved_ratings_note_for(schema_type)
        except Exception:  # the document is saved already
            logger.warning("Could not describe the saved %s ratings", schema_type, exc_info=True)
        release_pipeline_lock_for_turn(tool_context)
    return result


def create_executive_deck(
    process_name: str = "Process",
    schema_type: Optional[str] = None,
    tool_context: Optional[ToolContext] = None,
) -> str:
    """Generates an executive-ready PowerPoint presentation deck (.pptx)
    with native charts, KPI metric cards, and structured summary tables
    from the current session's analysis data. process_name is an optional fallback title."""
    try:
        return _shared_create_executive_deck(process_name=process_name, schema_type=schema_type)
    except (
        FinOpsMissingCriticalDataError,
        ItsmMaturityMissingCriticalDataError,
        C2M2MissingCriticalDataError,
        NistCsfMissingCriticalDataError,
    ) as e:
        return f"ERROR: {e}"


doc_generation_agent = ProcessAgent(
    name="Document_Generation_Agent",
    description="Generates a professional ISO-formatted Word document and companion executive PowerPoint deck (.pptx) from normalized JSON.",
    instruction_file="common/doc_generation_agent.txt",
    tools=[create_standard_doc_from_file, create_executive_deck],
)

if __name__ == "__main__":
    import sys

    # Allow: python -m process_agents.doc_generation_agent <path>
    if len(sys.argv) > 1:
        input_path = sys.argv[1]
    else:
        from process_interface import paths as toolkit_paths

        input_path = toolkit_paths.output_path("process_data.json")

    try:
        result = _shared_create_standard_doc_from_file(input_path)
        print(result)
    except Exception as e:
        print(f"ERROR during document generation: {e}")
        raise
