"""Updates must not overwrite ratings for domains they do not affect."""

import json
import shutil

import pytest

from process_toolkit.finops.interview import record_finops_interview_response
from process_toolkit.finops.update import _recalculate_maturities_and_score, update_finops_assessment
from process_toolkit.itsm_maturity.interview import record_itsm_maturity_interview_response
from process_toolkit.itsm_maturity.update import update_itsm_maturity_assessment

from test_what_if_and_baselines import DOMAINS_KEY, FILES

QUIET = {"regenerate_report": False, "regenerate_spreadsheet": False, "regenerate_deck": False}


@pytest.fixture(autouse=True)
def example_assessments(isolated_output_dir):
    for path in FILES.values():
        shutil.copy(path, isolated_output_dir / path.name)
    return isolated_output_dir


def _load(output_dir, kind):
    return json.loads((output_dir / FILES[kind].name).read_text(encoding="utf-8"))


def _ratings(output_dir, kind):
    return {k: v["maturity"] for k, v in _load(output_dir, kind)[DOMAINS_KEY[kind]].items()}


def test_finops_update_rerates_only_the_affected_domain(example_assessments):
    before = _ratings(example_assessments, "finops")
    result = update_finops_assessment("move commitment coverage from 82% to 20%", **QUIET)
    after = _ratings(example_assessments, "finops")
    assert result["status"] == "SUCCESS"
    assert {k for k in after if after[k] != before[k]} <= {"rate_optimization"}


def test_finops_changed_answers_do_rerate(example_assessments):
    domain = "domains.cost_allocation_and_metadata."
    update_finops_assessment("", {domain + "allocation_percentage": "5%", domain + "tagging_compliance_percentage": "5%"}, **QUIET)
    data = _load(example_assessments, "finops")
    kept = data["domains"]["cost_allocation_and_metadata"]["maturity"]
    _recalculate_maturities_and_score(data)
    assert kept == data["domains"]["cost_allocation_and_metadata"]["maturity"]


def test_itsm_kpi_update_keeps_every_capability_rating(example_assessments):
    before = _ratings(example_assessments, "itsm_maturity")
    update_itsm_maturity_assessment("Drop change failure rate from 12% to 4.5%. FCR up to 81%", **QUIET)
    assert _ratings(example_assessments, "itsm_maturity") == before


@pytest.mark.parametrize("kind, update, rating", [
    ("finops", update_finops_assessment, "Crawl"),
    ("itsm_maturity", update_itsm_maturity_assessment, "Optimizing"),
])
def test_stated_rating_stands_and_blank_rating_is_filled(example_assessments, kind, update, rating):
    stated, blank = list(_ratings(example_assessments, kind))[:2]
    key = DOMAINS_KEY[kind]
    update("", {f"{key}.{stated}.maturity": rating, f"{key}.{blank}.maturity": ""}, **QUIET)
    after = _ratings(example_assessments, kind)
    assert after[stated] == rating and after[blank]
    update("", {"document_metadata.version": "9"}, **QUIET)
    assert _ratings(example_assessments, kind) == after


@pytest.mark.parametrize("kind, record", [
    ("finops", record_finops_interview_response),
    ("itsm_maturity", record_itsm_maturity_interview_response),
])
def test_interview_answer_keeps_other_ratings(example_assessments, kind, record):
    before = _ratings(example_assessments, kind)
    record(field_updates={"document_metadata.version": "9"})
    assert _load(example_assessments, kind)["document_metadata"]["version"] == "9"
    assert _ratings(example_assessments, kind) == before
