from pathlib import Path


WEBCLIENT_ROOT = Path(__file__).resolve().parents[1]


def test_print_stylesheet_hides_chrome_and_expands_transcript():
    css = (WEBCLIENT_ROOT / "public" / "style.css").read_text(encoding="utf-8")
    assert "@media print" in css
    print_block = css.split("@media print", 1)[1]

    # Chrome that means nothing on paper must be hidden.
    for selector in (".sidebar", ".topbar", ".tabbar", ".composer", ".jump-to-latest-btn", ".copy-btn"):
        assert selector in print_block, f"{selector!r} should be hidden in the print stylesheet"

    # The scrollable transcript viewport must be allowed to grow to its full
    # height instead of staying clipped to whatever was scrolled into view.
    assert ".chat-scroll" in print_block
    assert "overflow: visible" in print_block
    assert "break-inside: auto" in print_block
    assert ".bubble h6" in print_block


def test_markdown_headings_support_all_six_levels():
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")
    assert 'line.match(/^(#{1,6})\\s+(.*)$/)' in app
    assert '!/^#{1,6}\\s+/.test(lines[i])' in app

    css = (WEBCLIENT_ROOT / "public" / "style.css").read_text(encoding="utf-8")
    assert ".bubble h1, .bubble h2, .bubble h3, .bubble h4, .bubble h5, .bubble h6" in css


def test_chart_code_blocks_are_rendered_and_printable():
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")
    assert 'language === "chart" ? renderChartBlock(code)' in app
    for chart_type in ("bar", "line", "heatmap", "gauge"):
        assert f'chart.type === "{chart_type}"' in app

    css = (WEBCLIENT_ROOT / "public" / "style.css").read_text(encoding="utf-8")
    print_block = css.split("@media print", 1)[1]
    assert ".markdown-chart" in print_block
    assert "fill: #000 !important" in print_block


def test_code_block_copy_buttons_wired_in_app_js():
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")
    assert "code-block-copy-btn" in app
    # Attached per rendered <pre> block, not just once per whole message.
    assert "querySelectorAll(\"pre\")" in app or "querySelectorAll('pre')" in app


def test_session_permalink_sync_in_app_js():
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")
    assert "function syncSessionIdToUrl(id)" in app
    # setSessionId must call it so the URL stays in sync with the active session.
    set_session_fn = app.split("function setSessionId(id) {", 1)[1].split("\n  }\n", 1)[0]
    assert "syncSessionIdToUrl(state.sessionId)" in set_session_fn
    # init() must read a shared ?session= link back out on load.
    assert 'new URLSearchParams(window.location.search).get("session")' in app
    assert "Resuming a shared session" in app


def test_message_actions_are_labelled_icons():
    root = Path(__file__).resolve().parents[1] / "public"
    app = (root / "app.js").read_text(encoding="utf-8")
    for icon, label in (("copy", "Copy"), ("speak", "Speak"), ("stop", "Stop speaking"), ("mark", "Mark with a note")):
        assert f'"{icon}", "{label}")' in app
    assert 'addMessageCopyButton(meta, text, "Copy prompt")' in app
    assert 'btn.setAttribute("aria-label", label);' in app
    assert "content: attr(data-tooltip);" in (root / "style.css").read_text(encoding="utf-8")


def test_user_prompt_copy_button_copies_prompt_text():
    import shutil
    import subprocess
    import pytest

    if shutil.which("node") is None:
        pytest.skip("node not available")

    root = Path(__file__).resolve().parents[1] / "public"
    app = (root / "app.js").read_text(encoding="utf-8")
    icons_block = app.split("  const MESSAGE_ACTION_ICONS = {", 1)[1].split("  function setSpeakButtonIdle(", 1)[0]
    copy_fn = app.split("  function addMessageCopyButton(", 1)[1].split("  function addMessageActionButtons(", 1)[0]
    script = f"""
    const MESSAGE_ACTION_ICONS = {{{icons_block}
    let copied = null;
    function copyText(t) {{ copied = t; }}
    function makeEl(tag) {{
      const attrs = {{}};
      const listeners = {{}};
      const children = [];
      return {{
        tag, type: "", className: "", innerHTML: "", dataset: {{}}, children,
        setAttribute(k, v) {{ attrs[k] = v; }},
        getAttribute(k) {{ return attrs[k]; }},
        addEventListener(ev, fn) {{ listeners[ev] = fn; }},
        appendChild(ch) {{ children.push(ch); }},
        click() {{ if (listeners.click) listeners.click(); }},
      }};
    }}
    global.document = {{ createElement: makeEl }};
    function addMessageCopyButton({copy_fn}
    const meta = makeEl("div");
    addMessageCopyButton(meta, "Assess GV.OC-01 and PR.AA-01", "Copy prompt");
    if (meta.children.length !== 1) throw new Error("expected 1 button");
    const btn = meta.children[0];
    if (btn.className !== "copy-btn") throw new Error("wrong class: " + btn.className);
    if (btn.getAttribute("aria-label") !== "Copy prompt") throw new Error("wrong aria-label");
    if (btn.dataset.tooltip !== "Copy prompt") throw new Error("wrong tooltip");
    btn.click();
    if (copied !== "Assess GV.OC-01 and PR.AA-01") throw new Error("copied mismatch: " + copied);
    """
    res = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=15, check=False)
    assert res.returncode == 0, res.stderr or res.stdout
