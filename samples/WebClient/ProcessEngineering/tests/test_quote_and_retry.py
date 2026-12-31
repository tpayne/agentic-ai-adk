"""Tests for quoting agent responses, blockquote rendering, and retrying user prompts."""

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


def _rule(selector):
    return CSS.split(f"\n{selector} {{", 1)[1].split("}", 1)[0]


def _run(script):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_quote_markup_and_blockquote_styles():
    composer = HTML.split('<form class="composer" id="composerForm">', 1)[1].split("</form>", 1)[0]
    for elem_id in ("composerQuote", "composerQuoteLabel", "composerQuotePreview", "composerQuoteRemoveBtn"):
        assert f'id="{elem_id}"' in composer
    assert "display: none" in _rule(".composer-quote[hidden]")
    assert "min-width: 26px" in _rule(".composer-quote-remove")
    assert "min-height: 26px" in _rule(".composer-quote-remove")
    assert "outline:" in _rule(".composer-quote-remove:focus-visible")
    assert "border-left:" in _rule(".bubble blockquote")
    assert "border-left-color:" in _rule(".message-row.user .bubble blockquote")
    print_block = CSS.split("@media print", 1)[1]
    assert ".composer-quote" in print_block


def test_markdown_lite_renders_blockquotes_and_followup_text():
    source = _between("  function escapeHtml(", "  // ---------------------------------------------------------------\n  // Tabs")
    out = _run(
        "const DIAGRAM_META = {};\n"
        + source
        + r"""
        const quoted = renderMarkdownLite("> Line one\n>\n> - **Item A**\n> - Item B\n\nPlease include Item A in the backlog.");
        const nested = renderMarkdownLite("> > > > > Deep quote");
        console.log(JSON.stringify({ quoted, nested }));
        """
    )
    assert "<blockquote>" in out["quoted"]
    assert "<p>Line one</p>" in out["quoted"]
    assert "<ul><li><strong>Item A</strong></li><li>Item B</li></ul>" in out["quoted"]
    assert "</blockquote><p>Please include Item A in the backlog.</p>" in out["quoted"]
    assert out["nested"].count("<blockquote>") == 4


def test_quote_action_supports_full_reply_and_selected_excerpt():
    icons_block = _between("  const MESSAGE_ACTION_ICONS = {", "  function setSpeakButtonIdle(")
    actions_block = _between("  function addMessageCopyButton(", "  function addMessage(")
    quote_block = _between(
        "  function selectedTextWithin(",
        "  // ---------------------------------------------------------------\n  // Follow-up message queue",
    )
    out = _run(
        r"""
        let focused = null;
        function makeEl(tag) {
          const attrs = {};
          const listeners = {};
          const node = {
            tag, type: "", className: "", innerHTML: "", textContent: "", title: "", hidden: false, dataset: {}, children: [],
            setAttribute(k, v) { attrs[k] = String(v); },
            getAttribute(k) { return attrs[k]; },
            addEventListener(ev, fn) { (listeners[ev] ||= []).push(fn); },
            appendChild(ch) { this.children.push(ch); return ch; },
            contains(target) { return target === this || this.children.includes(target); },
            focus() { focused = node; },
            click() { (listeners.click || []).forEach((fn) => fn()); },
          };
          return node;
        }
        const document = { createElement: makeEl };
        const SPEECH_SUPPORTED = false;
        const copyText = () => {};
        const el = {
          composerQuote: makeEl("div"),
          composerQuoteLabel: makeEl("span"),
          composerQuotePreview: makeEl("span"),
          composerQuoteRemoveBtn: makeEl("button"),
          messageInput: makeEl("div"),
        };
        el.composerQuote.hidden = true;
        const state = { pendingQuote: null, isSending: false };
        let currentSelection = null;
        const window = { getSelection: () => currentSelection };
        """
        + icons_block
        + quote_block
        + actions_block
        + r"""
        const meta = makeEl("div");
        const bubble = makeEl("div");
        const innerNode = makeEl("p");
        bubble.appendChild(innerNode);
        const outsideNode = makeEl("p");

        addMessageActionButtons(meta, "Full reply line 1\n\nFull reply line 2", bubble);
        const quoteBtn = meta.children.find((c) => c.className.includes("quote-btn"));

        // 1. No selection -> quotes entire reply.
        quoteBtn.click();
        const fullState = {
          hidden: el.composerQuote.hidden,
          label: el.composerQuoteLabel.textContent,
          text: state.pendingQuote.text,
          focusedInput: focused === el.messageInput,
        };

        // 2. Selection inside bubble -> quotes excerpt only.
        currentSelection = {
          isCollapsed: false,
          rangeCount: 1,
          toString: () => "  Specific finding  ",
          getRangeAt: () => ({ startContainer: innerNode, endContainer: innerNode }),
        };
        quoteBtn.click();
        const excerptState = {
          label: el.composerQuoteLabel.textContent,
          text: state.pendingQuote.text,
          isExcerpt: state.pendingQuote.isExcerpt,
        };

        // 3. Selection outside bubble -> ignores outside selection, quotes full reply.
        currentSelection = {
          isCollapsed: false,
          rangeCount: 1,
          toString: () => "Unrelated sidebar text",
          getRangeAt: () => ({ startContainer: outsideNode, endContainer: outsideNode }),
        };
        quoteBtn.click();
        const outsideSelectionState = {
          label: el.composerQuoteLabel.textContent,
          text: state.pendingQuote.text,
        };

        // 4. Standard markdown formatting of quoted message + follow-up.
        const formatted = formatQuotedMessage("Line A\n\nLine B", "Please add Line B");
        const formattedOnlyQuote = formatQuotedMessage("Line A", "");

        // 5. Remove button clears pending quote and hides bar.
        el.composerQuoteRemoveBtn.click();
        const afterRemove = { hidden: el.composerQuote.hidden, pendingQuote: state.pendingQuote };

        console.log(JSON.stringify({
          quoteLabel: quoteBtn.getAttribute("aria-label"),
          fullState,
          excerptState,
          outsideSelectionState,
          formatted,
          formattedOnlyQuote,
          afterRemove,
        }));
        """
    )
    assert out["quoteLabel"] == "Quote"
    assert out["fullState"] == {
        "hidden": False,
        "label": "Quoting response",
        "text": "Full reply line 1\n\nFull reply line 2",
        "focusedInput": True,
    }
    assert out["excerptState"] == {
        "label": "Quoting excerpt",
        "text": "Specific finding",
        "isExcerpt": True,
    }
    assert out["outsideSelectionState"] == {
        "label": "Quoting response",
        "text": "Full reply line 1\n\nFull reply line 2",
    }
    assert out["formatted"] == "> Line A\n>\n> Line B\n\nPlease add Line B"
    assert out["formattedOnlyQuote"] == "> Line A"
    assert out["afterRemove"] == {"hidden": True, "pendingQuote": None}


def test_user_prompt_retry_button_sends_queues_and_handles_attachments():
    icons_block = _between("  const MESSAGE_ACTION_ICONS = {", "  function setSpeakButtonIdle(")
    storage_block = _between(
        "  const turnFilesByTranscriptIndex = new Map();",
        "  // The pipeline this chat last worked with,",
    )
    retry_block = _between("  function addMessageRetryButton(", "  function addMessage(")
    out = _run(
        r"""
        function makeEl(tag) {
          const attrs = {};
          const listeners = {};
          return {
            tag, type: "", className: "", innerHTML: "", disabled: false, dataset: {}, children: [],
            setAttribute(k, v) { attrs[k] = String(v); },
            getAttribute(k) { return attrs[k]; },
            addEventListener(ev, fn) { (listeners[ev] ||= []).push(fn); },
            appendChild(ch) { this.children.push(ch); return ch; },
            async click() {
              for (const fn of (listeners.click || [])) {
                await fn();
              }
            },
          };
        }
        // Minimal in-memory IndexedDB stub to verify persistence across reloads and session deletion.
        const idbRows = new Map();
        const indexedDB = {
          open() {
            const req = {};
            const db = {
              objectStoreNames: { contains: () => true },
              createObjectStore() { return { createIndex() {} }; },
              transaction(_name, _mode) {
                const tx = {};
                const finish = () => { if (tx.oncomplete) tx.oncomplete(); };
                tx.objectStore = () => ({
                  put(val) { idbRows.set(val.key, val); Promise.resolve().then(finish); },
                  get(key) {
                    const r = {};
                    Promise.resolve().then(() => { r.result = idbRows.get(key); if (r.onsuccess) r.onsuccess(); });
                    return r;
                  },
                  index() {
                    return {
                      getAllKeys(sessionId) {
                        const r = {};
                        Promise.resolve().then(() => {
                          r.result = Array.from(idbRows.values()).filter((v) => v.sessionId === sessionId).map((v) => v.key);
                          if (r.onsuccess) r.onsuccess();
                          Promise.resolve().then(finish);
                        });
                        return r;
                      },
                    };
                  },
                  delete(key) { idbRows.delete(key); },
                });
                return tx;
              },
            };
            Promise.resolve().then(() => { req.result = db; if (req.onsuccess) req.onsuccess(); });
            return req;
          },
        };
        const document = { createElement: makeEl };
        const state = { isSending: false, sessionId: null };
        let baseUrl = "http://127.0.0.1:8080";
        const currentBaseUrl = () => baseUrl;
        const sent = [];
        const queued = [];
        const toasts = [];
        const sendMessage = (text, files) => sent.push({ text, files });
        const enqueueMessage = (text, files) => queued.push({ text, files });
        const toast = (msg) => toasts.push(msg);
        """
        + icons_block
        + storage_block
        + retry_block
        + r"""
        (async () => {
          // Turn 0 sent before sessionId exists, then sessionId arrives and persists to IndexedDB.
          rememberTurnAttachments(0, [{ name: "brief.pdf", mime_type: "application/pdf", data_base64: "AA==" }], null);
          state.sessionId = "sess-1";
          persistCurrentTurnAttachmentsForSession("sess-1");
          await new Promise((r) => setTimeout(r, 10));

          const meta1 = makeEl("div");
          addMessageRetryButton(meta1, "Generate backlog", { transcriptIndex: 0, attachmentNames: ["brief.pdf"] });
          const btn1 = meta1.children[0];

          // 1. Idle -> sends immediately with cached attachment payload.
          await btn1.click();

          // 2. Simulate full reload (clear in-memory caches) -> restores payload from IndexedDB!
          turnFilesByTranscriptIndex.clear();
          sessionAttachmentCache.clear();
          state.isSending = true;
          await btn1.click();

          // 3. Delete session removes stored attachments from IndexedDB.
          await deleteSessionAttachments("sess-1");
          const remainingDbKeys = Array.from(idbRows.keys());

          // 4. Reloaded prompt with attachmentNames but no stored bytes -> warns and still retries text.
          state.isSending = false;
          const meta2 = makeEl("div");
          addMessageRetryButton(meta2, "Analyze workbook", { transcriptIndex: 5, attachmentNames: ["data.xlsx"] });
          await meta2.children[0].click();

          // 5. Disconnected -> toasts and does not send.
          baseUrl = "";
          await meta2.children[0].click();

          console.log(JSON.stringify({
            label: btn1.getAttribute("aria-label"),
            tooltip: btn1.dataset.tooltip,
            sent,
            queued,
            remainingDbKeys,
            toasts,
          }));
        })();
        """
    )
    assert out["label"] == "Retry prompt"
    assert out["tooltip"] == "Retry prompt"
    assert out["sent"] == [
        {"text": "Generate backlog", "files": [{"name": "brief.pdf", "mime_type": "application/pdf", "data_base64": "AA=="}]},
        {"text": "Analyze workbook", "files": []},
    ]
    assert out["queued"] == [
        {"text": "Generate backlog", "files": [{"name": "brief.pdf", "mime_type": "application/pdf", "data_base64": "AA=="}]},
    ]
    assert out["remainingDbKeys"] == []
    assert out["toasts"] == [
        "Queued prompt to retry.",
        "Retrying prompt without original attachments (re-attach files if needed).",
        "Set a Base URL and click Connect first.",
    ]


def test_quote_and_retry_wired_into_composer_and_session_reset():
    submit_block = _between('  el.composerForm.addEventListener("submit",', "  // Save chat")
    assert "formatQuotedMessage(state.pendingQuote.text, baseQuery)" in submit_block
    assert "clearPendingQuote();" in submit_block

    clear_block = _between("  function clearLocalChatState(", "  function newChat(")
    assert "clearPendingQuote();" in clear_block
    assert "turnFilesByTranscriptIndex.clear();" in clear_block

    stopped_block = _between("      showStopped(text) {", "  async function copyText(")
    assert "addMessageActionButtons(meta, text, bubble);" in stopped_block

    replay_block = _between("  function replayTranscriptIntoView(", "  function switchToSession(")
    assert 'isMarkdown: turn.role === "agent" || turn.role === "user"' in replay_block


def test_attachments_are_deleted_when_a_chat_drops_off_the_history_list():
    code = _between("  function saveSessionHistory(", "  function truncateText(")
    out = _run(r"""
      const SESSION_HISTORY_KEY = "h", SESSION_HISTORY_MAX_ENTRIES = 4;
      let lastHistorySaveOk = true, failures = 0, deleted = [];
      const state = { sessionId: "s0" };
      const localStorage = { setItem() { if (failures-- > 0) throw new Error("quota"); } };
      function deleteSessionAttachments(id) { deleted.push(id); }
    """ + code + r"""
      const chats = (n) => Array.from({ length: n }, (_, i) => ({ sessionId: `s${i}`, lastActiveAt: i }));
      const run = (n, fail) => { deleted = []; failures = fail; saveSessionHistory(chats(n)); return deleted; };
      console.log(JSON.stringify({ fits: run(4, 0), over: run(6, 0), quota: run(4, 1), failed: run(6, 2) }));
    """)
    # s0 is the open chat, so its files always stay; a failed save removes nothing.
    assert out == {"fits": [], "over": ["s1"], "quota": ["s1"], "failed": []}


def test_a_chat_without_a_session_asks_for_a_new_one():
    out = _run("const state = { sessionId: null };" + _between("  function withSessionIdParam(", "  function setStatusPill(") + r"""
      const fresh = [withSessionIdParam("/a"), withSessionIdParam("/a?x=1")];
      state.sessionId = "s 1";
      console.log(JSON.stringify([...fresh, withSessionIdParam("/a")]));
    """)
    assert out == ["/a?new_session=1", "/a?x=1&new_session=1", "/a?session_id=s%201"]
    # Both ways of sending a message.
    assert APP.count("...(sessionId ? { session_id: sessionId } : { new_session: true })") == 2
