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
    assert out["finops"]["projected_confidence"]["pct"] >= 82
    assert len(out["finops"]["assumptions"]) >= 1

    # Null-safety & ITSM 60% Medium floor vs FinOps 55% Medium floor
    assert out["nulls"]["current_confidence"]["pct"] == 30
    assert out["nulls"]["projected_confidence"]["pct"] >= out["nulls"]["current_confidence"]["pct"]
    assert out["itsm58"]["current_confidence"]["label"] == "Low"
    assert out["finops58"]["current_confidence"]["label"] == "Medium"
    # 100% cap check: projected must never drop below current
    assert out["full"]["current_confidence"]["pct"] == 100
    assert out["full"]["projected_confidence"]["pct"] == 100


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_render_assessment_overview_hides_non_assessment_artifacts():
    app = (WEBCLIENT_ROOT / "public/app.js").read_text(encoding="utf-8")
    begin = app.index("  function renderAssessmentOverview(")
    snippet = app[begin:begin + 500]
    assert '!["finops", "itsm_maturity", "c2m2", "nist_csf"].includes(artifact)' in snippet
    assert "overview.hidden = true;" in snippet


def test_adk_flask_confidence_endpoint_status_codes(tmp_path, monkeypatch):
    import importlib
    import os
    import sys

    from process_toolkit import paths as toolkit_paths

    gcp_root = str(REPO_ROOT / "samples/GCP/ProcessEngineering")
    if gcp_root not in sys.path:
        sys.path.insert(0, gcp_root)
    os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")

    monkeypatch.setattr(toolkit_paths, "OUTPUT_DIR", str(tmp_path))
    agent_mod = importlib.import_module("process_agents.common.agent")
    client = agent_mod.build_web_app().test_client()

    # Non-assessment artifact -> 400
    r_bad = client.get("/artifacts/process/confidence")
    assert r_bad.status_code == 400

    # Missing saved assessment -> 404
    r_missing = client.get("/artifacts/finops/confidence")
    assert r_missing.status_code == 404

    # Saved FinOps assessment -> 200 with structured confidence report
    shutil.copy2(EXAMPLES / "FinOps/finops_data.json", tmp_path / "finops_data.json")
    r_ok = client.get("/artifacts/finops/confidence")
    assert r_ok.status_code == 200
    body = r_ok.get_json()
    assert body["status"] == "ok"
    assert body["name"] == "finops"
    conf = body["confidence"]
    assert conf["schema_type"] == "finops"
    assert conf["current_confidence"]["pct"] == 82
    assert conf["projected_confidence"]["pct"] >= 82
    assert len(conf["assumptions"]) >= 1

    # Corrupted saved JSON -> 500 JSON error (not raw HTML traceback)
    (tmp_path / "finops_data.json").write_text("{corrupted", encoding="utf-8")
    r_err = client.get("/artifacts/finops/confidence")
    assert r_err.status_code == 500
    err_body = r_err.get_json()
    assert err_body and "error" in err_body
