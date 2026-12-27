# process_agents/finops/import_agent.py

from google.adk.tools import AgentTool
from google.genai import types

from process_interface.assessment.agent_tools import restore_only

from ..common.utils import (
    inspect_finops_directory_assets,
    load_directory_context,
    load_master_finops_json,
    validate_finops_json,
    persist_final_finops_json,
    diagnose_finops_missing_fields,
    import_finops_assessment_spreadsheet,
    etl_merge_finops_extractions,
)
from ..common.agent_wrappers import ProcessLlmAgent
from .chunk_extractor_agent import finops_chunk_extractor_agent

finops_import_agent = ProcessLlmAgent(
    name="FinOps_Import_Agent",
    description=(
        "Multi-asset FinOps directory importer and ETL agent. Reads a directory containing one or "
        "many supported source assets (.txt, .md, .csv, .docx, .pptx, .pdf, .eml, .msg, .xls, "
        ".xlsx, .xml, .json, .vsdx, .vsdm, plus images [.png/.jpg/.jpeg/.gif/.webp/.bmp/.tiff] -- "
        "including baseline self-assessments, billing/FOCUS CSV exports, FinOps questionnaire "
        "spreadsheets, executive decks, and architecture notes), extracts verifiable FinOps data "
        "(using map-reduce chunk extraction for large directories), and ETL-merges everything into "
        "the structured finops_data.json schema without fabricating uncaptured domains."
    ),
    instruction_file="finops/import_agent.txt",
    tools=[
        inspect_finops_directory_assets,
        load_directory_context,
        load_master_finops_json,
        import_finops_assessment_spreadsheet,
        etl_merge_finops_extractions,
        validate_finops_json,
        restore_only(persist_final_finops_json),
        diagnose_finops_missing_fields,
        AgentTool(finops_chunk_extractor_agent),
    ],
    generate_content_config=types.GenerateContentConfig(temperature=0.2, top_p=1),
)
