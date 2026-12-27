"""Problems found in the second live FinOps run after the parity review."""

import pytest

from process_toolkit.finops.etl import etl_merge_finops_extractions
from process_toolkit.finops.interview import record_finops_interview_response as record
from process_toolkit.finops.update import _parse_metrics_from_text as parse
from process_toolkit.finops.validation import suggest_finops_maturity_rating
from process_toolkit.itsm_maturity.interview import record_itsm_maturity_interview_response as record_itsm
from process_toolkit.itsm_maturity.update import _parse_metrics_from_text as parse_itsm
from process_toolkit.schema.finops_json import load_master_finops_json

SCOPE = ["Cost Allocation", "Rate Optimization", "Sustainability"]
ALLOCATION = "About 61% of our spend is allocated to teams via AWS tags; shared networking costs are split manually in a spreadsheet."


@pytest.mark.parametrize("text, field, value", [
    (ALLOCATION, "cost_allocation_and_metadata.allocation_percentage", "61%"),
    ("~72% allocated; monthly showback only", "cost_allocation_and_metadata.allocation_percentage", "72%"),
    ("42% commitment coverage on AWS", "rate_optimization.commitment_coverage_percentage", "42%"),
    ("we have 35% reservation coverage", "rate_optimization.commitment_coverage_percentage", "35%"),
    ("Variance ~18%", "budgeting_and_forecasting.historical_variance_percentage", "18%"),
    ("30% of spend is not allocated", "cost_allocation_and_metadata.allocation_percentage", None),
    ("30% tag coverage", "rate_optimization.commitment_coverage_percentage", None),
])
def test_a_figure_is_read_on_either_side_of_its_name(text, field, value):
    assert parse(text).get(f"domains.{field}") == value


def test_itsm_reads_the_interviews_own_example_answer():
    found = parse_itsm("CFR ~14%, 30% standard changes; weekly manual CAB reviews everything")
    assert sorted(found.values()) == ["14%", "30%"]


@pytest.mark.parametrize("scope", [None, [], ["Full framework"]])
def test_a_resumed_interview_keeps_its_scope_and_rates_the_answer(scope, isolated_output_dir):
    record(response_status="start", organization_name="Galloway", scope_areas=SCOPE)
    record(answer_text="$4M a year")
    record(answer_text=ALLOCATION)
    record(response_status="not_known", answer_text="Not known, Finance owns it")
    record(response_status="not_applicable", answer_text="N/A, out of scope")
    resumed = record(response_status="start", organization_name="Galloway", scope_areas=scope)
    assert resumed["scope_areas"] == SCOPE and resumed["status"] == "COMPLETE"
    assert ("scope_note" in resumed) is (scope is not None)
    rating = record(response_status="finalize")["suggested_rating"]
    assert [d["area_key"] for d in rating["domain_ratings"]] == ["cost_allocation_and_metadata"]
    assert rating["domain_ratings"][0]["subjective_rating"] is None and rating["subjective_overall_rating"] is None


def test_the_user_can_still_widen_the_scope(isolated_output_dir):
    record(response_status="start", organization_name="Galloway", scope_areas=SCOPE)
    assert record(response_status="start", answer_text="Change the scope to the full framework")["mode"] == "full"


def test_a_resumed_itsm_interview_keeps_its_scope(isolated_output_dir):
    first = record_itsm(response_status="start", organization_name="Apex", scope_areas=["Incident", "CMDB"])
    assert first["mode"] == "partial"
    assert record_itsm(response_status="start", organization_name="Apex", scope_areas=[])["scope_areas"] == first["scope_areas"]


@pytest.mark.parametrize("tagged, saved, conflicts", [(675, "85% (Claimed) vs 67.5% (Observed in FOCUS CSV)", 1), (830, "85%", 0)])
def test_a_claimed_allocation_is_checked_against_the_billing_export(tagged, saved, conflicts, isolated_output_dir, tmp_path):
    folder = tmp_path / "source"
    folder.mkdir()
    (folder / "bill.csv").write_text(f"ProviderName,EffectiveCost,Tags\nAWS,{tagged},Owner=Ops\nAWS,{1000 - tagged},\n")
    result = etl_merge_finops_extractions(
        [{"document_metadata": {"organization_name": "Northwind"}, "domains": {"cost_allocation_and_metadata": {"allocation_percentage": "85%"}}}],
        source_directory=str(folder),
    )
    assert load_master_finops_json()["domains"]["cost_allocation_and_metadata"]["allocation_percentage"] == saved
    assert ("67.5%" in str(result.get("coverage_note"))) is bool(conflicts)


def test_non_production_figures_are_not_rated_as_production():
    def rate(finding):
        data = {"domains": {"workload_optimization": {"average_cpu_utilization": "22% avg non-prod CPU", "findings": finding}}}
        return [d["suggested_rating"] for d in suggest_finops_maturity_rating(data)["domain_ratings"]]

    assert rate("Non-production instances run 24/7 with no off-hours scheduler.") == ["Crawl"]
    assert rate("Non-production instances no longer run 24/7.") == []
