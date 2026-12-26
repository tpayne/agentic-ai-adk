"""Regressions found by running the NIST CSF 2.0 functional script against the live agents."""

import copy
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
    assert update_assessment(NIST_CSF_SPEC, "Make it better", **QUIET)["status"] == "NOT_APPLIED"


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
    # UK holidays belong in a sterling plan; in a dollar one that never mentions the UK, nobody asked for them.
    assert "Milestones: 0." in message and ("UK bank holidays are non-working" in message) is (expected == "GBP")


def test_plan_for_phased_epics_has_gates_and_official_ids_resolve(tmp_path):
    _save(NIST_CSF_SPEC, executive_summary={"executive_takeaway": "Annual budget is $1M."})
    item = {"description": "d", "traces_to": ["PR.AA"], "job_size": 3, "priority_components": {"user_business_value": 5, "time_criticality": 3, "risk_reduction": 5}}
    epics = [
        {**item, "id": f"EPIC-00{n}", "title": f"Phase {n}: Work", "features": [{**item, "id": f"FEAT-00{n}", "title": f"Feature {n}", "stories": [
            {**item, "id": f"STORY-00{n}", "title": f"Story {n}", "acceptance_criteria": ["Done."]}]}]}
        for n in (1, 2)
    ]
    save_portfolio_backlog({"name": "Remediation", "summary": "s", "source_artifact": "nist_csf_assessment", "holiday_calendar": "us", "epics": epics})
    saved = json.loads(next(tmp_path.rglob("portfolio_backlog.json")).read_text())
    assert "unresolved_traces" not in saved
    assert saved["requirements_reference"]["PR.AA"]["statement"] == "Not rated in the assessment."

    from process_toolkit.docgen.project_plan_export import build_portfolio_backlog_project_plan
    message = build_portfolio_backlog_project_plan(start_date="2027-01-11")
    assert "Milestones: 2." in message and "only weekends are non-working (the 'us' calendar is not supported)" in message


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


RELAY = "Reply in the guided interview in progress: "


@BOTH
@pytest.mark.parametrize("relay", ["", RELAY])
def test_answers_sent_as_another_start_are_recorded(spec, relay):
    vendor, identity, recovery = STEPS[spec.schema_type]
    scope = [next(s for s in spec.interview_steps if s["step_id"] == i)["area_label"].split(" — ")[0] for i in STEPS[spec.schema_type]]
    begin = {"response_status": "start", "organization_name": "Harbor Mutual Bank", "scope_areas": scope}
    first = record_interview_response(spec, answer_text="Please drive a guided self-assessment interview for Harbor Mutual Bank.", **begin)
    assert first["action_status"] == "STARTED" and "reminder" not in first
    for text, step, status in ((VENDORS, vendor, "RECORDED_ANSWER"), (PAM, identity, "RECORDED_NOT_KNOWN"), (RECOVERY, recovery, "RECORDED_NOT_APPLICABLE")):
        res = record_interview_response(spec, answer_text=relay + text, **begin)
        assert (res["action_status"], res["recorded_step_id"]) == (status, step) and "reminder" not in res
    assert res["status"] == "COMPLETE"
    notes = json_store.load_master_json(spec)["guided_interview_state"]["notes_log"]
    assert [n["text"] for n in notes] == [VENDORS, PAM, RECOVERY]
    assert record_interview_response(spec, response_status="finalize")["status"] == "FINALIZED"


@BOTH
def test_calls_that_record_nothing_say_so(spec):
    begin = {"response_status": "start", "organization_name": "Acme"}
    record_interview_response(spec, **begin)
    assert "recorded nothing" in record_interview_response(spec, **begin)["reminder"]
    assert "recorded nothing" in next_assessment_question(spec)["reminder"]
    again = record_interview_response(spec, answer_text="Resume the guided self-assessment interview for Acme", **begin)
    assert again["action_status"] == "STARTED" and "reminder" in again
    assert not json_store.load_master_json(spec)["guided_interview_state"]["notes_log"]


@BOTH
def test_not_known_goes_to_the_area_it_names_even_when_another_was_asked(spec):
    vendor, identity, _ = STEPS[spec.schema_type]
    record_interview_response(spec, response_status="start", organization_name="Acme")
    res = record_interview_response(spec, response_status="not_known", answer_text=PAM, step_id=vendor)
    assert res["recorded_step_id"] == identity


@BOTH
def test_finalizing_without_answers_gives_the_next_question(spec):
    _, identity, _ = STEPS[spec.schema_type]
    record_interview_response(spec, response_status="start", organization_name="Acme")
    record_interview_response(spec, response_status="not_known", answer_text=PAM)
    res = record_interview_response(spec, response_status="finalize")
    assert res["status"] == "INSUFFICIENT_DATA" and "no rating or files" in res["message"]
    assert res["not_known_steps"] == [identity] and res["next_question"]


@BOTH
def test_completeness_counts_rated_and_answered_items(spec):
    rated, answered = (next(p for p in spec.practices if p.domain_key == d.key) for d in spec.domains[:2])
    sub = next(p for p in spec.sub_practices if p.item_id == answered.id)
    empty = json_store.diagnose_missing_fields(spec, {"document_metadata": {"organization_name": "Acme"}})
    res = json_store.diagnose_missing_fields(spec, {
        "document_metadata": {"organization_name": "Acme"},
        spec.items_key: [{"id": rated.id, "assessed": True, "current_score": 2.0}, {"id": spec.practices[-1].id, "assessed": False}],
        spec.responses_key: [{"id": sub.id, "response": "Largely Implemented"}],
    })
    assert res["completed_areas"] == empty["completed_areas"] + 2


@BOTH
def test_unknown_id_error_lists_the_valid_ones(spec):
    _save(spec, executive_summary={"executive_takeaway": "Baseline."})
    bad, real = ("ID.AM-06", "ID.AM-08") if spec is NIST_CSF_SPEC else ("ASSET-1z", "ASSET-1a")
    error = update_assessment(spec, f"Record {bad} as fully implemented.", **QUIET)["error"]
    assert error.startswith(f"{bad} is not a") and f"{real} (" in error


@BOTH
def test_responses_nested_in_a_domain_are_used_or_reported(spec):
    sub, domain = spec.sub_practices[0], spec.domains[0].key
    row = {"id": sub.id, "response": "Largely Implemented"}
    res = etl_merge_extractions(spec, [{
        "document_metadata": {"organization_name": "Acme"},
        spec.domains_key: {domain: {spec.responses_key: [row, {"id": sub.item_id, "response": "Partially Implemented"}]}},
    }])
    assert [r["id"] for r in res["data"][spec.responses_key]] == [sub.id]
    assert any(sub.item_id in w and "not used" in w for w in json_store.validate_json(spec, res["data"])["warnings"])


# --- third live run ---------------------------------------------------------

def _answered(spec):
    """One item rated 4 / 3 by its own responses, next to two items rated as a whole."""
    item = "PR.AT" if spec is NIST_CSF_SPEC else "THREAT-1"
    others = [p.id for p in spec.practices if p.id != item][:2]
    _save(
        spec,
        **{
            spec.items_key: [{"id": i, spec.item_name_field: spec.practice_by_id[i].name, "assessed": True, "current_score": 2.0} for i in others],
            spec.responses_key: [{"id": p.id, "response": "Fully Implemented"} for p in spec.sub_practices if p.item_id == item],
        },
    )
    return item, others


def _scores(spec):
    return {r["id"]: r.get("current_score") for r in json_store.load_master_json(spec)[spec.items_key]}


@BOTH
@pytest.mark.parametrize("shape", ["{key}.{id}.current_score", "{key}.{id}", "{id}", "{id}.score", "{key}"])
def test_setting_one_rating_by_path_keeps_the_others(spec, shape):
    _, others = _answered(spec)
    path = shape.format(key=spec.items_key, id=others[0])
    value = [{"id": others[0], "current_score": 3.0}] if shape == "{key}" else 3.0
    before = _scores(spec)
    res = update_assessment(spec, field_updates={path: value}, **QUIET)
    assert res["status"] == "SUCCESS" and res["item_ratings"][0]["score"] == 3.0
    assert _scores(spec) == {**before, others[0]: 3.0}


@BOTH
def test_an_interview_answer_by_path_keeps_the_other_ratings(spec):
    _, others = _answered(spec)
    record_interview_response(spec, response_status="start", organization_name="Acme")
    before = _scores(spec)
    record_interview_response(spec, answer_text="We rate this higher now", field_updates={f"{spec.items_key}.{others[0]}.current_score": 3.0})
    assert _scores(spec) == {**before, others[0]: 3.0}


@BOTH
@pytest.mark.parametrize("name", ["weighting_preset", "preset", "weights", "WK", "WK.preset", "WK.weighting_preset"])
def test_a_weighting_preset_is_applied_under_its_common_names(spec, name):
    _answered(spec)
    res = update_assessment(spec, field_updates={name.replace("WK", spec.weights_key): "regulated_banking"}, **QUIET)
    assert "Regulated Banking" in res["weights_summary"]


@BOTH
@pytest.mark.parametrize("path", ["maturity_rating", "observations_and_findings.FIND-01.severity", "KEY.XX-99.current_score"])
def test_a_field_nothing_reads_is_refused(spec, path):
    _answered(spec)
    before = json_store.load_master_json(spec)
    res = update_assessment(spec, field_updates={path.replace("KEY", spec.items_key): "High"}, **QUIET)
    assert res["status"] == "ERROR" and res["saved"] is False
    assert json_store.load_master_json(spec) == before


@BOTH
def test_an_overridden_score_is_not_reported_as_a_success(spec):
    item, _ = _answered(spec)
    stands = _scores(spec)[item]
    for kwargs in ({"update_request": f"Set {item} to a score of 2.0."}, {"item_updates": [{"id": item, "current_score": 2.0}]}):
        res = update_assessment(spec, **kwargs, **QUIET)
        assert res["status"] == "NOT_APPLIED" and res["saved"] is False
        assert res["item_ratings"][0]["score"] == stands and "was not used" in res["message"]
    # The rest of a mixed request is still saved.
    res = update_assessment(spec, f"Set {item} to a score of 2.0. MFA coverage is 91%.", **QUIET)
    assert res["status"] == "SUCCESS" and "was not used" in res["warnings"][0]
    assert json_store.load_master_json(spec)["operational_kpis"]["mfa_coverage_percentage"] == "91%"


def test_responses_without_an_interview_are_an_update():
    _save(NIST_CSF_SPEC, category_assessments=[{"id": "GV.OC", "category": "Organizational Context", "assessed": True, "current_score": 3.0}])
    text = "In our NIST CSF 2.0 assessment, PR.AT-01 is fully implemented and PR.AT-02 is largely implemented."
    res = record_interview_response(NIST_CSF_SPEC, answer_text=text)
    assert res["item_ratings"] == [{"id": "PR.AT", "score": 3.5, "level": "Tier 4 (Adaptive)"}]
    assert "next_question" not in res and "guided_interview_state" not in json_store.load_master_json(NIST_CSF_SPEC)
    # Inside an interview the rating comes back too, with the next question.
    record_interview_response(NIST_CSF_SPEC, response_status="start", organization_name="Acme")
    res = record_interview_response(NIST_CSF_SPEC, answer_text="PR.AT-01 is partially implemented")
    assert res["item_ratings"][0]["score"] == 2.5 and res["next_question"]


@BOTH
def test_a_kpi_kept_in_one_place_covers_its_domain(spec):
    field = "backup_recovery_test_success_percentage"
    domain = spec.kpi_domain_map[field][0]
    _save(spec, operational_kpis={field: "80%"})
    assert json_store.load_master_json(spec)[spec.domains_key][domain][field] == "80%"
    update_assessment(spec, filter_uncovered=True, **QUIET)
    assert list(json_store.load_master_json(spec)[spec.domains_key]) == [domain]
    # Taking the domain out of scope still removes the KPI from both places.
    _save(spec, operational_kpis={field: "80%", "mfa_coverage_percentage": "90%"})
    update_assessment(spec, exclude_areas=[domain], **QUIET)
    data = json_store.load_master_json(spec)
    assert domain not in data[spec.domains_key] and field not in data["operational_kpis"]


# --- fourth live run --------------------------------------------------------

@BOTH
@pytest.mark.parametrize("text", [
    "Set category {i} to a score of 2.0.", "Update {i} category to score of 2.0", "Set {i} category score to 2.0.", "Set {i} current_score to 2.0",
    "{i} category to {level} 2", "Change {i} score from 3.5 to 2.0", "Give {i} a score of 2.0", "Rate {i} 2.0", "Record a score of 2.0 for {i}", "{i} score 2.0",
])
def test_a_score_is_recognized_however_it_is_worded(spec, text):
    item = spec.practices[4].id
    level = "Tier" if spec is NIST_CSF_SPEC else "MIL"
    assert item_scores_from_text(spec, text.format(i=item, level=level)) == {item: 2.0}


@BOTH
@pytest.mark.parametrize("text", ["{i} is 92% complete", "{i} is 2 years old", "{s} is fully implemented", "{i} has 3 gaps", "We reviewed {i} on 2.0.1 systems"])
def test_other_numbers_are_not_scores(spec, text):
    assert item_scores_from_text(spec, text.format(i=spec.practices[4].id, s=spec.sub_practices[0].id)) == {}


@BOTH
def test_unusual_rows_rate_the_item_and_an_empty_update_is_not_a_success(spec):
    _, others = _answered(spec)
    for row in ({spec.item_name_field: others[0], "score": 3.0}, {"category_id": others[0], "tier": 3}, {others[0]: 3.0}):
        update_assessment(spec, item_updates=[{"id": others[0], "current_score": 1.0}], **QUIET)
        assert update_assessment(spec, item_updates=[row], **QUIET)["item_ratings"][0]["score"] == 3.0
    before = json_store.load_master_json(spec)
    res = update_assessment(spec, "Make it better please", **QUIET)
    assert res["status"] == "NOT_APPLIED" and res["saved"] is False and "structured update" in res["message"]
    assert json_store.load_master_json(spec) == before
    res = update_assessment(spec, "Regenerate the report from the saved assessment", **QUIET)
    assert res["status"] == "SUCCESS" and "rebuilt from the saved assessment" in res["warnings"][0]


@BOTH
def test_the_wording_of_notes_does_not_move_a_saved_assessments_rating(spec):
    _save(spec, operational_kpis={"mfa_coverage_percentage": "80%", "mttd_hours": "14 hrs"})
    plain = suggest_rating(spec)["overall_suggested_score"]
    assert suggest_rating(spec, interview_notes="Manual, ad-hoc and overdue backlog, inconsistent spreadsheets")["overall_suggested_score"] == plain


@BOTH
def test_the_question_comes_ready_to_show(spec):
    vendor, identity, recovery = STEPS[spec.schema_type]
    scope = ["GV.SC", "PR.AA", "RC.RP"] if spec is NIST_CSF_SPEC else ["THIRD-PARTIES", "ACCESS", "RESPONSE"]
    res = record_interview_response(spec, response_status="start", organization_name="Harbor Mutual Bank", scope_areas=scope)
    question = res["next_question"]
    assert question["question"] in res["question_text"] and question["area_label"] in res["question_text"]
    if spec is NIST_CSF_SPEC:
        assert all(f"{p['id']}: {p['practice']}" in res["question_text"] for p in question["practices"])
    record_interview_response(spec, answer_text=VENDORS)
    record_interview_response(spec, response_status="not_known", answer_text=PAM)
    record_interview_response(spec, response_status="not_applicable", answer_text=RECOVERY)

    # Resumed in a new session: nothing is left, and nothing outside the scope is offered.
    done = next_assessment_question(spec)
    assert done["status"] == "COMPLETE" and "Nothing is left to ask" in done["message"]
    labels = {st["step_id"]: st["area_label"] for st in spec.interview_steps}
    assert done["not_known_areas"] == [labels[identity]] and done["not_applicable_areas"] == [labels[recovery]]
    gaps = json_store.diagnose_missing_fields(spec)
    assert gaps["guided_interview"]["complete"] and gaps["guided_questions"] == []
    assert gaps["total_areas"] < len(spec.diagnostic_checks)


@BOTH
def test_an_interview_for_another_organization_starts_empty(spec):
    from process_toolkit.assessment.baselines import list_assessment_baselines

    _answered(spec)
    res = record_interview_response(spec, response_status="start", organization_name="Harbor Mutual Bank")
    assert res["previous_assessment_kept"]["organization"] == "Acme"
    data = json_store.load_master_json(spec)
    assert data["document_metadata"]["organization_name"] == "Harbor Mutual Bank" and not data[spec.responses_key]
    assert "Acme" in str(list_assessment_baselines(spec.schema_type))
    # The same organization keeps its assessment.
    _answered(spec)
    assert "previous_assessment_kept" not in record_interview_response(spec, response_status="start", organization_name="ACME Inc")
    assert json_store.load_master_json(spec)[spec.responses_key]


@BOTH
def test_the_diagnosis_lists_ratings_by_official_name_and_charts_with_data(spec):
    item, others = _answered(spec)
    gaps = json_store.diagnose_missing_fields(spec)
    assert {r["id"]: r["name"] for r in gaps["rated_items"]} == {i: spec.practice_by_id[i].name for i in (item, *others)}
    assert gaps["chart_views_with_data"] == ["gauge", "heatmap"]
    update_assessment(spec, dimension_updates=[{"domain": spec.domains[0].display_name, "governance": 2.0}], **QUIET)
    assert json_store.diagnose_missing_fields(spec)["chart_views_with_data"] == ["gauge", "heatmap", "radar"]


@pytest.mark.parametrize("required", [
    {"nist_csf_review_status": "APPROVED"}, {"target": "nist_csf_review_status: APPROVED"},
    {"required": {"nist_csf_review_status": "APPROVED"}}, {"condition": "nist_csf_review_status=APPROVED"},
])
def test_an_approved_review_stops_the_loop(required):
    from process_toolkit.loop_control import evaluate_loop_stop

    def verdict(state):
        return evaluate_loop_stop(loop_count=1, max_iterations=2, hard_stop=False, approval_state=state, required_approvals=required).verdict

    assert verdict({"nist_csf_review_status": "APPROVED"}) == "STOP"
    assert verdict({}) == verdict({"nist_csf_review_status": "REVISION REQUIRED"}) == "CONTINUE"


# --- fifth live run ---------------------------------------------------------

def _intake(facts, **meta):
    return {"status": "REVISION REQUIRED", "issues": [{"instruction": "intake completed", "metadata": {"extracted_requirements": facts, **meta}}]}


SUMMIT = {
    "organization_name": "Summit Cloud Payments", "annual_security_spend_estimate": "$10.5M", "third_party_tier1_assessed_percentage": None,
    "operational_kpis": {"mfa_coverage_percentage": "88%", "edr_siem_asset_coverage_percentage": "90%", "backup_recovery_test_success_percentage": "84%"},
}


@BOTH
@pytest.mark.parametrize("extra, kept", [
    ({}, False), ({"notes": "A third of vendors have no annual review."}, True),
])
def test_a_new_assessment_does_not_score_an_area_nobody_described(spec, extra, kept):
    from process_toolkit.cyber_maturity.json_store import persist_authored_json
    from process_toolkit.feedback.iteration_feedback import load_iteration_feedback, reset_feedback_channels, save_iteration_feedback

    vendor, identity = ("GV.SC", "PR.AA") if spec is NIST_CSF_SPEC else ("THIRD-PARTIES-1", "ACCESS-1")
    item = spec.practice_by_id[vendor]
    channel = f"{spec.schema_type}_analysis"
    save_iteration_feedback(_intake({**SUMMIT, **extra, "assessment_scope": [f"{item.name} ({vendor})", "vendor management"]}), channel=channel)
    load_iteration_feedback(channel=channel)  # reading the mailbox empties it
    data = json_store.load_template(spec)
    data["document_metadata"]["organization_name"] = "Summit Cloud Payments"
    data[spec.items_key] = [{"id": i, "assessed": True, "current_score": 1.2, "current_situation": "No vendor data."} for i in (vendor, identity)]
    for _ in range(2):  # a revision that adds the score again is refused again
        message = persist_authored_json(spec, data)
        assert message.startswith("SUCCESS") and ("NOT SAVED" in message) is not kept
        assert {r["id"] for r in json_store.diagnose_missing_fields(spec)["rated_items"]} == ({vendor, identity} if kept else {identity})
    reset_feedback_channels()
    assert "NOT SAVED" not in persist_authored_json(spec, data)


@BOTH
def test_updates_and_imports_are_not_checked_against_intake_facts(spec):
    from process_toolkit.cyber_maturity.json_store import persist_authored_json
    from process_toolkit.feedback.iteration_feedback import save_iteration_feedback

    data = {"document_metadata": {"organization_name": "Acme"}, spec.items_key: [{"id": spec.practices[0].id, "assessed": True, "current_score": 2.0}]}
    save_iteration_feedback(_intake({"organization_name": "Acme"}, workbook_imported=True), channel=f"{spec.schema_type}_analysis")
    assert "NOT SAVED" not in persist_authored_json(spec, copy.deepcopy(data))
    save_iteration_feedback(_intake({"organization_name": "Acme"}), channel=f"{spec.schema_type}_analysis")
    assert "NOT SAVED" not in persist_authored_json(spec, copy.deepcopy(data))


@BOTH
def test_named_subcategories_answer_their_own_question(spec):
    record_interview_response(spec, response_status="start", organization_name="Cascade Transit", scope_areas=["full framework"])
    sub = spec.sub_practices[0]
    asked = next_assessment_question(spec)["next_question"]["step_id"]
    assert asked == "spend_and_exposure"
    for given in ({"answer_text": f"{sub.id} is fully implemented and I don't know the rest."},
                  {"field_updates": {f"{spec.responses_key}.{sub.id}": "Fully Implemented"}}):
        res = record_interview_response(spec, **given)
        assert res["recorded_step_id"] != "spend_and_exposure" and res["next_question"]["step_id"] == "spend_and_exposure"


@BOTH
def test_a_request_to_start_is_not_recorded_as_an_answer(spec):
    res = record_interview_response(spec, answer_text="Start a guided self-assessment for Cascade Transit Authority covering only TVM.")
    assert res["status"] == "ERROR" and res["saved"] is False
    res = record_interview_response(spec, response_status="start", organization_name="Cascade Transit Authority", scope_areas=["Zebra"])
    assert res["question_text"].startswith("Zebra is not the name of") and spec.domains[0].display_name in res["question_text"]


@BOTH
def test_rated_areas_are_not_asked_about_again(spec):
    _save(spec, **{spec.items_key: [{"id": p.id, "assessed": True, "current_score": 2.0} for p in spec.practices]})
    open_steps = next_assessment_question(spec)["remaining_areas"]
    topics = [st["area_label"] for st in spec.interview_steps if st.get("area_key") in spec.domain_by_key]
    assert not set(open_steps) & set(topics)


@BOTH
def test_unrated_areas_are_not_compared_as_zero(spec):
    _save(spec, operational_kpis={"mfa_coverage_percentage": "80%"})
    res = suggest_rating(spec)
    row = next(line for line in res["comparison_table"].splitlines() if line.startswith("| Overall"))
    assert "Not rated" in row and row.endswith("| n/a |")
    assert res["fragile_heroics_summary"].startswith("No Fragile Heroics")


@BOTH
def test_quoted_field_names_are_understood(spec):
    item, sub = spec.practices[0].id, spec.sub_practices[-1].id
    _save(spec, executive_summary={"executive_takeaway": "Baseline."})
    res = update_assessment(spec, field_updates={f'"{spec.responses_key}.{sub}"': "Fully Implemented", f'"made_up.{item}"': 2.0}, **QUIET)
    assert res["status"] == "SUCCESS"
    data = json_store.load_master_json(spec)
    assert [r["id"] for r in data[spec.responses_key]] == [sub]
    assert next(r for r in data[spec.items_key] if r["id"] == item)["current_score"] == 2.0


@BOTH
def test_claims_that_telemetry_contradicts_are_marked(spec):
    chunk = {
        "document_metadata": {"organization_name": "Acme"},
        "executive_summary": {"key_strengths": ["96% MFA coverage across accounts", "Named CISO"]},
        "operational_kpis": {"mfa_coverage_percentage": "96 (Claimed) vs 80% (Observed in t.csv)"},
    }
    strengths = etl_merge_extractions(spec, [chunk])["data"]["executive_summary"]["key_strengths"]
    assert strengths == ["96% MFA coverage across accounts (claimed; telemetry shows 80%)", "Named CISO"]


@BOTH
def test_chart_blocks_draw_the_saved_assessment(spec):
    _answered(spec)
    blocks = json_store.diagnose_missing_fields(spec)["chart_blocks"]
    assert set(blocks) == {"gauge", "heatmap"}
    assert json.loads(blocks["gauge"].split("\n")[1])["artifact"] == spec.schema_type


# --- first live C2M2 run ----------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("Critical vulnerabilities are patched within 14 days about 60% of the time; OT patching happens twice a year.", 60.0),
    ("Within 30 days, 75 percent", 75.0), ("Restores work 7 times out of 10", None), ("We patch every 14 days", None),
    ("68", 68.0), ("about 68 on average", 68.0), ("from 40% to 60%", 60.0), ("88 (Claimed) vs 50% (Observed in t.csv)", 50.0), ("target 95%, current 80%", 80.0),
])
def test_a_percentage_is_not_read_from_a_length_of_time(text, expected):
    from process_toolkit.cyber_maturity.parsing import parse_kpi_value

    assert parse_kpi_value("critical_vuln_patch_sla_percentage", text) == expected


def test_interview_saves_the_stated_patch_rate():
    record_interview_response(C2M2_SPEC, response_status="start", organization_name="Valley Water", scope_areas=["THREAT"])
    record_interview_response(C2M2_SPEC, answer_text="Critical vulnerabilities are patched within 14 days about 60% of the time.")
    assert json_store.load_master_json(C2M2_SPEC)["operational_kpis"]["critical_vuln_patch_sla_percentage"] == "60%"


@BOTH
@pytest.mark.parametrize("in_folder", [True, False])
def test_flat_telemetry_still_corrects_the_claims(spec, tmp_path, in_folder):
    from process_toolkit.cyber_maturity.etl import inspect_directory_assets

    (tmp_path / "t.csv").write_text("incident_id,severity,mfa_enabled\n" + "".join(f"I{i},High,{'Yes' if i < 7 else 'No'}\n" for i in range(10)))
    hints = inspect_directory_assets(spec, str(tmp_path))["csv_telemetry_hints"]["t.csv"]
    chunk = {"document_metadata": {"organization_name": "Acme"}, "operational_kpis": {"mfa_coverage_percentage": 94}}
    res = etl_merge_extractions(spec, [chunk], source_directory=str(tmp_path) if in_folder else "", source_files=["t.csv"], csv_telemetry_hints=hints)
    assert res["data"]["operational_kpis"]["mfa_coverage_percentage"] == "94 (Claimed) vs 70.0% (Observed in t.csv)"
    assert res["discrepancies"] and res["source_files"] == ["t.csv"]


@BOTH
def test_unrated_items_do_not_inherit_the_average_of_the_rated_ones(spec):
    from process_toolkit.cyber_maturity.charts import resolve_profile

    first = spec.practices[0]
    domain = spec.domain_by_key[first.domain_key]
    level = spec.score_to_level_fn(1.5)
    rows = [{"id": first.id, "assessed": True, "current_score": 1.5}]
    _save(spec, **{spec.items_key: rows, spec.domains_key: {domain.key: {"maturity": level}}})
    data = json_store.load_master_json(spec)
    row = next(d for d in resolve_profile(spec, data)["domains"] if d["key"] == domain.key)
    assert row["current_score"] == 1.5 and data["executive_summary"]["maturity_score"] == 1.5
    assert f"| {domain.display_name} | 1.50 |" in json_store.diagnose_missing_fields(spec)["domain_ratings_table"]
    # A level the assessor set apart from the rated items still stands for the others.
    data[spec.domains_key][domain.key]["maturity"] = spec.maturity_levels[-1]
    row = next(d for d in resolve_profile(spec, data)["domains"] if d["key"] == domain.key)
    assert row["current_score"] > 1.5


# --- second live C2M2 run ---------------------------------------------------

@BOTH
def test_a_suggested_rating_is_saved_with_its_own_score(spec):
    scope = ["THREAT"] if spec is C2M2_SPEC else ["Identify"]
    record_interview_response(spec, response_status="start", organization_name="Valley Water", scope_areas=scope)
    record_interview_response(spec, answer_text="Critical vulnerabilities are patched within 14 days about 60% of the time.")
    res = record_interview_response(spec, response_status="finalize")
    suggested = res["suggested_rating"]["overall_suggested_score"]
    assert suggested not in spec.maturity_score_map.values()
    assert res["maturity_score"] == suggested
    assert json_store.load_master_json(spec)["executive_summary"]["maturity_score"] == suggested
    table = json_store.diagnose_missing_fields(spec)["domain_ratings_table"]
    assert f"| {suggested:.2f} |" in table


@BOTH
def test_a_level_changed_later_drops_the_suggested_score(spec):
    top = spec.maturity_levels[-1]
    low = spec.maturity_levels[0]
    assert spec.domain_rating_score({"maturity": low, "suggested_score": spec.maturity_score_map[low] + 0.33}) == spec.maturity_score_map[low] + 0.33
    assert spec.domain_rating_score({"maturity": top, "suggested_score": spec.maturity_score_map[low] + 0.33}) == spec.maturity_score_map[top]
    assert spec.domain_rating_score({"maturity": ""}) is None


@BOTH
@pytest.mark.parametrize("finding, kept", [("OT DMZ log forwarding covers only 35% of firewalls", False), ("EDR covers 35% of endpoints", True)])
def test_firewall_log_forwarding_is_not_edr_coverage(spec, finding, kept):
    chunk = {
        "document_metadata": {"organization_name": "Acme"}, "operational_kpis": {"edr_siem_asset_coverage_percentage": 35},
        "observations_and_findings": [{"id": "F-1", "title": "Coverage", "description": finding}],
        "executive_summary": {"key_strengths": ["Management self-assessed overall maturity as strong", "24/7 SOC"]},
    }
    res = etl_merge_extractions(spec, [chunk], csv_telemetry_hints={"t.csv": {"observed_edr_siem_coverage_pct": 75.0}})
    value = res["data"]["operational_kpis"]["edr_siem_asset_coverage_percentage"]
    assert ("Claimed" in value) is kept and "75.0% (Observed in t.csv)" in value
    assert res["data"]["executive_summary"]["key_strengths"] == ["24/7 SOC"]


@BOTH
def test_update_returns_what_the_agent_should_show(spec):
    _save(spec, **{spec.items_key: [{"id": spec.practices[0].id, "assessed": True, "current_score": 1.5}]})
    res = update_assessment(spec, field_updates={"operational_kpis.mfa_coverage_percentage": "91%"}, **QUIET)
    assert res["status"] == "SUCCESS" and "gauge" in res["chart_blocks"] and "| 1.50 |" in res["domain_ratings_table"]
    assert "| Not rated | Evidence only |" in res["domain_ratings_table"]


@pytest.mark.parametrize("answer, inventory, patching", [
    ("Critical vulnerabilities are patched within 14 days about 60% of the time.", "", "60%"),
    ("Our CMDB is 82% complete, and we patch critical issues on time in 55% of cases", "82%", "55%"),
    ("About 75%", "75%", ""),
])
def test_an_answer_is_saved_under_the_measure_it_is_about(answer, inventory, patching):
    record_interview_response(NIST_CSF_SPEC, response_status="start", organization_name="Acme", scope_areas=["Identify"])
    record_interview_response(NIST_CSF_SPEC, answer_text=answer)
    kpis = json_store.load_master_json(NIST_CSF_SPEC)["operational_kpis"]
    assert (kpis.get("asset_inventory_completeness_percentage") or "", kpis.get("critical_vuln_patch_sla_percentage") or "") == (inventory, patching)


# --- third live C2M2 run ----------------------------------------------------

NUMBER_FIRST = (
    "$7.2M annual security spend, 64% critical vulnerability 14-day patch SLA, 78% MFA coverage, 65% PAM coverage, 82% EDR coverage, "
    "22 hour MTTD, 14 hour MTTR, and 79% verified backup restore success"
)


@BOTH
def test_numbers_in_front_of_their_labels_go_to_the_right_measure(spec):
    from process_toolkit.cyber_maturity.update import parse_metrics_from_text

    expected = {
        "critical_vuln_patch_sla_percentage": "64%", "mfa_coverage_percentage": "78%", "privileged_access_pam_percentage": "65%",
        "edr_siem_asset_coverage_percentage": "82%", "mttd_hours": "22 hrs", "mttr_containment_hours": "14 hrs", "backup_recovery_test_success_percentage": "79%",
    }
    found = parse_metrics_from_text(spec, NUMBER_FIRST)
    assert {k.split(".")[1]: v for k, v in found.items() if k.startswith("operational_kpis.")} == expected
    evidence = " ".join(e for r in suggest_rating(spec, json_content=json_store.load_template(spec), interview_notes=NUMBER_FIRST)["area_ratings"] for e in r["evidence"])
    assert "Remediation Within SLA (%): 64.0%" in evidence and "Auth Coverage (%): 78.0%" in evidence and "in PAM (%): 65.0%" in evidence
    after = parse_metrics_from_text(spec, "MFA coverage is 70% and PAM coverage is 55%; MFA target 95%")
    assert (after["operational_kpis.mfa_coverage_percentage"], after["operational_kpis.privileged_access_pam_percentage"]) == ("70%", "55%")
    assert "operational_kpis.mfa_coverage_percentage" not in parse_metrics_from_text(spec, "95% MFA coverage target")


@BOTH
@pytest.mark.parametrize("status, scope", [("answered", ["full framework"]), ("answered", None), ("start", ["full framework"])])
def test_a_wish_to_change_the_scope_is_not_an_answer(spec, status, scope):
    first = "THREAT" if spec is C2M2_SPEC else "Protect"
    res = record_interview_response(spec, response_status="start", organization_name="Cascade Transit", scope_areas=[first])
    assert res["question_text"].startswith("**Question 1 of ")
    res = record_interview_response(spec, response_status=status, scope_areas=scope, answer_text="Please cover the full framework instead.")
    data = json_store.load_master_json(spec)
    assert not data["executive_summary"]["annual_security_spend_estimate"] and not data["guided_interview_state"]["answered_steps"]
    assert res["next_question"]["step_id"] == "spend_and_exposure" and "scope is now" in res["message"]


@BOTH
def test_an_answer_that_mentions_coverage_is_still_an_answer(spec):
    record_interview_response(spec, response_status="start", organization_name="Acme", scope_areas=["Identity"] if spec is C2M2_SPEC else ["Protect"])
    res = record_interview_response(spec, answer_text="We use Okta for all workforce users and MFA coverage is 78%")
    assert res["action_status"] == "RECORDED_ANSWER"


@BOTH
def test_finalize_returns_the_table_and_chart_to_show(spec):
    record_interview_response(spec, response_status="start", organization_name="Valley Water", scope_areas=["THREAT", "ACCESS"] if spec is C2M2_SPEC else ["Identify", "Protect"])
    record_interview_response(spec, answer_text="Critical vulnerabilities are patched within 14 days about 60% of the time.")
    record_interview_response(spec, response_status="not_known", answer_text="Not known -- we have not audited MFA yet.")
    res = record_interview_response(spec, response_status="finalize")
    assert "gauge" in res["chart_blocks"] and f"| **Overall** | **{res['maturity_score']:.2f}** |" in res["domain_ratings_table"]
    assert json_store.diagnose_missing_fields(spec)["guided_interview"]["finalized"] is True
    if spec is C2M2_SPEC:
        assert "| Identity and Access Management | Not rated | Not known |" in res["domain_ratings_table"]
    record_interview_response(spec, step_id="spend_and_exposure", answer_text="About $2M a year")
    assert json_store.diagnose_missing_fields(spec)["guided_interview"]["finalized"] is False


def test_an_approval_next_to_the_notes_is_reported_as_approved():
    from process_toolkit.feedback.iteration_feedback import format_review_status_summary, save_iteration_feedback

    save_iteration_feedback({"status": "PASSED", "data": {"details": "Fine.", "audit_status": "C2M2_REVIEW_APPROVED"}}, "c2m2_review")
    assert format_review_status_summary(["c2m2_review"]) == "C2M2 Review: APPROVED."


@BOTH
@pytest.mark.parametrize("extra, own_score", [({}, False), ({"self_assessment": "Management rates itself highly"}, True)])
def test_new_scores_match_what_the_measurements_suggest(spec, extra, own_score):
    from process_toolkit.cyber_maturity.source_facts import remember_source_facts

    facts = {"organization_name": "Cascade", "security_kpis": {"mfa_coverage": "68%"}, **extra}
    remember_source_facts(spec, {"issues": [{"metadata": {"extracted_requirements": facts}}]})
    item = spec.practice_by_id[spec.kpi_domain_map["mfa_coverage_percentage"][1]]
    data = json_store.load_template(spec)
    data["document_metadata"]["organization_name"] = "Cascade"
    data["operational_kpis"] = {"mfa_coverage_percentage": "68%"}
    data[spec.items_key] = [{"id": item.id, "assessed": True, "current_score": 2.9}]
    data["dimension_assessments"] = [{"domain": spec.domain_display_names[item.domain_key], "current_dimensions": dict.fromkeys(("governance", "process", "people", "automation", "metrics"), 2)}]
    message = json_store.persist_authored_json(spec, data)
    assert message.startswith("SUCCESS") and "5-Dimension scores" in message and ("LOWERED" in message) is not own_score
    saved = json_store.load_master_json(spec)
    suggested = next(r for r in suggest_rating(spec)["area_ratings"] if r["domain_key"] == item.domain_key)["suggested_score"]
    assert saved["dimension_assessments"] == [] and saved[spec.items_key][0]["current_score"] == (2.9 if own_score else suggested)


@BOTH
def test_simulation_states_the_targets_it_used_and_when_it_hit_the_cap(spec):
    from process_toolkit.cyber_maturity.simulation import simulate_cyber_impact

    data = json_store.load_template(spec)
    data["document_metadata"]["organization_name"] = "Acme"
    data["executive_summary"]["annual_security_spend_usd"] = 9_400_000
    data["operational_kpis"] = {"critical_vuln_patch_sla_percentage": "50%", "mfa_coverage_percentage": "70%", "edr_siem_asset_coverage_percentage": "75%", "backup_recovery_test_success_percentage": "70%"}
    default = simulate_cyber_impact(spec, data=data)
    assert default["assumptions"]["target_critical_vuln_patch_sla_pct"] == 75.0 and "cap_note" not in default
    assert "40%" in simulate_cyber_impact(spec, data=data, assumptions={"target_critical_vuln_patch_sla_pct": 92, "target_mfa_coverage_pct": 98})["cap_note"]


@BOTH
def test_baseline_comparison_is_ready_to_show(spec):
    from process_toolkit.assessment.baselines import compare_assessment_to_baseline, save_assessment_baseline

    _save(spec, operational_kpis={"mfa_coverage_percentage": "70%"}, **{spec.items_key: [{"id": spec.practices[0].id, "assessed": True, "current_score": 1.5}]})
    save_assessment_baseline(spec.schema_type, "Q4")
    update_assessment(spec, field_updates={"operational_kpis.mfa_coverage_percentage": "91%", f"{spec.practices[0].id}.current_score": 2.0}, **QUIET)
    res = compare_assessment_to_baseline(spec.schema_type, "Q4")
    assert "| 70% | 91% | +21 points |" in res["comparison_table"] and "| 1.50 | 2.00 | +0.50 |" in res["comparison_table"]
    chart = json.loads(res["comparison_chart"].strip("`").removeprefix("chart"))
    assert chart["max"] == spec.score_max and "MFA" not in json.dumps(chart)
