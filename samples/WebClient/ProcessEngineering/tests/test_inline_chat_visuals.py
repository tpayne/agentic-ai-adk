"""Tests for rich inline chat charts, diagrams, live session artifact embeds,
native <dialog> lightbox modal, and agent inline-visual instruction wiring."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEBCLIENT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = WEBCLIENT_ROOT.parents[2]


def test_lightbox_dialog_and_inline_visual_hooks_present():
    html = (WEBCLIENT_ROOT / "public" / "index.html").read_text(encoding="utf-8")
    css = (WEBCLIENT_ROOT / "public" / "style.css").read_text(encoding="utf-8")
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")

    # Native <dialog closedby="any"> lightbox + fallback for Safari
    assert '<dialog id="visualLightboxDialog" class="visual-lightbox" closedby="any"' in html
    assert "overscroll-behavior: contain" in css
    assert '!("closedBy" in HTMLDialogElement.prototype)' in app

    # Inline artifact hydrator, graph/gantt SVG builders, and message hooks
    for fn_name in (
        "function buildGraphDiagramSvg(",
        "function buildGanttChartSvg(",
        "function buildChartSpecsFromJsonArtifact(",
        "async function hydrateInlineArtifactEmbed(",
        "function openVisualLightbox(",
        "async function exportInlineVisualPng(",
        "function enhanceMessageVisuals(",
    ):
        assert fn_name in app, f"Missing {fn_name} in app.js"

    # Both ```chart and ```diagram fences dispatch to renderChartBlock
    assert 'language === "chart" ? renderChartBlock(code) : (language === "diagram" ? renderChartBlock(code)' in app


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_all_12_inline_chart_and_diagram_types_render_valid_svg_in_node():
    """Executes the real renderChartBlock + renderMarkdownLite + buildChartSpecsFromJsonArtifact
    code extracted from public/app.js in Node.js to verify every chart & diagram type renders
    clean SVG/HTML without runtime errors and safely escapes XSS payloads."""
    app_src = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")
    # Slice the pure helper functions out of the IIFE so Node can run them directly.
    start_escape = app_src.index("  function escapeHtml(")
    end_markdown = app_src.index("  // ---------------------------------------------------------------\n  // Tabs")
    pure_slice = app_src[start_escape:end_markdown]

    start_specs = app_src.index("  function maturityLabelToNum(")
    end_specs = app_src.index("  async function hydrateInlineArtifactEmbed(")
    specs_slice = app_src[start_specs:end_specs]

    test_cases = [
        ("bar_single", {"type": "bar", "title": "Single Bar", "data": [{"label": "A", "value": 10}, {"label": "B", "value": 25}]}),
        ("bar_grouped_h", {
            "type": "bar", "title": "Domain Maturity", "horizontal": True, "min": 0, "max": 5, "benchmark": 2.63,
            "categories": ["Strategy", "Operations"],
            "series": [{"name": "Current", "values": [2.4, 2.6]}, {"name": "Target", "values": [4.0, 4.2]}],
        }),
        ("line_multi", {
            "type": "line", "title": "Maturity Trend",
            "categories": ["2026", "2027", "2028"],
            "series": [{"name": "Actual", "values": [2.4, 3.2, 4.0]}, {"name": "Bench", "values": [2.6, 2.8, 3.0]}],
        }),
        ("heatmap_rag", {
            "type": "heatmap", "title": "RAG Heatmap", "colorScale": "rag",
            "rows": ["Incident", "Change", "CMDB"], "columns": ["Current", "Target"],
            "values": [[2.8, 4.0], [2.1, 3.8], [1.9, 3.5]],
            "cellLabels": [["2.8", "4.0"], ["2.1 (Low)", "3.8"], ["1.9", "3.5"]],
        }),
        ("gauge_maturity", {
            "type": "gauge", "title": "FinOps Maturity", "value": 2.6, "min": 1, "max": 5,
            "scale": "finops", "target": 3.8, "benchmark": 2.9, "unit": " / 5", "label": "Walk", "subtitle": "Confidence: 82%",
        }),
        ("radar", {
            "type": "radar", "title": "5-Dimension Profile",
            "axes": ["Governance", "Process", "People", "Automation", "Metrics"], "max": 4,
            "series": [{"name": "Current", "values": [2.2, 2.4, 2.0, 1.2, 2.1]}, {"name": "Target", "values": [3.6, 3.8, 3.4, 3.2, 3.6]}],
        }),
        ("waterfall", {
            "type": "waterfall", "title": "Savings Bridge", "prefix": "$", "unit": "M",
            "steps": [
                {"label": "Baseline", "value": 14.2, "kind": "total"},
                {"label": "Self-Service", "value": -0.97, "kind": "delta"},
                {"label": "KCS", "value": -0.78, "kind": "delta"},
                {"label": "Target", "value": 12.45, "kind": "total"},
            ],
        }),
        ("matrix", {
            "type": "matrix", "title": "Prioritization Matrix", "xLabel": "Effort", "yLabel": "Impact",
            "points": [{"label": "REC-01", "x": 3, "y": 9}, {"label": "REC-02", "x": 7, "y": 8}],
        }),
        ("donut", {
            "type": "donut", "title": "Cloud Spend", "unit": "%", "centerLabel": "$14.2M",
            "data": [{"label": "Compute", "value": 54}, {"label": "Storage", "value": 22}, {"label": "Network", "value": 24}],
        }),
        ("swimlane", {
            "type": "swimlane", "title": "Incident Swimlane",
            "lanes": ["Customer", "L1 Desk", "L2 Eng"],
            "steps": [
                {"id": "s1", "lane": "Customer", "label": "Log Ticket", "kind": "start"},
                {"id": "s2", "lane": "L1 Desk", "label": "Triage", "kind": "decision", "duration": "15m"},
                {"id": "s3", "lane": "L2 Eng", "label": "Resolve", "kind": "end", "duration": "2h"},
            ],
            "edges": [{"from": "s1", "to": "s2"}, {"from": "s2", "to": "s3", "label": "Escalate"}],
        }),
        ("pert", {
            "type": "pert", "title": "Delivery PERT/CPM",
            "nodes": [
                {"id": "A", "label": "Discovery", "duration": "2w", "durationDays": 10},
                {"id": "B", "label": "Build", "duration": "4w", "durationDays": 20},
                {"id": "C", "label": "Docs", "duration": "1w", "durationDays": 5},
                {"id": "D", "label": "Launch", "duration": "1w", "durationDays": 5},
            ],
            "edges": [{"from": "A", "to": "B"}, {"from": "A", "to": "C"}, {"from": "B", "to": "D"}, {"from": "C", "to": "D"}],
        }),
        ("gantt", {
            "type": "gantt", "title": "90-Day Roadmap", "unit": "Weeks",
            "tasks": [
                {"name": "Phase 1", "start": 0, "duration": 4, "is_summary": True},
                {"name": "CMDB Discovery", "start": 0, "duration": 3, "phase": "P1", "progress": 60},
                {"name": "Go-Live", "start": 4, "duration": 0, "milestone": True},
            ],
        }),
        ("architecture", {
            "type": "architecture", "title": "Reference Cloud Arch", "direction": "LR",
            "zones": ["Edge", "App", "Data"],
            "nodes": [
                {"id": "waf", "label": "WAF / CDN", "zone": "Edge"},
                {"id": "api", "label": "API Gateway", "zone": "App"},
                {"id": "db", "label": "Postgres", "zone": "Data"},
            ],
            "edges": [{"from": "waf", "to": "api", "label": "HTTPS"}, {"from": "api", "to": "db", "label": "TLS"}],
        }),
        ("artifact_cloudarch", {"type": "artifact", "artifact": "cloudarch", "title": "Live Cloud Arch"}),
        ("artifact_itsm_maturity", {"type": "artifact", "artifact": "itsm_maturity", "title": "Live ITSM Dashboard", "view": "dashboard"}),
        ("artifact_c2m2", {"type": "artifact", "artifact": "c2m2", "title": "Live C2M2", "view": "dashboard"}),
        ("artifact_nist_csf", {"type": "artifact", "artifact": "nist_csf", "title": "Live NIST CSF 2.0", "view": "heatmap"}),
        ("gauge_itsm", {"type": "gauge", "title": "ITSM", "value": 2.43, "min": 1, "max": 5, "scale": "itsm", "unit": " / 5"}),
        ("gauge_c2m2", {"type": "gauge", "title": "C2M2", "value": 1.09, "min": 0, "max": 3, "scale": "c2m2", "target": 2.71, "unit": " / 3"}),
        ("gauge_nist_csf", {"type": "gauge", "title": "NIST CSF 2.0", "value": 2.6, "min": 1, "max": 4, "scale": "nist_csf", "target": 3.54, "unit": " / 4"}),
    ]

    examples = REPO_ROOT / "samples/GCP/ProcessEngineering/examples"
    cyber_examples = {
        "c2m2": json.loads((examples / "C2M2/c2m2_data.json").read_text(encoding="utf-8")),
        "nist_csf": json.loads((examples / "NIST_CSF/nist_csf_data.json").read_text(encoding="utf-8")),
    }
    driver = f"""
const DIAGRAM_META = {{
  cloudarch: {{ kind: "xml" }},
  process_flow_vsdx: {{ kind: "graph" }},
  portfolio_backlog_pert_cpm: {{ kind: "png" }},
}};
{pure_slice}
{specs_slice}

const cases = {json.dumps(test_cases)};
for (const [name, spec] of cases) {{
  const html = renderChartBlock(JSON.stringify(spec));
  if (!html.includes('class="markdown-chart')) {{
    throw new Error(`Case ${{name}} did not emit markdown-chart figure: ${{html.slice(0, 120)}}`);
  }}
  if (spec.type === "artifact") {{
    if (!html.includes("markdown-artifact-embed")) throw new Error(`Case ${{name}} missing embed class`);
  }} else {{
    if (!html.includes("<svg")) throw new Error(`Case ${{name}} did not emit <svg>: ${{html.slice(0, 160)}}`);
    if (html.includes("NaN")) throw new Error(`Case ${{name}} produced NaN in SVG!`);
  }}
}}

const itsmGauge = renderChartBlock(JSON.stringify(cases.find(([name]) => name === "gauge_itsm")[1]));
for (const color of ["#ef4444", "#f97316", "#f59e0b", "#22c55e", "#0f766e"]) {{
  if (!itsmGauge.includes(color)) throw new Error(`ITSM gauge has no ${{color}} band, one for each of its five levels`);
}}
const ganttHtml = renderChartBlock(JSON.stringify(cases.find(([name]) => name === "gantt")[1]));
if (!ganttHtml.includes('fill="#1e3a8a"') || !ganttHtml.includes('fill="#2563eb"') || !ganttHtml.includes('fill="#d97706"')) {{
  throw new Error("Gantt roadmap omitted a task bar or milestone");
}}

const unsafeColor = 'red" onload="alert(1)';
const colorCases = [
  {{ type: "bar", data: [{{ label: "A", value: 1, color: unsafeColor }}] }},
  {{ type: "line", categories: ["A"], series: [{{ name: "A", values: [1], color: unsafeColor }}] }},
  {{ type: "gauge", min: 0, max: 10, value: 5, bands: [{{ from: 0, to: 10, color: unsafeColor }}] }},
  {{ type: "radar", axes: ["A", "B", "C"], max: 5, series: [{{ name: "A", values: [1, 2, 3], color: unsafeColor }}] }},
  {{ type: "matrix", points: [{{ label: "A", x: 1, y: 2, color: unsafeColor }}] }},
  {{ type: "donut", data: [{{ label: "A", value: 1, color: unsafeColor }}] }},
  {{ type: "architecture", zones: [{{ id: "zone", label: "Zone", color: unsafeColor }}], nodes: [{{ id: "node", label: "Node", zone: "zone" }}] }},
];
for (const spec of colorCases) {{
  const html = renderChartBlock(JSON.stringify(spec));
  if (!html.includes("<svg") || html.includes('onload="') || html.includes("alert(1)")) {{
    throw new Error(`Unsafe chart color was interpolated: ${{JSON.stringify(spec)}}`);
  }}
}}

// Verify ```diagram fence works through renderMarkdownLite and XSS is escaped
const md = "```diagram\\n" + JSON.stringify({{
  type: "swimlane",
  title: "<script>alert(1)</script> Flow",
  steps: [{{ id: "a", lane: "Ops", label: "Run <b>check</b>" }}],
  edges: [],
}}) + "\\n```";
const renderedMd = renderMarkdownLite(md);
if (renderedMd.includes("<script>")) throw new Error("XSS not escaped!");
if (!renderedMd.includes("<svg")) throw new Error("diagram fence did not render SVG!");

// Verify live JSON-to-chart spec builders for process, finops, itsm_maturity
const procSpecs = buildChartSpecsFromJsonArtifact("process", {{
  process_name: "Order to Cash",
  process_steps: [
    {{ step_name: "Receive Order", responsible_party: "Sales", estimated_duration: "10m" }},
    {{ step_name: "Fulfill Order", responsible_party: "Warehouse", estimated_duration: "2h" }},
  ],
}});
if (procSpecs.length !== 1 || procSpecs[0].type !== "swimlane") throw new Error("process spec failed");

const finSpecs = buildChartSpecsFromJsonArtifact("finops", {{
  document_metadata: {{ organization_name: "Acme" }},
  executive_summary: {{ overall_maturity: "Walk", maturity_score: 2.8, target_maturity_score: 4.0 }},
  domains: {{ cost_allocation: {{ maturity: "Walk" }}, rate_optimization: {{ maturity: "Crawl" }} }},
  lens_assessments: [{{ current_lenses: {{ knowledge: 2, process: 2, metrics: 1, adoption: 2, automation: 1 }}, target_lenses: {{ knowledge: 4, process: 4, metrics: 3, adoption: 3, automation: 3 }} }}],
}}, "dashboard");
if (finSpecs.length !== 3) throw new Error("finops dashboard expected 3 specs, got " + finSpecs.length);

const cyberExamples = {json.dumps(cyber_examples)};
for (const [name, data] of Object.entries(cyberExamples)) {{
  for (const view of ["dashboard", "gauge", "heatmap", "radar"]) {{
    const specs = buildChartSpecsFromJsonArtifact(name, data, view);
    if (!specs.length) throw new Error(name + " " + view + " produced no charts");
    for (const spec of specs) {{
      const out = renderChartBlock(JSON.stringify(spec));
      if (!out.includes("<svg") || out.includes("NaN")) throw new Error(name + " " + view + " did not render: " + out.slice(0, 160));
    }}
  }}
}}

// Regression: C2M2 & NIST CSF 2.0 heatmap legend uses framework terminology (not ITSM Developing/Defined+),
// aliases c2m2_maturity / nist_csf_2_0 work, and flat dimension_assessments rows render a 5-Dimension radar.
const c2HeatSpec = buildChartSpecsFromJsonArtifact("c2m2_maturity", cyberExamples.c2m2, "heatmap")[0];
if (c2HeatSpec.thresholds.low !== 1.2 || c2HeatSpec.thresholds.high !== 2.0) throw new Error("C2M2 heatmap thresholds misaligned");
const c2HeatHtml = renderChartBlock(JSON.stringify(c2HeatSpec));
if (c2HeatHtml.includes("Developing") || !c2HeatHtml.includes("MIL0")) throw new Error("C2M2 heatmap legend wrong: " + c2HeatHtml.slice(-260));

const csfHeatSpec = buildChartSpecsFromJsonArtifact("nist_csf_2_0", cyberExamples.nist_csf, "heatmap")[0];
if (csfHeatSpec.thresholds.low !== 2.0 || csfHeatSpec.thresholds.high !== 2.8) throw new Error("NIST CSF heatmap thresholds misaligned");
const csfHeatHtml = renderChartBlock(JSON.stringify(csfHeatSpec));
if (csfHeatHtml.includes("Developing") || !csfHeatHtml.includes("Tier 1")) throw new Error("NIST CSF heatmap legend wrong: " + csfHeatHtml.slice(-260));

const flatRadarSpecs = buildChartSpecsFromJsonArtifact("c2m2", {{
  document_metadata: {{ organization_name: "Flat Dim Org" }},
  dimension_assessments: [{{
    domain: "ASSET",
    governance_current: 2, process_current: 2, people_current: 1, automation_current: 1, metrics_current: 2,
    governance_target: 3, process_target: 3, people_target: 3, automation_target: 3, metrics_target: 3,
  }}],
}}, "radar");
if (flatRadarSpecs.length !== 1 || flatRadarSpecs[0].series.length !== 2) {{
  throw new Error("Flat dimension_assessments radar failed: " + JSON.stringify(flatRadarSpecs));
}}

for (const alias of ["c2m2_maturity", "nist_csf_2_0"]) {{
  const embedHtml = renderChartBlock(JSON.stringify({{ type: "artifact", artifact: alias, title: alias }}));
  if (!embedHtml.includes("markdown-artifact-embed")) throw new Error("Alias rejected in renderChartBlock: " + alias);
}}

// Regression 1: Double-quote attribute XSS breakout must be escaped
const attrXss = renderChartBlock(JSON.stringify({{
  type: "bar",
  title: '" onmouseover="alert(1)',
  data: [{{ label: "A", value: 1 }}],
}}));
if (attrXss.includes('" onmouseover=')) throw new Error("Attribute XSS breakout not escaped!");

// Regression 2: Path traversal artifact embed must be rejected
const traversal = renderChartBlock(JSON.stringify({{
  type: "artifact",
  artifact: "../auth/user/export#",
}}));
if (traversal.includes("markdown-artifact-embed")) throw new Error("Path traversal artifact was not rejected!");

// Regression 3: Malformed array elements must never throw uncaught TypeErrors
[
  {{ type: "gauge", value: 3, min: 1, max: 5, bands: [null, {{}}] }},
  {{ type: "swimlane", steps: [null], edges: [] }},
  {{ type: "pert", nodes: [null], edges: [] }},
  {{ type: "gantt", tasks: [null] }},
  {{ type: "architecture", nodes: [null], zones: [null], edges: [null] }},
].forEach((bad) => {{
  const out = renderChartBlock(JSON.stringify(bad));
  if (!out.includes("chart-error")) throw new Error("Malformed payload did not fall back cleanly: " + bad.type);
}});

// Regression 4: Waterfall negative prefix formatting (-$0.97M, never $-0.97M)
const wfOut = renderChartBlock(JSON.stringify({{
  type: "waterfall",
  prefix: "$",
  unit: "M",
  steps: [
    {{ label: "Base", value: 10, kind: "total" }},
    {{ label: "Cut", value: -0.97, kind: "delta" }},
    {{ label: "End", value: 9.03, kind: "total" }},
  ],
}}));
if (!wfOut.includes("-$0.97M") || wfOut.includes("$-0.97M")) throw new Error("Waterfall negative prefix wrong: " + wfOut);

// Regression 5: Heatmap RAG 2-column legend fits inside viewBox & non-overlapping middle range
const hmOut = renderChartBlock(JSON.stringify({{
  type: "heatmap",
  colorScale: "rag",
  rows: ["Incident"],
  columns: ["Current", "Target"],
  values: [[2.5, 4.0]],
}}));
if (!hmOut.includes("2.3–&lt;3") || hmOut.includes("2.3–3.0 Developing")) throw new Error("Heatmap range label wrong");
const vbMatch = hmOut.match(/viewBox="0 0 (\\d+)/);
if (!vbMatch || Number(vbMatch[1]) < 420) throw new Error("Heatmap viewBox too narrow for legend");

// Regression 6: Gantt ISO start + end dates render distinct tick labels (not 1ms)
const ganttIso = renderChartBlock(JSON.stringify({{
  type: "gantt",
  unit: "Days",
  tasks: [{{ name: "Phase 1", start: "2026-05-01", end: "2026-05-20" }}],
}}));
if (!ganttIso.includes("May 20") && !ganttIso.includes("May 19")) throw new Error("Gantt ISO end date ignored");

// Regression 7: Blank EA / ITSM / Design templates must NOT fabricate placeholder scores or nodes
if (buildChartSpecsFromJsonArtifact("enterprise_architecture", {{ business_architecture: {{ capabilities: [{{ name: "Billing" }}] }} }}).length !== 0) {{
  throw new Error("EA builder fabricated maturity score!");
}}
if (buildChartSpecsFromJsonArtifact("itsm", {{ incident_management: {{}}, change_management: {{}} }}).length !== 0) {{
  throw new Error("ITSM builder fabricated swimlane from blank sections!");
}}
if (buildChartSpecsFromJsonArtifact("design", {{ high_level_design: {{ components: [{{ name: "" }}] }} }}).length !== 0) {{
  throw new Error("Design builder fabricated component from blank template!");
}}

console.log("ALL_VISUALS_OK:" + cases.length);
"""
    proc = subprocess.run(["node", "-"], input=driver, capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    assert f"ALL_VISUALS_OK:{len(test_cases)}" in proc.stdout


def test_gcp_and_neurosan_consultants_include_inline_chat_visuals_instructions():
    gcp_visuals = REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "instructions" / "common" / "inline_chat_visuals.txt"
    ns_visuals = REPO_ROOT / "samples" / "Neurosan" / "ProcessEngineering" / "registries" / "inline_chat_visuals_instructions.hocon"
    assert gcp_visuals.is_file()
    assert ns_visuals.is_file()

    gcp_txt = gcp_visuals.read_text(encoding="utf-8")
    ns_txt = ns_visuals.read_text(encoding="utf-8")
    for token in ("```chart", "```diagram", '"cloudarch"', '"process_flow_vsdx"', '"portfolio_backlog_pert_cpm"', '"swimlane"', '"pert"', '"gantt"', '"radar"', '"waterfall"'):
        assert token in gcp_txt, f"Missing {token} in GCP inline_chat_visuals.txt"
        assert token in ns_txt, f"Missing {token} in Neuro-SAN inline_chat_visuals_instructions.hocon"
    for scale in ('`"c2m2"` with `"min":0,"max":3', '`"nist_csf"` with `"min":1,"max":4'):
        assert scale in gcp_txt and scale in ns_txt, scale

    gcp_utils = (REPO_ROOT / "samples" / "GCP" / "ProcessEngineering" / "process_agents" / "common" / "utils.py").read_text(encoding="utf-8")
    assert "inline_chat_visuals.txt" in gcp_utils

    for reg_name in (
        "process_architect.hocon",
        "finops_consultant.hocon",
        "itsm_maturity_consultant.hocon",
        "c2m2_consultant.hocon",
        "nist_csf_consultant.hocon",
        "cloudarch_consultant.hocon",
        "process_consultant.hocon",
        "design_consultant.hocon",
        "ea_consultant.hocon",
        "portfolio_backlog_consultant.hocon",
        "proposal_response_consultant.hocon",
    ):
        reg_txt = (REPO_ROOT / "samples" / "Neurosan" / "ProcessEngineering" / "registries" / reg_name).read_text(encoding="utf-8")
        assert 'include "registries/inline_chat_visuals_instructions.hocon"' in reg_txt, reg_name
        assert "${?inline_chat_visuals_instructions}" in reg_txt, reg_name


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_chart_json_with_doubled_braces_still_renders():
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")
    pure = app[app.index("  function escapeHtml("):app.index(
        "  // ---------------------------------------------------------------\n  // Tabs")]
    spec = {"type": "bar", "title": "Priority", "categories": ["A", "B"], "series": [{"name": "WSJF", "values": [2.88, 1.45]}]}
    nested = {"type": "bar", "a": {"b": {"c": 1}}}
    everywhere = lambda value, indent: json.dumps(value, indent=indent).replace("{", "{{").replace("}", "}}")
    cases = [json.dumps(spec), everywhere(spec, 2), everywhere(spec, None), "{" + json.dumps(spec, indent=2) + "}"]
    parsed = [json.dumps(nested), everywhere(nested, None), "{" + json.dumps(nested) + "}"]
    script = pure + f"""
      const DIAGRAM_META = {{}};
      console.log(JSON.stringify({{
        html: {json.dumps(cases)}.map(renderChartBlock),
        parsed: {json.dumps(parsed)}.map(parseChartJson),
        broken: renderChartBlock("{{{{ not json }}}}"),
      }}));"""
    result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    for html in out["html"]:
        assert "<svg" in html and "chart-error" not in html
    assert out["parsed"] == [nested] * 3
    assert "Invalid chart JSON" in out["broken"]


def test_chart_lines_stand_out_from_the_page_in_both_themes():
    from pathlib import Path
    import re

    css = (Path(__file__).resolve().parents[1] / "public" / "style.css").read_text(encoding="utf-8")

    def luminance(color):
        parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        parts = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    def contrast(a, b):
        high, low = sorted((luminance(a), luminance(b)), reverse=True)
        return (high + 0.05) / (low + 0.05)

    themes = [re.findall(rf"^ +{name}: (#[0-9a-f]{{6}});", css, re.M) for name in ("--bg", "--chart-grid", "--chart-web")]
    assert [len(values) for values in themes] == [3, 3, 3]  # light, dark, system dark
    for page, grid, web in zip(*themes):
        assert contrast(page, grid) >= 2
        assert contrast(page, web) >= 3


def test_expanded_charts_keep_their_styles():
    """The Expand dialog moves the SVG out of .markdown-chart."""
    from pathlib import Path
    import re

    css = (Path(__file__).resolve().parents[1] / "public" / "style.css").read_text(encoding="utf-8")
    for name in ("axis-label", "ring-label", "value", "donut-center", "gauge-value", "gridline", "webline", "legend-text"):
        assert re.search(rf"^\.chart-{name} \{{", css, re.M), name
