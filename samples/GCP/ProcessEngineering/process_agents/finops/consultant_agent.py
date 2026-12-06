# process_agents/finops/consultant_agent.py

from ..common.utils import (
    load_full_finops_context,
    diagnose_finops_missing_fields,
    summarize_finops_lens_bottlenecks,
    export_finops_assessment_spreadsheet,
    import_finops_assessment_spreadsheet,
    update_finops_assessment,
    create_executive_deck,
)
from ..common.agent_wrappers import ProcessLlmAgent

finops_consultant_agent = ProcessLlmAgent(
    name="FinOps_Consultant_Agent",
    description=(
        "FinOps Assessment Consultant and Interview Guide. Handles general FinOps/cloud economics "
        "questions, answers specific inquiries about an existing FinOps assessment, diagnoses "
        "missing fields in the target JSON state to guide the client with targeted interview questions, "
        "exports or imports FinOps questionnaire spreadsheets (.xlsx), generates executive PowerPoint "
        "slide decks (.pptx), and files update requests via update_finops_assessment to modify the FinOps "
        "JSON, Word report, and spreadsheet in lockstep."
    ),
    instruction_file="finops/consultant_agent.txt",
    tools=[
        load_full_finops_context,
        diagnose_finops_missing_fields,
        summarize_finops_lens_bottlenecks,
        export_finops_assessment_spreadsheet,
        import_finops_assessment_spreadsheet,
        update_finops_assessment,
        create_executive_deck,
    ],
)
