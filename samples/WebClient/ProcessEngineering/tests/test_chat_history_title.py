"""Tests for manual and auto-guessed chat history titles in the ProcessEngineering WebClient."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEBCLIENT_ROOT = Path(__file__).resolve().parents[1]
APP = (WEBCLIENT_ROOT / "public" / "app.js").read_text(encoding="utf-8")
CSS = (WEBCLIENT_ROOT / "public" / "style.css").read_text(encoding="utf-8")
HTML = (WEBCLIENT_ROOT / "public" / "index.html").read_text(encoding="utf-8")


def _slice(start: str, end: str) -> str:
    begin = APP.index(start)
    return APP[begin : APP.index(end, begin)]


def _run_node(script: str):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=20)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_html_css_and_js_expose_accessible_chat_title_controls():
    # Active chat toolbar inline title form with explicit label & submit button
    assert 'id="chatTitleForm"' in HTML
    assert '<label for="chatTitleInput" class="visually-hidden">Chat title</label>' in HTML
    assert 'id="chatTitleInput"' in HTML
    assert 'type="submit" id="chatTitleSaveBtn"' in HTML
    assert 'id="chatTitleResetBtn"' in HTML

    # IME-safe Enter handling (isComposing || keyCode === 229) in both active toolbar and sidebar rename
    assert APP.count("evt.isComposing || evt.keyCode === 229") >= 2

    # Disambiguated accessible names for sidebar rename & delete actions
    assert "Rename chat: ${displayTitle}" in APP
    assert "Remove chat from history: ${displayTitle}" in APP

    # Accessibility CSS: visually-hidden utility, >= 24px target sizes, :focus-visible
    assert ".visually-hidden:where(:not(:focus-within, :active))" in CSS
    assert "min-width: 24px;" in CSS
    assert "min-height: 24px;" in CSS
    assert ".chat-title-input:focus-visible" in CSS
    assert ".session-history-item-rename:focus-visible" in CSS

    # Transcript markdown export incorporates the active chat title
    md_block = _slice("  function buildTranscriptMarkdown() {", "  async function saveChat()")
    assert "getActiveChatTitle()" in md_block


def test_guess_session_title_derives_clean_titles_from_chat_contents():
    code = _slice("  const CHAT_TITLE_MAX_LEN = 80;", "  function updateActiveChatTitleUi()")
    results = _run_node(code + """
      const out = {
        empty: guessSessionTitle([], null),
        fillerStripped: guessSessionTitle([
          { role: "user", text: "Hi, can you please help me create a FinOps maturity assessment for Acme Cloud Corp?" },
        ], { id: "finops", label: "FinOps Assessment" }),
        greetingThenReal: guessSessionTitle([
          { role: "user", text: "Hello!" },
          { role: "agent", text: "Hi! How can I help?" },
          { role: "user", text: "Please review our AWS tagging strategy and cost allocation gaps." },
        ], { id: "finops", label: "FinOps Assessment" }),
        vaguePromptUsesAgentHeading: guessSessionTitle([
          { role: "user", text: "Review this" },
          { role: "agent", text: "# GridCore Energy — C2M2 v2.1 Assessment\\n\\nHere is your maturity summary." },
        ], { id: "c2m2", label: "C2M2 Assessment" }),
        attachmentFallback: guessSessionTitle([
          { role: "user", text: "See attached", attachments: ["northstar_nist_csf_baseline.xlsx", "notes.md"] },
        ], null),
        pipelinePrefixAvoidsDuplicate: guessSessionTitle([
          { role: "user", text: "Substation OT access controls" },
        ], { id: "c2m2", label: "C2M2 Assessment" }),
        noDuplicatePrefix: guessSessionTitle([
          { role: "user", text: "C2M2 substation OT access controls" },
        ], { id: "c2m2", label: "C2M2 Assessment" }),
        longPromptWordBoundary: guessSessionTitle([
          { role: "user", text: "Design an enterprise incident management escalation workflow across Tier 1 Tier 2 and Tier 3 operations teams with automated paging" },
        ], null),
      };
      console.log(JSON.stringify(out));
    """)

    assert results["empty"] == "New chat"
    assert results["fillerStripped"] == "Create a FinOps maturity assessment for Acme Cloud Corp"
    assert results["greetingThenReal"] == "FinOps: Review our AWS tagging strategy and cost allocation gaps" or (
        "AWS tagging strategy" in results["greetingThenReal"] and not results["greetingThenReal"].lower().startswith("hello")
    )
    assert results["vaguePromptUsesAgentHeading"] == "GridCore Energy — C2M2 v2.1 Assessment"
    assert results["attachmentFallback"] == "Northstar nist csf baseline (+1)"
    assert results["pipelinePrefixAvoidsDuplicate"] == "C2M2: Substation OT access controls"
    assert results["noDuplicatePrefix"] == "C2M2 substation OT access controls"
    assert len(results["longPromptWordBoundary"]) <= 64
    assert results["longPromptWordBoundary"].endswith("…")
    assert not results["longPromptWordBoundary"].endswith(" …")


def test_manual_title_persists_across_turns_and_clearing_resets_to_auto():
    code = (
        _slice("  const CHAT_TITLE_MAX_LEN = 80;", "  // Hover-tooltip summary for a session")
        + _slice("  function copyTranscriptEntry(", "  function removeSessionHistoryEntry(")
    )
    script = """
      const SESSION_HISTORY_MAX_ENTRIES = 50;
      let stored = [];
      let lastHistorySaveOk = true;
      const loadSessionHistory = () => JSON.parse(JSON.stringify(stored));
      const saveSessionHistory = (next) => { stored = JSON.parse(JSON.stringify(next)); return stored; };
      const serializeMarkersForStorage = (m) => m || [];
      const saveDraftMarkers = () => true;
      const clearDraftMarkers = () => {};
      const persistCurrentTurnAttachmentsForSession = () => {};
      const summarizeSessionForTooltip = () => "preview";
      const renderSessionHistoryList = () => {};
      const document = { activeElement: null };
      const el = {
        chatTitleInput: { value: "", placeholder: "", classList: { toggle() {} } },
        chatTitleSaveBtn: { hidden: true },
        chatTitleResetBtn: { hidden: true },
        sessionIdLabel: { title: "" },
      };
      const state = {
        sessionId: "sess-1",
        chatTitle: "",
        chatTitleCustom: false,
        transcript: [
          { role: "user", text: "Please assess our ITSM change management maturity.", timestamp: 1000 },
        ],
        markers: [],
        pipeline: { id: "itsm_maturity", label: "ITSM Maturity" },
      };
    """ + code + """
      // 1. Initial sync auto-guesses from chat contents
      syncCurrentSessionToHistory();
      const autoTitle = stored[0].title;
      const autoCustom = stored[0].customTitle;

      // 2. Setting a manual title stores customTitle and survives subsequent turns
      setSessionHistoryTitle("sess-1", "  Q4 Change Advisory Board Review  ");
      state.transcript.push({ role: "agent", text: "# Unrelated Heading\\nDetails", timestamp: 2000 });
      syncCurrentSessionToHistory();
      const afterTurnTitle = stored[0].title;
      const afterTurnCustom = stored[0].customTitle;

      // 3. Renaming another (inactive) chat preserves its lastActiveAt order
      stored.push({
        sessionId: "sess-old",
        title: "Old guessed",
        customTitle: null,
        createdAt: 500,
        lastActiveAt: 500,
        transcript: [{ role: "user", text: "Cloud architecture diagram for payment API", timestamp: 500 }],
        markers: [],
        pipeline: null,
      });
      const renamedOld = setSessionHistoryTitle("sess-old", "Payment API HLD");
      const oldEntry = stored.find((s) => s.sessionId === "sess-old");

      // 4. Clearing manual title reverts back to auto-guessed title from contents
      const resetRes = setSessionHistoryTitle("sess-1", "   ");
      const resetEntry = stored.find((s) => s.sessionId === "sess-1");

      console.log(JSON.stringify({
        autoTitle,
        autoCustom,
        afterTurnTitle,
        afterTurnCustom,
        renamedOld,
        oldLastActiveAt: oldEntry.lastActiveAt,
        oldTitle: oldEntry.title,
        resetRes,
        resetTitle: resetEntry.title,
        resetCustom: resetEntry.customTitle,
      }));
    """
    out = _run_node(script)
    assert out["autoCustom"] is None
    assert "ITSM change management maturity" in out["autoTitle"]
    assert out["afterTurnTitle"] == "Q4 Change Advisory Board Review"
    assert out["afterTurnCustom"] == "Q4 Change Advisory Board Review"
    assert out["renamedOld"] == {"title": "Payment API HLD", "isCustom": True}
    assert out["oldTitle"] == "Payment API HLD"
    assert out["oldLastActiveAt"] == 500  # chronological order preserved
    assert out["resetRes"]["isCustom"] is False
    assert out["resetCustom"] is None
    assert "ITSM change management maturity" in out["resetTitle"]
