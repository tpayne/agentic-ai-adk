"""Following replies, narrow screens, choosing a backend, reply downloads and retrying."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "public" / "style.css").read_text(encoding="utf-8")
HTML = (ROOT / "public" / "index.html").read_text(encoding="utf-8")


def _between(start, end):
    return start + APP.split(start, 1)[1].split(end, 1)[0]


def _run(script):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _rule(selector):
    return CSS.split(f"\n{selector} {{", 1)[1].split("}", 1)[0]


def test_chat_does_not_animate_scrolling_so_replies_are_followed():
    assert "scroll-behavior:" not in _rule(".chat-scroll")


def test_tabs_scroll_inside_their_own_strip():
    assert "overflow-x: auto" in _rule(".tab-scroll")
    assert "min-width: 0" in _rule(".tab-scroll")
    assert "flex-shrink: 0" in _rule(".tab-btn")
    strip = HTML.split('<div class="tab-scroll" role="tablist">', 1)[1].split("</div>", 1)[0]
    assert strip.count('class="tab-btn') == HTML.count('class="tab-btn')


BACKEND_SETUP = """
  const button = (preset) => ({ dataset: { preset }, on: false, classList: { toggle(_, on) { this.owner.on = on; } },
    setAttribute() {}, addEventListener(_, fn) { this.click = fn; } });
  const listeners = {};
  const el = { presetBtns: ["adk", "ns", "custom"].map(button), connectBtn: {}, apiKeyInput: { value: "" },
    baseUrlInput: { value: "", focus() {}, addEventListener(type, fn) { listeners[type] = fn; } } };
  el.presetBtns.forEach((b) => { b.classList.owner = b; });
  const state = { isSending: false };
  const calls = []; let status = ""; let answer = {};
  const toast = () => {}; const setStatus = (kind) => { status = kind; };
  const saveState = () => {}; const setDetectedModel = () => {}; const renderSSOUserState = () => {};
  const checkSSOProviders = async () => ({ ok: true, enabled: false });
  const fetch = async (url) => { calls.push(url); return { ok: true, json: async () => answer }; };
  const active = () => el.presetBtns.filter((b) => b.on).map((b) => b.dataset.preset).join();
  const settle = () => new Promise((resolve) => setTimeout(resolve, 5));
"""


def _run_backend(origin, body):
    code = (
        _between("  const PRESETS = {", "  // -----")
        + _between("  function pageOrigin() {", "  el.toggleKeyVisibility")
        + _between("  function currentBaseUrl() {", "  function authHeaders()")
        + _between("  async function connect() {", '  el.connectBtn.addEventListener("click"')
    )
    window = json.dumps({"location": {"protocol": origin.split("//")[0], "origin": origin}})
    return _run(f"const window = {window};{BACKEND_SETUP}{code}(async () => {{ const out = []; {body}"
                " console.log(JSON.stringify(out)); })();")


def test_choosing_a_backend_connects_to_the_address_shown():
    assert _run_backend("http://127.0.0.1:8080", """
      answer = { backend: "ns" };
      el.presetBtns[1].click(); await settle();
      out.push(calls.pop(), currentBaseUrl(), active(), status);
    """) == ["http://127.0.0.1:8081/status", "http://127.0.0.1:8081", "ns", "connected"]


def test_the_backend_that_answers_is_highlighted_on_any_port():
    assert _run_backend("http://127.0.0.1:9000", """
      answer = { backend: "ns" };
      await connect();
      out.push(calls.pop(), active());
      el.presetBtns[0].click(); el.presetBtns[1].click(); await settle();
      out.push(currentBaseUrl());
    """) == ["http://127.0.0.1:9000/status", "ns", "http://127.0.0.1:9000"]


def test_editing_the_address_clears_connected_and_nothing_switches_mid_reply():
    assert _run_backend("http://127.0.0.1:8080", """
      status = "connected"; el.baseUrlInput.value = "https://example.test/"; listeners.input();
      out.push(status, active(), currentBaseUrl());
      state.isSending = true; el.presetBtns[1].click(); await settle();
      out.push(currentBaseUrl(), calls.length);
    """) == ["unknown", "custom", "https://example.test", "https://example.test", 0]


def test_only_files_the_server_has_and_the_reply_names_are_offered():
    code = _between("  function documentsNamedIn(", "  let documentsRequest")
    files = [
        "Report.docx",
        "Final_Report.docx",
        "My plan (v1).xlsx",
        "Other.pptx",
        "portfolio_backlog.xlsx",
        "portfolio_backlog_project_plan.xml",
        "portfolio_backlog_pert_cpm.png",
    ]
    script = code + f"""
      const docs = {json.dumps(files)}.map((filename) => ({{ filename }}));
      const named = (text) => documentsNamedIn(text, docs).map((d) => d.filename);
      console.log(JSON.stringify([
        named("See `Final_Report.docx`."),
        named("**Report.docx** and My plan (v1).xlsx"),
        named("Final_Report.docx, Other.pptx, Report.docx"),
        named("Deliverables: `portfolio_backlog.xlsx`, `portfolio_backlog_project_plan.xml`, `portfolio_backlog_pert_cpm.png`."),
        named("Missing.docx, Other.pptxx"),
        named(""),
      ]));"""
    assert _run(script) == [
        ["Final_Report.docx"],
        ["Report.docx", "My plan (v1).xlsx"],
        ["Final_Report.docx", "Other.pptx", "Report.docx"],
        ["portfolio_backlog.xlsx", "portfolio_backlog_project_plan.xml", "portfolio_backlog_pert_cpm.png"],
        [],
        [],
    ]
    reply_downloads = _between("  async function addReplyDownloads(", "  function renderDocumentsPopover(")
    for ext in ("docx", "pptx", "xlsx", "xml", "png", "vsdx", "zip"):
        assert ext in reply_downloads
    mime_map = _between("  const DOCUMENT_MIME_BY_EXT = {", "  function formatBytes(")
    for ext in (".xml", ".png", ".vsdx", ".zip"):
        assert f'"{ext}":' in mime_map


def test_documents_fetch_is_scoped_by_session():
    code = _between("  let documentsRequest =", "  function renderDocumentsPopover(")
    script = """
      const state = { sessionId: "sess-a" };
      const withSessionParam = (url, id) => `${url}?${id ? `session_id=${id}` : "new_session=1"}`;
      const currentBaseUrl = () => "http://127.0.0.1:8080";
      const authHeaders = () => ({});
      const seen = [];
      const fetch = (url) => { seen.push(url); return new Promise(() => {}); };
    """ + code + """
      const a1 = fetchDocumentsOnce();
      const a2 = fetchDocumentsOnce();
      state.sessionId = "sess-b";
      const b1 = fetchDocumentsOnce();
      console.log(JSON.stringify([a1 === a2, a1 === b1, seen]));
    """
    assert _run(script) == [
        True,
        False,
        ["http://127.0.0.1:8080/artifacts/documents?session_id=sess-a", "http://127.0.0.1:8080/artifacts/documents?session_id=sess-b"],
    ]


def test_a_failed_turn_is_retried_only_by_a_click_and_not_recorded_twice():
    turn = _between("  async function sendMessage(", "  async function stopCurrentTurn")
    assert "if (!isRetry) {\n      addMessage(\"user\"" in turn
    assert turn.count("{ isRetry: true }") == 1
    assert turn.index("const retry = (failedRow) => {") < turn.index("{ isRetry: true }") < turn.index("createLiveAgentMessage(retry)")
    actions = _between("  function addErrorActions(", "  // A turn with no announced job")
    assert 'button.addEventListener("click", action)' in actions
    assert "retry(" not in actions


def test_generic_server_error_is_explained():
    out = _run(_between("  function friendlyError(", "  // \"Try again\"") +
               'console.log(JSON.stringify([friendlyError("An internal error has occurred."), friendlyError("Too many requests")]))')
    assert out == ["Something went wrong on the server. Your message was not lost.", "Too many requests"]


def test_backend_buttons_are_not_inside_a_label():
    # Clicking a label's text clicks its first button, which would switch backend.
    group = HTML.split('aria-labelledby="backendLabel"', 1)
    assert group[0].endswith('<div class="field" role="group" ')
    assert "</label>" not in group[1].split("</div>", 1)[0]


def test_sidebar_sections_start_folded_and_new_chat_stays_visible():
    for name in ("connection", "session", "history", "preferences"):
        toggle = HTML.split(f'data-section="{name}"', 1)[1].split(">", 1)[0]
        assert 'aria-expanded="false"' in toggle and f'aria-controls="{name}SectionBody"' in toggle
        assert f'id="{name}SectionBody" hidden>' in HTML
    assert HTML.index('id="newChatBtn"') < HTML.index('data-section="connection"')
    assert "display: none" in _rule(".sidebar-section-body[hidden]")  # its own display would win otherwise


def test_only_a_click_opens_a_section_and_the_choice_is_remembered():
    out = _run("""
      const bodies = {}; const saved = []; const click = {};
      const make = (name) => { bodies[name] = { hidden: true };
        const a = { "aria-expanded": "false", "aria-controls": name };
        return { dataset: { section: name }, getAttribute: (k) => a[k], setAttribute: (k, v) => { a[k] = v; },
                 addEventListener: (_, fn) => { click[name] = fn; } }; };
      const document = { getElementById: (id) => bodies[id] };
      const el = { sectionToggles: ["connection", "session", "history"].map(make) };
      const state = { openSections: { history: true } };
      const saveState = (patch) => saved.push(patch.openSections); const setStatusPill = () => {};
      const open = () => Object.values(bodies).map((b) => !b.hidden);
    """ + _between("  function setStatus(kind, text) {", "  async function connect() {") + """
      const log = [open()];
      setStatus("error", "Unreachable"); log.push(open());
      click.session(); click.history(); log.push(open());
      console.log(JSON.stringify([log, saved]));""")
    assert out == [[[False, False, True], [False, False, True], [False, True, False]],
                   [{"history": True, "session": True}, {"history": False, "session": True}]]


def test_text_size_steps_stop_at_the_ends_reset_and_are_remembered():
    out = _run("""
      const click = {}; const saved = []; let zoom;
      const button = (name) => ({ setAttribute() {}, addEventListener: (_, fn) => { click[name] = fn; } });
      const el = { textSmallerBtn: button("down"), textResetBtn: button("reset"), textLargerBtn: button("up"), textSizeValue: {},
        chatContainer: { children: [], style: { setProperty: (_, v) => { zoom = v; } } },
        chatScroll: { getBoundingClientRect: () => ({ top: 0 }) } };
      const state = { textSize: 175 }; const saveState = (patch) => saved.push(patch.textSize);
      const isNearChatBottom = () => true; const finishScrollUpdate = () => {};
      const now = () => [zoom, el.textSizeValue.textContent, el.textSmallerBtn.disabled, el.textLargerBtn.disabled, el.textResetBtn.disabled];
    """ + _between("  const TEXT_SIZES = [", "  function formatTime(date) {") + """
      const log = [now()];
      click.up(); log.push(now());
      click.reset(); log.push(now());
      click.down(); click.down(); log.push(now());
      applyTextSize(undefined); log.push(now());
      console.log(JSON.stringify([log, saved]));""")
    assert out == [[["1.75", "175%", False, False, False], ["2", "200%", False, True, False],
                    ["1", "100%", False, False, True], ["0.8", "80%", True, False, False],
                    ["1", "100%", False, False, True]], [200, 100, 90, 80]]


def test_a_reloaded_chat_opens_at_its_latest_message():
    out = _run("""
      const log = []; const app = { hidden: true, removeAttribute() {} }; const el = { app };
      const finishScrollUpdate = (follow) => log.push([follow, app.hidden]);
      const updateTabVisibilityUI = () => {}, renderSSOUserState = () => {}, renderNetwork = () => {};
      const renderUsageChart = () => {}, renderMarkersTimeline = () => {}, updateLogsSessionDisplay = () => {};
    """ + _between("  function showMainApp() {", "\n  }\n") + """
      }
      showMainApp(); showMainApp();
      console.log(JSON.stringify(log));""")
    assert out == [[True, False]]  # once, after the app is visible
