"""Charts inside lists, gauge markers and unrated cells, run from public/app.js in Node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PUBLIC = Path(__file__).resolve().parents[1] / "public"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")


def _render(text):
    app = (PUBLIC / "app.js").read_text(encoding="utf-8")
    source = app[app.index("  function escapeHtml("):app.index("  // ---------------------------------------------------------------\n  // Tabs")]
    done = subprocess.run(["node", "-"], input=f"const DIAGRAM_META = {{}};\n{source}\nprocess.stdout.write(renderMarkdownLite({json.dumps(text)}));", capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return done.stdout


def _fence(chart, indent=""):
    return f"{indent}```chart\n{indent}{json.dumps(chart)}\n{indent}```"


GAUGE = {"type": "gauge", "value": 2, "min": 1, "max": 5, "scale": "itsm", "target": 3.5}


@pytest.mark.parametrize("gap", ["\n", "\n\n"])
def test_a_chart_in_a_list_item_is_drawn_and_the_list_goes_on(gap):
    html = _render(f"1. First{gap}{_fence(GAUGE, '   ')}{gap}2. Second")
    assert "<svg" in html and "```" not in html
    assert html.count("<ol>") == 1 and html.index("<svg") < html.index("Second")


def test_an_unindented_fence_keeps_its_indented_lines():
    assert "    x = 1\n  ```" in _render("```python\n    x = 1\n  ```\n```")


def test_the_gauge_marker_has_the_label_it_is_given():
    assert "Target 3.5" in _render(_fence(GAUGE))
    html = _render(_fence({**GAUGE, "targetLabel": "Self-rating"}))
    assert "Self-rating 3.5" in html and "Target 3.5" not in html
    assert "<img" not in _render(_fence({**GAUGE, "targetLabel": "<img src=x>"}))
    alias_html = _render(_fence({**GAUGE, "scale": "itsm_maturity", "max": 4.8}))
    assert "#f97316" in alias_html and "#0f766e" in alias_html


def test_an_unrated_cell_has_no_levels_color():
    chart = {"type": "heatmap", "colorScale": "rag", "rows": ["A"], "columns": ["Current", "Target"], "values": [[1.0, None]]}
    html = _render(_fence(chart))
    assert '#94a3b8' in html and "—" in html and "NaN" not in html
    assert "<svg" not in _render(_fence({**chart, "values": [[None, None]]}))


def test_a_backend_error_is_not_followed_by_a_connection_error():
    app = (PUBLIC / "app.js").read_text(encoding="utf-8")
    branch = app[app.index('event.status === "error") {'):]
    assert "sawDone = true" in branch[:branch.index("live.showError(")]


def test_the_page_has_a_favicon_file():
    assert (PUBLIC / "favicon.ico").read_bytes()[:4] == b"\x00\x00\x01\x00"
