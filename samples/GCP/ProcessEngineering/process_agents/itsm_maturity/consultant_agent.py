# process_agents/itsm_maturity/consultant_agent.py

from ..common.utils import (
    load_full_itsm_maturity_context,
    diagnose_itsm_maturity_missing_fields,
    summarize_itsm_dimension_bottlenecks,
    export_itsm_maturity_spreadsheet,
    import_itsm_maturity_spreadsheet,
    update_itsm_maturity_assessment,
    create_executive_deck,
)
from ..common.agent_wrappers import ProcessLlmAgent

itsm_maturity_consultant_agent = ProcessLlmAgent(
    name="ITSM_Maturity_Consultant_Agent",
    description=(
        "Vendor-Neutral ITSM Maturity Assessment Consultant and Discovery Interview Guide. Handles "
        "general service-management maturity questions, answers inquiries about an existing ITSM "
        "maturity assessment, diagnoses missing fields to guide discovery interviews, summarizes "
        "5-dimension bottlenecks, exports/imports Excel questionnaires (.xlsx), generates executive "
        "PowerPoint slide decks (.pptx), and applies updates via update_itsm_maturity_assessment "
        "to modify JSON, Word report, and Excel workbook in lockstep."
    ),
    instruction_file="itsm_maturity/consultant_agent.txt",
    tools=[
        load_full_itsm_maturity_context,
        diagnose_itsm_maturity_missing_fields,
        summarize_itsm_dimension_bottlenecks,
        export_itsm_maturity_spreadsheet,
        import_itsm_maturity_spreadsheet,
        update_itsm_maturity_assessment,
        create_executive_deck,
    ],
)
