"""The colored label naming the pipeline a chat is working with."""

import colorsys
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
HTML = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
NAMES_FILE = ROOT.parents[2] / "shared/process_interface/src/process_interface/pipelines.py"

BACKEND_NAMES = dict(re.findall(r'^    "(\w+)": "([^"]+)",$', NAMES_FILE.read_text(encoding="utf-8"), re.M))
HUES = {k: int(v) for k, v in re.findall(r'\[data-pipeline="(\w+)"\] \{ --pipeline-hue: (\d+); \}', CSS)}


def test_every_backend_pipeline_has_its_own_color():
    client_ids = set(re.findall(r'"(\w+)"', APP.split("const PIPELINE_COLOR_IDS = new Set([", 1)[1].split("]", 1)[0]))
    assert len(BACKEND_NAMES) >= 16
    assert set(BACKEND_NAMES) == client_ids == set(HUES)
    assert len(set(HUES.values())) == len(HUES)


def test_names_use_no_protected_framework_wording():
    for name in BACKEND_NAMES.values():
        assert not re.search(r"ITIL|TOGAF|SAFe|PeopleCert|AXELOS|ISO|Foundation|certif|official", name), name


def _luminance(rgb):
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(hue, tone_a, tone_b):
    lums = sorted(
        _luminance(colorsys.hls_to_rgb(hue / 360, lightness / 100, saturation / 100))
        for saturation, lightness in (tone_a, tone_b)
    )
    return (lums[1] + 0.05) / (lums[0] + 0.05)


def test_label_text_is_readable_in_every_color_and_theme():
    def tones(name):
        return [(int(s), int(l)) for s, l in re.findall(rf"--pipeline-{name}-tone: (\d+)% (\d+)%;", CSS)]

    backgrounds, texts, dots = tones("bg"), tones("text"), tones("dot")
    assert len(backgrounds) == len(texts) == len(dots) == 3  # light, dark, automatic dark
    assert (backgrounds[1], texts[1], dots[1]) == (backgrounds[2], texts[2], dots[2])
    for name, hue in HUES.items():
        for background, text in zip(backgrounds, texts):
            assert _contrast(hue, background, text) >= 4.5, (name, background, text)


def test_label_is_in_the_chat_panel_and_announced():
    chat_panel = HTML.split('id="chatTabPanel"', 1)[1].split('id="networkTabPanel"', 1)[0]
    assert 'id="pipelineBar" role="status"' in chat_panel
    assert '<span id="pipelineLabelText">None yet</span>' in chat_panel


def _run(script):
    source = "  const PIPELINE_COLOR_IDS" + APP.split("  const PIPELINE_COLOR_IDS", 1)[1].split("  // Shared by newChat", 1)[0]
    setup = """
      const element = () => ({ dataset: {}, textContent: "", title: "", classes: new Set(),
        classList: { toggle(name, on) { on ? this.owner.classes.add(name) : this.owner.classes.delete(name); } } });
      const el = { pipelineBar: element(), pipelineLabel: element(), pipelineLabelText: element(), pipelineBarState: element() };
      Object.values(el).forEach((e) => { e.classList.owner = e; });
      const state = { pipeline: null };
      const seen = () => ({ text: el.pipelineLabelText.textContent, color: el.pipelineLabel.dataset.pipeline || null,
        known: el.pipelineLabel.classes.has("known"), working: el.pipelineBar.classes.has("working"),
        note: el.pipelineBarState.textContent, saved: state.pipeline });
    """
    result = subprocess.run(["node", "-e", setup + source + script], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_label_follows_the_events_and_falls_back_to_neutral():
    working, moved, idle, unknown, neutral, broken = _run("""
      const out = [];
      const step = (...args) => { setActivePipeline(...args); out.push(seen()); };
      step({ status: "pipeline", pipeline: "finops", label: "FinOps Assessment" }, { working: true });
      step({ status: "pipeline", pipeline: "cloudarch", label: "Cloud Architecture" }, { working: true });
      step(state.pipeline);
      step({ pipeline: "added_later", label: "Added <b>Later</b>" }, { working: true });
      step(null, { working: true });
      step({ id: 7, label: {} });
      console.log(JSON.stringify(out));""")
    assert (working["text"], working["color"], working["working"]) == ("FinOps Assessment", "finops", True)
    assert working["note"] == "Working…"
    assert (moved["text"], moved["color"]) == ("Cloud Architecture", "cloudarch")
    assert idle["saved"] == {"id": "cloudarch", "label": "Cloud Architecture"}
    assert (idle["text"], idle["working"], idle["note"]) == ("Cloud Architecture", False, "")
    assert (unknown["text"], unknown["color"], unknown["known"]) == ("Added <b>Later</b>", None, True)
    for state in (neutral, broken):
        assert (state["text"], state["color"], state["known"], state["working"]) == ("None yet", None, False, False)


def test_label_is_driven_by_the_stream_and_kept_with_the_chat():
    assert 'event.status === "pipeline"' in APP
    assert "pipeline: state.pipeline," in APP  # saved in the history entry
    assert "setActivePipeline(entry.pipeline);" in APP  # switching chats
    assert "setActivePipeline(entry && entry.pipeline);" in APP  # page reload
    clear = APP.split("function clearLocalChatState(", 1)[1][:300]
    assert "setActivePipeline(null);" in clear  # new or deleted chat
    turn = APP.split("async function sendMessage(", 1)[1].split("async function stopCurrentTurn", 1)[0]
    assert "setActivePipeline(state.pipeline);" in turn.split("} finally {", 1)[1]
