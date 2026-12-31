"""Fixes from the review of the FinOps and ITSM parity work."""

import copy
import json

import pytest

from process_toolkit.assessment.guards import restore_only
from process_toolkit.assessment.quoted_figures import mark_replaced_figures
from process_toolkit.assessment.views import saved_rating_views, suggested_rating_views
from process_toolkit.finops.etl import etl_merge_finops_extractions
from process_toolkit.finops.update import _resolve_preset, update_finops_assessment
from process_toolkit.finops.validation import suggest_finops_maturity_rating
from process_toolkit.itsm_maturity.validation import _claims
from process_toolkit.schema.finops_json import load_master_finops_json, persist_authored_finops_json, persist_final_finops_json
from process_toolkit.schema.itsm_maturity_json import persist_final_itsm_maturity_json

AREA = "cost_allocation_and_metadata"


@pytest.fixture(autouse=True)
def _output(tmp_path, monkeypatch):
    monkeypatch.setattr("process_toolkit.paths.OUTPUT_DIR", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize("text, values, expected", [
    ("Cloud spend is $2M a year.", ["$2M", "$1.5M", "$1.2M"], "Cloud spend is $2M (now $1.2M) a year."),
    ("Cloud spend is $2M a year.", ["$2M", "$1.5M", "$2M"], "Cloud spend is $2M a year."),
    ("Coverage is 40% (now 50%) and cloud spend is $2M.", ["$2M", "$1.5M"], "Coverage is 40% (now 50%) and cloud spend is $2M (now $1.5M)."),
    ("Cloud spend is $2M (now $1.5M), of which $1.5M is cloud compute.", ["$1.5M", "$1.2M"], "Cloud spend is $2M (now $1.2M), of which $1.5M is cloud compute."),
])
def test_a_dollar_figure_keeps_its_mark_over_several_updates(text, values, expected):
    data = {"domains": {"d": {"cloud_spend_usd": values[0]}}, "executive_summary": {"note": text}}
    for value in values[1:]:
        before = copy.deepcopy(data)
        data["domains"]["d"]["cloud_spend_usd"] = value
        mark_replaced_figures(before, data, ["domains"])
    assert data["executive_summary"]["note"] == expected


def test_an_imported_figure_is_not_the_clients_own_rating():
    data = etl_merge_finops_extractions([{"document_metadata": {"organization_name": "Acme"}, "domains": {AREA: {"allocation_percentage": "61%"}}}], persist=False)["data"]
    assert data["domains"][AREA]["maturity"] == "Walk"
    rating = suggest_finops_maturity_rating(data)
    assert rating["overall_suggested_rating"] and rating.get("subjective_overall_rating") is None


def test_a_rating_an_update_calculates_is_not_the_clients_own():
    persist_final_finops_json({"document_metadata": {"organization_name": "Acme"}, "domains": {"budgeting_and_forecasting": {"findings": "None yet."}}})
    update_finops_assessment("61% is allocated", field_updates={f"domains.{AREA}.allocation_percentage": "61%"}, regenerate_report=False, regenerate_spreadsheet=False)
    assert suggest_finops_maturity_rating(load_master_finops_json()).get("subjective_overall_rating") is None


def test_a_rating_the_client_gives_in_an_update_stays_its_own():
    persist_final_finops_json({"document_metadata": {"organization_name": "Acme"}, "domains": {AREA: {"allocation_percentage": "61%"}}})
    update_finops_assessment("we are Run", field_updates={f"domains.{AREA}.maturity": "Run"}, regenerate_report=False, regenerate_spreadsheet=False)
    assert not load_master_finops_json()["domains"][AREA].get("evidence_confidence")


@pytest.mark.parametrize("content", [{"literal_json_path": ""}, {"literal_json_path": None, "domains": {}}, {"literal_json_path": ["a"]}, "literal_json_path", {"domains": {}}])
def test_an_import_agent_needs_a_real_path(content):
    def persist(json_content):
        """d"""
        raise AssertionError("must not be saved")

    assert "only restores" in restore_only(persist)(content)


def test_a_restore_passes_on_only_the_path():
    def persist(json_content):
        """d"""
        return json_content

    assert restore_only(persist)({"literal_json_path": "/a.json", "domains": {"x": 1}}) == {"literal_json_path": "/a.json"}


@pytest.mark.parametrize("name, preset", [("default", "enterprise_default"), ("unweighted", "equal"), ("Cost Reduction", "cost_reduction_sprint"), ("equal", "equal")])
def test_finops_presets_have_short_names(name, preset):
    assert _resolve_preset(name) == preset


@pytest.mark.parametrize("text, claimed", [
    ("ITIL v4 certified and no formal CAB", True),
    ("We have no formal CAB and are ITIL v4 certified.", True),
    ("We have no formal CAB, but we are ITIL v4 certified.", True),
    ("The desk is not staffed at night. The process is ITIL certified.", True),
    ("This is not ITIL certified, PeopleCert endorsed or ISO 20000 certified.", False),
    ("ITIL is a trademark of its owner and ITIL v4 is named for reference.", False),
])
def test_a_denial_of_something_else_does_not_hide_a_claim(text, claimed):
    assert bool(_claims({"note": text})) is claimed


def test_an_authored_finops_area_follows_its_score():
    persist_authored_finops_json({"document_metadata": {"organization_name": "Acme"}, "domains": {AREA: {"maturity": "Run", "score": 1.8, "findings": "Tags are rare."}}})
    assert load_master_finops_json()["domains"][AREA]["maturity"] == "Crawl"


def test_an_authored_finops_area_follows_its_capability_scores():
    persist_authored_finops_json({
        "document_metadata": {"organization_name": "Acme"},
        "domains": {"rate_optimization": {"maturity": "Run", "findings": "On-demand only."}},
        "capabilities": [{"capability": "Rate Optimization", "current_score": 1.8}],
    })
    assert load_master_finops_json()["domains"]["rate_optimization"]["maturity"] == "Crawl"


def test_a_refused_finops_import_tells_the_agent_to_merge_again():
    res = etl_merge_finops_extractions([{"domains": {AREA: {"findings": "No organization."}}}], persist=True)
    assert res["status"] == "ERROR" and "next_step" in res and "persist=True" in res["next_step"]


def test_an_itsm_restore_saves_the_file_as_it_is(tmp_path):
    saved = {"document_metadata": {"organization_name": "Acme"}, "assessment_type": "itsm_maturity",
             "service_management_domains": {"change_and_release": {"maturity": "Defined", "change_failure_rate_percentage": "20%"}}}
    source = tmp_path / "old.json"
    source.write_text(json.dumps(saved), encoding="utf-8")
    assert persist_final_itsm_maturity_json({"literal_json_path": str(source)}).startswith("SUCCESS")
    assert json.loads((tmp_path / "itsm_maturity_data.json").read_text(encoding="utf-8")) == saved


def _chart(block):
    return json.loads(block.split("\n")[1])


@pytest.mark.parametrize("scale, low_high", [("finops", {"low": 2.3, "high": 3.8}), ("itsm", None)])
def test_a_finops_heatmap_uses_its_own_levels(scale, low_high):
    row = {"assessed": True, "current_score": 3.2, "name": "Allocation"}
    profile = {"overall_current": 3.2, "domains": [{"title": "A", "assessed": True, "current_score": 3.2, "capabilities": [row]}]}
    assert _chart(saved_rating_views("X", scale, 5, profile, "capabilities")["chart_blocks"]["heatmap"]).get("thresholds") == low_high


def test_suggested_gauges_name_the_self_rating_and_start_at_the_scale():
    from process_toolkit.c2m2.taxonomy import C2M2_SPEC
    from process_toolkit.cyber_maturity.validation import _suggested_gauge
    from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC

    gauge = _chart(suggested_rating_views("FinOps", "finops", 5, lambda s: "Walk", {"overall_suggested_score": 3.0, "subjective_overall_score": 4.5})["chart_block"])
    assert gauge["targetLabel"] == "Self-rating"
    nist, c2m2 = (_chart(_suggested_gauge(spec, 2, 3)) for spec in (NIST_CSF_SPEC, C2M2_SPEC))
    assert (nist["min"], c2m2["min"]) == (1, 0) and nist["targetLabel"] == "Self-rating"


def test_itsm_etl_normalizes_practice_id_to_id_and_deduplicates():
    from process_toolkit.itsm_maturity.etl import etl_merge_itsm_maturity_extractions

    merged = etl_merge_itsm_maturity_extractions([
        {"document_metadata": {"organization_name": "Acme"}, "practice_assessments": [{"practice_id": "2.2", "assessed": True, "current_score": 2.5}]},
        {"practice_assessments": [{"practice_id": "2.2", "assessed": True, "current_score": 2.5}]},
    ], persist=False)["data"]
    assert len(merged["practice_assessments"]) == 1
    assert merged["practice_assessments"][0]["id"] == "2.2"
    assert "practice_id" not in merged["practice_assessments"][0]
