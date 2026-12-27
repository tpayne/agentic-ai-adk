# process_agents/c2m2/import_agent.py

from google.adk.tools import AgentTool
from google.genai import types

from process_interface.assessment.agent_tools import restore_only

from ..common.utils import (
    inspect_c2m2_directory_assets,
    load_directory_context,
    load_master_c2m2_json,
    validate_c2m2_json,
    persist_final_c2m2_json,
    diagnose_c2m2_missing_fields,
    import_c2m2_spreadsheet,
    etl_merge_c2m2_extractions,
)
from ..common.agent_wrappers import ProcessLlmAgent
from .chunk_extractor_agent import c2m2_chunk_extractor_agent

c2m2_import_agent = ProcessLlmAgent(
    name="C2M2_Import_Agent",
    description=(
        "Multi-asset C2M2 v2.1 cybersecurity directory importer and ETL agent. Reads heterogeneous "
        "source assets (.txt, .md, .csv vuln/SOC/IAM telemetry, .docx, .pptx, .pdf, .xlsx questionnaires, "
        ".json), extracts verifiable C2M2 data via map-reduce chunking, and ETL-merges everything into "
        "c2m2_data.json without fabricating uncaptured domains."
    ),
    instruction_file="c2m2/import_agent.txt",
    tools=[
        inspect_c2m2_directory_assets,
        load_directory_context,
        load_master_c2m2_json,
        import_c2m2_spreadsheet,
        etl_merge_c2m2_extractions,
        validate_c2m2_json,
        restore_only(persist_final_c2m2_json),
        diagnose_c2m2_missing_fields,
        AgentTool(c2m2_chunk_extractor_agent),
    ],
    generate_content_config=types.GenerateContentConfig(temperature=0.2, top_p=1),
)
