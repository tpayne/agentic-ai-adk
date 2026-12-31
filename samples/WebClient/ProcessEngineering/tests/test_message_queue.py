"""Tests for follow-up message queuing (-> send now, inline edit, delete)."""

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


QUEUE_HARNESS = r"""
  function makeClassList(owner) {
    const set = new Set();
    return {
      add(c) { set.add(c); },
      remove(c) { set.delete(c); },
      toggle(c, force) {
        if (force === undefined) {
          if (set.has(c)) { set.delete(c); return false; }
          set.add(c); return true;
        }
        if (force) set.add(c); else set.delete(c);
        return Boolean(force);
      },
      contains(c) { return set.has(c); },
      toArray() { return Array.from(set); },
    };
  }

  let focusedNode = null;
  function makeEl(tag) {
    const attrs = {};
    const listeners = {};
    const node = {
      tag,
      type: "",
      className: "",
      textContent: "",
      value: "",
      title: "",
      hidden: false,
      disabled: false,
      rows: 0,
      dataset: {},
      children: [],
      _innerHTML: "",
      get innerHTML() { return this._innerHTML; },
      set innerHTML(v) { this._innerHTML = String(v); if (v === "") this.children = []; },
      setAttribute(k, v) { attrs[k] = String(v); },
      getAttribute(k) { return attrs[k]; },
      addEventListener(ev, fn) { (listeners[ev] ||= []).push(fn); },
      appendChild(ch) { this.children.push(ch); return ch; },
      focus() { focusedNode = node; },
      setSelectionRange(from, to) { this.selectionStart = from; this.selectionEnd = to; },
      click() { (listeners.click || []).forEach((fn) => fn()); },
      dispatch(ev, payload = {}) {
        const e = { preventDefault() {}, stopPropagation() {}, ...payload };
        (listeners[ev] || []).forEach((fn) => fn(e));
      },
      querySelector(sel) {
        const m = sel.match(/^\[data-queue-id="([^"]+)"\]\s+\.([a-z0-9-]+)$/i);
        if (m) {
          const li = this.children.find((c) => c.dataset && c.dataset.queueId === m[1]);
          return li ? li.findByClass(m[2]) : null;
        }
        if (sel.startsWith(".")) return this.findByClass(sel.slice(1));
        return null;
      },
      findByClass(cls) {
        if (this.className.split(/\s+/).includes(cls) || this.classList.contains(cls)) return this;
        for (const ch of this.children) {
          const found = ch.findByClass(cls);
          if (found) return found;
        }
        return null;
      },
    };
    node.classList = makeClassList(node);
    return node;
  }

  const document = { createElement: makeEl, get activeElement() { return focusedNode; } };
  const el = {
    messageQueue: makeEl("div"),
    messageQueueTitle: makeEl("span"),
    messageQueueStatus: makeEl("span"),
    messageQueueList: makeEl("ol"),
    composerHint: makeEl("p"),
    messageInput: makeEl("div"),
    sendBtn: makeEl("button"),
    stopBtn: makeEl("button"),
  };
  el.messageQueue.hidden = true;
  el.messageQueueStatus.hidden = true;
  el.stopBtn.hidden = true;
  const state = {
    isSending: false,
    sessionId: "sess-1",
    messageQueue: [],
    editingQueueId: null,
    editingQueueDraft: null,
    sendQueuedNowId: null,
    resumeQueueAfterEdit: false,
  };
  const sent = [];
  const toasts = [];
  let stopCalls = 0;
  function sendMessage(text, files) { sent.push({ text, files }); }
  function stopCurrentTurn() { stopCalls += 1; }
  function toast(msg) { toasts.push(msg); }
"""

QUEUE_CODE = _between(
    "  const COMPOSER_PLACEHOLDER_IDLE =",
    "  async function sendMessage(",
)


def test_message_queue_markup_and_styles():
    composer = HTML.split('<form class="composer" id="composerForm">', 1)[1].split("</form>", 1)[0]
    for elem_id in ("messageQueue", "messageQueueTitle", "messageQueueStatus", "messageQueueList", "composerHint"):
        assert f'id="{elem_id}"' in composer
    assert '<ol class="composer-queue-list" id="messageQueueList" role="list" aria-labelledby="messageQueueTitle"></ol>' in composer
    assert "display: none" in _rule(".composer-queue[hidden]")
    assert "display: none" in _rule(".composer-queue-status[hidden]")
    assert "min-width: 26px" in _rule(".queue-action-btn")
    assert "min-height: 26px" in _rule(".queue-action-btn")
    assert "outline:" in _rule(".queue-action-btn:focus-visible")
    print_block = CSS.split("@media print", 1)[1]
    assert ".composer-queue" in print_block


def test_queue_enqueue_edit_delete_and_focus_management():
    out = _run(QUEUE_HARNESS + QUEUE_CODE + r"""
      state.isSending = true;
      updateComposerSendingState();
      const busyState = {
        editable: el.messageInput.contentEditable,
        placeholder: el.messageInput.dataset.placeholder,
        sendHidden: el.sendBtn.hidden,
        sendLabel: el.sendBtn.getAttribute("aria-label"),
        stopHidden: el.stopBtn.hidden,
      };

      const a = enqueueMessage("First follow-up");
      const b = enqueueMessage("Second with file", [{ name: "brief.pdf", mime_type: "application/pdf", data_base64: "AA==" }]);
      const afterEnqueue = {
        hidden: el.messageQueue.hidden,
        title: el.messageQueueTitle.textContent,
        count: el.messageQueueList.children.length,
        labelsRow1: [
          el.messageQueueList.children[0].findByClass("queue-send-btn").getAttribute("aria-label"),
          el.messageQueueList.children[0].findByClass("queue-edit-btn").getAttribute("aria-label"),
          el.messageQueueList.children[0].findByClass("queue-delete-btn").getAttribute("aria-label"),
        ],
        hasFileBadgeRow2: Boolean(el.messageQueueList.children[1].findByClass("composer-queue-files")),
      };

      // Enter inline edit on item A, type draft, enqueue item C, verify draft survives without losing edit.
      el.messageQueueList.children[0].findByClass("queue-edit-btn").click();
      const editInput = el.messageQueueList.children[0].findByClass("composer-queue-edit-input");
      editInput.value = "First follow-up edited";
      editInput.dispatch("input");
      enqueueMessage("Third follow-up");
      const draftPreserved = el.messageQueueList.children[0].findByClass("composer-queue-edit-input").value;

      // Save via Enter
      el.messageQueueList.children[0].findByClass("composer-queue-edit-input").dispatch("keydown", { key: "Enter", shiftKey: false });
      const afterSaveText = state.messageQueue[0].text;
      const focusAfterSave = focusedNode ? focusedNode.getAttribute("aria-label") : null;

      // Edit item B and cancel via Escape
      el.messageQueueList.children[1].findByClass("queue-edit-btn").click();
      const editB = el.messageQueueList.children[1].findByClass("composer-queue-edit-input");
      editB.value = "Discarded change";
      editB.dispatch("input");
      editB.dispatch("keydown", { key: "Escape" });
      const afterCancelText = state.messageQueue[1].text;

      // Empty edit on item WITH attachment falls back to default attachment prompt instead of deleting
      updateQueuedMessage(b.id, "   ");
      const afterEmptyWithFile = state.messageQueue.find((x) => x.id === b.id).text;

      // Empty edit on item WITHOUT attachment deletes it
      updateQueuedMessage(a.id, "   ");
      const idsAfterEmptyDelete = state.messageQueue.map((x) => x.text);

      // Delete remaining items via button and verify focus returns to composer input when empty
      el.messageQueueList.children[0].findByClass("queue-delete-btn").click();
      el.messageQueueList.children[0].findByClass("queue-delete-btn").click();
      const afterAllDeleted = {
        hidden: el.messageQueue.hidden,
        count: state.messageQueue.length,
        focusedComposer: focusedNode === el.messageInput,
      };

      console.log(JSON.stringify({
        busyState,
        afterEnqueue,
        draftPreserved,
        afterSaveText,
        focusAfterSave,
        afterCancelText,
        afterEmptyWithFile,
        idsAfterEmptyDelete,
        afterAllDeleted,
      }));
    """)
    assert out["busyState"] == {
        "editable": "true",
        "placeholder": "Queue a follow-up message…",
        "sendHidden": False,
        "sendLabel": "Queue message",
        "stopHidden": False,
    }
    assert out["afterEnqueue"] == {
        "hidden": False,
        "title": "Queued (2)",
        "count": 2,
        "labelsRow1": [
            "Send queued message 1 now",
            "Edit queued message 1",
            "Delete queued message 1",
        ],
        "hasFileBadgeRow2": True,
    }
    assert out["draftPreserved"] == "First follow-up edited"
    assert out["afterSaveText"] == "First follow-up edited"
    assert out["focusAfterSave"] == "Edit queued message 1"
    assert out["afterCancelText"] == "Second with file"
    assert out["afterEmptyWithFile"] == "Please review the attached file(s)."
    assert out["idsAfterEmptyDelete"] == ["Please review the attached file(s).", "Third follow-up"]
    assert out["afterAllDeleted"] == {"hidden": True, "count": 0, "focusedComposer": True}


def test_send_now_stops_current_turn_and_prioritizes_selected_item():
    out = _run(QUEUE_HARNESS + QUEUE_CODE + r"""
      state.isSending = true;
      const a = enqueueMessage("Item A");
      const b = enqueueMessage("Item B");
      const c = enqueueMessage("Item C");

      // Click -> on Item B while a turn is running: should request stop and mark B to run next.
      el.messageQueueList.children[1].findByClass("queue-send-btn").click();
      const midStop = {
        stopCalls,
        sendQueuedNowId: state.sendQueuedNowId,
        statusText: el.messageQueueStatus.textContent,
        btnDisabled: el.messageQueueList.children[1].findByClass("queue-send-btn").disabled,
      };

      // Turn finishes as "stopped" -> B is dequeued next, leaving [A, C].
      state.isSending = false;
      const picked = takeNextQueuedMessage("stopped");
      const remainingAfterStop = state.messageQueue.map((x) => x.text);

      // While idle (paused), clicking -> on C sends it immediately.
      el.messageQueueList.children[1].findByClass("queue-send-btn").click();
      console.log(JSON.stringify({
        midStop,
        picked: picked ? picked.text : null,
        remainingAfterStop,
        sentNow: sent.map((s) => s.text),
        remainingFinal: state.messageQueue.map((x) => x.text),
      }));
    """)
    assert out["midStop"] == {
        "stopCalls": 1,
        "sendQueuedNowId": 2,
        "statusText": "Sending selected next…",
        "btnDisabled": True,
    }
    assert out["picked"] == "Item B"
    assert out["remainingAfterStop"] == ["Item A", "Item C"]
    assert out["sentNow"] == ["Item C"]
    assert out["remainingFinal"] == ["Item A"]


def test_auto_dequeue_and_pause_rules():
    out = _run(QUEUE_HARNESS + QUEUE_CODE + r"""
      enqueueMessage("One");
      enqueueMessage("Two");
      enqueueMessage("Three");

      // Manual stop (no sendQueuedNowId) pauses queue rather than auto-sending.
      state.isSending = false;
      const onStop = takeNextQueuedMessage("stopped");
      const pausedBadge = { hidden: el.messageQueueStatus.hidden, text: el.messageQueueStatus.textContent };

      // Error also pauses queue.
      const onError = takeNextQueuedMessage("error");

      // Active inline edit defers auto-dequeue even on done.
      state.editingQueueId = state.messageQueue[0].id;
      const onDoneWhileEditing = takeNextQueuedMessage("done");
      state.editingQueueId = null;

      // Normal done auto-dequeues FIFO.
      const onDone1 = takeNextQueuedMessage("done");
      const onDone2 = takeNextQueuedMessage("done");

      // Clear empties remaining items and hides tray.
      clearMessageQueue();
      console.log(JSON.stringify({
        onStop,
        pausedBadge,
        onError,
        onDoneWhileEditing,
        onDone1: onDone1 ? onDone1.text : null,
        onDone2: onDone2 ? onDone2.text : null,
        afterClearHidden: el.messageQueue.hidden,
        afterClearCount: state.messageQueue.length,
      }));
    """)
    assert out == {
        "onStop": None,
        "pausedBadge": {"hidden": False, "text": "Paused — click → to send"},
        "onError": None,
        "onDoneWhileEditing": None,
        "onDone1": "One",
        "onDone2": "Two",
        "afterClearHidden": True,
        "afterClearCount": 0,
    }


def test_submit_routes_to_queue_and_session_reset_clears_queue():
    submit_block = _between('  el.composerForm.addEventListener("submit",', "  // Save chat")
    assert "if (state.isSending) {\n      enqueueMessage(query, files);" in submit_block
    assert "sendMessage(query, files);" in submit_block
    clear_block = _between("  function clearLocalChatState(", "  function newChat(")
    assert "clearMessageQueue();" in clear_block


def test_reply_finishing_during_an_edit_keeps_the_cursor_and_resumes_after():
    out = _run(QUEUE_HARNESS + QUEUE_CODE + r"""
      const box = () => el.messageQueueList.findByClass("composer-queue-edit-input");
      const openEdit = () => el.messageQueueList.findByClass("queue-edit-btn").click();
      const result = {};
      for (const [outcome, close] of [["done", "save"], ["done", "cancel"], ["done", "empty"], ["stopped", "save"], ["error", "cancel"]]) {
        clearMessageQueue();
        sent.length = 0;
        enqueueMessage("One");
        enqueueMessage("Two");
        openEdit();
        const before = box();
        before.value = close === "empty" ? "" : "One edited";
        before.dispatch("input");
        before.setSelectionRange(2, 2);
        const next = takeNextQueuedMessage(outcome);
        const after = box();
        const kept = after !== before && focusedNode === after && after.selectionStart === 2;
        el.messageQueueList.findByClass(close === "cancel" ? "queue-cancel-btn" : "queue-save-btn").click();
        result[`${outcome} ${close}`] = [next, kept, sent.map((m) => m.text), state.messageQueue.map((m) => m.text)];
      }
      console.log(JSON.stringify(result));
    """)
    assert out == {
        "done save": [None, True, ["One edited"], ["Two"]],
        "done cancel": [None, True, ["One"], ["Two"]],
        "done empty": [None, True, ["Two"], []],
        "stopped save": [None, True, [], ["One edited", "Two"]],
        "error cancel": [None, True, [], ["One", "Two"]],
    }
