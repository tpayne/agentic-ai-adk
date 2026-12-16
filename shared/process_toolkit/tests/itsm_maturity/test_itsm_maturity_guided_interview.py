"""End-to-end tests for the optional ITSM Maturity guided turn-by-turn self-assessment engine."""

import os

from process_toolkit import paths
from process_toolkit.itsm_maturity.interview import (
    _matches_scope,
    _normalize_scope_text,
    ITSM_INTERVIEW_STEPS,
    next_itsm_maturity_assessment_question,
    record_itsm_maturity_interview_response,
)
from process_toolkit.schema.itsm_maturity_json import (
    load_itsm_maturity_template,
    load_master_itsm_maturity_json,
    persist_final_itsm_maturity_json,
)


def test_itsm_guided_self_assessment_full_journey_with_not_known_na_and_finalize(tmp_path):
    old_out = paths.OUTPUT_DIR
    paths.OUTPUT_DIR = str(tmp_path)
    try:
        # 1. Start a partial guided ITSM interview scoped to Incident, Change, CMDB, and SIAM
        s0 = record_itsm_maturity_interview_response(
            response_status="start",
            organization_name="Meridian Operations Ltd",
            scope_areas=["incident_ops", "change_release", "cmdb_asset", "supplier_siam_security"],
            field_updates={"executive_summary.primary_itsm_platform": "Jira Service Management"},
        )
        assert s0["action"] == "STARTED"
        assert s0["status"] == "ASK_NEXT"
        assert s0["mode"] == "partial"
        assert s0["next_question"]["step_id"] == "incident_ops"

        # 2. SME answers Incident Ops
        s1 = record_itsm_maturity_interview_response(
            step_id="incident_ops",
            response_status="answered",
            answer_text="P1 MTTR is 85 minutes; we run a defined P1 bridge with post-incident reviews.",
        )
        assert s1["action"] == "RECORDED"
        assert s1["status"] == "ASK_NEXT"
        assert s1["next_question"]["step_id"] == "change_release"

        # 3. SME answers Change Enablement
        s2 = record_itsm_maturity_interview_response(
            step_id="change_release",
            response_status="answered",
            answer_text="Change Failure Rate is 11% and standard automated change is 35%.",
        )
        assert s2["action"] == "RECORDED"
        assert s2["status"] == "ASK_NEXT"
        assert s2["next_question"]["step_id"] == "cmdb_asset"

        # 4. SME honestly says 'Not known' for CMDB accuracy — must NOT fabricate or loop!
        s3 = record_itsm_maturity_interview_response(
            step_id="cmdb_asset",
            response_status="not_known",
            answer_text="We don't know our CMDB accuracy percentage right now.",
        )
        assert s3["action"] == "RECORDED"
        assert s3["status"] == "ASK_NEXT"
        assert s3["progress"]["unknown_count"] == 1
        assert s3["next_question"]["step_id"] == "supplier_siam_security"

        # 5. SME marks Supplier/SIAM as N/A
        s4 = record_itsm_maturity_interview_response(
            step_id="supplier_siam_security",
            response_status="not_applicable",
            answer_text="No third-party MSPs in scope.",
        )
        assert s4["status"] == "COMPLETE"
        assert s4["next_question"] is None
        assert s4["ready_to_finalize"] is True

        # 6. Finalize: compute objective ratings, flag Not Known gap, exclude N/A, generate .docx + .pptx + .xlsx
        fin = record_itsm_maturity_interview_response(response_status="finalize", finalize_and_generate=True)
        assert fin["status"] == "FINALIZED"
        assert fin["report_result"] and fin["report_result"].startswith("SUCCESS:")
        assert fin["deck_path"] and os.path.isfile(fin["deck_path"]) and fin["deck_path"].endswith(".pptx")
        assert fin["spreadsheet_path"] and os.path.isfile(fin["spreadsheet_path"])
        assert len(fin["unknown_areas"]) == 1
        assert "supplier_and_security_ops" in fin["not_applicable_areas"]

        saved = load_master_itsm_maturity_json()
        assert saved["document_metadata"]["organization_name"] == "Meridian Operations Ltd"
        assert saved["service_management_domains"]["incident_and_event_ops"]["p1_mttr_minutes"] == "85"
        assert saved["service_management_domains"]["change_and_release"]["change_failure_rate_percentage"] == "11%"
        # CMDB accuracy was NOT fabricated
        assert not saved["service_management_domains"].get("cmdb_and_asset_mgmt", {}).get("cmdb_accuracy_percentage")
        # SIAM was excluded
        assert "supplier_and_security_ops" not in saved["service_management_domains"]
        # Verification-gap finding recorded honestly
        assert any(f.get("id") == "FIND-UNKNOWN-GAPS" for f in saved.get("observations_and_findings", []))
    finally:
        paths.OUTPUT_DIR = old_out


def test_itsm_guided_interview_skips_already_captured_areas(tmp_path):
    old_out = paths.OUTPUT_DIR
    paths.OUTPUT_DIR = str(tmp_path)
    try:
        seed = load_itsm_maturity_template()
        seed["document_metadata"]["organization_name"] = "Existing Ops Inc"
        seed["executive_summary"]["annual_ticket_volume"] = "60,000/yr"
        seed["service_management_domains"]["incident_and_event_ops"]["p1_mttr_minutes"] = "70"
        assert persist_final_itsm_maturity_json(seed).startswith("SUCCESS:")

        nxt = next_itsm_maturity_assessment_question()
        assert nxt["status"] == "ASK_NEXT"
        # Skips org_and_scope, volume_and_cost, and incident_ops automatically!
        assert nxt["next_question"]["step_id"] == "service_desk_kcs"
        assert nxt["progress"]["answered_count"] == 3
    finally:
        paths.OUTPUT_DIR = old_out


def test_itsm_guided_interview_scope_matching_is_punctuation_insensitive():
    """A natural-language scope phrase ('Supplier/SIAM & Security Ops', no spaces
    around the slash) must still match the step's area_label ('Supplier / SIAM &
    Security Ops Integration...', spaces around the slash) -- punctuation spacing
    differences between how a user phrases scope and how the step bank is worded
    must never silently drop an intended area from a scoped guided interview."""
    step = next(s for s in ITSM_INTERVIEW_STEPS if s["step_id"] == "supplier_siam_security")
    assert _matches_scope(step, ["Supplier/SIAM & Security Ops"])
    assert _matches_scope(step, ["SIAM"])
    assert _matches_scope(step, ["supplier_siam_security"])
    unrelated = next(s for s in ITSM_INTERVIEW_STEPS if s["step_id"] == "incident_ops")
    assert not _matches_scope(unrelated, ["Supplier/SIAM & Security Ops"])
    # The normalizer itself: punctuation-only differences must collapse to the same text.
    assert _normalize_scope_text("Supplier/SIAM & Security Ops") == _normalize_scope_text(
        "Supplier / SIAM & Security Ops"
    )
