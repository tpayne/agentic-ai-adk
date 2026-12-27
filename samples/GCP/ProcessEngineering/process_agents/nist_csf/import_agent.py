# process_agents/nist_csf/import_agent.py

from google.adk.tools import AgentTool
from google.genai import types

from process_interface.assessment.agent_tools import restore_only

from ..common.utils import (
    inspect_nist_csf_directory_assets,
    load_directory_context,
    load_master_nist_csf_json,
    validate_nist_csf_json,
    persist_final_nist_csf_json,
    diagnose_nist_csf_missing_fields,
    import_nist_csf_spreadsheet,
    etl_merge_nist_csf_extractions,
)
from ..common.agent_wrappers import ProcessLlmAgent
from .chunk_extractor_agent import nist_csf_chunk_extractor_agent

nist_csf_import_agent = ProcessLlmAgent(
    name="NIST_CSF_Import_Agent",
    description=(
        "Multi-asset NIST CSF 2.0 cybersecurity directory importer and ETL agent. Reads heterogeneous "
        "source assets (.txt, .md, .csv vuln/SOC/IAM telemetry, .docx, .pptx, .pdf, .xlsx questionnaires, "
        ".json), extracts verifiable CSF 2.0 data via map-reduce chunking, and ETL-merges everything into "
        "nist_csf_data.json without fabricating uncaptured functions."
    ),
    instruction_file="nist_csf/import_agent.txt",
    tools=[
        inspect_nist_csf_directory_assets,
        load_directory_context,
        load_master_nist_csf_json,
        import_nist_csf_spreadsheet,
        etl_merge_nist_csf_extractions,
        validate_nist_csf_json,
        restore_only(persist_final_nist_csf_json),
        diagnose_nist_csf_missing_fields,
        AgentTool(nist_csf_chunk_extractor_agent),
    ],
    generate_content_config=types.GenerateContentConfig(temperature=0.2, top_p=1),
)
