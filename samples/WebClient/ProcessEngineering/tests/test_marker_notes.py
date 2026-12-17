"""Tests for conversation Marker Notes (timeline bookmarks & annotations with date/time)."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEBCLIENT_ROOT = Path(__file__).resolve().parents[1]


def test_marker_notes_markup_styles_and_web_guidance_hooks():
    html = (WEBCLIENT_ROOT / "public" / "index.html").read_text(encoding="utf-8")
    css = (WEBCLIENT_ROOT / "public" / "style.css").read_text(encoding="utf-8")
    app = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")

    # Toolbar, chat-viewport wrapper (so jumpToLatestBtn stays centered when drawer opens), and drawer elements
    for elem_id in (
        'id="chatViewport"',
        'id="addMarkerBtn"',
        'id="markersPanelBtn"',
        'id="markersCountBadge"',
        'id="markersPanel"',
        'id="markersPanelCount"',
        'id="markersPanelAddBtn"',
        'id="markersPanelCloseBtn"',
        'id="markersSearchInput"',
        'id="markersKindFilters"',
        'id="markersEmpty"',
        'id="markersList"',
        'id="markerNoteDialog"',
        'id="markerNoteForm"',
        'id="markerTitleInput"',
        'id="markerKindSelect"',
        'id="markerDateTimeInput"',
        'id="markerNoteInput"',
    ):
        assert elem_id in html, f"Missing {elem_id} in index.html"

    # Native <dialog closedby="any"> without redundant role="dialog" / aria-modal
    dialog_match = re.search(r'<dialog[^>]+id="markerNoteDialog"[^>]*>', html)
    assert dialog_match is not None, "Missing native <dialog id='markerNoteDialog'>"
    dialog_tag = dialog_match.group(0)
    assert 'closedby="any"' in dialog_tag
    assert 'aria-labelledby="markerDialogTitle"' in dialog_tag
    assert 'role="dialog"' not in dialog_tag
    assert "aria-modal" not in dialog_tag

    # Modern Web Guidance scroll containment, accessibility, dark-mode print, and layout rules
    for css_rule in (
        ".chat-viewport",
        ".copy-btn:focus-visible",
        "@media (hover: none)",
        ".marker-timeline-jump-btn",
        "dialog.marker-dialog:modal",
        "dialog.marker-dialog::backdrop",
        ".markers-drawer",
        ".chat-marker-divider",
        ".message-marker-note",
        ".marker-jump-highlight",
        "break-inside: avoid;",
    ):
        assert css_rule in css, f"Missing expected CSS rule: {css_rule}"

    # Core JS functions, persistence, IME-safe submit, shortcut guards, focus preservation
    for snippet in (
        "const DRAFT_MARKERS_KEY =",
        "function normalizeMarkerRecord(",
        "function compareMarkersChronologically(",
        "function sortMarkersChronologically(",
        "function filterMarkers(",
        "function escapeMarkdownInline(",
        "function formatMarkerDateTime(",
        "function insertTimelineMarkerInOrder(",
        "function insertMessageMarkerInOrder(",
        "function syncActiveMarkerInDrawer(",
        "function pulseMarkerHighlight(",
        "function openMarkerDialog(",
        "function saveMarkerFromDialog(",
        "function deleteMarker(",
        "function jumpToMarker(",
        "function toggleMarkersPanel(",
        "function addMessageMarkerButton(",
        "function isMarkerShortcutEvent(",
        "if (e.target !== dlg) return false;",
        "attachDialogLightDismissFallback(el.markerNoteDialog);",
        "el.markerNoteDialog.returnValue = \"\";",
        "if (e.isComposing || e.keyCode === 229) return;",
        "replayTranscriptIntoView(entry.transcript || [], entry.markers || []);",
        "## Timeline Markers & Annotations",
        "Alt+Shift+M",
    ):
        assert snippet in app, f"Missing expected marker implementation snippet: {snippet}"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_marker_notes_logic_ordering_shortcuts_and_markdown_export_in_node():
    """Runs the real Marker Notes helpers, DOM insertion ordering, shortcut guards,
    and buildTranscriptMarkdown() extracted from public/app.js inside Node.js."""
    app_src = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")

    marker_start = app_src.index("  const MARKER_KIND_LABELS = {")
    marker_end = app_src.index("  function buildMarkerTimeElement(")
    marker_pure_slice = app_src[marker_start:marker_end]

    insert_start = app_src.index("  function insertTimelineMarkerInOrder(")
    insert_end = app_src.index("  function findMarkerElementInChat(")
    insert_slice = app_src[insert_start:insert_end]

    shortcut_start = app_src.index("  function isMarkerShortcutEvent(")
    shortcut_end = app_src.index("  // Keyboard shortcut: Alt+Shift+M")
    shortcut_slice = app_src[shortcut_start:shortcut_end]

    md_start = app_src.index("  function formatMarkerMarkdownCallout(")
    md_end = app_src.index("  // Shared by Save Chat")
    md_slice = app_src[md_start:md_end]

    node_script = f"""
const state = {{ transcript: [], markers: [], activeTab: "chat" }};
function formatTime(d) {{
  const dt = new Date(d);
  return dt.toISOString().slice(11, 16);
}}
function isNearChatBottom() {{ return true; }}
function finishScrollUpdate() {{}}
function updateJumpToLatestVisibility() {{}}

// Minimal DOM container mock to verify chronological insertion (including mid-stream rows)
function makeClassList(initial = []) {{
  const set = new Set(initial);
  return {{
    contains: (c) => set.has(c),
    add: (c) => set.add(c),
    remove: (c) => set.delete(c),
  }};
}}
function makeNode(classes = [], dataset = {{}}) {{
  return {{
    classList: makeClassList(classes),
    dataset: {{ ...dataset }},
    children: [],
    appendChild(child) {{ this.children.push(child); return child; }},
    insertBefore(child, ref) {{
      const idx = this.children.indexOf(ref);
      if (idx === -1) this.children.push(child);
      else this.children.splice(idx, 0, child);
      return child;
    }},
    querySelector() {{ return null; }},
  }};
}}

const emptyStateNode = makeNode(["empty-state"]);
emptyStateNode.style = {{ display: "" }};
const chatContainerNode = makeNode(["chat-container"]);
chatContainerNode.appendChild(emptyStateNode);

const el = {{
  app: {{ hidden: false }},
  emptyState: emptyStateNode,
  chatContainer: chatContainerNode,
  markerNoteDialog: {{ open: false }},
  visualLightboxDialog: {{ open: false }},
  complianceModal: {{ hidden: true }},
}};

function createTimelineMarkerElement(m) {{
  return makeNode(["chat-marker-divider"], {{
    markerId: m.id,
    markerKind: m.kind,
    afterTranscriptIndex: String(m.afterTranscriptIndex),
    createdAt: m.createdAt,
  }});
}}
function createMessageMarkerElement(m) {{
  return makeNode(["message-marker-note"], {{
    markerId: m.id,
    markerKind: m.kind,
    createdAt: m.createdAt,
  }});
}}

{marker_pure_slice}
{insert_slice}
{shortcut_slice}
{md_slice}

// 1. normalizeMarkerRecord validation, newline collapsing & defaults
if (normalizeMarkerRecord({{ title: "   " }}) !== null) throw new Error("Blank title should be rejected");

const mNewlineTitle = normalizeMarkerRecord({{
  id: "mk-nl",
  title: "Confirm **P0**\\nscope  now",
  kind: "decision",
  createdAt: "2026-12-16T09:15:00.000Z",
}});
if (mNewlineTitle.title !== "Confirm **P0** scope now") {{
  throw new Error("Expected collapsed title, got: " + JSON.stringify(mNewlineTitle.title));
}}

const mTimelineStart = normalizeMarkerRecord({{
  id: "mk-0",
  title: "Kickoff Alignment",
  note: "Scoped FinOps + ITSM goals.",
  kind: "milestone",
  createdAt: "2026-12-16T09:00:00.000Z",
  anchorType: "timeline",
  afterTranscriptIndex: 0,
}});

const mPinnedMsg = normalizeMarkerRecord({{
  id: "mk-1",
  title: "Key **Commitment** Finding",
  note: "75% Savings Plan target agreed\\nReview quarterly.",
  kind: "decision",
  createdAt: "2026-12-16T09:15:00.000Z",
  anchorType: "message",
  transcriptIndex: 0,
  afterTranscriptIndex: 1,
}});

const mTimelineLater = normalizeMarkerRecord({{
  id: "mk-2",
  title: "Follow-up on CMDB",
  note: "Confirm discovery tool owners.",
  kind: "action",
  createdAt: "2026-12-16T09:45:00.000Z",
  anchorType: "timeline",
  afterTranscriptIndex: 2,
}});

const mInvalidKind = normalizeMarkerRecord({{
  id: "mk-bad",
  title: "Fallback Kind Check",
  kind: "not-a-real-kind",
  createdAt: "not-a-date",
}});
if (mInvalidKind.kind !== "milestone") throw new Error("Unknown kind must fall back to milestone");
if (Number.isNaN(new Date(mInvalidKind.createdAt).getTime())) throw new Error("Invalid date must fall back to valid ISO");

// 2. Date/time helpers
const formattedDt = formatMarkerDateTime(mPinnedMsg.createdAt);
if (!formattedDt || formattedDt.length < 6) throw new Error("formatMarkerDateTime returned empty");
const localStr = formatDateTimeLocalValue("2026-12-16T09:15:00.000Z");
if (!/^\\d{{4}}-\\d{{2}}-\\d{{2}}T\\d{{2}}:\\d{{2}}$/.test(localStr)) {{
  throw new Error("Bad datetime-local format: " + localStr);
}}
const roundTrippedIso = parseDateTimeLocalValue(localStr);
if (Number.isNaN(new Date(roundTrippedIso).getTime())) throw new Error("parseDateTimeLocalValue invalid");

// 3. Mid-stream DOM insertion ordering: user msg (idx=0) + settled error row + active streaming row
const userRow0 = makeNode(["message-row", "user"], {{ transcriptIndex: "0" }});
const settledErrorRow = makeNode(["message-row", "agent", "error"], {{}}); // settled error: no transcriptIndex, no streaming flag
const streamingAgentRow = makeNode(["message-row", "agent"], {{ streaming: "true" }}); // live streaming reply
chatContainerNode.appendChild(userRow0);
chatContainerNode.appendChild(settledErrorRow);
chatContainerNode.appendChild(streamingAgentRow);

const midStreamMarker = normalizeMarkerRecord({{
  id: "mk-mid",
  title: "Mid-stream note",
  kind: "idea",
  createdAt: "2026-12-16T09:11:00.000Z",
  anchorType: "timeline",
  afterTranscriptIndex: 1,
}});
insertTimelineMarkerInOrder(midStreamMarker, {{ skipScroll: true }});

const labelNode = (n) => n.dataset.markerId || (n.dataset.streaming === "true" ? "streaming" : (n.dataset.transcriptIndex ? "msg-" + n.dataset.transcriptIndex : "error"));
const orderedKinds = chatContainerNode.children.slice(1).map(labelNode);
if (JSON.stringify(orderedKinds) !== JSON.stringify(["msg-0", "error", "mk-mid", "streaming"])) {{
  throw new Error("Mid-stream timeline marker must skip settled error row and insert BEFORE active streaming row, got: " + JSON.stringify(orderedKinds));
}}

// Insert an earlier-timestamp marker at the same afterTranscriptIndex=1 -> must precede mk-mid
const earlierMidMarker = normalizeMarkerRecord({{
  id: "mk-mid-early",
  title: "Earlier note",
  kind: "milestone",
  createdAt: "2026-12-16T09:05:00.000Z",
  anchorType: "timeline",
  afterTranscriptIndex: 1,
}});
insertTimelineMarkerInOrder(earlierMidMarker, {{ skipScroll: true }});
const orderedWithEdit = chatContainerNode.children.slice(1).map(labelNode);
if (JSON.stringify(orderedWithEdit) !== JSON.stringify(["msg-0", "error", "mk-mid-early", "mk-mid", "streaming"])) {{
  throw new Error("Chronological sibling ordering failed: " + JSON.stringify(orderedWithEdit));
}}

// 4. Shortcut guards (Alt+Shift+M using e.code === "KeyM" for macOS compatibility)
const baseEvt = {{ altKey: true, shiftKey: true, ctrlKey: false, metaKey: false, code: "KeyM", key: "Â", isComposing: false, target: {{ closest: () => null }} }};
if (!isMarkerShortcutEvent(baseEvt)) throw new Error("Alt+Shift+M with code KeyM should trigger on chat tab");
if (isMarkerShortcutEvent({{ ...baseEvt, shiftKey: false }})) throw new Error("Plain Alt+M must not hijack Option+M");
if (isMarkerShortcutEvent({{ ...baseEvt, target: {{ closest: () => ({{}}) }} }})) throw new Error("Shortcut must not trigger inside editable inputs");
el.app.hidden = true;
if (isMarkerShortcutEvent(baseEvt)) throw new Error("Shortcut must not trigger over hidden app / SSO login gate");
el.app.hidden = false;
el.complianceModal.hidden = false;
if (isMarkerShortcutEvent(baseEvt)) throw new Error("Shortcut must not trigger over open compliance modal");
el.complianceModal.hidden = true;

// 5. Chronological sorting & filtering
const sorted = sortMarkersChronologically([mTimelineLater, mTimelineStart, mPinnedMsg]);
const sortedIds = sorted.map((m) => m.id);
if (JSON.stringify(sortedIds) !== JSON.stringify(["mk-0", "mk-1", "mk-2"])) {{
  throw new Error("Unexpected chronological sort order: " + JSON.stringify(sortedIds));
}}
if (filterMarkers(sorted, "", "decision").length !== 1) throw new Error("Kind filter failed");
if (filterMarkers(sorted, "cmdb", "all").length !== 1) throw new Error("Search query filter failed");
if (filterMarkers(sorted, "action item", "all").length !== 1) throw new Error("Kind label search failed");

// 6. Markdown transcript export with escaped title & exact chronological interleaving
state.transcript = [
  {{ role: "user", text: "What should our Savings Plan target be?", timestamp: new Date("2026-12-16T09:10:00.000Z") }},
  {{ role: "agent", text: "Recommend targeting 75% commitment coverage.", timestamp: new Date("2026-12-16T09:12:00.000Z") }},
];
state.markers = [mTimelineLater, mPinnedMsg, mTimelineStart];

const md = buildTranscriptMarkdown();
if (!md.includes("## Timeline Markers & Annotations")) throw new Error("Missing marker index header");
if (!md.includes("Key \\\\*\\\\*Commitment\\\\*\\\\* Finding")) throw new Error("Markdown special chars in title not escaped:\\n" + md);

const body = md.slice(md.indexOf("---"));
const idxM0 = body.indexOf("Kickoff Alignment");
const idxTurn0 = body.indexOf("What should our Savings Plan target be?");
const idxM1 = body.indexOf("Key \\\\*\\\\*Commitment\\\\*\\\\* Finding");
const idxTurn1 = body.indexOf("Recommend targeting 75% commitment coverage.");
const idxM2 = body.indexOf("Follow-up on CMDB");

if (!(idxM0 >= 0 && idxM0 < idxTurn0 && idxTurn0 < idxM1 && idxM1 < idxTurn1 && idxTurn1 < idxM2)) {{
  throw new Error("Markers not interleaved in exact chronological order in Markdown export:\\n" + body);
}}
if (!body.includes("> Review quarterly.")) throw new Error("Multi-line marker note not formatted as blockquote");

console.log(JSON.stringify({{ ok: true, sortedIds, orderedWithEdit, formattedDt }}));
"""

    result = subprocess.run(
        ["node", "-e", node_script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"Node test failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["ok"] is True
    assert payload["sortedIds"] == ["mk-0", "mk-1", "mk-2"]
