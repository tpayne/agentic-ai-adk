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
