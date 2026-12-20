"""What-if assumptions and baseline comparison over the shipped example assessments."""

import json
import shutil
from pathlib import Path

import pytest

from process_toolkit.assessment.baselines import (
    compare_assessment_to_baseline,
    list_assessment_baselines,
    save_assessment_baseline,
)
from process_toolkit.finops.simulation import simulate_finops_savings_and_risk
from process_toolkit.itsm_maturity.simulation import simulate_itsm_maturity_impact

EXAMPLES = Path(__file__).resolve().parents[4] / "samples/GCP/ProcessEngineering/examples"
FILES = {
    "finops": EXAMPLES / "FinOps/finops_data.json",
    "itsm_maturity": EXAMPLES / "ITSM_Maturity/itsm_maturity_data.json",
}
DOMAINS_KEY = {"finops": "domains", "itsm_maturity": "service_management_domains"}
BOTH = pytest.mark.parametrize("schema_type", list(FILES))


@pytest.fixture(autouse=True)
def example_assessments(isolated_output_dir):
    for path in FILES.values():
        shutil.copy(path, isolated_output_dir / path.name)
    return isolated_output_dir


def _edit(output_dir, schema_type, change):
    path = output_dir / FILES[schema_type].name
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("simulate, override", [
    (simulate_finops_savings_and_risk, {"target_commitment_coverage_pct": 95}),
    (simulate_itsm_maturity_impact, {"target_self_service_deflection_pct": 70}),
])
def test_override_changes_the_result_and_is_disclosed(simulate, override, example_assessments):
    before = {p.name: p.read_bytes() for p in example_assessments.glob("*.json")}
    default, what_if = simulate(), simulate(assumptions=override)
    assert what_if["projected_annual_savings"] > default["projected_annual_savings"]
    assert what_if["overridden_assumptions"] == override
    assert not default["overridden_assumptions"]
    # Unset (None) arguments are what the agents send by default.
    assert simulate(assumptions=dict.fromkeys(override)) == default
    assert {p.name: p.read_bytes() for p in example_assessments.glob("*.json")} == before


@pytest.mark.parametrize("simulate", [simulate_finops_savings_and_risk, simulate_itsm_maturity_impact])
@pytest.mark.parametrize("bad", [{"unknown": 1}, "over", "text"])
def test_invalid_assumptions_are_refused(simulate, bad):
    if isinstance(bad, str):
        name = next(iter(simulate(assumptions={"unknown": 1})["supported_assumptions"]))
        bad = {name: 400 if bad == "over" else "lots"}
    result = simulate(assumptions=bad)
    assert result["status"] == "ERROR" and "projected_annual_savings" not in result


@BOTH
def test_unchanged_assessment_shows_no_progress(schema_type):
    saved = save_assessment_baseline(schema_type, "Q1 / board")
    result = compare_assessment_to_baseline(schema_type, "q1 / BOARD")
    assert result["baseline"]["baseline_id"] == saved["baseline_id"]
    assert result["overall"]["direction"] == "unchanged"
    assert {d["direction"] for d in result["domains"]} == {"unchanged"}
    assert result["score_changes"] == [] and result["caveats"] == []


@BOTH
def test_missing_side_and_rescoring_are_not_progress(schema_type, example_assessments):
    save_assessment_baseline(schema_type)
    names = []

    def change(data):
        domains = data[DOMAINS_KEY[schema_type]]
        names.extend(list(domains)[:3])
        domains[names[0]]["maturity"] = ""
        top = "Run" if schema_type == "finops" else "Optimizing"
        domains[names[1]]["maturity"] = top
        domains[names[2]].update(maturity=top, findings="New evidence")

    _edit(example_assessments, schema_type, change)
    result = compare_assessment_to_baseline(schema_type)
    directions = {d["domain"]: d["direction"] for d in result["domains"]}
    assert [directions[n] for n in names] == ["not_comparable", "rescored", "improved"]
    assert any(names[0] in c for c in result["caveats"])
    assert any(names[1] in c for c in result["caveats"])


def test_lower_is_better_kpis_improve_when_they_fall(example_assessments):
    save_assessment_baseline("itsm_maturity")

    def change(data):
        data["operational_kpis"]["change_failure_rate_percentage"] = "8%"
        data["operational_kpis"]["first_contact_resolution_percentage"] = "50%"

    _edit(example_assessments, "itsm_maturity", change)
    kpis = {k["field"]: k["direction"] for k in compare_assessment_to_baseline("itsm_maturity")["kpis"]}
    assert kpis["change_failure_rate_percentage"] == "improved"
    assert kpis["first_contact_resolution_percentage"] == "declined"


def test_practices_scored_by_dimensions_are_compared(example_assessments):
    save_assessment_baseline("itsm_maturity")
    _edit(example_assessments, "itsm_maturity",
          lambda data: data["practice_assessments"][0]["current_dimensions"].update(governance=4, automation=3))
    changes = compare_assessment_to_baseline("itsm_maturity")["score_changes"]
    assert [(c["name"], c["direction"]) for c in changes] == [("Service Strategy & Portfolio Governance", "improved")]


@BOTH
def test_missing_data_and_unknown_baselines(schema_type, example_assessments):
    assert compare_assessment_to_baseline(schema_type)["status"] == "NO_BASELINE"
    save_assessment_baseline(schema_type, "../../escape")
    assert len(list(example_assessments.glob(f"assessment_baselines/{schema_type}/*.json"))) == 1
    assert list_assessment_baselines(schema_type)["count"] == 1
    assert compare_assessment_to_baseline(schema_type, "nope")["status"] == "NOT_FOUND"
    (example_assessments / FILES[schema_type].name).unlink()
    assert save_assessment_baseline(schema_type)["status"] == "NO_DATA"
    assert compare_assessment_to_baseline(schema_type)["status"] == "NO_DATA"


def test_other_schemas_are_rejected():
    with pytest.raises(ValueError):
        save_assessment_baseline("togaf")
