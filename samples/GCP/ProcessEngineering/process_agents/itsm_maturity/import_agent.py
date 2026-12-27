# process_agents/itsm_maturity/import_agent.py

from google.adk.tools import AgentTool
from google.genai import types

from process_interface.assessment.agent_tools import restore_only

from ..common.utils import (
    inspect_itsm_maturity_directory_assets,
    load_directory_context,
    load_master_itsm_maturity_json,
    validate_itsm_maturity_json,
    persist_final_itsm_maturity_json,
    diagnose_itsm_maturity_missing_fields,
    import_itsm_maturity_spreadsheet,
    etl_merge_itsm_maturity_extractions,
)
from ..common.agent_wrappers import ProcessLlmAgent
from .chunk_extractor_agent import itsm_maturity_chunk_extractor_agent

itsm_maturity_import_agent = ProcessLlmAgent(
    name="ITSM_Maturity_Import_Agent",
    description=(
        "Multi-asset vendor-neutral ITSM maturity directory importer and ETL agent. Reads a directory "
        "containing heterogeneous source assets (.txt, .md, .csv ticket/change telemetry, .docx, "
        ".pptx, .pdf, .xls, .xlsx questionnaires, .json, etc.), extracts verifiable ITSM maturity "
        "data (using map-reduce chunk extraction for large directories), and ETL-merges everything "
        "into itsm_maturity_data.json without fabricating uncaptured domains."
    ),
    instruction_file="itsm_maturity/import_agent.txt",
    tools=[
        inspect_itsm_maturity_directory_assets,
        load_directory_context,
        load_master_itsm_maturity_json,
        import_itsm_maturity_spreadsheet,
        etl_merge_itsm_maturity_extractions,
        validate_itsm_maturity_json,
        restore_only(persist_final_itsm_maturity_json),
        diagnose_itsm_maturity_missing_fields,
        AgentTool(itsm_maturity_chunk_extractor_agent),
    ],
    generate_content_config=types.GenerateContentConfig(temperature=0.2, top_p=1),
)
