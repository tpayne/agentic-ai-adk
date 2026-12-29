"""Tests for WebClient confidence, assumptions & evidence gaps querying and rendering."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEBCLIENT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = WEBCLIENT_ROOT.parents[2]
EXAMPLES = REPO_ROOT / "samples/GCP/ProcessEngineering/examples"


def test_webclient_and_backends_expose_confidence_querying():
    app = (WEBCLIENT_ROOT / "public/app.js").read_text(encoding="utf-8")
    css = (WEBCLIENT_ROOT / "public/style.css").read_text(encoding="utf-8")
    adk_agent = (REPO_ROOT / "samples/GCP/ProcessEngineering/process_agents/common/agent.py").read_text(encoding="utf-8")
    ns_cli = (REPO_ROOT / "samples/Neurosan/ProcessEngineering/cli.py").read_text(encoding="utf-8")
    mcp_srv = (REPO_ROOT / "samples/MCP/ProcessToolkitServer/server.py").read_text(encoding="utf-8")

    assert 'addButton(\n      "Ask confidence & gaps",' in app
    assert "function buildClientConfidenceFallback(" in app
    assert "function buildConfidenceReportElement(" in app
    assert "function appendAssessmentConfidencePanel(" in app
    assert 'String(view || "").trim().toLowerCase() === "confidence"' in app
    assert "/artifacts/${encodeURIComponent(artifact)}/confidence" in app

    # Modern Web Guidance: container-query responsive table + accessible details disclosure
    assert "container-type: inline-size;" in css
    assert "@container (width < 520px)" in css
    assert ".confidence-disclosure::details-content" in css

    assert '@web_app.route("/artifacts/<name>/confidence", methods=["GET"])' in adk_agent
    assert '@web_app.route("/artifacts/<name>/confidence", methods=["GET"])' in ns_cli
    assert "def get_assessment_confidence_report(" in mcp_srv


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_client_confidence_fallback_runs_cleanly_in_node():
    app = (WEBCLIENT_ROOT / "public/app.js").read_text(encoding="utf-8")

    def part(start: str, end: str) -> str:
        begin = app.index(start)
        return app[begin:app.index(end, begin)]

    source = "\n".join([
        part("  function assessmentValue(", "  function appendAssessmentMetric("),
        part("  function buildClientConfidenceFallback(", "  function confidenceBandClass("),
        f"const finopsData = {json.dumps(json.loads((EXAMPLES / 'FinOps/finops_data.json').read_text(encoding='utf-8')))};",
        "const rFinops = buildClientConfidenceFallback(finopsData, 'finops');",
        "const rNulls = buildClientConfidenceFallback({ executive_summary: null, assessment_confidence: null, domains: null }, 'itsm_maturity');",
        "const rItsm58 = buildClientConfidenceFallback({ assessment_confidence: { overall_confidence_pct: 58 } }, 'itsm_maturity');",
        "const rFinops58 = buildClientConfidenceFallback({ assessment_confidence: { overall_confidence_pct: 58 } }, 'finops');",
        "const rFull = buildClientConfidenceFallback({ assessment_confidence: { overall_confidence_pct: 100, overall_confidence_label: 'High' } }, 'finops');",
        "process.stdout.write(JSON.stringify({ finops: rFinops, nulls: rNulls, itsm58: rItsm58, finops58: rFinops58, full: rFull }));",
    ])
    done = subprocess.run(["node", "-"], input=source, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["finops"]["current_confidence"]["pct"] == 82
    assert out["finops"]["current_confidence"]["label"] == "High"
    # The page shows no level, projection or assumption that the assessment does not hold.
    assert out["nulls"]["current_confidence"]["pct"] is None and out["nulls"]["current_confidence"]["label"] == "Not recorded"
    assert out["nulls"]["assumptions"] == []
    assert all("pct" not in report["projected_confidence"] for report in out.values())
    assert out["itsm58"]["current_confidence"]["label"] == "Low"
    assert out["finops58"]["current_confidence"]["label"] == "Medium"
    assert out["full"]["current_confidence"]["pct"] == 100


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_render_assessment_overview_hides_non_assessment_artifacts():
    app = (WEBCLIENT_ROOT / "public/app.js").read_text(encoding="utf-8")
    begin = app.index("  function renderAssessmentOverview(")
    snippet = app[begin:begin + 500]
    assert '!["finops", "itsm_maturity", "c2m2", "nist_csf"].includes(artifact)' in snippet
    assert "overview.hidden = true;" in snippet
