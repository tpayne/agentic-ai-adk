# process_agents/finops/consultant_agent.py

from process_interface.assessment.agent_tools import saved_first

from ..common.utils import (
    load_master_finops_json,
    load_full_finops_context,
    diagnose_finops_missing_fields,
    summarize_finops_lens_bottlenecks,
    suggest_finops_maturity_rating,
    validate_finops_consistency,
    export_finops_assessment_spreadsheet,
    import_finops_assessment_spreadsheet,
    next_finops_assessment_question,
    record_finops_interview_response,
    update_finops_assessment,
    create_executive_deck,
    save_finops_baseline,
    list_finops_baselines,
    compare_finops_to_baseline,
    get_finops_confidence_report,
)
from ..common.agent_wrappers import ProcessLlmAgent

finops_consultant_agent = ProcessLlmAgent(
    name="FinOps_Consultant_Agent",
    description=(
        "Practical Cloud FinOps Consultant, Field Interview Guide, and Objective Maturity Rater. "
        "Crafts practical, conversational client interview kits (without assuming unknown cloud services), "
        "suggests objective Crawl/Walk/Run ratings from partial assessments or raw interview notes to "
        "triangulate against subjective self-ratings, drives optional turn-by-turn guided self-assessments "
        "(asking one question at a time, honoring 'Not known'/'N/A', and generating ratings + deliverables), "
        "diagnoses missing fields, explains 5-Lens bottlenecks, reports assessment confidence, "
        "assumptions, and evidence gaps with projected post-remediation confidence, "
        "exports or imports FinOps questionnaire spreadsheets (.xlsx), generates executive PowerPoint "
        "slide decks (.pptx), and updates JSON, Word report, and spreadsheet in lockstep."
    ),
    instruction_file="finops/consultant_agent.txt",
    tools=[
        load_full_finops_context,
        diagnose_finops_missing_fields,
        summarize_finops_lens_bottlenecks,
        suggest_finops_maturity_rating,
        saved_first(validate_finops_consistency, load_master_finops_json),
        export_finops_assessment_spreadsheet,
        import_finops_assessment_spreadsheet,
        next_finops_assessment_question,
        record_finops_interview_response,
        update_finops_assessment,
        create_executive_deck,
        save_finops_baseline,
        list_finops_baselines,
        compare_finops_to_baseline,
        get_finops_confidence_report,
    ],
)
