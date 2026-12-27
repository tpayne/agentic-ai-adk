"""An update marks older text that quotes the figure it replaces. After 20% became 7.5%, the findings still said 20%."""

import copy

import pytest

from process_toolkit.assessment.quoted_figures import mark_replaced_figures
from process_toolkit.c2m2.taxonomy import C2M2_SPEC
from process_toolkit.cyber_maturity.json_store import load_master_json, persist_final_json
from process_toolkit.cyber_maturity.update import update_assessment
from process_toolkit.finops.update import update_finops_assessment
from process_toolkit.itsm_maturity.update import update_itsm_maturity_assessment
from process_toolkit.itsm_maturity.validation import validate_itsm_maturity_consistency
from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC
from process_toolkit.schema.finops_json import load_master_finops_json, persist_final_finops_json
from process_toolkit.schema.itsm_maturity_json import load_master_itsm_maturity_json, persist_final_itsm_maturity_json

NO_FILES = {"regenerate_report": False, "regenerate_spreadsheet": False}


def _marked(text, field, old, new, **others):
    data = {"kpis": {field: old, **others}, "notes": [text]}
    before = copy.deepcopy(data)
    data["kpis"][field] = new
    note = mark_replaced_figures(before, data, ("kpis",))
    assert bool(note) is (data["notes"][0] != text)
    return data["notes"][0]


@pytest.mark.parametrize("text, field, old, new, expected", [
    ("CFR is 20% in the logs vs 8% reported.", "change_failure_rate_percentage", "20%", "7.5%", "CFR is 20% (now 7.5%) in the logs vs 8% reported."),
    ("95-minute P1 MTTR", "p1_mttr_minutes", "95", "60", "95-minute (now 60 minutes) P1 MTTR"),
    ("Cloud spend of $9,400,000 a year.", "annual_cloud_spend_estimate", "$9.4M", "$11M", "Cloud spend of $9,400,000 (now $11M) a year."),
    ("We handle 88,000 tickets a year in volume.", "annual_ticket_volume", "88,000", "91,500", "We handle 88,000 (now 91,500) tickets a year in volume."),
    ("Change failure rate is 20% (now 7.5%).", "change_failure_rate_percentage", "7.5%", "6%", "Change failure rate is 20% (now 6%)."),
    ("Change failure rate is 20% (now 7.5%).", "change_failure_rate_percentage", "7.5%", "20%", "Change failure rate is 20%."),
])
def test_a_replaced_figure_is_marked(text, field, old, new, expected):
    assert _marked(text, field, old, new) == expected


@pytest.mark.parametrize("text", [
    "Deflection is 20% on the portal.",  # another measure
    "Change failure rate was 120% or 20.5% by some counts.",  # other numbers
    "Change failure rate fell from 20% to 7.5%.",  # tells of the change already
    "Change failure rate and portal deflection are both 20%.",  # nobody can tell which one is meant
])
def test_other_figures_are_left_alone(text):
    assert _marked(text, "change_failure_rate_percentage", "20%", "7.5%", self_service_deflection_percentage="20%") == text


def test_itsm_update_marks_findings_but_not_the_clients_own_words(isolated_output_dir):
    persist_final_itsm_maturity_json({
        "document_metadata": {"organization_name": "Apex"},
        "executive_summary": {"executive_takeaway": "Change failure rate is 20%."},
        "operational_kpis": {"change_failure_rate_percentage": "20%"},
        "service_management_domains": {"change_and_release": {"change_failure_rate_percentage": "20%", "findings": "Logs show a 20% failure rate."}},
        "stakeholder_interviews": [{"role": "Change lead", "summary": "Our change failure rate is 20%."}],
    })
    result = update_itsm_maturity_assessment("CFR", {"operational_kpis.change_failure_rate_percentage": "7.5%"}, **NO_FILES)
    saved = load_master_itsm_maturity_json()
    assert saved["service_management_domains"]["change_and_release"]["findings"] == "Logs show a 20% (now 7.5%) failure rate."
    assert saved["executive_summary"]["executive_takeaway"] == "Change failure rate is 20% (now 7.5%)."
    assert saved["stakeholder_interviews"][0]["summary"] == "Our change failure rate is 20%."
    assert result["text_note"] == "Text that quoted the earlier value is marked in 2 places: 20% (now 7.5%)."
    assert not [i for i in validate_itsm_maturity_consistency(saved)["issues"] if "Narrative KPI" in i]


def test_finops_update_marks_findings(isolated_output_dir):
    persist_final_finops_json({
        "document_metadata": {"organization_name": "Northwind"}, "executive_summary": {},
        "domains": {"rate_optimization": {"commitment_coverage_percentage": "44%", "findings": "Commitment coverage is only 44%."}},
    })
    result = update_finops_assessment("Coverage", {"domains.rate_optimization.commitment_coverage_percentage": "70%"}, **NO_FILES)
    assert load_master_finops_json()["domains"]["rate_optimization"]["findings"] == "Commitment coverage is only 44% (now 70%)."
    assert "text_note" in result


@pytest.mark.parametrize("spec", [C2M2_SPEC, NIST_CSF_SPEC], ids=["c2m2", "nist_csf"])
def test_cyber_update_marks_the_takeaway(spec, isolated_output_dir):
    persist_final_json(spec, {
        "document_metadata": {"organization_name": "Acme"}, "executive_summary": {"executive_takeaway": "MFA coverage stands at 62%."},
        "operational_kpis": {"mfa_coverage_percentage": "62%"},
    })
    result = update_assessment(spec, field_updates={"operational_kpis.mfa_coverage_percentage": "90%"})
    assert load_master_json(spec)["executive_summary"]["executive_takeaway"] == "MFA coverage stands at 62% (now 90%).", result
    assert "text_note" in result
