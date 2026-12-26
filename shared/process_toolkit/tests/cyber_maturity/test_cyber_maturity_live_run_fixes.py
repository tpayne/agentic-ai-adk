"""Regressions found by running the NIST CSF 2.0 functional script against the live agents."""

import json

import pytest

from process_toolkit.c2m2.taxonomy import C2M2_SPEC
from process_toolkit.cyber_maturity import json_store
from process_toolkit.cyber_maturity.etl import etl_merge_extractions
from process_toolkit.cyber_maturity.interview import next_assessment_question, record_interview_response
from process_toolkit.cyber_maturity.practice_evaluation import item_scores_from_text
from process_toolkit.cyber_maturity.update import update_assessment
from process_toolkit.cyber_maturity.validation import extract_top_risks, suggest_rating
from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC
from process_toolkit.portfolio_backlog.portfolio_backlog import save_portfolio_backlog

QUIET = {"regenerate_report": False, "regenerate_deck": False, "regenerate_spreadsheet": False}
BOTH = pytest.mark.parametrize("spec", [C2M2_SPEC, NIST_CSF_SPEC], ids=lambda s: s.schema_type)
VENDORS = "Third-party FinTech risk reviews happen at onboarding via SIG Lite questionnaires, but about a third of active vendors have no annual reassessment."
PAM = "Not known -- our IAM team is mid-migration and cannot verify the exact PAM coverage percentage today."
RECOVERY = "N/A -- disaster recovery and immutable backup testing are scoped to next quarter's separate audit."
STEPS = {"nist_csf": ("govern_supply_chain", "protect_identity", "recover_resilience"), "c2m2": ("third_party_risk", "identity_access", "response_continuity")}


def _save(spec, **sections):
    data = {**json_store.load_template(spec), **sections}
    data["document_metadata"]["organization_name"] = "Acme"
    assert json_store.persist_final_json(spec, data).startswith("SUCCESS")


@BOTH
@pytest.mark.parametrize("started", [True, False])
def test_answers_are_recorded_under_the_topic_they_are_about(spec, started):
    vendor, identity, recovery = STEPS[spec.schema_type]
    if started:
        record_interview_response(spec, response_status="start", organization_name="Harbor Mutual Bank")
    assert record_interview_response(spec, answer_text=VENDORS)["recorded_step_id"] == vendor
    assert record_interview_response(spec, response_status="not_known", answer_text=PAM)["recorded_step_id"] == identity
    res = record_interview_response(spec, response_status="not_applicable", answer_text=RECOVERY)
    assert res["recorded_step_id"] == recovery and "still open" in res["routing_note"]
    data = json_store.load_master_json(spec)
    assert data["document_metadata"]["organization_name"] == ("Harbor Mutual Bank" if started else "")
    assert ("setup_note" in res) is not started
    # Naming the organization later keeps the answers.
    record_interview_response(spec, response_status="start", organization_name="Harbor Mutual Bank")
    assert json_store.load_master_json(spec)["guided_interview_state"]["answered_steps"] == [vendor]


@BOTH
def test_answers_to_the_question_asked_stay_there(spec):
    res = record_interview_response(spec, answer_text="Cascade Transit Authority, running Microsoft Sentinel and Defender, please assess the full framework.")
    assert res["recorded_step_id"] == "org_and_scope" and "routing_note" not in res
    assert json_store.load_master_json(spec)["document_metadata"]["organization_name"] == "Cascade Transit Authority"
    res = record_interview_response(spec, answer_text="About $4M a year, mostly on vendors and backup")
    assert res["recorded_step_id"] == "spend_and_exposure"


@BOTH
def test_a_sentence_is_not_an_organization(spec):
    res = record_interview_response(spec, answer_text="we would rather talk about how the whole team works day to day first")
    assert res["status"] == "ORGANIZATION_NEEDED" and res["saved"] is False


@BOTH
def test_an_unknown_scope_waits_for_the_user(spec):
    for res in (
        record_interview_response(spec, response_status="start", organization_name="Acme", scope_areas=["Payroll"]),
        next_assessment_question(spec, scope_areas=["Payroll"]),
    ):
        assert res["status"] == "SCOPE_NOT_RECOGNIZED" and res["next_question"] is None
        assert res["unrecognized_scope_areas"] == ["Payroll"] and len(res["available_areas"]) == len(spec.domains)
    assert not (json_store.load_master_json(spec).get("guided_interview_state") or {}).get("scope_areas")
    known = spec.domains[0].display_name
    res = record_interview_response(spec, response_status="start", organization_name="Acme", scope_areas=[known, "Payroll"])
    assert res["status"] == "QUESTION_READY" and "Payroll" in res["scope_warning"]


@BOTH
def test_filtering_keeps_domains_whose_items_are_rated(spec):
    rated, answered, empty = (next(p for p in spec.practices if p.domain_key == d.key) for d in spec.domains[:3])
    sub = next(p for p in spec.sub_practices if p.item_id == answered.id)
    _save(spec, **{
        spec.items_key: [{"id": rated.id, spec.item_name_field: rated.name, "assessed": True, "current_score": 2.0}],
        spec.responses_key: [{"id": sub.id, "response": "Largely Implemented"}],
    })
    res = update_assessment(spec, "Filter out any uncovered areas.", **QUIET)
    domains = json_store.load_master_json(spec)[spec.domains_key]
    assert rated.domain_key in domains and answered.domain_key in domains
    assert empty.domain_key in res["pruned"]["removed_domains"] and empty.domain_key not in domains


@pytest.mark.parametrize("spec, text, expected", [
    (NIST_CSF_SPEC, "Set the NIST CSF 2.0 category PR.AT to a score of 2.0.", {"PR.AT": 2.0}),
    (NIST_CSF_SPEC, "PR.AA is Tier 3 and GV.SC: 2.5, MFA is 80%", {"PR.AA": 3.0, "GV.SC": 2.5}),
    (NIST_CSF_SPEC, "Set PR.AT to 2.0. PAM is 70%", {"PR.AT": 2.0}),
    (NIST_CSF_SPEC, "GV.SC: 38% backlog; PR.AT is 2 weeks late; PR.AT target to 3.5; PR.AT-01 is 3; GV.SC weight to 2", {}),
    (C2M2_SPEC, "Set the C2M2 objective ASSET-3 to a score of 3.0.", {"ASSET-3": 3.0}),
    (C2M2_SPEC, "ASSET-1 is MIL2, ASSET-1a is fully implemented", {"ASSET-1": 2.0}),
])
def test_scores_written_in_words(spec, text, expected):
    assert item_scores_from_text(spec, text) == expected


def test_a_typed_score_is_applied_or_explained():
    _save(NIST_CSF_SPEC, executive_summary={"executive_takeaway": "Baseline."})
    res = update_assessment(NIST_CSF_SPEC, "Set PR.AT to a score of 2.0.", **QUIET)
    assert res["item_ratings"] == [{"id": "PR.AT", "score": 2.0, "level": "Tier 2 (Risk Informed)"}]
    res = update_assessment(NIST_CSF_SPEC, "PR.AT-01 is fully implemented and PR.AT-02 is largely implemented.", **QUIET)
    assert res["item_ratings"] == [{"id": "PR.AT", "score": 3.5, "level": "Tier 4 (Adaptive)"}]
    res = update_assessment(NIST_CSF_SPEC, "Set PR.AT to a score of 2.0.", **QUIET)
    assert res["item_ratings"][0]["score"] == 3.5
    assert len(res["warnings"]) == 1 and "was not used" in res["warnings"][0]
    assert update_assessment(NIST_CSF_SPEC, "Set PR.AT to 5", **QUIET)["status"] == "ERROR"
    assert "do not report it as done" in update_assessment(NIST_CSF_SPEC, "Make it better", **QUIET)["warnings"][0]


@BOTH
def test_budget_in_the_summary_text_reaches_its_field(spec):
    text = "The organization operates with an annual cybersecurity budget of $12.8M USD."
    res = etl_merge_extractions(spec, [{"document_metadata": {"organization_name": "Acme"}, "executive_summary": {"executive_takeaway": text}}])
    assert res["data"]["executive_summary"]["annual_security_spend_usd"] == 12_800_000
    assert res["data"]["executive_summary"]["annual_cyber_risk_exposure_usd"] is None


@BOTH
def test_rating_from_notes_needs_a_signal(spec):
    assert suggest_rating(spec, interview_notes="We talked about the team.")["overall_suggested_score"] is None
    low = suggest_rating(spec, interview_notes=VENDORS)
    assert low["overall_suggested_score"] < (spec.score_min + spec.score_max) / 2
    rows = suggest_rating(spec, interview_notes="MFA is 80%")["area_ratings"]
    assert rows[0]["verdict"] == "No Self-Rating"


@pytest.mark.parametrize("money, given, expected", [("$12.8M", None, "USD"), ("£3M", None, "GBP"), ("$12.8M", "GBP", "GBP")])
def test_backlog_keeps_currency_and_traces_answered_subcategories(tmp_path, money, given, expected):
    _save(NIST_CSF_SPEC, subcategory_responses=[{"id": "GV.OC-03", "response": "Partially Implemented", "notes": "Privacy lags."}],
          executive_summary={"executive_takeaway": f"Annual budget is {money}."})
    item = {"description": "d", "traces_to": ["GV.OC-03"], "job_size": 3, "priority_components": {"user_business_value": 5, "time_criticality": 3, "risk_reduction": 5}}
    story = {**item, "id": "STORY-001", "title": "Privacy register", "acceptance_criteria": ["Register is current."]}
    backlog = {
        "name": "Remediation", "summary": "s", "source_artifact": "nist_csf_assessment", "holiday_calendar": "uk", **({"currency": given} if given else {}),
        "epics": [{**item, "id": "EPIC-001", "title": "Govern", "features": [{**item, "id": "FEAT-001", "title": "Privacy", "stories": [story]}]}],
    }
    result = save_portfolio_backlog(backlog)
    saved = json.loads(next(tmp_path.rglob("portfolio_backlog.json")).read_text()) if list(tmp_path.rglob("portfolio_backlog.json")) else pytest.fail(str(result))
    assert saved["currency"] == expected and "unresolved_traces" not in saved
    assert saved["requirements_reference"]["GV.OC-03"]["statement"] == "Partially Implemented. Privacy lags"

    from process_toolkit.docgen.project_plan_export import build_portfolio_backlog_project_plan
    message = build_portfolio_backlog_project_plan(start_date="2027-01-11")
    assert "starts 2027-01-11, finishes 2027-" in message and f"Currency: {expected}" in message


@BOTH
def test_an_interview_of_words_alone_can_be_finalized(spec, tmp_path):
    vendor, identity, recovery = STEPS[spec.schema_type]
    scope = [next(s for s in spec.interview_steps if s["step_id"] == i)["area_label"].split(" — ")[0] for i in STEPS[spec.schema_type]]
    record_interview_response(spec, response_status="start", organization_name="Harbor Mutual Bank", scope_areas=scope)
    record_interview_response(spec, answer_text=VENDORS)
    record_interview_response(spec, response_status="not_known", answer_text=PAM)
    assert record_interview_response(spec, response_status="not_applicable", answer_text=RECOVERY)["status"] == "COMPLETE"
    res = record_interview_response(spec, response_status="finalize")
    assert res["status"] == "FINALIZED" and res["not_known_steps"] == [identity] and res["not_applicable_steps"] == [recovery]
    assert set(res["regenerated_artifacts"]) == {"docx", "pptx", "xlsx"}
    data = json_store.load_master_json(spec)
    assert [f["description"] for f in data["observations_and_findings"] if f["title"].startswith("Stated")] == [VENDORS]
    assert not any(r.get("current_score") for r in data[spec.items_key])
    assert [r["severity"] for r in extract_top_risks(spec, data) if r["title"].startswith("Stated")] == [""]
    assert len(list(tmp_path.glob("*.docx"))) == 1
    record_interview_response(spec, response_status="finalize")
    assert len(json_store.load_master_json(spec)["observations_and_findings"]) == len(data["observations_and_findings"])
