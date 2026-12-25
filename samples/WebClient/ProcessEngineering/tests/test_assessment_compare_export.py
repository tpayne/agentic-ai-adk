"""Runs the assessment export and comparison helpers from public/app.js in Node."""

import csv
import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEBCLIENT_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = WEBCLIENT_ROOT.parents[1] / "GCP/ProcessEngineering/examples"
FILES = {
    "finops": EXAMPLES / "FinOps/finops_data.json",
    "itsm_maturity": EXAMPLES / "ITSM_Maturity/itsm_maturity_data.json",
    "c2m2": EXAMPLES / "C2M2/c2m2_data.json",
    "nist_csf": EXAMPLES / "NIST_CSF/nist_csf_data.json",
}
TOP_LEVEL = {"finops": "Run", "itsm_maturity": "Optimizing", "c2m2": "MIL3", "nist_csf": "Tier 4"}

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")


def _run(expression, **values):
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")

    def part(start, end):
        begin = app.index(start)
        return app[begin:app.index(end, begin)]

    source = "\n".join([
        part("  function assessmentValue(", "  function appendAssessmentMetric("),
        part("  function practiceResponseCounts(", "  function appendPracticeResponses("),
        part("  function assessmentActionsCsv(", "  function appendAssessmentChanges("),
        part("  function maturityLabelToNum(", "  const ALLOWED_INLINE_ARTIFACT_KEYS = "),
        f"const input = {json.dumps(values)};",
        f"process.stdout.write(JSON.stringify({expression}));",
    ])
    done = subprocess.run(["node", "-"], input=source, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _example(kind):
    return json.loads(FILES[kind].read_text(encoding="utf-8"))


@pytest.mark.parametrize("kind", list(FILES))
def test_actions_csv_has_one_row_per_recommendation(kind):
    data = _example(kind)
    rows = list(csv.DictReader(io.StringIO(_run("assessmentActionsCsv(input.data)", data=data))))
    assert [r["ID"] for r in rows] == [r["id"] for r in data["actionable_recommendations"]]
    assert rows[0]["Action plan"].split("\n") == data["actionable_recommendations"][0]["action_plan"]
    assert all(r["Capability / practice"] for r in rows)


def test_actions_csv_neutralises_formulas_and_handles_no_actions():
    data = {"actionable_recommendations": [{"id": 1, "title": '=HYPERLINK("x")', "domain": " +1", "effort": "Low, quick"}]}
    row = next(csv.DictReader(io.StringIO(_run("assessmentActionsCsv(input.data)", data=data))))
    assert (row["Action"], row["Domain"], row["Effort"]) == ("'=HYPERLINK(\"x\")", "' +1", "Low, quick")
    assert _run("assessmentActionsCsv(input.data)", data={}) == ""


@pytest.mark.parametrize("kind, key", [
    ("finops", "domains"), ("itsm_maturity", "service_management_domains"),
    ("c2m2", "c2m2_domains"), ("nist_csf", "csf_functions"),
])
def test_comparison_separates_progress_from_other_changes(kind, key):
    before, after = _example(kind), _example(kind)
    same = _run("compareAssessments(input.a, input.b, input.kind)", a=before, b=after, kind=kind)
    assert same["overall"]["change"] == "unchanged"
    assert {d["change"] for d in same["domains"]} == {"unchanged"}
    assert (same["items"], same["kpis"], same["caveats"]) == ([], [], [])

    top = TOP_LEVEL[kind]
    gone, rerated, better = list(after[key])[:3]
    after[key][gone]["maturity"] = ""
    after[key][rerated]["maturity"] = top
    after[key][better].update(maturity=top, findings="New evidence")
    result = _run("compareAssessments(input.a, input.b, input.kind)", a=before, b=after, kind=kind)
    assert [d["change"] for d in result["domains"][:3]] == ["not comparable", "re-rated", "improved"]
    assert len(result["caveats"]) == 2


def test_only_matching_assessments_are_accepted():
    for kind in FILES:
        assert _run("assessmentKind(input.data)", data=_example(kind)) == kind
    for other in ({}, [], None, {"executive_summary": {}}, {"domains": {}}):
        assert _run("assessmentKind(input.data)", data=other) == ""


@pytest.mark.parametrize("count, shown, title_end", [(24, 24, "Heatmap"), (30, 24, "(first 24 of 30)")])
def test_practice_heatmap_fits_the_renderer_and_says_when_it_is_cut(count, shown, title_end):
    data = {"practice_assessments": [{"practice": f"P{i}", "current_score": 2} for i in range(count)]}
    chart = _run('buildChartSpecsFromJsonArtifact("itsm_maturity", input.data, "heatmap")[0]', data=data)
    assert len(chart["rows"]) == shown and chart["title"].endswith(title_end)
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")
    assert "rows.length > 24 ||" in app  # the renderer limit this follows


def test_all_c2m2_objectives_reach_the_heatmaps():
    charts = _run('buildChartSpecsFromJsonArtifact("c2m2", input.data, "heatmap")', data=json.loads((EXAMPLES / "C2M2/c2m2_data.json").read_text(encoding="utf-8")))
    assert [len(c["rows"]) for c in charts] == [24, 19]
    assert [c["title"] for c in charts] == ["C2M2 Objective Heatmap (1 of 2)", "C2M2 Objective Heatmap (2 of 2)"]
    assert charts[1]["rows"][-1].startswith("PROGRAM-3")


def test_c2m2_overview_counts_practice_responses():
    data = _example("c2m2")
    counts = dict(_run("practiceResponseCounts(input.data)", data=data))
    assert counts.pop("Practices answered") == "356 of 356" and sum(counts.values()) == 356
    for response, count in counts.items():
        assert count == sum(r["response"] == response for r in data["practice_responses"])
    assert _run("practiceResponseCounts(input.data)", data={"practice_responses": []}) == []


def test_nist_csf_overview_counts_subcategory_responses():
    data = _example("nist_csf")
    counts = dict(_run("practiceResponseCounts(input.data)", data=data))
    assert counts.pop("Subcategories answered") == f"{len(data['subcategory_responses'])} of 106"
    assert sum(counts.values()) == len(data["subcategory_responses"])
    assert _run("practiceResponseCounts(input.data)", data={"subcategory_responses": []}) == []


def test_dimension_scored_practices_reach_the_heatmap_and_comparison():
    before, after = _example("itsm_maturity"), _example("itsm_maturity")
    assert "current_score" not in before["practice_assessments"][0]
    chart = _run('buildChartSpecsFromJsonArtifact("itsm_maturity", input.data, "heatmap")[0]', data=before)
    assert len(chart["rows"]) == 24
    assert chart["values"][0] == [2.9, 3.85]  # 10/20 and 15/20 on the server's 1.0-4.8 scale
    after["practice_assessments"][0]["current_dimensions"].update(governance=4, automation=3)
    items = _run('compareAssessments(input.a, input.b, "itsm_maturity")', a=before, b=after)["items"]
    assert [(i["before"], i["change"]) for i in items] == [(2.9, "improved")]
