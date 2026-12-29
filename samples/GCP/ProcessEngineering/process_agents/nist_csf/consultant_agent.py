# process_agents/nist_csf/consultant_agent.py

from process_interface.assessment.agent_tools import saved_first

from ..common.utils import (
    load_master_nist_csf_json,
    load_full_nist_csf_context,
    diagnose_nist_csf_missing_fields,
    summarize_nist_csf_dimension_bottlenecks,
    suggest_nist_csf_rating,
    validate_nist_csf_consistency,
    export_nist_csf_spreadsheet,
    import_nist_csf_spreadsheet,
    next_nist_csf_assessment_question,
    record_nist_csf_interview_response,
    update_nist_csf_assessment,
    create_executive_deck,
    save_nist_csf_baseline,
    list_nist_csf_baselines,
    compare_nist_csf_to_baseline,
    get_nist_csf_confidence_report,
)
from ..common.agent_wrappers import ProcessLlmAgent

nist_csf_consultant_agent = ProcessLlmAgent(
    name="NIST_CSF_Consultant_Agent",
    description=(
        "Practical NIST CSF 2.0 Cybersecurity Consultant, Field Discovery Coach, and Objective Rater. "
        "Crafts evidence-probing CSF 2.0 interview kits, suggests objective Tier 1-4 ratings (with "
        "Fragile Heroics & Paper Compliance detection), drives turn-by-turn guided self-assessments, "
        "diagnoses missing functions, explains 5-Dimension bottlenecks, reports assessment confidence, "
        "assumptions, and evidence gaps with projected post-remediation confidence, manages assessment baselines, "
        "exports/imports Excel workbooks (.xlsx), generates executive decks (.pptx), and applies "
        "lockstep updates across JSON, Word, PowerPoint, and Excel."
    ),
    instruction_file="nist_csf/consultant_agent.txt",
    tools=[
        load_full_nist_csf_context,
        diagnose_nist_csf_missing_fields,
        summarize_nist_csf_dimension_bottlenecks,
        suggest_nist_csf_rating,
        saved_first(validate_nist_csf_consistency, load_master_nist_csf_json),
        export_nist_csf_spreadsheet,
        import_nist_csf_spreadsheet,
        next_nist_csf_assessment_question,
        record_nist_csf_interview_response,
        update_nist_csf_assessment,
        create_executive_deck,
        save_nist_csf_baseline,
        list_nist_csf_baselines,
        compare_nist_csf_to_baseline,
        get_nist_csf_confidence_report,
    ],
)
