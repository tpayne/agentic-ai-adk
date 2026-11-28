# process_agents/finops/consultant_agent.py

from ..common.utils import (
    load_full_finops_context,
    diagnose_finops_missing_fields,
    export_finops_assessment_spreadsheet,
    import_finops_assessment_spreadsheet,
)
from ..common.agent_wrappers import ProcessLlmAgent

finops_consultant_agent = ProcessLlmAgent(
    name="FinOps_Consultant_Agent",
    description=(
        "FinOps Assessment Consultant and Interview Guide. Handles general FinOps/cloud economics "
        "questions, answers specific inquiries about an existing FinOps assessment, diagnoses "
        "missing fields in the target JSON state to guide the client with targeted interview questions, "
        "and exports or imports FinOps questionnaire spreadsheets (.xlsx)."
    ),
    instruction_file="finops/consultant_agent.txt",
    tools=[
        load_full_finops_context,
        diagnose_finops_missing_fields,
        export_finops_assessment_spreadsheet,
        import_finops_assessment_spreadsheet,
    ],
)
