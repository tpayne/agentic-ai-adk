"""Free-text updates and interview notes must store the value the user actually gave."""

import pytest

from process_toolkit.finops import update as finops
from process_toolkit.finops.validation import _extract_finops_signals_from_notes
from process_toolkit.itsm_maturity import update as itsm
from process_toolkit.itsm_maturity.etl import _extract_csv_itsm_telemetry_hints
from process_toolkit.itsm_maturity.simulation import format_benefit_range


def _values(parsed):
    """Flattens the parser result to its leaf values."""
    out = []
    for value in parsed.values():
        out.extend(_values(value) if isinstance(value, dict) else [value])
    return [str(v) for v in out]


@pytest.mark.parametrize("parse, text, new, old", [
    (finops._parse_metrics_from_text, "Increase commitment coverage from 60% to 75%", "75", "60"),
    (finops._parse_metrics_from_text, "move forecast variance from 12% to 6%", "6", "12"),
    (itsm._parse_metrics_from_text, "Change failure rate went from 12% to 8%", "8", "12"),
    (itsm._parse_metrics_from_text, "Reduce P1 MTTR from 90 to 45 minutes", "45", "90"),
])
def test_from_x_to_y_stores_the_new_value(parse, text, new, old):
    values = " ".join(_values(parse(text)))
    assert new in values and old not in values


@pytest.mark.parametrize("parse, text, expected", [
    (finops._parse_metrics_from_text, "annual cloud spend is $18.5M", "18.5"),
    (finops._parse_metrics_from_text, "annual spend is $18.5 million", "18.5"),
    (itsm._parse_metrics_from_text, "annual ops spend is $12.5 million", "12.5"),
    (itsm._parse_metrics_from_text, "annual ops spend is $1,200,000", "1,200,000"),
])
def test_money_keeps_decimals_and_thousands(parse, text, expected):
    assert expected in " ".join(_values(parse(text)))


@pytest.mark.parametrize("text", ["unallocated spend is 8%", "CPU utilization is 22%"])
def test_lookalike_metrics_are_not_recorded(text):
    assert not finops._parse_metrics_from_text(text)


def test_notes_do_not_match_inside_other_words():
    text = "Our primary provider is Azure with 80% of spend"
    assert not _extract_finops_signals_from_notes(text)


@pytest.mark.parametrize("text", ["drop change failure rate to 8%", "Drop P1 MTTR to 45 minutes"])
def test_dropping_a_metric_is_not_a_scope_exclusion(text):
    assert not any(itsm._parse_scope_filters_from_text(text).values())


def test_real_scope_exclusion_still_works():
    assert any(itsm._parse_scope_filters_from_text("Omit CMDB").values())


def test_excluding_an_area_keeps_capabilities_without_a_domain():
    data = {"domains": {}, "capabilities": [
        {"capability": "Rate Optimization", "current_score": 3},
        {"capability": "Forecasting", "current_score": 2},
    ]}
    finops._apply_finops_scope_filter(data, exclude_areas=["Forecasting"])
    assert [c["capability"] for c in data["capabilities"]] == ["Rate Optimization"]


@pytest.mark.parametrize("upsert", [finops._upsert_finops_list_records, itsm._upsert_itsm_list_records])
def test_new_records_never_reuse_an_existing_id(upsert):
    data = {"actionable_recommendations": [{"id": "REC-02", "title": "a"}, {"id": "REC-03", "title": "b"}]}
    upsert(data, "actionable_recommendations", [{"title": "c"}], "REC")
    ids = [r["id"] for r in data["actionable_recommendations"]]
    assert len(ids) == 3 == len(set(ids))


def test_ticket_export_is_read_to_the_end(tmp_path):
    path = tmp_path / "tickets.csv"
    path.write_text("priority,mttr_minutes,fcr\n" + "P3,10,yes\n" * 30000 + "P1,600,no\n" * 30000, encoding="utf-8-sig")
    hints = " ".join(str(v) for v in _values(_extract_csv_itsm_telemetry_hints(str(path))))
    assert "600" in hints and "60000" in hints


def test_benefit_range_keeps_distinct_ends():
    low, high = format_benefit_range(15100, 24000).removesuffix("/yr").split(" - ")
    assert low != high
