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


@pytest.mark.parametrize("framework, scores", [
    ("finops", {"Crawl": 1.5, "Walk": 3, "Run": 4.5, "Not run": None}),
    ("itsm", {"Initial": 1, "Managed": 4, "Optimizing": 4.8, "Q2 2026": None, "3.2 / 5": 3.2}),
    ("c2m2", {"Not Performed": 0, "Initiated": 1, "Performed": 2, "Managed": 3}),
    ("nist_csf", {"Risk-Informed": 2, "Tier 3": 3, "Adaptive": 4}),
])
def test_level_names_have_the_servers_scores(framework, scores):
    assert _run("Object.fromEntries(input.names.map((n) => [n, maturityLabelToNum(n, input.framework)]))", names=list(scores), framework=framework) == scores


def test_finops_heatmap_and_radar_come_from_the_saved_assessment():
    charts = _run('["heatmap", "radar"].flatMap((view) => buildChartSpecsFromJsonArtifact("finops", input.data, view))', data=_example("finops"))
    assert [c["type"] for c in charts] == ["heatmap", "radar"]
    assert charts[0]["thresholds"] == {"low": 2.3, "high": 3.8} and len(charts[1]["series"]) == 2


def test_itsm_radar_reads_dimensions_imported_from_a_workbook():
    row = {f"{k}_current": 2 for k in ("governance", "process", "people", "automation", "metrics")}
    charts = _run('buildChartSpecsFromJsonArtifact("itsm_maturity", input.data, "radar")', data={"dimension_assessments": [row]})
    assert [s["name"] for s in charts[0]["series"]] == ["Current"] and charts[0]["series"][0]["values"] == [2] * 5


def test_a_missing_target_is_not_scored():
    rows = [{"practice": "A", "current_score": 2.0, "target_score": 3.0}, {"practice": "B", "current_score": 1.0}]
    chart = _run('buildChartSpecsFromJsonArtifact("itsm_maturity", input.data, "heatmap")', data={"practice_assessments": rows})[0]
    assert chart["values"] == [[2, 3], [1, None]] and chart["cellLabels"][1] == ["1.0", "—"]


def test_actions_csv_includes_who_and_how_much():
    row = {"recommendation_id": "REC-1", "title": "Tag", "owner": "CFO", "success_measure": "90% tagged", "benefit_low_usd": 1, "benefit_high_usd": 3}
    table = list(csv.DictReader(io.StringIO(_run("assessmentActionsCsv(input.data)", data={"actionable_recommendations": [row]}))))
    assert table[0]["ID"] == "REC-1" and table[0]["Owner"] == "CFO" and table[0]["Success measure"] == "90% tagged"
    assert (table[0]["Lowest benefit (USD)"], table[0]["Highest benefit (USD)"]) == ("1", "3")


def test_compare_matches_items_case_insensitively_and_reads_domain_kpis():
    before = {
        "document_metadata": {"organization_name": "Acme"},
        "practice_assessments": [{"id": "2.1", "practice": "incident management", "current_score": 2.0}],
        "service_management_domains": {"change_and_release": {"change_failure_rate_percentage": "20%"}},
    }
    after = {
        "document_metadata": {"organization_name": "Acme"},
        "practice_assessments": [{"id": "2.1", "practice": "Incident Management", "current_score": 3.5}],
        "operational_kpis": {"change_failure_rate_percentage": "8%"},
    }
    diff = _run('compareAssessments(input.a, input.b, "itsm_maturity")', a=before, b=after)
    assert [(i["name"], i["before"], i["after"], i["change"]) for i in diff["items"]] == [("Incident Management", 2, 3.5, "improved")]
    assert [(k["before"], k["after"]) for k in diff["kpis"]] == [("20%", "8%")]
