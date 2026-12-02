# process_agents/finops/import_agent.py

from ..common.utils import (
    load_directory_context,
    load_master_finops_json,
    validate_finops_json,
    persist_final_finops_json,
    import_finops_assessment_spreadsheet,
)
from ..common.agent_wrappers import ProcessLlmAgent

finops_import_agent = ProcessLlmAgent(
    name="FinOps_Import_Agent",
    description=(
        "Reads a directory of source files (.csv, .xlsx, .json, .txt, .md, .docx, .pdf, billing reports, "
        "cloud architecture notes, or populated FinOps questionnaire spreadsheets) that contain cloud financial "
        "management information, and extracts their content directly into this toolkit's structured FinOps JSON schema."
    ),
    instruction_file="finops/import_agent.txt",
    tools=[
        load_directory_context,
        load_master_finops_json,
        validate_finops_json,
        persist_final_finops_json,
        import_finops_assessment_spreadsheet,
    ],
)
