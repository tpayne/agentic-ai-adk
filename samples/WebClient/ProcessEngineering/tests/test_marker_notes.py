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

    # Toolbar & timeline drawer elements
    for elem_id in (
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

    # Modern Web Guidance scroll containment & print hiding
    assert "dialog.marker-dialog:modal" in css
    assert "dialog.marker-dialog::backdrop" in css
    assert ".markers-drawer" in css
    assert ".chat-marker-divider" in css
    assert ".message-marker-note" in css
    assert ".marker-jump-highlight" in css

    # Core JS functions, persistence, IME-safe submit, returnValue reset
    for snippet in (
        "function normalizeMarkerRecord(",
        "function sortMarkersChronologically(",
        "function filterMarkers(",
        "function formatMarkerDateTime(",
        "function openMarkerDialog(",
        "function saveMarkerFromDialog(",
        "function deleteMarker(",
        "function jumpToMarker(",
        "function toggleMarkersPanel(",
        "function addMessageMarkerButton(",
        "attachDialogLightDismissFallback(el.markerNoteDialog);",
        "el.markerNoteDialog.returnValue = \"\";",
        "if (e.isComposing || e.keyCode === 229) return;",
        "replayTranscriptIntoView(entry.transcript || [], entry.markers || []);",
        "## Timeline Markers & Annotations",
    ):
        assert snippet in app, f"Missing expected marker implementation snippet: {snippet}"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_marker_notes_logic_and_markdown_export_in_node():
    """Runs the real Marker Notes helper functions and buildTranscriptMarkdown()
    extracted from public/app.js inside Node.js to verify chronological ordering,
    filtering, date/time handling, and Markdown export placement."""
    app_src = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")

    marker_start = app_src.index("  const MARKER_KIND_LABELS = {")
    marker_end = app_src.index("  function buildMarkerTimeElement(")
    marker_pure_slice = app_src[marker_start:marker_end]

    md_start = app_src.index("  function formatMarkerMarkdownCallout(")
    md_end = app_src.index("  // Shared by Save Chat")
    md_slice = app_src[md_start:md_end]

    node_script = f"""
const state = {{ transcript: [], markers: [] }};
function formatTime(d) {{
  const dt = new Date(d);
  return dt.toISOString().slice(11, 16);
}}
{marker_pure_slice}
{md_slice}

// 1. normalizeMarkerRecord validation & defaults
const rejected = normalizeMarkerRecord({{ title: "   " }});
if (rejected !== null) throw new Error("Blank title should be rejected");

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
  title: "Key Commitment Finding",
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

// 3. Chronological sorting
const sorted = sortMarkersChronologically([mTimelineLater, mTimelineStart, mPinnedMsg]);
const sortedIds = sorted.map((m) => m.id);
if (JSON.stringify(sortedIds) !== JSON.stringify(["mk-0", "mk-1", "mk-2"])) {{
  throw new Error("Unexpected chronological sort order: " + JSON.stringify(sortedIds));
}}

// 4. Filtering by query and kind
const decOnly = filterMarkers(sorted, "", "decision");
if (decOnly.length !== 1 || decOnly[0].id !== "mk-1") throw new Error("Kind filter failed");

const queryHit = filterMarkers(sorted, "cmdb", "all");
if (queryHit.length !== 1 || queryHit[0].id !== "mk-2") throw new Error("Search query filter failed");

const kindLabelHit = filterMarkers(sorted, "action item", "all");
if (kindLabelHit.length !== 1 || kindLabelHit[0].id !== "mk-2") throw new Error("Kind label search failed");

// 5. Markdown transcript export with markers in exact chronological positions
state.transcript = [
  {{ role: "user", text: "What should our Savings Plan target be?", timestamp: new Date("2026-12-16T09:10:00.000Z") }},
  {{ role: "agent", text: "Recommend targeting 75% commitment coverage.", timestamp: new Date("2026-12-16T09:12:00.000Z") }},
];
state.markers = [mTimelineLater, mPinnedMsg, mTimelineStart];

const md = buildTranscriptMarkdown();
if (!md.includes("## Timeline Markers & Annotations")) throw new Error("Missing marker index header");

const bodyStart = md.indexOf("---");
const body = md.slice(bodyStart);
const idxM0 = body.indexOf("Kickoff Alignment");
const idxTurn0 = body.indexOf("What should our Savings Plan target be?");
const idxM1 = body.indexOf("Key Commitment Finding");
const idxTurn1 = body.indexOf("Recommend targeting 75% commitment coverage.");
const idxM2 = body.indexOf("Follow-up on CMDB");

if (!(idxM0 >= 0 && idxM0 < idxTurn0 && idxTurn0 < idxM1 && idxM1 < idxTurn1 && idxTurn1 < idxM2)) {{
  throw new Error("Markers not interleaved in exact chronological order in Markdown export:\\n" + body);
}}
if (!body.includes("> Review quarterly.")) throw new Error("Multi-line marker note not formatted as blockquote");

console.log(JSON.stringify({{ ok: true, sortedIds, formattedDt, markdownLen: md.length }}));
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
