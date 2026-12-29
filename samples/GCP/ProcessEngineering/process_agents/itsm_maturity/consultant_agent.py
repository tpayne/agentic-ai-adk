# process_agents/itsm_maturity/consultant_agent.py

from process_interface.assessment.agent_tools import saved_first

from ..common.utils import (
    load_master_itsm_maturity_json,
    load_full_itsm_maturity_context,
    diagnose_itsm_maturity_missing_fields,
    summarize_itsm_dimension_bottlenecks,
    suggest_itsm_maturity_rating,
    validate_itsm_maturity_consistency,
    export_itsm_maturity_spreadsheet,
    import_itsm_maturity_spreadsheet,
    next_itsm_maturity_assessment_question,
    record_itsm_maturity_interview_response,
    update_itsm_maturity_assessment,
    create_executive_deck,
    save_itsm_maturity_baseline,
    list_itsm_maturity_baselines,
    compare_itsm_maturity_to_baseline,
    get_itsm_maturity_confidence_report,
)
from ..common.agent_wrappers import ProcessLlmAgent

itsm_maturity_consultant_agent = ProcessLlmAgent(
    name="ITSM_Maturity_Consultant_Agent",
    description=(
        "Practical Vendor-Neutral ITSM Maturity Consultant, Field Discovery Guide, and Objective Rater. "
        "Crafts practical, evidence-probing ITSM interview kits, suggests objective Initial-to-Optimizing "
        "ratings (with Fragile Heroics detection) from partial assessments or raw interview notes to "
        "compare against subjective self-ratings, drives optional turn-by-turn guided self-assessments "
        "(asking one question at a time, honoring 'Not known'/'N/A', and generating ratings + deliverables), "
        "diagnoses missing fields, summarizes 5-Dimension bottlenecks, reports assessment confidence, "
        "assumptions, and evidence gaps with projected post-remediation confidence, "
        "exports/imports Excel questionnaires (.xlsx), generates executive PowerPoint "
        "slide decks (.pptx), and applies lockstep updates across JSON, Word, and Excel."
    ),
    instruction_file="itsm_maturity/consultant_agent.txt",
    tools=[
        load_full_itsm_maturity_context,
        diagnose_itsm_maturity_missing_fields,
        summarize_itsm_dimension_bottlenecks,
        suggest_itsm_maturity_rating,
        saved_first(validate_itsm_maturity_consistency, load_master_itsm_maturity_json),
        export_itsm_maturity_spreadsheet,
        import_itsm_maturity_spreadsheet,
        next_itsm_maturity_assessment_question,
        record_itsm_maturity_interview_response,
        update_itsm_maturity_assessment,
        create_executive_deck,
        save_itsm_maturity_baseline,
        list_itsm_maturity_baselines,
        compare_itsm_maturity_to_baseline,
        get_itsm_maturity_confidence_report,
    ],
)
