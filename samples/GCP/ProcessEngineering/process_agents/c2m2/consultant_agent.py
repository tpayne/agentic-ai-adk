# process_agents/c2m2/consultant_agent.py

from process_interface.assessment.agent_tools import saved_first

from ..common.utils import (
    load_master_c2m2_json,
    load_full_c2m2_context,
    diagnose_c2m2_missing_fields,
    summarize_c2m2_dimension_bottlenecks,
    suggest_c2m2_rating,
    validate_c2m2_consistency,
    export_c2m2_spreadsheet,
    import_c2m2_spreadsheet,
    next_c2m2_assessment_question,
    record_c2m2_interview_response,
    update_c2m2_assessment,
    create_executive_deck,
    save_c2m2_baseline,
    list_c2m2_baselines,
    compare_c2m2_to_baseline,
    get_c2m2_confidence_report,
)
from ..common.agent_wrappers import ProcessLlmAgent

c2m2_consultant_agent = ProcessLlmAgent(
    name="C2M2_Consultant_Agent",
    description=(
        "Practical C2M2 v2.1 Cybersecurity Consultant, Field Discovery Coach, and Objective Rater. "
        "Crafts evidence-probing C2M2 interview kits, suggests objective MIL0-MIL3 ratings (with "
        "Fragile Heroics & Paper Compliance detection), drives turn-by-turn guided self-assessments, "
        "diagnoses missing domains, explains 5-Dimension bottlenecks, reports assessment confidence, "
        "assumptions, and evidence gaps with projected post-remediation confidence, manages assessment baselines, "
        "exports/imports Excel workbooks (.xlsx), generates executive decks (.pptx), and applies "
        "lockstep updates across JSON, Word, PowerPoint, and Excel."
    ),
    instruction_file="c2m2/consultant_agent.txt",
    tools=[
        load_full_c2m2_context,
        diagnose_c2m2_missing_fields,
        summarize_c2m2_dimension_bottlenecks,
        suggest_c2m2_rating,
        saved_first(validate_c2m2_consistency, load_master_c2m2_json),
        export_c2m2_spreadsheet,
        import_c2m2_spreadsheet,
        next_c2m2_assessment_question,
        record_c2m2_interview_response,
        update_c2m2_assessment,
        create_executive_deck,
        save_c2m2_baseline,
        list_c2m2_baselines,
        compare_c2m2_to_baseline,
        get_c2m2_confidence_report,
    ],
)
