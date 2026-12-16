"""End-to-end tests for the optional FinOps guided turn-by-turn self-assessment engine."""

import os

from process_toolkit import paths
from process_toolkit.finops.interview import (
    _matches_scope,
    _normalize_scope_text,
    FINOPS_INTERVIEW_STEPS,
    next_finops_assessment_question,
    record_finops_interview_response,
)
from process_toolkit.schema.finops_json import load_master_finops_json, persist_final_finops_json, load_finops_template


def test_finops_guided_self_assessment_full_journey_with_not_known_na_and_finalize(tmp_path):
    old_out = paths.OUTPUT_DIR
    paths.OUTPUT_DIR = str(tmp_path)
    try:
        # 1. Start a scoped partial guided interview (Rate Optimization, Cost Allocation, Sustainability)
        s0 = record_finops_interview_response(
            response_status="start",
            organization_name="Northwind Retail Cloud",
            scope_areas=["cost_allocation", "rate_optimization", "sustainability"],
            answer_text="Annual cloud spend of $6,500,000 on Azure",
        )
        assert s0["action"] == "STARTED"
        assert s0["status"] == "ASK_NEXT"
        assert s0["mode"] == "partial"
        assert s0["next_question"]["step_id"] == "cost_allocation"

        # 2. SME answers Cost Allocation honestly
        s1 = record_finops_interview_response(
            step_id="cost_allocation",
            response_status="answered",
            answer_text="Cost allocation is 78% via Azure tags; shared services split monthly.",
        )
        assert s1["action"] == "RECORDED"
        assert s1["status"] == "ASK_NEXT"
        assert s1["next_question"]["step_id"] == "rate_optimization"

        # 3. SME honestly says 'Not known' for Rate Optimization — must NOT fabricate or loop!
        s2 = record_finops_interview_response(
            step_id="rate_optimization",
            response_status="not_known",
            answer_text="I don't know our RI or Savings Plan coverage yet — Finance holds that report.",
        )
        assert s2["action"] == "RECORDED"
        assert s2["status"] == "ASK_NEXT"
        assert s2["progress"]["unknown_count"] == 1
        assert s2["next_question"]["step_id"] == "sustainability"

        # 4. SME marks Sustainability as N/A
        s3 = record_finops_interview_response(
            step_id="sustainability",
            response_status="not_applicable",
            answer_text="Out of scope for this assessment",
        )
        assert s3["status"] == "COMPLETE"
        assert s3["next_question"] is None
        assert s3["ready_to_finalize"] is True
        assert s3["progress"]["not_applicable_count"] == 1

        # 5. Finalize: objective rating computed, Not Known flagged cleanly, N/A excluded, all 3 deliverables created
        fin = record_finops_interview_response(response_status="finalize", finalize_and_generate=True)
        assert fin["status"] == "FINALIZED"
        assert fin["report_path"] and fin["report_path"].startswith("SUCCESS:")
        assert fin["deck_path"] and os.path.isfile(fin["deck_path"]) and fin["deck_path"].endswith(".pptx")
        assert fin["spreadsheet_path"] and os.path.isfile(fin["spreadsheet_path"])
        assert len(fin["unknown_areas"]) == 1
        assert "sustainability" in fin["not_applicable_areas"]

        saved = load_master_finops_json()
        assert saved["document_metadata"]["organization_name"] == "Northwind Retail Cloud"
        assert saved["domains"]["cost_allocation_and_metadata"]["allocation_percentage"] == "78%"
        # Rate Optimization was NOT fabricated!
        assert not saved["domains"].get("rate_optimization", {}).get("commitment_coverage_percentage")
        # Sustainability was excluded
        assert "sustainability" not in saved["domains"]
        # Honest verification-gap finding was added
        assert any(f.get("id") == "FIND-UNKNOWN-GAPS" for f in saved.get("observations_and_findings", []))
    finally:
        paths.OUTPUT_DIR = old_out


def test_finops_guided_interview_skips_already_captured_areas(tmp_path):
    old_out = paths.OUTPUT_DIR
    paths.OUTPUT_DIR = str(tmp_path)
    try:
        seed = load_finops_template()
        seed["document_metadata"]["organization_name"] = "Existing Baseline Corp"
        seed["executive_summary"]["annual_cloud_spend_estimate"] = "$12M/yr"
        seed["domains"]["cost_allocation_and_metadata"]["allocation_percentage"] = "84%"
        assert persist_final_finops_json(seed).startswith("SUCCESS:")

        nxt = next_finops_assessment_question()
        assert nxt["status"] == "ASK_NEXT"
        # Should skip org_and_scope, spend_baseline, AND cost_allocation automatically!
        assert nxt["next_question"]["step_id"] == "budgeting_forecasting"
        assert nxt["progress"]["answered_count"] == 3
    finally:
        paths.OUTPUT_DIR = old_out


def test_finops_guided_interview_scope_matching_is_punctuation_insensitive():
    """A natural-language scope phrase ('AI/Data Platforms', no spaces around the
    slash) must still match the step's area_label ('AI, Data Platforms & Modern
    Workloads...'). Punctuation spacing differences between how a user phrases
    scope and how the step bank is worded must never silently drop an intended
    area from a scoped guided interview."""
    step = next(s for s in FINOPS_INTERVIEW_STEPS if s["step_id"] == "ai_and_data")
    assert _matches_scope(step, ["AI/Data Platforms"])
    assert _matches_scope(step, ["ai_and_data_platforms"])
    unrelated = next(s for s in FINOPS_INTERVIEW_STEPS if s["step_id"] == "cost_allocation")
    assert not _matches_scope(unrelated, ["AI/Data Platforms"])
    # The normalizer itself: punctuation-only differences must collapse to the same text.
    assert _normalize_scope_text("AI/Data Platforms") == _normalize_scope_text("AI, Data Platforms")
