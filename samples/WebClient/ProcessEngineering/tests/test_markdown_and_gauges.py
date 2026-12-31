"""Charts inside lists, gauge markers and unrated cells, run from public/app.js in Node."""

import json
import math
import re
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


def _marker_labels(html):
    """Each marker label's box (left, right, top, bottom) in gauge coordinates, plus the drawing's side padding."""
    pad = re.search(r'<g transform="translate\((\d+) 0\)">', html)
    boxes = []
    for x, y, anchor, size, text in re.findall(r'<text x="([\d.-]+)" y="([\d.-]+)" text-anchor="(\w+)" font-size="([\d.]+)"[^>]*>([^<]*)<', html):
        x, y, size = float(x), float(y), float(size)
        width = len(text) * size * 0.55
        left = {"start": x, "middle": x - width / 2, "end": x - width}[anchor]
        boxes.append((left, left + width, y - size * 0.75, y))
    return boxes, int(pad[1]) if pad else 0


@pytest.mark.parametrize("low, high, scale", [(1, 5, "finops"), (1, 5, "itsm"), (0, 3, "c2m2"), (1, 4, "nist_csf"), (0, 100, "")])
def test_gauge_marker_labels_stay_clear_of_the_arc_and_each_other(low, high, scale):
    charts = []
    for step in range(21):
        target = round(low + (high - low) * step / 20, 2)
        for gap in (0, 0.03, -0.03, 0.1):
            bench = round(min(high, max(low, target + gap * (high - low))), 2)
            charts.append({"type": "gauge", "value": low, "min": low, "max": high, "scale": scale, "target": target, "benchmark": bench,
                           "targetLabel": "Self-assessed goal" if step % 2 else "Target"})
    drawings = re.findall(r"<svg.*?</svg>", _render("\n\n".join(_fence(chart) for chart in charts)), re.S)
    drawings = [d for d in drawings if "Bench " in d]
    assert len(drawings) == len(charts)
    for chart, html in zip(charts, drawings):
        boxes, pad = _marker_labels(html)
        assert len(boxes) == 2, chart
        for left, right, top, bottom in boxes:
            # Nearest point of the box to the gauge's centre (240, 218); the band's outer edge is at 152 + 13.
            dx, dy = max(left - 240, 0, 240 - right), max(top - 218, 0, 218 - bottom)
            assert math.hypot(dx, dy) > 165, chart
            assert left >= -pad and right <= 480 + pad and top >= 0, chart
        (l1, r1, t1, b1), (l2, r2, t2, b2) = boxes
        assert r1 <= l2 or r2 <= l1 or b1 <= t2 or b2 <= t1, chart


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


def _texts(html):
    return [re.sub(r"&amp;", "&", text) for text in re.findall(r"<text [^>]*>(?:<title>[^<]*</title>)?([^<]*)<", html)]


def test_a_label_that_runs_out_of_lines_says_so():
    steps = [{"label": "Baseline", "value": 10}, {"label": "Rightsizing & Autoscaling of all production clusters", "value": -2}, {"label": "Target", "value": 8}]
    label = [t for t in _texts(_render(_fence({"type": "waterfall", "steps": steps})))]
    assert any("Autoscaling" in t for t in label)
    long_name = "An extremely long capability name that cannot possibly fit on the two lines it has"
    drawn = _texts(_render(_fence({"type": "bar", "horizontal": True, "data": [{"label": long_name, "value": 3}]})))
    assert any(t.endswith("…") for t in drawn)


def test_a_milestone_does_not_stretch_the_gantt_axis():
    tasks = [{"name": "Build", "start": 0, "duration": 180}, {"name": "Go-Live", "start": 180, "duration": 0, "milestone": True}]
    drawn = _texts(_render(_fence({"type": "gantt", "unit": "Days", "tasks": tasks})))
    assert {"D0", "D36", "D180"} <= set(drawn)


@pytest.mark.parametrize("horizontal", [True, False])
@pytest.mark.parametrize("multi", [True, False])
def test_bar_values_are_drawn_over_the_benchmark_line(horizontal, multi):
    data = {"categories": ["A", "B"], "series": [{"name": "Now", "values": [2.5, 2.61]}]} if multi else {"data": [{"label": "A", "value": 2.5}, {"label": "B", "value": 2.61}]}
    html = _render(_fence({"type": "bar", "horizontal": horizontal, "max": 5, "benchmark": 2.63, **data}))
    line = html.index('stroke-dasharray="5,3"')
    for value in ("2.5<", "2.61<"):
        assert html.index('paint-order="stroke"') > line and html.rindex(">" + value) > line


def test_matrix_labels_avoid_the_dots_and_each_other():
    points = [{"label": f"REC-{i:02d} Initiative", "x": x, "y": y} for i, (x, y) in enumerate([(0.3, 9.7), (5, 7.5), (5.3, 7.6), (6, 7.2), (9.8, 9.8), (9.7, 0.2), (0.2, 0.3)])]
    html = _render(_fence({"type": "matrix", "points": points}))
    dots = [(float(x), float(y), float(r)) for x, y, r in re.findall(r'<circle cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)"', html)]
    boxes = [(float(x), float(x) + len(t) * 5.5, float(y) - 8, float(y) + 2) for x, y, t in re.findall(r'<text x="([\d.]+)" y="([\d.]+)" class="chart-value"[^>]*>([^<]*)<', html)]
    assert len(boxes) == len(dots) == len(points)
    for i, (left, right, top, bottom) in enumerate(boxes):
        assert left >= 64 and right <= 624 and top >= 30 and bottom <= 328
        assert all(right <= x - r or left >= x + r or bottom <= y - r or top >= y + r for x, y, r in dots)
        assert all(right <= l2 or r2 <= left or bottom <= t2 or b2 <= top for l2, r2, t2, b2 in boxes[i + 1:])


def test_donut_widens_for_long_legend_entries():
    html = _render(_fence({
        "type": "donut",
        "data": [
            {"label": "Cost Allocation & Tagging Governance", "value": 12.5},
            {"label": "Rate Optimization & Commitments", "value": 8.2},
        ],
        "unit": "M/yr",
    }))
    width = int(re.search(r'viewBox="0 0 (\d+)', html).group(1))
    assert width > 620


def test_slanted_bar_labels_have_bottom_room():
    html = _render(_fence({
        "type": "bar",
        "data": [{"label": f"CategoryName_{i}", "value": (i % 5) + 1} for i in range(16)],
    }))
    height = int(re.search(r'viewBox="0 0 \d+ (\d+)', html).group(1))
    assert "rotate(-45 " in html and height > 340
