"""Report chart labels must stay readable: no lines through names, no words split mid-word."""

import math

import matplotlib.pyplot as plt
import pytest

from process_toolkit.cyber_maturity import dashboards
from process_toolkit.docgen import finops_charts, itsm_maturity_charts
from process_toolkit.itsm_maturity.taxonomy import ITSM_DIMENSION_KEYS


@pytest.fixture
def drawn(monkeypatch):
    """Keeps each figure open after it is saved, so a test can measure it."""
    figures = []
    monkeypatch.setattr(plt, "close", lambda fig=None: figures.append(fig))
    yield figures
    monkeypatch.undo()
    plt.close("all")


def _assert_names_clear_of_outer_ring(fig):
    fig.canvas.draw()
    ax = next(a for a in fig.axes if a.name == "polar")
    ring = ax.get_window_extent()
    cx, cy, radius = (ring.x0 + ring.x1) / 2, (ring.y0 + ring.y1) / 2, ring.width / 2
    labels = [label for label in ax.get_xticklabels() if label.get_text()]
    assert len(labels) == 5
    for label in labels:
        box = label.get_window_extent()
        nearest = math.hypot(max(box.x0 - cx, 0, cx - box.x1), max(box.y0 - cy, 0, cy - box.y1))
        assert nearest >= radius, f"{label.get_text()!r} runs across the outer ring"


def test_finops_radar_names_sit_outside_the_ring(drawn, tmp_path):
    lenses = dict(knowledge=3.0, process=2.7, metrics=2.8, adoption=2.5, automation=1.8)
    data = {"lens_assessments": [{"current_lenses": lenses, "target_lenses": {k: 3.6 for k in lenses}}]}
    assert finops_charts.render_5lens_radar_dashboard(data, str(tmp_path / "radar.png"))
    _assert_names_clear_of_outer_ring(drawn[-1])


def test_itsm_radar_names_sit_outside_the_ring(drawn, tmp_path, monkeypatch):
    scores = {k: 2.0 for k in ITSM_DIMENSION_KEYS}
    monkeypatch.setattr(itsm_maturity_charts, "has_captured_value", lambda _r: True)
    monkeypatch.setattr(itsm_maturity_charts, "extract_dimension_scores_0_to_20", lambda _r: {"current": scores, "target": scores})
    assert itsm_maturity_charts.render_5dim_radar_dashboard({"dimension_assessments": [{}]}, str(tmp_path / "radar.png"))
    _assert_names_clear_of_outer_ring(drawn[-1])


def test_cyber_journey_does_not_split_a_domain_name_mid_word(drawn, tmp_path):
    from process_toolkit.c2m2.taxonomy import C2M2_SPEC

    profile = {
        "domains": [{"short_name": "Cyber Architecture", "assessed": True, "current_score": 1.0, "target_score": 2.7}],
        "overall_current": 1.0,
        "overall_target": 2.7,
    }
    assert dashboards.render_journey(C2M2_SPEC, profile, str(tmp_path))
    assert "Cyber\nArchitecture" in [label.get_text() for label in drawn[-1].axes[0].get_xticklabels()]
