"""In MCP mode the review loop, which always decides locally, sees the reviews and approvals that the server holds."""

import json
import os

import pytest

from test_mcp_mode_integration import mcp_mode  # noqa: F401  (a real server in its own process)

from process_interface import loop_control, paths
from process_interface.feedback.iteration_feedback import load_iteration_feedback, reset_approval_state, reset_feedback_channels, save_iteration_feedback

NAMES = ("finops", "itsm_maturity", "c2m2", "nist_csf")
ISSUES = [{"location": "executive_summary", "instruction": "The takeaway calls the failure rate low; correct it."}]


def _required(name):
    return {f"{name}_review_status": "APPROVED"}


def _reason(name):
    state = loop_control.load_approval_state()
    return loop_control.evaluate_loop_stop(loop_count=1, max_iterations=2, hard_stop=False, approval_state=state, required_approvals=_required(name)).reason


@pytest.mark.parametrize("name", NAMES)
def test_a_saved_review_is_seen_and_an_approval_ends_the_loop(mcp_mode, name):
    channel = f"{name}_review"
    assert loop_control.unsaved_review(_required(name)) == channel
    save_iteration_feedback({"status": "REVISION REQUIRED", "issues": ISSUES}, channel=channel)
    assert loop_control.unsaved_review(_required(name)) == "" and _reason(name) == "CONTINUE"
    assert load_iteration_feedback(channel=channel)["data"] == ISSUES
    assert loop_control.unsaved_review(_required(name)) == channel  # drained on both sides: the next pass needs its own review
    save_iteration_feedback({"status": f"{name.upper()}_REVIEW_APPROVED"}, channel=channel)
    assert _reason(name) == "APPROVED"
    reset_approval_state()
    reset_feedback_channels()
    assert _reason(name) == "CONTINUE" and loop_control.unsaved_review(_required(name)) == channel


@pytest.mark.parametrize("name", NAMES)
def test_an_author_that_saved_nothing_gets_the_facts_back_from_the_server(mcp_mode, name):
    facts = {"organization_name": "Harborlight Retail", "notes": "58% cost allocation"}
    save_iteration_feedback({"issues": [{"metadata": {"extracted_requirements": facts}}]}, channel=f"{name}_analysis")
    load_iteration_feedback(channel=f"{name}_analysis")
    save_iteration_feedback({"status": f"{name.upper()}_REVIEW_APPROVED"}, channel=f"{name}_review")
    assert loop_control.ask_for_assessment_once(_required(name), 0) == name
    assert _reason(name) == "CONTINUE"
    assert not os.path.exists(os.path.join(mcp_mode, loop_control.APPROVAL_FILENAME))
    assert "58% cost allocation" in str(load_iteration_feedback(channel=f"{name}_analysis"))
    assert loop_control.ask_for_assessment_once(_required(name), 0) == ""


def test_ask_for_assessment_once_clears_server_approval_in_mcp_mode(monkeypatch):
    calls = []
    monkeypatch.setattr(loop_control.config, "is_mcp_mode", lambda: True)
    monkeypatch.setattr(loop_control._toolkit, "ask_for_assessment_once", lambda req, cnt: "finops")
    monkeypatch.setattr(loop_control, "_load_local", lambda **k: {"data": [{"metadata": {"extracted_requirements": {"organization_name": "Acme"}}}]})
    monkeypatch.setattr(loop_control.iteration_feedback, "reset_approval_state", lambda: calls.append("reset_approval"))
    monkeypatch.setattr(loop_control.iteration_feedback, "save_iteration_feedback", lambda data, channel="": calls.append(("save", channel)))
    monkeypatch.setattr(loop_control.iteration_feedback, "load_iteration_feedback", lambda channel="": calls.append(("drain", channel)))
    assert loop_control.ask_for_assessment_once({"finops_review_status": "APPROVED"}, 0) == "finops"
    assert calls == ["reset_approval", ("save", "finops_analysis"), ("drain", "finops_review")]


def test_the_local_copy_is_what_the_server_saved(mcp_mode):
    from process_interface.schema.finops_json import FINOPS_JSON_FILENAME, diagnose_finops_missing_fields, persist_final_finops_json

    area = {"maturity": "Run", "score": 1.8, "findings": "Tags are rare."}
    message = persist_final_finops_json({"document_metadata": {"organization_name": "Acme"}, "domains": {"cost_allocation_and_metadata": area}})
    assert message.startswith("SUCCESS"), message
    with open(paths.output_path(FINOPS_JSON_FILENAME), encoding="utf-8") as mine, open(os.path.join(mcp_mode, FINOPS_JSON_FILENAME), encoding="utf-8") as theirs:
        local = json.load(mine)
        assert local == json.load(theirs)
    assert local["domains"]["cost_allocation_and_metadata"]["maturity"] == "Crawl"
    assert diagnose_finops_missing_fields()["completion_percentage"] > 0


def test_finops_diagnosis_reads_the_saved_assessment_locally():
    from process_interface.schema.finops_json import diagnose_finops_missing_fields, persist_final_finops_json

    persist_final_finops_json({"document_metadata": {"organization_name": "Acme", "scope": "AWS"}, "domains": {"cost_allocation_and_metadata": {"maturity": "Walk"}}})
    for given in (None, {}):
        assert "gauge" in diagnose_finops_missing_fields(given)["chart_blocks"]
