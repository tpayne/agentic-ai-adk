import shutil
import subprocess
from pathlib import Path

import pytest

WEBCLIENT_ROOT = Path(__file__).resolve().parents[1]


def test_auto_arrange_buttons_present_in_html():
    html = (WEBCLIENT_ROOT / "public" / "index.html").read_text(encoding="utf-8")

    # 1. Agent Network tab (toolbar + zoom controls)
    assert 'id="networkAutoArrangeBtn"' in html
    assert 'id="networkAutoArrangeZoomBtn"' in html
    assert 'title="Auto-arrange layout"' in html

    # 2. Artefact Browser tab (toolbar)
    assert 'id="artifactAutoArrangeBtn"' in html
    assert 'title="Auto-arrange tree"' in html

    # 3. Diagrams tab (toolbar + zoom controls)
    assert 'id="cloudarchAutoArrangeBtn"' in html
    assert 'id="cloudarchAutoArrangeZoomBtn"' in html
    assert 'title="Auto-arrange diagram"' in html

    # 4. Token Usage tab (toolbar + zoom controls)
    assert 'id="usageAutoArrangeBtn"' in html
    assert 'id="usageAutoArrangeZoomBtn"' in html
    assert 'title="Auto-arrange chart"' in html

    # 5. Chat tab (composer toolbar)
    assert 'id="chatAutoArrangeBtn"' in html
    assert 'title="Auto-arrange chat"' in html


def test_auto_arrange_functions_and_wiring_in_app_js():
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")

    # Element cache in `el`
    assert 'networkAutoArrangeBtn: document.getElementById("networkAutoArrangeBtn")' in app
    assert 'networkAutoArrangeZoomBtn: document.getElementById("networkAutoArrangeZoomBtn")' in app
    assert 'artifactAutoArrangeBtn: document.getElementById("artifactAutoArrangeBtn")' in app
    assert 'cloudarchAutoArrangeBtn: document.getElementById("cloudarchAutoArrangeBtn")' in app
    assert 'cloudarchAutoArrangeZoomBtn: document.getElementById("cloudarchAutoArrangeZoomBtn")' in app
    assert 'usageAutoArrangeBtn: document.getElementById("usageAutoArrangeBtn")' in app
    assert 'usageAutoArrangeZoomBtn: document.getElementById("usageAutoArrangeZoomBtn")' in app
    assert 'chatAutoArrangeBtn: document.getElementById("chatAutoArrangeBtn")' in app

    # Functions defined
    assert "function autoArrangeNetwork()" in app
    assert "function autoArrangeDiagram()" in app
    assert "function autoArrangeArtifacts()" in app
    assert "function autoArrangeUsage()" in app
    assert "function autoArrangeChat()" in app

    # autoArrangeNetwork clears manual positioning and resets autoFit
    assert "delete node.manualX" in app
    assert "delete node.manualY" in app
    assert "state.network.autoFit = true" in app

    # autoArrangeArtifacts resets expandedPaths to root and top-level keys
    assert 'state.dataExplorer.expandedPaths = new Set(["$"])' in app

    # Event listener attachments
    assert 'el.networkAutoArrangeBtn.addEventListener("click", autoArrangeNetwork)' in app
    assert 'el.networkAutoArrangeZoomBtn.addEventListener("click", autoArrangeNetwork)' in app
    assert 'el.artifactAutoArrangeBtn.addEventListener("click", autoArrangeArtifacts)' in app
    assert 'el.cloudarchAutoArrangeBtn.addEventListener("click", autoArrangeDiagram)' in app
    assert 'el.cloudarchAutoArrangeZoomBtn.addEventListener("click", autoArrangeDiagram)' in app
    assert 'el.usageAutoArrangeBtn.addEventListener("click", autoArrangeUsage)' in app
    assert 'el.usageAutoArrangeZoomBtn.addEventListener("click", autoArrangeUsage)' in app
    assert 'el.chatAutoArrangeBtn.addEventListener("click", autoArrangeChat)' in app


def test_diagrams_tab_auto_arrange_button_is_hidden_for_png_kind():
    # CONFIRMED AS A REAL BUG: unlike cloudarchZoomControls/cloudarchExportBtn
    # (both correctly hidden for kind "png", a flat server-rendered image
    # with no on-screen SVG and no positions to rearrange),
    # cloudarchAutoArrangeBtn was left visible and silently no-opped when
    # clicked (diagramHasData() never becomes true for png kind, since
    # loadDiagram's png branch only ever sets d.imageUrl).
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")
    assert 'el.cloudarchAutoArrangeBtn.hidden = kind === "png"' in app


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_chat_auto_arrange_resets_resized_response_containers():
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")
    css = (WEBCLIENT_ROOT / "public" / "style.css").read_text(encoding="utf-8")
    start = app.index("  function autoArrangeChat()")
    end = app.index("\n\n  el.saveChatBtn", start)
    auto_arrange = app[start:end]

    chat_container_rule = css.split(".chat-container {", 1)[1].split("}", 1)[0]
    agent_column_rule = css.split(".message-row.agent .message-col {", 1)[1].split("}", 1)[0]
    assert "resize: horizontal" in chat_container_rule
    assert "max-width: 100%" in agent_column_rule
    bubble_rule = css.split(".message-row.agent .bubble.chat-response-resizable {", 1)[1].split("}", 1)[0]
    visual_rule = css.split(".bubble .markdown-chart {", 1)[1].split("}", 1)[0]
    assert "width: 88%" in bubble_rule
    assert "resize: both" in bubble_rule
    assert "width: 95%" in visual_rule
    assert "resize: both" in visual_rule
    assert app.count('bubble.classList.add("chat-response-resizable")') == 2

    script = f"""
const makeStyle = () => ({{
  width: "640px",
  height: "280px",
  removeProperty(name) {{ delete this[name]; }}
}});
const resized = [
  {{ style: makeStyle(), scrollLeft: 12, scrollTop: 24 }},
  {{ style: makeStyle(), scrollLeft: 18, scrollTop: 36 }}
];
const chatContainer = {{
  style: makeStyle(),
  scrollLeft: 20,
  scrollTop: 40,
  querySelectorAll(selector) {{
    if (selector !== ".chat-response-resizable, .markdown-chart") {{
      throw new Error(`Unexpected resize reset selector: ${{selector}}`);
    }}
    return resized;
  }}
}};
const composer = {{ style: makeStyle() }};
const el = {{
  chatScroll: {{ scrollTop: 0, scrollHeight: 777 }},
  chatContainer,
  messageInput: {{ style: {{ height: "120px" }} }}
}};
const document = {{
  querySelectorAll(selector) {{
    if (selector !== ".composer-inner") throw new Error(`Unexpected selector: ${{selector}}`);
    return [composer];
  }}
}};
function toast() {{}}
function updateJumpToLatestVisibility() {{}}
{auto_arrange}
autoArrangeChat();

if (el.chatScroll.scrollTop !== 777 || el.messageInput.style.height !== "auto") {{
  throw new Error("Auto-arrange stopped restoring the chat viewport");
}}
if (chatContainer.scrollLeft !== 0 || chatContainer.scrollTop !== 0 ||
    resized.some((item) => item.scrollLeft !== 0 || item.scrollTop !== 0)) {{
  throw new Error("Auto-arrange did not reset nested scroll positions");
}}
for (const item of [chatContainer, ...resized, composer]) {{
  if ("width" in item.style || "height" in item.style) {{
    throw new Error("Auto-arrange did not reset a resized chat container");
  }}
}}
"""
    subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)
