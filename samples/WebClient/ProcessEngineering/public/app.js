// Process Architect web client
//
// A static, backend-agnostic chat UI for the ADK and neuro-san
// ProcessEngineering samples' REST API:
//   GET    /status                 -> { status: "live" }
//   POST   /chat                   { query, session_id?, new_session?, files? } -> { status, session_id, query, response }
//   DELETE /chat/<session_id>      -> { status, session_id, cleared }
// "files" (optional): [{ name, mime_type, data_base64 }, ...] -- see
// addAttachments/attachmentsForRequest below for how the composer builds
// this. The two backends use attached files differently: the ADK sample
// passes them to Gemini as genuine multimodal content (an attached image
// is actually seen); the neuro-san port extracts them to text instead
// (its underlying framework's own multimodal plumbing is a stub in the
// installed version) -- either way, this page's own request/response
// shape is identical, so it doesn't need to know which backend it's
// talking to.
// Both backends expose an identical contract (see each project's own
// cli.py / process_agents/common/agent.py), so this single page works
// against either one -- just point "Base URL" at whichever is running.
//
// No framework, no build step, no external CDN dependency -- everything
// needed to render (including markdown-lite formatting) lives in this
// file, so the page keeps working even with no internet access beyond
// the REST calls themselves.

(() => {
  "use strict";

  const STORAGE_KEY = "processArchitect.webClient.v1";
  const SESSION_HISTORY_KEY = "processArchitect.webClient.sessionHistory.v1";
  const DRAFT_MARKERS_KEY = "processArchitect.webClient.draftMarkers.v1";
  const SESSION_HISTORY_MAX_ENTRIES = 50;
  const SESSION_PURGE_MAX_AGE_MS = 3 * 24 * 60 * 60 * 1000; // 3 days, matches the server's own default purge window
  const RETRYABLE_STATUS = new Set([429, 502, 503, 504]);
  const MAX_RETRIES = 2;
  const RETRY_BASE_DELAY_MS = 600;

  // Both backends default to HTTPS on :443 / HTTP on :8080 when run with
  // just "-d" (ADK: `agent.py -d`) or "-d --flask" (neuro-san: `cli.py -d
  // --flask`) -- distinct, non-colliding ports here so both can run (and
  // be compared) side by side locally without one needing `-p` to move
  // off the other's port. --http avoids a self-signed-cert browser
  // warning for the common "just try it locally" path; swap to https://
  // and the real port if the backend is running with a real cert.
  const PRESETS = {
    adk: { baseUrl: "http://127.0.0.1:8080", label: "ADK" },
    ns: { baseUrl: "http://127.0.0.1:8081", label: "Neuro-SAN" },
  };

  // ---------------------------------------------------------------
  // Token Usage tab -- pricing reference table, USD per 1,000,000 tokens,
  // used ONLY to estimate cost from whatever model the connected backend
  // itself reports (via GET /status for the ADK original's one static
  // model, or per-turn via usage.model for neuro-san) -- there is no
  // manual model picker; the backend's own config is the source of truth
  // for which model is actually running, so this is purely a lookup, not
  // a user-facing selection. Sourced from each provider's own public
  // pricing page (checked 2026-10; see the web client README's "Token
  // Usage tab" section for links) -- NOT fabricated. Promotional/
  // introductory rates (e.g. Gemini 3.x Flash's discounted rate through
  // end of 2026) are the CURRENT real price, not a forecast of what a
  // turn will cost after a price change takes effect -- revisit this
  // table if prices move. `aliases` are other raw model-name strings a
  // backend might report (e.g. ADK's MODEL property can include a
  // "provider/" prefix) that should resolve to the same entry.
  // ---------------------------------------------------------------
  const MODEL_PRICING = [
    { id: "gemini-3.8-flash", input: 0.75, output: 3.75,
      aliases: ["gemini-3.7-flash", "gemini-3.6-flash"] },
    { id: "gemini-3-flash", input: 0.75, output: 3.75 }, // est., same tier as 3.6-3.8
    { id: "gemini-2.5-flash", input: 0.30, output: 2.50 },
    { id: "gemini-2.5-pro", input: 1.25, output: 10.00 }, // <=200k ctx
    { id: "claude-sonnet-5", input: 2.00, output: 10.00,
      aliases: ["anthropic/claude-sonnet-5"] },
    { id: "claude-opus-4-8", input: 5.00, output: 25.00 },
    { id: "claude-haiku-4-5", input: 1.00, output: 5.00 },
    { id: "gpt-4o", input: 2.50, output: 10.00,
      aliases: ["openai/gpt-4o"] },
    { id: "bedrock-claude-sonnet-4-5", input: 3.00, output: 15.00,
      aliases: ["bedrock/us.anthropic.claude-sonnet-4-5-20250929-v1:0"] },
  ];

  function findPricingByModelName(modelName) {
    if (!modelName) return null;
    const lower = modelName.toLowerCase();

    // Exact match first (id or alias).
    const exact = MODEL_PRICING.find((p) => p.id.toLowerCase() === lower
      || (p.aliases || []).some((a) => a.toLowerCase() === lower));
    if (exact) return exact;

    // Fall back to a prefix match either direction -- a real deployment
    // can report a more specific/versioned model string than this table
    // tracks (e.g. "gemini-3.8-flash-002" or "...-preview-09-2026") and
    // would otherwise silently show no cost estimate at all despite a
    // close match clearly existing. Longest matching prefix wins, so a
    // more specific table entry (if one's ever added) beats a shorter,
    // more generic one.
    let best = null;
    let bestLen = 0;
    MODEL_PRICING.forEach((p) => {
      [p.id, ...(p.aliases || [])].forEach((key) => {
        const keyLower = key.toLowerCase();
        if ((lower.startsWith(keyLower) || keyLower.startsWith(lower)) && keyLower.length > bestLen) {
          best = p;
          bestLen = keyLower.length;
        }
      });
    });
    return best;
  }

  function currentPricingRates() {
    const entry = findPricingByModelName(state.usage.autoDetectedModel);
    return entry ? { input: entry.input, output: entry.output } : null;
  }

  // Fixed thresholds (total tokens for ONE turn), not relative to the
  // session's own observed range -- a "red" turn should mean roughly the
  // same thing from one conversation to the next, not be graded on a
  // curve against whatever else happened to run in this session. Tune
  // here if these don't match your own usage patterns.
  const USAGE_THRESHOLDS = { green: 2000, amber: 8000 };

  function usageLevel(totalTokens) {
    if (totalTokens <= USAGE_THRESHOLDS.green) return "green";
    if (totalTokens <= USAGE_THRESHOLDS.amber) return "amber";
    return "red";
  }

  // ---------------------------------------------------------------
  // Element lookups
  // ---------------------------------------------------------------
  const el = {
    app: document.getElementById("app"),
    sidebar: document.getElementById("sidebar"),
    sidebarScrim: document.getElementById("sidebarScrim"),
    sidebarOpenBtn: document.getElementById("sidebarOpenBtn"),
    sidebarCloseBtn: document.getElementById("sidebarCloseBtn"),

    // Scoped to the sidebar -- the Base URL preset buttons are the only
    // ".preset-btn" elements left (the Artefact Browser tab uses a plain
    // <select>, not this class).
    presetBtns: Array.from(document.querySelectorAll("#sidebar .preset-btn")),
    baseUrlInput: document.getElementById("baseUrlInput"),
    apiKeyInput: document.getElementById("apiKeyInput"),
    toggleKeyVisibility: document.getElementById("toggleKeyVisibility"),
    connectBtn: document.getElementById("connectBtn"),
    connectionStatus: document.getElementById("connectionStatus"),
    topbarStatus: document.getElementById("topbarStatus"),
    pipelineBar: document.getElementById("pipelineBar"),
    textSmallerBtn: document.getElementById("textSmallerBtn"),
    textSizeValue: document.getElementById("textSizeValue"),
    textResetBtn: document.getElementById("textResetBtn"),
    textLargerBtn: document.getElementById("textLargerBtn"),
    pipelineLabel: document.getElementById("pipelineLabel"),
    pipelineLabelText: document.getElementById("pipelineLabelText"),
    pipelineBarState: document.getElementById("pipelineBarState"),
    chatTitleForm: document.getElementById("chatTitleForm"),
    chatTitleInput: document.getElementById("chatTitleInput"),
    chatTitleSaveBtn: document.getElementById("chatTitleSaveBtn"),
    chatTitleResetBtn: document.getElementById("chatTitleResetBtn"),

    sessionIdLabel: document.getElementById("sessionIdLabel"),
    newChatBtn: document.getElementById("newChatBtn"),
    sectionToggles: document.querySelectorAll(".section-toggle"),
    deleteSessionBtn: document.getElementById("deleteSessionBtn"),
    sessionHistoryList: document.getElementById("sessionHistoryList"),
    sessionHistoryEmpty: document.getElementById("sessionHistoryEmpty"),
    purgeOldSessionsBtn: document.getElementById("purgeOldSessionsBtn"),

    themeSelect: document.getElementById("themeSelect"),

    muteToggleBtn: document.getElementById("muteToggleBtn"),
    muteToggleIcon: document.getElementById("muteToggleIcon"),
    muteToggleLabel: document.getElementById("muteToggleLabel"),
    volumeSlider: document.getElementById("volumeSlider"),
    faviconLink: document.getElementById("faviconLink"),

    chatScroll: document.getElementById("chatScroll"),
    chatContainer: document.getElementById("chatContainer"),
    emptyState: document.getElementById("emptyState"),
    jumpToLatestBtn: document.getElementById("jumpToLatestBtn"),

    composerForm: document.getElementById("composerForm"),
    messageQueue: document.getElementById("messageQueue"),
    messageQueueTitle: document.getElementById("messageQueueTitle"),
    messageQueueStatus: document.getElementById("messageQueueStatus"),
    messageQueueList: document.getElementById("messageQueueList"),
    composerHint: document.getElementById("composerHint"),
    messageInput: document.getElementById("messageInput"),
    sendBtn: document.getElementById("sendBtn"),
    stopBtn: document.getElementById("stopBtn"),
    toolbarBtns: Array.from(document.querySelectorAll(".toolbar-btn[data-command]")),
    saveChatBtn: document.getElementById("saveChatBtn"),
    addMarkerBtn: document.getElementById("addMarkerBtn"),
    markersPanelBtn: document.getElementById("markersPanelBtn"),
    markersCountBadge: document.getElementById("markersCountBadge"),
    markersPanel: document.getElementById("markersPanel"),
    markersPanelCount: document.getElementById("markersPanelCount"),
    markersPanelAddBtn: document.getElementById("markersPanelAddBtn"),
    markersPanelCloseBtn: document.getElementById("markersPanelCloseBtn"),
    markersSearchInput: document.getElementById("markersSearchInput"),
    markersKindFilters: document.getElementById("markersKindFilters"),
    markersEmpty: document.getElementById("markersEmpty"),
    markersList: document.getElementById("markersList"),
    markerNoteDialog: document.getElementById("markerNoteDialog"),
    markerNoteForm: document.getElementById("markerNoteForm"),
    markerDialogTitle: document.getElementById("markerDialogTitle"),
    markerDialogCloseBtn: document.getElementById("markerDialogCloseBtn"),
    markerDialogContext: document.getElementById("markerDialogContext"),
    markerTitleInput: document.getElementById("markerTitleInput"),
    markerKindSelect: document.getElementById("markerKindSelect"),
    markerDateTimeInput: document.getElementById("markerDateTimeInput"),
    markerNoteInput: document.getElementById("markerNoteInput"),
    markerDialogCancelBtn: document.getElementById("markerDialogCancelBtn"),
    markerDialogSaveBtn: document.getElementById("markerDialogSaveBtn"),
    attachFileBtn: document.getElementById("attachFileBtn"),
    attachFileInput: document.getElementById("attachFileInput"),
    composerQuote: document.getElementById("composerQuote"),
    composerQuoteLabel: document.getElementById("composerQuoteLabel"),
    composerQuotePreview: document.getElementById("composerQuotePreview"),
    composerQuoteRemoveBtn: document.getElementById("composerQuoteRemoveBtn"),
    composerAttachments: document.getElementById("composerAttachments"),
    micBtn: document.getElementById("micBtn"),
    chatAutoArrangeBtn: document.getElementById("chatAutoArrangeBtn"),

    tabBtns: Array.from(document.querySelectorAll(".tab-btn")),
    tabVisibilityMenu: document.getElementById("tabVisibilityMenu"),
    tabVisibilityBtn: document.getElementById("tabVisibilityBtn"),
    tabVisibilityLabel: document.getElementById("tabVisibilityLabel"),
    tabVisibilityDropdown: document.getElementById("tabVisibilityDropdown"),
    tabShowAllBtn: document.getElementById("tabShowAllBtn"),
    tabChatOnlyBtn: document.getElementById("tabChatOnlyBtn"),
    chatTabPanel: document.getElementById("chatTabPanel"),
    networkTabPanel: document.getElementById("networkTabPanel"),
    networkTabBadge: document.getElementById("networkTabBadge"),
    networkCount: document.getElementById("networkCount"),
    networkAutoArrangeBtn: document.getElementById("networkAutoArrangeBtn"),
    networkExportBtn: document.getElementById("networkExportBtn"),
    networkCanvasWrap: document.getElementById("networkCanvasWrap"),
    networkEmpty: document.getElementById("networkEmpty"),
    networkSvg: document.getElementById("networkSvg"),
    netHoverTooltip: document.getElementById("netHoverTooltip"),
    networkZoomInBtn: document.getElementById("networkZoomInBtn"),
    networkZoomOutBtn: document.getElementById("networkZoomOutBtn"),
    networkAutoArrangeZoomBtn: document.getElementById("networkAutoArrangeZoomBtn"),
    networkResetViewBtn: document.getElementById("networkResetViewBtn"),

    nodeDetail: document.getElementById("nodeDetail"),
    nodeDetailTitle: document.getElementById("nodeDetailTitle"),
    nodeDetailPath: document.getElementById("nodeDetailPath"),
    nodeDetailContext: document.getElementById("nodeDetailContext"),
    nodeDetailStats: document.getElementById("nodeDetailStats"),
    nodeDetailList: document.getElementById("nodeDetailList"),
    nodeDetailCloseBtn: document.getElementById("nodeDetailCloseBtn"),

    artifactsTabPanel: document.getElementById("artifactsTabPanel"),
    artifactSelect: document.getElementById("artifactSelect"),
    artifactRefreshBtn: document.getElementById("artifactRefreshBtn"),
    artifactAutoArrangeBtn: document.getElementById("artifactAutoArrangeBtn"),
    artifactDownloadJsonBtn: document.getElementById("artifactDownloadJsonBtn"),
    artifactsStatus: document.getElementById("artifactsStatus"),
    artifactsEmpty: document.getElementById("artifactsEmpty"),
    assessmentOverview: document.getElementById("assessmentOverview"),
    artifactTree: document.getElementById("artifactTree"),
    artifactDetail: document.getElementById("artifactDetail"),
    artifactDetailTitle: document.getElementById("artifactDetailTitle"),
    artifactDetailPath: document.getElementById("artifactDetailPath"),
    artifactDetailContext: document.getElementById("artifactDetailContext"),
    artifactDetailList: document.getElementById("artifactDetailList"),
    artifactDetailCloseBtn: document.getElementById("artifactDetailCloseBtn"),
    documentsBtn: document.getElementById("documentsBtn"),
    documentsPopover: document.getElementById("documentsPopover"),
    documentsPopoverCloseBtn: document.getElementById("documentsPopoverCloseBtn"),
    documentsPopoverList: document.getElementById("documentsPopoverList"),

    cloudarchTabPanel: document.getElementById("cloudarchTabPanel"),
    diagramSelect: document.getElementById("diagramSelect"),
    cloudarchRefreshBtn: document.getElementById("cloudarchRefreshBtn"),
    cloudarchAutoArrangeBtn: document.getElementById("cloudarchAutoArrangeBtn"),
    cloudarchExportBtn: document.getElementById("cloudarchExportBtn"),
    cloudarchDownloadXmlBtn: document.getElementById("cloudarchDownloadXmlBtn"),
    cloudarchDownloadIacBtn: document.getElementById("cloudarchDownloadIacBtn"),
    cloudarchDisclaimer: document.getElementById("cloudarchDisclaimer"),
    cloudarchStatus: document.getElementById("cloudarchStatus"),
    cloudarchCanvasWrap: document.getElementById("cloudarchCanvasWrap"),
    cloudarchEmpty: document.getElementById("cloudarchEmpty"),
    cloudarchEmptyTitle: document.getElementById("cloudarchEmptyTitle"),
    cloudarchEmptyText: document.getElementById("cloudarchEmptyText"),
    cloudarchSvg: document.getElementById("cloudarchSvg"),
    cloudarchImg: document.getElementById("cloudarchImg"),
    cloudarchZoomControls: document.getElementById("cloudarchZoomControls"),
    cloudarchZoomInBtn: document.getElementById("cloudarchZoomInBtn"),
    cloudarchZoomOutBtn: document.getElementById("cloudarchZoomOutBtn"),
    cloudarchAutoArrangeZoomBtn: document.getElementById("cloudarchAutoArrangeZoomBtn"),
    cloudarchResetViewBtn: document.getElementById("cloudarchResetViewBtn"),

    usageTabPanel: document.getElementById("usageTabPanel"),
    usageModelValue: document.getElementById("usageModelValue"),
    usageAutoArrangeBtn: document.getElementById("usageAutoArrangeBtn"),
    usageResetBtn: document.getElementById("usageResetBtn"),
    usageStatTurns: document.getElementById("usageStatTurns"),
    usageStatTotalTokens: document.getElementById("usageStatTotalTokens"),
    usageStatLastTokens: document.getElementById("usageStatLastTokens"),
    usageStatCost: document.getElementById("usageStatCost"),
    usageCanvasWrap: document.getElementById("usageCanvasWrap"),
    usageEmpty: document.getElementById("usageEmpty"),
    usageSvg: document.getElementById("usageSvg"),
    usageZoomInBtn: document.getElementById("usageZoomInBtn"),
    usageZoomOutBtn: document.getElementById("usageZoomOutBtn"),
    usageAutoArrangeZoomBtn: document.getElementById("usageAutoArrangeZoomBtn"),
    usageResetViewBtn: document.getElementById("usageResetViewBtn"),
    usageDetail: document.getElementById("usageDetail"),
    usageDetailTitle: document.getElementById("usageDetailTitle"),
    usageDetailPath: document.getElementById("usageDetailPath"),
    usageDetailContext: document.getElementById("usageDetailContext"),
    usageDetailList: document.getElementById("usageDetailList"),
    usageDetailCloseBtn: document.getElementById("usageDetailCloseBtn"),

    logsTabPanel: document.getElementById("logsTabPanel"),
    logsTabBadge: document.getElementById("logsTabBadge"),
    logsLevelSelect: document.getElementById("logsLevelSelect"),
    logsSearchInput: document.getElementById("logsSearchInput"),
    logsClearSearchBtn: document.getElementById("logsClearSearchBtn"),
    logsAutoRefresh: document.getElementById("logsAutoRefresh"),
    logsRefreshBtn: document.getElementById("logsRefreshBtn"),
    logsCopyBtn: document.getElementById("logsCopyBtn"),
    logsClearViewBtn: document.getElementById("logsClearViewBtn"),
    logsStatusBar: document.getElementById("logsStatusBar"),
    logsSessionInfo: document.getElementById("logsSessionInfo"),
    logsCountInfo: document.getElementById("logsCountInfo"),
    logsContainerWrap: document.getElementById("logsContainerWrap"),
    logsEmpty: document.getElementById("logsEmpty"),
    logsEmptyTitle: document.getElementById("logsEmptyTitle"),
    logsEmptyText: document.getElementById("logsEmptyText"),
    logsList: document.getElementById("logsList"),

    startupLoading: document.getElementById("startupLoading"),
    loginScreen: document.getElementById("loginScreen"),
    loginBtnGoogle: document.getElementById("loginBtnGoogle"),
    loginBtnGitHub: document.getElementById("loginBtnGitHub"),
    loginBtnMicrosoft: document.getElementById("loginBtnMicrosoft"),
    loginBtnOutlook: document.getElementById("loginBtnOutlook"),
    loginErrorMsg: document.getElementById("loginErrorMsg"),
    loginTermsLink: document.getElementById("loginTermsLink"),
    loginPrivacyLink: document.getElementById("loginPrivacyLink"),
    loginCookiePrefBtn: document.getElementById("loginCookiePrefBtn"),
    loginNoticeAtCollBtn: document.getElementById("loginNoticeAtCollBtn"),

    ssoUserProfile: document.getElementById("ssoUserProfile"),
    ssoProfilePill: document.getElementById("ssoProfilePill"),
    ssoUserAvatar: document.getElementById("ssoUserAvatar"),
    ssoUserName: document.getElementById("ssoUserName"),
    ssoProviderBadge: document.getElementById("ssoProviderBadge"),
    ssoUserDropdown: document.getElementById("ssoUserDropdown"),
    ssoDropdownName: document.getElementById("ssoDropdownName"),
    ssoDropdownEmail: document.getElementById("ssoDropdownEmail"),

    visualLightboxDialog: document.getElementById("visualLightboxDialog"),
    visualLightboxTitle: document.getElementById("visualLightboxTitle"),
    visualLightboxBody: document.getElementById("visualLightboxBody"),
    visualLightboxExportBtn: document.getElementById("visualLightboxExportBtn"),
    ssoDropdownProvider: document.getElementById("ssoDropdownProvider"),
    ssoExportDataBtn: document.getElementById("ssoExportDataBtn"),
    ssoCookiePrefBtn: document.getElementById("ssoCookiePrefBtn"),
    ssoPrivacyBtn: document.getElementById("ssoPrivacyBtn"),
    ssoDeleteDataBtn: document.getElementById("ssoDeleteDataBtn"),
    ssoSignOutBtn: document.getElementById("ssoSignOutBtn"),

    cookieConsentBanner: document.getElementById("cookieConsentBanner"),
    cookieAcceptAllBtn: document.getElementById("cookieAcceptAllBtn"),
    cookieRejectOptionalBtn: document.getElementById("cookieRejectOptionalBtn"),
    cookieManageBtn: document.getElementById("cookieManageBtn"),

    complianceModal: document.getElementById("complianceModal"),
    complianceModalTitle: document.getElementById("complianceModalTitle"),
    complianceModalBody: document.getElementById("complianceModalBody"),
    complianceModalCloseBtn: document.getElementById("complianceModalCloseBtn"),
    complianceModalDismissBtn: document.getElementById("complianceModalDismissBtn"),

    toast: null,
  };

  // ---------------------------------------------------------------
  // Persisted state
  // ---------------------------------------------------------------
  function loadState() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return {};
      return JSON.parse(raw) || {};
    } catch {
      return {};
    }
  }

  function saveState(patch) {
    const next = { ...loadState(), ...patch };
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    } catch {
      /* localStorage unavailable (private browsing, quota, ...) -- state
         just won't survive a reload; everything else still works. */
    }
    return next;
  }

  let state = {
    baseUrl: "",
    apiKey: "",
    preset: "adk",
    sessionId: null,
    theme: "system",
    voiceMuted: false,
    voiceVolume: 100,
    ssoToken: localStorage.getItem("pa_sso_token") || null,
    ssoEnabled: null,
    authUser: null,
    tabVisibility: null,
    activeTab: "chat",
    ...loadState(),
    isSending: false,
  };
  if (!["system", "light", "dark"].includes(state.theme)) state.theme = "system";

  // Finalized (non-streaming-partial) turns, for "Save chat" -- runtime
  // only, like the visible transcript itself (neither survives a reload,
  // see loadState/saveState above -- only connection settings do).
  state.transcript = [];

  // Optional user-entered title for the active chat; when empty/not custom,
  // the history title is automatically guessed from the chat contents.
  state.chatTitle = "";
  state.chatTitleCustom = false;

  // User-defined timeline bookmarks & annotations for the current chat.
  // Persisted per session inside SESSION_HISTORY_KEY alongside transcript.
  state.markers = [];
  state.markerFilter = { query: "", kind: "all", activeId: null };

  // Sent-message history for the composer's Up/Down recall (see
  // recallHistory below) -- bash-style, oldest first, newest last. Runtime
  // only, like the transcript above, and deliberately NOT cleared by "+
  // New chat" (unlike transcript/network/usage) -- what you typed is still
  // useful to recall even after starting a fresh chat to try it again.
  state.commandHistory = [];

  // Follow-up messages queued by the user while a turn is already in flight.
  // Each entry is { id, text, files } (files already shaped for POST /chat).
  // Runtime only -- cleared on reload or session switch.
  state.messageQueue = [];
  state.editingQueueId = null;
  state.editingQueueDraft = null;
  state.sendQueuedNowId = null;
  // True when a reply finished normally but an open edit held the queue back.
  state.resumeQueueAfterEdit = false;
  // Optional quoted agent response attached to the next outgoing composer turn.
  // { text: string, isExcerpt: boolean } | null -- runtime only.
  state.pendingQuote = null;
  // In-memory attachment payloads keyed by state.transcript index for the
  // active chat, plus a per-session cache and IndexedDB backing store so
  // clicking Retry on a past user prompt re-sends its original documents
  // across chat switches and full page reloads (without blowing through
  // localStorage's small ~5 MB quota).
  const turnFilesByTranscriptIndex = new Map();
  const sessionAttachmentCache = new Map(); // sessionId -> Map<transcriptIndex, files>
  const ATTACHMENT_DB_NAME = "pa_turn_attachments_v1";
  const ATTACHMENT_STORE_NAME = "turn_attachments";
  let attachmentDbPromise = null;

  function openAttachmentDb() {
    if (attachmentDbPromise) return attachmentDbPromise;
    if (typeof indexedDB === "undefined" || !indexedDB || typeof indexedDB.open !== "function") {
      return Promise.resolve(null);
    }
    attachmentDbPromise = new Promise((resolve) => {
      try {
        const req = indexedDB.open(ATTACHMENT_DB_NAME, 1);
        req.onupgradeneeded = () => {
          const db = req.result;
          if (!db.objectStoreNames.contains(ATTACHMENT_STORE_NAME)) {
            const store = db.createObjectStore(ATTACHMENT_STORE_NAME, { keyPath: "key" });
            store.createIndex("by_session", "sessionId", { unique: false });
          }
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => resolve(null);
      } catch {
        resolve(null);
      }
    });
    return attachmentDbPromise;
  }

  function cloneFilesList(files) {
    if (!Array.isArray(files)) return [];
    return files
      .filter((f) => f && typeof f.name === "string" && typeof f.data_base64 === "string")
      .map((f) => ({
        name: f.name,
        mime_type: f.mime_type || "application/octet-stream",
        data_base64: f.data_base64,
      }));
  }

  function writeTurnAttachmentsToDb(sessionId, transcriptIndex, files) {
    if (!sessionId || typeof transcriptIndex !== "number" || !files.length) return Promise.resolve();
    return openAttachmentDb().then((db) => {
      if (!db) return;
      return new Promise((resolve) => {
        try {
          const tx = db.transaction(ATTACHMENT_STORE_NAME, "readwrite");
          tx.objectStore(ATTACHMENT_STORE_NAME).put({
            key: `${sessionId}:${transcriptIndex}`,
            sessionId,
            transcriptIndex,
            files,
            savedAt: Date.now(),
          });
          tx.oncomplete = () => resolve();
          tx.onerror = () => resolve();
          tx.onabort = () => resolve();
        } catch {
          resolve();
        }
      });
    });
  }

  function rememberTurnAttachments(transcriptIndex, files, sessionId = state.sessionId) {
    if (typeof transcriptIndex !== "number") return;
    const copied = cloneFilesList(files);
    if (copied.length === 0) return;
    turnFilesByTranscriptIndex.set(transcriptIndex, copied);
    if (sessionId) {
      let byIdx = sessionAttachmentCache.get(sessionId);
      if (!byIdx) {
        byIdx = new Map();
        sessionAttachmentCache.set(sessionId, byIdx);
      }
      byIdx.set(transcriptIndex, copied);
      writeTurnAttachmentsToDb(sessionId, transcriptIndex, copied);
    }
  }

  function persistCurrentTurnAttachmentsForSession(sessionId) {
    if (!sessionId || turnFilesByTranscriptIndex.size === 0) return;
    let byIdx = sessionAttachmentCache.get(sessionId);
    if (!byIdx) {
      byIdx = new Map();
      sessionAttachmentCache.set(sessionId, byIdx);
    }
    turnFilesByTranscriptIndex.forEach((files, idx) => {
      if (!byIdx.has(idx)) {
        byIdx.set(idx, files);
        writeTurnAttachmentsToDb(sessionId, idx, files);
      }
    });
  }

  async function getTurnAttachments(sessionId, transcriptIndex) {
    if (typeof transcriptIndex !== "number") return [];
    if (turnFilesByTranscriptIndex.has(transcriptIndex)) {
      return cloneFilesList(turnFilesByTranscriptIndex.get(transcriptIndex));
    }
    if (sessionId) {
      const byIdx = sessionAttachmentCache.get(sessionId);
      if (byIdx && byIdx.has(transcriptIndex)) {
        const cached = cloneFilesList(byIdx.get(transcriptIndex));
        turnFilesByTranscriptIndex.set(transcriptIndex, cached);
        return cloneFilesList(cached);
      }
      const db = await openAttachmentDb();
      if (db) {
        const record = await new Promise((resolve) => {
          try {
            const tx = db.transaction(ATTACHMENT_STORE_NAME, "readonly");
            const req = tx.objectStore(ATTACHMENT_STORE_NAME).get(`${sessionId}:${transcriptIndex}`);
            req.onsuccess = () => resolve(req.result || null);
            req.onerror = () => resolve(null);
          } catch {
            resolve(null);
          }
        });
        if (record && Array.isArray(record.files) && record.files.length > 0) {
          const restored = cloneFilesList(record.files);
          if (restored.length > 0) {
            if (!sessionAttachmentCache.has(sessionId)) {
              sessionAttachmentCache.set(sessionId, new Map());
            }
            sessionAttachmentCache.get(sessionId).set(transcriptIndex, restored);
            if (state.sessionId === sessionId) {
              turnFilesByTranscriptIndex.set(transcriptIndex, restored);
            }
            return cloneFilesList(restored);
          }
        }
      }
    }
    return [];
  }

  function deleteSessionAttachments(sessionId) {
    if (!sessionId) return Promise.resolve();
    sessionAttachmentCache.delete(sessionId);
    return openAttachmentDb().then((db) => {
      if (!db) return;
      return new Promise((resolve) => {
        try {
          const tx = db.transaction(ATTACHMENT_STORE_NAME, "readwrite");
          const store = tx.objectStore(ATTACHMENT_STORE_NAME);
          const idx = store.index("by_session");
          const keyReq = idx.getAllKeys(sessionId);
          keyReq.onsuccess = () => {
            (keyReq.result || []).forEach((k) => store.delete(k));
          };
          tx.oncomplete = () => resolve();
          tx.onerror = () => resolve();
          tx.onabort = () => resolve();
        } catch {
          resolve();
        }
      });
    });
  }

  // The pipeline this chat last worked with, as {id, label}, or null when
  // none is known. Only ever set from the backend's own "pipeline" stream
  // events (its real routing), never guessed from message text. Saved with
  // the chat in SESSION_HISTORY_KEY, so reopening a chat brings it back.
  state.pipeline = null;

  // The Agent Network tab's data -- built ENTIRELY from "progress" SSE
  // events (see streamChat/sendMessage), since those are the only events
  // that carry an "origin". Runtime only, same as the transcript above.
  //   nodes: id -> { id, label, depth, count, invocations: [...] }
  //   edges: "from|to|type" -> { from, to, type, count }
  // A node's own id is its FULL dotted path up to and including itself
  // (e.g. "cloudarch.CloudArch_Pipeline"), not just its last segment --
  // two different branches can otherwise have same-named leaves.
  state.network = {
    nodes: new Map(),
    edges: new Map(),
    lastLeaf: null,
    activeLeaf: null,
    selectedNode: null,
    turnIndex: 0,
    currentQuery: "",
    view: { x: 0, y: 0, scale: 1 },
    autoFit: true,
  };

  // The Process/Design tab's data -- a hierarchical view of whichever
  // artifact (output/process_data.json or output/design_data.json) the
  // connected backend's GET /artifacts/<name> currently serves. Runtime
  // only, same as network/transcript above -- re-fetched fresh each time
  // the tab is opened or the artifact changes, not persisted across reloads.
  //   expandedPaths: Set of JSON-path strings ("$", "$.steps[2]", ...)
  //     currently expanded in the tree, so re-rendering after a toggle (or
  //     after a fresh load) preserves what the user had open.
  state.dataExplorer = {
    artifact: "process",
    raw: null,
    expandedPaths: new Set(["$"]),
    selectedPath: null,
    loading: false,
    error: null,
  };

  // The Diagrams tab's data -- whichever of the eight artifacts named in
  // DIAGRAM_META (see that section further down) is currently selected in
  // #diagramSelect. `kind` drives which of `raw` (the mxGraph XML text,
  // for "cloudarch" only -- re-parsed fresh on every render, same as
  // before) / `vertices`+`edges` (the three *_vsdx names, already
  // server-parsed) / `tasks` (the two *_project_plan names, also
  // server-parsed) / `imageUrl` (the two *_pert_cpm names -- a real
  // server-rendered PNG, fetched as a blob and held as an object URL, see
  // loadDiagram) actually holds data; the other fields stay null. Runtime
  // only, same as dataExplorer above -- switching the dropdown always
  // re-fetches rather than caching per name, matching #artifactSelect's
  // own change handler.
  state.diagram = {
    name: "cloudarch",
    kind: "xml",
    raw: null,
    vertices: null,
    edges: null,
    tasks: null,
    imageUrl: null,
    loading: false,
    error: null,
    view: { x: 0, y: 0, scale: 1 },
    autoFit: true,
    // The full diagram's own native pixel size (independent of the
    // current on-screen zoom/pan) -- set by renderGraphDiagram/
    // renderGanttChart, used by exportDiagramPng. Unused for kind "png"
    // (the browser's own <img> sizing handles that diagram's layout).
    contentWidth: null,
    contentHeight: null,
  };

  // The Token Usage tab's data -- one entry per completed turn that
  // reported a "usage" field (see recordUsageTurn, called from
  // sendMessage's "done" handling). Runtime only, like transcript/network
  // above -- cleared by "+ New chat", not persisted across reloads.
  // autoDetectedModel is whatever model name the connected backend itself
  // last reported (via GET /status or a turn's own usage.model) -- there
  // is no manual override; the backend's own config is the source of
  // truth for which model actually ran.
  state.usage = {
    turns: [],
    selectedTurnIndex: null,
    autoDetectedModel: null,
    view: { x: 0, y: 0, scale: 1 },
    autoFit: true,
  };

  // The Server Logs tab's data -- scoped strictly to state.sessionId,
  // showing server-side logs with credentials redacted.
  state.logs = {
    entries: [],
    loading: false,
    autoRefreshTimer: null,
  };

  // ---------------------------------------------------------------
  // Theme
  // ---------------------------------------------------------------
  function applyTheme() {
    const root = document.documentElement;
    if (state.theme === "dark" || state.theme === "light") {
      root.setAttribute("data-theme", state.theme);
    } else {
      root.removeAttribute("data-theme");
    }
    if (el.themeSelect) {
      el.themeSelect.value = state.theme;
    }
  }

  if (el.themeSelect) {
    el.themeSelect.addEventListener("change", () => {
      state.theme = ["system", "light", "dark"].includes(el.themeSelect.value)
        ? el.themeSelect.value
        : "system";
      saveState({ theme: state.theme });
      applyTheme();
    });
  }

  // ---------------------------------------------------------------
  // Voice output (speak a reply on request) -- window.speechSynthesis,
  // built into every modern browser, so (like everything else in this
  // file) this needs no server round trip and no external dependency.
  // ---------------------------------------------------------------
  const SPEECH_SUPPORTED = "speechSynthesis" in window;

  function applyVoiceSettings() {
    if (!SPEECH_SUPPORTED) {
      el.muteToggleBtn.disabled = true;
      el.muteToggleBtn.title = "Voice output isn't supported in this browser.";
      el.muteToggleLabel.textContent = "Voice: unavailable";
      el.volumeSlider.disabled = true;
      return;
    }
    const muted = !!state.voiceMuted;
    el.muteToggleIcon.textContent = muted ? "\u{1F507}" : "\u{1F50A}";
    el.muteToggleLabel.textContent = muted ? "Voice: Off" : "Voice: On";
    el.volumeSlider.value = state.voiceVolume != null ? state.voiceVolume : 100;
    el.volumeSlider.disabled = muted;
    if (muted) stopSpeaking();
  }

  el.muteToggleBtn.addEventListener("click", () => {
    state.voiceMuted = !state.voiceMuted;
    saveState({ voiceMuted: state.voiceMuted });
    applyVoiceSettings();
  });

  el.volumeSlider.addEventListener("input", () => {
    state.voiceVolume = Number(el.volumeSlider.value);
    saveState({ voiceVolume: state.voiceVolume });
  });

  // Renders `html` into a detached element and reads back .textContent --
  // a cheap, robust way to get the plain-text reading of a string that's
  // actually (or might contain) HTML, without a second hand-written
  // "strip tags" regex. Used below both for speech (via renderMarkdownLite
  // first) and for the Diagrams tab's cloudarch edge labels (which are
  // already plain HTML straight out of the diagram XML, no markdown step
  // needed).
  function htmlToText(html) {
    if (!html) return "";
    try {
      const doc = new DOMParser().parseFromString(html, "text/html");
      return doc.body.textContent || "";
    } catch {
      const scratch = document.createElement("div");
      scratch.textContent = html;
      return scratch.textContent || "";
    }
  }

  // Renders `markdownText` through the same markdown-lite pipeline used
  // for display, then strips it to plain text via htmlToText -- cheaper
  // and far more robust than a second, hand-written "strip markdown
  // syntax" regex, and guarantees speech and on-screen text never drift
  // out of sync (tables/lists/headings all collapse to sensible plain
  // text for free).
  function plainTextForSpeech(markdownText) {
    return htmlToText(renderMarkdownLite(markdownText || ""));
  }

  // The message-action button (if any) currently showing the stop icon --
  // only one utterance ever plays at a time, so at most one button is
  // ever in this state. See speakText/stopSpeaking below.
  let activeSpeakBtn = null;

  // Icons for the per-message action buttons, in the same line style as the
  // composer toolbar's. Constant markup, so safe to assign via innerHTML.
  const MESSAGE_ACTION_ICONS = {
    copy: '<rect x="7" y="7" width="10" height="10" rx="2"></rect><path d="M4 13V5a2 2 0 0 1 2-2h7"></path>',
    quote: '<path d="M4.5 9.5h4v4.5h-4z"></path><path d="M4.5 9.5c0-2.5 1.3-4.2 3.5-5"></path><path d="M11.5 9.5h4v4.5h-4z"></path><path d="M11.5 9.5c0-2.5 1.3-4.2 3.5-5"></path>',
    retry: '<path d="M16.5 10a6.5 6.5 0 1 1-1.9-4.6"></path><polyline points="16.5 3.5 16.5 7 13 7"></polyline>',
    speak: '<path d="M3 8v4h3l4 3.5v-11L6 8z"></path><path d="M13 7.5a3.5 3.5 0 0 1 0 5"></path><path d="M15.3 5a7 7 0 0 1 0 10"></path>',
    stop: '<rect x="5" y="5" width="10" height="10" rx="1.5" fill="currentColor"></rect>',
    mark: '<path d="M5 3.5h10a1 1 0 0 1 1 1v12.5l-6-3.5-6 3.5V4.5a1 1 0 0 1 1-1z"></path>',
  };

  // `label` is both the floating text shown on hover/focus (style.css,
  // .copy-btn::after) and the name screen readers announce.
  function setMessageActionIcon(btn, icon, label) {
    btn.innerHTML = '<svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" ' +
      `stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${MESSAGE_ACTION_ICONS[icon]}</svg>`;
    btn.dataset.tooltip = label;
    btn.setAttribute("aria-label", label);
  }

  function setSpeakButtonIdle(btn) {
    setMessageActionIcon(btn, "speak", "Speak");
    btn.classList.remove("speaking");
  }

  // Stops whatever is currently speaking (if anything) and reverts
  // whichever button was showing the stop icon back to Speak. Safe to call
  // unconditionally, speaking or not -- every other place speech can
  // stop (muting, sending a new message, clicking the active stop
  // button itself) goes through this one function, so the button label
  // can never drift out of sync with whether anything is actually
  // playing.
  function stopSpeaking() {
    if (!SPEECH_SUPPORTED) return;
    window.speechSynthesis.cancel();
    if (activeSpeakBtn) {
      setSpeakButtonIdle(activeSpeakBtn);
      activeSpeakBtn = null;
    }
  }

  // Speaks `text` on request (a message's own "Speak" button, which
  // becomes a stop button -- `btn` -- for as long as this utterance
  // is playing) -- never automatic/on-done, per the feature request.
  // Only one reply speaks at a time: a fresh click (on this message or
  // another) cancels whatever was already playing rather than queuing
  // or overlapping. Clicking the SAME button again while it's the one
  // currently playing cancels it instead of restarting it.
  function speakText(text, btn) {
    if (!SPEECH_SUPPORTED) {
      toast("Text-to-speech isn't supported in this browser.");
      return;
    }
    if (state.voiceMuted) {
      toast("Voice output is muted — unmute it in the sidebar to hear replies.");
      return;
    }
    if (activeSpeakBtn === btn) {
      stopSpeaking();
      return;
    }

    stopSpeaking(); // reverts whichever OTHER button was mid-speech, if any
    const utterance = new SpeechSynthesisUtterance(plainTextForSpeech(text));
    utterance.volume = (state.voiceVolume != null ? state.voiceVolume : 100) / 100;
    // Covers both a natural finish and a genuine synthesis error -- either
    // way this utterance is done, and the button must not stay stuck
    // showing the stop icon for speech that isn't actually playing anymore.
    // Guarded on `activeSpeakBtn === btn` since stopSpeaking() (a NEWER
    // click, elsewhere) may already have reverted and cleared this one.
    utterance.onend = utterance.onerror = () => {
      if (activeSpeakBtn === btn) {
        setSpeakButtonIdle(btn);
        activeSpeakBtn = null;
      }
    };
    window.speechSynthesis.speak(utterance);

    activeSpeakBtn = btn;
    setMessageActionIcon(btn, "stop", "Stop speaking");
    btn.classList.add("speaking");
  }

  // ---------------------------------------------------------------
  // Turn-completion notification -- gated on the SAME voice on/off
  // toggle as speech output (state.voiceMuted): an audible chime always
  // plays when a turn finishes, and -- only if this tab isn't the one
  // currently focused -- a desktop notification fires and the favicon/
  // title get a small "reply's ready" badge until the tab regains focus.
  //
  // A page has no access to the OS's own actual notification sound or to
  // a real dock-icon bounce/taskbar-flash (those are OS/browser-chrome
  // capabilities, not something web content can trigger directly) --
  // this is the closest cross-platform equivalent achievable from a
  // browser tab: Web Audio for the chime (every modern browser, every
  // OS), the Notification API for an OS-native notification banner/toast
  // (which on most desktop OSes IS the thing that draws attention to the
  // app/tab -- e.g. bouncing/badging the dock icon on macOS, a toast on
  // Windows, a desktop notification on Linux -- entirely up to that OS's
  // own notification settings, not something this page controls), and a
  // favicon/title swap as a visible fallback wherever notifications are
  // denied or unsupported.
  // ---------------------------------------------------------------
  function playCompletionChime() {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    try {
      const ctx = new Ctx();
      const now = ctx.currentTime;
      const gain = ctx.createGain();
      gain.connect(ctx.destination);
      const peak = ((state.voiceVolume != null ? state.voiceVolume : 100) / 100) * 0.2; // deliberately subtle, scaled by the user's own volume setting
      gain.gain.setValueAtTime(0, now);
      gain.gain.linearRampToValueAtTime(peak, now + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.4);

      // A short two-note rising chime -- the standard shape for a
      // pleasant, unobtrusive "done" cue.
      [880, 1320].forEach((freq, i) => {
        const osc = ctx.createOscillator();
        osc.type = "sine";
        osc.frequency.value = freq;
        osc.connect(gain);
        const start = now + i * 0.12;
        osc.start(start);
        osc.stop(start + 0.22);
      });
      setTimeout(() => ctx.close(), 600);
    } catch {
      // Best-effort -- a chime failure must never affect the actual turn.
    }
  }

  // Mic-start cue -- a short, single-tone beep when voice input actually
  // starts listening, so pressing the mic button gives the same kind of
  // immediate audible confirmation a voice assistant's "I'm listening"
  // beep gives. Deliberately NOT gated on state.voiceMuted -- that toggle
  // only governs whether AGENT REPLIES are spoken aloud (voice OUTPUT),
  // an unrelated setting from whether the user's own mic is now active
  // (voice INPUT) -- but still scaled by state.voiceVolume for the same
  // "respects the user's general app volume" consistency every other
  // sound on this page has. Deliberately a SINGLE short tone, not
  // playCompletionChime's two-note rising shape just above, so the two
  // are never confused for each other.
  function playMicStartChime() {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    try {
      const ctx = new Ctx();
      const now = ctx.currentTime;
      const gain = ctx.createGain();
      gain.connect(ctx.destination);
      const peak = ((state.voiceVolume != null ? state.voiceVolume : 100) / 100) * 0.2;
      gain.gain.setValueAtTime(0, now);
      gain.gain.linearRampToValueAtTime(peak, now + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.18);

      const osc = ctx.createOscillator();
      osc.type = "sine";
      osc.frequency.value = 1100;
      osc.connect(gain);
      osc.start(now);
      osc.stop(now + 0.15);
      setTimeout(() => ctx.close(), 300);
    } catch {
      // Best-effort -- a chime failure must never block recording from starting.
    }
  }

  const DEFAULT_PAGE_TITLE = document.title;
  let completionBadgeActive = false;
  let notificationPermissionRequested = false;

  // Minimal inline SVG, no bundled image asset -- mirrors the sidebar's
  // own "PA" brand mark. `badge` adds a small red dot, the tab-icon
  // equivalent of a bounced dock icon / flashed taskbar entry.
  function faviconDataUri(badge) {
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">`
      + `<rect width="64" height="64" rx="14" fill="#4285F4"/>`
      + `<text x="32" y="43" font-family="system-ui,sans-serif" font-size="27" font-weight="700" `
      + `text-anchor="middle" fill="#ffffff">PA</text>`
      + (badge ? `<circle cx="50" cy="14" r="11" fill="#ea4335" stroke="#ffffff" stroke-width="2"/>` : "")
      + `</svg>`;
    return `data:image/svg+xml,${encodeURIComponent(svg)}`;
  }

  function setCompletionBadge(active) {
    completionBadgeActive = active;
    el.faviconLink.setAttribute("href", faviconDataUri(active));
    document.title = active ? `🔔 Reply ready — ${DEFAULT_PAGE_TITLE}` : DEFAULT_PAGE_TITLE;
  }

  function clearCompletionBadge() {
    if (completionBadgeActive) setCompletionBadge(false);
  }

  // Clears the badge the moment the user actually looks at the tab again
  // -- covers both switching back to this tab (visibilitychange) and
  // this window/tab regaining OS focus while already the visible one
  // (e.g. alt-tab back on a single-monitor setup where it was never
  // technically "hidden").
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) clearCompletionBadge();
  });
  window.addEventListener("focus", clearCompletionBadge);

  // Only ever SHOWS a notification -- never requests permission itself.
  // Browsers require Notification.requestPermission() to be called
  // synchronously within a genuine user gesture (a click/keypress
  // handler), never from inside an async callback -- this used to be
  // called from here, deep inside notifyTurnComplete()'s own async chain
  // (a server response arriving well after the user's original click had
  // stopped counting as "active"), which Chrome/Safari both reject with
  // "Notification prompting can only be done from a user gesture." See
  // maybeRequestNotificationPermission below for where the request itself
  // now happens instead.
  function showTurnCompleteNotification() {
    if (!("Notification" in window) || Notification.permission !== "granted") return;
    try {
      const n = new Notification("Process Architect", { body: "Your reply is ready." });
      n.onclick = () => { window.focus(); n.close(); };
    } catch {
      // Best-effort -- e.g. some browsers refuse this without a service
      // worker in certain contexts; the favicon/title badge still covers it.
    }
  }

  // Called synchronously from the composer's own "submit" handler (a real
  // user gesture) -- the only place in this file a genuine click/keypress
  // is still on the call stack. Only ever asks ONCE per page load
  // (notificationPermissionRequested), and only the first time a message
  // is actually sent -- never on page load itself, which is the kind of
  // upfront permission prompt most people reflexively deny.
  function maybeRequestNotificationPermission() {
    if (!("Notification" in window)) return;
    if (notificationPermissionRequested) return;
    if (Notification.permission !== "default") return;
    notificationPermissionRequested = true;
    Notification.requestPermission();
  }

  // Called once per turn, regardless of outcome (done/stopped/error) --
  // see sendMessage's own finally block below.
  function notifyTurnComplete() {
    if (state.voiceMuted) return;
    playCompletionChime();
    if (document.hidden || !document.hasFocus()) {
      setCompletionBadge(true);
      showTurnCompleteNotification();
    }
  }

  // ---------------------------------------------------------------
  // Sidebar (mobile)
  // ---------------------------------------------------------------
  function openSidebar() { el.app.classList.add("sidebar-visible"); }
  function closeSidebar() { el.app.classList.remove("sidebar-visible"); }
  el.sidebarOpenBtn.addEventListener("click", openSidebar);
  el.sidebarCloseBtn.addEventListener("click", closeSidebar);
  el.sidebarScrim.addEventListener("click", closeSidebar);

  // ---------------------------------------------------------------
  // Toast
  // ---------------------------------------------------------------
  function toast(message) {
    if (!el.toast) {
      el.toast = document.createElement("div");
      el.toast.id = "toast";
      document.body.appendChild(el.toast);
    }
    el.toast.textContent = message;
    el.toast.classList.add("visible");
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.toast.classList.remove("visible"), 2200);
  }

  // ---------------------------------------------------------------
  // Connection settings
  // ---------------------------------------------------------------
  function pageOrigin() {
    const loc = typeof window !== "undefined" ? window.location : null;
    return loc && loc.protocol && loc.protocol.startsWith("http") ? loc.origin : null;
  }

  function highlightPreset(name) {
    state.preset = name;
    el.presetBtns.forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.preset === name);
      btn.setAttribute("aria-pressed", String(btn.dataset.preset === name));
    });
  }

  // The address behind a preset button: the page's own backend when that is
  // the kind asked for (it may run on any port), else the documented default.
  function presetBaseUrl(name) {
    return state.pageBackend === name && pageOrigin() ? pageOrigin() : PRESETS[name].baseUrl;
  }

  // Requests go to the address in the field, so picking a backend connects
  // right away: "Connected" must never describe a previous address.
  function setPreset(name) {
    if (state.isSending) {
      toast("Wait for the current response to finish before switching backends.");
      return;
    }
    highlightPreset(name);
    if (PRESETS[name]) {
      el.baseUrlInput.value = presetBaseUrl(name);
      connect();
    } else {
      el.baseUrlInput.focus();
    }
  }

  el.presetBtns.forEach((btn) => {
    btn.addEventListener("click", () => setPreset(btn.dataset.preset));
  });

  el.baseUrlInput.addEventListener("input", () => {
    const match = Object.keys(PRESETS).find((name) => presetBaseUrl(name) === currentBaseUrl());
    highlightPreset(match || "custom");
    setStatus("unknown", "Not connected");
  });
  el.baseUrlInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") connect();
  });

  el.toggleKeyVisibility.addEventListener("click", () => {
    el.apiKeyInput.type = el.apiKeyInput.type === "password" ? "text" : "password";
  });

  // Always the address shown in the sidebar. An empty field means the page's
  // own backend, or the ADK default for a page opened as a file.
  function currentBaseUrl() {
    return (el.baseUrlInput?.value || "").trim().replace(/\/+$/, "") || pageOrigin() || PRESETS.adk.baseUrl;
  }

  function authHeaders() {
    const headers = {};
    const ssoToken = state.ssoToken || localStorage.getItem("pa_sso_token");
    if (ssoToken) {
      headers["Authorization"] = `Bearer ${ssoToken}`;
    } else {
      const key = (el.apiKeyInput?.value || "").trim();
      if (key) headers["Authorization"] = `Bearer ${key}`;
    }
    const key = (el.apiKeyInput?.value || "").trim();
    if (key) headers["X-API-Key"] = key;
    return headers;
  }

  // GET /artifacts/* routes (viewing/downloading process/design/
  // requirements/proposal-response/cloudarch data, generated documents)
  // have no JSON body of their own the way
  // POST /chat does, so the session id this client tracks in state.sessionId
  // (set from POST /chat's own response -- see setSessionId) has to travel
  // as a query parameter instead. The backend's own session cookie is NOT
  // a reliable fallback here: this client is typically served from a
  // different origin than the backend API, and a cross-origin fetch()
  // never sends or receives cookies unless BOTH sides opt into
  // credentials -- this client doesn't, and deliberately so (see either
  // backend's own _add_cors_headers). A URL with no active session yet
  // (state.sessionId is null before the first chat turn) is returned
  // unchanged -- the backend then falls back to flat output/, exactly as
  // it did before per-session isolation existed.
  function withSessionIdParam(url) {
    return withSessionParam(url, state.sessionId);
  }

  // Without a session the backend would use its cookie, which still names the previous chat.
  function withSessionParam(url, sessionId) {
    const separator = url.includes("?") ? "&" : "?";
    return `${url}${separator}${sessionId ? `session_id=${encodeURIComponent(sessionId)}` : "new_session=1"}`;
  }

  function setStatusPill(pillEl, kind, text) {
    pillEl.classList.remove("status-unknown", "status-connected", "status-error", "status-checking");
    pillEl.classList.add(`status-${kind}`);
    pillEl.querySelector(".status-text").textContent = text;
  }

  function setStatus(kind, text) {
    setStatusPill(el.connectionStatus, kind, text);
    setStatusPill(el.topbarStatus, kind, text);
    if (el.topbarStatus && typeof currentBaseUrl === "function") {
      const url = currentBaseUrl();
      el.topbarStatus.title = kind === "connected"
        ? `${text}: ${url}`
        : `${text} (${url}) — open Connection Details in the sidebar to change`;
    }
  }

  // Sidebar sections start folded. Only a click opens one, and that choice is remembered.
  el.sectionToggles.forEach((btn) => {
    const name = btn.dataset.section;
    const show = (open) => {
      btn.setAttribute("aria-expanded", String(open));
      document.getElementById(btn.getAttribute("aria-controls")).hidden = !open;
    };
    show(Boolean(state.openSections?.[name]));
    btn.addEventListener("click", () => {
      const open = btn.getAttribute("aria-expanded") !== "true";
      show(open);
      state.openSections = { ...state.openSections, [name]: open };
      saveState({ openSections: state.openSections });
    });
  });

  async function connect() {
    const baseUrl = currentBaseUrl();
    if (!baseUrl) {
      toast("Enter a Base URL first.");
      return;
    }
    setStatus("checking", "Checking…");
    el.connectBtn.disabled = true;
    try {
      const res = await fetch(`${baseUrl}/status`, { method: "GET" });
      if (baseUrl !== currentBaseUrl()) return; // the address changed meanwhile
      if (res.ok) {
        setStatus("connected", "Connected");
        el.baseUrlInput.value = baseUrl;
        saveState({ baseUrl, apiKey: el.apiKeyInput.value, preset: state.preset });
        // The ADK backend reports its one statically-configured model here
        // (see GET /status's own docstring); neuro-san does not, since it
        // can genuinely invoke different models per turn -- that case is
        // instead picked up per-turn from usage.model (see recordUsageTurn).
        const body = await res.json().catch(() => ({}));
        if (body && body.model) setDetectedModel(body.model);
        // Highlight the backend that really answered. An older one that does
        // not say which it is leaves the choice as it was.
        if (body && PRESETS[body.backend]) {
          highlightPreset(body.backend);
          if (baseUrl === pageOrigin()) state.pageBackend = body.backend;
          saveState({ preset: state.preset, pageBackend: state.pageBackend });
        }

        // Re-verify SSO gate whenever connecting or switching backend URLs
        const ssoCheck = await checkSSOProviders();
        if (ssoCheck.enabled) {
          const isAuth = await checkSSOSession();
          if (!isAuth) {
            showLoginScreen();
          }
        } else if (ssoCheck.ok) {
          state.authUser = null;
          renderSSOUserState();
        }
      } else {
        setStatus("error", `Unreachable (${res.status})`);
      }
    } catch (err) {
      if (baseUrl === currentBaseUrl()) setStatus("error", "Unreachable");
    } finally {
      el.connectBtn.disabled = false;
    }
  }

  el.connectBtn.addEventListener("click", connect);

  // ---------------------------------------------------------------
  // Session
  // ---------------------------------------------------------------
  // Deliberately does NOT sync to session history itself -- it's called
  // from several places (including restoring a session on page load,
  // BEFORE that session's saved transcript has been replayed back into
  // state.transcript) where syncing here would overwrite a real history
  // entry with an empty one. recordTranscript's own sync call (on every
  // finalized turn) is what actually keeps history current.
  // Keeps the page's own URL in sync with the active session (a plain
  // ?session=<id> query param, added/removed via replaceState so it never
  // creates a back-button entry per turn) -- so the address bar is always
  // a shareable/bookmarkable permalink back to this exact conversation,
  // the same way most chat apps work. Session ids are plain strings,
  // never secrets, so putting one in the URL carries no more exposure
  // than the sessionIdLabel already shown in the sidebar.
  function syncSessionIdToUrl(id) {
    try {
      const url = new URL(window.location.href);
      if (id) {
        url.searchParams.set("session", id);
      } else {
        url.searchParams.delete("session");
      }
      window.history.replaceState({}, document.title, url.pathname + url.search + url.hash);
    } catch {
      // Ignore URL parsing errors (e.g. sandboxed/file:// contexts).
    }
  }

  function setSessionId(id) {
    state.sessionId = id || null;
    el.sessionIdLabel.textContent = id || "none";
    el.sessionIdLabel.title = id ? summarizeSessionForTooltip(state.transcript) : "";
    el.deleteSessionBtn.disabled = state.isSending || !state.sessionId;
    saveState({ sessionId: state.sessionId });
    syncSessionIdToUrl(state.sessionId);
    if (typeof updateLogsSessionDisplay === "function") {
      updateLogsSessionDisplay();
    }
    const activeTab = document.querySelector(".tab-btn.active")?.dataset?.tab;
    if (activeTab === "logs" && typeof loadServerLogs === "function") {
      loadServerLogs();
    }
  }

  // ---------------------------------------------------------------
  // Active pipeline label
  // ---------------------------------------------------------------
  // Pipelines with a color of their own in style.css. One the backend adds
  // later still shows its name, in the plain style.
  const PIPELINE_COLOR_IDS = new Set([
    "process", "design", "enterprise_architecture", "cloudarch", "cloudarch_iac", "itsm",
    "itsm_maturity", "finops", "c2m2", "nist_csf", "requirements", "proposal_response",
    "test_specification", "portfolio_backlog", "project_plan", "documents",
  ]);

  // Accepts a stream event ({pipeline, label}) or a saved entry ({id, label}).
  function normalizePipeline(value) {
    const id = value && (value.pipeline || value.id);
    const label = value && value.label;
    if (typeof id !== "string" || typeof label !== "string" || !id || !label.trim()) return null;
    return { id, label: label.trim() };
  }

  function setActivePipeline(value, { working = false } = {}) {
    const pipeline = normalizePipeline(value);
    state.pipeline = pipeline;
    el.pipelineLabelText.textContent = pipeline ? pipeline.label : "None yet";
    el.pipelineLabel.classList.toggle("known", Boolean(pipeline));
    if (pipeline && PIPELINE_COLOR_IDS.has(pipeline.id)) {
      el.pipelineLabel.dataset.pipeline = pipeline.id;
    } else {
      delete el.pipelineLabel.dataset.pipeline;
    }
    const isWorking = Boolean(pipeline) && working;
    el.pipelineBar.classList.toggle("working", isWorking);
    el.pipelineBarState.textContent = isWorking ? "Working…" : "";
    if (!pipeline) {
      el.pipelineBar.title = "Shows which group of agents is handling this chat, once a request is routed to one.";
    } else if (isWorking) {
      el.pipelineBar.title = `${pipeline.label} is working on your request.`;
    } else {
      el.pipelineBar.title = `${pipeline.label} is the last pipeline this chat worked with.`;
    }
  }

  // Shared by newChat/deleteSession below -- clears everything runtime-only
  // and local to THIS client (transcript, network graph, usage history),
  // never persisted across a reload anyway (see loadState/saveState). Does
  // NOT touch the server; callers are responsible for that first.
  const inlineArtifactBlobUrls = new Set();

  function revokeAllInlineArtifactBlobUrls() {
    inlineArtifactBlobUrls.forEach((u) => {
      try { URL.revokeObjectURL(u); } catch { /* ignore */ }
    });
    inlineArtifactBlobUrls.clear();
  }

  function clearLocalChatState({ preserveDraftMarkers = false } = {}) {
    revokeAllInlineArtifactBlobUrls();
    setSessionId(null);
    setActivePipeline(null);
    el.chatContainer.innerHTML = "";
    el.chatContainer.appendChild(el.emptyState);
    el.emptyState.style.display = "";
    state.transcript = [];
    state.chatTitle = "";
    state.chatTitleCustom = false;
    editingHistorySessionId = null;
    if (typeof updateActiveChatTitleUi === "function") {
      updateActiveChatTitleUi();
    }
    state.markers = [];
    if (!preserveDraftMarkers) {
      clearDraftMarkers();
    }
    if (state.markerFilter) {
      state.markerFilter.query = "";
      state.markerFilter.kind = "all";
      state.markerFilter.activeId = null;
    }
    if (el.markersSearchInput) el.markersSearchInput.value = "";
    if (el.markersKindFilters) {
      el.markersKindFilters.querySelectorAll("[data-marker-filter]").forEach((btn) => {
        const isAll = btn.dataset.markerFilter === "all";
        btn.classList.toggle("active", isAll);
        btn.setAttribute("aria-pressed", String(isAll));
      });
    }
    if (typeof renderMarkersTimeline === "function") {
      renderMarkersTimeline();
    }
    resetNetwork();
    resetUsage();
    if (typeof clearLocalLogsView === "function") {
      clearLocalLogsView();
    }
    if (typeof clearMessageQueue === "function") {
      clearMessageQueue();
    }
    if (typeof clearPendingQuote === "function") {
      clearPendingQuote();
    }
    turnFilesByTranscriptIndex.clear();
  }

  // "+ New chat" deliberately does NOT delete the old session anymore --
  // it stays alive server-side and in the sidebar history list below, so
  // it can be reopened later. Only the explicit "Delete session" button,
  // or "Clear chats older than 3 days", ever removes a session.
  function newChat() {
    if (state.isSending) {
      toast("Wait for the current response to finish before switching chats.");
      return;
    }
    if (!state.sessionId && state.markers.length > 0 && typeof window.confirm === "function") {
      if (!window.confirm("Clear unsent draft marker notes and start a new chat?")) {
        return;
      }
    }
    clearLocalChatState();
    renderSessionHistoryList();
    toast("Started a new chat.");
  }

  el.newChatBtn.addEventListener("click", newChat);

  // Explicit "Delete session" -- the whole point of this action IS the
  // server-side delete (unlike newChat above), so a failure here is
  // reported rather than silently swallowed.
  async function deleteSession() {
    if (state.isSending) {
      toast("Wait for the current response to finish before deleting a chat.");
      return;
    }
    if (!state.sessionId) return;
    const confirmed = window.confirm(
      "Delete this session's chat history and every file it generated on the server? This cannot be undone."
    );
    if (!confirmed) return;

    const baseUrl = currentBaseUrl();
    const sessionId = state.sessionId;
    if (!baseUrl) {
      toast("Set a backend Base URL first.");
      return;
    }
    el.deleteSessionBtn.disabled = true;
    try {
      const response = await fetch(`${baseUrl}/chat/${encodeURIComponent(sessionId)}`, {
        method: "DELETE",
        headers: { ...authHeaders() },
      });
      if (!response.ok) {
        throw new Error(`Server responded ${response.status}`);
      }
      removeSessionHistoryEntry(sessionId);
      clearLocalChatState();
      toast("Session deleted.");
    } catch (err) {
      toast(`Could not delete session: ${err.message || err}`);
      el.deleteSessionBtn.disabled = !state.sessionId;
    }
  }

  el.deleteSessionBtn.addEventListener("click", deleteSession);

  // ---------------------------------------------------------------
  // Session history -- a sidebar list of past chats kept client-side
  // (localStorage) so a chat that "+ New chat" no longer deletes can be
  // reopened later, with its transcript actually re-rendered rather than
  // just resumed blind. Separate storage key from the small settings blob
  // above (STORAGE_KEY) since this one can grow meaningfully larger.
  // ---------------------------------------------------------------
  function loadSessionHistory() {
    try {
      const raw = localStorage.getItem(SESSION_HISTORY_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  let lastHistorySaveOk = true;

  function loadDraftMarkers() {
    try {
      const raw = localStorage.getItem(DRAFT_MARKERS_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function saveDraftMarkers(markers) {
    try {
      if (!markers || markers.length === 0) {
        localStorage.removeItem(DRAFT_MARKERS_KEY);
      } else {
        localStorage.setItem(DRAFT_MARKERS_KEY, JSON.stringify(markers));
      }
      return true;
    } catch {
      return false;
    }
  }

  function clearDraftMarkers() {
    try {
      localStorage.removeItem(DRAFT_MARKERS_KEY);
    } catch {
      /* ignore */
    }
  }

  function saveSessionHistory(sessions) {
    // Keep only the most recently active N entries -- bounds localStorage
    // usage regardless of how many chats accumulate over time.
    const trimmed = [...sessions].sort((a, b) => b.lastActiveAt - a.lastActiveAt).slice(0, SESSION_HISTORY_MAX_ENTRIES);
    let kept = trimmed;
    lastHistorySaveOk = true;
    try {
      localStorage.setItem(SESSION_HISTORY_KEY, JSON.stringify(trimmed));
    } catch {
      // Quota exceeded or unavailable -- drop the older half and retry
      // once; otherwise record failure so callers can warn the user.
      try {
        kept = trimmed.slice(0, Math.ceil(trimmed.length / 2));
        localStorage.setItem(SESSION_HISTORY_KEY, JSON.stringify(kept));
      } catch {
        lastHistorySaveOk = false;
      }
    }
    // A chat that drops off the list can't be reopened, so its attachments go too.
    if (lastHistorySaveOk) {
      const keptIds = new Set(kept.map((s) => s.sessionId));
      sessions
        .filter((s) => !keptIds.has(s.sessionId) && s.sessionId !== state.sessionId)
        .forEach((s) => deleteSessionAttachments(s.sessionId));
    }
    return trimmed;
  }

  function truncateText(text, maxLen) {
    const clean = (text || "").replace(/\s+/g, " ").trim();
    return clean.length > maxLen ? `${clean.slice(0, maxLen - 1)}…` : clean;
  }

  const CHAT_TITLE_MAX_LEN = 80;
  const CHAT_TITLE_GUESS_MAX_LEN = 64;
  let editingHistorySessionId = null;

  function normalizeCustomChatTitle(raw) {
    const clean = String(raw || "").replace(/\s+/g, " ").trim();
    if (!clean) return "";
    return clean.length > CHAT_TITLE_MAX_LEN ? clean.slice(0, CHAT_TITLE_MAX_LEN).trim() : clean;
  }

  function truncateTitleWordBoundary(text, maxLen = CHAT_TITLE_GUESS_MAX_LEN) {
    const clean = String(text || "").replace(/\s+/g, " ").trim();
    if (!clean) return "";
    if (clean.length <= maxLen) return clean;
    const slice = clean.slice(0, maxLen - 1);
    const lastSpace = slice.lastIndexOf(" ");
    const base = lastSpace >= Math.floor(maxLen * 0.5) ? slice.slice(0, lastSpace) : slice;
    return `${base.replace(/[,;:\-–—/|]+$/, "").trim()}…`;
  }

  function cleanTitleSnippet(raw) {
    if (!raw || typeof raw !== "string") return "";
    let s = raw
      // Strip fenced code blocks and inline code fences
      .replace(/```[\s\S]*?```/g, " ")
      .replace(/`([^`]+)`/g, "$1")
      // Strip markdown links/images -> label
      .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
      // Strip markdown formatting chars
      .replace(/^[#>*\-\d.)\s]+/gm, (m) => (/\n/.test(m) ? "\n" : ""))
      .replace(/[*_~]+/g, "")
      .replace(/\r\n?/g, "\n")
      .trim();
    // Use first non-empty line
    const firstLine = s.split("\n").map((l) => l.trim()).find(Boolean) || "";
    s = firstLine.replace(/\s+/g, " ").trim();
    // Strip common conversational greetings & request boilerplate iteratively
    const fillerPatterns = [
      /^(?:hi|hello|hey|good\s+(?:morning|afternoon|evening)|greetings|thanks|thank\s+you)\b[!,.:\s-]*/i,
      /^(?:please|pls|kindly)\b[,:\s-]*/i,
      /^(?:can|could|would|will)\s+you(?:\s+please)?\b[,:\s-]*/i,
      /^(?:i(?:'d|\s+would)\s+like(?:\s+you)?\s+to|i\s+(?:want|need)(?:\s+you)?\s+to|let'?s|help\s+me(?:\s+to)?)\b[,:\s-]*/i,
      /^(?:tell\s+me\s+about|show\s+me|give\s+me|walk\s+me\s+through|provide(?:\s+me\s+with)?)\b[,:\s-]*/i,
    ];
    let prev = "";
    while (s && s !== prev) {
      prev = s;
      for (const re of fillerPatterns) {
        s = s.replace(re, "").trim();
      }
    }
    // Keep first sentence if multiple sentences are present
    const sentenceMatch = s.match(/^(.+?[.!?])(?:\s+|$)/);
    if (sentenceMatch && sentenceMatch[1].length >= 12) {
      s = sentenceMatch[1];
    }
    s = s.replace(/[.!?:;,\-–—\s]+$/, "").trim();
    if (!s) return "";
    return s.charAt(0).toUpperCase() + s.slice(1);
  }

  function isGenericChatPrompt(text) {
    const low = String(text || "").toLowerCase().trim();
    if (low.length < 4) return true;
    return /^(?:hi|hello|hey|thanks|thank you|ok|okay|yes|no|start|begin|continue|go ahead|next|done|status|help|test|testing|review this|analyze this|analyse this|check this|summarize this|summarise this|look at this|what do you think|see attached|attached|here is the file|here are the files)$/.test(low);
  }

  function extractAgentHeadingForTitle(transcript) {
    const agentTurns = (transcript || []).filter((t) => t && t.role === "agent" && typeof t.text === "string");
    for (const turn of agentTurns) {
      const lines = turn.text.replace(/\r\n?/g, "\n").split("\n");
      for (const rawLine of lines) {
        const line = rawLine.trim();
        const heading = line.match(/^#{1,3}\s+(.+)$/);
        if (heading) {
          const cleaned = cleanTitleSnippet(heading[1]);
          if (cleaned && !isGenericChatPrompt(cleaned) && !/^(?:summary|overview|introduction|response|answer|next steps)$/i.test(cleaned)) {
            return cleaned;
          }
        }
      }
    }
    return "";
  }

  function extractAttachmentTitle(transcript) {
    const userTurns = (transcript || []).filter((t) => t && t.role === "user" && Array.isArray(t.attachments) && t.attachments.length);
    for (const turn of userTurns) {
      const rawName = String(turn.attachments[0] || "").trim();
      if (!rawName) continue;
      const base = rawName.replace(/\.[^.]+$/, "").replace(/[_\-]+/g, " ").replace(/\s+/g, " ").trim();
      if (base.length >= 3) {
        const extra = turn.attachments.length > 1 ? ` (+${turn.attachments.length - 1})` : "";
        return `${base.charAt(0).toUpperCase() + base.slice(1)}${extra}`;
      }
    }
    return "";
  }

  function guessSessionTitle(transcript, pipeline = null) {
    const turns = Array.isArray(transcript) ? transcript : [];
    const pipeLabel = pipeline && typeof pipeline.label === "string" ? pipeline.label.trim() : "";

    let userTopic = "";
    for (const turn of turns) {
      if (!turn || turn.role !== "user" || typeof turn.text !== "string") continue;
      const cleaned = cleanTitleSnippet(turn.text);
      if (cleaned && !isGenericChatPrompt(cleaned)) {
        userTopic = cleaned;
        break;
      }
    }

    const agentHeading = extractAgentHeadingForTitle(turns);
    const attachmentTopic = extractAttachmentTitle(turns);

    let chosen = userTopic || agentHeading || attachmentTopic;

    // If user prompt was generic/very short (e.g. "Review the file"), prefer an informative agent heading or attachment name.
    if (!userTopic && agentHeading) {
      chosen = agentHeading;
    } else if (userTopic && userTopic.length < 16 && agentHeading && agentHeading.length >= 16) {
      chosen = agentHeading;
    }

    // Enrich short/ambiguous topics with the active pipeline label when it isn't already mentioned.
    if (pipeLabel) {
      if (!chosen) {
        chosen = pipeLabel;
      } else {
        const shortPipe = pipeLabel.replace(/\s+(?:Assessment|Engineering|Management|Maturity)$/i, "").trim();
        const chosenLow = chosen.toLowerCase();
        const pipeTokens = shortPipe.toLowerCase().split(/\s+/).filter((w) => w.length >= 3);
        const alreadyMentionsPipe = pipeTokens.some((tok) => chosenLow.includes(tok));
        if (!alreadyMentionsPipe && chosen.length <= 42) {
          chosen = `${shortPipe}: ${chosen}`;
        }
      }
    }

    if (!chosen) {
      const firstUser = turns.find((t) => t && t.role === "user" && typeof t.text === "string" && t.text.trim());
      if (firstUser) chosen = cleanTitleSnippet(firstUser.text) || firstUser.text.trim();
    }

    return truncateTitleWordBoundary(chosen, CHAT_TITLE_GUESS_MAX_LEN) || "New chat";
  }

  function resolveSessionTitle(entry) {
    if (!entry || typeof entry !== "object") return "New chat";
    const custom = normalizeCustomChatTitle(entry.customTitle);
    if (custom) return custom;
    const guessed = guessSessionTitle(entry.transcript || [], entry.pipeline || null);
    if (guessed && guessed !== "New chat") return guessed;
    const legacy = normalizeCustomChatTitle(entry.title);
    return legacy || "New chat";
  }

  function getActiveChatTitle() {
    if (state.chatTitleCustom && normalizeCustomChatTitle(state.chatTitle)) {
      return normalizeCustomChatTitle(state.chatTitle);
    }
    return guessSessionTitle(state.transcript, state.pipeline);
  }

  function updateActiveChatTitleUi() {
    if (!el.chatTitleInput) return;
    const guessed = guessSessionTitle(state.transcript, state.pipeline);
    const hasCustom = Boolean(state.chatTitleCustom && normalizeCustomChatTitle(state.chatTitle));
    const isEditing = document.activeElement === el.chatTitleInput;

    if (!isEditing) {
      el.chatTitleInput.value = hasCustom ? state.chatTitle : "";
      if (el.chatTitleSaveBtn) el.chatTitleSaveBtn.hidden = true;
    }
    el.chatTitleInput.placeholder = (state.transcript.length > 0 || state.pipeline)
      ? `${guessed} (auto)`
      : "Add chat title (auto if blank)…";
    el.chatTitleInput.classList.toggle("has-custom-title", hasCustom);
    if (el.chatTitleResetBtn) {
      el.chatTitleResetBtn.hidden = !hasCustom;
    }
    if (el.sessionIdLabel && state.sessionId) {
      const displayTitle = hasCustom ? state.chatTitle : guessed;
      el.sessionIdLabel.title = `${displayTitle} — ${summarizeSessionForTooltip(state.transcript)}`;
    }
  }

  function setSessionHistoryTitle(sessionId, rawTitle) {
    const custom = normalizeCustomChatTitle(rawTitle);
    let resolvedTitle = custom;

    if (!sessionId || sessionId === state.sessionId) {
      state.chatTitle = custom;
      state.chatTitleCustom = Boolean(custom);
      resolvedTitle = custom || guessSessionTitle(state.transcript, state.pipeline);
    }

    if (sessionId) {
      const sessions = loadSessionHistory();
      const idx = sessions.findIndex((s) => s.sessionId === sessionId);
      if (idx !== -1) {
        const entry = sessions[idx];
        const nextTitle = custom || guessSessionTitle(entry.transcript || [], entry.pipeline || null);
        sessions[idx] = {
          ...entry,
          customTitle: custom || null,
          title: nextTitle,
        };
        saveSessionHistory(sessions);
        resolvedTitle = nextTitle;
      }
    }

    updateActiveChatTitleUi();
    renderSessionHistoryList();
    return { title: resolvedTitle, isCustom: Boolean(custom) };
  }

  // Hover-tooltip summary for a session: its opening request plus a
  // snippet of the first reply -- a few sentences on what the chat is
  // about, derived purely from the transcript already on hand.
  function summarizeSessionForTooltip(transcript) {
    const firstUser = (transcript || []).find((t) => t.role === "user");
    const firstAgent = (transcript || []).find((t) => t.role === "agent");
    const parts = [];
    if (firstUser) parts.push(truncateText(firstUser.text, 320));
    if (firstAgent) parts.push(truncateText(firstAgent.text, 220));
    return parts.join(" — ") || "No messages yet.";
  }

  // Keeps the CURRENTLY active session's history entry (title/transcript/
  // lastActiveAt) up to date -- called from recordTranscript (every
  // finalized turn) and setSessionId (the moment a session id becomes
  // known, which for a brand-new chat happens slightly AFTER the first
  // user message is already recorded).
  function serializeMarkersForStorage(markers) {
    return (markers || []).map((m) => ({
      id: m.id,
      title: m.title,
      note: m.note || "",
      kind: m.kind || "milestone",
      createdAt: m.createdAt,
      anchorType: m.anchorType === "message" ? "message" : "timeline",
      transcriptIndex: typeof m.transcriptIndex === "number" ? m.transcriptIndex : null,
      afterTranscriptIndex: typeof m.afterTranscriptIndex === "number" ? m.afterTranscriptIndex : 0,
    }));
  }

  // One transcript entry, for saving to or restoring from browser storage.
  // `attachments` holds the names of the files sent with a user message; the
  // files themselves go to the backend and are never kept here.
  function copyTranscriptEntry(t, timestamp) {
    const copy = { role: t.role, text: t.text, timestamp };
    const names = (Array.isArray(t.attachments) ? t.attachments : []).filter((n) => typeof n === "string" && n);
    if (names.length) copy.attachments = names;
    return copy;
  }

  function syncCurrentSessionToHistory() {
    if (!state.sessionId) {
      updateActiveChatTitleUi();
      return saveDraftMarkers(serializeMarkersForStorage(state.markers));
    }
    const sessions = loadSessionHistory();
    const existing = sessions.find((s) => s.sessionId === state.sessionId);
    const existingCustom = existing ? normalizeCustomChatTitle(existing.customTitle) : "";
    const customTitle = state.chatTitleCustom
      ? normalizeCustomChatTitle(state.chatTitle)
      : existingCustom;
    if (customTitle) {
      state.chatTitle = customTitle;
      state.chatTitleCustom = true;
    }
    const guessedTitle = guessSessionTitle(state.transcript, state.pipeline);
    const resolvedTitle = customTitle || guessedTitle || (existing && existing.title) || "New chat";
    const entry = {
      sessionId: state.sessionId,
      title: resolvedTitle,
      customTitle: customTitle || null,
      createdAt: (existing && existing.createdAt) || Date.now(),
      lastActiveAt: Date.now(),
      transcript: state.transcript.map((t) => copyTranscriptEntry(t, t.timestamp)),
      markers: serializeMarkersForStorage(state.markers),
      pipeline: state.pipeline,
    };
    const next = sessions.filter((s) => s.sessionId !== state.sessionId);
    next.push(entry);
    saveSessionHistory(next);
    persistCurrentTurnAttachmentsForSession(state.sessionId);
    if (lastHistorySaveOk) clearDraftMarkers();
    updateActiveChatTitleUi();
    renderSessionHistoryList();
    return lastHistorySaveOk;
  }

  function removeSessionHistoryEntry(sessionId) {
    if (editingHistorySessionId === sessionId) editingHistorySessionId = null;
    saveSessionHistory(loadSessionHistory().filter((s) => s.sessionId !== sessionId));
    deleteSessionAttachments(sessionId);
    renderSessionHistoryList();
  }

  // Named distinctly from the existing formatRelativeTime(isoString) below
  // (different signature -- epoch ms, not an ISO string -- and this one
  // adds an absolute-date fallback past 7 days) to avoid colliding with
  // it: two function declarations sharing a name in the same scope would
  // silently let whichever is defined later in the file win for ALL
  // callers of that name, which is exactly the kind of bug that's invisible
  // until something quietly calls the wrong one.
  function formatSessionRelativeTime(epochMs) {
    const diffMs = Date.now() - epochMs;
    const minute = 60 * 1000;
    const hour = 60 * minute;
    const day = 24 * hour;
    if (diffMs < minute) return "just now";
    if (diffMs < hour) return `${Math.floor(diffMs / minute)}m ago`;
    if (diffMs < day) return `${Math.floor(diffMs / hour)}h ago`;
    if (diffMs < 7 * day) return `${Math.floor(diffMs / day)}d ago`;
    return new Date(epochMs).toLocaleDateString();
  }

  function renderSessionHistoryList() {
    const sessions = loadSessionHistory().sort((a, b) => b.lastActiveAt - a.lastActiveAt);
    el.sessionHistoryList.querySelectorAll(".session-history-item").forEach((node) => node.remove());
    el.sessionHistoryEmpty.hidden = sessions.length > 0;

    sessions.forEach((entry) => {
      const displayTitle = resolveSessionTitle(entry);
      const isCustom = Boolean(normalizeCustomChatTitle(entry.customTitle));
      const isEditingRow = !state.isSending && editingHistorySessionId === entry.sessionId;

      // A plain div, not a <button> -- it contains its OWN rename/delete
      // <button>s, and nesting a button inside a button is invalid HTML
      // (browsers silently mangle/auto-close it). role="button" +
      // tabIndex + the keydown handler below keep it keyboard-accessible
      // without that nesting.
      const item = document.createElement("div");
      if (!isEditingRow) {
        item.setAttribute("role", "button");
        item.tabIndex = state.isSending ? -1 : 0;
        item.setAttribute("aria-disabled", String(state.isSending));
      }
      item.dataset.sessionId = entry.sessionId;
      item.className = "session-history-item"
        + (entry.sessionId === state.sessionId ? " active" : "")
        + (state.isSending ? " busy" : "")
        + (isEditingRow ? " editing" : "");
      const tooltipSummary = summarizeSessionForTooltip(entry.transcript || []);
      item.title = state.isSending
        ? "Wait for the current response to finish before switching chats."
        : `${displayTitle}${isCustom ? "" : " (auto-titled)"} — ${tooltipSummary}`;

      if (isEditingRow) {
        const form = document.createElement("form");
        form.className = "session-history-rename-form";
        form.noValidate = true;

        const inputId = `historyRenameInput_${entry.sessionId.replace(/[^a-zA-Z0-9_-]/g, "")}`;
        const label = document.createElement("label");
        label.className = "visually-hidden";
        label.htmlFor = inputId;
        label.textContent = `Rename chat ${displayTitle}`;

        const input = document.createElement("input");
        input.id = inputId;
        input.type = "text";
        input.className = "session-history-rename-input";
        input.maxLength = CHAT_TITLE_MAX_LEN;
        input.autocomplete = "off";
        input.value = isCustom ? entry.customTitle : displayTitle;
        input.placeholder = "Blank to auto-guess…";

        const saveBtn = document.createElement("button");
        saveBtn.type = "submit";
        saveBtn.className = "session-history-rename-save";
        saveBtn.title = "Save title";
        saveBtn.setAttribute("aria-label", "Save chat title");
        saveBtn.textContent = "✓";

        const cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "session-history-rename-cancel";
        cancelBtn.title = "Cancel rename";
        cancelBtn.setAttribute("aria-label", "Cancel rename");
        cancelBtn.textContent = "✕";

        const finishEdit = (refocusRename = true) => {
          const sid = entry.sessionId;
          editingHistorySessionId = null;
          renderSessionHistoryList();
          if (refocusRename) {
            const row = el.sessionHistoryList.querySelector(`.session-history-item[data-session-id="${CSS.escape(sid)}"] .session-history-item-rename`);
            if (row && typeof row.focus === "function") row.focus();
          }
        };

        // IME-safe Enter-to-submit (handles Safari keyCode === 229 fallback)
        input.addEventListener("keydown", (evt) => {
          evt.stopPropagation();
          if (evt.key === "Enter") {
            evt.preventDefault();
            if (evt.isComposing || evt.keyCode === 229) return;
            form.requestSubmit();
          } else if (evt.key === "Escape") {
            evt.preventDefault();
            finishEdit(true);
          }
        });

        form.addEventListener("click", (evt) => evt.stopPropagation());
        form.addEventListener("submit", (evt) => {
          evt.preventDefault();
          evt.stopPropagation();
          editingHistorySessionId = null;
          const res = setSessionHistoryTitle(entry.sessionId, input.value);
          toast(res.isCustom ? "Chat title updated." : "Chat title reset to auto-generated.");
          const row = el.sessionHistoryList.querySelector(`.session-history-item[data-session-id="${CSS.escape(entry.sessionId)}"] .session-history-item-rename`);
          if (row && typeof row.focus === "function") row.focus();
        });
        cancelBtn.addEventListener("click", (evt) => {
          evt.stopPropagation();
          finishEdit(true);
        });

        form.appendChild(label);
        form.appendChild(input);
        form.appendChild(saveBtn);
        form.appendChild(cancelBtn);
        item.appendChild(form);
        el.sessionHistoryList.appendChild(item);

        queueMicrotask(() => {
          if (input.isConnected) {
            input.focus();
            input.select();
          }
        });
        return;
      }

      const main = document.createElement("span");
      main.className = "session-history-item-main";
      const title = document.createElement("span");
      title.className = "session-history-item-title";
      title.textContent = displayTitle;
      const meta = document.createElement("span");
      meta.className = "session-history-item-time";
      meta.textContent = formatSessionRelativeTime(entry.lastActiveAt);
      main.appendChild(title);
      main.appendChild(meta);
      item.appendChild(main);

      const actions = document.createElement("span");
      actions.className = "session-history-item-actions";

      const rename = document.createElement("button");
      rename.type = "button";
      rename.className = "session-history-item-rename";
      rename.title = isCustom ? "Rename chat (clear to auto-guess)" : "Set custom chat title";
      rename.disabled = state.isSending;
      rename.setAttribute("aria-label", `Rename chat: ${displayTitle}`);
      rename.innerHTML = '<svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11.5 2.5l2 2L5.5 12.5 3 13l.5-2.5 8-8z"/></svg>';
      rename.addEventListener("click", (evt) => {
        evt.stopPropagation();
        editingHistorySessionId = entry.sessionId;
        renderSessionHistoryList();
      });
      actions.appendChild(rename);

      const del = document.createElement("button");
      del.type = "button";
      del.className = "session-history-item-delete";
      del.title = "Remove from history";
      del.disabled = state.isSending;
      del.setAttribute("aria-label", `Remove chat from history: ${displayTitle}`);
      del.textContent = "✕";
      del.addEventListener("click", (evt) => {
        evt.stopPropagation();
        removeSessionHistoryEntry(entry.sessionId);
      });
      actions.appendChild(del);
      item.appendChild(actions);

      item.addEventListener("click", () => switchToSession(entry.sessionId));
      item.addEventListener("keydown", (evt) => {
        if (evt.target !== item) return;
        if (evt.key === "Enter" || evt.key === " ") {
          evt.preventDefault();
          switchToSession(entry.sessionId);
        } else if (evt.key === "F2" && !state.isSending) {
          evt.preventDefault();
          editingHistorySessionId = entry.sessionId;
          renderSessionHistoryList();
        }
      });
      el.sessionHistoryList.appendChild(item);
    });
  }

  // Shared by switchToSession/restoreSessionOnLoad below: replays a saved
  // transcript (and any saved marker notes) into the (already-cleared)
  // chat view, then sets state.transcript and state.markers directly,
  // with ORIGINAL timestamps preserved, rather than letting addMessage's
  // own recordTranscript stamp each one with "now" (skipRecord=true on
  // every call below avoids double-appending).
  function replayTranscriptIntoView(transcript, markers = []) {
    const safeTranscript = Array.isArray(transcript) ? transcript : [];
    const safeMarkers = Array.isArray(markers)
      ? sortMarkersChronologically(markers.map(normalizeMarkerRecord).filter(Boolean))
      : [];
    if (safeTranscript.length === 0 && safeMarkers.length === 0) {
      state.markers = [];
      if (typeof renderMarkersTimeline === "function") renderMarkersTimeline();
      return;
    }

    el.emptyState.style.display = "none";
    state.transcript = safeTranscript.map((t) => copyTranscriptEntry(t, new Date(t.timestamp)));
    state.markers = safeMarkers;

    const timelineByPos = new Map();
    const messageByIdx = new Map();
    safeMarkers.forEach((marker) => {
      if (marker.anchorType === "message" && typeof marker.transcriptIndex === "number" && marker.transcriptIndex >= 0 && marker.transcriptIndex < safeTranscript.length) {
        if (!messageByIdx.has(marker.transcriptIndex)) messageByIdx.set(marker.transcriptIndex, []);
        messageByIdx.get(marker.transcriptIndex).push(marker);
      } else {
        const pos = Math.max(0, Math.min(safeTranscript.length, marker.afterTranscriptIndex));
        if (marker.anchorType === "message") {
          marker.anchorType = "timeline";
          marker.transcriptIndex = null;
          marker.afterTranscriptIndex = pos;
        }
        if (!timelineByPos.has(pos)) timelineByPos.set(pos, []);
        timelineByPos.get(pos).push(marker);
      }
    });

    (timelineByPos.get(0) || []).forEach((m) => insertTimelineMarkerInOrder(m, { skipScroll: true }));

    safeTranscript.forEach((turn, idx) => {
      const row = addMessage(turn.role, turn.text, {
        isMarkdown: turn.role === "agent" || turn.role === "user",
        attachmentNames: state.transcript[idx].attachments,
        skipRecord: true,
        transcriptIndex: idx,
        timestamp: turn.timestamp,
      });
      (messageByIdx.get(idx) || []).forEach((m) => insertMessageMarkerInOrder(row, m));
      (timelineByPos.get(idx + 1) || []).forEach((m) => insertTimelineMarkerInOrder(m, { skipScroll: true }));
    });

    if (typeof renderMarkersTimeline === "function") renderMarkersTimeline();
    // setSessionId (called just before this, by both callers) already set
    // the hover tooltip -- but from the EMPTY transcript at that point,
    // before this replay populated it. Refresh it now with the real one.
    el.sessionIdLabel.title = summarizeSessionForTooltip(state.transcript);
  }

  // Reopens a past chat: restores its session id (so new messages
  // continue that same server-side conversation) and replays its saved
  // transcript back into the chat view.
  function switchToSession(sessionId) {
    if (state.isSending) {
      toast("Wait for the current response to finish before switching chats.");
      return;
    }
    if (sessionId === state.sessionId) return;
    const entry = loadSessionHistory().find((s) => s.sessionId === sessionId);
    if (!entry) return;

    clearLocalChatState({ preserveDraftMarkers: true });
    const restoredCustom = normalizeCustomChatTitle(entry.customTitle);
    state.chatTitle = restoredCustom;
    state.chatTitleCustom = Boolean(restoredCustom);
    setSessionId(sessionId);
    setActivePipeline(entry.pipeline);
    replayTranscriptIntoView(entry.transcript || [], entry.markers || []);
    updateActiveChatTitleUi();
    renderSessionHistoryList();
  }

  // Called once at startup (see init() below) when a session id survived
  // a page reload (state.sessionId is restored from the small settings
  // blob, but the transcript itself never is -- that lives only in the
  // session-history store keyed by id). Mirrors switchToSession's replay
  // but without its "already on this session" early-return, since at
  // init time state.sessionId is already set to this same id (loadState()
  // merged it in before setSessionId is ever called).
  function restoreSessionOnLoad(sessionId) {
    const entry = loadSessionHistory().find((s) => s.sessionId === sessionId);
    const restoredCustom = entry ? normalizeCustomChatTitle(entry.customTitle) : "";
    state.chatTitle = restoredCustom;
    state.chatTitleCustom = Boolean(restoredCustom);
    setSessionId(sessionId);
    setActivePipeline(entry && entry.pipeline);
    if (entry) {
      replayTranscriptIntoView(entry.transcript || [], entry.markers || []);
    }
    updateActiveChatTitleUi();
    renderSessionHistoryList();
  }

  // "Clear chats older than 3 days" -- matches the server's own default
  // session-purge window (SESSIONMAXAGEDAYS). Removes matching entries
  // from the local history list and best-effort deletes them server-side
  // too, same "don't block on this" philosophy as newChat's old cleanup.
  function purgeOldSessions() {
    const cutoff = Date.now() - SESSION_PURGE_MAX_AGE_MS;
    const sessions = loadSessionHistory();
    const stale = sessions.filter((s) => s.lastActiveAt < cutoff && s.sessionId !== state.sessionId);
    if (stale.length === 0) {
      toast("No chats older than 3 days to clear.");
      return;
    }

    const staleIds = new Set(stale.map((s) => s.sessionId));
    saveSessionHistory(sessions.filter((s) => !staleIds.has(s.sessionId)));
    staleIds.forEach((sid) => deleteSessionAttachments(sid));
    renderSessionHistoryList();

    const baseUrl = currentBaseUrl();
    if (baseUrl) {
      stale.forEach((entry) => {
        fetch(`${baseUrl}/chat/${encodeURIComponent(entry.sessionId)}`, {
          method: "DELETE",
          headers: { ...authHeaders() },
        }).catch(() => {});
      });
    }
    toast(`Cleared ${stale.length} chat${stale.length === 1 ? "" : "s"} older than 3 days.`);
  }

  el.purgeOldSessionsBtn.addEventListener("click", purgeOldSessions);

  // Active chat title bar (inline manual title with auto-guess fallback)
  if (el.chatTitleForm && el.chatTitleInput) {
    const syncTitleDirtyState = () => {
      if (!el.chatTitleSaveBtn) return;
      const currentDraft = normalizeCustomChatTitle(el.chatTitleInput.value);
      const savedCustom = state.chatTitleCustom ? normalizeCustomChatTitle(state.chatTitle) : "";
      el.chatTitleSaveBtn.hidden = currentDraft === savedCustom;
    };

    el.chatTitleInput.addEventListener("input", syncTitleDirtyState);

    // IME-safe Enter-to-submit (Strategy 1: isComposing || keyCode === 229)
    el.chatTitleInput.addEventListener("keydown", (evt) => {
      if (evt.key === "Enter") {
        evt.preventDefault();
        if (evt.isComposing || evt.keyCode === 229) return;
        el.chatTitleForm.requestSubmit();
      } else if (evt.key === "Escape") {
        evt.preventDefault();
        el.chatTitleInput.value = state.chatTitleCustom ? state.chatTitle : "";
        if (el.chatTitleSaveBtn) el.chatTitleSaveBtn.hidden = true;
        el.chatTitleInput.blur();
      }
    });

    el.chatTitleForm.addEventListener("submit", (evt) => {
      evt.preventDefault();
      const draft = normalizeCustomChatTitle(el.chatTitleInput.value);
      const prevCustom = state.chatTitleCustom ? normalizeCustomChatTitle(state.chatTitle) : "";
      if (draft === prevCustom) {
        if (el.chatTitleSaveBtn) el.chatTitleSaveBtn.hidden = true;
        el.chatTitleInput.blur();
        return;
      }
      const res = setSessionHistoryTitle(state.sessionId, draft);
      if (el.chatTitleSaveBtn) el.chatTitleSaveBtn.hidden = true;
      el.chatTitleInput.blur();
      toast(res.isCustom ? "Chat title updated." : "Chat title reset to auto-generated.");
    });

    el.chatTitleInput.addEventListener("blur", (evt) => {
      // If user clicked the Save or Reset button, let that handler run instead of reverting.
      if (evt.relatedTarget === el.chatTitleSaveBtn || evt.relatedTarget === el.chatTitleResetBtn) {
        return;
      }
      const draft = normalizeCustomChatTitle(el.chatTitleInput.value);
      const prevCustom = state.chatTitleCustom ? normalizeCustomChatTitle(state.chatTitle) : "";
      if (draft !== prevCustom) {
        const res = setSessionHistoryTitle(state.sessionId, draft);
        toast(res.isCustom ? "Chat title updated." : "Chat title reset to auto-generated.");
      }
      if (el.chatTitleSaveBtn) el.chatTitleSaveBtn.hidden = true;
    });

    if (el.chatTitleResetBtn) {
      el.chatTitleResetBtn.addEventListener("click", () => {
        setSessionHistoryTitle(state.sessionId, "");
        toast("Chat title reset to auto-generated.");
        el.chatTitleInput.focus();
      });
    }
  }

  // ---------------------------------------------------------------
  // Markdown-lite rendering (no external dependency)
  // ---------------------------------------------------------------
  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function setSanitizedDiagramLabel(elTarget, rawHtml) {
    elTarget.replaceChildren();
    if (!rawHtml) return;
    const allowedTags = new Set(["B", "STRONG", "I", "EM", "BR", "SPAN"]);
    try {
      const parsed = new DOMParser().parseFromString(String(rawHtml), "text/html");
      const copyNodes = (srcParent, dstParent) => {
        srcParent.childNodes.forEach((node) => {
          if (node.nodeType === 3) {
            dstParent.appendChild(document.createTextNode(node.nodeValue || ""));
          } else if (node.nodeType === 1) {
            if (allowedTags.has(node.tagName)) {
              const clean = document.createElement(node.tagName.toLowerCase());
              copyNodes(node, clean);
              dstParent.appendChild(clean);
            } else {
              copyNodes(node, dstParent);
            }
          }
        });
      };
      copyNodes(parsed.body, elTarget);
    } catch {
      elTarget.textContent = String(rawHtml).replace(/<[^>]*>/g, "");
    }
  }

  function renderInline(text) {
    // Pull out backslash-escaped literals FIRST (e.g. a user typed a
    // literal "*" in the composer, which richTextToMarkdown below escapes
    // as "\*" so it round-trips as a literal character instead of being
    // misread as bold/italic syntax here) -- placeholders survive
    // escapeHtml and the markdown regexes below unaffected (neither
    // control characters nor digits match any of them), then get
    // restored as literal (HTML-escaped) text at the very end.
    const escapes = [];
    const withPlaceholders = text.replace(/\\([*_`\\])/g, (_m, ch) => {
      escapes.push(ch);
      return `\u0000${escapes.length - 1}\u0000`;
    });

    let out = escapeHtml(withPlaceholders);
    // Links: [text](url) -- escaped url's quotes already neutralized by escapeHtml above.
    out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    // Inline code.
    out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
    // Bold then italic (order matters so **x** isn't eaten by the italic rule first).
    out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    out = out.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");

    out = out.replace(/\u0000(\d+)\u0000/g, (_m, i) => escapeHtml(escapes[Number(i)]));
    return out;
  }

  // GFM pipe table helpers -- shared by the header/separator/body row
  // handling in renderMarkdownLite below.
  function splitTableRow(line) {
    let cells = line.split("|");
    // Drop one leading/trailing empty cell from the row's optional outer pipes.
    if (cells.length && cells[0].trim() === "") cells = cells.slice(1);
    if (cells.length && cells[cells.length - 1].trim() === "") cells = cells.slice(0, -1);
    return cells.map((c) => c.trim());
  }

  function isTableSeparatorRow(line) {
    if (!/\|/.test(line)) return false;
    const cells = splitTableRow(line);
    return cells.length > 0 && cells.every((c) => /^:?-+:?$/.test(c));
  }

  const CHART_PALETTE = [
    "#2563eb", "#0f766e", "#d97706", "#7c3aed", "#dc2626", "#0284c7", "#059669", "#db2777",
  ];
  let inlineVisualSeq = 0;

  // neuro-san doubles every brace in the chat history it replays to the
  // model, and the model sometimes copies that into the chart it writes next.
  // Only used once the source has failed to parse, since "}}" is also how
  // valid nested JSON ends. Doubling can cover every brace or just the
  // outermost pair, so both are tried.
  function parseChartJson(source) {
    const text = source.trim();
    const candidates = [text, text.replace(/\{\{/g, "{").replace(/\}\}/g, "}")];
    if (/^\{\s*\{[^]*\}\s*\}$/.test(text)) candidates.push(text.slice(1, -1));
    for (const candidate of candidates) {
      try {
        return JSON.parse(candidate);
      } catch {
        // Try the next reading.
      }
    }
    throw new SyntaxError("Invalid chart JSON");
  }

  function renderChartBlock(source) {
    let chart;
    try {
      chart = parseChartJson(source);
    } catch {
      return `<div class="chart-error">Invalid chart JSON; showing the source instead.</div><pre><code>${escapeHtml(source)}</code></pre>`;
    }

    if (!chart || typeof chart !== "object" || Array.isArray(chart)) {
      return `<div class="chart-error">Chart data must be a JSON object; showing the source instead.</div><pre><code>${escapeHtml(source)}</code></pre>`;
    }

    const title = typeof chart.title === "string" && chart.title.trim()
      ? chart.title.trim()
      : "Chart";
    const safeText = (value) => escapeHtml(String(value));
    const safeColor = (value, fallback) => {
      if (typeof value !== "string") return fallback;
      const color = value.trim();
      return /^#(?:[\da-f]{3,4}|[\da-f]{6}|[\da-f]{8})$/i.test(color) ||
        /^(?:aqua|black|blue|fuchsia|gray|green|grey|lime|maroon|navy|olive|orange|purple|red|rebeccapurple|silver|teal|transparent|white|yellow)$/i.test(color)
        ? color
        : fallback;
    };
    const numberText = (value) => new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value);
    const uid = `iv${++inlineVisualSeq}`;
    const trunc = (str, n) => {
      const s = String(str ?? "");
      return s.length > n ? `${s.slice(0, Math.max(1, n - 1))}…` : s;
    };
    const wrapLines = (str, maxChars, maxLines = 3) => {
      const words = String(str ?? "").trim().split(/\s+/).filter(Boolean);
      const out = [];
      let cur = "";
      for (const w of words) {
        const next = cur ? `${cur} ${w}` : w;
        if (next.length <= maxChars) {
          cur = next;
        } else if (!cur) {
          cur = trunc(w, maxChars);
        } else if (out.length < maxLines - 1) {
          out.push(cur);
          cur = trunc(w, maxChars);
        } else {
          // Out of lines: say so, rather than dropping the remaining words.
          cur = `${cur.slice(0, Math.max(1, maxChars - 1))}…`;
          break;
        }
      }
      return [...out, cur];
    };
    // Estimated drawn width: there is no layout here to measure with.
    const textWidth = (str, size = 11) => String(str ?? "").length * size * 0.58;
    const widest = (texts, size) => Math.max(0, ...texts.map((t) => textWidth(t, size)));
    // Outlines text in the page color, so a line passing behind it stays legible.
    const HALO = 'paint-order="stroke" stroke="var(--bg, #ffffff)" stroke-width="3" stroke-linejoin="round"';
    const stackedText = (lines, x, y, lineH, attrs) =>
      lines.map((line, i) => `<text x="${x}" y="${y + i * lineH}" ${attrs}>${safeText(line)}</text>`).join("");
    // Labels under a vertical chart: up to three lines each, or slanted when the columns are very narrow.
    const categoryLabel = (label, x, y, band) => {
      // Letters differ a lot in width, so look for the longest line length that really fits.
      const glyphs = (line) => [...line].reduce((sum, ch) =>
        sum + (/[iljtfrI.,:;'|()\s-]/.test(ch) ? 0.36 : /[mwMW@%&]/.test(ch) ? 0.9 : /[A-Z]/.test(ch) ? 0.7 : 0.6), 0) * 11;
      let chars = Math.floor(band / 4.5);
      while (chars > 6 && wrapLines(label, chars, 3).some((line) => glyphs(line) > band - 4)) chars -= 1;
      const tip = `<title>${safeText(label)}</title>`;
      return chars >= 6 && band >= 40
        ? `<g>${tip}${stackedText(wrapLines(label, chars, 3), x, y, 13, 'text-anchor="middle" class="chart-axis-label"')}</g>`
        : `<text x="${x}" y="${y - 6}" text-anchor="end" transform="rotate(-45 ${x} ${y - 6})" class="chart-axis-label">${tip}${safeText(trunc(label, 12))}</text>`;
    };
    // Values over vertical bars stand upright when they are wider than their slot.
    const barValue = (x, y, text, upright, attrs = "") => upright
      ? `<text x="${x + 3.5}" y="${y}" transform="rotate(-90 ${x + 3.5} ${y})" class="chart-value" ${attrs} ${HALO}>${safeText(text)}</text>`
      : `<text x="${x}" y="${y}" text-anchor="middle" class="chart-value" ${attrs} ${HALO}>${safeText(text)}</text>`;
    const svg = (width, height, content, note = "") => {
      const noteHtml = note ? `<div class="markdown-chart-note">${safeText(note)}</div>` : "";
      return (
        `<figure class="markdown-chart" data-chart-type="${safeText(chart.type || "chart")}" data-chart-title="${safeText(title)}">` +
        `<div class="markdown-chart-header"><figcaption>${safeText(title)}</figcaption>` +
        `<div class="markdown-chart-actions">` +
        `<button type="button" class="visual-action-btn" data-visual-action="expand" title="Expand visual">Expand</button>` +
        `<button type="button" class="visual-action-btn" data-visual-action="export" title="Export as PNG">PNG</button>` +
        `</div></div>` +
        `<div class="markdown-chart-body"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${width} ${height}" role="img"><title>${safeText(title)}</title>${content}</svg></div>` +
        `${noteHtml}</figure>`
      );
    };
    const fallback = (reason) =>
      `<div class="chart-error">${reason}; showing the source instead.</div><pre><code>${escapeHtml(source)}</code></pre>`;

    // -------------------------------------------------------------
    // 0. Live Session Artifact Embed (cloudarch, visio, project plan,
    //    PERT/CPM PNG, process swimlane, design flow, FinOps/ITSM/EA
    //    executive charts -- hydrated asynchronously after mount)
    // -------------------------------------------------------------
    const ALLOWED_INLINE_ARTIFACTS = new Set([
      ...Object.keys(DIAGRAM_META),
      "process",
      "design",
      "itsm",
      "finops",
      "finops_assessment",
      "itsm_maturity",
      "smm",
      "itsm_assessment",
      "c2m2",
      "c2m2_maturity",
      "c2m2_assessment",
      "cyber_c2m2",
      "nist_csf",
      "nist_csf_2",
      "nist_csf_2_0",
      "nist_csf_maturity",
      "csf",
      "csf_2",
      "nist_csf_assessment",
      "enterprise_architecture",
      "ea",
      "togaf",
    ]);

    if (chart.type === "artifact") {
      const artifactName = typeof chart.artifact === "string" ? chart.artifact.trim() : "";
      if (!artifactName || !ALLOWED_INLINE_ARTIFACTS.has(artifactName)) {
        return fallback("Artifact embed requires a supported 'artifact' name (e.g. cloudarch, process, design, itsm, finops, itsm_maturity, c2m2, nist_csf, enterprise_architecture)");
      }
      const view = typeof chart.view === "string" ? chart.view.trim() : "default";
      const isDiagramTabArtifact = Object.prototype.hasOwnProperty.call(DIAGRAM_META, artifactName);
      const openTabBtn = isDiagramTabArtifact
        ? `<button type="button" class="visual-action-btn" data-visual-action="open-tab" data-diagram-name="${safeText(artifactName)}" title="Open in Diagrams tab">Diagrams Tab</button>`
        : "";
      return (
        `<figure class="markdown-chart markdown-artifact-embed" data-chart-type="artifact" data-artifact="${safeText(artifactName)}" data-view="${safeText(view)}" data-chart-title="${safeText(title)}">` +
        `<div class="markdown-chart-header"><figcaption>${safeText(title)}</figcaption>` +
        `<div class="markdown-chart-actions">` +
        openTabBtn +
        `<button type="button" class="visual-action-btn" data-visual-action="refresh" title="Reload from backend">Refresh</button>` +
        `<button type="button" class="visual-action-btn" data-visual-action="expand" title="Expand visual">Expand</button>` +
        `<button type="button" class="visual-action-btn" data-visual-action="export" title="Export as PNG">PNG</button>` +
        `</div></div>` +
        `<div class="markdown-chart-body"><div class="markdown-chart-status">Loading ${safeText(artifactName)} visual from session…</div></div>` +
        `</figure>`
      );
    }

    // -------------------------------------------------------------
    // 1. Bar & Line (Single-series OR Multi-series grouped / horizontal)
    // -------------------------------------------------------------
    if (chart.type === "bar" || chart.type === "line") {
      const unit = typeof chart.unit === "string" ? chart.unit : "";
      const hasMultiSeries = Array.isArray(chart.series) && chart.series.length > 0 && Array.isArray(chart.categories) && chart.categories.length > 0;

      if (hasMultiSeries) {
        const categories = chart.categories.slice(0, 24).map(String);
        const series = chart.series.slice(0, 6).filter((s) => s && Array.isArray(s.values) && s.values.length === categories.length);
        if (!series.length || series.some((s) => s.values.some((v) => typeof v !== "number" || !Number.isFinite(v)))) {
          return fallback("Multi-series bar/line charts need categories and matching numeric series values");
        }
        const allVals = series.flatMap((s) => s.values);
        const bench = typeof chart.benchmark === "number" && Number.isFinite(chart.benchmark) ? chart.benchmark : null;
        if (bench !== null) allVals.push(bench);
        let minValue = chart.min !== undefined && Number.isFinite(chart.min)
          ? chart.min : (chart.type === "bar" ? Math.min(0, ...allVals) : Math.min(...allVals));
        let maxValue = chart.max !== undefined && Number.isFinite(chart.max)
          ? chart.max : (chart.type === "bar" ? Math.max(0, ...allVals) : Math.max(...allVals));
        if (minValue > maxValue) {
          const tmpV = minValue; minValue = maxValue; maxValue = tmpV;
        }
        if (minValue === maxValue) { minValue -= 1; maxValue += 1; }

        const legendItems = series.map((s, idx) => {
          const color = safeColor(s.color, CHART_PALETTE[idx % CHART_PALETTE.length]);
          return { name: String(s.name || `Series ${idx + 1}`), color };
        });
        if (bench !== null) {
          legendItems.push({ name: String(chart.benchmarkLabel || `Benchmark (${numberText(bench)}${unit})`), color: "#dc2626", dashed: true });
        }
        const renderWrappedLegend = (items, startX, maxW, startY = 10) => {
          const colW = Math.max(128, Math.min(210, widest(items.map((it) => trunc(it.name, 28))) + 30));
          const perRow = Math.max(1, Math.floor((maxW - startX) / colW));
          const rowsCount = Math.ceil(items.length / perRow);
          const markup = items.map((it, idx) => {
            const col = idx % perRow;
            const row = Math.floor(idx / perRow);
            const lx = startX + col * colW;
            const ly = startY + row * 18;
            const sw = it.dashed
              ? `<line x1="${lx}" y1="${ly + 5}" x2="${lx + 14}" y2="${ly + 5}" stroke="${it.color}" stroke-width="2" stroke-dasharray="4,2"/>`
              : `<rect x="${lx}" y="${ly}" width="10" height="10" rx="2" fill="${it.color}"/>`;
            return `${sw}<text x="${lx + 16}" y="${ly + 9}" class="chart-legend-text">${safeText(trunc(it.name, 28))}</text>`;
          }).join("");
          return { markup, height: rowsCount * 18 + 8 };
        };
        const clampedZero = Math.min(maxValue, Math.max(minValue, 0));

        if (chart.type === "bar" && chart.horizontal) {
          const left = 168;
          const right = Math.max(54, widest(series.flatMap((s) => s.values.map((v) => `${numberText(v)}${unit}`)), 10) + 14);
          const width = 680;
          const legendRes = renderWrappedLegend(legendItems, left, width - 16, 8);
          const top = Math.max(34, legendRes.height + 10);
          const bottom = 36;
          const rowH = Math.max(26, series.length * 14 + 14);
          const height = top + categories.length * rowH + bottom;
          const plotW = width - left - right;
          const xOf = (v) => left + ((v - minValue) / (maxValue - minValue)) * plotW;
          const legendSvg = legendRes.markup;
          let grid = "";
          for (let g = 0; g <= 4; g += 1) {
            const gv = minValue + (g / 4) * (maxValue - minValue);
            const gx = xOf(gv);
            grid += `<line x1="${gx}" y1="${top}" x2="${gx}" y2="${height - bottom}" class="chart-gridline"/>` +
              `<text x="${gx}" y="${height - bottom + 15}" text-anchor="middle" class="chart-axis-label">${safeText(numberText(gv))}${safeText(unit)}</text>`;
          }
          let valuesSvg = "";
          const barsSvg = categories.map((cat, cIdx) => {
            const rowY = top + cIdx * rowH;
            const barH = Math.max(8, Math.min(14, (rowH - 10) / series.length));
            const catLines = wrapLines(cat, 24, 2);
            const label = `<g><title>${safeText(cat)}</title>${stackedText(catLines, left - 8, rowY + rowH / 2 + 4 - (catLines.length - 1) * 6, 12, 'text-anchor="end" class="chart-axis-label"')}</g>`;
            const rects = series.map((s, sIdx) => {
              const val = s.values[cIdx];
              const x0 = xOf(clampedZero);
              const x1 = xOf(val);
              const bx = Math.min(x0, x1);
              const bw = Math.max(2, Math.abs(x1 - x0));
              const by = rowY + 5 + sIdx * (barH + 2);
              const color = legendItems[sIdx].color;
              valuesSvg += `<text x="${bx + bw + 4}" y="${by + barH - 2}" class="chart-value" ${HALO}>${numberText(val)}${safeText(unit)}</text>`;
              return `<rect x="${bx}" y="${by}" width="${bw}" height="${barH}" rx="2" fill="${color}"><title>${safeText(cat)} — ${safeText(legendItems[sIdx].name)}: ${numberText(val)}${safeText(unit)}</title></rect>`;
            }).join("");
            return label + rects;
          }).join("");
          const benchSvg = bench !== null
            ? `<line x1="${xOf(bench)}" y1="${top}" x2="${xOf(bench)}" y2="${height - bottom}" stroke="#dc2626" stroke-width="1.8" stroke-dasharray="5,3"/>`
            : "";
          return svg(width, height, `${legendSvg}${grid}${barsSvg}${benchSvg}${valuesSvg}`);
        }

        // Vertical grouped bar or multi-series line
        const width = 680;
        const gridTexts = [0, 1, 2, 3, 4].map((g) => `${numberText(minValue + (g / 4) * (maxValue - minValue))}${unit}`);
        const left = Math.max(56, widest(gridTexts) + 14);
        const right = 20;
        const band = (width - left - right) / categories.length;
        const barW = Math.max(8, Math.min(34, (band * 0.76) / series.length - 2));
        const valueW = widest(series.flatMap((s) => s.values.map(numberText)), 10);
        const upright = chart.type === "bar" && valueW > barW + 4;
        const legendRes = renderWrappedLegend(legendItems, left, width - right, 10);
        const top = Math.max(42, legendRes.height + 14) + (upright ? valueW : 0);
        const slanted = band < 40;
        const bottom = slanted ? 80 : 68;
        const height = 318 + top + (slanted ? 12 : 0);
        const plotW = width - left - right;
        const plotH = height - top - bottom;
        const yOf = (v) => top + ((maxValue - v) / (maxValue - minValue)) * plotH;
        const legendSvg = legendRes.markup;
        let grid = "";
        for (let g = 0; g <= 4; g += 1) {
          const gv = minValue + (g / 4) * (maxValue - minValue);
          const gy = yOf(gv);
          grid += `<line x1="${left}" y1="${gy}" x2="${width - right}" y2="${gy}" class="chart-gridline"/>` +
            `<text x="${left - 6}" y="${gy + 4}" text-anchor="end" class="chart-axis-label">${safeText(gridTexts[g])}</text>`;
        }
        const axes = `<path d="M${left} ${top}V${top + plotH}H${width - right}" fill="none" stroke="var(--text-muted, #64748b)" stroke-width="1"/>`;
        const catLabels = categories.map((cat, idx) => {
          const lx = left + (idx + 0.5) * band;
          return categoryLabel(cat, lx, top + plotH + 20, band);
        }).join("");
        const benchSvg = bench !== null
          ? `<line x1="${left}" y1="${yOf(bench)}" x2="${width - right}" y2="${yOf(bench)}" stroke="#dc2626" stroke-width="1.8" stroke-dasharray="5,3"/>`
          : "";

        if (chart.type === "bar") {
          let valuesSvg = "";
          const baseline = yOf(clampedZero);
          const bars = categories.map((cat, cIdx) => {
            const gx = left + cIdx * band + (band - (barW + 2) * series.length) / 2;
            return series.map((s, sIdx) => {
              const val = s.values[cIdx];
              const vy = yOf(val);
              const by = Math.min(vy, baseline);
              const bh = Math.max(1, Math.abs(baseline - vy));
              const bx = gx + sIdx * (barW + 2);
              const color = legendItems[sIdx].color;
              valuesSvg += barValue(bx + barW / 2, by - 4, numberText(val), upright);
              return `<rect x="${bx}" y="${by}" width="${barW}" height="${bh}" rx="2" fill="${color}"><title>${safeText(cat)} — ${safeText(legendItems[sIdx].name)}: ${numberText(val)}${safeText(unit)}</title></rect>`;
            }).join("");
          }).join("");
          return svg(width, height, `${legendSvg}${grid}${axes}${bars}${benchSvg}${valuesSvg}${catLabels}`);
        }

        const xOf = (idx) => left + (categories.length === 1 ? plotW / 2 : (idx + 0.5) * band);
        // Where lines meet, their values take turns above and below the points.
        const pointValues = categories.map((_, idx) => {
          const taken = [];
          return series.map((s) => s.values[idx]).sort((a, b) => b - a).map((v) => {
            const spots = [-8, 17, -20, 29, -32, 41].map((dy) => yOf(v) + dy);
            const ty = spots.find((y) => y < top + plotH + 4 && taken.every((o) => Math.abs(o - y) >= 11)) ?? spots[0];
            taken.push(ty);
            return `<text x="${xOf(idx)}" y="${ty}" text-anchor="middle" class="chart-value" ${HALO}>${numberText(v)}</text>`;
          }).join("");
        }).join("");
        const linesSvg = series.map((s, sIdx) => {
          const color = legendItems[sIdx].color;
          const pts = s.values.map((v, idx) => `${xOf(idx)},${yOf(v)}`).join(" ");
          const dots = s.values.map((v, idx) =>
            `<circle cx="${xOf(idx)}" cy="${yOf(v)}" r="4" fill="${color}"><title>${safeText(categories[idx])} — ${safeText(legendItems[sIdx].name)}: ${numberText(v)}${safeText(unit)}</title></circle>`
          ).join("");
          return `<polyline points="${pts}" fill="none" stroke="${color}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>${dots}`;
        }).join("");
        return svg(width, height, `${legendSvg}${grid}${axes}${linesSvg}${benchSvg}${pointValues}${catLabels}`);
      }

      // Single-series bar / line (fully backward-compatible)
      const points = chart.data;
      if (!Array.isArray(points) || points.length < 1 || points.length > 24 ||
          points.some((point) => !point || (typeof point.label !== "string" && typeof point.label !== "number") ||
            typeof point.value !== "number" || !Number.isFinite(point.value))) {
        return fallback("Bar and line charts need 1–24 {label, value} data points");
      }

      const bench = typeof chart.benchmark === "number" && Number.isFinite(chart.benchmark) ? chart.benchmark : null;
      const values = points.map((point) => point.value);
      if (bench !== null) values.push(bench);
      let minValue = chart.min !== undefined && Number.isFinite(chart.min)
        ? chart.min : (chart.type === "bar" ? Math.min(0, ...values) : Math.min(...values));
      let maxValue = chart.max !== undefined && Number.isFinite(chart.max)
        ? chart.max : (chart.type === "bar" ? Math.max(0, ...values) : Math.max(...values));
      if (minValue > maxValue) {
        const tmpV = minValue; minValue = maxValue; maxValue = tmpV;
      }
      if (minValue === maxValue) { minValue -= 1; maxValue += 1; }
      const clampedZeroSingle = Math.min(maxValue, Math.max(minValue, 0));

      if (chart.type === "bar" && chart.horizontal) {
        const width = 660;
        const left = 172;
        const right = Math.max(54, widest(points.map((point) => `${numberText(point.value)}${unit}`), 10) + 14);
        const top = 24;
        const bottom = 36;
        const rowH = 30;
        const height = top + points.length * rowH + bottom;
        const plotW = width - left - right;
        const xOf = (v) => left + ((v - minValue) / (maxValue - minValue)) * plotW;
        const base = xOf(clampedZeroSingle);
        let valuesSvg = "";
        const rows = points.map((point, idx) => {
          const y0 = top + idx * rowH;
          const x1 = xOf(point.value);
          const bx = Math.min(base, x1);
          const bw = Math.max(2, Math.abs(x1 - base));
          const fill = safeColor(point.color, "#2563eb");
          const nameLines = wrapLines(point.label, 24, 2);
          valuesSvg += `<text x="${bx + bw + 6}" y="${y0 + 18}" class="chart-value" ${HALO}>${numberText(point.value)}${safeText(unit)}</text>`;
          return `<g><title>${safeText(point.label)}</title>${stackedText(nameLines, left - 8, y0 + 18 - (nameLines.length - 1) * 6, 12, 'text-anchor="end" class="chart-axis-label"')}</g>` +
            `<rect x="${bx}" y="${y0 + 5}" width="${bw}" height="18" rx="3" fill="${fill}"><title>${safeText(point.label)}: ${numberText(point.value)}${safeText(unit)}</title></rect>`;
        }).join("");
        const benchLine = bench !== null
          ? `<line x1="${xOf(bench)}" y1="${top}" x2="${xOf(bench)}" y2="${height - bottom}" stroke="#dc2626" stroke-width="1.8" stroke-dasharray="5,3"/>`
          : "";
        return svg(width, height, `${rows}${benchLine}${valuesSvg}`);
      }

      const width = 640;
      const isLine = chart.type === "line";
      const valueTexts = points.map((point) => `${numberText(point.value)}${unit}`);
      const gridValues = [0, 1, 2, 3, 4].map((g) => minValue + (g / 4) * (maxValue - minValue));
      const left = isLine ? Math.max(54, widest(gridValues.map((v) => `${numberText(v)}${unit}`)) + 14) : 54;
      const right = isLine ? 34 : 18;
      const slot = (width - left - right) / (isLine ? Math.max(1, points.length - 1) : points.length);
      const upright = widest(valueTexts, 10) > slot - 2;
      const headroom = upright ? widest(valueTexts, 10) : 0;
      const slanted = slot < 40;
      const top = 38 + headroom;
      const height = 340 + headroom + (slanted ? 14 : 0);
      const bottom = slanted ? 78 : 64;
      const plotWidth = width - left - right;
      const plotHeight = height - top - bottom;
      const y = (value) => top + ((maxValue - value) / (maxValue - minValue)) * plotHeight;
      const x = (index) => left + (points.length === 1 ? plotWidth / 2 : (index / (points.length - 1)) * plotWidth);
      const axes = `<path d="M${left} ${top}V${top + plotHeight}H${width - right}" fill="none" stroke="var(--text-muted, #64748b)" stroke-width="1"/>`;
      const labels = points.map((point, index) => {
        const labelX = chart.type === "line"
          ? x(index)
          : (points.length === 1 ? left + plotWidth / 2 : left + (index + 0.5) * (plotWidth / points.length));
        const label = String(point.label);
        return categoryLabel(label, labelX, top + plotHeight + 20, Math.min(slot, 110));
      }).join("");
      const benchLine = bench !== null
        ? `<line x1="${left}" y1="${y(bench)}" x2="${width - right}" y2="${y(bench)}" stroke="#dc2626" stroke-width="1.8" stroke-dasharray="5,3"/>`
        : "";

      if (chart.type === "bar") {
        const band = plotWidth / points.length;
        const barWidth = Math.min(42, band * 0.68);
        const baseline = y(clampedZeroSingle);
        let valuesSvg = "";
        const bars = points.map((point, index) => {
          const valueY = y(point.value);
          const barY = Math.min(valueY, baseline);
          const barHeight = Math.max(1, Math.abs(baseline - valueY));
          const barX = left + index * band + (band - barWidth) / 2;
          const fill = safeColor(point.color, "#2563eb");
          valuesSvg += barValue(barX + barWidth / 2, barY - 5, valueTexts[index], upright);
          return `<rect x="${barX}" y="${barY}" width="${barWidth}" height="${barHeight}" rx="3" fill="${fill}"><title>${safeText(point.label)}: ${numberText(point.value)}${safeText(unit)}</title></rect>`;
        }).join("");
        return svg(width, height, `${axes}${bars}${benchLine}${valuesSvg}${labels}`);
      }

      const linePoints = points.map((point, index) => `${x(index)},${y(point.value)}`).join(" ");
      const dots = points.map((point, index) =>
        `<circle cx="${x(index)}" cy="${y(point.value)}" r="4" fill="#2563eb"><title>${safeText(point.label)}: ${numberText(point.value)}${safeText(unit)}</title></circle>`
      ).join("");
      const grid = gridValues.map((v) =>
        `<line x1="${left}" y1="${y(v)}" x2="${width - right}" y2="${y(v)}" class="chart-gridline"/>` +
        `<text x="${left - 6}" y="${y(v) + 4}" text-anchor="end" class="chart-axis-label">${safeText(numberText(v))}${safeText(unit)}</text>`).join("");
      const pointValues = points.map((point, index) => barValue(x(index), y(point.value) - 9, valueTexts[index], upright)).join("");
      return svg(width, height, `${grid}${axes}<polyline points="${linePoints}" fill="none" stroke="#2563eb" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>${dots}${benchLine}${pointValues}${labels}`);
    }

    // -------------------------------------------------------------
    // 2. Heatmap (Blue gradient OR Executive RAG / Confidence scale)
    // -------------------------------------------------------------
    if (chart.type === "heatmap") {
      const { rows, columns, values } = chart;
      if (!Array.isArray(rows) || !Array.isArray(columns) || !Array.isArray(values) ||
          rows.length < 1 || columns.length < 1 || rows.length > 24 || columns.length > 20 ||
          values.length !== rows.length ||
          rows.some((row) => typeof row !== "string") ||
          columns.some((column) => typeof column !== "string") ||
          values.some((row) => !Array.isArray(row) || row.length !== columns.length ||
            row.some((value) => value !== null && (typeof value !== "number" || !Number.isFinite(value)))) ||
          !values.flat().some((value) => value !== null)) {
        return fallback("Heatmaps need 1–24 row labels, 1–20 column labels, and a matching numeric values matrix");
      }

      const colorScale = typeof chart.colorScale === "string" ? chart.colorScale.toLowerCase() : "blue";
      const cellLabels = Array.isArray(chart.cellLabels) ? chart.cellLabels : null;
      const cellText = (rowIndex, columnIndex) => {
        const value = values[rowIndex][columnIndex];
        return cellLabels && Array.isArray(cellLabels[rowIndex]) && cellLabels[rowIndex][columnIndex] != null
          ? String(cellLabels[rowIndex][columnIndex])
          : value === null ? "—" : numberText(value);
      };
      const longestCell = widest(values.flatMap((row, r) => row.map((_, c) => cellText(r, c))), 10.5) + 12;
      const cellWidth = Math.max(54, Math.min(86, Math.floor(460 / columns.length)), Math.min(124, Math.ceil(longestCell), Math.floor(900 / columns.length)));
      const cellHeight = 34;
      // Narrow heatmaps have room for longer row labels.
      const maxRowLabel = columns.length <= 4 ? 40 : 24;
      const longestRowLabel = Math.max(...rows.map((row) => Math.min(row.length, maxRowLabel)));
      const left = Math.max(166, Math.ceil(longestRowLabel * 6.6) + 16);
      const top = 56;
      const legendH = colorScale === "rag" || colorScale === "confidence" ? 28 : 0;
      const height = top + rows.length * cellHeight + 24 + legendH;
      const flatValues = values.flat().filter((value) => value !== null);
      const minValue = Math.min(...flatValues);
      const maxValue = Math.max(...flatValues);
      const lowThresh = chart.thresholds && Number.isFinite(chart.thresholds.low) ? chart.thresholds.low : 2.3;
      const highThresh = chart.thresholds && Number.isFinite(chart.thresholds.high) ? chart.thresholds.high : 3.0;

      const legendNames = Array.isArray(chart.legendLabels) && chart.legendLabels.length >= 3
        ? chart.legendLabels.map(String)
        : ["Critical Gap", "Developing", "Defined+"];
      const legendTexts = colorScale === "rag"
        ? [`<${lowThresh} ${legendNames[0]}`, `${lowThresh}–<${highThresh} ${legendNames[1]}`, `≥${highThresh} ${legendNames[2]}`]
        : colorScale === "confidence" ? ["Low (<55%)", "Medium (55–79%)", "High (≥80%)"] : [];
      let legendX = 16;
      const legend = legendTexts.map((text, index) => {
        const x = legendX;
        legendX += 14 + textWidth(text) + 22;
        return `<rect x="${x}" y="${height - 18}" width="10" height="10" rx="2" fill="${["#dc2626", "#d97706", "#16a34a"][index]}"/><text x="${x + 14}" y="${height - 9}" class="chart-legend-text">${safeText(text)}</text>`;
      }).join("");
      const width = Math.ceil(Math.max(left + columns.length * cellWidth + 20, legend ? Math.max(420, legendX) : 0));

      const cellStyle = (value) => {
        if (value === null) return { fill: "#94a3b8", text: "#ffffff" }; // not rated: no level's color
        if (colorScale === "rag") {
          if (value < lowThresh) return { fill: "#dc2626", text: "#ffffff" };
          if (value < highThresh) return { fill: "#d97706", text: "#ffffff" };
          return { fill: "#16a34a", text: "#ffffff" };
        }
        if (colorScale === "confidence") {
          if (value < 55) return { fill: "#dc2626", text: "#ffffff" };
          if (value < 80) return { fill: "#d97706", text: "#ffffff" };
          return { fill: "#16a34a", text: "#ffffff" };
        }
        const ratio = maxValue === minValue ? 0.5 : (value - minValue) / (maxValue - minValue);
        const red = Math.round(239 - ratio * 177);
        const green = Math.round(246 - ratio * 154);
        const blue = Math.round(255 - ratio * 45);
        return { fill: `rgb(${red},${green},${blue})`, text: ratio > 0.58 ? "#fff" : "#172554" };
      };

      // The palest blue is the page's own color, so those cells need an edge.
      const cellOutline = colorScale === "rag" || colorScale === "confidence" ? "" : ' stroke="var(--chart-grid, #a3aabd)"';
      const cells = values.map((row, rowIndex) => row.map((value, columnIndex) => {
        const { fill, text: textFill } = cellStyle(value);
        const cellX = left + columnIndex * cellWidth;
        const cellY = top + rowIndex * cellHeight;
        const customText = cellText(rowIndex, columnIndex);
        return `<rect x="${cellX}" y="${cellY}" width="${cellWidth - 3}" height="${cellHeight - 3}" rx="4" fill="${fill}"${cellOutline}><title>${safeText(rows[rowIndex])}, ${safeText(columns[columnIndex])}: ${safeText(customText)}</title></rect>` +
          `<text x="${cellX + (cellWidth - 3) / 2}" y="${cellY + 20}" text-anchor="middle" fill="${textFill}" font-size="10.5" font-weight="600">${safeText(trunc(customText, Math.floor((cellWidth - 7) / 6)))}</text>`;
      }).join("")).join("");
      const columnLabels = columns.map((column, index) => {
        const lines = wrapLines(column, Math.floor((cellWidth - 1) / 5.9), 3);
        return `<g><title>${safeText(column)}</title>${stackedText(lines, left + index * cellWidth + (cellWidth - 3) / 2, top - 12 - (lines.length - 1) * 13, 13, 'text-anchor="middle" class="chart-axis-label"')}</g>`;
      }).join("");
      const rowLabels = rows.map((row, index) =>
        `<text x="${left - 10}" y="${top + index * cellHeight + 21}" text-anchor="end" class="chart-axis-label"><title>${safeText(row)}</title>${safeText(trunc(row, maxRowLabel))}</text>`
      ).join("");
      return svg(width, height, `${columnLabels}${rowLabels}${cells}${legend}`);
    }

    // -------------------------------------------------------------
    // 3. Gauge / Executive Maturity Speedometer (with bands & target)
    // -------------------------------------------------------------
    if (chart.type === "gauge") {
      const minimum = chart.min === undefined ? 0 : chart.min;
      const maximum = chart.max === undefined ? 100 : chart.max;
      if (typeof chart.value !== "number" || !Number.isFinite(chart.value) ||
          typeof minimum !== "number" || !Number.isFinite(minimum) ||
          typeof maximum !== "number" || !Number.isFinite(maximum) || maximum <= minimum) {
        return fallback("Gauges need a finite value and a max greater than min");
      }

      const subtitle = typeof chart.subtitle === "string" ? chart.subtitle : "";
      const width = 480;
      const height = subtitle ? 308 : 290;
      const centerX = 240;
      const centerY = 218;
      const radius = 152;
      const clampRatio = (v) => Math.max(0, Math.min(1, (v - minimum) / (maximum - minimum)));
      const arcPt = (rVal, r = radius) => {
        const angle = Math.PI + Math.PI * clampRatio(rVal);
        return { x: centerX + r * Math.cos(angle), y: centerY + r * Math.sin(angle), angle };
      };
      const arcSegment = (fromVal, toVal, color, strokeW = 24) => {
        const p1 = arcPt(fromVal);
        const p2 = arcPt(toVal);
        const sweep = clampRatio(toVal) - clampRatio(fromVal);
        const largeArc = sweep > 0.5 ? 1 : 0;
        return `<path d="M${p1.x.toFixed(1)} ${p1.y.toFixed(1)} A${radius} ${radius} 0 ${largeArc} 1 ${p2.x.toFixed(1)} ${p2.y.toFixed(1)}" fill="none" stroke="${color}" stroke-width="${strokeW}" stroke-linecap="butt"/>`;
      };

      const scaleMode = typeof chart.scale === "string" ? chart.scale.toLowerCase() : "";
      let bands = Array.isArray(chart.bands)
        ? chart.bands.filter((b) => b && typeof b === "object" && Number.isFinite(b.from) && Number.isFinite(b.to) && b.to > b.from)
        : null;
      if (Array.isArray(chart.bands) && !bands.length) {
        return fallback("Gauge bands need objects with finite numeric 'from' < 'to'");
      }
      if (!bands && (scaleMode === "finops" || scaleMode === "itsm" || scaleMode === "itsm_maturity" || scaleMode === "c2m2" || scaleMode === "nist_csf" || scaleMode === "maturity" || (minimum <= 1 && maximum === 5))) {
        bands = scaleMode === "finops"
          ? [
              { from: minimum, to: 2.3, color: "#ef4444", label: "Crawl" },
              { from: 2.3, to: 3.8, color: "#f59e0b", label: "Walk" },
              { from: 3.8, to: maximum, color: "#16a34a", label: "Run" },
            ]
          : scaleMode === "c2m2"
            ? [
                { from: minimum, to: 0.5, color: "#ef4444", label: "MIL0" },
                { from: 0.5, to: 1.5, color: "#f59e0b", label: "MIL1" },
                { from: 1.5, to: 2.5, color: "#22c55e", label: "MIL2" },
                { from: 2.5, to: maximum, color: "#0f766e", label: "MIL3" },
              ]
            : scaleMode === "nist_csf"
              ? [
                  { from: minimum, to: 1.5, color: "#ef4444", label: "Tier 1" },
                  { from: 1.5, to: 2.5, color: "#f59e0b", label: "Tier 2" },
                  { from: 2.5, to: 3.5, color: "#22c55e", label: "Tier 3" },
                  { from: 3.5, to: maximum, color: "#0f766e", label: "Tier 4" },
                ]
              : [
                  { from: minimum, to: 1.6, color: "#ef4444", label: "Initial" },
                  { from: 1.6, to: 2.6, color: "#f97316", label: "Developing" },
                  { from: 2.6, to: 3.6, color: "#f59e0b", label: "Defined" },
                  { from: 3.6, to: 4.4, color: "#22c55e", label: "Managed" },
                  { from: 4.4, to: maximum, color: "#0f766e", label: "Optimizing" },
                ];
      }

      const unit = typeof chart.unit === "string" ? chart.unit : "";
      const label = typeof chart.label === "string" ? chart.label : "";
      const valueLabel = `${numberText(chart.value)}${unit}`;

      let trackSvg = "";
      if (bands && bands.length) {
        trackSvg = bands.map((b) => arcSegment(b.from, b.to, safeColor(b.color, "#94a3b8"), 24)).join("");
        const needleEnd = arcPt(chart.value, radius - 14);
        const needleSvg =
          `<line x1="${centerX}" y1="${centerY}" x2="${needleEnd.x.toFixed(1)}" y2="${needleEnd.y.toFixed(1)}" stroke="var(--text, #1e293b)" stroke-width="3.5" stroke-linecap="round"/>` +
          `<circle cx="${centerX}" cy="${centerY}" r="7" fill="var(--text, #1e293b)"/>`;
        trackSvg += needleSvg;
      } else {
        const endPt = arcPt(chart.value);
        trackSvg =
          `<path d="M${centerX - radius} ${centerY} A${radius} ${radius} 0 0 1 ${centerX + radius} ${centerY}" fill="none" stroke="var(--edge, #b9bfd0)" stroke-width="26" stroke-linecap="round"/>` +
          `<path d="M${centerX - radius} ${centerY} A${radius} ${radius} 0 0 1 ${endPt.x.toFixed(1)} ${endPt.y.toFixed(1)}" fill="none" stroke="var(--accent, #2563eb)" stroke-width="26" stroke-linecap="round"/>`;
      }

      // Labels sit outside the arc and read away from it, so neither the band
      // nor the marker's own tick is drawn through the text.
      const markerLabel = (value, text, size, charWidth) => {
        const point = arcPt(value, radius + 24);
        const lean = Math.cos(point.angle);
        const anchor = lean > 0.15 ? "start" : lean < -0.15 ? "end" : "middle";
        const textWidth = text.length * charWidth;
        const left = anchor === "start" ? point.x : anchor === "end" ? point.x - textWidth : point.x - textWidth / 2;
        return { x: point.x, y: point.y + Math.abs(lean) * size * 0.35, anchor, text, size, left, right: left + textWidth };
      };
      const hasTarget = typeof chart.target === "number" && Number.isFinite(chart.target);
      const hasBenchmark = typeof chart.benchmark === "number" && Number.isFinite(chart.benchmark);
      const targetName = typeof chart.targetLabel === "string" && chart.targetLabel.trim() ? chart.targetLabel.trim() : "Target";
      const targetText = hasTarget ? markerLabel(chart.target, `${trunc(targetName, 16)} ${numberText(chart.target)}`, 10, 6.2) : null;
      const benchText = hasBenchmark ? markerLabel(chart.benchmark, `Bench ${numberText(chart.benchmark)}`, 9.5, 5.4) : null;
      if (targetText && benchText && targetText.left < benchText.right + 4 && benchText.left < targetText.right + 4 && Math.abs(targetText.y - benchText.y) < 12) {
        // Close scores: lift the higher label, since up is always away from the arc.
        const [upper, lower] = benchText.y <= targetText.y ? [benchText, targetText] : [targetText, benchText];
        upper.y = lower.y - 12;
      }
      const labelSvg = (item, attrs) =>
        `<text x="${item.x.toFixed(1)}" y="${item.y.toFixed(1)}" text-anchor="${item.anchor}" font-size="${item.size}" ${attrs}>${safeText(item.text)}</text>`;

      let markersSvg = "";
      if (targetText) {
        const ti = arcPt(chart.target, radius - 18);
        const to = arcPt(chart.target, radius + 18);
        markersSvg += `<line x1="${ti.x.toFixed(1)}" y1="${ti.y.toFixed(1)}" x2="${to.x.toFixed(1)}" y2="${to.y.toFixed(1)}" stroke="var(--accent, #2563eb)" stroke-width="3"/>` +
          labelSvg(targetText, 'font-weight="700" fill="var(--accent, #2563eb)"');
      }
      if (benchText) {
        const bi = arcPt(chart.benchmark, radius - 16);
        const bo = arcPt(chart.benchmark, radius + 16);
        markersSvg += `<line x1="${bi.x.toFixed(1)}" y1="${bi.y.toFixed(1)}" x2="${bo.x.toFixed(1)}" y2="${bo.y.toFixed(1)}" stroke="var(--text-muted, #64748b)" stroke-width="2.2" stroke-dasharray="3,2"/>` +
          labelSvg(benchText, 'fill="var(--text-muted, #64748b)"');
      }
      // Widen both sides equally when a long label would run off the edge.
      const sidePad = Math.ceil(Math.max(0, ...[targetText, benchText].filter(Boolean).map((item) => Math.max(2 - item.left, item.right - (width - 2)))));

      const minMaxSvg =
        `<text x="${centerX - radius}" y="${centerY + 20}" text-anchor="middle" class="chart-axis-label">${safeText(numberText(minimum))}</text>` +
        `<text x="${centerX + radius}" y="${centerY + 20}" text-anchor="middle" class="chart-axis-label">${safeText(numberText(maximum))}</text>`;
      const textY = bands ? centerY + 34 : centerY - 22;
      const labelY = bands ? centerY + 54 : centerY + 14;
      const subSvg = subtitle
        ? `<text x="${centerX}" y="${labelY + 16}" text-anchor="middle" class="chart-axis-label">${safeText(subtitle)}</text>`
        : "";
      const gauge = `${trackSvg}${markersSvg}${minMaxSvg}<text x="${centerX}" y="${textY}" text-anchor="middle" class="chart-gauge-value">${safeText(valueLabel)}</text><text x="${centerX}" y="${labelY}" text-anchor="middle" class="chart-axis-label">${safeText(label || `${numberText(minimum)} – ${numberText(maximum)}`)}</text>${subSvg}`;
      return svg(width + sidePad * 2, height, sidePad ? `<g transform="translate(${sidePad} 0)">${gauge}</g>` : gauge);
    }

    // -------------------------------------------------------------
    // 4. Radar / Spider Chart (5-Lens FinOps, 5-Dimension ITSM, EA)
    // -------------------------------------------------------------
    if (chart.type === "radar") {
      const axes = Array.isArray(chart.axes) ? chart.axes.map(String) : [];
      const series = Array.isArray(chart.series)
        ? chart.series.filter((s) => s && Array.isArray(s.values) && s.values.length === axes.length)
        : [];
      if (axes.length < 3 || axes.length > 12 || !series.length ||
          series.some((s) => s.values.some((v) => typeof v !== "number" || !Number.isFinite(v)))) {
        return fallback("Radar charts need 3–12 axes and at least one series with matching numeric values");
      }
      const maxVal = typeof chart.max === "number" && chart.max > 0
        ? chart.max : Math.max(4, ...series.flatMap((s) => s.values));
      const width = 580;
      const legendPerRow = 3;
      const legendRows = Math.ceil(series.length / legendPerRow);
      const legendH = legendRows * 18 + 14;
      const cx = 290;
      const R = 122;
      const cy = legendH + R + 42;
      const height = cy + R + 44;
      const rings = 4;
      const pt = (idx, val, clamp = true) => {
        const a = -Math.PI / 2 + (idx * 2 * Math.PI) / axes.length;
        const frac = clamp ? Math.max(0, Math.min(1, val / maxVal)) : Math.max(0, val / maxVal);
        const r = R * frac;
        return { x: cx + r * Math.cos(a), y: cy + r * Math.sin(a) };
      };
      let webSvg = "";
      let ringSvg = "";
      for (let r = 1; r <= rings; r += 1) {
        const rv = (maxVal * r) / rings;
        const poly = axes.map((_, i) => {
          const p = pt(i, rv);
          return `${p.x.toFixed(1)},${p.y.toFixed(1)}`;
        }).join(" ");
        webSvg += `<polygon points="${poly}" fill="none" class="chart-webline"/>`;
        ringSvg += `<text x="${cx + 7}" y="${(cy - (R * r) / rings + 3).toFixed(1)}" class="chart-ring-label" ${HALO}>${safeText(numberText(rv))}</text>`;
      }
      const spokesSvg = axes.map((label, i) => {
        const p = pt(i, maxVal);
        const lp = pt(i, maxVal * 1.2, false);
        const anchor = Math.abs(lp.x - cx) < 12 ? "middle" : (lp.x > cx ? "start" : "end");
        const lines = wrapLines(label, 20, 2);
        // A second line grows away from the web: up at the top, down at the bottom.
        const lift = (lines.length - 1) * (anchor !== "middle" ? 6.5 : lp.y < cy ? 13 : 0);
        return `<line x1="${cx}" y1="${cy}" x2="${p.x.toFixed(1)}" y2="${p.y.toFixed(1)}" class="chart-webline"/>` +
          `<g><title>${safeText(label)}</title>${stackedText(lines, lp.x.toFixed(1), Math.round(lp.y + 4 - lift), 13, `text-anchor="${anchor}" class="chart-axis-label" font-weight="600"`)}</g>`;
      }).join("");
      const polySvg = series.map((s, sIdx) => {
        const color = safeColor(s.color, CHART_PALETTE[sIdx % CHART_PALETTE.length]);
        const pts = s.values.map((v, i) => {
          const p = pt(i, v);
          return `${p.x.toFixed(1)},${p.y.toFixed(1)}`;
        }).join(" ");
        const dots = s.values.map((v, i) => {
          const p = pt(i, v);
          return `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="3.8" fill="${color}"><title>${safeText(s.name || "Series")}: ${safeText(axes[i])} = ${numberText(v)}</title></circle>`;
        }).join("");
        return `<polygon points="${pts}" fill="${color}" fill-opacity="0.18" stroke="${color}" stroke-width="2.4"/>${dots}`;
      }).join("");
      const legendSvg = series.map((s, idx) => {
        const color = safeColor(s.color, CHART_PALETTE[idx % CHART_PALETTE.length]);
        const col = idx % legendPerRow;
        const row = Math.floor(idx / legendPerRow);
        const lx = 28 + col * 176;
        const ly = 10 + row * 18;
        return `<rect x="${lx}" y="${ly}" width="11" height="11" rx="2" fill="${color}"/><text x="${lx + 16}" y="${ly + 9}" class="chart-legend-text">${safeText(trunc(s.name || `Series ${idx + 1}`, 24))}</text>`;
      }).join("");
      return svg(width, height, `${legendSvg}${webSvg}${spokesSvg}${polySvg}${ringSvg}`);
    }

    // -------------------------------------------------------------
    // 5. Waterfall / Savings Bridge Chart
    // -------------------------------------------------------------
    if (chart.type === "waterfall") {
      const steps = Array.isArray(chart.steps) ? chart.steps : (Array.isArray(chart.data) ? chart.data : []);
      if (steps.length < 2 || steps.length > 16 ||
          steps.some((s) => !s || typeof s.label !== "string" || typeof s.value !== "number" || !Number.isFinite(s.value))) {
        return fallback("Waterfall charts need 2–16 {label, value, kind?: 'total'|'delta'} steps");
      }
      const unit = typeof chart.unit === "string" ? chart.unit : "";
      const prefix = typeof chart.prefix === "string" ? chart.prefix : "";
      let running = 0;
      const computed = steps.map((s, idx) => {
        const isTotal = s.kind === "total" || idx === 0 || (idx === steps.length - 1 && s.kind !== "delta");
        if (isTotal) {
          const topVal = idx === 0 ? s.value : (s.value !== undefined ? s.value : running);
          running = topVal;
          return { label: s.label, start: 0, end: topVal, value: topVal, isTotal: true };
        }
        const start = running;
        const end = running + s.value;
        running = end;
        return { label: s.label, start, end, value: s.value, isTotal: false };
      });
      const allY = computed.flatMap((c) => [c.start, c.end, 0]);
      const minY = Math.min(...allY);
      const maxY = Math.max(...allY) * 1.12 || 1;
      const width = 680;
      const left = 64;
      const right = 20;
      const valueTextOf = (c) => `${c.value < 0 ? "-" : (!c.isTotal && c.value > 0 ? "+" : "")}${prefix}${numberText(Math.abs(c.value))}${unit}`;
      const valueW = widest(computed.map(valueTextOf), 10.5);
      const upright = valueW > (width - left - right) / computed.length - 2;
      const top = 36 + (upright ? valueW : 0);
      const height = 314 + top;
      const bottom = 74;
      const plotW = width - left - right;
      const plotH = height - top - bottom;
      const yOf = (v) => top + ((maxY - v) / (maxY - minY || 1)) * plotH;
      const band = plotW / computed.length;
      const barW = Math.min(54, band * 0.62);
      const axes = `<path d="M${left} ${top}V${top + plotH}H${width - right}" fill="none" stroke="#64748b" stroke-width="1"/>`;
      let content = axes;
      let texts = "";
      computed.forEach((c, idx) => {
        const bx = left + idx * band + (band - barW) / 2;
        const y1 = yOf(Math.max(c.start, c.end));
        const y2 = yOf(Math.min(c.start, c.end));
        const bh = Math.max(2, y2 - y1);
        const fill = c.isTotal ? "#2563eb" : (c.value < 0 ? "#16a34a" : "#dc2626");
        const valText = valueTextOf(c);
        content += `<rect x="${bx}" y="${y1}" width="${barW}" height="${bh}" rx="3" fill="${fill}"><title>${safeText(c.label)}: ${safeText(valText)}</title></rect>`;
        texts += barValue(bx + barW / 2, y1 - 6, valText, upright, 'font-weight="600"');
        if (idx < computed.length - 1) {
          const nextBx = left + (idx + 1) * band + (band - barW) / 2;
          const cy = yOf(c.end);
          content += `<line x1="${bx + barW}" y1="${cy}" x2="${nextBx}" y2="${cy}" stroke="#94a3b8" stroke-width="1.2" stroke-dasharray="3,2"/>`;
        }
        texts += categoryLabel(c.label, bx + barW / 2, top + plotH + 18, band);
      });
      return svg(width, height, content + texts);
    }

    // -------------------------------------------------------------
    // 6. Prioritization Matrix / Scatter Plot (2x2 Quadrants)
    // -------------------------------------------------------------
    if (chart.type === "matrix" || chart.type === "scatter") {
      const pts = Array.isArray(chart.points) ? chart.points : (Array.isArray(chart.data) ? chart.data : []);
      if (pts.length < 1 || pts.length > 30 ||
          pts.some((p) => !p || typeof p.x !== "number" || typeof p.y !== "number" || !Number.isFinite(p.x) || !Number.isFinite(p.y))) {
        return fallback("Matrix/scatter charts need 1–30 {label, x, y} points");
      }
      const xMin = Number.isFinite(chart.xMin) ? chart.xMin : 0;
      const xMax = Number.isFinite(chart.xMax) ? chart.xMax : Math.max(10, ...pts.map((p) => p.x));
      const yMin = Number.isFinite(chart.yMin) ? chart.yMin : 0;
      const yMax = Number.isFinite(chart.yMax) ? chart.yMax : Math.max(10, ...pts.map((p) => p.y));
      const width = 660;
      const height = 380;
      const left = 64;
      const right = 36;
      const top = 30;
      const bottom = 52;
      const plotW = width - left - right;
      const plotH = height - top - bottom;
      const xOf = (v) => left + ((v - xMin) / (xMax - xMin || 1)) * plotW;
      const yOf = (v) => top + ((yMax - v) / (yMax - yMin || 1)) * plotH;
      const midX = left + plotW / 2;
      const midY = top + plotH / 2;
      const qLabels = Array.isArray(chart.quadrants) && chart.quadrants.length === 4
        ? chart.quadrants
        : ["Quick Wins", "Strategic Bets", "Fill-Ins", "Reconsider"];
      const quads =
        `<rect x="${left}" y="${top}" width="${plotW / 2}" height="${plotH / 2}" fill="#16a34a" fill-opacity="0.08"/>` +
        `<rect x="${midX}" y="${top}" width="${plotW / 2}" height="${plotH / 2}" fill="#2563eb" fill-opacity="0.08"/>` +
        `<rect x="${left}" y="${midY}" width="${plotW / 2}" height="${plotH / 2}" fill="#f59e0b" fill-opacity="0.06"/>` +
        `<rect x="${midX}" y="${midY}" width="${plotW / 2}" height="${plotH / 2}" fill="#dc2626" fill-opacity="0.06"/>` +
        `<line x1="${midX}" y1="${top}" x2="${midX}" y2="${top + plotH}" stroke="#94a3b8" stroke-dasharray="4,3"/>` +
        `<line x1="${left}" y1="${midY}" x2="${left + plotW}" y2="${midY}" stroke="#94a3b8" stroke-dasharray="4,3"/>` +
        `<text x="${left}" y="${top - 8}" font-size="11" font-weight="700" fill="#16a34a">${safeText(qLabels[0])}</text>` +
        `<text x="${left + plotW}" y="${top - 8}" text-anchor="end" font-size="11" font-weight="700" fill="#3b82f6">${safeText(qLabels[1])}</text>` +
        `<text x="${left}" y="${top + plotH + 16}" font-size="11" font-weight="700" fill="#d97706">${safeText(qLabels[2])}</text>` +
        `<text x="${left + plotW}" y="${top + plotH + 16}" text-anchor="end" font-size="11" font-weight="700" fill="#ef4444">${safeText(qLabels[3])}</text>`;
      const axes =
        `<rect x="${left}" y="${top}" width="${plotW}" height="${plotH}" fill="none" stroke="#64748b" stroke-width="1"/>` +
        `<text x="${left + plotW / 2}" y="${height - 14}" text-anchor="middle" class="chart-axis-label" font-weight="600">${safeText(chart.xLabel || "Effort / Complexity")}</text>` +
        `<text x="18" y="${top + plotH / 2}" text-anchor="middle" transform="rotate(-90 18 ${top + plotH / 2})" class="chart-axis-label" font-weight="600">${safeText(chart.yLabel || "Business Impact")}</text>`;
      const dotsAt = pts.map((p) => {
        const r = typeof p.size === "number" && p.size > 0 ? Math.min(18, Math.max(5, p.size)) : 8;
        const px = xOf(p.x);
        const py = yOf(p.y);
        return { px, py, r, box: { l: px - r, r: px + r, t: py - r, b: py + r } };
      });
      const overlap = (a, b) => Math.max(0, Math.min(a.r, b.r) - Math.max(a.l, b.l)) * Math.max(0, Math.min(a.b, b.b) - Math.max(a.t, b.t));
      const placed = [];
      let labelsSvg = "";
      const dots = pts.map((p, idx) => {
        const { px, py, r } = dotsAt[idx];
        const color = safeColor(p.color, CHART_PALETTE[idx % CHART_PALETTE.length]);
        const text = trunc(p.label || `Item ${idx + 1}`, 28);
        const w = textWidth(text, 10.5);
        // Try the spots around the dot, nearest first, and keep the clearest one.
        const minX = left + 4;
        const maxX = left + plotW - 4 - w;
        const midLeft = Math.max(minX, Math.min(maxX, px - w / 2));
        const spots = [[midLeft, py - r - 5], [midLeft, py + r + 13], [px + r + 5, py + 4], [px - r - 5 - w, py + 4]];
        for (let step = 1; step <= 3; step += 1) {
          spots.push([midLeft, py - r - 5 - step * 13], [midLeft, py + r + 13 + step * 13]);
        }
        let best = null;
        spots.forEach(([lx, ly]) => {
          const box = { l: lx - 2, r: lx + w + 2, t: ly - 9, b: ly + 3 };
          if (lx < minX - 0.1 || lx > maxX + 0.1 || box.t < top || box.b > top + plotH) return;
          const cost = [...placed, ...dotsAt.map((d) => d.box)].reduce((sum, o) => sum + overlap(box, o), 0);
          if (!best || cost < best.cost) best = { cost, box, lx, ly };
        });
        if (!best) best = { box: { l: midLeft, r: midLeft + w, t: py - r - 14, b: py - r - 2 }, lx: midLeft, ly: py - r - 5 };
        placed.push(best.box);
        labelsSvg += `<text x="${best.lx.toFixed(1)}" y="${best.ly.toFixed(1)}" class="chart-value" font-weight="600" ${HALO}>${safeText(text)}</text>`;
        return `<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="${r}" fill="${color}" fill-opacity="0.82" stroke="#ffffff" stroke-width="1.5"><title>${safeText(p.label || `#${idx + 1}`)} (x=${numberText(p.x)}, y=${numberText(p.y)})</title></circle>`;
      }).join("");
      return svg(width, height, `${quads}${axes}${dots}${labelsSvg}`);
    }

    // -------------------------------------------------------------
    // 7. Donut / Pie Distribution Chart
    // -------------------------------------------------------------
    if (chart.type === "donut" || chart.type === "pie") {
      const items = Array.isArray(chart.data)
        ? chart.data.filter((d) => d && typeof d.label === "string" && typeof d.value === "number" && d.value > 0)
        : [];
      if (!items.length || items.length > 12) {
        return fallback("Donut/pie charts need 1–12 positive {label, value} entries");
      }
      const total = items.reduce((sum, d) => sum + d.value, 0);
      const unit = typeof chart.unit === "string" ? chart.unit : "";
      const legendMeta = items.map((d) => {
        const frac = d.value / total;
        const shortLabel = trunc(d.label, 34);
        const valueSuffix = `${numberText(d.value)}${unit} (${(frac * 100).toFixed(1)}%)`;
        return { frac, shortLabel, valueSuffix, fullText: `${shortLabel} — ${valueSuffix}` };
      });
      const width = Math.max(620, Math.ceil(299 + widest(legendMeta.map((m) => m.fullText)) + 18));
      const height = Math.max(260, items.length * 24 + 54);
      const cx = 148;
      const cy = height / 2;
      const rOut = 96;
      const rIn = chart.type === "donut" ? 56 : 0;
      let startAngle = -Math.PI / 2;
      let slices = "";
      let legend = "";
      items.forEach((d, idx) => {
        const { frac, shortLabel, valueSuffix } = legendMeta[idx];
        const endAngle = startAngle + frac * Math.PI * 2;
        const color = safeColor(d.color, CHART_PALETTE[idx % CHART_PALETTE.length]);
        if (frac >= 0.999) {
          slices += `<circle cx="${cx}" cy="${cy}" r="${rOut}" fill="${color}"/>`;
          if (rIn > 0) slices += `<circle cx="${cx}" cy="${cy}" r="${rIn}" fill="var(--bg, #ffffff)"/>`;
        } else {
          const x1 = cx + rOut * Math.cos(startAngle);
          const y1 = cy + rOut * Math.sin(startAngle);
          const x2 = cx + rOut * Math.cos(endAngle);
          const y2 = cy + rOut * Math.sin(endAngle);
          const large = frac > 0.5 ? 1 : 0;
          let path;
          if (rIn > 0) {
            const x3 = cx + rIn * Math.cos(endAngle);
            const y3 = cy + rIn * Math.sin(endAngle);
            const x4 = cx + rIn * Math.cos(startAngle);
            const y4 = cy + rIn * Math.sin(startAngle);
            path = `M${x1.toFixed(1)} ${y1.toFixed(1)} A${rOut} ${rOut} 0 ${large} 1 ${x2.toFixed(1)} ${y2.toFixed(1)} L${x3.toFixed(1)} ${y3.toFixed(1)} A${rIn} ${rIn} 0 ${large} 0 ${x4.toFixed(1)} ${y4.toFixed(1)} Z`;
          } else {
            path = `M${cx} ${cy} L${x1.toFixed(1)} ${y1.toFixed(1)} A${rOut} ${rOut} 0 ${large} 1 ${x2.toFixed(1)} ${y2.toFixed(1)} Z`;
          }
          slices += `<path d="${path}" fill="${color}" stroke="var(--bg, #ffffff)" stroke-width="1.5"><title>${safeText(d.label)}: ${safeText(valueSuffix)}</title></path>`;
        }
        const ly = 36 + idx * 24;
        legend += `<rect x="282" y="${ly}" width="11" height="11" rx="2" fill="${color}"/>` +
          `<text x="299" y="${ly + 10}" class="chart-legend-text">${safeText(shortLabel)} — <tspan font-weight="700">${safeText(valueSuffix)}</tspan></text>`;
        startAngle = endAngle;
      });
      const centerLabel = trunc(chart.centerLabel || `${numberText(total)}${unit}`, 20);
      // Shrinks a long total to fit the hole; a style, because the class sets the size.
      const centerSize = Math.min(16, (rIn * 2 - 14) / (centerLabel.length * 0.62));
      const centerText = chart.type === "donut"
        ? `<text x="${cx}" y="${cy - 2}" text-anchor="middle" class="chart-donut-center" style="font-size:${centerSize.toFixed(1)}px">${safeText(centerLabel)}</text>` +
          (chart.centerSublabel ? `<text x="${cx}" y="${cy + 15}" text-anchor="middle" class="chart-axis-label">${safeText(trunc(chart.centerSublabel, 16))}</text>` : "")
        : "";
      return svg(width, height, `${slices}${centerText}${legend}`);
    }

    // -------------------------------------------------------------
    // 8. Process / ITSM Swimlane Diagram
    // -------------------------------------------------------------
    if (chart.type === "swimlane") {
      const steps = Array.isArray(chart.steps) ? chart.steps.filter((s) => s && typeof s === "object") : [];
      if (!steps.length || steps.length > 36) {
        return fallback("Swimlane diagrams need 1–36 steps with {id, lane, label}");
      }
      const laneSet = [];
      (Array.isArray(chart.lanes) ? chart.lanes : []).forEach((l) => {
        const s = String(l).trim();
        if (s && !laneSet.includes(s)) laneSet.push(s);
      });
      steps.forEach((st) => {
        const s = String(st.lane || st.role || "General").trim();
        if (s && !laneSet.includes(s)) laneSet.push(s);
      });
      const edges = Array.isArray(chart.edges) ? chart.edges : [];
      // Topological column assignment (fallback to step index order)
      const colOf = new Map();
      const byId = new Map();
      steps.forEach((st, idx) => {
        const id = String(st.id || `s${idx + 1}`);
        byId.set(id, { ...st, id, lane: String(st.lane || st.role || laneSet[0]).trim() });
      });
      const incoming = new Map([...byId.keys()].map((id) => [id, []]));
      const normEdges = edges.length
        ? edges.filter((e) => e && byId.has(String(e.from)) && byId.has(String(e.to)))
        : [...byId.keys()].slice(0, -1).map((id, i, arr) => ({ from: id, to: arr[i + 1] }));
      normEdges.forEach((e) => incoming.get(String(e.to)).push(String(e.from)));
      const visiting = new Set();
      const calcCol = (id) => {
        if (colOf.has(id)) return colOf.get(id);
        if (visiting.has(id)) return 0;
        visiting.add(id);
        const preds = incoming.get(id) || [];
        const c = preds.length ? Math.max(...preds.map((p) => calcCol(p) + 1)) : 0;
        visiting.delete(id);
        colOf.set(id, c);
        return c;
      };
      [...byId.keys()].forEach((id) => calcCol(id));
      // Prevent two steps in the exact same lane & column from overlapping
      const occupied = new Set();
      [...byId.values()].forEach((st) => {
        let c = colOf.get(st.id) || 0;
        while (occupied.has(`${st.lane}::${c}`)) c += 1;
        colOf.set(st.id, c);
        occupied.add(`${st.lane}::${c}`);
      });

      const maxCol = Math.max(0, ...colOf.values());
      const laneHeaderW = 148;
      // Labels between two boxes in one lane need room there; the rest sit in the strip between lanes.
      const colW = Math.max(176, 138 + 20 + widest(normEdges.map((e) => (e.label && byId.get(String(e.from)).lane === byId.get(String(e.to)).lane ? trunc(e.label, 18) : "")), 9.5));
      const laneH = 104;
      const pad = 16;
      const width = laneHeaderW + (maxCol + 1) * colW + pad * 2;
      const height = laneSet.length * laneH + pad * 2;

      const defs = `<defs><marker id="${uid}-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 Z" fill="var(--text-muted, #475569)"/></marker></defs>`;
      let lanesSvg = "";
      laneSet.forEach((lane, idx) => {
        const ly = pad + idx * laneH;
        const accent = CHART_PALETTE[idx % CHART_PALETTE.length];
        const bgTint = idx % 2 === 0 ? "rgba(148,163,184,0.07)" : "rgba(148,163,184,0.13)";
        lanesSvg +=
          `<rect x="${pad}" y="${ly}" width="${width - pad * 2}" height="${laneH}" fill="${bgTint}" stroke="var(--chart-grid, #a3aabd)" stroke-width="1"/>` +
          `<rect x="${pad}" y="${ly}" width="${laneHeaderW - pad}" height="${laneH}" fill="${accent}" fill-opacity="0.14" stroke="var(--chart-grid, #a3aabd)" stroke-width="1"/>` +
          `<rect x="${pad}" y="${ly}" width="5" height="${laneH}" fill="${accent}"/>`;
        const wLines = wrapLines(lane, 16, 3);
        const startY = ly + laneH / 2 - ((wLines.length - 1) * 13) / 2 + 4;
        wLines.forEach((wl, wi) => {
          lanesSvg += `<text x="${pad + 14}" y="${startY + wi * 13}" class="chart-axis-label" font-weight="700">${safeText(wl)}</text>`;
        });
      });

      const boxPos = new Map();
      let nodesSvg = "";
      [...byId.values()].forEach((st) => {
        const lIdx = Math.max(0, laneSet.indexOf(st.lane));
        const col = colOf.get(st.id) || 0;
        const cx = laneHeaderW + col * colW + colW / 2;
        const cy = pad + lIdx * laneH + laneH / 2;
        const accent = CHART_PALETTE[lIdx % CHART_PALETTE.length];
        const kind = String(st.kind || "task").toLowerCase();
        const w = 138;
        const h = kind === "decision" ? 84 : 58;
        boxPos.set(st.id, { cx, cy, w, h, kind });

        if (kind === "decision") {
          const pts = `${cx},${cy - h / 2} ${cx + w / 2},${cy} ${cx},${cy + h / 2} ${cx - w / 2},${cy}`;
          nodesSvg += `<polygon points="${pts}" fill="#fef3c7" stroke="#d97706" stroke-width="1.8"><title>${safeText(st.label)}</title></polygon>`;
        } else if (kind === "start" || kind === "end") {
          const fill = kind === "start" ? "#dcfce7" : "#fee2e2";
          const stroke = kind === "start" ? "#16a34a" : "#dc2626";
          nodesSvg += `<rect x="${cx - w / 2}" y="${cy - h / 2}" width="${w}" height="${h}" rx="${h / 2}" fill="${fill}" stroke="${stroke}" stroke-width="2"><title>${safeText(st.label)}</title></rect>`;
        } else {
          nodesSvg += `<rect x="${cx - w / 2}" y="${cy - h / 2}" width="${w}" height="${h}" rx="8" fill="var(--bg-elevated, #ffffff)" stroke="${accent}" stroke-width="1.8"><title>${safeText(st.label)}</title></rect>`;
        }
        const labelLines = wrapLines(st.label, kind === "decision" ? 14 : 20, 2);
        const textFill = (kind === "decision" || kind === "start" || kind === "end") ? "#0f172a" : "var(--text, #1e293b)";
        const ty0 = cy - ((labelLines.length - 1) * 12) / 2 + (st.duration ? -1 : 4);
        labelLines.forEach((ll, li) => {
          nodesSvg += `<text x="${cx}" y="${ty0 + li * 12}" text-anchor="middle" font-size="10.5" font-weight="600" fill="${textFill}">${safeText(ll)}</text>`;
        });
        if (st.duration) {
          nodesSvg += `<text x="${cx}" y="${cy + (kind === "decision" ? 23 : h / 2 - 7)}" text-anchor="middle" font-size="9" fill="var(--text-muted, #64748b)">${safeText(trunc(st.duration, kind === "decision" ? 7 : 16))}</text>`;
        }
      });

      let edgesSvg = "";
      let edgeLabels = "";
      normEdges.forEach((e) => {
        const src = boxPos.get(String(e.from));
        const tgt = boxPos.get(String(e.to));
        if (!src || !tgt) return;
        const sameLane = Math.abs(src.cy - tgt.cy) < 2;
        const sameCol = Math.abs(src.cx - tgt.cx) < 2;
        let pathD;
        let lx;
        let ly;
        // On a line that changes lane, the strip just inside the target's lane is always free of boxes.
        const entryY = tgt.cy > src.cy ? tgt.cy - laneH / 2 + 13 : tgt.cy + laneH / 2 - 5;
        if (sameCol && !sameLane) {
          const goingDown = tgt.cy > src.cy;
          const y1 = goingDown ? src.cy + src.h / 2 : src.cy - src.h / 2;
          const y2 = goingDown ? tgt.cy - tgt.h / 2 : tgt.cy + tgt.h / 2;
          pathD = `M${src.cx} ${y1} L${tgt.cx} ${y2}`;
          lx = src.cx;
          ly = entryY;
        } else if (sameLane && tgt.cx < src.cx) {
          const yLoop = src.cy - laneH / 2 + 6;
          pathD = `M${src.cx} ${src.cy - src.h / 2} L${src.cx} ${yLoop} L${tgt.cx} ${yLoop} L${tgt.cx} ${tgt.cy - tgt.h / 2}`;
          lx = (src.cx + tgt.cx) / 2;
          ly = yLoop + 3;
        } else {
          const goingRight = tgt.cx >= src.cx;
          const x1 = goingRight ? src.cx + src.w / 2 : src.cx - src.w / 2;
          const y1 = src.cy;
          const x2 = goingRight ? tgt.cx - tgt.w / 2 : tgt.cx + tgt.w / 2;
          const y2 = tgt.cy;
          if (sameLane && goingRight) {
            pathD = `M${x1} ${y1} L${x2 - 2} ${y2}`;
            lx = (x1 + x2) / 2;
            ly = y1 - 6;
          } else {
            const midX = (x1 + x2) / 2;
            pathD = `M${x1} ${y1} L${midX} ${y1} L${midX} ${y2} L${x2} ${y2}`;
            lx = midX;
            ly = entryY;
          }
        }
        edgesSvg += `<path d="${pathD}" fill="none" stroke="var(--text-muted, #475569)" stroke-width="1.6" marker-end="url(#${uid}-arrow)"/>`;
        if (e.label) {
          edgeLabels += `<text x="${lx}" y="${ly}" text-anchor="middle" font-size="9.5" font-weight="600" fill="var(--text-muted, #475569)" ${HALO}>${safeText(trunc(e.label, 18))}</text>`;
        }
      });
      return svg(width, height, `${defs}${lanesSvg}${edgesSvg}${nodesSvg}${edgeLabels}`);
    }

    // -------------------------------------------------------------
    // 9. PERT / CPM Network Diagram (with auto Critical Path)
    // -------------------------------------------------------------
    if (chart.type === "pert") {
      const rawNodes = Array.isArray(chart.nodes) ? chart.nodes.filter((n) => n && typeof n === "object") : [];
      if (!rawNodes.length || rawNodes.length > 32) {
        return fallback("PERT/CPM diagrams need 1–32 nodes with {id, label, duration}");
      }
      const byId = new Map();
      rawNodes.forEach((n, idx) => {
        const id = String(n.id || `T${idx + 1}`);
        const durNum = typeof n.durationDays === "number" ? n.durationDays
          : (typeof n.duration === "number" ? n.duration : (parseFloat(String(n.duration || "1")) || 1));
        byId.set(id, {
          id,
          label: String(n.label || n.name || id),
          durationLabel: typeof n.duration === "string" ? n.duration : `${durNum}d`,
          dur: Math.max(0, durNum),
          es: typeof n.es === "number" ? n.es : null,
          ef: typeof n.ef === "number" ? n.ef : null,
          slack: typeof n.slack === "number" ? n.slack : null,
          critical: typeof n.critical === "boolean" ? n.critical : null,
        });
      });
      const edges = (Array.isArray(chart.edges) ? chart.edges : [])
        .filter((e) => e && byId.has(String(e.from)) && byId.has(String(e.to)));
      const preds = new Map([...byId.keys()].map((id) => [id, []]));
      const succs = new Map([...byId.keys()].map((id) => [id, []]));
      edges.forEach((e) => {
        preds.get(String(e.to)).push(String(e.from));
        succs.get(String(e.from)).push(String(e.to));
      });
      // Forward pass & layer calculation
      const layer = new Map();
      const vis = new Set();
      const computeFwd = (id) => {
        if (layer.has(id)) return layer.get(id);
        if (vis.has(id)) return 0;
        vis.add(id);
        const ps = preds.get(id) || [];
        let lv = 0;
        let es = 0;
        ps.forEach((p) => {
          lv = Math.max(lv, computeFwd(p) + 1);
          const pn = byId.get(p);
          es = Math.max(es, pn.ef ?? 0);
        });
        const node = byId.get(id);
        if (node.es === null) node.es = es;
        if (node.ef === null) node.ef = node.es + node.dur;
        vis.delete(id);
        layer.set(id, lv);
        return lv;
      };
      [...byId.keys()].forEach((id) => computeFwd(id));
      const projectFinish = Math.max(...[...byId.values()].map((n) => n.ef ?? 0), 0);
      const lfMap = new Map();
      const visB = new Set();
      const computeBwd = (id) => {
        if (lfMap.has(id)) return lfMap.get(id);
        if (visB.has(id)) return projectFinish;
        visB.add(id);
        const ss = succs.get(id) || [];
        let lf = projectFinish;
        ss.forEach((s) => {
          const slf = computeBwd(s);
          const sn = byId.get(s);
          lf = Math.min(lf, slf - sn.dur);
        });
        const node = byId.get(id);
        const ls = lf - node.dur;
        if (node.slack === null) node.slack = Math.max(0, Math.round((ls - (node.es ?? 0)) * 100) / 100);
        if (node.critical === null) node.critical = node.slack === 0;
        visB.delete(id);
        lfMap.set(id, lf);
        return lf;
      };
      [...byId.keys()].forEach((id) => computeBwd(id));

      const columns = new Map();
      [...byId.values()].forEach((n) => {
        const lv = layer.get(n.id) || 0;
        if (!columns.has(lv)) columns.set(lv, []);
        columns.get(lv).push(n);
      });
      const colCount = Math.max(1, columns.size);
      const maxRows = Math.max(1, ...[...columns.values()].map((arr) => arr.length));
      const boxW = 156;
      const boxH = 68;
      const gapX = 56;
      const gapY = 28;
      const pad = 26;
      const width = pad * 2 + colCount * boxW + (colCount - 1) * gapX;
      const height = pad * 2 + 28 + maxRows * boxH + (maxRows - 1) * gapY;

      const defs = `<defs>` +
        `<marker id="${uid}-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 Z" fill="#64748b"/></marker>` +
        `<marker id="${uid}-arrow-crit" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 Z" fill="#dc2626"/></marker>` +
        `</defs>`;
      const legend =
        `<rect x="${pad}" y="10" width="12" height="12" rx="2" fill="#fee2e2" stroke="#dc2626" stroke-width="1.5"/>` +
        `<text x="${pad + 17}" y="20" class="chart-legend-text" font-weight="600">Critical Path (Slack = 0)</text>` +
        `<rect x="${pad + 175}" y="10" width="12" height="12" rx="2" fill="#eff6ff" stroke="#2563eb" stroke-width="1.5"/>` +
        `<text x="${pad + 192}" y="20" class="chart-legend-text">Non-Critical Activity</text>`;

      const pos = new Map();
      let nodesSvg = "";
      [...columns.entries()].sort((a, b) => a[0] - b[0]).forEach(([, list], colIdx) => {
        const colH = list.length * boxH + (list.length - 1) * gapY;
        const startY = pad + 26 + ((height - pad * 2 - 26) - colH) / 2;
        list.forEach((n, rIdx) => {
          const x = pad + colIdx * (boxW + gapX);
          const y = startY + rIdx * (boxH + gapY);
          pos.set(n.id, { x, y, w: boxW, h: boxH, critical: n.critical, es: n.es, ef: n.ef });
          const fill = n.critical ? "#fef2f2" : "#eff6ff";
          const stroke = n.critical ? "#dc2626" : "#2563eb";
          const hdrFill = n.critical ? "#dc2626" : "#2563eb";
          nodesSvg +=
            `<rect x="${x}" y="${y}" width="${boxW}" height="${boxH}" rx="7" fill="${fill}" stroke="${stroke}" stroke-width="${n.critical ? 2.2 : 1.5}"><title>${safeText(n.id)}: ${safeText(n.label)} (${safeText(n.durationLabel)}, Slack ${n.slack})</title></rect>` +
            `<path d="M${x} ${y + 20} H${x + boxW}" stroke="${stroke}" stroke-opacity="0.35"/>` +
            `<rect x="${x}" y="${y}" width="${boxW}" height="20" rx="6" fill="${hdrFill}"/>` +
            `<text x="${x + 8}" y="${y + 13.5}" font-size="10" font-weight="700" fill="#ffffff">${safeText(trunc(n.id, 10))}</text>` +
            `<text x="${x + boxW - 8}" y="${y + 13.5}" text-anchor="end" font-size="9.5" fill="#ffffff">${safeText(trunc(n.durationLabel, 10))}</text>` +
            `<text x="${x + boxW / 2}" y="${y + 39}" text-anchor="middle" font-size="10.5" font-weight="600" fill="#0f172a">${safeText(trunc(n.label, 21))}</text>` +
            `<text x="${x + 8}" y="${y + boxH - 8}" font-size="8.5" fill="#475569">ES:${numberText(n.es)} EF:${numberText(n.ef)}</text>` +
            `<text x="${x + boxW - 8}" y="${y + boxH - 8}" text-anchor="end" font-size="8.5" font-weight="${n.critical ? "700" : "500"}" fill="${n.critical ? "#dc2626" : "#475569"}">Slack:${numberText(n.slack)}</text>`;
        });
      });

      let edgesSvg = "";
      edges.forEach((e) => {
        const s = pos.get(String(e.from));
        const t = pos.get(String(e.to));
        if (!s || !t) return;
        const isCrit = Boolean(s.critical && t.critical && Math.abs((s.ef ?? 0) - (t.es ?? 0)) < 1e-6);
        const x1 = s.x + s.w;
        const y1 = s.y + s.h / 2;
        const x2 = t.x;
        const y2 = t.y + t.h / 2;
        const mx = (x1 + x2) / 2;
        edgesSvg += `<path d="M${x1} ${y1} C${mx} ${y1}, ${mx} ${y2}, ${x2 - 2} ${y2}" fill="none" stroke="${isCrit ? "#dc2626" : "#64748b"}" stroke-width="${isCrit ? 2.2 : 1.5}" marker-end="url(#${uid}-arrow${isCrit ? "-crit" : ""})"/>`;
      });
      return svg(width, height, `${defs}${legend}${edgesSvg}${nodesSvg}`);
    }

    // -------------------------------------------------------------
    // 10. Gantt / MMP Project Plan / Roadmap Chart
    // -------------------------------------------------------------
    if (chart.type === "gantt") {
      const tasks = (Array.isArray(chart.tasks) ? chart.tasks : (Array.isArray(chart.data) ? chart.data : []))
        .filter((t) => t && typeof t === "object");
      if (!tasks.length || tasks.length > 36) {
        return fallback("Gantt charts need 1–36 tasks with {name, start, duration|end|finish}");
      }
      const unit = typeof chart.unit === "string" ? chart.unit : "Weeks";
      const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}(?:[T\s].*)?$/;
      const parseIsoDate = (val) => (typeof val === "string" && ISO_DATE_RE.test(val.trim()) && !Number.isNaN(Date.parse(val.trim())) ? Date.parse(val.trim()) : null);
      const unitMs = /week/i.test(unit) ? 7 * 86400000 : (/month/i.test(unit) ? 30 * 86400000 : 86400000);
      const firstDateStart = tasks.map((t) => parseIsoDate(t.start)).find((d) => d !== null) ?? null;
      const parsed = tasks.map((t, idx) => {
        const startDate = parseIsoDate(t.start);
        const isDate = startDate !== null || firstDateStart !== null;
        let startNum;
        if (startDate !== null) startNum = startDate;
        else if (typeof t.start === "number" && Number.isFinite(t.start)) startNum = firstDateStart !== null ? firstDateStart + t.start * unitMs : t.start;
        else startNum = firstDateStart !== null ? firstDateStart + idx * unitMs : idx;

        const endDate = parseIsoDate(t.end) ?? parseIsoDate(t.finish);
        let endNum;
        if (endDate !== null) endNum = endDate;
        else if (typeof t.end === "number" && Number.isFinite(t.end)) endNum = isDate ? startNum + Math.max(0.2, t.end) * unitMs : t.end;
        else if (typeof t.finish === "number" && Number.isFinite(t.finish)) endNum = isDate ? startNum + Math.max(0.2, t.finish) * unitMs : t.finish;
        else if (typeof t.duration === "number" && Number.isFinite(t.duration)) endNum = startNum + Math.max(0.2, t.duration) * (isDate ? unitMs : 1);
        else endNum = startNum + (isDate ? unitMs : 1);
        return {
          name: String(t.name || t.label || `Task ${idx + 1}`),
          start: startNum,
          end: t.milestone ? startNum : Math.max(startNum, endNum),
          isDate,
          isSummary: Boolean(t.is_summary || t.summary),
          milestone: Boolean(t.milestone),
          critical: Boolean(t.critical),
          phase: t.phase ? String(t.phase) : "",
          progress: typeof t.progress === "number" ? Math.max(0, Math.min(100, t.progress)) : null,
        };
      });
      const minT = Math.min(...parsed.map((p) => p.start));
      let maxT = Math.max(...parsed.map((p) => p.end));
      if (maxT <= minT) maxT = minT + 1;
      const isDateAxis = parsed.some((p) => p.isDate);
      const labelW = 196;
      const chartW = 460;
      const right = 24;
      const top = 36;
      const rowH = 28;
      const width = labelW + chartW + right;
      const height = top + parsed.length * rowH + 22;
      const xOf = (v) => labelW + ((v - minT) / (maxT - minT)) * chartW;
      let grid = "";
      const ticks = 5;
      for (let i = 0; i <= ticks; i += 1) {
        const tv = minT + (i / ticks) * (maxT - minT);
        const gx = xOf(tv);
        const lbl = isDateAxis ? new Date(tv).toLocaleDateString(undefined, { month: "short", day: "numeric" }) : `${unit.slice(0, 1)}${numberText(tv)}`;
        grid += `<line x1="${gx}" y1="${top - 6}" x2="${gx}" y2="${height - 16}" class="chart-gridline"/>` +
          `<text x="${gx}" y="${top - 12}" text-anchor="middle" class="chart-axis-label">${safeText(lbl)}</text>`;
      }
      const phaseColors = new Map();
      let rowsSvg = "";
      parsed.forEach((p, idx) => {
        const ry = top + idx * rowH;
        if (idx % 2 === 1) {
          rowsSvg += `<rect x="0" y="${ry}" width="${width}" height="${rowH}" fill="rgba(148,163,184,0.06)"/>`;
        }
        rowsSvg += `<text x="10" y="${ry + 18}" class="chart-axis-label" font-weight="${p.isSummary ? "700" : "500"}"><title>${safeText(p.name)}</title>${safeText(trunc(p.name, 28))}</text>`;
        const x1 = xOf(p.start);
        const x2 = xOf(p.end);
        if (p.phase && !phaseColors.has(p.phase)) {
          phaseColors.set(p.phase, CHART_PALETTE[phaseColors.size % CHART_PALETTE.length]);
        }
        const fill = p.critical ? "#dc2626" : (p.isSummary ? "#1e3a8a" : (phaseColors.get(p.phase) || "#2563eb"));
        if (p.milestone) {
          const cy = ry + rowH / 2;
          rowsSvg += `<polygon points="${x1},${cy - 7} ${x1 + 7},${cy} ${x1},${cy + 7} ${x1 - 7},${cy}" fill="#d97706" stroke="#92400e" stroke-width="1.2"><title>${safeText(p.name)} (Milestone)</title></polygon>`;
        } else {
          const bw = Math.max(6, x2 - x1);
          const bh = p.isSummary ? 16 : 14;
          const by = ry + (rowH - bh) / 2;
          rowsSvg += `<rect x="${x1}" y="${by}" width="${bw}" height="${bh}" rx="3" fill="${fill}" fill-opacity="${p.isSummary ? "0.92" : "0.78"}"><title>${safeText(p.name)}</title></rect>`;
          if (p.progress !== null && p.progress > 0) {
            rowsSvg += `<rect x="${x1}" y="${by + bh - 3}" width="${(bw * p.progress) / 100}" height="3" rx="1.5" fill="#16a34a"/>`;
          }
        }
      });
      return svg(width, height, `${grid}${rowsSvg}`);
    }

    // -------------------------------------------------------------
    // 11. Architecture / System Flow Diagram (Zones, Nodes, Arrows)
    // -------------------------------------------------------------
    if (chart.type === "architecture" || chart.type === "flow") {
      const rawNodes = Array.isArray(chart.nodes) ? chart.nodes.filter((n) => n && typeof n === "object") : [];
      if (!rawNodes.length || rawNodes.length > 36) {
        return fallback("Architecture/flow diagrams need 1–36 nodes with {id, label, zone?, category?}");
      }
      const zones = Array.isArray(chart.zones)
        ? chart.zones.filter((z) => z != null && (typeof z === "string" || typeof z === "object")).map((z, i) => (
            typeof z === "string"
              ? { id: z, label: z, color: CHART_PALETTE[i % CHART_PALETTE.length] }
              : { id: String(z.id || z.label || `z${i}`), label: String(z.label || z.id || `Zone ${i + 1}`), color: safeColor(z.color, CHART_PALETTE[i % CHART_PALETTE.length]) }
          ))
        : [];
      const zoneMap = new Map(zones.map((z) => [z.id, z]));
      const byZone = new Map();
      rawNodes.forEach((n, idx) => {
        const id = String(n.id || `n${idx + 1}`);
        const zid = String(n.zone || (zones[0] ? zones[0].id : "Architecture")).trim();
        if (!zoneMap.has(zid)) {
          zoneMap.set(zid, { id: zid, label: zid, color: CHART_PALETTE[zoneMap.size % CHART_PALETTE.length] });
        }
        if (!byZone.has(zid)) byZone.set(zid, []);
        byZone.get(zid).push({
          id,
          label: String(n.label || id),
          sublabel: n.sublabel ? String(n.sublabel) : (n.category ? String(n.category) : ""),
          category: String(n.category || "cloud").toLowerCase(),
          zone: zid,
        });
      });

      const orderedZoneIds = [
        ...zones.map((z) => z.id).filter((zid) => byZone.has(zid)),
        ...[...byZone.keys()].filter((zid) => !zones.some((z) => z.id === zid)),
      ];
      const zoneList = orderedZoneIds.map((zid) => ({ meta: zoneMap.get(zid), nodes: byZone.get(zid) }));
      const direction = String(chart.direction || "LR").toUpperCase();
      const nodeW = 148;
      const nodeH = 58;
      const nodeGap = 16;
      const zonePad = 16;
      const zoneHeaderH = 26;
      const edgeList = (Array.isArray(chart.edges) ? chart.edges : []).filter((e) => e && typeof e === "object");
      // Side by side, connector labels sit in the gap between zones.
      const zoneGap = direction === "TB" ? 34 : Math.max(28, widest(edgeList.map((e) => (e.label ? trunc(e.label, 18) : "")), 9.5) + 12);
      const pad = 18;
      const pos = new Map();
      let zonesSvg = "";
      let nodesSvg = "";
      let width = 0;
      let height = 0;

      if (direction === "TB") {
        const maxPerZone = Math.max(1, ...zoneList.map((z) => z.nodes.length));
        const zoneW = Math.max(260, zonePad * 2 + maxPerZone * nodeW + (maxPerZone - 1) * nodeGap);
        width = pad * 2 + zoneW;
        let curY = pad;
        zoneList.forEach(({ meta, nodes }) => {
          const zh = zoneHeaderH + zonePad * 2 + nodeH;
          zonesSvg +=
            `<rect x="${pad}" y="${curY}" width="${zoneW}" height="${zh}" rx="10" fill="${meta.color}" fill-opacity="0.07" stroke="${meta.color}" stroke-width="1.5" stroke-dasharray="5,3"/>` +
            `<text x="${pad + 12}" y="${curY + 18}" font-size="11" font-weight="700" fill="${meta.color}">${safeText(trunc(meta.label, 38))}</text>`;
          const totalNodesW = nodes.length * nodeW + (nodes.length - 1) * nodeGap;
          const startX = pad + (zoneW - totalNodesW) / 2;
          nodes.forEach((n, nIdx) => {
            const nx = startX + nIdx * (nodeW + nodeGap);
            const ny = curY + zoneHeaderH + zonePad;
            pos.set(n.id, { x: nx, y: ny, w: nodeW, h: nodeH, color: meta.color });
            nodesSvg +=
              `<rect x="${nx}" y="${ny}" width="${nodeW}" height="${nodeH}" rx="8" fill="var(--bg-elevated, #ffffff)" stroke="${meta.color}" stroke-width="1.6"><title>${safeText(n.label)}</title></rect>` +
              `<text x="${nx + nodeW / 2}" y="${ny + (n.sublabel ? 24 : 33)}" text-anchor="middle" font-size="10.5" font-weight="700" fill="var(--text, #1e293b)">${safeText(trunc(n.label, 20))}</text>` +
              (n.sublabel ? `<text x="${nx + nodeW / 2}" y="${ny + 42}" text-anchor="middle" font-size="9" fill="var(--text-muted, #64748b)">${safeText(trunc(n.sublabel, 22))}</text>` : "");
          });
          curY += zh + zoneGap;
        });
        height = curY - zoneGap + pad;
      } else {
        const maxPerZone = Math.max(1, ...zoneList.map((z) => z.nodes.length));
        const zoneW = zonePad * 2 + nodeW;
        const zoneH = zoneHeaderH + zonePad * 2 + maxPerZone * nodeH + (maxPerZone - 1) * nodeGap;
        width = pad * 2 + zoneList.length * zoneW + (zoneList.length - 1) * zoneGap;
        height = pad * 2 + zoneH;
        zoneList.forEach(({ meta, nodes }, zIdx) => {
          const zx = pad + zIdx * (zoneW + zoneGap);
          zonesSvg +=
            `<rect x="${zx}" y="${pad}" width="${zoneW}" height="${zoneH}" rx="10" fill="${meta.color}" fill-opacity="0.07" stroke="${meta.color}" stroke-width="1.5" stroke-dasharray="5,3"/>` +
            `<text x="${zx + 12}" y="${pad + 18}" font-size="11" font-weight="700" fill="${meta.color}">${safeText(trunc(meta.label, 22))}</text>`;
          nodes.forEach((n, nIdx) => {
            const nx = zx + zonePad;
            const ny = pad + zoneHeaderH + zonePad + nIdx * (nodeH + nodeGap);
            pos.set(n.id, { x: nx, y: ny, w: nodeW, h: nodeH, color: meta.color });
            nodesSvg +=
              `<rect x="${nx}" y="${ny}" width="${nodeW}" height="${nodeH}" rx="8" fill="var(--bg-elevated, #ffffff)" stroke="${meta.color}" stroke-width="1.6"><title>${safeText(n.label)}</title></rect>` +
              `<text x="${nx + nodeW / 2}" y="${ny + (n.sublabel ? 24 : 33)}" text-anchor="middle" font-size="10.5" font-weight="700" fill="var(--text, #1e293b)">${safeText(trunc(n.label, 20))}</text>` +
              (n.sublabel ? `<text x="${nx + nodeW / 2}" y="${ny + 42}" text-anchor="middle" font-size="9" fill="var(--text-muted, #64748b)">${safeText(trunc(n.sublabel, 22))}</text>` : "");
          });
        });
      }

      const defs = `<defs><marker id="${uid}-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 Z" fill="var(--text-muted, #475569)"/></marker></defs>`;
      let edgesSvg = "";
      let edgeLabels = "";
      const labelSpots = [];
      edgeList.forEach((e) => {
        const s = pos.get(String(e.from));
        const t = pos.get(String(e.to));
        if (!s || !t) return;
        const sameCol = Math.abs(s.x - t.x) < 2;
        const sameRow = Math.abs(s.y - t.y) < 2;
        let x1, y1, x2, y2, pathD;
        if (direction === "TB" || sameCol) {
          const goingDown = t.y >= s.y;
          x1 = s.x + s.w / 2; y1 = goingDown ? s.y + s.h : s.y;
          x2 = t.x + t.w / 2; y2 = goingDown ? t.y : t.y + t.h;
          const midY = (y1 + y2) / 2;
          pathD = sameCol
            ? `M${x1} ${y1} L${x2} ${y2}`
            : `M${x1} ${y1} Q${x1} ${midY}, ${(x1 + x2) / 2} ${midY} T${x2} ${y2}`;
        } else {
          const right = t.x >= s.x;
          x1 = right ? s.x + s.w : s.x; y1 = s.y + s.h / 2;
          x2 = right ? t.x : t.x + t.w; y2 = t.y + t.h / 2;
          const midX = (x1 + x2) / 2;
          pathD = sameRow
            ? `M${x1} ${y1} L${x2} ${y2}`
            : `M${x1} ${y1} Q${midX} ${y1}, ${midX} ${(y1 + y2) / 2} T${x2} ${y2}`;
        }
        let mx = (x1 + x2) / 2;
        let my = (y1 + y2) / 2 + 3;
        if (direction === "TB") {
          if (!sameRow) my = y1 + (y2 >= y1 ? 1 : -1) * (zonePad + zoneGap / 2) + 3;
        } else if (!sameCol) {
          const reach = zonePad + zoneGap / 2;
          if (Math.abs(x2 - x1) > reach * 2 + 2) {
            // Passes behind other zones: label it in the first gap.
            mx = x1 + (x2 >= x1 ? reach : -reach);
            my = y1 - 5;
          } else if (sameRow) {
            my -= 8;
          }
        }
        while (e.label && labelSpots.some((o) => Math.abs(o.x - mx) < 40 && Math.abs(o.y - my) < 11)) my += 12;
        if (e.label) labelSpots.push({ x: mx, y: my });
        const dash = e.dashed ? ' stroke-dasharray="4,3"' : "";
        edgesSvg += `<path d="${pathD}" fill="none" stroke="var(--text-muted, #475569)" stroke-width="1.6"${dash} marker-end="url(#${uid}-arrow)"/>`;
        if (e.label) {
          edgeLabels += `<text x="${mx}" y="${my}" text-anchor="middle" font-size="9.5" font-weight="600" fill="var(--text-muted, #475569)" ${HALO}>${safeText(trunc(e.label, 18))}</text>`;
        }
      });
      return svg(width, height, `${defs}${zonesSvg}${edgesSvg}${nodesSvg}${edgeLabels}`);
    }

    return fallback("Unsupported chart type");
  }

  function renderMarkdownLite(raw, _depth = 0) {
    const text = (raw || "").replace(/\r\n/g, "\n");
    const lines = text.split("\n");
    const html = [];
    let i = 0;

    // Stack of currently-open lists, outermost first -- each frame is
    // { indent, type: 'ul'|'ol', items: [htmlSoFar, ...] }. A deeper
    // indent than the current top opens a NESTED list inside the top
    // frame's own last item (a real <ol>/<ul> nested inside that <li>'s
    // own content) rather than closing the outer list -- the earlier,
    // flat-buffer version treated every indented sub-bullet as "end the
    // current list, start an unrelated one," which silently split one
    // numbered list into several single-item <ol>s (each rendering "1."
    // via the browser's own per-list auto-numbering) the moment any
    // numbered item had an indented sub-bullet under it.
    let listStack = [];

    function lineIndent(line) {
      const match = line.match(/^(\s*)/);
      return match ? match[1].length : 0;
    }

    function closeListFramesDeeperThanOrEqualTo(indent, type) {
      while (
        listStack.length &&
        (listStack[listStack.length - 1].indent > indent ||
          (listStack[listStack.length - 1].indent === indent && listStack[listStack.length - 1].type !== type))
      ) {
        const finished = listStack.pop();
        const finishedHtml = `<${finished.type}>${finished.items.map((it) => `<li>${it}</li>`).join("")}</${finished.type}>`;
        if (listStack.length) {
          const parent = listStack[listStack.length - 1];
          parent.items[parent.items.length - 1] += finishedHtml;
        } else {
          html.push(finishedHtml);
        }
      }
    }

    function flushList() {
      closeListFramesDeeperThanOrEqualTo(-1, null);
    }

    function pushListItem(type, indent, itemText) {
      closeListFramesDeeperThanOrEqualTo(indent, type);
      const top = listStack[listStack.length - 1];
      if (!top || top.indent < indent) {
        listStack.push({ indent, type, items: [] });
      }
      listStack[listStack.length - 1].items.push(renderInline(itemText));
    }

    while (i < lines.length) {
      const line = lines[i];

      // Fenced code block, with chart JSON rendered as a safe local SVG.
      // An indented fence belongs to the list item above it.
      const fence = line.match(/^(\s*)```/);
      if (fence) {
        const inItem = fence[1].length > 0 && listStack.length > 0;
        if (!inItem) flushList();
        const closing = fence[1].length > 0 ? /^\s*```/ : /^```/;
        const language = line.trim().slice(3).trim().split(/\s+/, 1)[0].toLowerCase();
        const codeLines = [];
        i += 1;
        while (i < lines.length && !closing.test(lines[i])) {
          codeLines.push(lines[i].startsWith(fence[1]) ? lines[i].slice(fence[1].length) : lines[i].trimStart());
          i += 1;
        }
        i += 1; // skip closing fence
        const code = codeLines.join("\n");
        const blockHtml = language === "chart" ? renderChartBlock(code) : (language === "diagram" ? renderChartBlock(code) : `<pre><code>${escapeHtml(code)}</code></pre>`);
        if (inItem) {
          const items = listStack[listStack.length - 1].items;
          items[items.length - 1] += blockHtml;
        } else {
          html.push(blockHtml);
        }
        continue;
      }

      // Blockquote (standard `> ...` quoted reply / callout lines).
      if (_depth < 4 && /^>\s?/.test(line)) {
        flushList();
        const quoteLines = [];
        while (i < lines.length && /^>\s?/.test(lines[i])) {
          quoteLines.push(lines[i].replace(/^>\s?/, ""));
          i += 1;
        }
        const innerRaw = quoteLines.join("\n").trim();
        const innerHtml = innerRaw ? renderMarkdownLite(innerRaw, _depth + 1) : "";
        html.push(`<blockquote>${innerHtml}</blockquote>`);
        continue;
      }

      // Headings.
      const heading = line.match(/^(#{1,6})\s+(.*)$/);
      if (heading) {
        flushList();
        const level = heading[1].length;
        html.push(`<h${level}>${renderInline(heading[2])}</h${level}>`);
        i += 1;
        continue;
      }

      // Unordered list item.
      const ul = line.match(/^\s*[-*]\s+(.*)$/);
      if (ul) {
        pushListItem("ul", lineIndent(line), ul[1]);
        i += 1;
        continue;
      }

      // Ordered list item.
      const ol = line.match(/^\s*\d+\.\s+(.*)$/);
      if (ol) {
        pushListItem("ol", lineIndent(line), ol[1]);
        i += 1;
        continue;
      }

      // GFM pipe table: a row containing "|" immediately followed by a
      // separator row ("| :--- | ---: |" etc.) marks the start of a
      // table -- a bare "|" in ordinary prose has no such separator line
      // after it and falls through to paragraph handling below instead.
      if (/\|/.test(line) && i + 1 < lines.length && isTableSeparatorRow(lines[i + 1])) {
        flushList();
        const headerCells = splitTableRow(line);
        const aligns = splitTableRow(lines[i + 1]).map((c) => {
          const left = c.startsWith(":");
          const right = c.endsWith(":");
          if (left && right) return "center";
          if (right) return "right";
          if (left) return "left";
          return "";
        });
        i += 2;
        const bodyRows = [];
        while (i < lines.length && /\|/.test(lines[i]) && lines[i].trim() !== "") {
          bodyRows.push(splitTableRow(lines[i]));
          i += 1;
        }
        const alignAttr = (idx) => (aligns[idx] ? ` style="text-align:${aligns[idx]}"` : "");
        const headHtml = headerCells.map((c, idx) => `<th${alignAttr(idx)}>${renderInline(c)}</th>`).join("");
        const bodyHtml = bodyRows
          .map((row) => `<tr>${row.map((c, idx) => `<td${alignAttr(idx)}>${renderInline(c)}</td>`).join("")}</tr>`)
          .join("");
        html.push(`<table><thead><tr>${headHtml}</tr></thead><tbody>${bodyHtml}</tbody></table>`);
        continue;
      }

      // Blank line -- paragraph separator, UNLESS a blank line (or run of
      // blank lines) sits between two sibling list items ("loose list"
      // spacing, e.g. an LLM response with a blank line after every
      // numbered item). Peek past the blank run; if the next real line
      // still starts a list item, swallow the blank line(s) and keep the
      // list open rather than closing it -- otherwise one 4-item <ol>
      // would split into four single-item <ol>s, each restarting its own
      // "1." (the exact symptom reported: every item showing as "1.").
      if (line.trim() === "") {
        let j = i + 1;
        while (j < lines.length && lines[j].trim() === "") j += 1;
        const nextLine = j < lines.length ? lines[j] : "";
        const nextContinuesList =
          listStack.length > 0 && (/^\s*[-*]\s+/.test(nextLine) || /^\s*\d+\.\s+/.test(nextLine) || /^\s+```/.test(nextLine));
        if (!nextContinuesList) {
          flushList();
        }
        i += 1;
        continue;
      }

      flushList();

      // Paragraph: gather consecutive non-blank, non-special lines. A
      // line ending in two or more trailing spaces is the standard
      // markdown "hard break" marker (this is what the composer's own
      // richTextToMarkdown emits for a user's Shift+Enter) -- rendered
      // as an actual <br>, not collapsed into the flowing paragraph text
      // the way an ordinary soft-wrapped line is. Each line is run
      // through renderInline SEPARATELY (not after joining the raw
      // markdown first) so formatting that closes before a break and
      // reopens after it -- exactly what richTextToMarkdown produces --
      // renders correctly either way.
      const paraLines = [line];
      i += 1;
      while (
        i < lines.length &&
        lines[i].trim() !== "" &&
        !/^```/.test(lines[i]) &&
        !/^>\s?/.test(lines[i]) &&
        !/^#{1,6}\s+/.test(lines[i]) &&
        !/^\s*[-*]\s+/.test(lines[i]) &&
        !/^\s*\d+\.\s+/.test(lines[i])
      ) {
        paraLines.push(lines[i]);
        i += 1;
      }
      let paragraph = renderInline(paraLines[0].replace(/ {2,}$/, ""));
      for (let j = 1; j < paraLines.length; j += 1) {
        const joiner = / {2,}$/.test(paraLines[j - 1]) ? "<br>" : " ";
        paragraph += joiner + renderInline(paraLines[j].replace(/ {2,}$/, ""));
      }
      html.push(`<p>${paragraph}</p>`);
    }

    flushList();
    return html.join("") || escapeHtml(text);
  }

  // ---------------------------------------------------------------
  // Tabs
  // ---------------------------------------------------------------
  function switchTab(name) {
    state.activeTab = name;
    el.tabBtns.forEach((btn) => {
      const isActive = btn.dataset.tab === name;
      btn.classList.toggle("active", isActive);
      btn.setAttribute("aria-selected", String(isActive));
      if (isActive) btn.scrollIntoView?.({ block: "nearest", inline: "nearest" }); // the tabs scroll sideways when narrow
    });
    el.chatTabPanel.hidden = name !== "chat";
    el.networkTabPanel.hidden = name !== "network";
    el.artifactsTabPanel.hidden = name !== "artifacts";
    el.cloudarchTabPanel.hidden = name !== "cloudarch";
    el.usageTabPanel.hidden = name !== "usage";
    if (el.logsTabPanel) el.logsTabPanel.hidden = name !== "logs";

    if (name !== "network") closeNodeDetail();
    if (name !== "artifacts") closeArtifactDetail();
    if (name !== "usage") closeUsageDetail();
    if (name !== "logs") stopLogsAutoRefresh();

    if (name === "network") {
      // The SVG's viewBox is sized from el.networkCanvasWrap's own
      // clientWidth/clientHeight (see computeNetworkLayout) -- while the
      // panel was hidden that was 0, so the layout has to be redone now
      // that the panel actually has real dimensions to measure.
      renderNetwork();
    } else if (name === "artifacts") {
      // First time this tab is opened (nothing loaded, no error on
      // record yet) -- auto-load the currently selected artifact, same
      // as the Agent Network tab doesn't need an explicit "load" step.
      if (state.dataExplorer.raw === null && !state.dataExplorer.loading && !state.dataExplorer.error) {
        loadArtifact(state.dataExplorer.artifact);
      }
    } else if (name === "cloudarch") {
      // Same "first open auto-loads" convention as the artifacts tab
      // above, and same "SVG was sized 0x0 while hidden" re-render need
      // as the network tab if a diagram was already loaded before this
      // tab was last switched away from. "Attempted" covers all three
      // `kind`s -- exactly one of raw/vertices/tasks is non-null once a
      // load for the current selection has actually finished.
      const d = state.diagram;
      const attempted = d.raw !== null || d.vertices !== null || d.tasks !== null;
      if (!attempted && !d.loading && !d.error) {
        loadDiagram(d.name);
      } else if (attempted) {
        renderDiagram();
      }
    } else if (name === "usage") {
      // Same reason as the network tab above -- the SVG was sized 0x0
      // while this panel was hidden.
      renderUsageChart();
    } else if (name === "logs") {
      loadServerLogs();
      startLogsAutoRefresh();
    }
  }

  el.tabBtns.forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));

  // ---------------------------------------------------------------
  // Tab Visibility (show/hide tabs apart from main chat tab)
  // ---------------------------------------------------------------
  const ALL_OTHER_TABS = ["network", "artifacts", "cloudarch", "usage", "logs"];

  function loadTabVisibility() {
    try {
      const raw = localStorage.getItem("pa_tab_visibility");
      if (raw) {
        const parsed = JSON.parse(raw);
        if (typeof parsed === "object" && parsed !== null) {
          return parsed;
        }
      }
    } catch {
      // ignore JSON parse error
    }
    const defaults = {};
    ALL_OTHER_TABS.forEach((tab) => { defaults[tab] = true; });
    return defaults;
  }

  function saveTabVisibility(visibility) {
    try {
      localStorage.setItem("pa_tab_visibility", JSON.stringify(visibility));
    } catch {
      // ignore storage errors
    }
  }

  function updateTabVisibilityUI() {
    if (!state.tabVisibility) {
      state.tabVisibility = loadTabVisibility();
    }
    const visibility = state.tabVisibility;
    let visibleCount = 0;

    ALL_OTHER_TABS.forEach((tabId) => {
      const isVisible = visibility[tabId] !== false;
      if (isVisible) visibleCount += 1;

      const btn = el.tabBtns.find((b) => b.dataset.tab === tabId);
      if (btn) {
        btn.hidden = !isVisible;
        btn.style.display = isVisible ? "" : "none";
      }

      const chk = el.tabVisibilityDropdown?.querySelector(`input[data-tab-target="${tabId}"]`);
      if (chk) {
        chk.checked = isVisible;
      }
    });

    if (state.activeTab && state.activeTab !== "chat" && visibility[state.activeTab] === false) {
      switchTab("chat");
    }

    if (el.tabVisibilityLabel) {
      if (visibleCount === ALL_OTHER_TABS.length) {
        el.tabVisibilityLabel.textContent = "Tabs: All";
      } else if (visibleCount === 0) {
        el.tabVisibilityLabel.textContent = "Tabs: Chat Only";
      } else {
        el.tabVisibilityLabel.textContent = `Tabs: ${visibleCount + 1}/${ALL_OTHER_TABS.length + 1}`;
      }
    }
  }

  function setAllOtherTabsVisibility(show) {
    if (!state.tabVisibility) {
      state.tabVisibility = loadTabVisibility();
    }
    ALL_OTHER_TABS.forEach((tabId) => {
      state.tabVisibility[tabId] = show;
    });
    saveTabVisibility(state.tabVisibility);
    updateTabVisibilityUI();
  }

  function toggleTabVisibility(tabId, show) {
    if (!state.tabVisibility) {
      state.tabVisibility = loadTabVisibility();
    }
    state.tabVisibility[tabId] = show;
    saveTabVisibility(state.tabVisibility);
    updateTabVisibilityUI();
  }

  function initTabVisibility() {
    state.tabVisibility = loadTabVisibility();
    state.activeTab = state.activeTab || "chat";
    updateTabVisibilityUI();
  }

  // ---------------------------------------------------------------
  // Agent Network -- built entirely from "progress" SSE events (the only
  // ones carrying an "origin"; see streamChat/sendMessage below), tracking
  // which agents/pipelines/tools have been invoked in this session and
  // how they relate to each other, live as the conversation moves on.
  // ---------------------------------------------------------------
  function resetNetwork() {
    state.network = {
      nodes: new Map(),
      edges: new Map(),
      lastLeaf: null,
      activeLeaf: null,
      selectedNode: null,
      turnIndex: 0,
      currentQuery: "",
      view: { x: 0, y: 0, scale: 1 },
      autoFit: true,
    };
    closeNodeDetail();
    renderNetwork();
  }

  // Called once per sendMessage, before the turn's events start arriving,
  // so every invocation recorded during this turn can be traced back to
  // the query that triggered it (shown in the node detail drawer).
  function beginNetworkTurn(query) {
    state.network.turnIndex += 1;
    state.network.currentQuery = query;
  }

  function recordInvocation(origin, text) {
    if (!origin) return;
    const path = origin.split(".").map((s) => s.trim()).filter(Boolean);
    if (path.length === 0) return;

    const net = state.network;
    let id = "";
    for (let depth = 0; depth < path.length; depth += 1) {
      const parentId = id;
      id = id ? `${id}.${path[depth]}` : path[depth];
      if (!net.nodes.has(id)) {
        net.nodes.set(id, { id, label: path[depth], depth, count: 0, invocations: [] });
      }
      if (depth > 0) {
        const edgeKey = `${parentId}|${id}|hierarchy`;
        const edge = net.edges.get(edgeKey) || { from: parentId, to: id, type: "hierarchy", count: 0 };
        edge.count += 1;
        net.edges.set(edgeKey, edge);
      }
    }

    const leaf = id;
    const leafNode = net.nodes.get(leaf);
    leafNode.count += 1;
    leafNode.invocations.push({
      text: text || "",
      timestamp: new Date(),
      turnIndex: net.turnIndex,
      query: net.currentQuery,
    });

    // A "flow"/handoff edge from whichever node was last active to this
    // one -- the only signal available for a backend whose origin has no
    // dotted hierarchy at all (ADK's is a single flat agent name; see
    // _stream_chat_turn's own docstring), and still useful alongside the
    // hierarchy edges above for neuro-san's multi-segment origins, since
    // it captures control actually MOVING to a sibling/unrelated branch,
    // not just nesting. Skipped when the direct parent in THIS path is
    // already the last-active node, so a plain step deeper into the same
    // branch doesn't draw a redundant second edge on top of the
    // hierarchy one that already connects them.
    const directParent = path.length > 1 ? id.slice(0, id.length - path[path.length - 1].length - 1) : null;
    if (net.lastLeaf && net.lastLeaf !== leaf && net.lastLeaf !== directParent) {
      const edgeKey = `${net.lastLeaf}|${leaf}|flow`;
      const edge = net.edges.get(edgeKey) || { from: net.lastLeaf, to: leaf, type: "flow", count: 0 };
      edge.count += 1;
      net.edges.set(edgeKey, edge);
    }
    net.lastLeaf = leaf;
    net.activeLeaf = leaf;
  }

  // Called when a turn ends (done/error/connection lost) so the pulsing
  // "currently active" highlight reflects a turn actually in progress,
  // not whichever node happened to go last.
  function endNetworkTurn() {
    state.network.activeLeaf = null;
    renderNetwork();
  }

  function computeNetworkLayout() {
    const nodes = Array.from(state.network.nodes.values());
    if (nodes.length === 0) return { nodes: [], width: 0, height: 0 };

    const byDepth = new Map();
    nodes.forEach((n) => {
      if (!byDepth.has(n.depth)) byDepth.set(n.depth, []);
      byDepth.get(n.depth).push(n);
    });

    const levelHeight = 110;
    // This project's own agent names run long (CloudArch_Reviewer_Agent,
    // Requirements_Summary_Agent, ...) -- wide enough spacing that
    // truncateLabel's own (also widened) limit doesn't still have to
    // chop most of them down to a couple of words.
    const nodeSpacing = 190;
    const marginX = 80;
    const marginY = 50;

    const maxCols = Math.max(...Array.from(byDepth.values()).map((arr) => arr.length));
    // The NATURAL size of the graph's own content -- not padded up to
    // fill the canvas wrap the way an earlier version of this did. Zoom/
    // pan (see applyNetworkTransform) handles fitting/filling the canvas
    // now, so this only needs to be big enough that a 1-2 node graph
    // doesn't collapse to a single point.
    const width = Math.max(360, marginX * 2 + Math.max(0, maxCols - 1) * nodeSpacing);
    const depths = Array.from(byDepth.keys()).sort((a, b) => a - b);
    const height = Math.max(240, marginY * 2 + Math.max(0, depths.length - 1) * levelHeight);

    const positioned = [];
    depths.forEach((depth) => {
      const rowNodes = byDepth.get(depth); // stable: Map iteration = insertion = first-seen order
      const rowWidth = Math.max(0, rowNodes.length - 1) * nodeSpacing;
      const startX = (width - rowWidth) / 2;
      const y = depths.length === 1 ? height / 2 : marginY + depth * levelHeight;
      rowNodes.forEach((n, i) => {
        const radius = Math.min(26, 15 + Math.log2(n.count + 1) * 4);
        // A node the user has dragged (see startNodeDrag/moveNodeDrag
        // further down) keeps its own last-dropped position instead of
        // the computed grid slot -- recomputed every render regardless,
        // so a newly-grown graph's own layout doesn't fight a dragged
        // node's placement, it's just skipped for any node already moved.
        const x = n.manualX != null ? n.manualX : startX + i * nodeSpacing;
        const finalY = n.manualY != null ? n.manualY : y;
        positioned.push({ ...n, x, y: finalY, radius });
      });
    });

    // The real content bounds, which a dragged node can extend past the
    // natural grid's own width/height -- zoom-to-fit and PNG export both
    // need this, or a node dragged further out than the grid would be
    // clipped/cropped by both.
    const labelPadding = 28; // room below each node for its own label text
    const contentWidth = Math.max(width, ...positioned.map((n) => n.x + n.radius + marginX));
    const contentHeight = Math.max(height, ...positioned.map((n) => n.y + n.radius + labelPadding + marginY));

    return { nodes: positioned, width: contentWidth, height: contentHeight };
  }

  function truncateLabel(label, max = 24) {
    return label.length > max ? `${label.slice(0, max - 1)}…` : label;
  }

  function edgeEndpoint(from, to, radius) {
    const dx = to.x - from.x;
    const dy = to.y - from.y;
    const dist = Math.sqrt(dx * dx + dy * dy) || 1;
    return { x: from.x + (dx / dist) * radius, y: from.y + (dy / dist) * radius };
  }

  const SVG_NS = "http://www.w3.org/2000/svg";

  function renderNetwork() {
    const nodeCount = state.network.nodes.size;
    el.networkTabBadge.hidden = nodeCount === 0;
    el.networkTabBadge.textContent = String(nodeCount);
    el.networkCount.textContent = nodeCount === 0
      ? "No agents invoked yet"
      : `${nodeCount} agent${nodeCount === 1 ? "" : "s"} invoked`;

    if (nodeCount === 0) {
      el.networkEmpty.style.display = "";
      el.networkSvg.setAttribute("hidden", "");
      el.networkSvg.innerHTML = ""; // defense-in-depth: no stale graph content even if hiding it fails
      return;
    }
    el.networkEmpty.style.display = "none";
    // The "hidden" IDL property doesn't reliably reflect onto a
    // namespaced SVG element in every engine the way it does for plain
    // HTML elements (confirmed directly: el.networkSvg.hidden = false
    // left the content attribute in place) -- toggle the attribute
    // itself instead, which has no such ambiguity.
    el.networkSvg.removeAttribute("hidden");

    const { nodes, width, height } = computeNetworkLayout();
    const byId = new Map(nodes.map((n) => [n.id, n]));
    // Stashed for Export PNG, same pattern as state.diagram.contentWidth/
    // contentHeight -- the FULL graph's own natural (now drag-aware) size,
    // not whatever's currently zoomed/panned into view.
    state.network.contentWidth = width;
    state.network.contentHeight = height;

    // The SVG's own viewBox is pinned 1:1 to the canvas wrap's actual
    // pixel size -- NOT the graph content's size -- so the zoom/pan
    // transform below (applied to #networkViewport, not the viewBox
    // itself) can work in plain screen-pixel-equivalent units instead of
    // juggling two different coordinate systems.
    const wrapWidth = el.networkCanvasWrap.clientWidth || 600;
    const wrapHeight = el.networkCanvasWrap.clientHeight || 400;
    el.networkSvg.setAttribute("viewBox", `0 0 ${wrapWidth} ${wrapHeight}`);
    el.networkSvg.innerHTML = "";

    const defs = document.createElementNS(SVG_NS, "defs");
    defs.innerHTML = `
      <marker id="netArrowHierarchy" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M0,0 L10,5 L0,10 Z" class="net-arrow-hierarchy"></path>
      </marker>
      <marker id="netArrowFlow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M0,0 L10,5 L0,10 Z" class="net-arrow-flow"></path>
      </marker>
    `;
    el.networkSvg.appendChild(defs);

    const viewport = document.createElementNS(SVG_NS, "g");
    viewport.setAttribute("id", "networkViewport");

    const edgeGroup = document.createElementNS(SVG_NS, "g");
    for (const edge of state.network.edges.values()) {
      const from = byId.get(edge.from);
      const to = byId.get(edge.to);
      if (!from || !to) continue;
      const start = edgeEndpoint(from, to, from.radius);
      const end = edgeEndpoint(to, from, to.radius + 6);
      const line = document.createElementNS(SVG_NS, "line");
      line.setAttribute("x1", String(start.x));
      line.setAttribute("y1", String(start.y));
      line.setAttribute("x2", String(end.x));
      line.setAttribute("y2", String(end.y));
      line.setAttribute("class", `net-edge net-edge-${edge.type}`);
      line.setAttribute("marker-end", edge.type === "hierarchy" ? "url(#netArrowHierarchy)" : "url(#netArrowFlow)");
      edgeGroup.appendChild(line);
    }
    viewport.appendChild(edgeGroup);

    const nodeGroup = document.createElementNS(SVG_NS, "g");
    for (const node of nodes) {
      const isActive = node.id === state.network.activeLeaf;
      const isSelected = node.id === state.network.selectedNode;
      const classes = ["net-node"];
      if (isActive) classes.push("net-node-active");
      if (isSelected) classes.push("net-node-selected");

      const g = document.createElementNS(SVG_NS, "g");
      g.setAttribute("class", classes.join(" "));
      g.setAttribute("transform", `translate(${node.x}, ${node.y})`);
      g.setAttribute("tabindex", "0");
      g.setAttribute("role", "button");
      g.setAttribute("aria-label", `${node.label}, invoked ${node.count} time${node.count === 1 ? "" : "s"}`);
      // Drag-to-reposition AND click-to-open-details share the same
      // pointerdown -- see startNodeDrag's own docstring for why this
      // replaces a plain "click" listener entirely rather than living
      // alongside one.
      g.addEventListener("pointerdown", (event) => startNodeDrag(event, node));
      g.addEventListener("pointerenter", (event) => scheduleInstructionsHover(node, event.clientX, event.clientY));
      g.addEventListener("pointermove", (event) => repositionHoverTooltipIfShowing(node, event.clientX, event.clientY));
      g.addEventListener("pointerleave", () => cancelInstructionsHover(node.id));
      g.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          showNodeDetail(node.id);
        }
      });

      if (isActive) {
        const pulse = document.createElementNS(SVG_NS, "circle");
        pulse.setAttribute("r", String(node.radius));
        pulse.setAttribute("class", "net-node-pulse");
        g.appendChild(pulse);
      }

      const circle = document.createElementNS(SVG_NS, "circle");
      circle.setAttribute("r", String(node.radius));
      circle.setAttribute("class", "net-node-circle");
      g.appendChild(circle);

      const title = document.createElementNS(SVG_NS, "title");
      title.textContent = `${node.id}\nInvoked ${node.count} time${node.count === 1 ? "" : "s"} — click for details`;
      g.appendChild(title);

      if (node.count > 1) {
        const countLabel = document.createElementNS(SVG_NS, "text");
        countLabel.setAttribute("class", "net-node-count");
        countLabel.setAttribute("text-anchor", "middle");
        countLabel.setAttribute("dy", "3.5");
        countLabel.textContent = String(node.count);
        g.appendChild(countLabel);
      }

      const label = document.createElementNS(SVG_NS, "text");
      label.setAttribute("class", "net-node-label");
      label.setAttribute("text-anchor", "middle");
      label.setAttribute("dy", String(node.radius + 16));
      label.textContent = truncateLabel(node.label);
      g.appendChild(label);

      nodeGroup.appendChild(g);
    }
    viewport.appendChild(nodeGroup);
    el.networkSvg.appendChild(viewport);

    if (state.network.autoFit) {
      computeFitView(width, height, wrapWidth, wrapHeight);
    }
    applyNetworkTransform();
  }

  // ---------------------------------------------------------------
  // Zoom / pan -- the +/-/reset controls and drag-to-pan/wheel-zoom this
  // section implements all just adjust state.network.view (x, y, scale)
  // and re-apply it as a transform on #networkViewport; the graph's own
  // node positions (computeNetworkLayout) never change. autoFit stays
  // true (recomputing a "fit everything" view on every render, so newly
  // streamed-in nodes never end up off-screen) until the user manually
  // zooms or pans, at which point their view is left alone until they
  // click Reset.
  // ---------------------------------------------------------------
  const ZOOM_STEP = 1.3;
  const MIN_SCALE = 0.2;
  const MAX_SCALE = 3;

  function computeFitView(contentWidth, contentHeight, wrapWidth, wrapHeight) {
    const padding = 32;
    const scale = Math.min(
      1.15, // don't blow a 1-2 node graph up past a sensible size just because the canvas is big
      Math.max(MIN_SCALE, Math.min(
        (wrapWidth - padding * 2) / contentWidth,
        (wrapHeight - padding * 2) / contentHeight,
      )),
    );
    state.network.view = {
      scale,
      x: (wrapWidth - contentWidth * scale) / 2,
      y: (wrapHeight - contentHeight * scale) / 2,
    };
  }

  function applyNetworkTransform() {
    const viewport = document.getElementById("networkViewport");
    if (!viewport) return;
    const { x, y, scale } = state.network.view;
    viewport.setAttribute("transform", `translate(${x}, ${y}) scale(${scale})`);
  }

  function zoomBy(factor) {
    if (state.network.nodes.size === 0) return;
    const wrapWidth = el.networkCanvasWrap.clientWidth || 600;
    const wrapHeight = el.networkCanvasWrap.clientHeight || 400;
    const view = state.network.view;
    const newScale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, view.scale * factor));
    // Zoom around the canvas's own center, not the content's origin --
    // keeps whatever's currently in the middle of the view in the middle
    // after zooming, instead of the view drifting toward a corner.
    const cx = wrapWidth / 2;
    const cy = wrapHeight / 2;
    const contentCx = (cx - view.x) / view.scale;
    const contentCy = (cy - view.y) / view.scale;
    state.network.view = {
      scale: newScale,
      x: cx - contentCx * newScale,
      y: cy - contentCy * newScale,
    };
    state.network.autoFit = false;
    applyNetworkTransform();
  }

  function resetNetworkView() {
    state.network.autoFit = true;
    renderNetwork();
  }

  function autoArrangeNetwork() {
    if (state.network.nodes.size === 0) return;
    for (const node of state.network.nodes.values()) {
      delete node.manualX;
      delete node.manualY;
    }
    state.network.autoFit = true;
    state.network.view = { x: 0, y: 0, scale: 1 };
    renderNetwork();
    toast("Network layout auto-arranged.");
  }

  el.networkZoomInBtn.addEventListener("click", () => zoomBy(ZOOM_STEP));
  el.networkZoomOutBtn.addEventListener("click", () => zoomBy(1 / ZOOM_STEP));
  if (el.networkAutoArrangeZoomBtn) el.networkAutoArrangeZoomBtn.addEventListener("click", autoArrangeNetwork);
  el.networkResetViewBtn.addEventListener("click", resetNetworkView);
  if (el.networkAutoArrangeBtn) el.networkAutoArrangeBtn.addEventListener("click", autoArrangeNetwork);

  const NETWORK_EXPORT_SCALE = 2; // 2x pixel density, matching the Cloud Architecture tab's own export

  // Deliberately LIGHT-THEME LITERALS, not this page's current resolved
  // CSS variables -- same reasoning as the Diagrams tab's own
  // diagramExportStyle (see its comment): the background painted below
  // is a fixed light color regardless of theme, so text/line colors must
  // match that fixed background unconditionally too, not whatever the
  // live theme (e.g. dark mode, where --text resolves to near-white)
  // happens to currently be.
  function networkExportStyle() {
    const fontFamily = getComputedStyle(document.documentElement).getPropertyValue("--font").trim() || "sans-serif";
    return `
      .net-edge { stroke-width: 1.6; fill: none; }
      .net-edge-hierarchy { stroke: #4f5eff; opacity: 0.6; }
      .net-edge-flow { stroke: #9299a8; stroke-dasharray: 4 4; }
      .net-arrow-hierarchy { fill: #4f5eff; }
      .net-arrow-flow { fill: #9299a8; }
      .net-node-circle { fill: #ffffff; stroke: #d2d5dc; stroke-width: 1.6; }
      .net-node.net-node-active .net-node-circle { stroke: #4f5eff; fill: #eef0ff; }
      .net-node.net-node-selected .net-node-circle { stroke: #4f5eff; stroke-width: 2.4; }
      .net-node-pulse { display: none; } /* a live "currently active" animation has no meaning in a static export */
      .net-node-label { font-size: 10.5px; font-weight: 650; fill: #1b1d22; font-family: ${fontFamily}; }
      .net-node-count { font-size: 9px; font-weight: 700; fill: #ffffff; font-family: ${fontFamily}; }
    `;
  }

  // Exports the FULL graph (not whatever's currently zoomed/panned into
  // view, and including any manually dragged node positions -- see
  // computeNetworkLayout's own content-bounds comment) as a PNG. Mirrors
  // exportDiagramPng further down exactly -- clones the live SVG rather
  // than re-rendering from scratch, so the export always matches what's
  // on screen (minus zoom/pan) with zero duplicated drawing logic.
  async function exportNetworkPng() {
    const { contentWidth, contentHeight } = state.network;
    if (!contentWidth || !contentHeight || el.networkSvg.hasAttribute("hidden")) {
      toast("No agents invoked yet.");
      return;
    }

    const clone = el.networkSvg.cloneNode(true);
    clone.removeAttribute("hidden");
    clone.setAttribute("viewBox", `0 0 ${contentWidth} ${contentHeight}`);
    clone.setAttribute("width", String(contentWidth));
    clone.setAttribute("height", String(contentHeight));

    const viewport = clone.querySelector("#networkViewport");
    if (viewport) viewport.setAttribute("transform", "translate(0, 0) scale(1)");

    const bg = document.createElementNS(SVG_NS, "rect");
    bg.setAttribute("width", String(contentWidth));
    bg.setAttribute("height", String(contentHeight));
    bg.setAttribute("fill", "#f5f6f8");
    clone.insertBefore(bg, clone.firstChild);

    const styleEl = document.createElementNS(SVG_NS, "style");
    styleEl.textContent = networkExportStyle();
    clone.insertBefore(styleEl, clone.firstChild);

    const svgText = new XMLSerializer().serializeToString(clone);
    const img = new Image();
    try {
      await new Promise((resolve, reject) => {
        img.onload = resolve;
        img.onerror = () => reject(new Error("Could not render the graph for export."));
        img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svgText)}`;
      });
    } catch (err) {
      toast((err && err.message) || "Export failed.");
      return;
    }

    const canvas = document.createElement("canvas");
    canvas.width = Math.round(contentWidth * NETWORK_EXPORT_SCALE);
    canvas.height = Math.round(contentHeight * NETWORK_EXPORT_SCALE);
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#f5f6f8";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);

    canvas.toBlob(async (blob) => {
      if (!blob) {
        toast("Export failed.");
        return;
      }
      const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
      const filename = `agent-network-${stamp}.png`;
      const result = await saveFile(blob, filename, { description: "PNG image", accept: { "image/png": [".png"] } });
      if (result === "picker") toast("Graph exported.");
      else if (result === "download") toast("Graph downloaded.");
    }, "image/png");
  }

  el.networkExportBtn.addEventListener("click", exportNetworkPng);

  el.networkCanvasWrap.addEventListener("wheel", (event) => {
    if (state.network.nodes.size === 0) return;
    event.preventDefault();
    zoomBy(event.deltaY < 0 ? 1.12 : 1 / 1.12);
  }, { passive: false });

  let panPointerId = null;
  let panStart = null;

  el.networkSvg.addEventListener("pointerdown", (event) => {
    if (event.target.closest(".net-node")) return; // let node drags through, not a pan start
    if (state.network.nodes.size === 0) return;
    panPointerId = event.pointerId;
    panStart = { clientX: event.clientX, clientY: event.clientY, viewX: state.network.view.x, viewY: state.network.view.y };
    el.networkSvg.setPointerCapture(event.pointerId);
    el.networkSvg.classList.add("panning");
  });
  el.networkSvg.addEventListener("pointermove", (event) => {
    if (nodeDrag && nodeDrag.pointerId === event.pointerId) {
      moveNodeDrag(event);
      return;
    }
    if (panPointerId !== event.pointerId || !panStart) return;
    state.network.view = {
      ...state.network.view,
      x: panStart.viewX + (event.clientX - panStart.clientX),
      y: panStart.viewY + (event.clientY - panStart.clientY),
    };
    state.network.autoFit = false;
    applyNetworkTransform();
  });
  function endPan(event) {
    if (nodeDrag && nodeDrag.pointerId === event.pointerId) {
      endNodeDrag(event);
      return;
    }
    if (panPointerId !== event.pointerId) return;
    panPointerId = null;
    panStart = null;
    el.networkSvg.classList.remove("panning");
  }
  el.networkSvg.addEventListener("pointerup", endPan);
  el.networkSvg.addEventListener("pointercancel", endPan);

  // ---------------------------------------------------------------
  // Drag-to-reposition a node. Shares #networkSvg's OWN pointer capture
  // (set on that stable element, never torn down/recreated) rather than
  // capturing on the node's own <g> -- renderNetwork() rebuilds every <g>
  // from scratch on each call (including the ones triggered mid-drag by
  // moveNodeDrag below), so a capture held by the <g> itself would be
  // silently released the instant that element gets replaced, cutting the
  // drag off mid-gesture. #networkSvg's existing pan pointermove/pointerup
  // listeners just above dispatch into this instead of their own pan logic
  // whenever a node drag is in progress (see both functions' own checks),
  // so there's exactly one pointer-capture owner at a time, never both.
  //
  // Doubles as click-to-open-details: a pointerdown+pointerup with no real
  // movement (see the MOVE_THRESHOLD check in moveNodeDrag) opens the node
  // detail drawer instead of having left a dragged position -- this
  // replaces the plain "click" listener a node's <g> used to have, since a
  // browser's native click fires on ANY pointerdown+pointerup pair landing
  // on the same element regardless of how far the pointer traveled in
  // between, which would have also fired after a genuine drag.
  // ---------------------------------------------------------------
  const NODE_DRAG_MOVE_THRESHOLD = 3; // px, in content space -- below this, treat as a click, not a drag
  let nodeDrag = null;

  function startNodeDrag(event, node) {
    event.stopPropagation(); // never let #networkSvg's own pointerdown listener also start a pan
    cancelInstructionsHover(node.id); // a tooltip mid-drag would just be visual noise
    nodeDrag = {
      pointerId: event.pointerId, nodeId: node.id,
      startClientX: event.clientX, startClientY: event.clientY,
      startX: node.x, startY: node.y, moved: false,
    };
    el.networkSvg.setPointerCapture(event.pointerId);
  }

  function moveNodeDrag(event) {
    const scale = state.network.view.scale || 1;
    const dx = (event.clientX - nodeDrag.startClientX) / scale;
    const dy = (event.clientY - nodeDrag.startClientY) / scale;
    if (!nodeDrag.moved && (Math.abs(dx) > NODE_DRAG_MOVE_THRESHOLD || Math.abs(dy) > NODE_DRAG_MOVE_THRESHOLD)) {
      nodeDrag.moved = true;
      state.network.autoFit = false; // a re-fit mid-drag would fight the user's own drag with a competing view change
    }
    if (!nodeDrag.moved) return;
    const stored = state.network.nodes.get(nodeDrag.nodeId);
    if (!stored) return;
    const minCoord = 40; // keeps a dragged node from crossing into negative content-space coordinates, which this SVG's own 0,0-anchored canvas has no way to render
    stored.manualX = Math.max(minCoord, nodeDrag.startX + dx);
    stored.manualY = Math.max(minCoord, nodeDrag.startY + dy);
    renderNetwork();
  }

  function endNodeDrag(event) {
    el.networkSvg.releasePointerCapture(event.pointerId);
    const wasMoved = nodeDrag.moved;
    const nodeId = nodeDrag.nodeId;
    nodeDrag = null;
    if (wasMoved) {
      renderNetwork(); // final settle, in case the triggering move event's own render was superseded by a later one
    } else {
      showNodeDetail(nodeId);
    }
  }

  // ---------------------------------------------------------------
  // Hover-to-preview a node's real agent instructions (its HOCON/ADK
  // system prompt) -- GET /agents/<name>/instructions, backed by this
  // project's own cli.py Flask route, which resolves the name against
  // every registries/*.hocon file. `node.label` (the LAST segment of a
  // node's dotted id, e.g. "CloudArch_Agent" out of
  // "CloudArch_Pipeline.CloudArch_Agent") is what that route expects --
  // agent names are unique across this project's own registries, so the
  // short name alone is enough, no need to resolve the full dotted path.
  //
  // Results are cached by name for the rest of this page's lifetime --
  // an agent's own instructions don't change while this tab is open, so
  // re-fetching on every single hover of the same node would be wasted
  // work. A short hover-intent delay (HOVER_DELAY_MS) avoids firing a
  // fetch for every node the pointer merely passes over while moving
  // toward somewhere else on the canvas.
  // ---------------------------------------------------------------
  const HOVER_DELAY_MS = 250;
  const agentInstructionsCache = new Map(); // name -> {status: "ok"|"error", instructions, description, sourceFile, error}
  let hoverTimer = null;
  let hoveredNodeId = null;

  function scheduleInstructionsHover(node, clientX, clientY) {
    if (nodeDrag) return; // mid-drag -- a tooltip popping up would just be noise
    hoveredNodeId = node.id;
    clearTimeout(hoverTimer);
    hoverTimer = setTimeout(() => showInstructionsTooltip(node, clientX, clientY), HOVER_DELAY_MS);
  }

  function repositionHoverTooltipIfShowing(node, clientX, clientY) {
    if (hoveredNodeId !== node.id || el.netHoverTooltip.hidden) return;
    positionHoverTooltip(clientX, clientY);
  }

  function cancelInstructionsHover(nodeId) {
    if (nodeId != null && hoveredNodeId !== nodeId) return; // a stale leave from a node that isn't the current one
    hoveredNodeId = null;
    clearTimeout(hoverTimer);
    el.netHoverTooltip.hidden = true;
    el.netHoverTooltip.removeAttribute("data-node-label");
  }

  function positionHoverTooltip(clientX, clientY) {
    const tooltip = el.netHoverTooltip;
    const margin = 14;
    let left = clientX + margin;
    let top = clientY + margin;
    const maxLeft = window.innerWidth - tooltip.offsetWidth - margin;
    const maxTop = window.innerHeight - tooltip.offsetHeight - margin;
    if (left > maxLeft) left = Math.max(margin, clientX - tooltip.offsetWidth - margin);
    if (top > maxTop) top = Math.max(margin, maxTop);
    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${top}px`;
  }

  function renderHoverTooltipContent(name, result) {
    const tooltip = el.netHoverTooltip;
    const nameEl = document.createElement("div");
    nameEl.className = "net-hover-tooltip-name";
    nameEl.textContent = name;
    tooltip.innerHTML = "";
    tooltip.appendChild(nameEl);

    if (result.status === "loading") {
      const body = document.createElement("div");
      body.className = "net-hover-tooltip-body";
      body.textContent = "Loading instructions…";
      tooltip.appendChild(body);
      return;
    }
    if (result.status === "error") {
      const body = document.createElement("div");
      body.className = "net-hover-tooltip-body net-hover-tooltip-error";
      body.textContent = result.error;
      tooltip.appendChild(body);
      return;
    }
    if (result.description) {
      const desc = document.createElement("div");
      desc.className = "net-hover-tooltip-desc";
      desc.textContent = result.description;
      tooltip.appendChild(desc);
    }
    const body = document.createElement("div");
    body.className = "net-hover-tooltip-body";
    body.textContent = result.instructions;
    tooltip.appendChild(body);

    if (result.sourceFile) {
      const meta = document.createElement("div");
      meta.className = "net-hover-tooltip-meta";
      meta.textContent = result.sourceFile;
      tooltip.appendChild(meta);
    }
  }

  async function showInstructionsTooltip(node, clientX, clientY) {
    if (hoveredNodeId !== node.id) return; // moved on before the hover-intent delay elapsed
    el.netHoverTooltip.dataset.nodeLabel = node.label;
    el.netHoverTooltip.hidden = false;

    const cached = agentInstructionsCache.get(node.label);
    if (cached) {
      renderHoverTooltipContent(node.label, cached);
      positionHoverTooltip(clientX, clientY);
      return;
    }

    renderHoverTooltipContent(node.label, { status: "loading" });
    positionHoverTooltip(clientX, clientY);

    const baseUrl = currentBaseUrl();
    let result;
    if (!baseUrl) {
      result = { status: "error", error: "Set a Base URL and click Connect first." };
    } else {
      try {
        const res = await fetch(`${baseUrl}/agents/${encodeURIComponent(node.label)}/instructions`, {
          method: "GET",
          headers: { ...authHeaders() },
        });
        const body = await res.json().catch(() => ({}));
        result = res.ok
          ? { status: "ok", instructions: body.instructions, description: body.description, sourceFile: body.source_file }
          : { status: "error", error: body.error || `Request failed (${res.status}).` };
      } catch (err) {
        result = { status: "error", error: (err && err.message) || String(err) };
      }
    }
    agentInstructionsCache.set(node.label, result);
    // Only paint this result if the pointer is still over the SAME node --
    // a fast mouse could have already moved to a different node, or off
    // the graph entirely, before this resolved.
    if (el.netHoverTooltip.dataset.nodeLabel === node.label && hoveredNodeId === node.id) {
      renderHoverTooltipContent(node.label, result);
      positionHoverTooltip(clientX, clientY);
    }
  }

  // ---------------------------------------------------------------
  // Node detail drawer -- "what did this agent/pipeline/tool actually do
  // in this session" for debugging a chat: every recorded invocation
  // (timestamp, the progress note seen, which turn, and the user query
  // that triggered it), not just the aggregate count shown on the node.
  // ---------------------------------------------------------------
  function showNodeDetail(nodeId) {
    const node = state.network.nodes.get(nodeId);
    if (!node) return;

    state.network.selectedNode = nodeId;
    renderNetwork(); // picks up the .net-node-selected ring on the clicked node

    el.nodeDetailTitle.textContent = node.label;
    el.nodeDetailPath.textContent = node.id;

    const baseUrl = currentBaseUrl() || "(not set)";
    el.nodeDetailContext.innerHTML = "";
    const sessionLine = document.createElement("div");
    sessionLine.innerHTML = `Session <code>${escapeHtml(state.sessionId || "none")}</code>`;
    const backendLine = document.createElement("div");
    backendLine.innerHTML = `Backend <code>${escapeHtml(baseUrl)}</code>`;
    el.nodeDetailContext.append(sessionLine, backendLine);

    const firstTurn = node.invocations[0]?.turnIndex;
    const lastInvocation = node.invocations[node.invocations.length - 1];
    el.nodeDetailStats.innerHTML = "";
    const stats = [
      ["Invocations", String(node.count)],
      ["First turn", firstTurn ? `#${firstTurn}` : "—"],
      ["Last seen", lastInvocation ? formatTime(lastInvocation.timestamp) : "—"],
    ];
    for (const [label, value] of stats) {
      const stat = document.createElement("div");
      stat.className = "node-detail-stat";
      stat.innerHTML = `<span class="node-detail-stat-value">${escapeHtml(value)}</span><span class="node-detail-stat-label">${escapeHtml(label)}</span>`;
      el.nodeDetailStats.appendChild(stat);
    }

    el.nodeDetailList.innerHTML = "";
    if (node.invocations.length === 0) {
      const empty = document.createElement("div");
      empty.className = "node-detail-empty";
      empty.textContent = "No recorded activity for this node yet.";
      el.nodeDetailList.appendChild(empty);
    } else {
      // Most recent first -- what you'd want when debugging "what just happened".
      for (const invocation of [...node.invocations].reverse()) {
        const entry = document.createElement("div");
        entry.className = "node-detail-entry";

        const meta = document.createElement("div");
        meta.className = "node-detail-entry-meta";
        meta.innerHTML = `<span>Turn #${invocation.turnIndex}</span><span>${formatTime(invocation.timestamp)}</span>`;
        entry.appendChild(meta);

        const text = document.createElement("div");
        text.className = "node-detail-entry-text";
        text.textContent = invocation.text || "(no progress text)";
        entry.appendChild(text);

        if (invocation.query) {
          const query = document.createElement("div");
          query.className = "node-detail-entry-query";
          query.innerHTML = `<b>Query:</b> ${escapeHtml(invocation.query)}`;
          entry.appendChild(query);
        }

        el.nodeDetailList.appendChild(entry);
      }
    }

    el.nodeDetail.classList.add("open");
  }

  function closeNodeDetail() {
    el.nodeDetail.classList.remove("open");
    if (state.network.selectedNode) {
      state.network.selectedNode = null;
      renderNetwork();
    }
  }

  el.nodeDetailCloseBtn.addEventListener("click", closeNodeDetail);

  // ---------------------------------------------------------------
  // Data explorer -- hierarchical viewer for the Artefact Browser tab's
  // GET /artifacts/<name> ("process", "design", "requirements",
  // "proposal_response", "test_specification", "portfolio_backlog",
  // "enterprise_architecture", "itsm", "finops", or "itsm_maturity",
  // picked via the tab's own dropdown), a read-only
  // snapshot of this project's own output/process_data.json /
  // output/design_data.json / output/requirements_summary.json /
  // output/proposal_response.json / output/test_specification.json /
  // output/portfolio_backlog.json / output/ea_data.json /
  // output/itsm_data.json on whichever backend is connected. Rendered as
  // an expandable tree
  // (root top-left, children expanding down-and-right) built via
  // document.createElement/.textContent -- NOT innerHTML string
  // concatenation -- since the JSON content being displayed is arbitrary
  // backend output and could contain HTML-like strings.
  // ---------------------------------------------------------------
  function isExpandable(value) {
    if (Array.isArray(value)) return value.length > 0;
    return value !== null && typeof value === "object" && Object.keys(value).length > 0;
  }

  function describeType(value) {
    if (value === null) return "null";
    if (Array.isArray(value)) return "array";
    return typeof value;
  }

  // Short, single-line preview for a tree row or a detail-panel field --
  // NOT a recursive dump of a container's contents (that's what expanding
  // the row itself, or clicking into a child, is for).
  function valuePreview(value, max) {
    if (value === null) return "null";
    if (Array.isArray(value)) return `Array (${value.length} item${value.length === 1 ? "" : "s"})`;
    if (typeof value === "object") {
      const n = Object.keys(value).length;
      return `Object (${n} field${n === 1 ? "" : "s"})`;
    }
    if (typeof value === "string") {
      const truncated = value.length > max ? `${value.slice(0, max - 1)}…` : value;
      return JSON.stringify(truncated);
    }
    return String(value);
  }

  async function loadArtifact(name) {
    const baseUrl = currentBaseUrl();
    if (!baseUrl) {
      toast("Set a Base URL and click Connect first.");
      return;
    }
    state.dataExplorer.loading = true;
    state.dataExplorer.error = null;
    // A fresh load starts over -- an expand/selection state (and an open
    // detail panel) built against a PREVIOUS artifact's shape (e.g.
    // switching from Process to Design, or re-running the pipeline) has no
    // guaranteed correspondence to the new data's paths. Cleared up front,
    // not just on success below, so a load that ends in an error doesn't
    // leave the drawer open showing the stale, now-unrelated artifact's
    // node.
    state.dataExplorer.expandedPaths = new Set(["$"]);
    state.dataExplorer.selectedPath = null;
    state.dataExplorer.comparison = null;
    closeArtifactDetail();
    renderArtifactsPanel();
    try {
      const res = await fetch(withSessionIdParam(`${baseUrl}/artifacts/${name}`), {
        method: "GET",
        headers: { ...authHeaders() },
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(body.error || `Request failed (${res.status}).`);
      }
      state.dataExplorer.raw = body.data;
    } catch (err) {
      state.dataExplorer.raw = null;
      state.dataExplorer.error = (err && err.message) || String(err);
    } finally {
      state.dataExplorer.loading = false;
      renderArtifactsPanel();
    }
  }

  function renderArtifactsPanel() {
    const { loading, error, raw, artifact } = state.dataExplorer;

    if (loading) {
      el.artifactsStatus.textContent = "Loading…";
    } else if (error) {
      el.artifactsStatus.textContent = "Error";
    } else if (raw !== null) {
      const count = Array.isArray(raw) ? raw.length : (raw && typeof raw === "object" ? Object.keys(raw).length : 0);
      const noun = Array.isArray(raw) ? "item" : "field";
      el.artifactsStatus.textContent = `Loaded ${count} top-level ${noun}${count === 1 ? "" : "s"}`;
    } else {
      el.artifactsStatus.textContent = "Not loaded";
    }

    const hasData = raw !== null && !loading && !error;
    el.artifactTree.hidden = !hasData;
    el.artifactsEmpty.style.display = hasData ? "none" : "";
    el.assessmentOverview.hidden = !hasData || !["finops", "itsm_maturity", "c2m2", "nist_csf"].includes(artifact);

    if (!hasData) {
      const heading = el.artifactsEmpty.querySelector("h2");
      const body = el.artifactsEmpty.querySelector("p");
      if (loading) {
        heading.textContent = "Loading…";
        body.textContent = `Fetching the ${artifact} pipeline's current output from the connected backend…`;
      } else if (error) {
        heading.textContent = "Couldn't load this artifact";
        body.textContent = error;
      } else {
        heading.textContent = "No data loaded";
        body.textContent = "Pick an artefact from the dropdown above, then click the refresh icon " +
          "to load that pipeline's current saved output from the connected backend.";
      }
      return;
    }

    renderAssessmentOverview(raw, artifact);
    renderArtifactTree();
  }

  function assessmentValue(value) {
    if (value === null || value === undefined || value === "") return "";
    if (typeof value === "number" && Number.isFinite(value)) return value.toLocaleString();
    return typeof value === "string" ? value.trim() : "";
  }

  function assessmentPercent(value) {
    const text = assessmentValue(value);
    if (!text) return "";
    if (text.endsWith("%") || !Number.isFinite(Number(text))) return text;
    return `${text}%`;
  }

  function assessmentMoney(value, currency) {
    const text = assessmentValue(value);
    if (!text) return "";
    if (typeof value === "number" || Number.isFinite(Number(text))) return `${currency} ${text}`;
    return text;
  }

  function assessmentItemText(item) {
    if (typeof item === "string") return item.trim();
    if (!item || typeof item !== "object") return "";
    for (const key of ["title", "action", "recommendation", "practice_name", "name"]) {
      if (typeof item[key] === "string" && item[key].trim()) return item[key].trim();
    }
    return JSON.stringify(item);
  }

  function appendAssessmentMetric(container, label, value, prominent = false) {
    const text = assessmentValue(value);
    if (!text) return;
    const card = document.createElement("div");
    card.className = "assessment-metric" + (prominent ? " assessment-metric-primary" : "");
    const valueNode = document.createElement("strong");
    valueNode.textContent = text;
    const labelNode = document.createElement("span");
    labelNode.textContent = label;
    card.append(valueNode, labelNode);
    container.appendChild(card);
  }

  function appendAssessmentList(container, title, values) {
    if (!Array.isArray(values) || values.length === 0) return;
    const section = document.createElement("section");
    section.className = "assessment-overview-section";
    const heading = document.createElement("h3");
    heading.textContent = title;
    section.appendChild(heading);
    const list = document.createElement("ul");
    for (const item of values.slice(0, 10)) {
      const text = assessmentItemText(item);
      if (!text) continue;
      const row = document.createElement("li");
      row.textContent = text;
      list.appendChild(row);
    }
    if (list.childElementCount === 0) return;
    section.appendChild(list);
    container.appendChild(section);
  }

  // Recommendations as CSV, one row each, for import into a tracker. Text that a
  // spreadsheet would run as a formula is prefixed with an apostrophe.
  function assessmentActionsCsv(data) {
    const rows = Array.isArray(data?.actionable_recommendations)
      ? data.actionable_recommendations.filter((row) => row && typeof row === "object") : [];
    if (rows.length === 0) return "";
    const currency = assessmentValue(data.executive_summary?.currency) || "USD";
    const columns = [
      ["ID", (row) => row.id ?? row.recommendation_id],
      ["Priority", (row) => row.priority],
      ["Action", (row) => row.title ?? row.recommendation ?? row.action],
      ["Domain", (row) => row.domain],
      ["Capability / practice", (row) => row.capability ?? row.practice ?? row.category],
      ["Horizon", (row) => row.horizon],
      ["Effort", (row) => row.effort],
      ["Financial impact", (row) => row.financial_impact],
      ["Operational impact", (row) => row.operational_impact],
      [`Estimated annual benefit (${currency})`, (row) => row.estimated_annual_savings_usd ?? row.benefit_expected_usd],
      [`Lowest benefit (${currency})`, (row) => row.benefit_low_usd],
      [`Highest benefit (${currency})`, (row) => row.benefit_high_usd],
      ["Confidence", (row) => row.confidence],
      ["Finding ID", (row) => row.finding_id],
      ["Action plan", (row) => row.action_plan],
      ["Owner", (row) => row.owner],
      ["Success measure", (row) => row.success_measure],
    ];
    const cell = (value) => {
      if (value === null || value === undefined) return "";
      if (typeof value === "number") return String(value);
      let text = Array.isArray(value) ? value.map(assessmentItemText).join("\n")
        : typeof value === "object" ? JSON.stringify(value) : String(value);
      if (/^\s*[=+\-@]/.test(text) || /^[\t\r]/.test(text)) text = `'${text}`;
      return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
    };
    const lines = [columns.map(([label]) => cell(label))];
    for (const row of rows) lines.push(columns.map(([, read]) => cell(read(row))));
    return lines.map((line) => line.join(",")).join("\r\n") + "\r\n";
  }

  function assessmentLabel(key) {
    return key.replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
  }

  // Which assessment a parsed JSON file holds, or "" if it isn't one.
  function assessmentKind(data) {
    const isObject = (value) => value && typeof value === "object" && !Array.isArray(value);
    if (!isObject(data) || !isObject(data.executive_summary)) return "";
    if (data.assessment_type === "c2m2" || isObject(data.c2m2_domains)) return "c2m2";
    if (data.assessment_type === "nist_csf" || isObject(data.csf_functions)) return "nist_csf";
    if (isObject(data.service_management_domains)) return "itsm_maturity";
    if (isObject(data.domains)) return "finops";
    return "";
  }

  // What changed between two assessments of the same kind. Mirrors the server's
  // compare_assessment_to_baseline: a value present on one side only is
  // "not comparable", and a rating that moved while the captured inputs did not
  // is "re-rated" -- neither is progress.
  function compareAssessments(before, after, artifact) {
    const isFinOps = artifact === "finops";
    const object = (value) => (value && typeof value === "object" && !Array.isArray(value) ? value : {});
    const score = (value) => (value === null || value === undefined || value === "" ? null : maturityLabelToNum(value, artifact));
    const change = (from, to) => {
      if (from === null || to === null) return "not comparable";
      if (from === to) return "unchanged";
      return to > from ? "improved" : "declined";
    };
    const canonical = (value) => {
      if (Array.isArray(value)) return value.map(canonical);
      if (!value || typeof value !== "object") return value;
      return Object.fromEntries(Object.keys(value).sort().map((key) => [key, canonical(value[key])]));
    };
    const inputs = (domain) => JSON.stringify(canonical(Object.fromEntries(Object.entries(domain).filter(([key, value]) =>
      !["maturity", "evidence_confidence"].includes(key) && value !== null && value !== ""
      && !(Array.isArray(value) && value.length === 0)))));
    const union = (a, b) => [...new Set([...Object.keys(a), ...Object.keys(b)])];

    const oldSummary = object(before.executive_summary);
    const newSummary = object(after.executive_summary);
    const overall = {
      name: "Overall score", before: oldSummary.maturity_score, after: newSummary.maturity_score,
      change: change(score(oldSummary.maturity_score), score(newSummary.maturity_score)),
    };

    const domainsKey = isFinOps
      ? "domains"
      : artifact === "c2m2"
        ? "c2m2_domains"
        : artifact === "nist_csf"
          ? "csf_functions"
          : "service_management_domains";
    const oldDomains = object(before[domainsKey]);
    const newDomains = object(after[domainsKey]);
    const domains = [];
    for (const key of union(oldDomains, newDomains)) {
      const from = object(oldDomains[key]);
      const to = object(newDomains[key]);
      if (!assessmentValue(from.maturity) && !assessmentValue(to.maturity)) continue;
      let result = change(score(from.maturity), score(to.maturity));
      if (["improved", "declined"].includes(result) && inputs(from) === inputs(to)) result = "re-rated";
      domains.push({ name: assessmentLabel(key), before: from.maturity, after: to.maturity, change: result });
    }

    const itemsKey = isFinOps ? "capabilities" : artifact === "nist_csf" ? "category_assessments" : "practice_assessments";
    const itemNameKey = isFinOps ? "capability" : artifact === "nist_csf" ? "category" : "practice";
    const scores = (data) => {
      const found = {};
      const rows = data[itemsKey];
      for (const row of Array.isArray(rows) ? rows : []) {
        const label = assessmentValue(row?.[itemNameKey]) || assessmentValue(row?.name) || assessmentValue(row?.id);
        const value = assessedItemScore(row, "current", artifact);
        if (label && value !== null) found[label.toLowerCase()] = { label, value };
      }
      return found;
    };
    const oldScores = scores(before);
    const newScores = scores(after);
    const items = union(oldScores, newScores)
      .map((key) => ({
        name: (newScores[key] || oldScores[key]).label,
        before: oldScores[key]?.value,
        after: newScores[key]?.value,
        change: change(score(oldScores[key]?.value), score(newScores[key]?.value)),
      }))
      .filter((entry) => entry.change !== "unchanged");

    // Shown as plain before/after: whether a higher value is better differs per KPI.
    const kpiValues = (data) => {
      const found = {};
      if (!isFinOps) {
        for (const [key, value] of Object.entries(object(data.operational_kpis))) {
          const text = assessmentValue(value);
          if (text) found[key] = text;
        }
      }
      for (const block of Object.values(object(data[domainsKey]))) {
        for (const [key, value] of Object.entries(object(block))) {
          if (isFinOps ? !/_(percentage|count)$/.test(key) : !/_(percentage|pct|minutes|hours|days|count|ratio|rate)$/.test(key)) continue;
          const text = assessmentValue(value);
          if (text && !found[key]) found[key] = text;
        }
      }
      return found;
    };
    const oldKpis = kpiValues(before);
    const newKpis = kpiValues(after);
    const kpis = union(oldKpis, newKpis)
      .filter((key) => oldKpis[key] !== newKpis[key])
      .map((key) => ({ name: assessmentLabel(key), before: oldKpis[key], after: newKpis[key], change: "" }));

    const caveats = [];
    const organization = (data) => assessmentValue(object(data.document_metadata).organization_name);
    if (organization(before).toLowerCase() !== organization(after).toLowerCase()) {
      caveats.push(`Organization differs: "${organization(before)}" in the file, "${organization(after)}" now.`);
    }
    const weightsKey = isFinOps ? "capability_weights" : artifact === "nist_csf" ? "category_weights" : "practice_weights";
    const weights = (data) => JSON.stringify(canonical(object(data[weightsKey])));
    if (weights(before) !== weights(after)) {
      caveats.push("Scoring weights changed, so part of the overall score change may come from weighting.");
    }
    if (domains.some((entry) => entry.change === "not comparable")) {
      caveats.push("Some domains are rated on one side only, which affects the overall score.");
    }
    if (domains.some((entry) => entry.change === "re-rated")) {
      caveats.push("Domains marked re-rated changed rating without any change to their captured inputs, "
        + "which may also move the overall score.");
    }
    return { overall, domains, items, kpis, caveats };
  }

  function appendAssessmentChanges(container, title, entries) {
    if (entries.length === 0) return;
    const section = document.createElement("section");
    section.className = "assessment-overview-section assessment-domain-scores assessment-changes";
    const heading = document.createElement("h3");
    heading.textContent = title;
    const list = document.createElement("ul");
    for (const entry of entries) {
      const row = document.createElement("li");
      const name = document.createElement("span");
      name.textContent = entry.name;
      const value = document.createElement("strong");
      const beforeText = assessmentValue(entry.before) || "not captured";
      const afterText = assessmentValue(entry.after) || "not captured";
      value.textContent = (beforeText === afterText ? afterText : `${beforeText} → ${afterText}`)
        + (entry.change ? ` (${entry.change})` : "");
      if (entry.change === "improved" || entry.change === "declined") value.className = `assessment-${entry.change}`;
      row.append(name, value);
      list.appendChild(row);
    }
    section.append(heading, list);
    container.appendChild(section);
  }

  function appendAssessmentComparison(overview, data, artifact) {
    const comparison = state.dataExplorer.comparison;
    if (!comparison) return;
    const result = compareAssessments(comparison.data, data, artifact);
    const panel = document.createElement("div");
    panel.className = "assessment-comparison";
    const heading = document.createElement("h2");
    heading.textContent = `Changes since ${comparison.filename}`;
    panel.appendChild(heading);
    for (const caveat of result.caveats) {
      const note = document.createElement("p");
      note.className = "assessment-caveat";
      note.textContent = caveat;
      panel.appendChild(note);
    }
    appendAssessmentChanges(panel, "Overall and domains", [result.overall, ...result.domains]);
    appendAssessmentChanges(
      panel,
      artifact === "finops"
        ? "Capability scores that changed"
        : artifact === "nist_csf"
          ? "Category scores that changed"
          : artifact === "c2m2"
            ? "Objective scores that changed"
            : "Practice scores that changed",
      result.items,
    );
    appendAssessmentChanges(panel, "Metrics that changed", result.kpis);
    overview.appendChild(panel);
  }

  async function exportAssessmentActions() {
    const { raw, artifact } = state.dataExplorer;
    const csv = assessmentActionsCsv(raw);
    if (!csv) return;
    // The byte order mark makes Excel read the file as UTF-8.
    const blob = new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" });
    const result = await saveFile(blob, `${artifact}_actions.csv`, {
      description: "CSV file", accept: { "text/csv": [".csv"] },
    });
    if (result) toast("Actions exported.");
  }

  function chooseAssessmentToCompare() {
    const { artifact, raw } = state.dataExplorer;
    const input = document.createElement("input");
    input.type = "file";
    input.accept = ".json,application/json";
    input.addEventListener("change", async () => {
      const file = input.files && input.files[0];
      if (!file) return;
      let data = null;
      try {
        data = JSON.parse((await file.text()).replace(/^\uFEFF/, ""));
      } catch {
        toast("That file isn't valid JSON.");
        return;
      }
      if (state.dataExplorer.raw !== raw) return; // another artifact was loaded meanwhile
      if (assessmentKind(data) !== artifact) {
        const expectedLabel = artifact === "finops"
          ? "a FinOps"
          : artifact === "c2m2"
            ? "a C2M2"
            : artifact === "nist_csf"
              ? "a NIST CSF 2.0"
              : "an ITSM maturity";
        toast(`That file isn't ${expectedLabel} assessment.`);
        return;
      }
      state.dataExplorer.comparison = { filename: file.name, data };
      renderAssessmentOverview(raw, artifact);
      el.assessmentOverview.scrollTop = 0;
    });
    input.click();
  }

  function appendAssessmentActions(overview, data) {
    const bar = document.createElement("div");
    bar.className = "assessment-actions";
    const addButton = (label, title, onClick) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn-secondary";
      button.textContent = label;
      button.title = title;
      button.addEventListener("click", onClick);
      bar.appendChild(button);
    };
    if (assessmentActionsCsv(data)) {
      addButton("Export actions (CSV)", "Save the recommendations as a spreadsheet", exportAssessmentActions);
    }
    addButton(
      "Ask confidence & gaps",
      "Ask the assistant for the confidence level, why, assumptions made, and gaps to increase confidence",
      () => queryAssessmentConfidenceInChat(state.dataExplorer.artifact),
    );
    addButton("Compare…", "Compare with an assessment JSON you downloaded earlier", chooseAssessmentToCompare);
    if (state.dataExplorer.comparison) {
      addButton("Clear comparison", "Hide the comparison", () => {
        state.dataExplorer.comparison = null;
        renderAssessmentOverview(data, state.dataExplorer.artifact);
      });
    }
    overview.appendChild(bar);
  }

  // How many of the C2M2 practices or NIST CSF 2.0 subcategories have been answered, and with what.
  function practiceResponseCounts(data) {
    const counts = new Map(["Fully", "Largely", "Partially", "Not"].map((name) => [`${name} Implemented`, 0]));
    const nist = Array.isArray(data?.subcategory_responses);
    const rows = nist ? data.subcategory_responses : data?.practice_responses;
    for (const row of Array.isArray(rows) ? rows : []) {
      const response = assessmentValue(row?.response);
      if (counts.has(response)) counts.set(response, counts.get(response) + 1);
    }
    const answered = [...counts.values()].reduce((sum, count) => sum + count, 0);
    return answered ? [nist ? ["Subcategories answered", `${answered} of 106`] : ["Practices answered", `${answered} of 356`], ...counts] : [];
  }

  function appendPracticeResponses(overview, data) {
    const rows = practiceResponseCounts(data);
    if (!rows.length) return;
    const section = document.createElement("section");
    section.className = "assessment-overview-section assessment-domain-scores";
    const heading = document.createElement("h3");
    heading.textContent = Array.isArray(data?.subcategory_responses) ? "Subcategory self-evaluation" : "Practice self-evaluation";
    const list = document.createElement("ul");
    for (const [label, value] of rows) {
      const row = document.createElement("li");
      const name = document.createElement("span");
      name.textContent = label;
      const count = document.createElement("strong");
      count.textContent = String(value);
      row.append(name, count);
      list.appendChild(row);
    }
    section.append(heading, list);
    overview.appendChild(section);
  }

  let assessmentConfidenceReqSeq = 0;

  const ASSESSMENT_CONFIDENCE_ARTIFACTS = new Set([
    "finops", "finops_assessment",
    "itsm_maturity", "smm", "itsm_assessment",
    "c2m2", "c2m2_maturity", "c2m2_assessment", "cyber_c2m2",
    "nist_csf", "nist_csf_2", "nist_csf_2_0", "nist_csf_maturity", "csf", "csf_2", "nist_csf_assessment",
  ]);

  function queryAssessmentConfidenceInChat(artifact) {
    if (!currentBaseUrl()) {
      toast("Connect to a backend first to query confidence and gaps in chat.");
      return;
    }
    if (state.isSending) {
      toast("Wait for the current response to finish before asking another question.");
      return;
    }
    const labelMap = {
      finops: "FinOps",
      itsm_maturity: "ITSM Maturity",
      c2m2: "C2M2 cybersecurity",
      nist_csf: "NIST CSF 2.0",
    };
    const label = labelMap[artifact] || "assessment";
    const prompt =
      `For our saved ${label} assessment, state our current confidence level and why, ` +
      `list all assumptions made during the assessment, and list the evidence gaps ` +
      `that need to be closed to increase confidence along with the resulting confidence level.`;
    switchTab("chat");
    sendMessage(prompt);
  }

  // Without the backend's analysis, only what the assessment itself holds is shown: no assumed level and no projection.
  function buildClientConfidenceFallback(data, artifact) {
    const summary = data && data.executive_summary && typeof data.executive_summary === "object" ? data.executive_summary : {};
    const ac = data && data.assessment_confidence && typeof data.assessment_confidence === "object" ? data.assessment_confidence : {};
    const rawPct = summary.overall_confidence_pct ?? ac.overall_confidence_pct;
    const pct = typeof rawPct === "number" && Number.isFinite(rawPct) ? Math.round(rawPct) : null;
    const isItsm = ["itsm_maturity", "smm", "itsm_assessment"].includes(String(artifact || "").toLowerCase());
    const label = assessmentValue(ac.overall_confidence_label)
      || (pct === null ? "Not recorded" : pct >= 80 ? "High" : pct >= (isItsm ? 60 : 55) ? "Medium" : pct >= 35 ? "Low" : "Assumed");
    const assumptions = [];
    const addAssumptions = (category, values) => {
      for (const value of Array.isArray(values) ? values : [values]) {
        const text = assessmentValue(value && typeof value === "object" ? value.assumption ?? value.text ?? value.description : value);
        if (text) assumptions.push({ category: assessmentValue(value?.category) || category, assumption: text, impact: assessmentValue(value?.impact) });
      }
    };
    const recorded = data && data.assumptions_and_limitations;
    if (recorded && typeof recorded === "object" && !Array.isArray(recorded)) {
      for (const [category, values] of Object.entries(recorded)) addAssumptions(category, values);
    } else {
      addAssumptions("Assumption", recorded);
    }
    return {
      schema_type: artifact,
      current_confidence: {
        pct,
        label,
        evidence_count: Number(ac.evidence_count ?? ac.evidence_records ?? 0) || 0,
        rationale: [
          pct === null
            ? "The assessment holds no overall confidence figure."
            : `Overall confidence is ${pct}% (${label}), as saved in the assessment.`,
        ],
      },
      assumptions,
      confidence_gaps: [],
      projected_confidence: {
        summary: "The evidence gaps and the resulting confidence come from the backend, which did not return them.",
      },
    };
  }

  function confidenceBandClass(label) {
    const low = String(label || "").toLowerCase();
    if (low === "high") return "confidence-badge-high";
    if (low === "medium") return "confidence-badge-medium";
    return "confidence-badge-low";
  }

  function buildConfidenceReportElement(report) {
    const root = document.createElement("div");
    root.className = "confidence-report";
    const cur = report && report.current_confidence ? report.current_confidence : {};
    const proj = report && report.projected_confidence ? report.projected_confidence : {};
    const assumptions = Array.isArray(report?.assumptions) ? report.assumptions : [];
    const gaps = Array.isArray(report?.confidence_gaps) ? report.confidence_gaps : [];

    // KPI strip: Current Confidence -> Resulting Confidence
    const strip = document.createElement("div");
    strip.className = "confidence-kpi-strip";

    const addKpi = (label, value, sub, badgeCls) => {
      const card = document.createElement("div");
      card.className = "confidence-kpi";
      const valEl = document.createElement("strong");
      valEl.textContent = value;
      if (badgeCls) valEl.className = badgeCls;
      const lblEl = document.createElement("span");
      lblEl.className = "confidence-kpi-label";
      lblEl.textContent = label;
      card.append(lblEl, valEl);
      if (sub) {
        const subEl = document.createElement("span");
        subEl.className = "confidence-kpi-sub";
        subEl.textContent = sub;
        card.appendChild(subEl);
      }
      strip.appendChild(card);
    };

    const curPct = typeof cur.pct === "number" ? `${Math.round(cur.pct)}% (${cur.label || ""})` : (cur.label || "Not assessed");
    const scopeSub = cur.total_items_count
      ? `${cur.assessed_items_count}/${cur.total_items_count} ${cur.item_label || "items"} · ${cur.evidence_count || 0} evidence items`
      : `${cur.evidence_count || 0} evidence items`;
    addKpi("Current confidence", curPct, scopeSub, confidenceBandClass(cur.label));

    const projPct = typeof proj.pct === "number" ? `${Math.round(proj.pct)}% (${proj.label || ""})` : "";
    const deltaVal = typeof proj.delta_pct === "number" && proj.delta_pct > 0
      ? `+${Math.round(proj.delta_pct)} pts if ${gaps.length} gap${gaps.length === 1 ? "" : "s"} closed`
      : (gaps.length ? `${gaps.length} scope/maintenance item${gaps.length === 1 ? "" : "s"}` : `${cur.label || "Verified"} level reached`);
    if (projPct) addKpi("Resulting confidence", projPct, deltaVal, confidenceBandClass(proj.label));

    addKpi("Assumptions recorded", String(assumptions.length), assumptions[0]?.category || "", "");
    root.appendChild(strip);

    // Why this confidence level
    const rationale = Array.isArray(cur.rationale) ? cur.rationale : [];
    if (rationale.length) {
      const whySec = document.createElement("div");
      whySec.className = "confidence-block";
      const whyTitle = document.createElement("h4");
      whyTitle.textContent = "Why this confidence level";
      const ul = document.createElement("ul");
      for (const r of rationale) {
        const li = document.createElement("li");
        li.textContent = String(r);
        ul.appendChild(li);
      }
      whySec.append(whyTitle, ul);
      root.appendChild(whySec);
    }

    // Assumptions made (native <details>, plain text summary per accessibility guidelines)
    if (assumptions.length) {
      const details = document.createElement("details");
      details.className = "confidence-disclosure";
      details.open = true;
      const summary = document.createElement("summary");
      summary.textContent = `Assumptions made during this assessment (${assumptions.length})`;
      const content = document.createElement("div");
      content.className = "confidence-disclosure-body";
      const ul = document.createElement("ul");
      for (const a of assumptions) {
        const li = document.createElement("li");
        const cat = document.createElement("strong");
        cat.textContent = `${a.category || "Assumption"}: `;
        li.append(cat, document.createTextNode(String(a.assumption || "")));
        if (a.impact) {
          const imp = document.createElement("span");
          imp.className = "confidence-impact";
          imp.textContent = ` (${a.impact})`;
          li.appendChild(imp);
        }
        ul.appendChild(li);
      }
      content.appendChild(ul);
      details.append(summary, content);
      root.appendChild(details);
    }

    // Gaps to increase confidence (responsive semantic table with keyboard-scrollable region)
    const gapsSec = document.createElement("div");
    gapsSec.className = "confidence-block";
    const gapsTitle = document.createElement("h4");
    gapsTitle.textContent = gaps.length
      ? `Evidence gaps to increase confidence (${gaps.length})`
      : "Evidence gaps";
    gapsSec.appendChild(gapsTitle);

    if (gaps.length) {
      const wrap = document.createElement("div");
      wrap.className = "confidence-table-wrap";
      wrap.setAttribute("tabindex", "0");
      wrap.setAttribute("role", "region");
      wrap.setAttribute("aria-label", "Evidence gaps and resulting confidence");

      const table = document.createElement("table");
      table.className = "confidence-gaps-table";
      const thead = document.createElement("thead");
      const headRow = document.createElement("tr");
      for (const col of ["ID", "Area", "Evidence gap", "Action to close", "Uplift", "Resulting confidence"]) {
        const th = document.createElement("th");
        th.scope = "col";
        th.textContent = col;
        headRow.appendChild(th);
      }
      thead.appendChild(headRow);
      table.appendChild(thead);

      const tbody = document.createElement("tbody");
      for (const g of gaps) {
        const tr = document.createElement("tr");
        const th = document.createElement("th");
        th.scope = "row";
        th.textContent = String(g.id || "");
        tr.appendChild(th);

        const cells = [
          String(g.area || ""),
          String(g.gap || ""),
          String(g.action_to_close || ""),
          `+${Math.round(Number(g.confidence_gain_pct || 0))} pts`,
          `${Math.round(Number(g.resulting_confidence_pct || 0))}% (${g.resulting_confidence_label || ""})`,
        ];
        cells.forEach((val, idx) => {
          const td = document.createElement("td");
          td.textContent = val;
          if (idx === 4) td.className = confidenceBandClass(g.resulting_confidence_label);
          tr.appendChild(td);
        });
        tbody.appendChild(tr);
      }
      table.appendChild(tbody);
      wrap.appendChild(table);
      gapsSec.appendChild(wrap);
    }

    if (proj.summary) {
      const note = document.createElement("p");
      note.className = "assessment-caveat";
      note.textContent = String(proj.summary);
      gapsSec.appendChild(note);
    }
    root.appendChild(gapsSec);
    return root;
  }

  function appendAssessmentConfidencePanel(overview, data, artifact) {
    if (!ASSESSMENT_CONFIDENCE_ARTIFACTS.has(String(artifact || "").toLowerCase())) return;
    const section = document.createElement("section");
    section.className = "assessment-confidence-panel";
    section.setAttribute("aria-label", "Assessment confidence, assumptions, and evidence gaps");
    const heading = document.createElement("h3");
    heading.textContent = "Confidence, assumptions & evidence gaps";
    const body = document.createElement("div");
    body.className = "assessment-confidence-body";
    const status = document.createElement("p");
    status.className = "assessment-caveat";
    status.textContent = "Loading confidence & evidence-gap analysis…";
    body.appendChild(status);
    section.append(heading, body);
    overview.appendChild(section);

    const reqToken = ++assessmentConfidenceReqSeq;
    const baseUrl = currentBaseUrl();
    if (!baseUrl) {
      body.replaceChildren(buildConfidenceReportElement(buildClientConfidenceFallback(data, artifact)));
      return;
    }
    fetch(withSessionIdParam(`${baseUrl}/artifacts/${encodeURIComponent(artifact)}/confidence`), {
      method: "GET",
      headers: { ...authHeaders() },
    })
      .then((res) => res.json().then((payload) => ({ ok: res.ok, payload })).catch(() => ({ ok: false, payload: {} })))
      .then(({ ok, payload }) => {
        if (!body.isConnected || reqToken !== assessmentConfidenceReqSeq) return;
        const report = ok && payload && payload.confidence
          ? payload.confidence
          : buildClientConfidenceFallback(data, artifact);
        body.replaceChildren(buildConfidenceReportElement(report));
      })
      .catch(() => {
        if (!body.isConnected || reqToken !== assessmentConfidenceReqSeq) return;
        body.replaceChildren(buildConfidenceReportElement(buildClientConfidenceFallback(data, artifact)));
      });
  }

  function renderAssessmentOverview(data, artifact) {
    const overview = el.assessmentOverview;
    overview.replaceChildren();
    if (!["finops", "itsm_maturity", "c2m2", "nist_csf"].includes(artifact)) {
      overview.hidden = true;
      return;
    }
    if (!data || typeof data !== "object" || Array.isArray(data)) return;

    const summary = data.executive_summary && typeof data.executive_summary === "object"
      ? data.executive_summary : {};
    const metadata = data.document_metadata && typeof data.document_metadata === "object"
      ? data.document_metadata : {};
    const isFinOps = artifact === "finops";
    const isC2M2 = artifact === "c2m2";
    const isNistCsf = artifact === "nist_csf";
    const isCyber = isC2M2 || isNistCsf;
    const scaleMax = isC2M2 ? 3 : isNistCsf ? 4 : 5;
    const title = document.createElement("h2");
    title.textContent = isFinOps
      ? "FinOps assessment overview"
      : isC2M2
        ? "C2M2 cybersecurity maturity overview"
        : isNistCsf
          ? "NIST CSF 2.0 assessment overview"
          : "ITSM maturity overview";
    overview.appendChild(title);

    if (assessmentValue(metadata.organization_name)) {
      const organization = document.createElement("p");
      organization.className = "assessment-overview-organization";
      organization.textContent = metadata.organization_name;
      overview.appendChild(organization);
    }

    if (assessmentKind(data) === artifact) {
      appendAssessmentActions(overview, data);
      appendAssessmentComparison(overview, data, artifact);
    }

    const metrics = document.createElement("div");
    metrics.className = "assessment-metrics";
    appendAssessmentMetric(metrics, "Overall maturity", summary.overall_maturity, true);

    const maturityScore = assessmentValue(summary.maturity_score);
    if (maturityScore) {
      const numericScore = Number(summary.maturity_score);
      appendAssessmentMetric(
        metrics,
        "Maturity score",
        Number.isFinite(numericScore) ? `${numericScore.toFixed(2)} / ${scaleMax}` : maturityScore,
        true,
      );
    }
    appendAssessmentMetric(metrics, "Target maturity", summary.target_maturity_score ?? summary.future_maturity_score);
    appendAssessmentMetric(metrics, "Industry benchmark", summary.industry_benchmark_score);
    appendAssessmentMetric(
      metrics,
      "Assessment confidence",
      assessmentPercent(summary.overall_confidence_pct ?? data.assessment_confidence?.overall_confidence_pct),
    );

    const currency = assessmentValue(summary.currency) || "USD";
    const spendLabel = isFinOps
      ? "Annual cloud spend"
      : isCyber
        ? "Annual security program spend"
        : "Annual IT operations spend";
    const spendEstimate = isFinOps
      ? summary.annual_cloud_spend_estimate
      : isCyber
        ? summary.annual_security_spend_estimate
        : summary.annual_it_ops_spend_estimate;
    const spendAmount = isFinOps
      ? summary.annual_cloud_spend_usd
      : isCyber
        ? summary.annual_security_spend_usd
        : summary.annual_it_ops_spend_usd;
    appendAssessmentMetric(
      metrics,
      spendLabel,
      assessmentMoney(spendEstimate, currency) || assessmentMoney(spendAmount, currency),
    );

    if (isCyber) {
      appendAssessmentMetric(
        metrics,
        "Annual cyber risk exposure",
        assessmentMoney(summary.annual_cyber_risk_exposure_estimate, currency) || assessmentMoney(summary.annual_cyber_risk_exposure_usd, currency),
      );
    }

    const percentField = isFinOps ? "estimated_savings_pct" : isCyber ? "estimated_risk_reduction_pct" : "estimated_efficiency_pct";
    const percentMin = assessmentValue(summary[`${percentField}_min`]);
    const percentMax = assessmentValue(summary[`${percentField}_max`]);
    const percentRange = percentMin && percentMax ? `${percentMin}%–${percentMax}%` : "";
    const savingsPercent = isFinOps
      ? summary.estimated_savings_percentage
      : isCyber
        ? summary.estimated_risk_reduction_percentage
        : summary.estimated_efficiency_gain_percentage;
    const savingsMin = isFinOps ? summary.estimated_savings_usd_min : summary.estimated_annual_savings_usd_min;
    const savingsMax = isFinOps ? summary.estimated_savings_usd_max : summary.estimated_annual_savings_usd_max;
    const savingsExpected = isFinOps ? null : summary.estimated_annual_savings_usd_expected;
    const savingsMinText = assessmentMoney(savingsMin, currency);
    const savingsMaxText = assessmentMoney(savingsMax, currency);
    const savingsRange = savingsMinText && savingsMaxText
      ? `${savingsMinText}–${savingsMaxText}`
      : assessmentMoney(savingsExpected, currency);
    const savings = assessmentPercent(savingsPercent) || percentRange || savingsRange;
    appendAssessmentMetric(
      metrics,
      isFinOps ? "Estimated savings" : isCyber ? "Estimated risk reduction / value" : "Estimated annual savings",
      savings,
    );
    if (metrics.childElementCount > 0) overview.appendChild(metrics);

    const domains = isFinOps
      ? data.domains
      : isC2M2
        ? data.c2m2_domains
        : isNistCsf
          ? data.csf_functions
          : data.service_management_domains;
    if (domains && typeof domains === "object" && !Array.isArray(domains)) {
      const scoredDomains = Object.entries(domains)
        .map(([name, details]) => ({
          name: assessmentLabel(name),
          maturity: details && typeof details === "object"
            ? details.maturity ?? details.current_maturity ?? details.maturity_score : null,
          // FinOps and ITSM mark the levels they calculated; the client gave the others.
          calculated: !isCyber && details && typeof details === "object" ? assessmentValue(details.evidence_confidence) : "",
        }))
        .filter((entry) => assessmentValue(entry.maturity));
      if (scoredDomains.length > 0) {
        const section = document.createElement("section");
        section.className = "assessment-overview-section assessment-domain-scores";
        const heading = document.createElement("h3");
        heading.textContent = isFinOps
          ? "Domain maturity"
          : isC2M2
            ? "C2M2 domain maturity (MIL0–MIL3)"
            : isNistCsf
              ? "NIST CSF 2.0 function maturity (Tier 1–4)"
              : "Service management domain maturity";
        section.appendChild(heading);
        const list = document.createElement("ul");
        for (const entry of scoredDomains) {
          const row = document.createElement("li");
          const name = document.createElement("span");
          name.textContent = entry.name;
          const score = document.createElement("strong");
          score.textContent = assessmentValue(entry.maturity)
            + (entry.calculated ? ` (calculated, ${entry.calculated.toLowerCase()} confidence)` : "");
          row.append(name, score);
          list.appendChild(row);
        }
        section.appendChild(list);
        overview.appendChild(section);
      }
    }

    appendPracticeResponses(overview, data);
    appendAssessmentConfidencePanel(overview, data, artifact);
    appendAssessmentList(overview, "Key strengths", summary.key_strengths);
    appendAssessmentList(overview, "Critical gaps", summary.critical_gaps);
    const priorityActions = Array.isArray(summary.top_10_priority_actions) && summary.top_10_priority_actions.length
      ? summary.top_10_priority_actions : data.actionable_recommendations;
    appendAssessmentList(overview, "Priority actions", priorityActions);
    overview.hidden = overview.childElementCount === 1;
  }

  function renderArtifactTree() {
    el.artifactTree.innerHTML = "";
    const { raw, artifact } = state.dataExplorer;
    if (raw === null) return;
    const rootLabel = [
      "design",
      "requirements",
      "proposal_response",
      "test_specification",
      "portfolio_backlog",
      "enterprise_architecture",
      "itsm",
      "itsm_maturity",
      "c2m2",
      "nist_csf",
      "finops",
    ].includes(artifact) ? artifact : "process";
    buildTreeRow(rootLabel, raw, "$", 0, el.artifactTree);
  }

  function toggleTreePath(path) {
    const expanded = state.dataExplorer.expandedPaths;
    if (expanded.has(path)) {
      expanded.delete(path);
    } else {
      expanded.add(path);
    }
    renderArtifactTree();
  }

  function buildTreeRow(key, value, path, depth, container) {
    const row = document.createElement("div");
    row.className = "tree-row";
    row.style.paddingLeft = `${depth * 18 + 8}px`;
    if (path === state.dataExplorer.selectedPath) row.classList.add("selected");

    const expandable = isExpandable(value);
    const expanded = expandable && state.dataExplorer.expandedPaths.has(path);

    const toggle = document.createElement("span");
    toggle.className = "tree-toggle" + (expandable ? "" : " tree-toggle-empty") + (expanded ? " expanded" : "");
    if (expandable) {
      toggle.addEventListener("click", (event) => {
        event.stopPropagation();
        toggleTreePath(path);
      });
    }
    row.appendChild(toggle);

    const keySpan = document.createElement("span");
    keySpan.className = "tree-key";
    keySpan.textContent = key;
    row.appendChild(keySpan);

    const sep = document.createElement("span");
    sep.className = "tree-sep";
    sep.textContent = ":";
    row.appendChild(sep);

    const valueSpan = document.createElement("span");
    valueSpan.className = "tree-value";
    valueSpan.textContent = valuePreview(value, 70);
    row.appendChild(valueSpan);

    row.addEventListener("click", () => showArtifactDetail(path, key, value));
    container.appendChild(row);

    if (expanded) {
      const children = document.createElement("div");
      if (Array.isArray(value)) {
        value.forEach((item, index) => {
          buildTreeRow(`[${index}]`, item, `${path}[${index}]`, depth + 1, children);
        });
      } else {
        Object.keys(value).forEach((childKey) => {
          buildTreeRow(childKey, value[childKey], `${path}.${childKey}`, depth + 1, children);
        });
      }
      container.appendChild(children);
    }
  }

  // ---------------------------------------------------------------
  // Data explorer -- node detail panel. Shows the clicked node's OWN
  // direct properties (its immediate fields/items with their type and a
  // short preview), not a recursive dump of everything below it -- that's
  // what expanding/clicking into a child row is for.
  // ---------------------------------------------------------------
  function appendArtifactDetailRow(label, valueText) {
    const row = document.createElement("div");
    row.className = "node-detail-entry";

    const meta = document.createElement("div");
    meta.className = "node-detail-entry-meta";
    const labelSpan = document.createElement("span");
    labelSpan.textContent = label;
    meta.appendChild(labelSpan);
    row.appendChild(meta);

    const text = document.createElement("div");
    text.className = "node-detail-entry-text";
    text.textContent = valueText;
    row.appendChild(text);

    el.artifactDetailList.appendChild(row);
  }

  function showArtifactDetail(path, key, value) {
    state.dataExplorer.selectedPath = path;
    renderArtifactTree(); // picks up the .selected highlight on the clicked row

    el.artifactDetailTitle.textContent = key;
    el.artifactDetailPath.textContent = path;

    el.artifactDetailContext.innerHTML = "";
    const typeLine = document.createElement("div");
    typeLine.textContent = `Type: ${describeType(value)}`;
    el.artifactDetailContext.appendChild(typeLine);

    el.artifactDetailList.innerHTML = "";

    if (value === null || typeof value !== "object") {
      appendArtifactDetailRow("Value", value === null ? "null" : String(value));
    } else if (Array.isArray(value)) {
      if (value.length === 0) {
        appendArtifactDetailRow("", "(empty array)");
      } else {
        value.forEach((item, index) => appendArtifactDetailRow(`[${index}]`, valuePreview(item, 90)));
      }
    } else {
      const keys = Object.keys(value);
      if (keys.length === 0) {
        appendArtifactDetailRow("", "(empty object)");
      } else {
        keys.forEach((childKey) => appendArtifactDetailRow(childKey, valuePreview(value[childKey], 90)));
      }
    }

    el.artifactDetail.classList.add("open");
  }

  function closeArtifactDetail() {
    el.artifactDetail.classList.remove("open");
    if (state.dataExplorer.selectedPath) {
      state.dataExplorer.selectedPath = null;
      renderArtifactTree();
    }
  }

  el.artifactDetailCloseBtn.addEventListener("click", closeArtifactDetail);

  el.artifactSelect.addEventListener("change", () => {
    const name = el.artifactSelect.value;
    if (name === state.dataExplorer.artifact) return; // already the active one
    state.dataExplorer.artifact = name;
    loadArtifact(name);
  });

  function autoArrangeArtifacts() {
    if (state.dataExplorer.raw === null) return;
    state.dataExplorer.expandedPaths = new Set(["$"]);
    const raw = state.dataExplorer.raw;
    if (raw && typeof raw === "object") {
      if (Array.isArray(raw)) {
        raw.forEach((_, idx) => state.dataExplorer.expandedPaths.add(`$[${idx}]`));
      } else {
        Object.keys(raw).forEach((k) => state.dataExplorer.expandedPaths.add(`$.${k}`));
      }
    }
    closeArtifactDetail();
    renderArtifactTree();
    if (el.artifactTree) el.artifactTree.scrollTop = 0;
    toast("Artefact tree auto-arranged.");
  }

  el.artifactRefreshBtn.addEventListener("click", () => loadArtifact(state.dataExplorer.artifact));
  if (el.artifactAutoArrangeBtn) el.artifactAutoArrangeBtn.addEventListener("click", autoArrangeArtifacts);

  // Downloads the real process_data.json/design_data.json/
  // requirements_summary.json/proposal_response.json/test_specification.json/
  // portfolio_backlog.json/ea_data.json/itsm_data.json file (vs. the tree
  // view loadArtifact above renders from) -- re-attaching this exact
  // file to a later chat turn (the composer's own "attach file" button)
  // restores it verbatim as the active process/design/requirements
  // summary/proposal response, without re-running the pipeline -- see
  // both backends' Process_Import_Agent/Design_Import_Agent for how a
  // re-uploaded process_data.json/design_data.json is recognized by name
  // and restored rather than re-extracted, and Requirements_Summary_Agent's/
  // Proposal_Response_Pipeline's own literal-restore STEPs for
  // requirements_summary.json/proposal_response.json.
  const ARTIFACT_FILENAMES = {
    requirements: "requirements_summary.json",
    proposal_response: "proposal_response.json",
    test_specification: "test_specification.json",
    portfolio_backlog: "portfolio_backlog.json",
    enterprise_architecture: "ea_data.json",
  };

  async function downloadArtifactJson() {
    const artifact = state.dataExplorer.artifact;
    const blob = await fetchArtifactBlob(`/artifacts/${artifact}/download`);
    if (!blob) return;
    // Non-process/design artifact filenames are explicit because they do
    // not follow the "<artifact>_data.json" convention.
    const filename = ARTIFACT_FILENAMES[artifact] || `${artifact}_data.json`;
    const result = await saveFile(blob, filename, {
      description: "JSON file", accept: { "application/json": [".json"] },
    });
    if (result === "picker") toast(`${filename} saved.`);
    else if (result === "download") toast(`${filename} downloaded.`);
  }
  el.artifactDownloadJsonBtn.addEventListener("click", downloadArtifactJson);

  // ---------------------------------------------------------------
  // Generated documents download popover -- GET /artifacts/documents
  // lists every .docx/.pptx/.xlsx currently in output/ (there's no fixed
  // filename for these: each one is named after whatever process/design/
  // FinOps/ITSM Maturity artifact was actually generated, see cli.py's
  // own _list_output_documents), and each row's download button fetches
  // the real bytes via GET /artifacts/documents/<filename>/download and
  // hands them to saveFile -- a plain <a download> wouldn't carry the
  // Authorization/X-API-Key header a configured backend requires, so the
  // bytes have to come through fetch() like every other authenticated
  // call this page makes, not a direct browser navigation.
  // ---------------------------------------------------------------
  const DOCUMENT_MIME_BY_EXT = {
    ".docx": {
      description: "Word document",
      mimetype: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    },
    ".pptx": {
      description: "PowerPoint presentation",
      mimetype: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    },
    ".xlsx": {
      description: "Excel workbook",
      mimetype: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    },
    ".xml": {
      description: "MS Project XML",
      mimetype: "application/xml",
    },
    ".png": {
      description: "PNG image",
      mimetype: "image/png",
    },
    ".vsdx": {
      description: "Visio diagram",
      mimetype: "application/vnd.ms-visio.drawing.main+xml",
    },
    ".zip": {
      description: "ZIP archive",
      mimetype: "application/zip",
    },
  };
  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function formatRelativeTime(isoString) {
    const diffMs = Date.now() - new Date(isoString).getTime();
    const diffMin = Math.round(diffMs / 60000);
    if (diffMin < 1) return "just now";
    if (diffMin < 60) return `${diffMin}m ago`;
    const diffHr = Math.round(diffMin / 60);
    if (diffHr < 24) return `${diffHr}h ago`;
    return `${Math.round(diffHr / 24)}d ago`;
  }

  // Fetches `path` (e.g. "/artifacts/documents/Foo.docx/download") as a
  // Blob, surfacing the backend's own JSON {"error": "..."} on a non-2xx
  // response instead of a generic failure -- shared by every download
  // button on this page (documents popover + the CloudArch tab's own
  // "Download XML" button below).
  async function fetchArtifactBlob(path) {
    const baseUrl = currentBaseUrl();
    if (!baseUrl) {
      toast("Set a Base URL and click Connect first.");
      return null;
    }
    try {
      const res = await fetch(withSessionIdParam(`${baseUrl}${path}`), { method: "GET", headers: { ...authHeaders() } });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        toast(body.error || `Download failed (${res.status}).`);
        return null;
      }
      return await res.blob();
    } catch (err) {
      toast((err && err.message) || "Download failed.");
      return null;
    }
  }

  async function downloadDocument(filename) {
    const blob = await fetchArtifactBlob(`/artifacts/documents/${encodeURIComponent(filename)}/download`);
    if (!blob) return;
    const ext = filename.slice(filename.lastIndexOf(".")).toLowerCase();
    const meta = DOCUMENT_MIME_BY_EXT[ext] || DOCUMENT_MIME_BY_EXT[".docx"];
    const result = await saveFile(blob, filename, {
      description: meta.description,
      accept: { [meta.mimetype]: [ext] },
    });
    if (result === "picker") toast("Document saved.");
    else if (result === "download") toast("Document downloaded.");
  }

  // Generated files a reply names, longest name first so that "Report.docx"
  // is not also found inside "Final_Report.docx".
  function documentsNamedIn(text, documents) {
    let rest = String(text || "");
    const matched = [];
    for (const doc of [...documents].sort((a, b) => b.filename.length - a.filename.length)) {
      const name = doc.filename.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const re = new RegExp(`(?<![\\w.-])${name}(?!\\w)`, "g");
      const first = re.exec(rest);
      if (!first) continue;
      matched.push({ doc, pos: first.index });
      // Preserve string length when masking so later matches keep their original positions.
      rest = rest.replace(re, (m) => " ".repeat(m.length));
    }
    return matched.sort((a, b) => a.pos - b.pos).map((m) => m.doc);
  }

  let documentsRequest = new Map(); // keyed by baseUrl|sessionId so switching chats never mixes files

  function fetchDocumentsOnce(baseUrl = currentBaseUrl(), sessionId = state.sessionId || "") {
    const key = `${baseUrl}|${sessionId}`;
    if (!documentsRequest.has(key)) {
      const url = withSessionParam(`${baseUrl}/artifacts/documents`, sessionId);
      const pending = fetch(url, { headers: { ...authHeaders() } })
        .then((res) => (res.ok ? res.json() : {}))
        .then((body) => (Array.isArray(body.documents) ? body.documents : []))
        .catch(() => [])
        .finally(() => { documentsRequest.delete(key); });
      documentsRequest.set(key, pending);
    }
    return documentsRequest.get(key);
  }

  // Download buttons under a reply, only for files the server really has.
  async function addReplyDownloads(bubble, text) {
    if (!/\.(docx|pptx|xlsx|xml|png|vsdx|zip)\b/i.test(text || "")) return;
    const reqBaseUrl = currentBaseUrl();
    const reqSessionId = state.sessionId || "";
    const documents = documentsNamedIn(text, await fetchDocumentsOnce(reqBaseUrl, reqSessionId));
    if (!documents.length || !bubble.isConnected || (state.sessionId || "") !== reqSessionId) return;
    const wasNearBottom = isNearChatBottom();
    const list = document.createElement("div");
    list.className = "reply-downloads";
    documents.forEach((doc) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "reply-action";
      button.setAttribute("aria-label", `Download ${doc.filename}`);
      button.innerHTML = '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 3v10M10 13l-4-4M10 13l4-4"></path>' +
        '<path d="M4 15.5v1a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1v-1"></path></svg>';
      const name = document.createElement("span");
      name.textContent = doc.filename;
      button.appendChild(name);
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          await downloadDocument(doc.filename);
        } finally {
          button.disabled = false;
        }
      });
      list.appendChild(button);
    });
    bubble.after(list);
    finishScrollUpdate(wasNearBottom);
  }

  function renderDocumentsPopover(documents) {
    el.documentsPopoverList.innerHTML = "";
    if (documents.length === 0) {
      const empty = document.createElement("div");
      empty.className = "documents-popover-empty";
      empty.textContent = "No generated documents yet.";
      el.documentsPopoverList.appendChild(empty);
      return;
    }
    documents.forEach((doc) => {
      const row = document.createElement("div");
      row.className = "document-row";

      const icon = document.createElement("div");
      icon.className = "document-row-icon";
      icon.innerHTML = `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
        <path d="M4 1.5h5.5L12.5 4.5V14.5h-8.5z"></path><path d="M9.5 1.5V4.5H12.5"></path>
      </svg>`;

      const info = document.createElement("div");
      info.className = "document-row-info";
      const name = document.createElement("div");
      name.className = "document-row-name";
      name.textContent = doc.filename;
      name.title = doc.filename;
      const meta = document.createElement("div");
      meta.className = "document-row-meta";
      meta.textContent = `${formatBytes(doc.size_bytes)} · ${formatRelativeTime(doc.modified)}`;
      info.append(name, meta);

      const downloadBtn = document.createElement("button");
      downloadBtn.type = "button";
      downloadBtn.className = "document-row-download";
      downloadBtn.title = `Download ${doc.filename}`;
      downloadBtn.setAttribute("aria-label", `Download ${doc.filename}`);
      downloadBtn.innerHTML = `<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
        <path d="M10 3v10M10 13l-4-4M10 13l4-4"></path><path d="M4 15.5v1a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1v-1"></path>
      </svg>`;
      downloadBtn.addEventListener("click", async () => {
        downloadBtn.disabled = true;
        try {
          await downloadDocument(doc.filename);
        } finally {
          downloadBtn.disabled = false;
        }
      });

      row.append(icon, info, downloadBtn);
      el.documentsPopoverList.appendChild(row);
    });
  }

  async function loadDocumentsPopover() {
    el.documentsPopoverList.innerHTML = "";
    const loading = document.createElement("div");
    loading.className = "documents-popover-empty";
    loading.textContent = "Loading…";
    el.documentsPopoverList.appendChild(loading);

    const baseUrl = currentBaseUrl();
    if (!baseUrl) {
      el.documentsPopoverList.innerHTML = "";
      const empty = document.createElement("div");
      empty.className = "documents-popover-empty";
      empty.textContent = "Set a Base URL and click Connect first.";
      el.documentsPopoverList.appendChild(empty);
      return;
    }
    try {
      const res = await fetch(withSessionIdParam(`${baseUrl}/artifacts/documents`), { method: "GET", headers: { ...authHeaders() } });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || `Request failed (${res.status}).`);
      renderDocumentsPopover(body.documents || []);
    } catch (err) {
      el.documentsPopoverList.innerHTML = "";
      const errorEl = document.createElement("div");
      errorEl.className = "documents-popover-empty";
      errorEl.textContent = (err && err.message) || "Could not load documents.";
      el.documentsPopoverList.appendChild(errorEl);
    }
  }

  function openDocumentsPopover() {
    el.documentsPopover.hidden = false;
    el.documentsBtn.setAttribute("aria-expanded", "true");
    loadDocumentsPopover();
    document.addEventListener("pointerdown", onDocumentsPopoverOutsideClick);
    document.addEventListener("keydown", onDocumentsPopoverEscape);
  }

  function closeDocumentsPopover() {
    el.documentsPopover.hidden = true;
    el.documentsBtn.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", onDocumentsPopoverOutsideClick);
    document.removeEventListener("keydown", onDocumentsPopoverEscape);
  }

  function onDocumentsPopoverOutsideClick(event) {
    if (el.documentsPopover.contains(event.target) || el.documentsBtn.contains(event.target)) return;
    closeDocumentsPopover();
  }

  function onDocumentsPopoverEscape(event) {
    if (event.key === "Escape") closeDocumentsPopover();
  }

  el.documentsBtn.addEventListener("click", () => {
    if (el.documentsPopover.hidden) openDocumentsPopover();
    else closeDocumentsPopover();
  });
  el.documentsPopoverCloseBtn.addEventListener("click", closeDocumentsPopover);

  // ---------------------------------------------------------------
  // Diagrams tab -- one dropdown (#diagramSelect), six possible GET
  // /artifacts/<name> sources, three render "kind"s:
  //   "xml"   -- cloudarch only: the raw mxGraph XML text, parsed
  //              client-side (parseDrawioXml below) into real
  //              positions/sizes/colors straight out of its own <mxCell>/
  //              <mxGeometry> elements. Real AWS/Azure/GCP provider icons
  //              are NOT rendered -- no stencil library is bundled,
  //              consistent with this page's own no-external-dependency
  //              rule (see the top of this file) -- each icon cell
  //              instead draws as a small neutral category glyph (see
  //              appendCloudArchGlyph) in its own already-correct
  //              reserved slot.
  //   "graph" -- the three *_vsdx names: a .vsdx is a binary zip-based
  //              OOXML format this page cannot parse itself, so the
  //              server already parsed it (process_toolkit.docgen.
  //              vsdx_export.parse_vsdx_to_graph) into the same
  //              {vertices, edges} shape "xml" produces client-side --
  //              renderGraphDiagram draws either source identically.
  //   "gantt" -- the two *_project_plan names: the server already parsed
  //              the MSPDI XML (parse_mspdi_tasks) into a flat task list;
  //              renderGanttChart draws it as a calendar-scaled bar chart.
  // All three kinds share one SVG canvas, one pan/zoom/PNG-export
  // mechanism, and one state.diagram slot (see its own comment further
  // up) -- renderDiagram is the dispatcher that picks which renderer runs.
  // ---------------------------------------------------------------

  const DIAGRAM_META = {
    cloudarch: {
      kind: "xml",
      filename: "cloudarch_drawio.xml",
      label: "cloud architecture (Draw.io) diagram",
      disclaimer: "This is a summary rendering only. It approximates the real diagram and may not " +
        "show everything a true DrawIO client would.",
    },
    process_flow_vsdx: {
      kind: "graph",
      filename: "process_flow.vsdx",
      label: "process flow Visio diagram",
      disclaimer: "This is a summary rendering of the real Visio file's shapes and connections, not a " +
        "native Visio preview.",
    },
    design_flow_vsdx: {
      kind: "graph",
      filename: "design_flow.vsdx",
      label: "design flow Visio diagram",
      disclaimer: "This is a summary rendering of the real Visio file's shapes and connections, not a " +
        "native Visio preview.",
    },
    cloudarch_vsdx: {
      kind: "graph",
      filename: "cloudarch_architecture.vsdx",
      label: "cloud architecture Visio diagram",
      disclaimer: "This is a summary rendering of the real Visio file's shapes and connections, not a " +
        "native Visio preview.",
    },
    portfolio_backlog_project_plan: {
      kind: "gantt",
      filename: "portfolio_backlog_project_plan.xml",
      label: "portfolio backlog project plan",
      disclaimer: "This is an illustrative planning estimate, not a committed schedule.",
    },
    proposal_response_project_plan: {
      kind: "gantt",
      filename: "proposal_response_project_plan.xml",
      label: "proposal response project plan",
      disclaimer: "This is an illustrative planning estimate, not a committed schedule.",
    },
    // "png" kind -- a real PNG image rendered server-side (matplotlib, see
    // docgen.pert_cpm_export's own generate_pert_cpm_diagram), the same
    // way this app's generated Word documents embed their own diagrams.
    // Fetched as a blob from the existing /download route (there is no
    // separate JSON-wrapped view route for this kind -- see renderDiagram)
    // and shown via #cloudarchImg; no client-side parsing of any kind.
    portfolio_backlog_pert_cpm: {
      kind: "png",
      filename: "portfolio_backlog_pert_cpm.png",
      label: "portfolio backlog PERT/CPM network diagram",
      disclaimer: "This is a network view of the plan's task sequence and timing, not a committed schedule.",
    },
    proposal_response_pert_cpm: {
      kind: "png",
      filename: "proposal_response_pert_cpm.png",
      label: "proposal response PERT/CPM network diagram",
      disclaimer: "This is a network view of the plan's task sequence and timing, not a committed schedule.",
    },
  };

  // Parses a semicolon-separated mxGraph style string ("rounded=1;
  // fillColor=#FFFFFF;...") into a plain object. A bare token with no
  // "=value" (e.g. "swimlane") maps to `true`.
  function parseMxStyle(styleStr) {
    const out = {};
    (styleStr || "").split(";").forEach((part) => {
      if (!part) return;
      const eq = part.indexOf("=");
      if (eq === -1) out[part] = true;
      else out[part.slice(0, eq)] = part.slice(eq + 1);
    });
    return out;
  }

  // Parses the raw mxGraph XML text into { vertices, edges }, each
  // carrying its own ABSOLUTE page position -- resolved by walking up its
  // "parent" chain and summing offsets, since this project's own layout
  // engine (process_toolkit.cloudarch.layout) parents zones-in-zones,
  // components-in-zones, and icons-in-components with geometry relative
  // to THEIR OWN parent cell's origin (standard mxGraph container
  // nesting), not flat/absolute coordinates throughout.
  function parseDrawioXml(xmlText) {
    const doc = new DOMParser().parseFromString(xmlText, "text/xml");
    if (doc.querySelector("parsererror")) {
      throw new Error("Could not parse the diagram XML.");
    }

    const cellsById = new Map();
    doc.querySelectorAll("mxCell").forEach((cellEl) => {
      const id = cellEl.getAttribute("id");
      if (id == null) return;
      const geomEl = cellEl.querySelector("mxGeometry");
      const offsetEl = geomEl ? geomEl.querySelector('mxPoint[as="offset"]') : null;
      cellsById.set(id, {
        id,
        parent: cellEl.getAttribute("parent"),
        value: cellEl.getAttribute("value") || "",
        style: parseMxStyle(cellEl.getAttribute("style")),
        isVertex: cellEl.getAttribute("vertex") === "1",
        isEdge: cellEl.getAttribute("edge") === "1",
        source: cellEl.getAttribute("source"),
        target: cellEl.getAttribute("target"),
        x: geomEl ? Number(geomEl.getAttribute("x") || 0) : 0,
        y: geomEl ? Number(geomEl.getAttribute("y") || 0) : 0,
        width: geomEl ? Number(geomEl.getAttribute("width") || 0) : 0,
        height: geomEl ? Number(geomEl.getAttribute("height") || 0) : 0,
        points: geomEl
          ? Array.from(geomEl.querySelectorAll('Array[as="points"] > mxPoint')).map((p) => ({
              x: Number(p.getAttribute("x") || 0),
              y: Number(p.getAttribute("y") || 0),
            }))
          : [],
        offset: offsetEl
          ? { x: Number(offsetEl.getAttribute("x") || 0), y: Number(offsetEl.getAttribute("y") || 0) }
          : null,
      });
    });

    const absoluteCache = new Map();
    function absolutePosition(cell) {
      if (!cell) return { x: 0, y: 0 };
      if (absoluteCache.has(cell.id)) return absoluteCache.get(cell.id);
      const parentId = cell.parent;
      const parentCell = parentId && parentId !== "0" && parentId !== "1" ? cellsById.get(parentId) : null;
      const base = parentCell ? absolutePosition(parentCell) : { x: 0, y: 0 };
      const resolved = { x: base.x + cell.x, y: base.y + cell.y };
      absoluteCache.set(cell.id, resolved);
      return resolved;
    }

    const vertices = [];
    const edges = [];
    cellsById.forEach((cell) => {
      if (cell.id === "0" || cell.id === "1") return; // the two bookkeeping root cells, no real geometry
      if (cell.isVertex) {
        const abs = absolutePosition(cell);
        vertices.push({ ...cell, absX: abs.x, absY: abs.y });
      } else if (cell.isEdge) {
        edges.push(cell);
      }
    });
    return { vertices, edges };
  }

  // Resolves an edge's connection point on `vertex`'s own box, from its
  // style's exitX/exitY (or entryX/entryY) fraction -- mirrors exactly
  // how process_toolkit.cloudarch.layout computed and set those same
  // style keys when it generated this XML. Falls back to the box's
  // center (0.5, 0.5) if the style doesn't pin an explicit point.
  function mxEdgeAnchor(vertex, style, xKey, yKey) {
    const fx = style[xKey] != null ? Number(style[xKey]) : 0.5;
    const fy = style[yKey] != null ? Number(style[yKey]) : 0.5;
    return { x: vertex.absX + fx * vertex.width, y: vertex.absY + fy * vertex.height };
  }

  // A component's own icon child cell carries a drawio stencil reference
  // in its style -- no stencil library is bundled (see this tab's own
  // README section), so the exact provider pictogram can't be drawn.
  // Instead, classify the REAL service token into a small set of generic
  // SERVICE-CATEGORY glyphs (compute, database, storage, ...) that are at
  // least visually distinct and recognizable, rather than every service
  // rendering as an identical flat colored box. Order matters -- more
  // specific patterns are checked before generic catch-alls (e.g.
  // "gateway" is checked after "api_gateway"-style patterns so an API
  // Gateway doesn't get misclassified as a generic network gateway).
  //
  // The token to classify is resIcon if present, else shape (see
  // classifyShapeToken's own docstring) -- confirmed directly against a
  // real generated AWS diagram's icon cells, e.g.
  // style="...shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.aurora;"
  // -- using `shape` there would classify EVERY AWS4 icon as the same
  // generic "resourceIcon" wrapper token, never the real service
  // (confirmed: that diagram's waf/alb/ec2/aurora/kms/etc. icons all
  // share that one wrapper shape; only resIcon actually varies).
  const CLOUDARCH_ICON_CATEGORIES = [
    // Leading \b only, deliberately never trailing -- the real AWS4 icon
    // set uses numbered variants for many icons (confirmed directly:
    // "endpoint_2" in a real generated diagram), and "_" counts as a
    // \w word character, so a trailing \b (e.g. \bkms\b) would silently
    // never match "kms_2" or similar. Leading \b is kept so these short,
    // easily-coincidental substrings (ec2, s3, iam, ...) don't also match
    // inside an unrelated longer word.
    { test: /lambda|cloud_functions|cloud_run|app_engine|azure_functions|logic_apps|function/, key: "function" },
    { test: /\bec2|compute_engine|virtual_machines|\binstance|app_service|container_instances/, key: "compute" },
    {
      test: /\brds|cloud_sql|sql_database|dynamodb|bigtable|cosmos_db|firestore|\baurora|elasticache|redshift|documentdb|database/,
      key: "database",
    },
    { test: /\bs3|cloud_storage|blob_storage|\bstorage/, key: "storage" },
    { test: /load_balanc|application_gateway/, key: "loadbalancer" },
    { test: /\bsqs|\bsns|pubsub|pub_sub|service_bus|event_hub|\bqueue|\btopic/, key: "queue" },
    { test: /api_gateway|\bapim|api_management/, key: "gateway" },
    { test: /cloudwatch|\bmonitor|\binsights/, key: "monitoring" },
    { test: /secrets_manager|\bsecret|\bvault|firewall|security|\bwaf|key_vault|\bkms|\biam/, key: "security" },
    { test: /cloudfront|\bcdn|front_door|\binternet/, key: "cdn" },
    { test: /route53|cloud_dns|\bdns/, key: "dns" },
    { test: /\bvpc|virtual_network|\bvnet|\bendpoint|\bnetwork|\bvpn/, key: "network" },
    { test: /kubernetes|\beks|\bgke|\baks|container/, key: "container" },
    { test: /\buser|\bclient|browser|mobile|person/, key: "user" },
    { test: /gateway/, key: "gateway" },
  ];

  // Prefers resIcon over shape -- see CLOUDARCH_ICON_CATEGORIES's own
  // comment on why.
  function classifyShapeToken(style) {
    const lower = (style.resIcon || style.shape || "").toLowerCase();
    const match = CLOUDARCH_ICON_CATEGORIES.find((c) => c.test.test(lower));
    return match ? match.key : "generic";
  }

  // Draws one glyph into `g` (an already-positioned/sized SVG <g>), scaled
  // to the icon cell's own square box (`size` x `size` -- ICON_SIZE in the
  // generator, always square by construction) and colored with the
  // REAL icon_color the generator chose for this specific component.
  // Deliberately built from only circle/ellipse/rect/line/polygon (no
  // hand-computed bezier/arc paths) -- simple primitives whose rendering
  // can't go subtly wrong the way a mistyped arc-flag or control point
  // could, which matters here since this couldn't be visually test-driven
  // in a real browser while writing it.
  function appendCloudArchGlyph(g, category, size, color) {
    const s = size;
    const cx = s / 2;
    const cy = s / 2;
    g.setAttribute("fill", "none");
    g.setAttribute("stroke", color);
    g.setAttribute("stroke-width", String(Math.max(1.5, s * 0.055)));
    g.setAttribute("stroke-linecap", "round");
    g.setAttribute("stroke-linejoin", "round");

    function shape(tag, attrs) {
      const node = document.createElementNS(SVG_NS, tag);
      Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, String(v)));
      g.appendChild(node);
    }

    switch (category) {
      case "compute":
        [0, 1, 2].forEach((i) => {
          const y = s * 0.18 + i * s * 0.24;
          shape("rect", { x: s * 0.18, y, width: s * 0.64, height: s * 0.16, rx: s * 0.03 });
          shape("circle", { cx: s * 0.26, cy: y + s * 0.08, r: s * 0.02, fill: color, stroke: "none" });
        });
        break;
      case "database":
        shape("ellipse", { cx, cy: s * 0.26, rx: s * 0.3, ry: s * 0.11 });
        shape("ellipse", { cx, cy: s * 0.74, rx: s * 0.3, ry: s * 0.11 });
        shape("line", { x1: cx - s * 0.3, y1: s * 0.26, x2: cx - s * 0.3, y2: s * 0.74 });
        shape("line", { x1: cx + s * 0.3, y1: s * 0.26, x2: cx + s * 0.3, y2: s * 0.74 });
        break;
      case "storage":
        shape("polygon", {
          points: `${s * 0.2},${s * 0.3} ${s * 0.8},${s * 0.3} ${s * 0.7},${s * 0.78} ${s * 0.3},${s * 0.78}`,
        });
        shape("line", { x1: s * 0.32, y1: s * 0.3, x2: s * 0.32, y2: s * 0.2 });
        shape("line", { x1: s * 0.68, y1: s * 0.3, x2: s * 0.68, y2: s * 0.2 });
        break;
      case "function":
        shape("polygon", {
          points: `${s * 0.56},${s * 0.14} ${s * 0.3},${s * 0.56} ${s * 0.46},${s * 0.56} ` +
            `${s * 0.4},${s * 0.86} ${s * 0.7},${s * 0.42} ${s * 0.52},${s * 0.42}`,
          fill: color, stroke: "none",
        });
        break;
      case "loadbalancer":
        shape("circle", { cx, cy, r: s * 0.09, fill: color, stroke: "none" });
        [[s * 0.2, s * 0.2], [s * 0.8, s * 0.2], [s * 0.2, s * 0.8], [s * 0.8, s * 0.8]].forEach(([x, y]) => {
          shape("line", { x1: cx, y1: cy, x2: x, y2: y });
          shape("circle", { cx: x, cy: y, r: s * 0.06 });
        });
        break;
      case "queue":
        [0, 1, 2].forEach((i) => {
          shape("rect", { x: s * 0.16 + i * s * 0.1, y: s * 0.3, width: s * 0.48, height: s * 0.4, rx: s * 0.04 });
        });
        break;
      case "gateway":
        shape("line", { x1: s * 0.3, y1: s * 0.18, x2: s * 0.3, y2: s * 0.82 });
        shape("line", { x1: s * 0.7, y1: s * 0.18, x2: s * 0.7, y2: s * 0.82 });
        shape("line", { x1: s * 0.15, y1: cy, x2: s * 0.78, y2: cy });
        shape("polygon", {
          points: `${s * 0.7},${s * 0.4} ${s * 0.86},${cy} ${s * 0.7},${s * 0.6}`,
          fill: color, stroke: "none",
        });
        break;
      case "network":
        [[cx, s * 0.2], [s * 0.22, s * 0.68], [s * 0.78, s * 0.68]].forEach(([x, y]) => {
          shape("circle", { cx: x, cy: y, r: s * 0.09 });
        });
        shape("line", { x1: cx, y1: s * 0.2, x2: s * 0.22, y2: s * 0.68 });
        shape("line", { x1: cx, y1: s * 0.2, x2: s * 0.78, y2: s * 0.68 });
        shape("line", { x1: s * 0.22, y1: s * 0.68, x2: s * 0.78, y2: s * 0.68 });
        break;
      case "container":
        shape("polygon", {
          points: [[0.5, 0.12], [0.85, 0.3], [0.85, 0.7], [0.5, 0.88], [0.15, 0.7], [0.15, 0.3]]
            .map(([x, y]) => `${s * x},${s * y}`).join(" "),
        });
        break;
      case "security":
        shape("polygon", {
          points: [[0.5, 0.13], [0.82, 0.26], [0.82, 0.55], [0.5, 0.88], [0.18, 0.55], [0.18, 0.26]]
            .map(([x, y]) => `${s * x},${s * y}`).join(" "),
        });
        break;
      case "cdn":
        shape("circle", { cx, cy, r: s * 0.32 });
        shape("ellipse", { cx, cy, rx: s * 0.14, ry: s * 0.32 });
        shape("line", { x1: cx - s * 0.32, y1: cy, x2: cx + s * 0.32, y2: cy });
        break;
      case "dns":
        shape("circle", { cx, cy, r: s * 0.32 });
        shape("line", { x1: cx - s * 0.3, y1: cy - s * 0.1, x2: cx + s * 0.3, y2: cy - s * 0.1 });
        shape("line", { x1: cx - s * 0.3, y1: cy + s * 0.1, x2: cx + s * 0.3, y2: cy + s * 0.1 });
        break;
      case "user":
        shape("circle", { cx, cy: s * 0.32, r: s * 0.16 });
        shape("polygon", {
          points: `${s * 0.22},${s * 0.84} ${s * 0.78},${s * 0.84} ${s * 0.68},${s * 0.58} ${s * 0.32},${s * 0.58}`,
        });
        break;
      case "monitoring":
        [0.25, 0.45, 0.65].forEach((h, i) => {
          shape("rect", { x: s * (0.22 + i * 0.2), y: s * (0.82 - h), width: s * 0.12, height: s * h });
        });
        break;
      default: // generic cloud -- three overlapping circles approximate a cloud silhouette
        shape("circle", { cx: s * 0.38, cy: s * 0.56, r: s * 0.2 });
        shape("circle", { cx: s * 0.6, cy: s * 0.46, r: s * 0.24 });
        shape("circle", { cx: s * 0.76, cy: s * 0.58, r: s * 0.16 });
    }
  }

  // Dispatcher for the current #diagramSelect value -- shared loading/
  // error/empty-state handling (now keyed per-name via DIAGRAM_META) for
  // all three kinds, then delegates the actual drawing to whichever of
  // renderGraphDiagram/renderGanttChart applies.
  function renderDiagram() {
    const d = state.diagram;
    const meta = DIAGRAM_META[d.name];
    const kind = meta.kind;

    el.cloudarchDisclaimer.textContent = meta.disclaimer;
    // The IaC zip has no meaning for anything but the cloudarch diagram
    // itself -- it's generated by CloudArch_IaC_Pipeline FROM the cloud
    // architecture, never from a Visio export or a project plan.
    el.cloudarchDownloadIacBtn.hidden = d.name !== "cloudarch";
    // Zoom/pan, "Export PNG", and "Auto-arrange" are all meaningless for a
    // kind that's already a flat, server-rendered image with no on-screen
    // SVG and no node positions to rearrange -- "Download file" (always
    // visible) is the way to get it at full resolution. cloudarchZoomControls
    // already covers cloudarchAutoArrangeZoomBtn (nested inside it), but
    // cloudarchAutoArrangeBtn is a separate top-toolbar button and needs
    // its own toggle here, same as cloudarchExportBtn.
    el.cloudarchZoomControls.hidden = kind === "png";
    el.cloudarchExportBtn.hidden = kind === "png";
    el.cloudarchAutoArrangeBtn.hidden = kind === "png";

    if (kind === "png") {
      renderPngDiagram(d, meta);
      return;
    }

    // A parse failure is folded into the same "error" bucket as a fetch
    // failure (both cleared on the next successful load/parse) -- only
    // reachable for kind "xml", whose XML is re-parsed fresh on every
    // render (see state.diagram's own comment); "graph"/"gantt" data
    // already arrived pre-parsed from the server.
    let error = d.error;
    let vertices = d.vertices || [];
    let edges = d.edges || [];
    const tasks = d.tasks || [];
    if (kind === "xml" && !error && !d.loading && d.raw !== null) {
      try {
        ({ vertices, edges } = parseDrawioXml(d.raw));
      } catch (err) {
        error = (err && err.message) || "Could not parse the diagram.";
      }
    }

    const attempted = d.raw !== null || d.vertices !== null || d.tasks !== null;
    // Named tasks only, for "gantt" -- matches renderGanttChart's own
    // `rows` filter, so "Diagram is empty" can't disagree with what
    // actually gets drawn.
    const itemCount = kind === "gantt" ? tasks.filter((t) => t.name).length : vertices.length;

    if (d.loading) {
      el.cloudarchStatus.textContent = "Loading…";
    } else if (error) {
      el.cloudarchStatus.textContent = "Error";
    } else if (attempted) {
      el.cloudarchStatus.textContent = kind === "gantt"
        ? `${tasks.length} task${tasks.length === 1 ? "" : "s"}`
        : `${vertices.length} shape${vertices.length === 1 ? "" : "s"}, ` +
          `${edges.length} connection${edges.length === 1 ? "" : "s"}`;
    } else {
      el.cloudarchStatus.textContent = "Not loaded";
    }

    const hasData = attempted && !d.loading && !error && itemCount > 0;
    el.cloudarchImg.hidden = true;
    el.cloudarchSvg.toggleAttribute("hidden", !hasData);
    el.cloudarchEmpty.style.display = hasData ? "none" : "";

    if (!hasData) {
      d.contentWidth = null;
      d.contentHeight = null;
      el.cloudarchSvg.innerHTML = "";
      if (d.loading) {
        el.cloudarchEmptyTitle.textContent = "Loading…";
        el.cloudarchEmptyText.textContent = `Fetching the connected backend's current ${meta.label}…`;
      } else if (error) {
        el.cloudarchEmptyTitle.textContent = "Couldn't load the diagram";
        el.cloudarchEmptyText.textContent = error;
      } else if (attempted && itemCount === 0) {
        el.cloudarchEmptyTitle.textContent = "Diagram is empty";
        el.cloudarchEmptyText.textContent =
          `output/${meta.filename} exists but contains no ${kind === "gantt" ? "tasks" : "shapes"}.`;
      } else {
        el.cloudarchEmptyTitle.textContent = "No diagram loaded";
        el.cloudarchEmptyText.textContent = "Click the refresh icon to load the connected backend's current " +
          `output/${meta.filename} ${meta.label}.`;
      }
      return;
    }

    if (kind === "gantt") {
      renderGanttChart(tasks);
    } else {
      renderGraphDiagram(vertices, edges, { useCloudIcons: kind === "xml" });
    }
  }

  // kind "png" -- a real image, so there's nothing to parse/lay out here;
  // this only toggles which element is visible (#cloudarchImg vs. the SVG/
  // empty-state) and points the <img> at the already-fetched blob's object
  // URL (see loadDiagram).
  function renderPngDiagram(d, meta) {
    const hasData = !d.loading && !d.error && !!d.imageUrl;
    el.cloudarchStatus.textContent = d.loading ? "Loading…" : d.error ? "Error" : hasData ? "Image loaded" : "Not loaded";
    el.cloudarchSvg.toggleAttribute("hidden", true);
    el.cloudarchImg.hidden = !hasData;
    el.cloudarchEmpty.style.display = hasData ? "none" : "";

    if (hasData) {
      el.cloudarchImg.src = d.imageUrl;
      return;
    }

    el.cloudarchImg.removeAttribute("src");
    if (d.loading) {
      el.cloudarchEmptyTitle.textContent = "Loading…";
      el.cloudarchEmptyText.textContent = `Fetching the connected backend's current ${meta.label}…`;
    } else if (d.error) {
      el.cloudarchEmptyTitle.textContent = "Couldn't load the diagram";
      el.cloudarchEmptyText.textContent = d.error;
    } else {
      el.cloudarchEmptyTitle.textContent = "No diagram loaded";
      el.cloudarchEmptyText.textContent = "Click the refresh icon to load the connected backend's current " +
        `output/${meta.filename} ${meta.label}.`;
    }
  }

  // Draws a node+edge graph from EITHER source: kind "xml"'s own
  // parseDrawioXml output (useCloudIcons true -- real mxGraph style/
  // value/absX/absY already present) or kind "graph"'s server-parsed
  // {id, label, x, y, width, height}/{source, target} vsdx shapes
  // (useCloudIcons false -- normalized below into the same id/value/
  // style/width/height/absX/absY/points shape so the drawing code never
  // needs a second code path).
  function renderGraphDiagram(rawVertices, rawEdges, { useCloudIcons }) {
    const vertices = useCloudIcons ? rawVertices : rawVertices.map((v) => ({
      id: v.id, value: v.label || "", style: v.style || {}, width: v.width, height: v.height, absX: v.x, absY: v.y,
    }));
    const edges = useCloudIcons ? rawEdges : rawEdges.map((e) => ({
      source: e.source, target: e.target, style: {}, points: [], value: "",
    }));

    const byId = new Map(vertices.map((v) => [v.id, v]));

    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    vertices.forEach((v) => {
      minX = Math.min(minX, v.absX);
      minY = Math.min(minY, v.absY);
      maxX = Math.max(maxX, v.absX + v.width);
      maxY = Math.max(maxY, v.absY + v.height);
    });
    const contentWidth = Math.max(1, maxX - minX);
    const contentHeight = Math.max(1, maxY - minY);
    // Stashed for Export PNG, which renders the FULL diagram at its own
    // native size regardless of whatever zoom/pan the on-screen view
    // currently has -- see exportDiagramPng.
    state.diagram.contentWidth = contentWidth;
    state.diagram.contentHeight = contentHeight;

    const wrapWidth = el.cloudarchCanvasWrap.clientWidth || 600;
    const wrapHeight = el.cloudarchCanvasWrap.clientHeight || 400;
    el.cloudarchSvg.setAttribute("viewBox", `0 0 ${wrapWidth} ${wrapHeight}`);
    el.cloudarchSvg.innerHTML = "";

    const defs = document.createElementNS(SVG_NS, "defs");
    defs.innerHTML = `
      <marker id="cloudarchArrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M0,0 L10,5 L0,10 Z" class="cloudarch-arrow"></path>
      </marker>
    `;
    el.cloudarchSvg.appendChild(defs);

    const viewport = document.createElementNS(SVG_NS, "g");
    viewport.setAttribute("id", "cloudarchViewport");

    // Vertices BEFORE edges -- matches real mxGraph z-order: a cell's
    // children paint on top of it, and edges (always parent="1", always
    // emitted LAST in the generator's own document order -- see
    // process_toolkit.cloudarch.layout's own edge-emitting loop, which
    // runs after every zone/component loop) are therefore always the
    // topmost layer, over every zone/component regardless of nesting
    // depth. Getting this backwards (edges first, as an earlier version
    // of this function did) looked fine for a cross-zone edge crossing
    // open space, but any edge fully CONTAINED within one zone's own
    // bounding box -- i.e. exactly what "an internal connection between
    // two things in the same zone" looks like -- was then completely
    // painted over by that zone's own opaque background rect, which
    // renders as part of the vertex pass; confirmed directly against a
    // real generated diagram where every such same-zone edge (e.g. an
    // EC2 instance to its own NAT Gateway, both inside one Availability
    // Zone swimlane) was invisible for exactly this reason.
    const vertexGroup = document.createElementNS(SVG_NS, "g");
    vertices.forEach((v) => {
      const style = v.style;
      const g = document.createElementNS(SVG_NS, "g");
      g.setAttribute("class", "cloudarch-node");
      g.setAttribute("transform", `translate(${v.absX - minX}, ${v.absY - minY})`);

      // A component's own icon child cell (style="shape=mxgraph.<provider>.
      // <name>;fillColor=...;...") -- draw a recognizable service-category
      // glyph instead of a flat colored box; see appendCloudArchGlyph's own
      // docstring. Gated on an EMPTY value, not just style.shape alone --
      // a real VPC/VNet zone container also sets shape (e.g.
      // "shape=mxgraph.aws4.group") but carries a real label ("<b>AWS
      // VPC</b>") and a full zone-sized box, confirmed against a real
      // generated diagram -- routing that into the icon-glyph branch
      // would draw one giant, wrongly-scaled glyph instead of the zone's
      // own border+label. An icon cell's own value is always "" (also
      // confirmed directly), so this reliably tells the two apart. Gated
      // on useCloudIcons too -- a Visio shape never carries this style key.
      if (useCloudIcons && style.shape && !v.value) {
        appendCloudArchGlyph(g, classifyShapeToken(style), Math.min(v.width, v.height), style.fillColor || "#5f6368");
        vertexGroup.appendChild(g);
        return;
      }

      const isImagePlaceholder = style.image != null; // the rare Azure VNet "badge" cell -- no fillColor/strokeColor of its own
      const rect = document.createElementNS(SVG_NS, "rect");
      rect.setAttribute("width", String(v.width));
      rect.setAttribute("height", String(v.height));
      const arcSize = style.arcSize ? Number(style.arcSize) : 4;
      rect.setAttribute("rx", style.rounded === "1" ? String(Math.min(v.width, v.height) * arcSize / 100) : "0");
      rect.setAttribute("fill", isImagePlaceholder ? "var(--accent-soft, #eef0ff)" : (style.fillColor || "var(--bg-elevated, #ffffff)"));
      rect.setAttribute("stroke", isImagePlaceholder ? "var(--accent, #4f5eff)" : (style.strokeColor || "var(--border, #9aa0a6)"));
      rect.setAttribute("stroke-width", style.strokeWidth || "1.5");
      if (style.dashed === "1") rect.setAttribute("stroke-dasharray", "4,3");
      g.appendChild(rect);

      const isSwimlane = !!style.swimlane;
      const headerHeight = isSwimlane ? Number(style.startSize || 20) : v.height;
      if (isSwimlane && v.height > headerHeight) {
        const divider = document.createElementNS(SVG_NS, "line");
        divider.setAttribute("x1", "0");
        divider.setAttribute("x2", String(v.width));
        divider.setAttribute("y1", String(headerHeight));
        divider.setAttribute("y2", String(headerHeight));
        divider.setAttribute("stroke", style.strokeColor || "#9aa0a6");
        g.appendChild(divider);
      }

      if (v.value && v.width > 4 && headerHeight > 4) {
        // spacingTop/spacingLeft -- how far the generator pushed this
        // label's own text away from the box's top/left edge (e.g. 74px
        // for a component WITH an icon, reserving exactly the icon's own
        // slot so the two don't overlap -- see
        // process_toolkit.cloudarch.layout.SPACING_TOP_WITH_ICON). Ignoring
        // these previously meant every label started right at the box's
        // top edge regardless, overlapping any icon drawn there. Always 0
        // for a Visio-sourced box (style = {}), which is correct -- those
        // never reserve an icon slot.
        const spacingTop = Math.min(headerHeight - 4, Number(style.spacingTop || 0));
        const spacingLeft = Math.min(v.width - 4, Number(style.spacingLeft || 0));
        const fo = document.createElementNS(SVG_NS, "foreignObject");
        fo.setAttribute("x", String(2 + spacingLeft));
        fo.setAttribute("y", String(2 + spacingTop));
        fo.setAttribute("width", String(Math.max(0, v.width - 4 - spacingLeft)));
        fo.setAttribute("height", String(Math.max(0, headerHeight - 4 - spacingTop)));
        const label = document.createElement("div");
        label.className = "cloudarch-cell-label";
        label.style.textAlign = style.align === "left" ? "left" : style.align === "right" ? "right" : "center";
        label.style.justifyContent = style.verticalAlign === "top" ? "flex-start" : "center";
        label.style.color = style.fontColor || "var(--text, #202124)";
        label.style.fontSize = `${style.fontSize || 11}px`;
        // Trusted HTML ("<b>Title</b><br/>...") only for useCloudIcons --
        // this project's own layout-engine-authored markup, the same
        // trust tier as an agent reply's markdown-lite HTML elsewhere in
        // this file (see addMessage/renderMarkdownLite). A Visio shape's
        // own text is arbitrary file content with no such HTML-label
        // convention, so it stays textContent -- matching the Process/
        // Design tree viewer and Agent Network graph's own choice for
        // the same reason.
        if (useCloudIcons) setSanitizedDiagramLabel(label, v.value);
        else label.textContent = v.value;
        fo.appendChild(label);
        g.appendChild(fo);
      }

      vertexGroup.appendChild(g);
    });
    viewport.appendChild(vertexGroup);

    const edgeGroup = document.createElementNS(SVG_NS, "g");
    edges.forEach((edge) => {
      const src = byId.get(edge.source);
      const tgt = byId.get(edge.target);
      if (!src || !tgt) return; // dangling reference -- skip rather than draw a broken edge

      const exit = mxEdgeAnchor(src, edge.style, "exitX", "exitY");
      const entry = mxEdgeAnchor(tgt, edge.style, "entryX", "entryY");
      const pathPts = [exit, ...edge.points, entry];

      const polyline = document.createElementNS(SVG_NS, "polyline");
      polyline.setAttribute("points", pathPts.map((p) => `${p.x - minX},${p.y - minY}`).join(" "));
      polyline.setAttribute("class", "cloudarch-edge");
      polyline.setAttribute("stroke", edge.style.strokeColor || "#5f6368");
      if (edge.style.dashed === "1") polyline.setAttribute("stroke-dasharray", "5,4");
      polyline.setAttribute("marker-end", "url(#cloudarchArrow)");
      edgeGroup.appendChild(polyline);

      const labelText = htmlToText(edge.value);
      if (labelText) {
        // The generator's own label placement (a fraction along the path,
        // plus a collision-avoidance pixel offset -- see
        // process_toolkit.cloudarch.layout's own edge-emitting code) isn't
        // reconstructed here; the path's own midpoint is a close enough
        // stand-in for a readable rendering.
        const mid = pathPts[Math.floor(pathPts.length / 2)];
        const label = document.createElementNS(SVG_NS, "text");
        label.setAttribute("x", String(mid.x - minX));
        label.setAttribute("y", String(mid.y - minY - 4));
        label.setAttribute("text-anchor", "middle");
        label.setAttribute("class", "cloudarch-edge-label");
        label.textContent = labelText;
        edgeGroup.appendChild(label);
      }
    });
    viewport.appendChild(edgeGroup);

    el.cloudarchSvg.appendChild(viewport);

    if (state.diagram.autoFit) {
      computeDiagramFitView(contentWidth, contentHeight, wrapWidth, wrapHeight);
    }
    applyDiagramTransform();
  }

  const GANTT_ROW_HEIGHT = 28;
  const GANTT_LABEL_WIDTH = 260;
  const GANTT_CHART_WIDTH = 900; // the calendar axis's own pixel width, independent of the label column
  const GANTT_TOP_PADDING = 36; // room for the date-axis header row
  const GANTT_TICK_COUNT = 6;
  const GANTT_INDENT = 16;

  // Draws one horizontal bar per task (document order -- already the
  // correct WBS sequence, see parse_mspdi_tasks's own docstring),
  // indented by outline_level and visually widened for a summary task,
  // on an x-axis calendar-scaled from the earliest start to the latest
  // finish across every dated task. Reuses the SAME SVG canvas/pan-zoom/
  // PNG-export machinery as renderGraphDiagram (both converge on
  // state.diagram.view/contentWidth/contentHeight).
  function renderGanttChart(tasks) {
    const rows = tasks.filter((t) => t.name);
    const dated = rows.filter((t) => t.start && t.finish);

    let minTime = Infinity, maxTime = -Infinity;
    dated.forEach((t) => {
      const s = new Date(t.start).getTime();
      const f = new Date(t.finish).getTime();
      if (!Number.isNaN(s)) minTime = Math.min(minTime, s);
      if (!Number.isNaN(f)) maxTime = Math.max(maxTime, f);
    });
    if (!Number.isFinite(minTime) || !Number.isFinite(maxTime) || maxTime <= minTime) {
      // No real dated task (or a single-instant plan) -- a one-day
      // window keeps the axis math below well-defined without drawing
      // any bar that wasn't actually backed by a real start/finish.
      minTime = Number.isFinite(minTime) ? minTime : Date.now();
      maxTime = minTime + 24 * 60 * 60 * 1000;
    }

    const contentWidth = GANTT_LABEL_WIDTH + GANTT_CHART_WIDTH;
    const contentHeight = GANTT_TOP_PADDING + Math.max(1, rows.length) * GANTT_ROW_HEIGHT;
    state.diagram.contentWidth = contentWidth;
    state.diagram.contentHeight = contentHeight;

    const wrapWidth = el.cloudarchCanvasWrap.clientWidth || 600;
    const wrapHeight = el.cloudarchCanvasWrap.clientHeight || 400;
    el.cloudarchSvg.setAttribute("viewBox", `0 0 ${wrapWidth} ${wrapHeight}`);
    el.cloudarchSvg.innerHTML = "";

    const viewport = document.createElementNS(SVG_NS, "g");
    viewport.setAttribute("id", "cloudarchViewport");

    const timeToX = (ms) => GANTT_LABEL_WIDTH + ((ms - minTime) / (maxTime - minTime)) * GANTT_CHART_WIDTH;

    for (let i = 0; i <= GANTT_TICK_COUNT; i += 1) {
      const t = minTime + (i / GANTT_TICK_COUNT) * (maxTime - minTime);
      const x = timeToX(t);

      const tick = document.createElementNS(SVG_NS, "line");
      tick.setAttribute("x1", String(x));
      tick.setAttribute("x2", String(x));
      tick.setAttribute("y1", String(GANTT_TOP_PADDING - 8));
      tick.setAttribute("y2", String(contentHeight));
      tick.setAttribute("class", "gantt-gridline");
      viewport.appendChild(tick);

      const tickLabel = document.createElementNS(SVG_NS, "text");
      tickLabel.setAttribute("x", String(x));
      tickLabel.setAttribute("y", String(GANTT_TOP_PADDING - 14));
      tickLabel.setAttribute("text-anchor", "middle");
      tickLabel.setAttribute("class", "gantt-axis-label");
      tickLabel.textContent = new Date(t).toLocaleDateString();
      viewport.appendChild(tickLabel);
    }

    rows.forEach((task, index) => {
      const y = GANTT_TOP_PADDING + index * GANTT_ROW_HEIGHT;
      const indent = Math.max(task.outline_level - 1, 0) * GANTT_INDENT;

      const nameEl = document.createElementNS(SVG_NS, "text");
      nameEl.setAttribute("x", String(8 + indent));
      nameEl.setAttribute("y", String(y + GANTT_ROW_HEIGHT / 2 + 4));
      nameEl.setAttribute("class", task.is_summary ? "gantt-row-label gantt-row-label-summary" : "gantt-row-label");
      nameEl.textContent = task.name;
      viewport.appendChild(nameEl);

      if (!task.start || !task.finish) return; // no fabricated bar for a task the scheduler didn't date

      const s = new Date(task.start).getTime();
      const f = new Date(task.finish).getTime();
      if (Number.isNaN(s) || Number.isNaN(f)) return;

      const x1 = timeToX(s);
      const x2 = Math.max(x1 + 2, timeToX(f));
      const bar = document.createElementNS(SVG_NS, "rect");
      bar.setAttribute("x", String(x1));
      bar.setAttribute("y", String(y + (task.is_summary ? 5 : 7)));
      bar.setAttribute("width", String(x2 - x1));
      bar.setAttribute("height", String(task.is_summary ? GANTT_ROW_HEIGHT - 10 : GANTT_ROW_HEIGHT - 14));
      bar.setAttribute("rx", "3");
      bar.setAttribute("class", task.is_summary ? "gantt-bar gantt-bar-summary" : "gantt-bar");
      viewport.appendChild(bar);
    });

    el.cloudarchSvg.appendChild(viewport);

    if (state.diagram.autoFit) {
      computeDiagramFitView(contentWidth, contentHeight, wrapWidth, wrapHeight);
    }
    applyDiagramTransform();
  }

  // Fetches the currently selected #diagramSelect name fresh -- no
  // per-name caching, matching #artifactSelect's own loadArtifact (see
  // its change handler further up).
  async function loadDiagram(name) {
    const baseUrl = currentBaseUrl();
    if (!baseUrl) {
      toast("Set a Base URL and click Connect first.");
      return;
    }
    const meta = DIAGRAM_META[name];
    const d = state.diagram;
    d.loading = true;
    d.error = null;
    renderDiagram();
    try {
      if (meta.kind === "png") {
        // Real binary image -- fetched from the existing /download route
        // (there is no separate JSON-wrapped view route for this kind,
        // see renderDiagram) as a blob, same authenticated-fetch
        // requirement as every other download on this page (a plain
        // <img src="..."> can't carry the Authorization/X-API-Key header
        // a configured backend requires).
        const res = await fetch(withSessionIdParam(`${baseUrl}/artifacts/${name}/download`), {
          method: "GET",
          headers: { ...authHeaders() },
        });
        if (!res.ok) {
          const body = await res.json().catch(() => ({}));
          throw new Error(body.error || `Request failed (${res.status}).`);
        }
        const blob = await res.blob();
        if (d.imageUrl) URL.revokeObjectURL(d.imageUrl);
        d.imageUrl = URL.createObjectURL(blob);
      } else {
        const res = await fetch(withSessionIdParam(`${baseUrl}/artifacts/${name}`), {
          method: "GET",
          headers: { ...authHeaders() },
        });
        const body = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(body.error || `Request failed (${res.status}).`);
        }
        // Exactly one of raw/vertices+edges/tasks gets populated, per
        // `kind` -- see DIAGRAM_META and state.diagram's own comments.
        d.raw = meta.kind === "xml" ? body.data : null;
        d.vertices = meta.kind === "graph" ? body.data.vertices : null;
        d.edges = meta.kind === "graph" ? body.data.edges : null;
        d.tasks = meta.kind === "gantt" ? body.data.tasks : null;
      }
      d.autoFit = true;
    } catch (err) {
      if (d.imageUrl) URL.revokeObjectURL(d.imageUrl);
      d.raw = null;
      d.vertices = null;
      d.edges = null;
      d.tasks = null;
      d.imageUrl = null;
      d.error = (err && err.message) || String(err);
    } finally {
      d.loading = false;
      renderDiagram();
    }
  }

  el.diagramSelect.addEventListener("change", () => {
    const name = el.diagramSelect.value;
    if (name === state.diagram.name) return; // already the active one
    const meta = DIAGRAM_META[name];
    if (state.diagram.imageUrl) URL.revokeObjectURL(state.diagram.imageUrl);
    state.diagram = {
      name, kind: meta.kind,
      raw: null, vertices: null, edges: null, tasks: null, imageUrl: null,
      loading: false, error: null,
      view: { x: 0, y: 0, scale: 1 }, autoFit: true,
      contentWidth: null, contentHeight: null,
    };
    loadDiagram(name);
  });

  el.cloudarchRefreshBtn.addEventListener("click", () => loadDiagram(state.diagram.name));

  const DIAGRAM_EXPORT_SCALE = 2; // 2x pixel density, so exported text/icons stay crisp rather than blown up from a small on-screen view

  // The exported SVG is serialized into a STANDALONE document with no
  // access to this page's own stylesheet/CSS variables, so the handful
  // of classes the live rendering actually depends on (cloudarch-edge/
  // -arrow/-edge-label/-cell-label/gantt-*) need their values inlined
  // explicitly.
  //
  // Deliberately LIGHT-THEME LITERALS, not this page's CURRENT resolved
  // --text/--text-faint (the previous version's approach) -- the export
  // canvas below always paints a solid #ffffff background regardless of
  // theme (see exportDiagramPng's own comment on why), so text colors
  // must match that fixed white background unconditionally too. Reading
  // the live theme's CSS variables instead was confirmed to produce a
  // genuinely unreadable export: in dark mode, --text/--text-faint
  // resolve to near-white (#eceef3 / #6b7082), rendered straight onto
  // this always-white background -- exactly a real report of edge/arrow
  // labels being "white on white" in an exported PNG.
  function diagramExportStyle() {
    const cs = getComputedStyle(document.documentElement);
    const textFaint = "#9299a8"; // light theme's own --text-faint (style.css :root)
    const text = "#1b1d22"; // light theme's own --text (style.css :root)
    const border = "#e3e5ea"; // light theme's own --border (style.css :root)
    const accent = "#4f5eff"; // light theme's own --accent (style.css :root)
    const accentSoft = "#eef0ff"; // light theme's own --accent-soft (style.css :root)
    const fontFamily = cs.getPropertyValue("--font").trim() || "sans-serif";
    return `
      .cloudarch-edge { stroke-width: 1.6; fill: none; }
      .cloudarch-arrow { fill: ${textFaint}; }
      .cloudarch-edge-label { font-size: 10.5px; font-weight: 650; fill: ${text}; }
      .cloudarch-cell-label {
        width: 100%; height: 100%; display: flex; flex-direction: column;
        justify-content: center; overflow: hidden; line-height: 1.3; font-family: ${fontFamily};
      }
      .gantt-gridline { stroke: #a3aabd; stroke-width: 1; }
      .gantt-axis-label { font-size: 10px; fill: ${textFaint}; }
      .gantt-row-label { font-size: 11px; fill: ${text}; font-family: ${fontFamily}; }
      .gantt-row-label-summary { font-weight: 700; }
      .gantt-bar { fill: ${accentSoft}; stroke: ${accent}; stroke-width: 1; }
      .gantt-bar-summary { fill: ${accent}; stroke: ${accent}; }
    `;
  }

  // Exports the FULL diagram (not whatever's currently zoomed/panned
  // into view) as a PNG, at DIAGRAM_EXPORT_SCALE x its own native
  // pixel size so text/icons stay legible rather than scaling up a tiny
  // on-screen thumbnail. Clones the live SVG rather than re-rendering
  // from scratch, so the export always matches exactly what's on screen
  // (minus zoom/pan) with zero duplicated drawing logic -- works
  // identically for a graph or a Gantt chart, since both already draw
  // into the same #cloudarchSvg.
  async function exportDiagramPng() {
    const { contentWidth, contentHeight } = state.diagram;
    if (!contentWidth || !contentHeight || el.cloudarchSvg.hasAttribute("hidden")) {
      toast("Load a diagram first.");
      return;
    }

    const clone = el.cloudarchSvg.cloneNode(true);
    clone.removeAttribute("hidden");
    clone.setAttribute("viewBox", `0 0 ${contentWidth} ${contentHeight}`);
    clone.setAttribute("width", String(contentWidth));
    clone.setAttribute("height", String(contentHeight));

    // Reset to the FULL, un-zoomed/un-panned view -- an export should
    // show the whole diagram, not whatever crop/zoom level the user
    // happens to be looking at right now.
    const viewport = clone.querySelector("#cloudarchViewport");
    if (viewport) viewport.setAttribute("transform", "translate(0, 0) scale(1)");

    // A solid white background (matching the diagram XML's own
    // background="#FFFFFF" -- see process_toolkit.cloudarch.layout --
    // rather than this page's current theme) since the live on-screen
    // SVG has no background of its own (it relies on its CSS canvas
    // wrapper) and a transparent PNG background looks broken in most
    // viewers.
    const bg = document.createElementNS(SVG_NS, "rect");
    bg.setAttribute("width", String(contentWidth));
    bg.setAttribute("height", String(contentHeight));
    bg.setAttribute("fill", "#ffffff");
    clone.insertBefore(bg, clone.firstChild);

    const styleEl = document.createElementNS(SVG_NS, "style");
    styleEl.textContent = diagramExportStyle();
    clone.insertBefore(styleEl, clone.firstChild);

    const svgText = new XMLSerializer().serializeToString(clone);
    const img = new Image();
    try {
      await new Promise((resolve, reject) => {
        img.onload = resolve;
        img.onerror = () => reject(new Error("Could not render the diagram for export."));
        img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svgText)}`;
      });
    } catch (err) {
      toast((err && err.message) || "Export failed.");
      return;
    }

    const canvas = document.createElement("canvas");
    canvas.width = Math.round(contentWidth * DIAGRAM_EXPORT_SCALE);
    canvas.height = Math.round(contentHeight * DIAGRAM_EXPORT_SCALE);
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);

    canvas.toBlob(async (blob) => {
      if (!blob) {
        toast("Export failed.");
        return;
      }
      const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
      const filename = `${state.diagram.name.replace(/_/g, "-")}-${stamp}.png`;
      const result = await saveFile(blob, filename, { description: "PNG image", accept: { "image/png": [".png"] } });
      if (result === "picker") toast("Diagram exported.");
      else if (result === "download") toast("Diagram downloaded.");
    }, "image/png");
  }

  el.cloudarchExportBtn.addEventListener("click", exportDiagramPng);

  // Downloads the real underlying file (vs. the on-screen SVG
  // re-rendering exportDiagramPng above draws from) for whichever
  // diagram is currently selected -- all six names share the same
  // /artifacts/<name>/download route shape.
  async function downloadDiagramFile() {
    const name = state.diagram.name;
    const meta = DIAGRAM_META[name];
    const blob = await fetchArtifactBlob(`/artifacts/${name}/download`);
    if (!blob) return;
    const isVsdx = meta.filename.endsWith(".vsdx");
    const isPng = meta.filename.endsWith(".png");
    const result = await saveFile(blob, meta.filename, {
      description: isVsdx ? "Visio file" : isPng ? "PNG image" : "XML file",
      accept: isVsdx
        ? { "application/vnd.ms-visio.drawing.main+xml": [".vsdx"] }
        : isPng
          ? { "image/png": [".png"] }
          : { "application/xml": [".xml"] },
    });
    if (result === "picker") toast(`${meta.filename} saved.`);
    else if (result === "download") toast(`${meta.filename} downloaded.`);
  }
  el.cloudarchDownloadXmlBtn.addEventListener("click", downloadDiagramFile);

  // Downloads the generated Infrastructure-as-Code zip (see
  // CloudArch_IaC_Pipeline, both ports) -- only shown when the cloudarch
  // diagram itself is selected (see renderDiagram). A 404 here just
  // means the IaC pipeline hasn't been run yet this session;
  // fetchArtifactBlob already surfaces that server-reported message via
  // toast.
  async function downloadCloudArchIacZip() {
    const blob = await fetchArtifactBlob("/artifacts/cloudarch_iac/download");
    if (!blob) return;
    const result = await saveFile(blob, "cloudarch_iac.zip", {
      description: "ZIP archive", accept: { "application/zip": [".zip"] },
    });
    if (result === "picker") toast("IaC ZIP saved.");
    else if (result === "download") toast("IaC ZIP downloaded.");
  }
  el.cloudarchDownloadIacBtn.addEventListener("click", downloadCloudArchIacZip);

  // Zoom / pan -- identical mechanics to the Agent Network tab's own
  // section further up (state.diagram.view instead of state.network.view,
  // #cloudarchViewport instead of #networkViewport); duplicated rather than
  // shared, the same way the Token Usage tab's own copy of this exact
  // pattern already is in this file. Shared across all three render
  // `kind`s, since renderGraphDiagram/renderGanttChart both converge on
  // the same state.diagram.view/contentWidth/contentHeight shape.
  function computeDiagramFitView(contentWidth, contentHeight, wrapWidth, wrapHeight) {
    const padding = 32;
    const scale = Math.min(
      1.15,
      Math.max(MIN_SCALE, Math.min(
        (wrapWidth - padding * 2) / contentWidth,
        (wrapHeight - padding * 2) / contentHeight,
      )),
    );
    state.diagram.view = {
      scale,
      x: (wrapWidth - contentWidth * scale) / 2,
      y: (wrapHeight - contentHeight * scale) / 2,
    };
  }

  function applyDiagramTransform() {
    const viewport = document.getElementById("cloudarchViewport");
    if (!viewport) return;
    const { x, y, scale } = state.diagram.view;
    viewport.setAttribute("transform", `translate(${x}, ${y}) scale(${scale})`);
  }

  // Whether the current selection has actually finished a load attempt
  // (any of the three `kind`-specific payload fields got populated) --
  // zoom/pan are no-ops before that, same as before per-kind.
  function diagramHasData() {
    const d = state.diagram;
    return d.raw !== null || d.vertices !== null || d.tasks !== null;
  }

  function zoomDiagramBy(factor) {
    if (!diagramHasData()) return;
    const wrapWidth = el.cloudarchCanvasWrap.clientWidth || 600;
    const wrapHeight = el.cloudarchCanvasWrap.clientHeight || 400;
    const view = state.diagram.view;
    const newScale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, view.scale * factor));
    const cx = wrapWidth / 2;
    const cy = wrapHeight / 2;
    const contentCx = (cx - view.x) / view.scale;
    const contentCy = (cy - view.y) / view.scale;
    state.diagram.view = {
      scale: newScale,
      x: cx - contentCx * newScale,
      y: cy - contentCy * newScale,
    };
    state.diagram.autoFit = false;
    applyDiagramTransform();
  }

  function resetDiagramView() {
    state.diagram.autoFit = true;
    renderDiagram();
  }

  function autoArrangeDiagram() {
    if (!diagramHasData()) return;
    state.diagram.autoFit = true;
    state.diagram.view = { x: 0, y: 0, scale: 1 };
    renderDiagram();
    toast("Diagram layout auto-arranged.");
  }

  el.cloudarchZoomInBtn.addEventListener("click", () => zoomDiagramBy(ZOOM_STEP));
  el.cloudarchZoomOutBtn.addEventListener("click", () => zoomDiagramBy(1 / ZOOM_STEP));
  if (el.cloudarchAutoArrangeZoomBtn) el.cloudarchAutoArrangeZoomBtn.addEventListener("click", autoArrangeDiagram);
  el.cloudarchResetViewBtn.addEventListener("click", resetDiagramView);
  if (el.cloudarchAutoArrangeBtn) el.cloudarchAutoArrangeBtn.addEventListener("click", autoArrangeDiagram);

  el.cloudarchCanvasWrap.addEventListener("wheel", (event) => {
    if (!diagramHasData()) return;
    event.preventDefault();
    zoomDiagramBy(event.deltaY < 0 ? 1.12 : 1 / 1.12);
  }, { passive: false });

  let cloudarchPanPointerId = null;
  let cloudarchPanStart = null;

  el.cloudarchSvg.addEventListener("pointerdown", (event) => {
    if (!diagramHasData()) return;
    cloudarchPanPointerId = event.pointerId;
    cloudarchPanStart = {
      clientX: event.clientX, clientY: event.clientY,
      viewX: state.diagram.view.x, viewY: state.diagram.view.y,
    };
    el.cloudarchSvg.setPointerCapture(event.pointerId);
    el.cloudarchSvg.classList.add("panning");
  });
  el.cloudarchSvg.addEventListener("pointermove", (event) => {
    if (cloudarchPanPointerId !== event.pointerId || !cloudarchPanStart) return;
    state.diagram.view = {
      ...state.diagram.view,
      x: cloudarchPanStart.viewX + (event.clientX - cloudarchPanStart.clientX),
      y: cloudarchPanStart.viewY + (event.clientY - cloudarchPanStart.clientY),
    };
    state.diagram.autoFit = false;
    applyDiagramTransform();
  });
  function endCloudArchPan(event) {
    if (cloudarchPanPointerId !== event.pointerId) return;
    cloudarchPanPointerId = null;
    cloudarchPanStart = null;
    el.cloudarchSvg.classList.remove("panning");
  }
  el.cloudarchSvg.addEventListener("pointerup", endCloudArchPan);
  el.cloudarchSvg.addEventListener("pointercancel", endCloudArchPan);

  // ---------------------------------------------------------------
  // Token Usage tab -- one bar per completed turn that reported a "usage"
  // field (see recordUsageTurn, called from sendMessage's "done" handling
  // for both the streaming and non-streaming-fallback paths). Bar height
  // is that turn's own total_tokens (so the chart genuinely rises and
  // falls turn to turn, not a monotonic running total), filled a solid
  // green/amber/red by usageLevel's fixed thresholds above. A thin dashed
  // trend line connects each bar's peak. Cost is estimated client-side
  // from the MODEL_PRICING lookup above, keyed off whichever model the
  // connected backend itself reports (see setDetectedModel) -- there is
  // no manual model picker, since the backend's own config is the source
  // of truth for which model actually ran.
  // ---------------------------------------------------------------
  function formatTokens(n) {
    return Number(n || 0).toLocaleString();
  }

  function formatCost(dollars) {
    if (dollars === null || dollars === undefined) return "—";
    if (dollars === 0) return "$0.00";
    if (dollars < 0.01) return "<$0.01";
    return `$${dollars.toFixed(dollars < 1 ? 4 : 2)}`;
  }

  function estimateTurnCost(turn) {
    const rates = currentPricingRates();
    if (!rates) return null;
    return (turn.promptTokens / 1e6) * rates.input + (turn.completionTokens / 1e6) * rates.output;
  }

  function estimateSessionCost() {
    const rates = currentPricingRates();
    if (!rates) return null;
    return state.usage.turns.reduce((sum, t) => sum + (estimateTurnCost(t) || 0), 0);
  }

  // Records whatever model name the connected backend itself just
  // reported (via GET /status for the ADK original's one static model, or
  // a turn's own usage.model for neuro-san's real per-turn model) and
  // refreshes anything depending on it -- the displayed model name, the
  // cost estimate, and an already-open detail panel's cost figure. No
  // user override: the backend's own config is the source of truth for
  // which model actually ran, so this is a readout, not a picker.
  function setDetectedModel(reportedModel) {
    if (!reportedModel || reportedModel === state.usage.autoDetectedModel) return;
    state.usage.autoDetectedModel = reportedModel;
    el.usageModelValue.textContent = findPricingByModelName(reportedModel)
      ? reportedModel
      : `${reportedModel} (no pricing data)`;
    renderUsageStats();
    refreshOpenUsageDetail();
  }

  function recordUsageTurn(usage, query) {
    if (!usage) return; // older backend, or a turn that made no LLM calls
    state.usage.turns.push({
      turnIndex: state.usage.turns.length + 1,
      timestamp: new Date(),
      promptTokens: usage.prompt_tokens || 0,
      completionTokens: usage.completion_tokens || 0,
      totalTokens: usage.total_tokens || 0,
      reportedModel: usage.model || null,
      query: query || "",
    });
    setDetectedModel(usage.model);
    renderUsageChart();
  }

  function renderUsageStats() {
    const turns = state.usage.turns;
    el.usageStatTurns.textContent = String(turns.length);
    const totalTokens = turns.reduce((sum, t) => sum + t.totalTokens, 0);
    el.usageStatTotalTokens.textContent = formatTokens(totalTokens);
    const last = turns[turns.length - 1];
    el.usageStatLastTokens.textContent = last ? formatTokens(last.totalTokens) : "—";

    if (turns.length === 0) {
      el.usageStatCost.textContent = "—";
      el.usageStatCost.title = "";
    } else if (!currentPricingRates()) {
      // No pricing table entry matches the detected model -- say so
      // explicitly rather than showing a bare "—" that looks identical
      // to "nothing happened yet".
      el.usageStatCost.textContent = "—";
      el.usageStatCost.title = state.usage.autoDetectedModel
        ? `No pricing data for "${state.usage.autoDetectedModel}"`
        : "No model detected yet";
    } else {
      el.usageStatCost.textContent = formatCost(estimateSessionCost());
      el.usageStatCost.title = "";
    }
  }

  const USAGE_SVG_NS = "http://www.w3.org/2000/svg";

  // Fixed per-bar footprint (not stretched to fill the canvas width the
  // way an earlier version of this did) -- bars pack together starting at
  // the left margin and the content's own width simply grows as more
  // turns arrive, same philosophy as computeNetworkLayout's "natural
  // size, let zoom/pan handle fitting" above. Content HEIGHT stays fixed
  // (this is a left-to-right timeline, not something that grows
  // vertically) so only width needs to accommodate turn count.
  const USAGE_BAR_WIDTH = 14;
  const USAGE_BAR_GAP = 6;
  const USAGE_PLOT_HEIGHT = 220;
  const USAGE_MARGIN = { left: 54, right: 16, top: 16, bottom: 8 };

  function computeUsageLayout() {
    const turns = state.usage.turns;
    if (turns.length === 0) return { bars: [], width: 0, height: 0, scaleMax: 1 };

    const maxValue = Math.max(...turns.map((t) => t.totalTokens), 1);
    // Headroom so the tallest bar doesn't touch the very top edge.
    const scaleMax = maxValue * 1.15;

    const width = USAGE_MARGIN.left + USAGE_MARGIN.right
      + turns.length * (USAGE_BAR_WIDTH + USAGE_BAR_GAP) - USAGE_BAR_GAP;
    const height = USAGE_MARGIN.top + USAGE_PLOT_HEIGHT + USAGE_MARGIN.bottom;

    const bars = turns.map((turn, index) => {
      const x = USAGE_MARGIN.left + index * (USAGE_BAR_WIDTH + USAGE_BAR_GAP);
      const barHeight = Math.max(2, (turn.totalTokens / scaleMax) * USAGE_PLOT_HEIGHT);
      const y = USAGE_MARGIN.top + USAGE_PLOT_HEIGHT - barHeight;
      return { turn, x, y, height: barHeight };
    });

    return { bars, width, height, scaleMax };
  }

  function renderUsageChart() {
    renderUsageStats();

    const turns = state.usage.turns;
    if (turns.length === 0) {
      el.usageEmpty.style.display = "";
      el.usageSvg.setAttribute("hidden", "");
      el.usageSvg.innerHTML = "";
      return;
    }
    el.usageEmpty.style.display = "none";
    el.usageSvg.removeAttribute("hidden");

    const { bars, width, height, scaleMax } = computeUsageLayout();

    // The SVG's own viewBox is pinned 1:1 to the canvas wrap's actual
    // pixel size -- NOT the content's size -- exactly like the Agent
    // Network tab, so the zoom/pan transform below (applied to
    // #usageViewport, not the viewBox itself) works in plain screen-
    // pixel-equivalent units instead of juggling two coordinate systems.
    const wrapWidth = el.usageCanvasWrap.clientWidth || 600;
    const wrapHeight = el.usageCanvasWrap.clientHeight || 300;
    el.usageSvg.setAttribute("viewBox", `0 0 ${wrapWidth} ${wrapHeight}`);
    el.usageSvg.innerHTML = "";

    const viewport = document.createElementNS(USAGE_SVG_NS, "g");
    viewport.setAttribute("id", "usageViewport");

    // Gridlines + axis labels at 0/50/100% of scaleMax -- drawn the full
    // CONTENT width (not just the visible canvas) so they still line up
    // with the bars once panned/zoomed.
    [0, 0.5, 1].forEach((frac) => {
      const y = USAGE_MARGIN.top + USAGE_PLOT_HEIGHT - frac * USAGE_PLOT_HEIGHT;
      const line = document.createElementNS(USAGE_SVG_NS, "line");
      line.setAttribute("x1", String(USAGE_MARGIN.left));
      line.setAttribute("x2", String(Math.max(width - USAGE_MARGIN.right, USAGE_MARGIN.left)));
      line.setAttribute("y1", String(y));
      line.setAttribute("y2", String(y));
      line.setAttribute("class", "usage-gridline");
      viewport.appendChild(line);

      const label = document.createElementNS(USAGE_SVG_NS, "text");
      label.setAttribute("x", String(USAGE_MARGIN.left - 8));
      label.setAttribute("y", String(y + 3));
      label.setAttribute("text-anchor", "end");
      label.setAttribute("class", "usage-axis-label");
      label.textContent = formatTokens(Math.round(frac * scaleMax));
      viewport.appendChild(label);
    });

    // Bars, one per turn.
    const trendPoints = [];
    bars.forEach(({ turn, x, y, height: barHeight }) => {
      trendPoints.push(`${x + USAGE_BAR_WIDTH / 2},${y}`);

      const level = usageLevel(turn.totalTokens);
      const g = document.createElementNS(USAGE_SVG_NS, "g");
      g.setAttribute("class", `usage-bar usage-bar-${level}${turn.turnIndex === state.usage.selectedTurnIndex ? " usage-bar-selected" : ""}`);
      g.setAttribute("tabindex", "0");
      g.setAttribute("role", "button");
      g.setAttribute("aria-label", `Turn ${turn.turnIndex}: ${turn.totalTokens} tokens`);
      g.addEventListener("click", () => showUsageDetail(turn.turnIndex));
      g.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          showUsageDetail(turn.turnIndex);
        }
      });

      const rect = document.createElementNS(USAGE_SVG_NS, "rect");
      rect.setAttribute("class", "usage-bar-fill");
      rect.setAttribute("x", String(x));
      rect.setAttribute("y", String(y));
      rect.setAttribute("width", String(USAGE_BAR_WIDTH));
      rect.setAttribute("height", String(barHeight));
      rect.setAttribute("rx", "2");
      g.appendChild(rect);

      const title = document.createElementNS(USAGE_SVG_NS, "title");
      title.textContent = `Turn ${turn.turnIndex}: ${turn.totalTokens.toLocaleString()} tokens — click for details`;
      g.appendChild(title);

      viewport.appendChild(g);
    });

    // Trend line connecting each bar's peak.
    if (trendPoints.length > 1) {
      const polyline = document.createElementNS(USAGE_SVG_NS, "polyline");
      polyline.setAttribute("points", trendPoints.join(" "));
      polyline.setAttribute("class", "usage-trend-line");
      viewport.appendChild(polyline);
    }

    el.usageSvg.appendChild(viewport);

    if (state.usage.autoFit) {
      computeUsageFitView(width, height, wrapWidth, wrapHeight);
    }
    applyUsageTransform();
  }

  // ---------------------------------------------------------------
  // Zoom / pan -- identical model to the Agent Network tab's (see its own
  // comment above computeFitView/applyNetworkTransform/zoomBy): adjusts
  // state.usage.view (x, y, scale) and re-applies it as a transform on
  // #usageViewport; computeUsageLayout's own bar positions never change.
  // autoFit stays true (recomputing a "fit everything" view on every
  // render, so newly streamed-in turns never end up off-screen) until the
  // user manually zooms or pans, at which point their view is left alone
  // until they click Reset.
  // ---------------------------------------------------------------
  function computeUsageFitView(contentWidth, contentHeight, wrapWidth, wrapHeight) {
    const padding = 24;
    const scale = Math.min(
      1.15, // don't blow a 1-2 turn chart up past a sensible size just because the canvas is big
      Math.max(MIN_SCALE, Math.min(
        (wrapWidth - padding * 2) / contentWidth,
        (wrapHeight - padding * 2) / contentHeight,
      )),
    );
    // Left-justified: anchor the content's own left/top edge inside the
    // padding rather than centering it, so a short chart (few turns)
    // starts flush at the left like a timeline, not floating centered.
    state.usage.view = {
      scale,
      x: padding,
      y: (wrapHeight - contentHeight * scale) / 2,
    };
  }

  function applyUsageTransform() {
    const viewport = document.getElementById("usageViewport");
    if (!viewport) return;
    const { x, y, scale } = state.usage.view;
    viewport.setAttribute("transform", `translate(${x}, ${y}) scale(${scale})`);
  }

  function zoomUsageBy(factor) {
    if (state.usage.turns.length === 0) return;
    const wrapWidth = el.usageCanvasWrap.clientWidth || 600;
    const wrapHeight = el.usageCanvasWrap.clientHeight || 300;
    const view = state.usage.view;
    const newScale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, view.scale * factor));
    // Zoom around the canvas's own center, not the content's origin --
    // keeps whatever's currently in the middle of the view in the middle
    // after zooming, instead of the view drifting toward a corner.
    const cx = wrapWidth / 2;
    const cy = wrapHeight / 2;
    const contentCx = (cx - view.x) / view.scale;
    const contentCy = (cy - view.y) / view.scale;
    state.usage.view = {
      scale: newScale,
      x: cx - contentCx * newScale,
      y: cy - contentCy * newScale,
    };
    state.usage.autoFit = false;
    applyUsageTransform();
  }

  function resetUsageView() {
    state.usage.autoFit = true;
    renderUsageChart();
  }

  function autoArrangeUsage() {
    if (state.usage.turns.length === 0) return;
    state.usage.autoFit = true;
    state.usage.view = { x: 0, y: 0, scale: 1 };
    closeUsageDetail();
    renderUsageChart();
    toast("Usage chart auto-arranged.");
  }

  el.usageZoomInBtn.addEventListener("click", () => zoomUsageBy(ZOOM_STEP));
  el.usageZoomOutBtn.addEventListener("click", () => zoomUsageBy(1 / ZOOM_STEP));
  if (el.usageAutoArrangeZoomBtn) el.usageAutoArrangeZoomBtn.addEventListener("click", autoArrangeUsage);
  el.usageResetViewBtn.addEventListener("click", resetUsageView);
  if (el.usageAutoArrangeBtn) el.usageAutoArrangeBtn.addEventListener("click", autoArrangeUsage);

  el.usageCanvasWrap.addEventListener("wheel", (event) => {
    if (state.usage.turns.length === 0) return;
    event.preventDefault();
    zoomUsageBy(event.deltaY < 0 ? 1.12 : 1 / 1.12);
  }, { passive: false });

  let usagePanPointerId = null;
  let usagePanStart = null;

  el.usageSvg.addEventListener("pointerdown", (event) => {
    if (event.target.closest(".usage-bar")) return; // let bar clicks through, not a pan start
    if (state.usage.turns.length === 0) return;
    usagePanPointerId = event.pointerId;
    usagePanStart = { clientX: event.clientX, clientY: event.clientY, viewX: state.usage.view.x, viewY: state.usage.view.y };
    el.usageSvg.setPointerCapture(event.pointerId);
    el.usageSvg.classList.add("panning");
  });
  el.usageSvg.addEventListener("pointermove", (event) => {
    if (usagePanPointerId !== event.pointerId || !usagePanStart) return;
    state.usage.view = {
      ...state.usage.view,
      x: usagePanStart.viewX + (event.clientX - usagePanStart.clientX),
      y: usagePanStart.viewY + (event.clientY - usagePanStart.clientY),
    };
    state.usage.autoFit = false;
    applyUsageTransform();
  });
  function endUsagePan(event) {
    if (usagePanPointerId !== event.pointerId) return;
    usagePanPointerId = null;
    usagePanStart = null;
    el.usageSvg.classList.remove("panning");
  }
  el.usageSvg.addEventListener("pointerup", endUsagePan);
  el.usageSvg.addEventListener("pointercancel", endUsagePan);

  function appendUsageDetailRow(label, valueText) {
    const row = document.createElement("div");
    row.className = "node-detail-entry";
    const meta = document.createElement("div");
    meta.className = "node-detail-entry-meta";
    const labelSpan = document.createElement("span");
    labelSpan.textContent = label;
    meta.appendChild(labelSpan);
    row.appendChild(meta);
    const text = document.createElement("div");
    text.className = "node-detail-entry-text";
    text.textContent = valueText;
    row.appendChild(text);
    el.usageDetailList.appendChild(row);
  }

  // Fills in the detail panel's content for one turn -- separated from
  // showUsageDetail below (which also flips selection state and
  // re-renders the chart) so a pricing/rate change can refresh an
  // ALREADY-OPEN panel's "Estimated cost" line without touching
  // selection or risking a render loop through renderUsageChart.
  function renderUsageDetailContent(turn) {
    el.usageDetailTitle.textContent = `Turn ${turn.turnIndex}`;
    el.usageDetailPath.textContent = formatTime(turn.timestamp);

    el.usageDetailContext.innerHTML = "";
    const modelLine = document.createElement("div");
    modelLine.textContent = `Model: ${turn.reportedModel || "(not reported)"}`;
    el.usageDetailContext.appendChild(modelLine);
    const levelLine = document.createElement("div");
    levelLine.textContent = `Burn level: ${usageLevel(turn.totalTokens)}`;
    el.usageDetailContext.appendChild(levelLine);

    el.usageDetailList.innerHTML = "";
    appendUsageDetailRow("Prompt tokens", formatTokens(turn.promptTokens));
    appendUsageDetailRow("Completion tokens", formatTokens(turn.completionTokens));
    appendUsageDetailRow("Total tokens", formatTokens(turn.totalTokens));
    appendUsageDetailRow("Estimated cost", formatCost(estimateTurnCost(turn)));
    if (turn.query) {
      appendUsageDetailRow("Query", turn.query);
    }
  }

  function showUsageDetail(turnIndex) {
    const turn = state.usage.turns.find((t) => t.turnIndex === turnIndex);
    if (!turn) return;

    state.usage.selectedTurnIndex = turnIndex;
    renderUsageChart(); // picks up the .usage-bar-selected outline
    renderUsageDetailContent(turn);
    el.usageDetail.classList.add("open");
  }

  // Re-renders the OPEN detail panel's cost figure after a pricing/rate
  // change -- without this, switching models or editing a custom rate
  // while a turn's detail panel is open would leave it showing a stale
  // cost computed under the previous rate.
  function refreshOpenUsageDetail() {
    if (state.usage.selectedTurnIndex === null) return;
    const turn = state.usage.turns.find((t) => t.turnIndex === state.usage.selectedTurnIndex);
    if (turn) renderUsageDetailContent(turn);
  }

  function closeUsageDetail() {
    el.usageDetail.classList.remove("open");
    if (state.usage.selectedTurnIndex !== null) {
      state.usage.selectedTurnIndex = null;
      renderUsageChart();
    }
  }

  el.usageDetailCloseBtn.addEventListener("click", closeUsageDetail);

  function resetUsage() {
    state.usage.turns = [];
    state.usage.selectedTurnIndex = null;
    state.usage.view = { x: 0, y: 0, scale: 1 };
    state.usage.autoFit = true;
    closeUsageDetail();
    renderUsageChart();
  }

  el.usageResetBtn.addEventListener("click", () => {
    resetUsage();
    toast("Token usage history cleared.");
  });

  // ---------------------------------------------------------------
  // Chat transcript rendering
  // ---------------------------------------------------------------
  function scrollToBottom() {
    el.chatScroll.scrollTop = el.chatScroll.scrollHeight;
  }

  // Copilot/Teams-style floating "jump to latest message" button -- shown
  // once the user has scrolled up away from the bottom of the transcript,
  // so they can skip straight back down without manually scrolling.
  const JUMP_TO_LATEST_THRESHOLD_PX = 80;

  function isNearChatBottom() {
    const { scrollTop, scrollHeight, clientHeight } = el.chatScroll;
    return scrollHeight - scrollTop - clientHeight <= JUMP_TO_LATEST_THRESHOLD_PX;
  }

  function updateJumpToLatestVisibility() {
    el.jumpToLatestBtn.hidden = isNearChatBottom();
  }

  // Auto-follow helper, MS Teams "New messages" style: callers capture
  // `isNearChatBottom()` BEFORE mutating the DOM (growing scrollHeight),
  // then pass that snapshot in here AFTER the mutation. Only scrolls if
  // the user was already following the bottom -- someone who has
  // scrolled up to read earlier history does not get yanked back down
  // by the next streamed delta; they just see the floating button light
  // up instead. Without this, every setProgress/setText/finalize call
  // during an active turn force-scrolled unconditionally, so scrolling
  // away mid-stream was immediately overridden by the next delta --
  // which made the button effectively impossible to trigger.
  function finishScrollUpdate(wasNearBottom) {
    if (wasNearBottom) {
      scrollToBottom();
    }
    updateJumpToLatestVisibility();
  }

  el.chatScroll.addEventListener("scroll", updateJumpToLatestVisibility);
  el.jumpToLatestBtn.addEventListener("click", () => {
    scrollToBottom();
    updateJumpToLatestVisibility();
  });

  // Text size of the chat, in percent. Remembered in this browser.
  const TEXT_SIZES = [80, 90, 100, 110, 125, 150, 175, 200];

  function applyTextSize(size) {
    const index = TEXT_SIZES.includes(size) ? TEXT_SIZES.indexOf(size) : TEXT_SIZES.indexOf(100);
    state.textSize = TEXT_SIZES[index];
    el.chatContainer.style.setProperty("--chat-zoom", String(state.textSize / 100));
    el.textSizeValue.textContent = `${state.textSize}%`;
    el.textResetBtn.disabled = state.textSize === 100;
    el.textSmallerBtn.disabled = index === 0;
    el.textLargerBtn.disabled = index === TEXT_SIZES.length - 1;
  }

  function changeTextSize(size) {
    // Keep the message being read where it is.
    const top = el.chatScroll.getBoundingClientRect().top;
    const wasNearBottom = isNearChatBottom();
    const row = [...el.chatContainer.children].find((node) => node.getBoundingClientRect().bottom > top);
    const before = row && row.getBoundingClientRect();
    applyTextSize(size);
    saveState({ textSize: state.textSize });
    if (row && !wasNearBottom) {
      const after = row.getBoundingClientRect();
      const readTo = before.height ? (top - before.top) / before.height : 0;
      el.chatScroll.scrollTop += after.top + readTo * after.height - top;
    }
    finishScrollUpdate(wasNearBottom);
  }

  el.textSmallerBtn.addEventListener("click", () => changeTextSize(TEXT_SIZES[TEXT_SIZES.indexOf(state.textSize) - 1]));
  el.textLargerBtn.addEventListener("click", () => changeTextSize(TEXT_SIZES[TEXT_SIZES.indexOf(state.textSize) + 1]));
  el.textResetBtn.addEventListener("click", () => changeTextSize(100));
  applyTextSize(state.textSize);

  function formatTime(date) {
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  // For "Save chat" -- records the FINAL text of a turn (never a partial
  // streaming delta) so the exported transcript reads the same whether a
  // turn streamed live or came back in one shot via the non-streaming
  // fallback. Also keeps this session's entry in the sidebar history list
  // up to date, so a chat is accurately listed even before "+ New chat"
  // is ever clicked.
  function recordTranscript(role, text, attachments = []) {
    state.transcript.push(copyTranscriptEntry({ role, text, attachments }, new Date()));
    syncCurrentSessionToHistory();
  }

  // Attaches a small floating "Copy" button to every fenced code block
  // rendered inside `bubble` -- the per-message Copy button (below) copies
  // the WHOLE reply, so pulling just one snippet out of a long answer
  // meant manually selecting it. Safe to call repeatedly on the same
  // bubble (e.g. once per streamed delta) since it skips <pre> elements
  // that already have one.
  function addCodeBlockCopyButtons(bubble) {
    bubble.querySelectorAll("pre").forEach((pre) => {
      if (pre.querySelector(".code-block-copy-btn")) return;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "code-block-copy-btn";
      btn.textContent = "Copy";
      btn.title = "Copy code block";
      btn.setAttribute("aria-label", "Copy code block");
      btn.addEventListener("click", () => {
        const code = pre.querySelector("code");
        copyText((code || pre).textContent);
      });
      pre.appendChild(btn);
    });
  }

  // ---------------------------------------------------------------
  // Inline Chat Visuals: Lightbox Modal, PNG Export, & Live Session
  // Artifact Hydration (cloudarch, Visio, MMP/PERT, Process Swimlanes,
  // Design Flows, FinOps/ITSM/EA executive gauges, heatmaps, radars)
  // ---------------------------------------------------------------

  function buildGraphDiagramSvg(rawVertices, rawEdges, { useCloudIcons = false, markerId = "inlineCloudarchArrow" } = {}) {
    const vertices = useCloudIcons ? rawVertices : rawVertices.map((v) => ({
      id: v.id, value: v.label || "", style: v.style || {}, width: v.width, height: v.height, absX: v.x, absY: v.y,
    }));
    const edges = useCloudIcons ? rawEdges : rawEdges.map((e) => ({
      source: e.source, target: e.target, style: {}, points: [], value: "",
    }));
    const byId = new Map(vertices.map((v) => [v.id, v]));
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    vertices.forEach((v) => {
      minX = Math.min(minX, v.absX);
      minY = Math.min(minY, v.absY);
      maxX = Math.max(maxX, v.absX + v.width);
      maxY = Math.max(maxY, v.absY + v.height);
    });
    if (!Number.isFinite(minX)) return null;
    const pad = 16;
    const contentWidth = Math.max(1, maxX - minX) + pad * 2;
    const contentHeight = Math.max(1, maxY - minY) + pad * 2;

    const svgEl = document.createElementNS(SVG_NS, "svg");
    svgEl.setAttribute("xmlns", SVG_NS);
    svgEl.setAttribute("viewBox", `0 0 ${contentWidth} ${contentHeight}`);
    svgEl.setAttribute("role", "img");
    const svgTitle = document.createElementNS(SVG_NS, "title");
    svgTitle.textContent = useCloudIcons ? "Cloud Architecture Diagram" : "Diagram Preview";
    svgEl.appendChild(svgTitle);

    const defs = document.createElementNS(SVG_NS, "defs");
    defs.innerHTML = `<marker id="${markerId}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 Z" class="cloudarch-arrow"></path></marker>`;
    svgEl.appendChild(defs);

    const rootG = document.createElementNS(SVG_NS, "g");
    rootG.setAttribute("transform", `translate(${pad}, ${pad})`);

    const vertexGroup = document.createElementNS(SVG_NS, "g");
    vertices.forEach((v) => {
      const style = v.style || {};
      const g = document.createElementNS(SVG_NS, "g");
      g.setAttribute("class", "cloudarch-node");
      g.setAttribute("transform", `translate(${v.absX - minX}, ${v.absY - minY})`);

      if (useCloudIcons && style.shape && !v.value) {
        appendCloudArchGlyph(g, classifyShapeToken(style), Math.min(v.width, v.height), style.fillColor || "#5f6368");
        vertexGroup.appendChild(g);
        return;
      }

      const isImagePlaceholder = style.image != null;
      const rect = document.createElementNS(SVG_NS, "rect");
      rect.setAttribute("width", String(v.width));
      rect.setAttribute("height", String(v.height));
      const arcSize = style.arcSize ? Number(style.arcSize) : 4;
      rect.setAttribute("rx", style.rounded === "1" ? String(Math.min(v.width, v.height) * arcSize / 100) : "0");
      rect.setAttribute("fill", isImagePlaceholder ? "var(--accent-soft, #eef0ff)" : (style.fillColor || "var(--bg-elevated, #ffffff)"));
      rect.setAttribute("stroke", isImagePlaceholder ? "var(--accent, #4f5eff)" : (style.strokeColor || "var(--border, #9aa0a6)"));
      rect.setAttribute("stroke-width", style.strokeWidth || "1.5");
      if (style.dashed === "1") rect.setAttribute("stroke-dasharray", "4,3");
      g.appendChild(rect);

      const isSwimlane = !!style.swimlane;
      const headerHeight = isSwimlane ? Number(style.startSize || 20) : v.height;
      if (isSwimlane && v.height > headerHeight) {
        const divider = document.createElementNS(SVG_NS, "line");
        divider.setAttribute("x1", "0");
        divider.setAttribute("x2", String(v.width));
        divider.setAttribute("y1", String(headerHeight));
        divider.setAttribute("y2", String(headerHeight));
        divider.setAttribute("stroke", style.strokeColor || "#9aa0a6");
        g.appendChild(divider);
      }

      if (v.value && v.width > 4 && headerHeight > 4) {
        const spacingTop = Math.min(headerHeight - 4, Number(style.spacingTop || 0));
        const spacingLeft = Math.min(v.width - 4, Number(style.spacingLeft || 0));
        const fo = document.createElementNS(SVG_NS, "foreignObject");
        fo.setAttribute("x", String(2 + spacingLeft));
        fo.setAttribute("y", String(2 + spacingTop));
        fo.setAttribute("width", String(Math.max(0, v.width - 4 - spacingLeft)));
        fo.setAttribute("height", String(Math.max(0, headerHeight - 4 - spacingTop)));
        const label = document.createElement("div");
        label.className = "cloudarch-cell-label";
        label.style.textAlign = style.align === "left" ? "left" : style.align === "right" ? "right" : "center";
        label.style.justifyContent = style.verticalAlign === "top" ? "flex-start" : "center";
        label.style.color = style.fontColor || "var(--text, #202124)";
        label.style.fontSize = `${style.fontSize || 11}px`;
        if (useCloudIcons) setSanitizedDiagramLabel(label, v.value);
        else label.textContent = v.value;
        fo.appendChild(label);
        g.appendChild(fo);
      }
      vertexGroup.appendChild(g);
    });
    rootG.appendChild(vertexGroup);

    const edgeGroup = document.createElementNS(SVG_NS, "g");
    edges.forEach((edge) => {
      const src = byId.get(edge.source);
      const tgt = byId.get(edge.target);
      if (!src || !tgt) return;
      const exit = mxEdgeAnchor(src, edge.style || {}, "exitX", "exitY");
      const entry = mxEdgeAnchor(tgt, edge.style || {}, "entryX", "entryY");
      const pathPts = [exit, ...(edge.points || []), entry];
      const polyline = document.createElementNS(SVG_NS, "polyline");
      polyline.setAttribute("points", pathPts.map((p) => `${p.x - minX},${p.y - minY}`).join(" "));
      polyline.setAttribute("class", "cloudarch-edge");
      polyline.setAttribute("stroke", (edge.style && edge.style.strokeColor) || "#5f6368");
      if (edge.style && edge.style.dashed === "1") polyline.setAttribute("stroke-dasharray", "5,4");
      polyline.setAttribute("marker-end", `url(#${markerId})`);
      edgeGroup.appendChild(polyline);

      const labelText = htmlToText(edge.value);
      if (labelText) {
        const mid = pathPts[Math.floor(pathPts.length / 2)];
        const lbl = document.createElementNS(SVG_NS, "text");
        lbl.setAttribute("x", String(mid.x - minX));
        lbl.setAttribute("y", String(mid.y - minY - 4));
        lbl.setAttribute("text-anchor", "middle");
        lbl.setAttribute("class", "cloudarch-edge-label");
        lbl.textContent = labelText;
        edgeGroup.appendChild(lbl);
      }
    });
    rootG.appendChild(edgeGroup);
    svgEl.appendChild(rootG);
    return svgEl;
  }

  function buildGanttChartSvg(tasks) {
    const rows = (tasks || []).filter((t) => t && t.name);
    if (!rows.length) return null;
    const dated = rows.filter((t) => t.start && t.finish);
    let minTime = Infinity, maxTime = -Infinity;
    dated.forEach((t) => {
      const s = new Date(t.start).getTime();
      const f = new Date(t.finish).getTime();
      if (!Number.isNaN(s)) minTime = Math.min(minTime, s);
      if (!Number.isNaN(f)) maxTime = Math.max(maxTime, f);
    });
    if (!Number.isFinite(minTime) || !Number.isFinite(maxTime) || maxTime <= minTime) {
      minTime = Number.isFinite(minTime) ? minTime : Date.now();
      maxTime = minTime + 24 * 60 * 60 * 1000;
    }
    const contentWidth = GANTT_LABEL_WIDTH + GANTT_CHART_WIDTH + 16;
    const contentHeight = GANTT_TOP_PADDING + Math.max(1, rows.length) * GANTT_ROW_HEIGHT + 12;
    const svgEl = document.createElementNS(SVG_NS, "svg");
    svgEl.setAttribute("xmlns", SVG_NS);
    svgEl.setAttribute("viewBox", `0 0 ${contentWidth} ${contentHeight}`);
    svgEl.setAttribute("role", "img");
    const ganttTitle = document.createElementNS(SVG_NS, "title");
    ganttTitle.textContent = "Project Plan Gantt Chart";
    svgEl.appendChild(ganttTitle);
    const timeToX = (ms) => GANTT_LABEL_WIDTH + ((ms - minTime) / (maxTime - minTime)) * GANTT_CHART_WIDTH;

    for (let i = 0; i <= GANTT_TICK_COUNT; i += 1) {
      const t = minTime + (i / GANTT_TICK_COUNT) * (maxTime - minTime);
      const x = timeToX(t);
      const tick = document.createElementNS(SVG_NS, "line");
      tick.setAttribute("x1", String(x));
      tick.setAttribute("x2", String(x));
      tick.setAttribute("y1", String(GANTT_TOP_PADDING - 8));
      tick.setAttribute("y2", String(contentHeight - 8));
      tick.setAttribute("class", "gantt-gridline");
      svgEl.appendChild(tick);

      const tickLabel = document.createElementNS(SVG_NS, "text");
      tickLabel.setAttribute("x", String(x));
      tickLabel.setAttribute("y", String(GANTT_TOP_PADDING - 14));
      tickLabel.setAttribute("text-anchor", "middle");
      tickLabel.setAttribute("class", "gantt-axis-label");
      tickLabel.textContent = new Date(t).toLocaleDateString();
      svgEl.appendChild(tickLabel);
    }

    rows.forEach((task, index) => {
      const y = GANTT_TOP_PADDING + index * GANTT_ROW_HEIGHT;
      const indent = Math.max((task.outline_level || 1) - 1, 0) * GANTT_INDENT;
      const nameEl = document.createElementNS(SVG_NS, "text");
      nameEl.setAttribute("x", String(8 + indent));
      nameEl.setAttribute("y", String(y + GANTT_ROW_HEIGHT / 2 + 4));
      nameEl.setAttribute("class", task.is_summary ? "gantt-row-label gantt-row-label-summary" : "gantt-row-label");
      nameEl.textContent = task.name;
      svgEl.appendChild(nameEl);

      if (!task.start || !task.finish) return;
      const s = new Date(task.start).getTime();
      const f = new Date(task.finish).getTime();
      if (Number.isNaN(s) || Number.isNaN(f)) return;
      const x1 = timeToX(s);
      const x2 = Math.max(x1 + 3, timeToX(f));
      const bar = document.createElementNS(SVG_NS, "rect");
      bar.setAttribute("x", String(x1));
      bar.setAttribute("y", String(y + (task.is_summary ? 5 : 7)));
      bar.setAttribute("width", String(x2 - x1));
      bar.setAttribute("height", String(task.is_summary ? GANTT_ROW_HEIGHT - 10 : GANTT_ROW_HEIGHT - 14));
      bar.setAttribute("rx", "3");
      bar.setAttribute("class", task.is_summary ? "gantt-bar gantt-bar-summary" : "gantt-bar");
      svgEl.appendChild(bar);
    });
    return svgEl;
  }

  // The score of a saved rating, which is a number or a level name such as "Walk". The scores match the server's.
  // `framework` settles "Managed", which is 3 in C2M2 and 4 in ITSM.
  function maturityLabelToNum(val, framework = "") {
    if (typeof val === "number" && Number.isFinite(val)) return val;
    const s = String(val || "").trim().toLowerCase();
    const milMatch = s.match(/\bmil\s*([0-3])\b/);
    if (milMatch) return Number(milMatch[1]);
    const tierMatch = s.match(/\btier\s*([1-4])\b/);
    if (tierMatch) return Number(tierMatch[1]);
    // A number counts only as the rating itself ("3.2", "3.2 / 5", "Level 3"), not as part of a text such as "Q2 2026".
    const numMatch = s.match(/^(?:level|score)?\s*:?\s*(\d+(?:\.\d+)?)\s*(?:$|\/|\(|-|–|—|:|out of\b)/);
    if (numMatch && Number(numMatch[1]) <= 5) return Number(numMatch[1]);
    const wordScores = {
      finops: { crawl: 1.5, walk: 3.0, run: 4.5 },
      itsm: { initial: 1.0, "ad-hoc": 1.0, developing: 2.0, defined: 3.0, managed: 4.0, optimizing: 4.8, optimising: 4.8, optimized: 4.8, optimised: 4.8 },
      c2m2: { "not performed": 0, initiated: 1, performed: 2, managed: 3 },
      nist_csf: { partial: 1, "risk informed": 2, "risk-informed": 2, repeatable: 3, adaptive: 4 },
    };
    const own = wordScores[framework === "itsm_maturity" ? "itsm" : framework];
    const words = own || Object.assign({}, wordScores.c2m2, wordScores.nist_csf, wordScores.finops, wordScores.itsm);
    let found = null;
    for (const [word, score] of Object.entries(words)) {
      const match = s.match(new RegExp(`(?:^|[^\\w-])${word}(?![\\w-])`));
      if (!match || /\b(?:not|no|never)\s*$/.test(s.slice(0, match.index + (match[0].length - word.length)))) continue;
      if (!found || match.index < found.index) found = { index: match.index, score };
    }
    return found ? found.score : null;
  }

  // One 0-4 lens or dimension score, saved nested ({current_lenses: {process: 2}}) or flat (process_current).
  function readLensScore(row, nestedKey, side, key) {
    const nested = row && row[nestedKey] ? row[nestedKey][key] : undefined;
    const raw = nested !== null && nested !== undefined && nested !== "" ? nested : (row ? row[`${key}_${side}`] : undefined);
    return raw !== null && raw !== undefined && raw !== "" ? Number(raw) : NaN;
  }

  // The average of each lens or dimension over all rows, or null when this side holds no score.
  function averageLensScores(rows, nestedKey, side, keys) {
    if (!rows.some((row) => keys.some((key) => Number.isFinite(readLensScore(row, nestedKey, side, key))))) return null;
    return keys.map((key) => {
      const found = rows.map((row) => readLensScore(row, nestedKey, side, key)).filter((value) => Number.isFinite(value));
      return found.length ? Math.round((found.reduce((a, b) => a + b, 0) / found.length) * 100) / 100 : 0;
    });
  }

  // A practice's or capability's "current" or "target" score. An ITSM practice
  // may be scored through its five 0-4 dimensions instead of a stored score; the
  // 1.0-4.8 scale matches the server's derive_maturity_from_5_dimensions.
  function assessedItemScore(item, side, artifact = "") {
    if (!item || typeof item !== "object" || item.assessed === false) return null;
    const stored = maturityLabelToNum(item[`${side}_score`] ?? item[`${side}_maturity`], artifact);
    if (stored !== null) return stored;
    const dimensions = item[`${side}_dimensions`];
    if (!dimensions || typeof dimensions !== "object") return null;
    const values = ["governance", "process", "people", "automation", "metrics"]
      .map((key) => dimensions[key])
      .filter((value) => typeof value === "number" && Number.isFinite(value))
      .map((value) => Math.min(4, Math.max(0, value)));
    if (values.length === 0) return null;
    const ratio = values.reduce((sum, value) => sum + value, 0) / (4 * values.length);
    const [minScore, maxScore] = artifact === "c2m2"
      ? [0, 3]
      : artifact === "nist_csf"
        ? [1, 4]
        : [1, 4.8];
    return Math.round((minScore + ratio * (maxScore - minScore)) * 100) / 100;
  }

  function buildChartSpecsFromJsonArtifact(artifactName, data, view = "default") {
    if (!data || typeof data !== "object") return [];
    const specs = [];
    const normView = String(view || "default").toLowerCase();

    if (artifactName === "process") {
      const steps = Array.isArray(data.process_steps) ? data.process_steps.filter((s) => s && s.step_name) : [];
      if (steps.length) {
        const swimSteps = steps.map((s, idx) => ({
          id: `s${idx + 1}`,
          lane: String(s.responsible_party || s.process_owner || "Process Owner").trim(),
          label: String(s.step_name),
          duration: s.estimated_duration ? String(s.estimated_duration) : "",
          kind: idx === 0 ? "start" : (idx === steps.length - 1 ? "end" : "task"),
        }));
        const nameToId = new Map(steps.map((s, idx) => [String(s.step_name).toLowerCase(), `s${idx + 1}`]));
        const edges = [];
        steps.forEach((s, idx) => {
          const toId = `s${idx + 1}`;
          const deps = Array.isArray(s.dependencies) ? s.dependencies : [];
          let added = false;
          deps.forEach((dep) => {
            const matchId = nameToId.get(String(dep || "").trim().toLowerCase());
            if (matchId && matchId !== toId) {
              edges.push({ from: matchId, to: toId });
              added = true;
            }
          });
          if (!added && idx > 0) edges.push({ from: `s${idx}`, to: toId });
        });
        specs.push({
          type: "swimlane",
          title: `${data.process_name || "Process"} — Swimlane Workflow`,
          steps: swimSteps,
          edges,
        });
      }
      return specs;
    }

    const hasRealContent = (obj) => {
      if (!obj || typeof obj !== "object") return false;
      return Object.values(obj).some((v) => {
        if (typeof v === "string") return v.trim().length > 0;
        if (typeof v === "number") return Number.isFinite(v);
        if (Array.isArray(v)) return v.some((item) => (typeof item === "string" ? item.trim().length > 0 : hasRealContent(item)));
        if (v && typeof v === "object") return hasRealContent(v);
        return false;
      });
    };

    if (artifactName === "itsm") {
      const roles = ["End User", "Service Desk (L1)", "Resolver Group (L2/L3)", "Change / Governance"];
      const steps = [];
      const rawSteps = Array.isArray(data.process_steps)
        ? data.process_steps.filter((s) => s && typeof s === "object" && String(s.name || s.step_name || s.title || "").trim())
        : [];
      if (rawSteps.length) {
        rawSteps.slice(0, 18).forEach((s, idx) => {
          steps.push({
            id: String(s.id || s.step_id || `s${idx + 1}`),
            lane: String(s.role || s.owner || s.responsible || roles[1]),
            label: String(s.name || s.step_name || s.title),
            kind: idx === 0 ? "start" : (idx === rawSteps.length - 1 ? "end" : "task"),
            duration: s.duration || s.sla || "",
          });
        });
      } else {
        if (hasRealContent(data.incident_management)) steps.push({ id: "inc", lane: roles[1], label: "Incident Triage & Response", kind: "start" });
        if (hasRealContent(data.request_fulfillment)) steps.push({ id: "req", lane: roles[0], label: "Service Request Submission", kind: "task" });
        if (hasRealContent(data.problem_management)) steps.push({ id: "prb", lane: roles[2], label: "Problem RCA & Known Error", kind: "task" });
        if (hasRealContent(data.change_management)) steps.push({ id: "chg", lane: roles[3], label: "Change Assessment & Approval", kind: "decision" });
        if (hasRealContent(data.configuration_management)) steps.push({ id: "cmdb", lane: roles[2], label: "CMDB / CI Update", kind: "task" });
        if (hasRealContent(data.service_level_management)) steps.push({ id: "slm", lane: roles[3], label: "SLA Review & Closure", kind: "end" });
      }
      if (steps.length) {
        specs.push({
          type: "swimlane",
          title: `${(data.document_metadata && data.document_metadata.title) || "ITSM"} — Operational Flow`,
          lanes: rawSteps.length ? undefined : roles,
          steps,
          edges: steps.slice(0, -1).map((s, idx) => ({ from: s.id, to: steps[idx + 1].id })),
        });
      }
      return specs;
    }

    if (artifactName === "design") {
      const hld = data.high_level_design || {};
      const sysCtx = data.system_context || {};
      const nodes = [];
      const edges = [];
      const actors = (Array.isArray(sysCtx.actors) ? sysCtx.actors : []).filter((a) => {
        if (typeof a === "string") return a.trim().length > 0;
        return a && typeof a === "object" && String(a.name || a.actor || "").trim().length > 0;
      });
      actors.slice(0, 6).forEach((a, i) => {
        const lbl = typeof a === "string" ? a.trim() : String(a.name || a.actor).trim();
        nodes.push({ id: `act${i}`, label: lbl, zone: "Users & Channels", category: "user" });
      });
      const comps = (Array.isArray(hld.components) ? hld.components : []).filter((c) => {
        if (typeof c === "string") return c.trim().length > 0;
        return c && typeof c === "object" && String(c.name || c.component_name || "").trim().length > 0;
      });
      comps.slice(0, 12).forEach((c, i) => {
        const lbl = typeof c === "string" ? c.trim() : String(c.name || c.component_name).trim();
        const sub = typeof c === "object" ? String(c.type || c.technology || "").trim() : "";
        nodes.push({ id: `cmp${i}`, label: lbl, sublabel: sub, zone: "Core System Components", category: "compute" });
      });
      const exts = (Array.isArray(sysCtx.external_systems) ? sysCtx.external_systems : []).filter((e) => {
        if (typeof e === "string") return e.trim().length > 0;
        return e && typeof e === "object" && String(e.name || e.system || "").trim().length > 0;
      });
      exts.slice(0, 6).forEach((e, i) => {
        const lbl = typeof e === "string" ? e.trim() : String(e.name || e.system).trim();
        nodes.push({ id: `ext${i}`, label: lbl, zone: "External Systems & Data", category: "database" });
      });
      if (actors.length && comps.length) {
        actors.slice(0, 4).forEach((_, i) => edges.push({ from: `act${i}`, to: "cmp0" }));
      }
      comps.slice(0, 11).forEach((_, i) => {
        if (i + 1 < comps.length) edges.push({ from: `cmp${i}`, to: `cmp${i + 1}` });
      });
      if (comps.length && exts.length) {
        exts.slice(0, 4).forEach((_, i) => edges.push({ from: `cmp${Math.min(comps.length - 1, i)}`, to: `ext${i}` }));
      }
      if (nodes.length) {
        specs.push({
          type: "architecture",
          title: `${(data.document_metadata && (data.document_metadata.system_name || data.document_metadata.title)) || "System Design"} — Component Architecture`,
          direction: "LR",
          zones: ["Users & Channels", "Core System Components", "External Systems & Data"],
          nodes,
          edges,
        });
      }
      return specs;
    }

    if (artifactName === "finops") {
      const es = data.executive_summary || {};
      const org = (data.document_metadata && data.document_metadata.organization_name) || "FinOps Assessment";
      const wantAll = normView === "default" || normView === "dashboard" || normView === "all";
      const curScore = maturityLabelToNum(es.maturity_score ?? es.overall_maturity, "finops");
      if ((wantAll || normView === "gauge") && curScore !== null) {
        specs.push({
          type: "gauge",
          title: `${org} — FinOps Maturity`,
          value: curScore,
          min: 1,
          max: 5,
          scale: "finops",
          target: maturityLabelToNum(es.target_maturity_score, "finops") ?? undefined,
          benchmark: maturityLabelToNum(es.industry_benchmark_score, "finops") ?? undefined,
          unit: " / 5",
          label: String(es.overall_maturity || ""),
        });
      }
      const doms = data.domains && typeof data.domains === "object" ? Object.entries(data.domains) : [];
      const domData = doms.map(([k, v]) => ({
        label: k.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
        value: v && typeof v === "object" ? maturityLabelToNum(v.maturity_score ?? v.maturity, "finops") : null,
      })).filter((d) => d.value !== null);
      const capabilities = (Array.isArray(data.capabilities) ? data.capabilities : [])
        .filter((c) => assessedItemScore(c, "current", "finops") !== null);
      if (!domData.length) {
        // Only capabilities are rated: each framework domain shows their average.
        const byDomain = new Map();
        for (const c of capabilities) {
          const name = String(c.domain || "Other");
          byDomain.set(name, [...(byDomain.get(name) || []), assessedItemScore(c, "current", "finops")]);
        }
        for (const [label, found] of byDomain) {
          domData.push({ label, value: Math.round((found.reduce((a, b) => a + b, 0) / found.length) * 100) / 100 });
        }
      }
      if ((wantAll || normView === "domains" || normView === "bar") && domData.length) {
        specs.push({
          type: "bar",
          title: "FinOps Domain Maturity (1.0 – 5.0)",
          horizontal: true,
          min: 0,
          max: 5,
          benchmark: maturityLabelToNum(es.industry_benchmark_score, "finops") ?? undefined,
          data: domData,
        });
      }
      if ((wantAll || normView === "heatmap") && capabilities.length) {
        const targets = capabilities.map((c) => assessedItemScore(c, "target", "finops"));
        const hasAnyTarget = targets.some((target) => target !== null);
        const maxRows = 24; // the renderer rejects larger heatmaps
        const shown = capabilities.slice(0, maxRows).map((c, idx) => [assessedItemScore(c, "current", "finops"), ...(hasAnyTarget ? [targets[idx]] : [])]);
        specs.push({
          type: "heatmap",
          title: "FinOps Capability Maturity Heatmap"
            + (capabilities.length > maxRows ? ` (first ${maxRows} of ${capabilities.length})` : ""),
          colorScale: "rag",
          thresholds: { low: 2.3, high: 3.8 },
          legendLabels: ["Crawl", "Walk", "Run"],
          rows: capabilities.slice(0, maxRows).map((c) => `${c.id || ""} ${c.capability || c.name || "Capability"}`.trim()),
          columns: hasAnyTarget ? ["Current", "Target"] : ["Current"],
          values: shown,
          cellLabels: shown.map((row) => row.map((value) => (value === null ? "—" : value.toFixed(1)))),
        });
      }
      const lenses = Array.isArray(data.lens_assessments) ? data.lens_assessments : [];
      if ((wantAll || normView === "radar") && lenses.length) {
        const keys = ["knowledge", "process", "metrics", "adoption", "automation"];
        const radarSeries = [];
        const current = averageLensScores(lenses, "current_lenses", "current", keys);
        const target = averageLensScores(lenses, "target_lenses", "target", keys);
        if (current) radarSeries.push({ name: "Current", color: "#2563eb", values: current });
        if (target) radarSeries.push({ name: "Target", color: "#16a34a", values: target });
        if (radarSeries.length) {
          specs.push({
            type: "radar",
            title: "FinOps 5-Lens Maturity Profile (0 – 4)",
            axes: ["Knowledge", "Process", "Metrics", "Adoption", "Automation"],
            max: 4,
            series: radarSeries,
          });
        }
      }
      return specs;
    }

    if (artifactName === "itsm_maturity" || artifactName === "smm" || artifactName === "itsm_assessment") {
      const es = data.executive_summary || {};
      const org = (data.document_metadata && data.document_metadata.organization_name) || "ITSM Maturity";
      const wantAll = normView === "default" || normView === "dashboard" || normView === "all";
      const curScore = maturityLabelToNum(es.maturity_score ?? es.overall_maturity, "itsm");
      const confPct = es.overall_confidence_pct ?? (data.assessment_confidence && data.assessment_confidence.overall_confidence_pct);
      const tgtScore = maturityLabelToNum(es.target_maturity_score ?? es.future_maturity_score, "itsm");
      if ((wantAll || normView === "gauge") && curScore !== null) {
        specs.push({
          type: "gauge",
          title: `${org} — ITSM Capability Maturity`,
          value: curScore,
          min: 1,
          max: 5,
          scale: "itsm",
          target: tgtScore ?? undefined,
          benchmark: maturityLabelToNum(es.industry_benchmark_score, "itsm") ?? undefined,
          unit: " / 5",
          label: String(es.overall_maturity || ""),
          subtitle: confPct != null && confPct !== "" ? `Assessment Confidence: ${confPct}%` : "",
        });
      }
      const practices = Array.isArray(data.practice_assessments) ? data.practice_assessments : [];
      if ((wantAll || normView === "heatmap") && practices.length) {
        const hasAnyTarget = practices.some((p) => assessedItemScore(p, "target") !== null);
        const rows = [];
        const values = [];
        const cellLabels = [];
        const scored = practices.filter((p) => assessedItemScore(p, "current") !== null);
        const maxRows = 24; // the renderer rejects larger heatmaps
        scored.slice(0, maxRows).forEach((p) => {
          const cur = assessedItemScore(p, "current");
          const tgt = assessedItemScore(p, "target");
          if (cur !== null) {
            rows.push(String(p.practice || p.name || "Practice"));
            if (hasAnyTarget && tgt !== null) {
              values.push([cur, tgt]);
              cellLabels.push([`${cur.toFixed(1)}`, `${tgt.toFixed(1)}`]);
            } else if (!hasAnyTarget) {
              values.push([cur]);
              cellLabels.push([`${cur.toFixed(1)}`]);
            } else {
              values.push([cur, null]);
              cellLabels.push([`${cur.toFixed(1)}`, "—"]);
            }
          }
        });
        if (rows.length) {
          specs.push({
            type: "heatmap",
            title: "ITSM Practice Maturity RAG Heatmap"
              + (scored.length > maxRows ? ` (first ${maxRows} of ${scored.length})` : ""),
            colorScale: "rag",
            rows,
            columns: hasAnyTarget ? ["Current", "Target"] : ["Current"],
            values,
            cellLabels,
          });
        }
      }
      const dims = Array.isArray(data.dimension_assessments) ? data.dimension_assessments : [];
      if ((wantAll || normView === "radar") && dims.length) {
        const keys = ["governance", "process", "people", "automation", "metrics"];
        const radarSeries = [];
        const current = averageLensScores(dims, "current_dimensions", "current", keys);
        const target = averageLensScores(dims, "target_dimensions", "target", keys);
        if (current) radarSeries.push({ name: "Current", color: "#2563eb", values: current });
        if (target) radarSeries.push({ name: "Target", color: "#0f766e", values: target });
        if (radarSeries.length) {
          specs.push({
            type: "radar",
            title: "ITSM 5-Dimension Capability Profile (0 – 4)",
            axes: ["Governance", "Process", "People", "Automation", "Metrics"],
            max: 4,
            series: radarSeries,
          });
        }
      }
      return specs;
    }

    if (artifactName === "c2m2" || artifactName === "c2m2_maturity" || artifactName === "c2m2_assessment" || artifactName === "nist_csf" || artifactName === "nist_csf_2" || artifactName === "nist_csf_2_0" || artifactName === "csf" || artifactName === "nist_csf_assessment") {
      const isC2M2 = artifactName === "c2m2" || artifactName === "c2m2_maturity" || artifactName === "c2m2_assessment";
      const es = data.executive_summary || {};
      const org = (data.document_metadata && data.document_metadata.organization_name) || (isC2M2 ? "C2M2 Assessment" : "NIST CSF 2.0");
      const wantAll = normView === "default" || normView === "dashboard" || normView === "all";
      const curScore = maturityLabelToNum(es.maturity_score ?? es.overall_maturity, isC2M2 ? "c2m2" : "nist_csf");
      const confPct = es.overall_confidence_pct ?? (data.assessment_confidence && data.assessment_confidence.overall_confidence_pct);
      const tgtScore = maturityLabelToNum(es.target_maturity_score ?? es.future_maturity_score, isC2M2 ? "c2m2" : "nist_csf");
      if ((wantAll || normView === "gauge") && curScore !== null) {
        specs.push({
          type: "gauge",
          title: `${org} — ${isC2M2 ? "C2M2 Maturity (MIL0–MIL3)" : "NIST CSF 2.0 Maturity (Tier 1–4)"}`,
          value: curScore,
          min: isC2M2 ? 0 : 1,
          max: isC2M2 ? 3 : 4,
          scale: isC2M2 ? "c2m2" : "nist_csf",
          target: tgtScore ?? undefined,
          benchmark: maturityLabelToNum(es.industry_benchmark_score, isC2M2 ? "c2m2" : "nist_csf") ?? undefined,
          unit: isC2M2 ? " / 3" : " / 4",
          label: String(es.overall_maturity || ""),
          subtitle: confPct != null && confPct !== "" ? `Assessment Confidence: ${confPct}%` : "",
        });
      }
      const practices = Array.isArray(data[isC2M2 ? "practice_assessments" : "category_assessments"])
        ? data[isC2M2 ? "practice_assessments" : "category_assessments"]
        : (Array.isArray(data.practice_assessments) ? data.practice_assessments : []);
      if ((wantAll || normView === "heatmap") && practices.length) {
        const cyberArtifact = isC2M2 ? "c2m2" : "nist_csf";
        const hasAnyTarget = practices.some((p) => assessedItemScore(p, "target", cyberArtifact) !== null);
        const rows = [];
        const values = [];
        const cellLabels = [];
        const scored = practices.filter((p) => assessedItemScore(p, "current", cyberArtifact) !== null);
        scored.forEach((p) => {
          const cur = assessedItemScore(p, "current", cyberArtifact);
          const tgt = assessedItemScore(p, "target", cyberArtifact);
          if (cur !== null) {
            const labelText = p.practice || p.category || p.name || "Item";
            rows.push(String(p.id ? `${p.id} ${labelText}`.trim() : labelText));
            if (hasAnyTarget && tgt !== null) {
              values.push([cur, tgt]);
              cellLabels.push([`${cur.toFixed(1)}`, `${tgt.toFixed(1)}`]);
            } else if (!hasAnyTarget) {
              values.push([cur]);
              cellLabels.push([`${cur.toFixed(1)}`]);
            } else {
              values.push([cur, null]);
              cellLabels.push([`${cur.toFixed(1)}`, "—"]);
            }
          }
        });
        const maxRows = 24; // the renderer rejects larger heatmaps, so a longer list becomes several
        const parts = Math.ceil(rows.length / maxRows);
        for (let i = 0; i < parts; i += 1) {
          const from = i * maxRows;
          const name = isC2M2 ? "C2M2 Objective Heatmap" : "NIST CSF 2.0 Category Heatmap";
          specs.push({
            type: "heatmap",
            title: parts > 1 ? `${name} (${i + 1} of ${parts})` : name,
            colorScale: "rag",
            thresholds: isC2M2 ? { low: 1.2, high: 2.0 } : { low: 2.0, high: 2.8 },
            legendLabels: isC2M2 ? ["MIL0–MIL1 Gap", "MIL1–MIL2", "MIL2+ Target"] : ["Tier 1–2 Gap", "Tier 2", "Tier 3+ Target"],
            rows: rows.slice(from, from + maxRows),
            columns: hasAnyTarget ? ["Current", "Target"] : ["Current"],
            values: values.slice(from, from + maxRows),
            cellLabels: cellLabels.slice(from, from + maxRows),
          });
        }
      }
      const dims = Array.isArray(data.dimension_assessments) ? data.dimension_assessments : [];
      if ((wantAll || normView === "radar") && dims.length) {
        const keys = ["governance", "process", "people", "automation", "metrics"];
        const radarSeries = [];
        const current = averageLensScores(dims, "current_dimensions", "current", keys);
        const target = averageLensScores(dims, "target_dimensions", "target", keys);
        if (current) radarSeries.push({ name: "Current", color: "#2563eb", values: current });
        if (target) radarSeries.push({ name: "Target", color: "#0f766e", values: target });
        if (radarSeries.length) {
          specs.push({
            type: "radar",
            title: `${isC2M2 ? "C2M2" : "NIST CSF 2.0"} 5-Dimension Capability Profile (0 – 4)`,
            axes: ["Governance", "Process", "People", "Automation", "Metrics"],
            max: 4,
            series: radarSeries,
          });
        }
      }
      return specs;
    }

    if (artifactName === "enterprise_architecture" || artifactName === "ea" || artifactName === "togaf") {
      const caps = (data.business_architecture && Array.isArray(data.business_architecture.capabilities))
        ? data.business_architecture.capabilities : [];
      const capData = caps
        .filter((c) => c && typeof c === "object" && String(c.name || c.capability || "").trim().length > 0)
        .slice(0, 14)
        .map((c) => ({
          label: String(c.name || c.capability).trim(),
          value: maturityLabelToNum(c.maturity ?? c.current_maturity),
        }))
        .filter((c) => c.value !== null);
      if (capData.length) {
        specs.push({
          type: "bar",
          title: "Enterprise Architecture Capability Maturity",
          horizontal: true,
          min: 0,
          max: 5,
          data: capData,
        });
      }
      return specs;
    }

    return specs;
  }

  const ALLOWED_INLINE_ARTIFACT_KEYS = new Set([
    ...Object.keys(DIAGRAM_META),
    "process",
    "design",
    "itsm",
    "finops",
    "finops_assessment",
    "itsm_maturity",
    "smm",
    "itsm_assessment",
    "c2m2",
    "c2m2_maturity",
    "c2m2_assessment",
    "cyber_c2m2",
    "nist_csf",
    "nist_csf_2",
    "nist_csf_2_0",
    "nist_csf_maturity",
    "csf",
    "csf_2",
    "nist_csf_assessment",
    "enterprise_architecture",
    "ea",
    "togaf",
  ]);

  let hydrateReqSeq = 0;

  async function hydrateInlineArtifactEmbed(figure) {
    const artifactName = String(figure.dataset.artifact || "").trim();
    const view = figure.dataset.view || "default";
    const bodyEl = figure.querySelector(".markdown-chart-body");
    if (!artifactName || !bodyEl) return;
    if (!ALLOWED_INLINE_ARTIFACT_KEYS.has(artifactName)) {
      bodyEl.innerHTML = `<div class="markdown-chart-status">Unsupported artifact name: <code>${escapeHtml(artifactName)}</code>.</div>`;
      return;
    }
    const baseUrl = currentBaseUrl();
    if (!baseUrl) {
      bodyEl.innerHTML = `<div class="markdown-chart-status">Connect to a backend first, then click <strong>Refresh</strong> to load <code>${escapeHtml(artifactName)}</code>.</div>`;
      return;
    }
    const reqToken = String(++hydrateReqSeq);
    figure.dataset.hydrateReqToken = reqToken;
    const isStale = () => !figure.isConnected || figure.dataset.hydrateReqToken !== reqToken;
    if (figure.dataset.blobUrl) {
      try { URL.revokeObjectURL(figure.dataset.blobUrl); } catch { /* ignore */ }
      inlineArtifactBlobUrls.delete(figure.dataset.blobUrl);
      delete figure.dataset.blobUrl;
    }
    const outerExportBtn = figure.querySelector(':scope > .markdown-chart-header [data-visual-action="export"]');
    if (outerExportBtn) outerExportBtn.style.display = "";
    bodyEl.innerHTML = `<div class="markdown-chart-status">Loading <code>${escapeHtml(artifactName)}</code> from session…</div>`;

    try {
      const encodedArtifact = encodeURIComponent(artifactName);
      const meta = DIAGRAM_META[artifactName];
      if (meta && meta.kind === "png") {
        const res = await fetch(withSessionIdParam(`${baseUrl}/artifacts/${encodedArtifact}/download`), {
          method: "GET",
          headers: { ...authHeaders() },
        });
        if (!res.ok) {
          const errBody = await res.json().catch(() => ({}));
          throw new Error(errBody.error || `Not generated yet (${res.status}).`);
        }
        const blob = await res.blob();
        if (isStale()) return;
        const url = URL.createObjectURL(blob);
        inlineArtifactBlobUrls.add(url);
        figure.dataset.blobUrl = url;
        bodyEl.replaceChildren();
        const img = document.createElement("img");
        img.className = "markdown-chart-img";
        img.src = url;
        img.alt = figure.dataset.chartTitle || meta.label;
        bodyEl.appendChild(img);
        return;
      }

      if (String(view || "").trim().toLowerCase() === "confidence" && ASSESSMENT_CONFIDENCE_ARTIFACTS.has(artifactName.toLowerCase())) {
        const confRes = await fetch(withSessionIdParam(`${baseUrl}/artifacts/${encodedArtifact}/confidence`), {
          method: "GET",
          headers: { ...authHeaders() },
        });
        const confPayload = await confRes.json().catch(() => ({}));
        if (isStale()) return;
        if (confRes.ok && confPayload && confPayload.confidence) {
          bodyEl.replaceChildren(buildConfidenceReportElement(confPayload.confidence));
          if (outerExportBtn) outerExportBtn.style.display = "none";
          return;
        }
        if (confRes.status === 404 || confRes.status === 400) {
          throw new Error(confPayload.error || `Not generated yet (${confRes.status}).`);
        }
        // Fallback for older backends without /confidence route
        const rawRes = await fetch(withSessionIdParam(`${baseUrl}/artifacts/${encodedArtifact}`), {
          method: "GET",
          headers: { ...authHeaders() },
        });
        const rawPayload = await rawRes.json().catch(() => ({}));
        if (isStale()) return;
        if (!rawRes.ok) {
          throw new Error(rawPayload.error || `Not generated yet (${rawRes.status}).`);
        }
        bodyEl.replaceChildren(buildConfidenceReportElement(buildClientConfidenceFallback(rawPayload.data, artifactName)));
        if (outerExportBtn) outerExportBtn.style.display = "none";
        return;
      }

      const res = await fetch(withSessionIdParam(`${baseUrl}/artifacts/${encodedArtifact}`), {
        method: "GET",
        headers: { ...authHeaders() },
      });
      const payload = await res.json().catch(() => ({}));
      if (isStale()) return;
      if (!res.ok) {
        throw new Error(payload.error || `Not generated yet (${res.status}).`);
      }

      if (meta && meta.kind === "xml") {
        const { vertices, edges } = parseDrawioXml(payload.data);
        const svgEl = buildGraphDiagramSvg(vertices, edges, { useCloudIcons: true, markerId: `iv-arrow-${++inlineVisualSeq}` });
        if (!svgEl) throw new Error("Diagram contains no shapes.");
        bodyEl.replaceChildren(svgEl);
        return;
      }

      if (meta && meta.kind === "graph") {
        const svgEl = buildGraphDiagramSvg(payload.data.vertices || [], payload.data.edges || [], { useCloudIcons: false, markerId: `iv-arrow-${++inlineVisualSeq}` });
        if (!svgEl) throw new Error("Visio diagram contains no shapes.");
        bodyEl.replaceChildren(svgEl);
        return;
      }

      if (meta && meta.kind === "gantt") {
        const svgEl = buildGanttChartSvg(payload.data.tasks || []);
        if (!svgEl) throw new Error("Project plan contains no tasks.");
        bodyEl.replaceChildren(svgEl);
        return;
      }

      // Structured JSON artifacts (process, design, itsm, finops, itsm_maturity, ea)
      const specs = buildChartSpecsFromJsonArtifact(artifactName, payload.data, view);
      if (!specs.length) {
        throw new Error(String(view || "").trim().toLowerCase() === "radar"
          ? "No dimension scores are saved yet, so there is no radar to show."
          : `No visualizable metrics or steps found in ${artifactName}.`);
      }
      if (specs.length === 1) {
        const tmp = document.createElement("div");
        tmp.innerHTML = renderChartBlock(JSON.stringify(specs[0]));
        const innerSvg = tmp.querySelector("svg");
        if (innerSvg) {
          bodyEl.replaceChildren(innerSvg);
          return;
        }
      }
      const grid = document.createElement("div");
      grid.className = "markdown-visual-grid";
      specs.forEach((spec) => {
        const holder = document.createElement("div");
        holder.innerHTML = renderChartBlock(JSON.stringify(spec));
        const card = holder.firstElementChild;
        if (card) grid.appendChild(card);
      });
      bodyEl.replaceChildren(grid);
      // Multi-chart dashboard cards each expose their own Expand/PNG buttons; hide outer single-SVG PNG button.
      if (outerExportBtn) outerExportBtn.style.display = "none";
      enhanceMessageVisuals(grid);
    } catch (err) {
      if (isStale()) return;
      const msg = (err && err.message) || String(err);
      bodyEl.replaceChildren();
      const status = document.createElement("div");
      status.className = "markdown-chart-status";
      status.textContent = `Could not load ${artifactName}: ${msg}`;
      bodyEl.appendChild(status);
    }
  }

  let activeLightboxFigure = null;
  let lightboxCloneSeq = 0;

  function cloneSvgWithUniqueIds(svgEl) {
    const clone = svgEl.cloneNode(true);
    const suffix = `-lb${++lightboxCloneSeq}`;
    const idMap = new Map();
    clone.querySelectorAll("[id]").forEach((node) => {
      const oldId = node.getAttribute("id");
      if (!oldId) return;
      const newId = `${oldId}${suffix}`;
      idMap.set(oldId, newId);
      node.setAttribute("id", newId);
    });
    if (idMap.size) {
      clone.querySelectorAll("*").forEach((node) => {
        Array.from(node.attributes || []).forEach((attr) => {
          if (attr.value && attr.value.includes("url(#")) {
            let nextVal = attr.value;
            idMap.forEach((newId, oldId) => {
              nextVal = nextVal.split(`url(#${oldId})`).join(`url(#${newId})`);
            });
            if (nextVal !== attr.value) node.setAttribute(attr.name, nextVal);
          }
        });
      });
    }
    return clone;
  }

  function openVisualLightbox(figure) {
    if (!el.visualLightboxDialog || !el.visualLightboxBody) return;
    const body = figure.querySelector(".markdown-chart-body");
    if (!body) return;
    activeLightboxFigure = figure;
    el.visualLightboxTitle.textContent = figure.dataset.chartTitle || "Visual Preview";
    el.visualLightboxBody.replaceChildren();
    const gridEl = body.querySelector(".markdown-visual-grid");
    const svgEl = body.querySelector("svg");
    const imgEl = body.querySelector("img");
    if (gridEl) {
      const gridClone = gridEl.cloneNode(true);
      gridClone.querySelectorAll("svg").forEach((s) => {
        s.replaceWith(cloneSvgWithUniqueIds(s));
      });
      gridClone.querySelectorAll("figure.markdown-chart").forEach((f) => {
        delete f.dataset.visualEnhanced;
      });
      el.visualLightboxBody.appendChild(gridClone);
      enhanceMessageVisuals(gridClone);
      if (el.visualLightboxExportBtn) el.visualLightboxExportBtn.style.display = "none";
    } else if (svgEl) {
      el.visualLightboxBody.appendChild(cloneSvgWithUniqueIds(svgEl));
      if (el.visualLightboxExportBtn) el.visualLightboxExportBtn.style.display = "";
    } else if (imgEl) {
      el.visualLightboxBody.appendChild(imgEl.cloneNode(true));
      if (el.visualLightboxExportBtn) el.visualLightboxExportBtn.style.display = "";
    } else {
      el.visualLightboxBody.replaceChildren(body.cloneNode(true));
      if (el.visualLightboxExportBtn) el.visualLightboxExportBtn.style.display = "none";
    }
    if (typeof el.visualLightboxDialog.showModal === "function") {
      el.visualLightboxDialog.showModal();
    }
  }

  async function exportInlineVisualPng(figure) {
    const body = figure.querySelector(".markdown-chart-body");
    if (!body) return;
    const title = (figure.dataset.chartTitle || "chart").replace(/[^a-z0-9_-]+/gi, "_").slice(0, 60) || "chart";
    const imgEl = body.querySelector("img");
    if (imgEl && imgEl.src) {
      try {
        const res = await fetch(imgEl.src);
        const blob = await res.blob();
        await saveFile(blob, `${title}.png`, { description: "PNG image", accept: { "image/png": [".png"] } });
      } catch {
        toast("Could not export PNG.");
      }
      return;
    }
    const svgEl = body.querySelector("svg");
    if (!svgEl) {
      toast("Nothing rendered to export yet.");
      return;
    }
    const vb = (svgEl.getAttribute("viewBox") || "0 0 640 360").trim().split(/\s+/).map(Number);
    const w = vb[2] || 640;
    const h = vb[3] || 360;
    const clone = svgEl.cloneNode(true);
    clone.setAttribute("width", String(w));
    clone.setAttribute("height", String(h));
    const bg = document.createElementNS(SVG_NS, "rect");
    bg.setAttribute("width", String(w));
    bg.setAttribute("height", String(h));
    bg.setAttribute("fill", "#ffffff");
    clone.insertBefore(bg, clone.firstChild);
    const styleEl = document.createElementNS(SVG_NS, "style");
    styleEl.textContent = diagramExportStyle() + `
      :root { --bg: #ffffff; --bg-elevated: #ffffff; --panel: #ffffff; --text: #0f172a; --text-muted: #475569; --border: #cbd5e1; --accent: #4f5eff; --accent-soft: #eef0ff; }
      .chart-axis-label, .chart-legend-text { fill: #334155; font-family: sans-serif; font-size: 11px; }
      .chart-ring-label { fill: #475569; font-family: sans-serif; font-size: 9px; }
      .chart-value { fill: #0f172a; font-family: sans-serif; font-size: 10px; }
      .chart-donut-center { fill: #0f172a; font-family: sans-serif; font-size: 16px; font-weight: 700; }
      .chart-gauge-value { fill: #0f172a; font-family: sans-serif; font-size: 32px; font-weight: 700; }
      .chart-gridline { stroke: #a3aabd; stroke-width: 1; }
      .chart-webline { stroke: #868ea4; stroke-width: 1; }
    `;
    clone.insertBefore(styleEl, clone.firstChild);
    const xml = new XMLSerializer().serializeToString(clone);
    const svgBlob = new Blob([xml], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(svgBlob);
    try {
      const img = new Image();
      await new Promise((resolve, reject) => {
        img.onload = resolve;
        img.onerror = reject;
        img.src = url;
      });
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(w * 2);
      canvas.height = Math.round(h * 2);
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.scale(2, 2);
      ctx.drawImage(img, 0, 0, w, h);
      const pngBlob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
      if (pngBlob) {
        await saveFile(pngBlob, `${title}.png`, { description: "PNG image", accept: { "image/png": [".png"] } });
      }
    } catch {
      toast("Could not render PNG export.");
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  function enhanceMessageVisuals(rootEl) {
    if (!rootEl) return;
    rootEl.querySelectorAll("figure.markdown-chart").forEach((figure) => {
      if (figure.dataset.visualEnhanced === "1") return;
      figure.dataset.visualEnhanced = "1";
      figure.querySelectorAll("[data-visual-action]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const action = btn.dataset.visualAction;
          if (action === "expand") openVisualLightbox(figure);
          else if (action === "export") exportInlineVisualPng(figure);
          else if (action === "refresh") hydrateInlineArtifactEmbed(figure);
          else if (action === "open-tab") {
            const name = btn.dataset.diagramName;
            if (name && DIAGRAM_META[name]) {
              el.diagramSelect.value = name;
              el.diagramSelect.dispatchEvent(new Event("change"));
              switchTab("cloudarch");
            }
          }
        });
      });
      if (figure.classList.contains("markdown-artifact-embed")) {
        hydrateInlineArtifactEmbed(figure);
      }
    });
  }

  if (el.visualLightboxExportBtn) {
    el.visualLightboxExportBtn.addEventListener("click", () => {
      if (activeLightboxFigure) exportInlineVisualPng(activeLightboxFigure);
    });
  }

  if (el.visualLightboxDialog) {
    el.visualLightboxDialog.addEventListener("close", () => {
      activeLightboxFigure = null;
      if (el.visualLightboxBody) el.visualLightboxBody.replaceChildren();
    });
  }

  // Light-dismiss fallback for browsers without native <dialog closedby="any">
  function attachDialogLightDismissFallback(dialogEl) {
    if (!dialogEl) return;
    if (!("closedBy" in HTMLDialogElement.prototype)) {
      const isOutsideDialog = (e, dlg) => {
        if (e.target !== dlg) return false;
        const r = dlg.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      let pressedOutside = false;
      dialogEl.addEventListener("pointerdown", (e) => {
        pressedOutside = isOutsideDialog(e, dialogEl);
      });
      dialogEl.addEventListener("pointerup", (e) => {
        const shouldClose = pressedOutside && isOutsideDialog(e, dialogEl);
        pressedOutside = false;
        if (shouldClose) {
          dialogEl.close("cancel");
        }
      });
      dialogEl.addEventListener("pointercancel", () => {
        pressedOutside = false;
      });
    }
  }

  attachDialogLightDismissFallback(el.visualLightboxDialog);
  attachDialogLightDismissFallback(el.markerNoteDialog);

  // ---------------------------------------------------------------
  // Marker Notes (timeline bookmarks & annotations with date/time)
  // ---------------------------------------------------------------
  const MARKER_KIND_LABELS = {
    milestone: "Milestone",
    decision: "Decision",
    idea: "Key Idea",
    action: "Action Item",
    question: "Question",
  };

  let markerDialogState = null;
  const markerHighlightTimers = new WeakMap();

  function generateMarkerId() {
    return `mk-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
  }

  function formatMarkerDateTime(isoString) {
    const date = isoString ? new Date(isoString) : new Date();
    if (Number.isNaN(date.getTime())) return "";
    try {
      return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
    } catch {
      return date.toLocaleString();
    }
  }

  function formatDateTimeLocalValue(isoString) {
    const d = isoString ? new Date(isoString) : new Date();
    const safe = Number.isNaN(d.getTime()) ? new Date() : d;
    const pad2 = (n) => String(n).padStart(2, "0");
    return `${safe.getFullYear()}-${pad2(safe.getMonth() + 1)}-${pad2(safe.getDate())}T${pad2(safe.getHours())}:${pad2(safe.getMinutes())}`;
  }

  function parseDateTimeLocalValue(value) {
    if (!value) return new Date().toISOString();
    const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(String(value).trim());
    if (match) {
      const [, y, mo, day, h, min, sec] = match;
      const d = new Date(Number(y), Number(mo) - 1, Number(day), Number(h), Number(min), Number(sec || 0));
      if (!Number.isNaN(d.getTime())) return d.toISOString();
    }
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? new Date().toISOString() : d.toISOString();
  }

  function normalizeMarkerRecord(raw) {
    if (!raw || typeof raw !== "object") return null;
    const title = String(raw.title || "").replace(/\s+/g, " ").trim();
    if (!title) return null;
    const kind = Object.prototype.hasOwnProperty.call(MARKER_KIND_LABELS, raw.kind) ? raw.kind : "milestone";
    const parsedDate = raw.createdAt ? new Date(raw.createdAt) : new Date();
    const createdAt = Number.isNaN(parsedDate.getTime()) ? new Date().toISOString() : parsedDate.toISOString();
    const anchorType = raw.anchorType === "message" ? "message" : "timeline";
    const transcriptIndex = anchorType === "message" && Number.isInteger(raw.transcriptIndex) && raw.transcriptIndex >= 0
      ? raw.transcriptIndex
      : null;
    const afterTranscriptIndex = Number.isInteger(raw.afterTranscriptIndex) && raw.afterTranscriptIndex >= 0
      ? raw.afterTranscriptIndex
      : (transcriptIndex !== null ? transcriptIndex + 1 : 0);
    return {
      id: String(raw.id || generateMarkerId()),
      title,
      note: String(raw.note || "").trim(),
      kind,
      createdAt,
      anchorType: transcriptIndex !== null ? "message" : "timeline",
      transcriptIndex,
      afterTranscriptIndex,
    };
  }

  function compareMarkersChronologically(a, b) {
    const posA = typeof a.afterTranscriptIndex === "number" ? a.afterTranscriptIndex : 0;
    const posB = typeof b.afterTranscriptIndex === "number" ? b.afterTranscriptIndex : 0;
    if (posA !== posB) return posA - posB;
    const tA = new Date(a.createdAt || 0).getTime() || 0;
    const tB = new Date(b.createdAt || 0).getTime() || 0;
    if (tA !== tB) return tA - tB;
    return String(a.id || "").localeCompare(String(b.id || ""));
  }

  function sortMarkersChronologically(markers) {
    return [...(markers || [])].sort(compareMarkersChronologically);
  }

  function filterMarkers(markers, query = "", kind = "all") {
    const q = String(query || "").trim().toLowerCase();
    const k = String(kind || "all").toLowerCase();
    return (markers || []).filter((m) => {
      if (k !== "all" && m.kind !== k) return false;
      if (!q) return true;
      const kindLabel = (MARKER_KIND_LABELS[m.kind] || m.kind || "").toLowerCase();
      return (
        String(m.title || "").toLowerCase().includes(q)
        || String(m.note || "").toLowerCase().includes(q)
        || kindLabel.includes(q)
        || formatMarkerDateTime(m.createdAt).toLowerCase().includes(q)
      );
    });
  }

  function escapeMarkdownInline(text) {
    return String(text || "").replace(/([\\*_[\]`~<>])/g, "\\$1");
  }

  function buildMarkerTimeElement(isoString) {
    const timeEl = document.createElement("time");
    timeEl.className = "chat-marker-time";
    timeEl.setAttribute("datetime", isoString);
    timeEl.title = isoString;
    timeEl.textContent = formatMarkerDateTime(isoString);
    return timeEl;
  }

  function buildMarkerKindPill(kind) {
    const pill = document.createElement("span");
    const safeKind = Object.prototype.hasOwnProperty.call(MARKER_KIND_LABELS, kind) ? kind : "milestone";
    pill.className = `marker-kind-pill marker-kind-${safeKind}`;
    pill.textContent = MARKER_KIND_LABELS[safeKind];
    return pill;
  }

  function buildMarkerInlineActions(marker) {
    const actions = document.createElement("div");
    actions.className = "marker-inline-actions";

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "marker-inline-btn";
    editBtn.textContent = "Edit";
    editBtn.title = "Edit marker note";
    editBtn.setAttribute("aria-label", `Edit marker: ${marker.title}`);
    editBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      openMarkerDialog({ mode: "edit", marker });
    });

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "marker-inline-btn danger";
    delBtn.textContent = "Delete";
    delBtn.title = "Delete marker note";
    delBtn.setAttribute("aria-label", `Delete marker: ${marker.title}`);
    delBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      deleteMarker(marker.id);
    });

    actions.appendChild(editBtn);
    actions.appendChild(delBtn);
    return actions;
  }

  function createTimelineMarkerElement(marker) {
    const wrapper = document.createElement("div");
    wrapper.className = "chat-marker-divider";
    wrapper.dataset.markerId = marker.id;
    wrapper.dataset.markerKind = marker.kind;
    wrapper.dataset.afterTranscriptIndex = String(marker.afterTranscriptIndex);
    wrapper.dataset.createdAt = marker.createdAt;
    wrapper.setAttribute("role", "note");
    wrapper.setAttribute("aria-label", `Marker note: ${marker.title}`);

    const icon = document.createElement("span");
    icon.className = "chat-marker-divider-icon";
    icon.setAttribute("aria-hidden", "true");
    icon.innerHTML = '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 3.5h10a1 1 0 0 1 1 1v12.5l-6-3.5-6 3.5V4.5a1 1 0 0 1 1-1z"></path></svg>';
    wrapper.appendChild(icon);

    const content = document.createElement("div");
    content.className = "chat-marker-divider-content";

    const top = document.createElement("div");
    top.className = "chat-marker-divider-top";
    top.appendChild(buildMarkerKindPill(marker.kind));

    const titleEl = document.createElement("span");
    titleEl.className = "chat-marker-title";
    titleEl.textContent = marker.title;
    top.appendChild(titleEl);
    top.appendChild(buildMarkerTimeElement(marker.createdAt));
    top.appendChild(buildMarkerInlineActions(marker));
    content.appendChild(top);

    if (marker.note) {
      const noteEl = document.createElement("p");
      noteEl.className = "chat-marker-note";
      noteEl.textContent = marker.note;
      content.appendChild(noteEl);
    }

    wrapper.appendChild(content);
    return wrapper;
  }

  function createMessageMarkerElement(marker) {
    const card = document.createElement("div");
    card.className = "message-marker-note";
    card.dataset.markerId = marker.id;
    card.dataset.markerKind = marker.kind;
    card.dataset.createdAt = marker.createdAt;
    card.setAttribute("role", "note");
    card.setAttribute("aria-label", `Pinned marker note: ${marker.title}`);

    const header = document.createElement("div");
    header.className = "message-marker-header";
    header.appendChild(buildMarkerKindPill(marker.kind));

    const titleEl = document.createElement("span");
    titleEl.className = "chat-marker-title";
    titleEl.textContent = marker.title;
    header.appendChild(titleEl);
    header.appendChild(buildMarkerTimeElement(marker.createdAt));
    header.appendChild(buildMarkerInlineActions(marker));
    card.appendChild(header);

    if (marker.note) {
      const noteEl = document.createElement("p");
      noteEl.className = "chat-marker-note";
      noteEl.textContent = marker.note;
      card.appendChild(noteEl);
    }

    return card;
  }

  // Inserts a timeline divider into #chatContainer at its exact chronological
  // position (matching replayTranscriptIntoView and buildTranscriptMarkdown),
  // even if a live streaming reply row is currently unindexed at the bottom
  // or a marker's Date & Time was edited.
  function insertTimelineMarkerInOrder(marker, { skipScroll = false, scrollIntoViewOnAdd = false } = {}) {
    el.emptyState.style.display = "none";
    const wasNearBottom = !skipScroll && isNearChatBottom();
    const divider = createTimelineMarkerElement(marker);

    let insertBeforeNode = null;
    const children = Array.from(el.chatContainer.children);
    for (const child of children) {
      if (child === el.emptyState) continue;
      if (child.classList && child.classList.contains("message-row")) {
        // Explicit streaming flag marks an in-flight reply (which will get index >= marker.afterTranscriptIndex).
        // Settled unindexed rows (such as past stream errors) are skipped rather than treated as streaming.
        if (child.dataset && child.dataset.streaming === "true") {
          insertBeforeNode = child;
          break;
        }
        const idxAttr = child.dataset ? child.dataset.transcriptIndex : undefined;
        if (idxAttr === undefined || idxAttr === "") {
          continue;
        }
        const msgIdx = Number(idxAttr);
        if (Number.isInteger(msgIdx) && msgIdx >= marker.afterTranscriptIndex) {
          insertBeforeNode = child;
          break;
        }
      } else if (child.classList && child.classList.contains("chat-marker-divider")) {
        const siblingMeta = {
          id: child.dataset.markerId || "",
          afterTranscriptIndex: Number(child.dataset.afterTranscriptIndex || 0),
          createdAt: child.dataset.createdAt || "",
        };
        if (compareMarkersChronologically(marker, siblingMeta) < 0) {
          insertBeforeNode = child;
          break;
        }
      }
    }

    if (insertBeforeNode) {
      el.chatContainer.insertBefore(divider, insertBeforeNode);
    } else {
      el.chatContainer.appendChild(divider);
    }

    if (!skipScroll) {
      if (scrollIntoViewOnAdd && typeof divider.scrollIntoView === "function") {
        divider.scrollIntoView({ behavior: "smooth", block: "nearest" });
        updateJumpToLatestVisibility();
      } else {
        finishScrollUpdate(wasNearBottom);
      }
    }
    return divider;
  }

  function findMessageRowByTranscriptIndex(idx) {
    if (typeof idx !== "number" || idx < 0) return null;
    return el.chatContainer.querySelector(`.message-row[data-transcript-index="${idx}"]`);
  }

  function insertMessageMarkerInOrder(row, marker) {
    if (!row) return insertTimelineMarkerInOrder(marker, { skipScroll: true });
    let slot = row.querySelector(".message-markers");
    if (!slot) {
      const col = row.querySelector(".message-col") || row;
      slot = document.createElement("div");
      slot.className = "message-markers";
      col.appendChild(slot);
    }
    const card = createMessageMarkerElement(marker);
    let insertBeforeNode = null;
    for (const child of Array.from(slot.children)) {
      const siblingMeta = {
        id: child.dataset.markerId || "",
        afterTranscriptIndex: marker.afterTranscriptIndex,
        createdAt: child.dataset.createdAt || "",
      };
      if (compareMarkersChronologically(marker, siblingMeta) < 0) {
        insertBeforeNode = child;
        break;
      }
    }
    if (insertBeforeNode) {
      slot.insertBefore(card, insertBeforeNode);
    } else {
      slot.appendChild(card);
    }
    return card;
  }

  function findMarkerElementInChat(markerId) {
    if (!markerId) return null;
    const nodes = el.chatContainer.querySelectorAll("[data-marker-id]");
    for (const node of nodes) {
      if (node.dataset.markerId === markerId) return node;
    }
    return null;
  }

  function updateMarkersBadge() {
    const count = state.markers.length;
    if (el.markersCountBadge) {
      el.markersCountBadge.textContent = String(count);
      el.markersCountBadge.hidden = count === 0;
    }
    if (el.markersPanelCount) {
      el.markersPanelCount.textContent = String(count);
    }
  }

  function syncActiveMarkerInDrawer(markerId) {
    if (!el.markersList) return;
    el.markersList.querySelectorAll(".marker-timeline-item").forEach((node) => {
      node.classList.toggle("active", node.dataset.markerId === markerId);
    });
  }

  function renderMarkersTimeline() {
    updateMarkersBadge();
    if (!el.markersList || !el.markersEmpty) return;

    const ordered = sortMarkersChronologically(state.markers);
    const filtered = filterMarkers(ordered, state.markerFilter.query, state.markerFilter.kind);

    el.markersList.replaceChildren();

    if (ordered.length === 0) {
      el.markersEmpty.hidden = false;
      el.markersEmpty.innerHTML =
        "<p><strong>No marker notes yet.</strong></p>"
        + "<p>Drop a timeline marker with <strong>Add Marker</strong> (or <code>Alt+Shift+M</code>), or click <strong>Mark</strong> on any chat message to bookmark key ideas and jump back to them instantly.</p>";
      return;
    }

    if (filtered.length === 0) {
      el.markersEmpty.hidden = false;
      el.markersEmpty.innerHTML = "<p><strong>No matching markers.</strong></p><p>Try clearing the search filter or switching category.</p>";
      return;
    }

    el.markersEmpty.hidden = true;

    filtered.forEach((marker) => {
      const item = document.createElement("div");
      item.className = "marker-timeline-item" + (state.markerFilter.activeId === marker.id ? " active" : "");
      item.dataset.markerId = marker.id;
      item.dataset.markerKind = marker.kind;
      item.setAttribute("role", "listitem");

      // Dedicated <button> for jumping so sibling Edit/Delete buttons are never
      // nested inside another focusable interactive element.
      const jumpBtn = document.createElement("button");
      jumpBtn.type = "button";
      jumpBtn.className = "marker-timeline-jump-btn";
      jumpBtn.title = "Jump to this point in the conversation";
      jumpBtn.setAttribute("aria-label", `Jump to marker: ${marker.title}`);

      const top = document.createElement("div");
      top.className = "marker-timeline-item-top";
      top.appendChild(buildMarkerKindPill(marker.kind));

      const anchorTag = document.createElement("span");
      anchorTag.className = "chat-marker-time";
      anchorTag.textContent = marker.anchorType === "message" ? "Pinned to message" : "Timeline marker";
      top.appendChild(anchorTag);
      jumpBtn.appendChild(top);

      const titleEl = document.createElement("div");
      titleEl.className = "marker-timeline-item-title";
      titleEl.textContent = marker.title;
      jumpBtn.appendChild(titleEl);

      if (marker.note) {
        const noteEl = document.createElement("div");
        noteEl.className = "marker-timeline-item-note";
        noteEl.textContent = marker.note;
        jumpBtn.appendChild(noteEl);
      }

      jumpBtn.addEventListener("click", () => jumpToMarker(marker.id));
      item.appendChild(jumpBtn);

      const meta = document.createElement("div");
      meta.className = "marker-timeline-item-meta";
      meta.appendChild(buildMarkerTimeElement(marker.createdAt));

      const actions = document.createElement("span");
      actions.className = "marker-timeline-item-actions";

      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "marker-inline-btn";
      editBtn.textContent = "Edit";
      editBtn.setAttribute("aria-label", `Edit marker: ${marker.title}`);
      editBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        openMarkerDialog({ mode: "edit", marker });
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "marker-inline-btn danger";
      delBtn.textContent = "Delete";
      delBtn.setAttribute("aria-label", `Delete marker: ${marker.title}`);
      delBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        deleteMarker(marker.id);
      });

      actions.appendChild(editBtn);
      actions.appendChild(delBtn);
      meta.appendChild(actions);
      item.appendChild(meta);

      el.markersList.appendChild(item);
    });
  }

  function pulseMarkerHighlight(targetEl) {
    if (!targetEl) return;
    const prevTimer = markerHighlightTimers.get(targetEl);
    if (prevTimer) window.clearTimeout(prevTimer);
    targetEl.classList.remove("marker-jump-highlight");
    void targetEl.offsetWidth; // trigger reflow so repeated jumps replay pulse
    targetEl.classList.add("marker-jump-highlight");
    const timer = window.setTimeout(() => {
      targetEl.classList.remove("marker-jump-highlight");
      markerHighlightTimers.delete(targetEl);
    }, 1600);
    markerHighlightTimers.set(targetEl, timer);
  }

  function jumpToMarker(markerId) {
    if (state.activeTab !== "chat" && typeof switchTab === "function") {
      switchTab("chat");
    }
    const markerEl = findMarkerElementInChat(markerId);
    if (!markerEl) {
      toast("That marker is no longer in the current chat view.");
      return;
    }

    state.markerFilter.activeId = markerId;
    syncActiveMarkerInDrawer(markerId);

    if (window.matchMedia && window.matchMedia("(max-width: 900px)").matches) {
      toggleMarkersPanel(false, { restoreFocus: false });
    }

    markerEl.scrollIntoView({ behavior: "smooth", block: "center" });
    pulseMarkerHighlight(markerEl);
    const parentRow = markerEl.closest(".message-row");
    if (parentRow && parentRow !== markerEl) {
      pulseMarkerHighlight(parentRow);
    }
    window.setTimeout(updateJumpToLatestVisibility, 300);
  }

  function toggleMarkersPanel(forceOpen, { restoreFocus = true } = {}) {
    if (!el.markersPanel) return;
    const shouldOpen = typeof forceOpen === "boolean" ? forceOpen : el.markersPanel.hidden;
    const hadFocusInside = !shouldOpen && el.markersPanel.contains(document.activeElement);
    el.markersPanel.hidden = !shouldOpen;
    if (el.markersPanelBtn) {
      el.markersPanelBtn.classList.toggle("active", shouldOpen);
      el.markersPanelBtn.setAttribute("aria-expanded", String(shouldOpen));
    }
    if (shouldOpen) {
      renderMarkersTimeline();
      if (el.markersSearchInput && state.markers.length > 0) {
        el.markersSearchInput.focus();
      }
    } else if (restoreFocus && hadFocusInside && el.markersPanelBtn) {
      el.markersPanelBtn.focus();
    }
  }

  function openMarkerDialog({
    mode = "create",
    marker = null,
    anchorType = "timeline",
    transcriptIndex = null,
    afterTranscriptIndex = null,
  } = {}) {
    if (!el.markerNoteDialog) return;
    const isEdit = mode === "edit" && marker;
    const resolvedAnchorType = isEdit ? marker.anchorType : (typeof transcriptIndex === "number" ? "message" : anchorType);
    const resolvedTranscriptIndex = isEdit ? marker.transcriptIndex : (typeof transcriptIndex === "number" ? transcriptIndex : null);
    const resolvedAfterIndex = isEdit
      ? marker.afterTranscriptIndex
      : (typeof afterTranscriptIndex === "number"
        ? afterTranscriptIndex
        : (resolvedTranscriptIndex !== null ? resolvedTranscriptIndex + 1 : state.transcript.length));

    const initialDateTimeLocal = formatDateTimeLocalValue(isEdit ? marker.createdAt : new Date().toISOString());
    markerDialogState = {
      mode: isEdit ? "edit" : "create",
      markerId: isEdit ? marker.id : null,
      anchorType: resolvedAnchorType,
      transcriptIndex: resolvedTranscriptIndex,
      afterTranscriptIndex: resolvedAfterIndex,
      initialDateTimeLocal,
      originalCreatedAt: isEdit ? marker.createdAt : null,
    };

    if (el.markerDialogTitle) {
      el.markerDialogTitle.textContent = isEdit
        ? "Edit Marker Note"
        : (resolvedAnchorType === "message" ? "Bookmark Message with Marker Note" : "Add Timeline Marker Note");
    }
    if (el.markerDialogSaveBtn) {
      el.markerDialogSaveBtn.textContent = isEdit ? "Update Marker" : "Save Marker";
    }
    if (el.markerDialogContext) {
      if (resolvedAnchorType === "message" && resolvedTranscriptIndex !== null && state.transcript[resolvedTranscriptIndex]) {
        const turn = state.transcript[resolvedTranscriptIndex];
        const who = turn.role === "user" ? "You" : "Process Architect";
        el.markerDialogContext.textContent = `Pinned to ${who}: "${truncateText(turn.text, 140)}"`;
        el.markerDialogContext.hidden = false;
      } else {
        el.markerDialogContext.textContent = "";
        el.markerDialogContext.hidden = true;
      }
    }

    el.markerTitleInput.setCustomValidity("");
    el.markerTitleInput.value = isEdit ? marker.title : "";
    el.markerKindSelect.value = isEdit ? marker.kind : "milestone";
    el.markerDateTimeInput.value = initialDateTimeLocal;
    el.markerNoteInput.value = isEdit ? (marker.note || "") : "";

    el.markerNoteDialog.returnValue = "";
    el.markerNoteDialog.showModal();
    el.markerTitleInput.focus();
  }

  function saveMarkerFromDialog() {
    if (!markerDialogState) return;
    const title = (el.markerTitleInput.value || "").replace(/\s+/g, " ").trim();
    if (!title) {
      el.markerTitleInput.setCustomValidity("Please enter a marker title.");
      el.markerTitleInput.reportValidity();
      el.markerTitleInput.focus();
      return;
    }
    el.markerTitleInput.setCustomValidity("");
    const kind = el.markerKindSelect.value || "milestone";
    const dtUnchanged = markerDialogState.mode === "edit"
      && markerDialogState.originalCreatedAt
      && el.markerDateTimeInput.value === markerDialogState.initialDateTimeLocal;
    const createdAt = dtUnchanged
      ? markerDialogState.originalCreatedAt
      : parseDateTimeLocalValue(el.markerDateTimeInput.value);
    const note = (el.markerNoteInput.value || "").trim();
    let savedMarkerId = null;

    if (markerDialogState.mode === "edit" && markerDialogState.markerId) {
      const existing = state.markers.find((m) => m.id === markerDialogState.markerId);
      if (existing) {
        savedMarkerId = existing.id;
        existing.title = title;
        existing.kind = Object.prototype.hasOwnProperty.call(MARKER_KIND_LABELS, kind) ? kind : "milestone";
        existing.createdAt = createdAt;
        existing.note = note;

        const existingNode = findMarkerElementInChat(existing.id);
        if (existingNode) existingNode.remove();
        if (existing.anchorType === "message" && existing.transcriptIndex !== null) {
          const row = findMessageRowByTranscriptIndex(existing.transcriptIndex);
          insertMessageMarkerInOrder(row, existing);
        } else {
          insertTimelineMarkerInOrder(existing, { skipScroll: true });
        }
        const persisted = syncCurrentSessionToHistory();
        renderMarkersTimeline();
        toast(persisted ? "Marker note updated." : "Marker updated, but browser storage is full — it may not survive a reload.");
      }
    } else {
      const marker = normalizeMarkerRecord({
        id: generateMarkerId(),
        title,
        note,
        kind,
        createdAt,
        anchorType: markerDialogState.anchorType,
        transcriptIndex: markerDialogState.transcriptIndex,
        afterTranscriptIndex: markerDialogState.afterTranscriptIndex,
      });
      if (marker) {
        savedMarkerId = marker.id;
        state.markers.push(marker);
        if (marker.anchorType === "message" && marker.transcriptIndex !== null) {
          const row = findMessageRowByTranscriptIndex(marker.transcriptIndex);
          insertMessageMarkerInOrder(row, marker);
        } else {
          insertTimelineMarkerInOrder(marker, { scrollIntoViewOnAdd: true });
        }
        const persisted = syncCurrentSessionToHistory();
        renderMarkersTimeline();
        toast(persisted ? "Marker note saved." : "Marker added, but browser storage is full — it may not survive a reload.");
      }
    }

    el.markerNoteDialog.close("saved");
    if (savedMarkerId) {
      const updatedNode = findMarkerElementInChat(savedMarkerId);
      const focusTarget = updatedNode && updatedNode.querySelector && updatedNode.querySelector(".marker-inline-btn");
      if (focusTarget && typeof focusTarget.focus === "function") focusTarget.focus();
    }
  }

  function deleteMarker(markerId) {
    const idx = state.markers.findIndex((m) => m.id === markerId);
    if (idx === -1) return;
    const target = state.markers[idx];
    if (typeof window.confirm === "function" && !window.confirm(`Delete marker note "${target.title}"?`)) {
      return;
    }
    const focusWasInDrawer = Boolean(el.markersPanel && el.markersPanel.contains(document.activeElement));
    state.markers.splice(idx, 1);
    const node = findMarkerElementInChat(markerId);
    if (node) node.remove();
    if (state.markerFilter.activeId === markerId) {
      state.markerFilter.activeId = null;
    }
    if (state.transcript.length === 0 && state.markers.length === 0) {
      el.emptyState.style.display = "";
    }
    syncCurrentSessionToHistory();
    renderMarkersTimeline();
    if (focusWasInDrawer) {
      const nextBtn = el.markersList && el.markersList.querySelector && el.markersList.querySelector("button");
      if (nextBtn && typeof nextBtn.focus === "function") {
        nextBtn.focus();
      } else if (el.markersSearchInput && typeof el.markersSearchInput.focus === "function") {
        el.markersSearchInput.focus();
      }
    }
    toast("Marker note deleted.");
  }

  function addMessageMarkerButton(meta, row, transcriptIndex) {
    if (typeof transcriptIndex !== "number" || transcriptIndex < 0) return;
    const markBtn = document.createElement("button");
    markBtn.type = "button";
    markBtn.className = "copy-btn marker-btn";
    setMessageActionIcon(markBtn, "mark", "Mark with a note");
    markBtn.addEventListener("click", () => {
      openMarkerDialog({
        mode: "create",
        anchorType: "message",
        transcriptIndex,
        afterTranscriptIndex: transcriptIndex + 1,
      });
    });
    meta.appendChild(markBtn);
  }

  if (el.addMarkerBtn) {
    el.addMarkerBtn.addEventListener("click", () => {
      openMarkerDialog({ mode: "create", anchorType: "timeline", afterTranscriptIndex: state.transcript.length });
    });
  }

  if (el.markersPanelAddBtn) {
    el.markersPanelAddBtn.addEventListener("click", () => {
      openMarkerDialog({ mode: "create", anchorType: "timeline", afterTranscriptIndex: state.transcript.length });
    });
  }

  if (el.markersPanelBtn) {
    el.markersPanelBtn.addEventListener("click", () => toggleMarkersPanel());
  }

  if (el.markersPanelCloseBtn) {
    el.markersPanelCloseBtn.addEventListener("click", () => toggleMarkersPanel(false));
  }

  if (el.markersPanel) {
    el.markersPanel.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        toggleMarkersPanel(false);
      }
    });
  }

  if (el.markersSearchInput) {
    el.markersSearchInput.addEventListener("input", () => {
      state.markerFilter.query = el.markersSearchInput.value || "";
      renderMarkersTimeline();
    });
  }

  if (el.markersKindFilters) {
    el.markersKindFilters.addEventListener("click", (e) => {
      const chip = e.target.closest("[data-marker-filter]");
      if (!chip) return;
      const nextKind = chip.dataset.markerFilter || "all";
      state.markerFilter.kind = nextKind;
      el.markersKindFilters.querySelectorAll("[data-marker-filter]").forEach((btn) => {
        const isActive = btn.dataset.markerFilter === nextKind;
        btn.classList.toggle("active", isActive);
        btn.setAttribute("aria-pressed", String(isActive));
      });
      renderMarkersTimeline();
    });
  }

  if (el.markerNoteForm) {
    el.markerNoteForm.addEventListener("submit", (e) => {
      e.preventDefault();
      saveMarkerFromDialog();
    });
  }

  // IME-safe Enter handling inside the marker note composer dialog
  if (el.markerTitleInput) {
    el.markerTitleInput.addEventListener("input", () => {
      el.markerTitleInput.setCustomValidity("");
    });
    el.markerTitleInput.addEventListener("keydown", (e) => {
      if (e.isComposing || e.keyCode === 229) return;
      if (e.key === "Enter") {
        e.preventDefault();
        if (el.markerNoteForm) el.markerNoteForm.requestSubmit();
      }
    });
  }

  if (el.markerNoteInput) {
    el.markerNoteInput.addEventListener("keydown", (e) => {
      if (e.isComposing || e.keyCode === 229) return;
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        if (el.markerNoteForm) el.markerNoteForm.requestSubmit();
      }
    });
  }

  if (el.markerDialogCloseBtn) {
    el.markerDialogCloseBtn.addEventListener("click", () => {
      if (el.markerNoteDialog && el.markerNoteDialog.open) el.markerNoteDialog.close("cancel");
    });
  }

  if (el.markerDialogCancelBtn) {
    el.markerDialogCancelBtn.addEventListener("click", () => {
      if (el.markerNoteDialog && el.markerNoteDialog.open) el.markerNoteDialog.close("cancel");
    });
  }

  if (el.markerNoteDialog) {
    el.markerNoteDialog.addEventListener("close", () => {
      el.markerNoteDialog.returnValue = "";
      markerDialogState = null;
    });
  }

  function isMarkerShortcutEvent(e) {
    if (!e || e.isComposing || e.keyCode === 229) return false;
    if (!(e.altKey && e.shiftKey && !e.ctrlKey && !e.metaKey)) return false;
    const isKeyM = e.code ? e.code === "KeyM" : (String(e.key || "").toLowerCase() === "m");
    if (!isKeyM) return false;
    if (el.app && el.app.hidden) return false;
    if (state.activeTab !== "chat") return false;
    if (el.markerNoteDialog && el.markerNoteDialog.open) return false;
    if (el.visualLightboxDialog && el.visualLightboxDialog.open) return false;
    if (el.complianceModal && !el.complianceModal.hidden) return false;
    if (e.target && typeof e.target.closest === "function" && e.target.closest("input, textarea, select, [contenteditable='true']")) {
      return false;
    }
    return true;
  }

  // Keyboard shortcut: Alt+Shift+M opens Add Marker Note when on the Chat tab
  document.addEventListener("keydown", (e) => {
    if (!isMarkerShortcutEvent(e)) return;
    e.preventDefault();
    openMarkerDialog({ mode: "create", anchorType: "timeline", afterTranscriptIndex: state.transcript.length });
  });

  function addMessageCopyButton(meta, text, label) {
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "copy-btn";
    if (label) {
      setMessageActionIcon(copyBtn, "copy", label);
    } else {
      setMessageActionIcon(copyBtn, "copy", "Copy");
    }
    copyBtn.addEventListener("click", () => copyText(text));
    meta.appendChild(copyBtn);
  }

  // Copy + Quote + (if supported) Speak buttons for an agent message's meta
  // row -- shared by addMessage and createLiveAgentMessage().finalize() below.
  function addMessageActionButtons(meta, text, bubble = null) {
    addMessageCopyButton(meta, text);

    const quoteBtn = document.createElement("button");
    quoteBtn.type = "button";
    quoteBtn.className = "copy-btn quote-btn";
    setMessageActionIcon(quoteBtn, "quote", "Quote");
    quoteBtn.addEventListener("click", () => {
      const selected = selectedTextWithin(bubble);
      const quoteText = selected || text;
      setPendingQuote(quoteText, { isExcerpt: Boolean(selected) });
    });
    meta.appendChild(quoteBtn);

    if (SPEECH_SUPPORTED) {
      const speakBtn = document.createElement("button");
      speakBtn.type = "button";
      speakBtn.className = "copy-btn speak-btn";
      setSpeakButtonIdle(speakBtn);
      speakBtn.addEventListener("click", () => speakText(text, speakBtn));
      meta.appendChild(speakBtn);
    }
  }

  function addMessageRetryButton(meta, text, { transcriptIndex = null, attachmentNames = [] } = {}) {
    const retryBtn = document.createElement("button");
    retryBtn.type = "button";
    retryBtn.className = "copy-btn retry-btn";
    setMessageActionIcon(retryBtn, "retry", "Retry prompt");
    retryBtn.addEventListener("click", async () => {
      if (retryBtn.disabled) return;
      const baseUrl = currentBaseUrl();
      if (!baseUrl) {
        toast("Set a Base URL and click Connect first.");
        return;
      }
      retryBtn.disabled = true;
      let retryFiles = [];
      try {
        if (transcriptIndex !== null) {
          retryFiles = await getTurnAttachments(state.sessionId, transcriptIndex);
        }
      } finally {
        retryBtn.disabled = false;
      }
      if (attachmentNames.length > 0 && retryFiles.length === 0) {
        toast("Retrying prompt without original attachments (re-attach files if needed).");
      }
      if (state.isSending) {
        enqueueMessage(text, retryFiles);
        toast("Queued prompt to retry.");
      } else {
        sendMessage(text, retryFiles);
      }
    });
    meta.appendChild(retryBtn);
  }

  function addMessage(role, text, { isMarkdown = false, attachmentNames = [], skipRecord = false, transcriptIndex = null, timestamp = null } = {}) {
    // skipRecord: true when replaying a past session's saved transcript
    // (see switchToSession) -- the caller restores state.transcript
    // directly afterward, with original timestamps preserved, instead of
    // re-recording each replayed turn as if it just happened now.
    if (!skipRecord) {
      recordTranscript(role, text, attachmentNames);
    }
    const resolvedIndex = typeof transcriptIndex === "number"
      ? transcriptIndex
      : (!skipRecord ? state.transcript.length - 1 : null);
    el.emptyState.style.display = "none";

    const row = document.createElement("div");
    row.className = `message-row ${role}`;
    if (resolvedIndex !== null) {
      row.dataset.transcriptIndex = String(resolvedIndex);
    }

    const avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.textContent = role === "user" ? "You" : role === "error" ? "!" : "PA";
    row.appendChild(avatar);

    const col = document.createElement("div");
    col.className = "message-col";

    const bubble = document.createElement("div");
    bubble.className = "bubble";
    if (isMarkdown) {
      bubble.innerHTML = renderMarkdownLite(text);
      addCodeBlockCopyButtons(bubble);
      enhanceMessageVisuals(bubble);
    } else {
      bubble.textContent = text;
    }
    if (role === "agent") bubble.classList.add("chat-response-resizable");
    col.appendChild(bubble);

    // Static (non-removable) echo of what was attached to THIS turn --
    // distinct from .composer-attachments, which is the live, still-
    // editable pending list shown before sending.
    if (attachmentNames.length) {
      const list = document.createElement("div");
      list.className = "message-attachments";
      const label = document.createElement("span");
      label.className = "message-attachments-label";
      label.innerHTML = '<svg viewBox="0 0 20 20" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.6" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M16 9.5l-6 6a3.7 3.7 0 0 1-5.2-5.2l6.5-6.5a2.5 2.5 0 0 1 3.5 3.5l-6.4 6.4a1.2 1.2 0 0 1-1.7-1.7l5.7-5.7"></path></svg>';
      label.append(attachmentNames.length === 1 ? "Attached" : `Attached (${attachmentNames.length})`);
      list.appendChild(label);
      attachmentNames.forEach((name) => {
        const chip = document.createElement("span");
        chip.className = "attachment-chip";
        const chipName = document.createElement("span");
        chipName.className = "attachment-chip-name";
        chipName.textContent = name;
        chipName.title = name;
        chip.appendChild(chipName);
        list.appendChild(chip);
      });
      col.appendChild(list);
    }

    const meta = document.createElement("div");
    meta.className = "message-meta";
    const time = document.createElement("span");
    const msgDate = timestamp ? new Date(timestamp) : new Date();
    time.textContent = formatTime(Number.isNaN(msgDate.getTime()) ? new Date() : msgDate);
    meta.appendChild(time);

    if (role === "agent") {
      addMessageActionButtons(meta, text, bubble);
    } else if (role === "user" && typeof text === "string" && text.trim()) {
      addMessageCopyButton(meta, text, "Copy prompt");
      addMessageRetryButton(meta, text, { transcriptIndex: resolvedIndex, attachmentNames });
    }
    if (role === "user" || role === "agent") {
      addMessageMarkerButton(meta, row, resolvedIndex);
    }
    col.appendChild(meta);

    const markersSlot = document.createElement("div");
    markersSlot.className = "message-markers";
    col.appendChild(markersSlot);

    // Sending your own message always jumps you to it (matches Teams/
    // Copilot) -- everything else only auto-follows if you were already
    // at the bottom, so scrolling up to read history doesn't get undone.
    const wasNearBottom = role === "user" || isNearChatBottom();
    row.appendChild(col);
    el.chatContainer.appendChild(row);
    finishScrollUpdate(wasNearBottom);
    if (role === "agent") addReplyDownloads(bubble, text);
    return row;
  }

  function friendlyError(message) {
    return message === "An internal error has occurred."
      ? "Something went wrong on the server. Your message was not lost."
      : message;
  }

  // "Try again" and "Open server logs" under a failed turn. Retrying is
  // always the user's click: a turn can cost money.
  function addErrorActions(row, retry) {
    const wasNearBottom = isNearChatBottom();
    const actions = document.createElement("div");
    actions.className = "error-actions";
    [["Try again", retry], ["Open server logs", () => switchTab("logs")]].forEach(([label, action]) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "reply-action";
      button.textContent = label;
      button.addEventListener("click", action);
      actions.appendChild(button);
    });
    row.querySelector(".bubble").after(actions);
    finishScrollUpdate(wasNearBottom);
  }

  // A turn with no announced job still gets an indicator once it has been
  // quiet this long, so nothing slow -- expected or not, on either backend --
  // ever looks like a crash.
  const SLOW_TURN_MS = 20000;

  function formatDuration(seconds) {
    const whole = Math.max(0, Math.round(seconds));
    return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
  }

  function describeTimeLeft(seconds) {
    if (seconds > 90) return `about ${Math.round(seconds / 60)} minutes left`;
    if (seconds > 45) return "about a minute left";
    if (seconds > 10) return `about ${Math.ceil(seconds / 10) * 10} seconds left`;
    return "almost done";
  }

  // What the bar should show `elapsed` seconds into a job expected to take
  // `estimate` seconds (null when unknown). `fraction` is null for an
  // indeterminate bar: an overrun or unestimated job must not sit at 100%, nor
  // claim a time left that nothing supports.
  function jobProgressState(elapsed, estimate, isRough) {
    const elapsedText = `${formatDuration(elapsed)} elapsed`;
    if (!estimate) return { fraction: null, detail: elapsedText };
    if (elapsed >= estimate) {
      return { fraction: null, detail: `${elapsedText} · taking longer than ${isRough ? "expected" : "usual"}, still working` };
    }
    return {
      fraction: elapsed / estimate,
      detail: `${elapsedText} · ${describeTimeLeft(estimate - elapsed)}${isRough ? " (rough guess)" : ""}`,
    };
  }

  // The long-job notice shown above a streaming reply: what is running, a
  // progress bar and the estimated time left. Driven by "job_started"/
  // "job_finished" events (estimates come from the backend's own history of
  // that job), or by SLOW_TURN_MS alone when the backend announces nothing.
  function createJobProgress(row) {
    const element = document.createElement("div");
    element.className = "job-progress";
    element.hidden = true;

    const text = document.createElement("div");
    text.className = "job-progress-text";
    text.setAttribute("role", "status");
    const track = document.createElement("div");
    track.className = "job-progress-track";
    track.setAttribute("role", "progressbar");
    track.setAttribute("aria-label", "Estimated progress");
    track.setAttribute("aria-valuemin", "0");
    track.setAttribute("aria-valuemax", "100");
    const fill = document.createElement("div");
    fill.className = "job-progress-fill";
    track.appendChild(fill);
    const detail = document.createElement("div");
    detail.className = "job-progress-detail";
    element.append(text, track, detail);

    const turnStarted = Date.now();
    let job = null; // the one shown: {name, text, estimate, isRough, started}
    const running = new Map(); // every announced job still running, by name

    function show(next) {
      job = next;
      text.textContent = next.text;
      render();
      if (element.hidden) {
        const wasNearBottom = isNearChatBottom();
        element.hidden = false;
        finishScrollUpdate(wasNearBottom);
      }
    }

    function render() {
      const { fraction, detail: detailText } = jobProgressState((Date.now() - job.started) / 1000, job.estimate, job.isRough);
      track.classList.toggle("indeterminate", fraction === null);
      if (fraction === null) {
        fill.style.width = "";
        track.removeAttribute("aria-valuenow");
      } else {
        const percent = Math.round(fraction * 100);
        fill.style.width = `${percent}%`;
        track.setAttribute("aria-valuenow", String(percent));
      }
      detail.textContent = detailText;
    }

    const timer = setInterval(() => {
      if (!row.isConnected) {
        clearInterval(timer);
      } else if (job) {
        render();
      } else if (Date.now() - turnStarted >= SLOW_TURN_MS) {
        show({ name: null, text: "Still working on this. It's taking a little while.", estimate: null, isRough: false, started: turnStarted });
      }
    }, 1000);

    return {
      element,
      start(event) {
        const next = {
          name: event.job,
          text: event.text || "This may take a while.",
          estimate: Number(event.estimated_seconds) || null,
          isRough: event.estimate_basis !== "history",
          started: Date.now(),
        };
        running.set(next.name, next);
        show(next);
      },
      finish(name) {
        running.delete(name);
        if (!job || job.name !== name) return;
        const stillRunning = [...running.values()].pop();
        show(stillRunning || { name: null, text: "Finishing up and writing the reply.", estimate: null, isRough: false, started: turnStarted });
      },
      remove() {
        clearInterval(timer);
        element.remove();
      },
    };
  }

  // A message row that starts as a typing indicator and is updated in
  // place as a streamed turn progresses -- see streamChat/sendMessage.
  // Kept deliberately separate from addMessage (which is one-shot: full
  // text, rendered once) since a streaming turn needs to mutate the
  // SAME bubble repeatedly as progress/delta events arrive.
  // `retry(rowToRemove)` runs the same request again; the row is passed only
  // when it holds nothing but the error.
  function createLiveAgentMessage(retry = null) {
    el.emptyState.style.display = "none";

    const row = document.createElement("div");
    row.className = "message-row agent";
    row.dataset.streaming = "true";

    const avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.textContent = "PA";
    row.appendChild(avatar);

    const col = document.createElement("div");
    col.className = "message-col";

    const progressNote = document.createElement("div");
    progressNote.className = "progress-note";
    progressNote.hidden = true;
    col.appendChild(progressNote);

    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.innerHTML = '<div class="typing-indicator"><span></span><span></span><span></span></div>';
    col.appendChild(bubble);

    const wasNearBottomOnOpen = isNearChatBottom();
    row.appendChild(col);
    el.chatContainer.appendChild(row);
    finishScrollUpdate(wasNearBottomOnOpen);

    let metaAdded = false;

    const jobProgress = createJobProgress(row);
    col.insertBefore(jobProgress.element, bubble);

    // Every "progress" SSE event seen during this turn, in order -- kept
    // around (not just the latest one, which is all progressNote itself
    // shows live) so the turn's full thinking/tool-call trace can still be
    // inspected after the fact, collapsed behind the "Thinking" disclosure
    // built in replaceProgressNoteWithThinking below.
    const thinkingSteps = [];

    // Swaps the live progressNote for a collapsed <details> listing every
    // recorded step -- or just drops it if there's nothing to show (e.g.
    // a backend with no progress events at all, or an error before the
    // first one arrived). Built via document.createElement/.textContent,
    // not innerHTML, since origin/text come from the backend's SSE stream
    // and could in principle contain HTML-like text.
    function replaceProgressNoteWithThinking() {
      if (thinkingSteps.length === 0) {
        progressNote.remove();
        return;
      }

      const details = document.createElement("details");
      details.className = "thinking";

      const summary = document.createElement("summary");
      summary.className = "thinking-summary";
      const toggle = document.createElement("span");
      toggle.className = "thinking-toggle";
      summary.appendChild(toggle);
      const label = document.createElement("span");
      label.className = "thinking-label";
      label.textContent = `Thinking (${thinkingSteps.length} step${thinkingSteps.length === 1 ? "" : "s"})`;
      summary.appendChild(label);
      details.appendChild(summary);

      const list = document.createElement("ol");
      list.className = "thinking-steps";
      thinkingSteps.forEach((step) => {
        const item = document.createElement("li");
        item.className = "thinking-step";
        if (step.origin) {
          const originSpan = document.createElement("span");
          originSpan.className = "thinking-step-origin";
          originSpan.textContent = step.origin;
          item.appendChild(originSpan);
        }
        const textSpan = document.createElement("span");
        textSpan.className = "thinking-step-text";
        textSpan.textContent = step.text || "";
        item.appendChild(textSpan);
        list.appendChild(item);
      });
      details.appendChild(list);

      progressNote.replaceWith(details);
    }

    return {
      row,
      startJob: jobProgress.start,
      finishJob: jobProgress.finish,

      setProgress(origin, text) {
        const wasNearBottom = isNearChatBottom();
        thinkingSteps.push({ origin, text });
        progressNote.hidden = false;
        progressNote.textContent = origin ? `${origin} — ${text}` : text;
        finishScrollUpdate(wasNearBottom);
      },

      // Plain text, deliberately NOT markdown-rendered -- a delta is an
      // in-progress fragment (e.g. an unclosed ```code block```), and
      // parsing that as markdown mid-stream renders broken HTML far
      // more often than it renders anything useful. finalize() below
      // applies the real rendering once, to the complete text.
      setText(text) {
        const wasNearBottom = isNearChatBottom();
        progressNote.hidden = true;
        bubble.textContent = text;
        finishScrollUpdate(wasNearBottom);
      },

      finalize(text) {
        const wasNearBottom = isNearChatBottom();
        jobProgress.remove();
        delete row.dataset.streaming;
        recordTranscript("agent", text);
        const resolvedIndex = state.transcript.length - 1;
        row.dataset.transcriptIndex = String(resolvedIndex);
        replaceProgressNoteWithThinking();
        bubble.innerHTML = renderMarkdownLite(text);
        addCodeBlockCopyButtons(bubble);
        enhanceMessageVisuals(bubble);
        bubble.classList.add("chat-response-resizable");
        if (!metaAdded) {
          metaAdded = true;
          const meta = document.createElement("div");
          meta.className = "message-meta";
          const time = document.createElement("span");
          time.textContent = formatTime(new Date());
          meta.appendChild(time);
          addMessageActionButtons(meta, text, bubble);
          addMessageMarkerButton(meta, row, resolvedIndex);
          col.appendChild(meta);
          const markersSlot = document.createElement("div");
          markersSlot.className = "message-markers";
          col.appendChild(markersSlot);
        }
        finishScrollUpdate(wasNearBottom);
        addReplyDownloads(bubble, text);
      },

      showError(message) {
        const wasNearBottom = isNearChatBottom();
        jobProgress.remove();
        delete row.dataset.streaming;
        replaceProgressNoteWithThinking();
        row.classList.add("error");
        const hasText = bubble.textContent && bubble.textContent.trim().length > 0;
        const shown = friendlyError(message);
        bubble.textContent = hasText ? `${bubble.textContent}\n\n⚠ ${shown}` : shown;
        finishScrollUpdate(wasNearBottom);
        if (retry) addErrorActions(row, () => retry(hasText ? null : row));
      },

      // User-initiated stop (see stopCurrentTurn) -- NOT an error, so
      // deliberately not styled like one: whatever partial answer had
      // streamed in by the time the backend's cancellation took effect
      // is kept and rendered normally, just with a small "Stopped" badge
      // instead of the usual timestamp/copy row.
      showStopped(text) {
        const wasNearBottom = isNearChatBottom();
        jobProgress.remove();
        delete row.dataset.streaming;
        recordTranscript("agent", text || "(stopped before generating a response)");
        const resolvedIndex = state.transcript.length - 1;
        row.dataset.transcriptIndex = String(resolvedIndex);
        replaceProgressNoteWithThinking();
        row.classList.add("stopped");
        bubble.classList.add("chat-response-resizable");
        bubble.innerHTML = text ? renderMarkdownLite(text) : "";
        if (text) {
          addCodeBlockCopyButtons(bubble);
          enhanceMessageVisuals(bubble);
        }
        if (!text) {
          const empty = document.createElement("p");
          empty.textContent = "(Stopped before generating a response.)";
          bubble.appendChild(empty);
        }
        if (!metaAdded) {
          metaAdded = true;
          const meta = document.createElement("div");
          meta.className = "message-meta";
          const badge = document.createElement("span");
          badge.className = "stopped-badge";
          badge.textContent = "Stopped";
          meta.appendChild(badge);
          const time = document.createElement("span");
          time.textContent = formatTime(new Date());
          meta.appendChild(time);
          if (text) {
            addMessageActionButtons(meta, text, bubble);
          }
          addMessageMarkerButton(meta, row, resolvedIndex);
          col.appendChild(meta);
          const markersSlot = document.createElement("div");
          markersSlot.className = "message-markers";
          col.appendChild(markersSlot);
        }
        finishScrollUpdate(wasNearBottom);
      },
    };
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
      }
      toast("Copied to clipboard.");
    } catch {
      toast("Could not copy.");
    }
  }

  // ---------------------------------------------------------------
  // Composer attachments -- files picked via the paperclip button, read
  // client-side into base64 and sent alongside the next turn's query.
  // Kept in sync with each backend's own server-side limits (see
  // ATTACHMENT_MAX_FILES/ATTACHMENT_MAX_BYTES in cli.py and agent.py) --
  // these client-side checks are purely for fast feedback; the server
  // re-validates independently regardless (a client is never a trusted
  // boundary). Runtime only, like state.network/state.transcript -- not
  // persisted across a reload (see loadState/saveState).
  // ---------------------------------------------------------------
  const ATTACHMENT_MAX_FILES = 4;
  const ATTACHMENT_MAX_BYTES = 8 * 1024 * 1024;

  state.pendingAttachments = []; // {name, mimeType, size, dataBase64}

  function formatFileSize(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  // Some browsers report an empty `file.type` (or generic
  // "application/octet-stream") for extensions they don't have a built-in
  // mapping for (confirmed in practice for .md, .eml, .msg, .vsdx, and
  // Office files on some OSes) -- fall back to guessing from the extension
  // for all types this composer's own <input accept> list offers, rather
  // than sending the backend a blank/wrong mime_type for an otherwise-valid
  // attachment.
  function guessMimeType(file) {
    if (file.type && file.type !== "application/octet-stream") return file.type;
    const ext = (file.name.split(".").pop() || "").toLowerCase();
    const byExt = {
      md: "text/markdown",
      markdown: "text/markdown",
      txt: "text/plain",
      csv: "text/csv",
      tsv: "text/tab-separated-values",
      pdf: "application/pdf",
      docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      xls: "application/vnd.ms-excel",
      pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
      eml: "message/rfc822",
      msg: "application/vnd.ms-outlook",
      xml: "application/xml",
      json: "application/json",
      vsdx: "application/vnd.ms-visio.drawing",
      vsdm: "application/vnd.ms-visio.drawing.macroEnabled.12",
      png: "image/png",
      jpg: "image/jpeg",
      jpeg: "image/jpeg",
      gif: "image/gif",
      webp: "image/webp",
      bmp: "image/bmp",
      tiff: "image/tiff",
      tif: "image/tiff",
    };
    return byExt[ext] || "application/octet-stream";
  }

  function fileToBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        // reader.result is "data:<mime>;base64,<data>" -- only the part
        // after the comma is the actual payload the backend expects.
        const result = reader.result;
        const commaIndex = result.indexOf(",");
        resolve(commaIndex === -1 ? result : result.slice(commaIndex + 1));
      };
      reader.onerror = () => reject(reader.error || new Error("Failed to read file."));
      reader.readAsDataURL(file);
    });
  }

  function renderAttachmentChips() {
    const container = el.composerAttachments;
    container.innerHTML = "";
    container.hidden = state.pendingAttachments.length === 0;
    state.pendingAttachments.forEach((attachment, index) => {
      const chip = document.createElement("span");
      chip.className = "attachment-chip";

      const name = document.createElement("span");
      name.className = "attachment-chip-name";
      name.textContent = attachment.name;
      name.title = attachment.name;
      chip.appendChild(name);

      const size = document.createElement("span");
      size.className = "attachment-chip-size";
      size.textContent = formatFileSize(attachment.size);
      chip.appendChild(size);

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "attachment-chip-remove";
      removeBtn.setAttribute("aria-label", `Remove ${attachment.name}`);
      removeBtn.textContent = "×";
      removeBtn.addEventListener("click", () => {
        state.pendingAttachments.splice(index, 1);
        renderAttachmentChips();
      });
      chip.appendChild(removeBtn);

      container.appendChild(chip);
    });
  }

  async function addAttachments(fileList) {
    const files = Array.from(fileList || []);
    for (const file of files) {
      if (state.pendingAttachments.length >= ATTACHMENT_MAX_FILES) {
        toast(`You can attach up to ${ATTACHMENT_MAX_FILES} files per message.`);
        break;
      }
      if (file.size > ATTACHMENT_MAX_BYTES) {
        toast(`"${file.name}" is too large (max ${formatFileSize(ATTACHMENT_MAX_BYTES)}).`);
        continue;
      }
      try {
        const dataBase64 = await fileToBase64(file);
        state.pendingAttachments.push({
          name: file.name,
          mimeType: guessMimeType(file),
          size: file.size,
          dataBase64,
        });
      } catch (err) {
        toast(`Couldn't read "${file.name}": ${err.message || err}`);
      }
    }
    renderAttachmentChips();
  }

  function clearAttachments() {
    state.pendingAttachments = [];
    renderAttachmentChips();
  }

  // Shape expected by both backends' POST /chat and /chat/stream "files"
  // field -- see cli.py's / agent.py's own _parse_attachments.
  function attachmentsForRequest() {
    return state.pendingAttachments.map((a) => ({
      name: a.name, mime_type: a.mimeType, data_base64: a.dataBase64,
    }));
  }

  el.attachFileBtn.addEventListener("click", () => el.attachFileInput.click());
  el.attachFileInput.addEventListener("change", async (event) => {
    await addAttachments(event.target.files);
    event.target.value = ""; // allow re-selecting the same file(s) later
  });

  // ---------------------------------------------------------------
  // Sending a turn (with retry/backoff for transient failures)
  // ---------------------------------------------------------------
  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  async function postChat(baseUrl, query, files, sessionId) {
    let lastError = null;
    for (let attempt = 0; attempt <= MAX_RETRIES; attempt += 1) {
      if (attempt > 0) {
        await sleep(RETRY_BASE_DELAY_MS * 2 ** (attempt - 1));
      }
      try {
        const res = await fetch(`${baseUrl}/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json", ...authHeaders() },
          body: JSON.stringify({
            query, ...(sessionId ? { session_id: sessionId } : { new_session: true }),
            files: files && files.length ? files : undefined,
          }),
        });

        if (res.ok) {
          return res.json();
        }

        const body = await res.json().catch(() => ({}));
        const message = body.error || `Request failed (${res.status}).`;

        if (RETRYABLE_STATUS.has(res.status) && attempt < MAX_RETRIES) {
          lastError = new Error(message);
          continue; // backoff and retry
        }
        throw new Error(message);
      } catch (err) {
        if (err instanceof TypeError && attempt < MAX_RETRIES) {
          // Network-level failure (connection refused, DNS, CORS
          // preflight rejection, offline) -- worth a retry in case it
          // was transient; a misconfigured Base URL will just exhaust
          // the retries and surface the same error afterward.
          lastError = err;
          continue;
        }
        throw err;
      }
    }
    throw lastError || new Error("Request failed after retrying.");
  }

  // Async generator over POST /chat/stream's text/event-stream body: one
  // parsed JSON object per `data: {...}\n\n` frame. Deliberately NOT the
  // browser's native EventSource -- EventSource is GET-only and can't
  // send custom headers, so there's no way to attach Authorization/
  // X-API-Key to it when an API key is configured. fetch() + manually
  // reading response.body's ReadableStream works the same way EventSource
  // would from the caller's point of view (just `for await` the events)
  // without that limitation.
  async function* streamChat(baseUrl, query, files, sessionId) {
    const response = await fetch(`${baseUrl}/chat/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify({
        query, ...(sessionId ? { session_id: sessionId } : { new_session: true }),
        files: files && files.length ? files : undefined,
      }),
    });

    if (!response.ok || !response.body) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.error || `Request failed (${response.status}).`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      let separatorIndex;
      while ((separatorIndex = buffer.indexOf("\n\n")) !== -1) {
        const rawEvent = buffer.slice(0, separatorIndex);
        buffer = buffer.slice(separatorIndex + 2);
        const dataLine = rawEvent.split("\n").find((line) => line.startsWith("data:"));
        if (!dataLine) continue;
        try {
          yield JSON.parse(dataLine.slice(5).trim());
        } catch {
          // Malformed frame -- skip it rather than abort the whole turn
          // over one bad chunk.
        }
      }
    }
  }

  // ---------------------------------------------------------------
  // Quoted response input -- standard blockquote context attached to the
  // composer (like Slack/Teams/ChatGPT) so the user can quote an agent
  // reply (or a highlighted excerpt of it) and add follow-up context.
  // ---------------------------------------------------------------
  function selectedTextWithin(container) {
    if (!container || typeof window === "undefined" || typeof window.getSelection !== "function") {
      return "";
    }
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || sel.rangeCount === 0) return "";
    const text = String(sel.toString() || "").trim();
    if (!text) return "";
    try {
      const range = sel.getRangeAt(0);
      if (
        typeof container.contains === "function" &&
        container.contains(range.startContainer) &&
        container.contains(range.endContainer)
      ) {
        return text;
      }
    } catch {
      return "";
    }
    return "";
  }

  function formatQuotedMessage(quoteText, userText) {
    const quotedLines = String(quoteText || "")
      .replace(/\r\n/g, "\n")
      .trim()
      .split("\n")
      .map((line) => (line.trim() === "" ? ">" : `> ${line}`))
      .join("\n");
    const body = String(userText || "").trim();
    if (!quotedLines) return body;
    return body ? `${quotedLines}\n\n${body}` : quotedLines;
  }

  function renderPendingQuote() {
    if (!el.composerQuote) return;
    const q = state.pendingQuote;
    el.composerQuote.hidden = !q;
    if (!q) {
      if (el.composerQuotePreview) {
        el.composerQuotePreview.textContent = "";
        el.composerQuotePreview.title = "";
      }
      return;
    }
    if (el.composerQuoteLabel) {
      el.composerQuoteLabel.textContent = q.isExcerpt ? "Quoting excerpt" : "Quoting response";
    }
    if (el.composerQuotePreview) {
      el.composerQuotePreview.textContent = q.text.replace(/\s+/g, " ").trim();
      el.composerQuotePreview.title = q.text;
    }
  }

  function setPendingQuote(text, { isExcerpt = false } = {}) {
    const cleaned = String(text || "").trim();
    if (!cleaned) return;
    state.pendingQuote = { text: cleaned, isExcerpt: Boolean(isExcerpt) };
    renderPendingQuote();
    if (el.messageInput && typeof el.messageInput.focus === "function") {
      el.messageInput.focus();
    }
  }

  function clearPendingQuote() {
    state.pendingQuote = null;
    renderPendingQuote();
  }

  if (el.composerQuoteRemoveBtn) {
    el.composerQuoteRemoveBtn.addEventListener("click", () => {
      clearPendingQuote();
      if (el.messageInput && typeof el.messageInput.focus === "function") {
        el.messageInput.focus();
      }
    });
  }

  // ---------------------------------------------------------------
  // Follow-up message queue (queue while responding, -> send now,
  // inline edit, delete)
  // ---------------------------------------------------------------
  const COMPOSER_PLACEHOLDER_IDLE = "Message Process Architect…";
  const COMPOSER_PLACEHOLDER_QUEUE = "Queue a follow-up message…";
  const COMPOSER_HINT_IDLE = "Enter to send · Shift+Enter for a new line · ↑/↓ to recall a previous message";
  const COMPOSER_HINT_QUEUE = "Enter to queue while responding · Shift+Enter for a new line · ↑/↓ to recall a previous message";

  const QUEUE_ACTION_ICONS = {
    sendNow:
      '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<line x1="2.5" y1="8" x2="13.5" y2="8"></line>' +
      '<polyline points="9 3.5 13.5 8 9 12.5"></polyline></svg>',
    edit:
      '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M11.4 2.6a1.4 1.4 0 0 1 2 2L5.5 12.5 2.5 13.5l1-3z"></path></svg>',
    remove:
      '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<polyline points="2.5 4.5 13.5 4.5"></polyline>' +
      '<path d="M5.5 4.5V3a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v1.5"></path>' +
      '<path d="M4 4.5l.7 8.2a1.2 1.2 0 0 0 1.2 1.1h4.2a1.2 1.2 0 0 0 1.2-1.1l.7-8.2"></path></svg>',
    save:
      '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<polyline points="3 8.5 6.5 12 13 4.5"></polyline></svg>',
    cancel:
      '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<line x1="4" y1="4" x2="12" y2="12"></line>' +
      '<line x1="12" y1="4" x2="4" y2="12"></line></svg>',
    paperclip:
      '<svg viewBox="0 0 16 16" width="11" height="11" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M10.8 5.2L6 10a1.8 1.8 0 0 0 2.55 2.55l4.6-4.6a3 3 0 0 0-4.25-4.25l-4.6 4.6a4.2 4.2 0 0 0 5.95 5.95"></path></svg>',
  };

  let nextQueuedMessageId = 1;

  function updateComposerSendingState() {
    const busy = Boolean(state.isSending);
    if (el.messageInput) {
      el.messageInput.contentEditable = "true";
      if (el.messageInput.dataset) {
        el.messageInput.dataset.placeholder = busy ? COMPOSER_PLACEHOLDER_QUEUE : COMPOSER_PLACEHOLDER_IDLE;
      }
    }
    if (el.composerHint) {
      el.composerHint.textContent = busy ? COMPOSER_HINT_QUEUE : COMPOSER_HINT_IDLE;
    }
    if (el.sendBtn) {
      el.sendBtn.hidden = false;
      el.sendBtn.disabled = false;
      if (el.sendBtn.classList) el.sendBtn.classList.toggle("is-queue-mode", busy);
      el.sendBtn.title = busy ? "Queue message" : "Send";
      if (typeof el.sendBtn.setAttribute === "function") {
        el.sendBtn.setAttribute("aria-label", busy ? "Queue message" : "Send message");
      }
    }
    if (el.stopBtn) {
      el.stopBtn.hidden = !busy;
      if (busy) el.stopBtn.disabled = false;
    }
  }

  function focusQueueControl(queueId, selector) {
    if (!el.messageQueueList || typeof el.messageQueueList.querySelector !== "function") return;
    const target = el.messageQueueList.querySelector(`[data-queue-id="${queueId}"] ${selector}`);
    if (target && typeof target.focus === "function") {
      target.focus();
      return;
    }
    if (el.messageInput && typeof el.messageInput.focus === "function") {
      el.messageInput.focus();
    }
  }

  function enqueueMessage(text, files = []) {
    const item = {
      id: nextQueuedMessageId++,
      text: String(text || ""),
      files: Array.isArray(files) ? files.slice() : [],
    };
    state.messageQueue.push(item);
    renderMessageQueue();
    return item;
  }

  function removeQueuedMessage(id, { restoreFocus = false } = {}) {
    const index = state.messageQueue.findIndex((item) => item.id === id);
    if (index === -1) return null;
    const [removed] = state.messageQueue.splice(index, 1);
    if (state.editingQueueId === id) {
      state.editingQueueId = null;
      state.editingQueueDraft = null;
    }
    if (state.sendQueuedNowId === id) state.sendQueuedNowId = null;
    renderMessageQueue();
    if (restoreFocus) {
      if (state.messageQueue.length > 0) {
        const nextIdx = Math.min(index, state.messageQueue.length - 1);
        focusQueueControl(state.messageQueue[nextIdx].id, ".queue-delete-btn");
      } else if (el.messageInput && typeof el.messageInput.focus === "function") {
        el.messageInput.focus();
      }
    }
    return removed;
  }

  function updateQueuedMessage(id, nextText, { restoreFocus = true } = {}) {
    const item = state.messageQueue.find((entry) => entry.id === id);
    if (!item) return false;
    const trimmed = String(nextText || "").trim();
    if (!trimmed && item.files.length === 0) {
      removeQueuedMessage(id, { restoreFocus });
      resumeQueueIfHeldByEdit();
      return true;
    }
    item.text = trimmed || "Please review the attached file(s).";
    if (state.editingQueueId === id) {
      state.editingQueueId = null;
      state.editingQueueDraft = null;
    }
    renderMessageQueue();
    if (restoreFocus) focusQueueControl(id, ".queue-edit-btn");
    resumeQueueIfHeldByEdit();
    return true;
  }

  function cancelQueuedMessageEdit(id) {
    state.editingQueueId = null;
    state.editingQueueDraft = null;
    renderMessageQueue();
    focusQueueControl(id, ".queue-edit-btn");
    resumeQueueIfHeldByEdit();
  }

  // Carries on with the queue once an edit closes, if that edit was all that held it back.
  function resumeQueueIfHeldByEdit() {
    if (!state.resumeQueueAfterEdit || state.isSending || state.editingQueueId !== null) return;
    state.resumeQueueAfterEdit = false;
    const next = state.messageQueue.shift();
    if (!next) return;
    renderMessageQueue();
    sendMessage(next.text, next.files);
  }

  function sendQueuedMessageNow(id) {
    const index = state.messageQueue.findIndex((entry) => entry.id === id);
    if (index === -1) return false;
    if (state.editingQueueId === id) {
      const edited = String(state.editingQueueDraft || "").trim();
      if (edited) state.messageQueue[index].text = edited;
      state.editingQueueId = null;
      state.editingQueueDraft = null;
    }
    if (!state.isSending) {
      const [item] = state.messageQueue.splice(index, 1);
      state.sendQueuedNowId = null;
      renderMessageQueue();
      sendMessage(item.text, item.files);
      return true;
    }
    state.sendQueuedNowId = id;
    renderMessageQueue();
    if (state.sessionId) {
      stopCurrentTurn();
    } else {
      toast("Queued to send next once the current reply starts.");
    }
    return true;
  }

  function takeNextQueuedMessage(turnOutcome) {
    state.resumeQueueAfterEdit = turnOutcome === "done" && state.editingQueueId !== null;
    if (state.sendQueuedNowId !== null) {
      const targetId = state.sendQueuedNowId;
      state.sendQueuedNowId = null;
      const idx = state.messageQueue.findIndex((entry) => entry.id === targetId);
      if (idx !== -1) {
        const [item] = state.messageQueue.splice(idx, 1);
        if (state.editingQueueId === targetId) {
          state.editingQueueId = null;
          state.editingQueueDraft = null;
        }
        renderMessageQueue();
        return item;
      }
    }
    if (turnOutcome === "done" && state.messageQueue.length > 0 && state.editingQueueId === null) {
      const next = state.messageQueue.shift();
      renderMessageQueue();
      return next;
    }
    renderMessageQueue();
    return null;
  }

  function clearMessageQueue() {
    state.messageQueue = [];
    state.editingQueueId = null;
    state.editingQueueDraft = null;
    state.sendQueuedNowId = null;
    state.resumeQueueAfterEdit = false;
    renderMessageQueue();
  }

  function renderMessageQueue({ focusEdit = false } = {}) {
    if (!el.messageQueue || !el.messageQueueList) return;
    const items = state.messageQueue;
    // A redraw replaces the edit box, so note the cursor to put it back mid-typing.
    const active = document.activeElement;
    const caret = active && active.dataset && active.dataset.editQueueId === String(state.editingQueueId)
      ? [active.selectionStart, active.selectionEnd]
      : null;
    el.messageQueue.hidden = items.length === 0;
    el.messageQueueList.innerHTML = "";
    if (items.length === 0) return;

    if (el.messageQueueTitle) {
      el.messageQueueTitle.textContent = `Queued (${items.length})`;
    }
    if (el.messageQueueStatus) {
      if (state.isSending && state.sendQueuedNowId !== null) {
        el.messageQueueStatus.hidden = false;
        el.messageQueueStatus.textContent = "Sending selected next…";
        if (el.messageQueueStatus.classList) el.messageQueueStatus.classList.add("is-accent");
      } else if (!state.isSending) {
        el.messageQueueStatus.hidden = false;
        el.messageQueueStatus.textContent =
          state.editingQueueId !== null ? "Editing" : "Paused — click → to send";
        if (el.messageQueueStatus.classList) el.messageQueueStatus.classList.remove("is-accent");
      } else {
        el.messageQueueStatus.hidden = true;
        el.messageQueueStatus.textContent = "";
      }
    }

    items.forEach((item, index) => {
      const li = document.createElement("li");
      li.className = "composer-queue-item";
      li.dataset.queueId = String(item.id);
      const isEditing = state.editingQueueId === item.id;
      const isSendingNext = state.sendQueuedNowId === item.id;
      if (isEditing) li.classList.add("is-editing");
      if (isSendingNext) li.classList.add("is-sending-next");

      const num = index + 1;
      const actions = document.createElement("div");
      actions.className = "composer-queue-actions";

      if (isEditing) {
        const input = document.createElement("textarea");
        input.className = "composer-queue-edit-input";
        input.dataset.editQueueId = String(item.id);
        input.rows = 2;
        input.value = state.editingQueueDraft !== null ? state.editingQueueDraft : item.text;
        input.setAttribute("aria-label", `Edit queued message ${num}`);
        input.addEventListener("input", () => {
          state.editingQueueDraft = input.value;
        });
        input.addEventListener("keydown", (event) => {
          if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            event.stopPropagation();
            updateQueuedMessage(item.id, input.value, { restoreFocus: true });
          } else if (event.key === "Escape") {
            event.preventDefault();
            event.stopPropagation();
            cancelQueuedMessageEdit(item.id);
          }
        });
        li.appendChild(input);

        const saveBtn = document.createElement("button");
        saveBtn.type = "button";
        saveBtn.className = "queue-action-btn queue-save-btn";
        saveBtn.title = "Save edit (Enter)";
        saveBtn.setAttribute("aria-label", `Save queued message ${num}`);
        saveBtn.innerHTML = QUEUE_ACTION_ICONS.save;
        saveBtn.addEventListener("click", () => {
          updateQueuedMessage(item.id, input.value, { restoreFocus: true });
        });
        actions.appendChild(saveBtn);

        const cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "queue-action-btn queue-cancel-btn";
        cancelBtn.title = "Cancel edit (Esc)";
        cancelBtn.setAttribute("aria-label", `Cancel editing queued message ${num}`);
        cancelBtn.innerHTML = QUEUE_ACTION_ICONS.cancel;
        cancelBtn.addEventListener("click", () => cancelQueuedMessageEdit(item.id));
        actions.appendChild(cancelBtn);

        li.appendChild(actions);
        el.messageQueueList.appendChild(li);
        if ((focusEdit || caret) && typeof input.focus === "function") {
          input.focus();
          if (typeof input.setSelectionRange === "function") {
            const len = input.value.length;
            const [from, to] = caret || [len, len];
            input.setSelectionRange(from, to);
          }
        }
        return;
      }

      const body = document.createElement("div");
      body.className = "composer-queue-body";

      const textSpan = document.createElement("span");
      textSpan.className = "composer-queue-text";
      textSpan.textContent = item.text.replace(/\s+/g, " ");
      textSpan.title = item.text;
      body.appendChild(textSpan);

      if (item.files.length > 0) {
        const filesBadge = document.createElement("span");
        filesBadge.className = "composer-queue-files";
        filesBadge.title = item.files.map((f) => f.name).join(", ");
        filesBadge.innerHTML = `${QUEUE_ACTION_ICONS.paperclip}<span>${item.files.length}</span>`;
        body.appendChild(filesBadge);
      }

      li.appendChild(body);

      const sendNowBtn = document.createElement("button");
      sendNowBtn.type = "button";
      sendNowBtn.className = "queue-action-btn queue-send-btn";
      sendNowBtn.disabled = isSendingNext;
      sendNowBtn.title = isSendingNext
        ? "Sending next…"
        : state.isSending
          ? "Send now (stops current reply)"
          : "Send now";
      sendNowBtn.setAttribute("aria-label", `Send queued message ${num} now`);
      sendNowBtn.innerHTML = QUEUE_ACTION_ICONS.sendNow;
      sendNowBtn.addEventListener("click", () => sendQueuedMessageNow(item.id));
      actions.appendChild(sendNowBtn);

      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "queue-action-btn queue-edit-btn";
      editBtn.title = "Edit queued message";
      editBtn.setAttribute("aria-label", `Edit queued message ${num}`);
      editBtn.innerHTML = QUEUE_ACTION_ICONS.edit;
      editBtn.addEventListener("click", () => {
        state.editingQueueId = item.id;
        state.editingQueueDraft = item.text;
        renderMessageQueue({ focusEdit: true });
      });
      actions.appendChild(editBtn);

      const deleteBtn = document.createElement("button");
      deleteBtn.type = "button";
      deleteBtn.className = "queue-action-btn queue-delete-btn";
      deleteBtn.title = "Delete queued message";
      deleteBtn.setAttribute("aria-label", `Delete queued message ${num}`);
      deleteBtn.innerHTML = QUEUE_ACTION_ICONS.remove;
      deleteBtn.addEventListener("click", () => {
        removeQueuedMessage(item.id, { restoreFocus: true });
      });
      actions.appendChild(deleteBtn);

      li.appendChild(actions);
      el.messageQueueList.appendChild(li);
    });
  }

  async function sendMessage(text, files, { isRetry = false } = {}) {
    const baseUrl = currentBaseUrl();
    if (!baseUrl) {
      toast("Set a Base URL and click Connect first.");
      return;
    }
    if (state.isSending) return;

    const requestedSessionId = state.sessionId;
    state.isSending = true;
    el.newChatBtn.disabled = true;
    el.deleteSessionBtn.disabled = true;
    renderSessionHistoryList();
    stopVoiceInputIfActive();
    stopSpeaking();
    // Only the latest failure can be retried.
    el.chatContainer.querySelectorAll(".error-actions").forEach((node) => node.remove());
    if (!isRetry) {
      addMessage("user", text, { isMarkdown: true, attachmentNames: (files || []).map((f) => f.name) });
      if (Array.isArray(files) && files.length > 0 && state.transcript.length > 0) {
        rememberTurnAttachments(state.transcript.length - 1, files, state.sessionId);
      }
    }
    const retry = (failedRow) => {
      if (state.isSending) return;
      if (failedRow) failedRow.remove();
      sendMessage(text, files, { isRetry: true });
    };
    state.turnBaseUrl = baseUrl;
    beginNetworkTurn(text);
    updateComposerSendingState();
    renderMessageQueue();

    const live = createLiveAgentMessage(retry);
    let gotAnyEvent = false;
    let sawDone = false;
    let turnOutcome = "error";

    try {
      for await (const event of streamChat(baseUrl, text, files, requestedSessionId)) {
        gotAnyEvent = true;
        if (event.session_id && requestedSessionId && event.session_id !== requestedSessionId) {
          throw new Error(
            "The backend returned a different chat session. The selected chat was not switched."
          );
        }
        if (event.session_id && !state.sessionId) {
          setSessionId(event.session_id);
          if (state.transcript.length > 0 || state.markers.length > 0) {
            syncCurrentSessionToHistory();
          }
        }

        if (event.status === "progress") {
          live.setProgress(event.origin, event.text || "");
          recordInvocation(event.origin, event.text);
          renderNetwork();
        } else if (event.status === "pipeline") {
          setActivePipeline(event, { working: true });
        } else if (event.status === "job_started") {
          live.startJob(event);
        } else if (event.status === "job_finished") {
          live.finishJob(event.job);
        } else if (event.status === "delta") {
          live.setText(event.text || "");
        } else if (event.status === "done") {
          sawDone = true;
          turnOutcome = "done";
          live.finalize(event.response || "(The assistant didn't return a reply for this turn. Please try again.)");
          recordUsageTurn(event.usage, text);
        } else if (event.status === "stopped") {
          sawDone = true;
          turnOutcome = "stopped";
          live.showStopped(event.response || "");
          recordUsageTurn(event.usage, text);
        } else if (event.status === "error") {
          sawDone = true; // the backend said what went wrong, so closing the stream is no second error
          turnOutcome = "error";
          live.showError(event.error || "The backend returned an error.");
        }
      }
      if (!sawDone) {
        // The stream closed without ever sending "done" -- leaves no
        // indication anything went wrong otherwise (no exception is
        // thrown just because the body ended), so the live bubble would
        // otherwise be stuck showing a half-finished answer forever.
        live.showError("The connection ended unexpectedly.");
      }
    } catch (err) {
      if (!gotAnyEvent) {
        // Nothing arrived at all -- likely an older backend without
        // /chat/stream, or a network hiccup before the stream even
        // started. Fall back to the non-streaming endpoint (which has
        // its own retry/backoff) instead of leaving the user looking at
        // a dead typing indicator.
        live.row.remove();
        try {
          const data = await postChat(baseUrl, text, files, requestedSessionId);
          setActivePipeline(null); // this endpoint does not say which pipeline answered
          if (data.status === "ok") {
            if (requestedSessionId && data.session_id !== requestedSessionId) {
              throw new Error(
                "The backend returned a different chat session. The selected chat was not switched."
              );
            }
            if (!requestedSessionId) {
              setSessionId(data.session_id);
              if (state.transcript.length > 0 || state.markers.length > 0) {
                syncCurrentSessionToHistory();
              }
            }
            turnOutcome = "done";
            addMessage("agent", data.response || "(The assistant didn't return a reply for this turn. Please try again.)", { isMarkdown: true });
            recordUsageTurn(data.usage, text);
          } else {
            const row = addMessage("error", friendlyError(data.error || "The backend returned an error."));
            addErrorActions(row, () => retry(row));
          }
        } catch (fallbackErr) {
          const row = addMessage("error", `Couldn't reach the backend: ${friendlyError(fallbackErr.message || String(fallbackErr))}`);
          addErrorActions(row, () => retry(row));
        }
      } else {
        // Died mid-stream after already showing partial text -- don't
        // silently retry (could duplicate a billable LLM call); show
        // what arrived plus an inline error instead.
        live.showError(`Connection lost: ${err.message || err}`);
      }
    } finally {
      endNetworkTurn();
      setActivePipeline(state.pipeline);
      if (state.sessionId) syncCurrentSessionToHistory(); // a failed turn records no reply, but may have changed pipeline
      state.isSending = false;
      el.newChatBtn.disabled = false;
      el.deleteSessionBtn.disabled = !state.sessionId;
      renderSessionHistoryList();
      updateComposerSendingState();
      const nextQueued = takeNextQueuedMessage(turnOutcome);
      if (nextQueued) {
        Promise.resolve().then(() => sendMessage(nextQueued.text, nextQueued.files));
      } else {
        if (state.editingQueueId === null) el.messageInput.focus();
        notifyTurnComplete();
      }
    }
  }

  // Best-effort: asks the backend to cancel session_id's currently
  // in-flight turn (see POST /chat/<session_id>/stop on both backends).
  // Deliberately does NOT abort the client's own fetch()/EventSource read
  // of the stream -- the backend's cancellation produces a proper
  // {"status": "stopped", ...} SSE event back over this SAME still-open
  // connection (see sendMessage's own handling of it above), which is a
  // cleaner outcome than the client unilaterally cutting the connection
  // and risking a race against that event actually arriving.
  async function stopCurrentTurn() {
    el.stopBtn.disabled = true; // avoid a duplicate POST on a double-click
    const baseUrl = state.turnBaseUrl || currentBaseUrl(); // the address may have been edited since
    if (!baseUrl || !state.sessionId) return;
    try {
      await fetch(`${baseUrl}/chat/${encodeURIComponent(state.sessionId)}/stop`, {
        method: "POST",
        headers: { ...authHeaders() },
      });
    } catch {
      // Best-effort -- if this fails the turn just runs to completion
      // normally, same as if Stop had never been clicked.
    }
  }

  el.stopBtn.addEventListener("click", stopCurrentTurn);

  // ---------------------------------------------------------------
  // Voice input -- record a prompt by speech instead of typing it.
  // window.SpeechRecognition (Chrome/Edge only as of this writing;
  // Firefox/Safari don't implement it) -- like speechSynthesis above,
  // this needs no server round trip and no external dependency, so the
  // mic button is simply disabled with an explanatory title where the
  // API doesn't exist rather than this page needing a cloud STT fallback.
  // ---------------------------------------------------------------
  const SpeechRecognitionCtor = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recognition = null;
  let isRecording = false;

  function setRecordingState(recording) {
    isRecording = recording;
    el.micBtn.classList.toggle("recording", recording);
    el.micBtn.title = recording ? "Stop recording" : "Voice input (click to record)";
    el.micBtn.setAttribute("aria-label", el.micBtn.title);
  }

  function stopVoiceInputIfActive() {
    if (recognition && isRecording) recognition.stop();
  }

  function startVoiceInput() {
    recognition = new SpeechRecognitionCtor();
    recognition.lang = navigator.language || "en-US";
    recognition.continuous = true;
    // Only commit FINAL results into the composer -- interim results
    // change word-by-word as recognition refines its guess, and
    // inserting/removing those live would mean constantly rewriting text
    // right where the user's caret is.
    recognition.interimResults = false;

    recognition.addEventListener("result", (event) => {
      let finalText = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        if (event.results[i].isFinal) finalText += event.results[i][0].transcript;
      }
      if (finalText) insertTextAtCursor(finalText);
    });

    recognition.addEventListener("error", (event) => {
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        toast("Microphone access was denied.");
      } else if (event.error !== "no-speech" && event.error !== "aborted") {
        toast(`Voice input error: ${event.error}`);
      }
    });

    // Fires both on an explicit stop() and if the browser's own
    // implementation ends the session on its own (e.g. a long silence) --
    // either way the button must fall back to its idle state rather than
    // keep showing "recording" for a session that has actually ended.
    // Deliberately does NOT auto-restart: a user who wants to keep
    // dictating just clicks the mic again, which is simpler and avoids a
    // restart loop fighting a browser that keeps ending the session.
    recognition.addEventListener("end", () => setRecordingState(false));

    recognition.start();
    setRecordingState(true);
    playMicStartChime();
  }

  if (!SpeechRecognitionCtor) {
    el.micBtn.disabled = true;
    el.micBtn.title = "Voice input isn't supported in this browser (try Chrome or Edge).";
  } else {
    el.micBtn.addEventListener("click", () => {
      if (isRecording) {
        recognition.stop();
      } else {
        startVoiceInput();
      }
    });
  }

  // Inserts `text` at the composer's current caret position (NOT a full
  // replace -- see setComposerPlainText below for that, used only by
  // history recall) so dictated text can mix naturally with whatever was
  // already typed, across one or several recording sessions.
  function insertTextAtCursor(text) {
    el.messageInput.focus();
    const inserted = document.execCommand("insertText", false, text);
    if (!inserted) {
      // execCommand unsupported/failed (rare) -- append at the end rather
      // than silently dropping the transcript. This path does NOT fire a
      // native "input" event the way execCommand does, so updateEmptyState
      // (wired below) needs an explicit call here.
      const existing = el.messageInput.textContent;
      if (existing && !/\s$/.test(existing)) {
        el.messageInput.appendChild(document.createTextNode(" "));
      }
      el.messageInput.appendChild(document.createTextNode(text));
      updateEmptyState();
    }
  }

  // ---------------------------------------------------------------
  // Composer -- a contenteditable div (not a <textarea>) so bold/italic/
  // bullet formatting actually has somewhere to live while typing.
  // Auto-expands by itself via CSS (min-height/max-height/overflow-y on
  // .composer-input) -- unlike a <textarea>, a block-level contenteditable
  // naturally grows with its own content, so there's no scrollHeight
  // bookkeeping needed here the way a <textarea> would require.
  // ---------------------------------------------------------------
  function updateEmptyState() {
    const isEmpty = el.messageInput.textContent.trim() === "" && !el.messageInput.querySelector("img");
    el.messageInput.classList.toggle("is-empty", isEmpty);
  }

  function updateToolbarActiveStates() {
    el.toolbarBtns.forEach((btn) => {
      try {
        btn.classList.toggle("active", document.queryCommandState(btn.dataset.command));
      } catch {
        // queryCommandState can throw for a command the browser doesn't
        // recognize -- leave that button's active state alone rather
        // than letting one bad command break the others.
      }
    });
  }

  el.toolbarBtns.forEach((btn) => {
    // Without this, clicking a toolbar button first steals focus (and
    // therefore the text selection execCommand needs to act on) away
    // from the composer before the click handler below even runs.
    btn.addEventListener("mousedown", (event) => event.preventDefault());
    btn.addEventListener("click", () => {
      document.execCommand(btn.dataset.command, false, null);
      el.messageInput.focus();
      updateEmptyState();
      updateToolbarActiveStates();
    });
  });

  document.addEventListener("selectionchange", () => {
    if (document.activeElement === el.messageInput) updateToolbarActiveStates();
  });

  el.messageInput.addEventListener("input", updateEmptyState);

  // ---------------------------------------------------------------
  // Command history recall -- bash-style Up/Down through state.
  // commandHistory (populated on send, see the submit handler below).
  // historyIndex === state.commandHistory.length means "not currently
  // navigating, viewing the live draft"; draftBeforeHistory stashes
  // whatever was being typed the moment history navigation STARTS, so
  // pressing Down back past the newest entry restores it -- same as a
  // real shell.
  // ---------------------------------------------------------------
  let historyIndex = 0;
  let draftBeforeHistory = "";

  // Up/Down should only hijack the caret when it's genuinely at the
  // top/bottom of a (possibly multi-line) draft -- otherwise pressing Up
  // to move up one line of a longer message would instead yank in a
  // whole different history entry. Checked via the caret's own on-screen
  // position (robust to the composer's DOM shape varying with whatever
  // bold/italic/list formatting is active) rather than DOM structure.
  function caretEdgeRect(atStart) {
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0) return null;
    const range = sel.getRangeAt(0).cloneRange();
    range.collapse(atStart);
    const rects = range.getClientRects();
    const rect = rects.length > 0 ? rects[0] : range.getBoundingClientRect();
    // A collapsed range occasionally reports a degenerate all-zero rect on
    // the very next keydown right after the selection was just set
    // programmatically (confirmed directly: immediately after
    // recallHistory's own setComposerPlainText call, before the browser
    // has fully caught up) -- treated as "unknown" here so the caller's
    // own fallback (assume true, i.e. don't block recall) applies instead
    // of this transient glitch wrongly reporting "not at the edge".
    if (rect.top === 0 && rect.bottom === 0 && rect.left === 0 && rect.right === 0) return null;
    return rect;
  }

  // Compared against the CONTENT's own first/last line rects, not the
  // (padded) #messageInput container box -- comparing against the
  // container left a gap no bigger than the box's own top/bottom padding,
  // which was well within typical sub-pixel/line-height rounding and made
  // the old threshold flip unpredictably (confirmed directly: Down arrow
  // silently failed to recall anything because of exactly this).
  function contentEdgeRect(atStart) {
    if (el.messageInput.textContent.trim() === "") return null;
    const range = document.createRange();
    range.selectNodeContents(el.messageInput);
    const rects = range.getClientRects();
    if (rects.length === 0) return null;
    return atStart ? rects[0] : rects[rects.length - 1];
  }

  function caretIsOnFirstLine() {
    const contentRect = contentEdgeRect(true);
    if (!contentRect) return true; // empty composer
    const caretRect = caretEdgeRect(true);
    if (!caretRect) return true;
    return caretRect.top - contentRect.top < 4;
  }

  function caretIsOnLastLine() {
    const contentRect = contentEdgeRect(false);
    if (!contentRect) return true; // empty composer
    const caretRect = caretEdgeRect(false);
    if (!caretRect) return true;
    return contentRect.bottom - caretRect.bottom < 4;
  }

  // Replaces the composer's content with plain text (built from real text
  // nodes/<br>s, not innerHTML, since a recalled entry is untrusted-ish
  // content the user typed earlier) and places the caret at the end --
  // ready to edit further or resend immediately, like a shell prompt.
  // Formatting (bold/italic/lists) from the original turn is NOT
  // reconstructed -- history stores the same plain markdown string
  // actually sent, same as everything else that records a turn (e.g.
  // Save Chat's transcript), not a second, richer representation.
  function setComposerPlainText(text) {
    el.messageInput.innerHTML = "";
    const lines = (text || "").split("\n");
    lines.forEach((line, i) => {
      if (line) el.messageInput.appendChild(document.createTextNode(line));
      if (i < lines.length - 1) el.messageInput.appendChild(document.createElement("br"));
    });
    updateEmptyState();
    el.messageInput.focus();
    const range = document.createRange();
    range.selectNodeContents(el.messageInput);
    range.collapse(false);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
  }

  function recallHistory(direction) {
    if (state.commandHistory.length === 0) return;
    if (historyIndex === state.commandHistory.length) {
      draftBeforeHistory = richTextToMarkdown(el.messageInput);
    }
    const next = historyIndex + direction;
    if (next < 0 || next > state.commandHistory.length) return; // nothing further to recall
    historyIndex = next;
    setComposerPlainText(
      historyIndex === state.commandHistory.length ? draftBeforeHistory : state.commandHistory[historyIndex]
    );
  }

  el.messageInput.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && state.pendingQuote && el.messageInput.textContent.trim() === "") {
      event.preventDefault();
      clearPendingQuote();
      return;
    }
    if (event.key === "ArrowUp" && !event.shiftKey && !event.altKey && !event.metaKey && caretIsOnFirstLine()) {
      event.preventDefault();
      recallHistory(-1);
      return;
    }
    if (event.key === "ArrowDown" && !event.shiftKey && !event.altKey && !event.metaKey && caretIsOnLastLine()) {
      event.preventDefault();
      recallHistory(1);
      return;
    }
    if (event.key === "Enter" && !event.shiftKey) {
      // Inside an active bullet/numbered list, let Enter behave
      // natively (new list item, or exit the list on an empty one) --
      // only intercept it for "send" OUTSIDE a list. Without this check
      // there'd be no way to add a second bullet without the first
      // Enter immediately sending the message.
      if (document.queryCommandState("insertUnorderedList") || document.queryCommandState("insertOrderedList")) {
        return;
      }
      event.preventDefault();
      el.composerForm.requestSubmit();
      return;
    }
    if (event.key === "Enter" && event.shiftKey) {
      // Inside an active bullet/numbered list, treat Shift+Enter the same
      // as the bare-Enter case above -- start a new list item -- rather
      // than inserting a soft line break within the current one. Chat
      // muscle memory (Shift+Enter = "newline", Enter = "send") means
      // users often reach for Shift+Enter even while bulleting; without
      // this, that left them stuck adding a wrapped second line to the
      // SAME bullet instead of advancing to the next one.
      if (document.queryCommandState("insertUnorderedList") || document.queryCommandState("insertOrderedList")) {
        return;
      }
      // Force a soft line break (<br>) rather than whatever block-
      // splitting behavior (a new <div>/<p>) some browsers default to
      // for a bare Enter in a contenteditable -- keeps the editor's own
      // DOM shape predictable for richTextToMarkdown below regardless of
      // browser.
      event.preventDefault();
      document.execCommand("insertLineBreak");
      return;
    }
    const meta = event.ctrlKey || event.metaKey;
    if (meta && event.key.toLowerCase() === "b") {
      event.preventDefault();
      document.execCommand("bold");
      updateToolbarActiveStates();
    } else if (meta && event.key.toLowerCase() === "i") {
      event.preventDefault();
      document.execCommand("italic");
      updateToolbarActiveStates();
    }
  });

  // Converts the composer's rich-text DOM into a markdown-equivalent
  // string -- sent to the backend as `query` AND re-rendered for the
  // user's own message bubble via the same renderMarkdownLite used for
  // agent replies, so "what you typed" and "what's displayed" are driven
  // by one formatting pipeline rather than two.
  function richTextToMarkdown(root) {
    function escapeLiteral(text) {
      // So a literal "*"/"_"/"`"/"\" the user actually typed (not
      // produced via the bold/italic toolbar) round-trips as that exact
      // character through renderMarkdownLite instead of being misread
      // as formatting syntax -- see renderInline's matching unescape step.
      return text.replace(/([*_`\\])/g, "\\$1");
    }

    // Flattened first into {text, bold, italic} / {break: true} tokens,
    // THEN merged and wrapped -- NOT wrapped per DOM text node directly.
    // Confirmed directly or wrapping per text node breaks the moment the
    // browser's own contenteditable output splits one visually-uniform
    // bold/italic span across multiple text nodes/elements (observed: a
    // bold toggle immediately before a line break left a stray single-
    // space <strong> nested inside an <em>; wrapping that AS ITS OWN
    // "**...**" produced "*emphasis**\n**rest*" -- invalid, unparseable
    // markdown at the boundary where two unrelated "**" pairs collide).
    const tokens = [];

    function pushText(text, marks) {
      if (!text) return;
      // execCommand("insertLineBreak") inserts a literal "\n" CHARACTER
      // into the text node in some browsers (confirmed directly) rather
      // than an actual <br> element -- split on it into its own break
      // token, same as a real <br> gets below, instead of silently
      // embedding a raw newline inside a bold/italic run (which would
      // otherwise desync from renderInline's own italic regex, which
      // deliberately stops at a newline and would leave the run's
      // closing "*" dangling on the wrong side of it).
      const parts = text.split("\n");
      parts.forEach((part, i) => {
        if (part) tokens.push({ text: escapeLiteral(part), bold: !!marks.bold, italic: !!marks.italic });
        // hard: true -- a genuine user-typed line break (Shift+Enter),
        // rendered as a visible <br> on round-trip. Distinct from the
        // structural (list-item/paragraph) breaks below, which are
        // already their own separate lines by construction and don't
        // need the hard-break marker to render correctly.
        if (i < parts.length - 1) tokens.push({ brk: true, hard: true });
      });
    }

    function walk(node, marks) {
      if (node.nodeType === Node.TEXT_NODE) {
        pushText(node.textContent, marks);
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return;

      const tag = node.tagName.toLowerCase();
      if (tag === "br") {
        tokens.push({ brk: true, hard: true });
        return;
      }
      if (tag === "li") {
        tokens.push({ text: "- ", bold: false, italic: false });
        Array.from(node.childNodes).forEach((c) => walk(c, marks));
        tokens.push({ brk: true });
        return;
      }
      if (tag === "ul" || tag === "ol") {
        tokens.push({ brk: true });
        Array.from(node.childNodes).forEach((c) => walk(c, marks));
        return;
      }

      const nextMarks = { ...marks };
      if (tag === "b" || tag === "strong") nextMarks.bold = true;
      if (tag === "i" || tag === "em") nextMarks.italic = true;

      Array.from(node.childNodes).forEach((c) => walk(c, nextMarks));

      // Some browsers wrap each line of a contenteditable in its own
      // <div>/<p> on Enter (rather than using a plain text node + <br>)
      // -- treated as a hard break, same as the explicit Shift+Enter
      // handling in the keydown listener above produces.
      if (tag === "div" || tag === "p") tokens.push({ brk: true, hard: true });
    }

    Array.from(root.childNodes).forEach((c) => walk(c, {}));

    // Merge adjacent text tokens that share the EXACT same bold/italic
    // state into one run before wrapping, so a visually-uniform span
    // that happened to arrive as several DOM text nodes still gets wrapped
    // in exactly one "**...**"/"*...*" pair, not one per fragment.
    const merged = [];
    for (const token of tokens) {
      const last = merged[merged.length - 1];
      if (!token.brk && last && !last.brk && last.bold === token.bold && last.italic === token.italic) {
        last.text += token.text;
      } else {
        merged.push({ ...token });
      }
    }

    const raw = merged
      .map((token) => {
        // Two trailing spaces before the newline is the standard
        // markdown "hard break" marker -- renderMarkdownLite's own
        // paragraph-joining step (see its own comment) renders a line
        // ending this way as an actual <br> instead of collapsing it
        // into the flowing paragraph text the way an ordinary soft-
        // wrapped line is. Without this, a user's own Shift+Enter would
        // round-trip as an invisible space instead of a line break.
        // Structural breaks (list items, paragraphs) skip the marker --
        // they're already their own line by construction, and the extra
        // trailing spaces would otherwise show up as literal characters
        // at the end of e.g. a list item's own text.
        if (token.brk) return token.hard ? "  \n" : "\n";
        if (token.bold && token.italic) return `***${token.text}***`;
        if (token.bold) return `**${token.text}**`;
        if (token.italic) return `*${token.text}*`;
        return token.text;
      })
      .join("");

    // A div-per-line structure can otherwise leave a ragged trail of
    // blank lines between paragraphs -- collapse 3+ consecutive newlines
    // down to one blank line (2 newlines), matching normal markdown
    // paragraph spacing.
    return raw.replace(/\n{3,}/g, "\n\n").trim();
  }

  el.composerForm.addEventListener("submit", (event) => {
    event.preventDefault();
    maybeRequestNotificationPermission();
    const markdown = richTextToMarkdown(el.messageInput);
    const hasAttachments = state.pendingAttachments.length > 0;
    const hasQuote = Boolean(state.pendingQuote && state.pendingQuote.text);
    if (!markdown && !hasAttachments && !hasQuote) return;
    // A turn with only attachments and no typed text still needs a
    // non-empty "query" -- both backends require one (see each one's own
    // _parse_attachments/_run_chat_turn) -- substitute a minimal default
    // rather than silently blocking the send.
    const baseQuery = markdown || (hasAttachments ? "Please review the attached file(s)." : "");
    const query = hasQuote ? formatQuotedMessage(state.pendingQuote.text, baseQuery) : baseQuery;
    clearPendingQuote();
    // Skip an exact repeat of the immediately-previous entry (bash's own
    // default ignoredups behavior) so resending the same query doesn't
    // clutter history with duplicates.
    if (state.commandHistory[state.commandHistory.length - 1] !== query) {
      state.commandHistory.push(query);
    }
    historyIndex = state.commandHistory.length;
    draftBeforeHistory = "";
    el.messageInput.innerHTML = "";
    updateEmptyState();
    const files = attachmentsForRequest();
    clearAttachments();
    if (state.isSending) {
      enqueueMessage(query, files);
      el.messageInput.focus();
    } else {
      sendMessage(query, files);
    }
  });

  // ---------------------------------------------------------------
  // Save chat
  // ---------------------------------------------------------------
  function formatMarkerMarkdownCallout(marker) {
    const label = MARKER_KIND_LABELS[marker.kind] || marker.kind || "Milestone";
    const dt = formatMarkerDateTime(marker.createdAt);
    const safeTitle = escapeMarkdownInline(marker.title);
    const header = `> **[Marker · ${label} — ${dt}] ${safeTitle}**`;
    if (!marker.note) return [header, ""];
    const noteLines = String(marker.note).split(/\r?\n/).map((l) => `> ${l}`);
    return [header, ...noteLines, ""];
  }

  function buildTranscriptMarkdown() {
    const activeTitle = typeof getActiveChatTitle === "function" ? getActiveChatTitle() : "";
    const heading = activeTitle && activeTitle !== "New chat"
      ? `# Process Architect — ${activeTitle}`
      : "# Process Architect — Chat Transcript";
    const lines = [
      heading,
      "",
      `_Exported ${new Date().toLocaleString()}_`,
      "",
    ];

    const orderedMarkers = sortMarkersChronologically(state.markers);
    if (orderedMarkers.length > 0) {
      lines.push("## Timeline Markers & Annotations", "");
      orderedMarkers.forEach((m, idx) => {
        const label = MARKER_KIND_LABELS[m.kind] || m.kind || "Milestone";
        const dt = formatMarkerDateTime(m.createdAt);
        const safeTitle = escapeMarkdownInline(m.title);
        const noteSuffix = m.note ? ` — ${escapeMarkdownInline(m.note.replace(/\s+/g, " "))}` : "";
        lines.push(`${idx + 1}. **${safeTitle}** (${label}, ${dt})${noteSuffix}`);
      });
      lines.push("", "---", "");
    }

    const timelineByPos = new Map();
    const messageByIdx = new Map();
    orderedMarkers.forEach((m) => {
      if (m.anchorType === "message" && typeof m.transcriptIndex === "number" && m.transcriptIndex >= 0 && m.transcriptIndex < state.transcript.length) {
        if (!messageByIdx.has(m.transcriptIndex)) messageByIdx.set(m.transcriptIndex, []);
        messageByIdx.get(m.transcriptIndex).push(m);
      } else {
        const pos = Math.max(0, Math.min(state.transcript.length, m.afterTranscriptIndex));
        if (!timelineByPos.has(pos)) timelineByPos.set(pos, []);
        timelineByPos.get(pos).push(m);
      }
    });

    (timelineByPos.get(0) || []).forEach((m) => lines.push(...formatMarkerMarkdownCallout(m)));

    const roleLabel = { user: "You", agent: "Process Architect", error: "Error" };
    state.transcript.forEach((entry, idx) => {
      lines.push(`### ${roleLabel[entry.role] || entry.role} — ${formatTime(entry.timestamp)}`, "", entry.text, "");
      if (entry.attachments) {
        lines.push(`**Attached:** ${entry.attachments.map(escapeMarkdownInline).join(", ")}`, "");
      }
      (messageByIdx.get(idx) || []).forEach((m) => lines.push(...formatMarkerMarkdownCallout(m)));
      (timelineByPos.get(idx + 1) || []).forEach((m) => lines.push(...formatMarkerMarkdownCallout(m)));
    });
    return lines.join("\n");
  }

  // Shared by Save Chat and the Cloud Architecture tab's Export PNG --
  // tries a real "Save As" dialog (File System Access API) first, then
  // falls back to a plain browser download where that API doesn't exist
  // (Firefox, Safari as of this writing) or is blocked. Returns which
  // path actually saved the file ("picker"/"download"), or null if the
  // user cancelled the picker, so callers can show their own
  // appropriately-worded toast.
  async function saveFile(blob, filename, { description, accept } = {}) {
    if (window.showSaveFilePicker) {
      try {
        const handle = await window.showSaveFilePicker({
          suggestedName: filename,
          types: description && accept ? [{ description, accept }] : undefined,
        });
        const writable = await handle.createWritable();
        await writable.write(blob);
        await writable.close();
        return "picker";
      } catch (err) {
        if (err && err.name === "AbortError") return null; // user cancelled the dialog
        // Fall through to the download fallback below (e.g. a security
        // policy blocked the picker) rather than leaving the user with
        // no way to save at all.
      }
    }

    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    return "download";
  }

  async function saveChat() {
    if (state.transcript.length === 0 && state.markers.length === 0) {
      toast("Nothing to save yet.");
      return;
    }

    const markdown = buildTranscriptMarkdown();
    const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
    const filename = `process-architect-chat-${stamp}.md`;
    const blob = new Blob([markdown], { type: "text/markdown" });

    const result = await saveFile(blob, filename, {
      description: "Markdown", accept: { "text/markdown": [".md"] },
    });
    if (result === "picker") toast("Chat saved.");
    else if (result === "download") toast("Chat downloaded.");
  }

  function autoArrangeChat() {
    if (el.chatContainer) {
      el.chatContainer.querySelectorAll(".chat-response-resizable").forEach((item) => {
        item.style.removeProperty("width");
        item.style.removeProperty("height");
        item.scrollLeft = 0;
        item.scrollTop = 0;
      });
    }
    document.querySelectorAll(".composer-inner").forEach((item) => {
      item.style.removeProperty("width");
      item.style.removeProperty("height");
    });
    if (el.messageInput) {
      el.messageInput.style.height = "auto";
    }
    if (el.chatScroll) {
      el.chatScroll.scrollTop = el.chatScroll.scrollHeight;
    }
    updateJumpToLatestVisibility();
    toast("Chat view auto-arranged.");
  }

  el.saveChatBtn.addEventListener("click", saveChat);
  if (el.chatAutoArrangeBtn) el.chatAutoArrangeBtn.addEventListener("click", autoArrangeChat);

  // ---------------------------------------------------------------
  // Server Logs
  // ---------------------------------------------------------------
  function updateLogsSessionDisplay() {
    if (el.logsSessionInfo) {
      el.logsSessionInfo.innerHTML = `Session: <code>${escapeHtml(state.sessionId || "none")}</code>`;
    }
  }

  function startLogsAutoRefresh() {
    stopLogsAutoRefresh();
    if (!el.logsAutoRefresh || !el.logsAutoRefresh.checked) return;
    state.logs.autoRefreshTimer = setInterval(() => {
      const activeTab = document.querySelector(".tab-btn.active")?.dataset?.tab;
      if (activeTab === "logs" && !state.logs.loading) {
        loadServerLogs({ silent: true });
      }
    }, 3000);
  }

  function stopLogsAutoRefresh() {
    if (state.logs.autoRefreshTimer) {
      clearInterval(state.logs.autoRefreshTimer);
      state.logs.autoRefreshTimer = null;
    }
  }

  async function loadServerLogs(options = {}) {
    updateLogsSessionDisplay();
    const baseUrl = currentBaseUrl();
    if (!baseUrl) {
      showLogsEmpty("Connect to server", "Set a backend Base URL in the sidebar and click Connect first.");
      return;
    }
    if (!state.sessionId) {
      showLogsEmpty("No active session", "Send a message on the Chat tab to start a session and view server log output.");
      return;
    }

    const silent = Boolean(options.silent);
    if (!silent) {
      state.logs.loading = true;
    }

    try {
      const level = el.logsLevelSelect ? el.logsLevelSelect.value : "all";
      const search = (el.logsSearchInput ? el.logsSearchInput.value : "").trim();
      const url = withSessionIdParam(`${baseUrl}/logs?level=${encodeURIComponent(level)}&search=${encodeURIComponent(search)}`);
      const res = await fetch(url, {
        method: "GET",
        headers: { ...authHeaders() },
      });

      if (!res.ok) {
        if (res.status === 404 || res.status === 400) {
          const data = await res.json().catch(() => ({}));
          showLogsEmpty("No logs found", data.error || "No log entries found for this session.");
          return;
        }
        throw new Error(`Server returned HTTP ${res.status}`);
      }

      const payload = await res.json();
      const logs = Array.isArray(payload.logs) ? payload.logs : [];
      state.logs.entries = logs;
      renderServerLogs(logs, payload.total_count);
    } catch (err) {
      if (!silent) {
        showLogsEmpty("Unable to fetch logs", `Error: ${err.message}`);
      }
    } finally {
      state.logs.loading = false;
    }
  }

  function showLogsEmpty(title, text) {
    if (el.logsEmpty && el.logsList) {
      if (el.logsEmptyTitle) el.logsEmptyTitle.textContent = title;
      if (el.logsEmptyText) el.logsEmptyText.textContent = text;
      el.logsEmpty.hidden = false;
      el.logsList.hidden = true;
      el.logsList.innerHTML = "";
    }
    if (el.logsCountInfo) {
      el.logsCountInfo.textContent = "0 entries";
    }
    if (el.logsTabBadge) {
      el.logsTabBadge.hidden = true;
    }
  }

  function renderServerLogs(logs, totalCount) {
    if (!logs || logs.length === 0) {
      showLogsEmpty("No logs match filter", "Try changing the level filter or clearing the search query.");
      return;
    }

    el.logsEmpty.hidden = true;
    el.logsList.hidden = false;
    el.logsList.innerHTML = "";

    let errorCount = 0;
    let warnCount = 0;

    const frag = document.createDocumentFragment();
    logs.forEach((entry) => {
      const lvl = (entry.level || "INFO").toUpperCase();
      if (lvl === "ERROR" || lvl === "CRITICAL") errorCount++;
      if (lvl === "WARNING" || lvl === "WARN") warnCount++;

      const row = document.createElement("div");
      row.className = `log-entry level-${lvl.toLowerCase()}`;

      const ts = document.createElement("span");
      ts.className = "log-timestamp";
      ts.textContent = entry.timestamp || "";

      const badge = document.createElement("span");
      let badgeClass = "log-badge-info";
      if (lvl === "ERROR" || lvl === "CRITICAL") badgeClass = "log-badge-error";
      else if (lvl === "WARNING" || lvl === "WARN") badgeClass = "log-badge-warning";
      else if (lvl === "DEBUG") badgeClass = "log-badge-debug";
      badge.className = `log-badge ${badgeClass}`;
      badge.textContent = lvl;

      row.appendChild(ts);
      row.appendChild(badge);

      if (entry.logger) {
        const logger = document.createElement("span");
        logger.className = "log-logger";
        logger.textContent = `[${entry.logger}]`;
        row.appendChild(logger);
      }

      const msg = document.createElement("span");
      msg.className = "log-message";
      msg.textContent = entry.message || "";
      row.appendChild(msg);

      frag.appendChild(row);
    });

    el.logsList.appendChild(frag);

    const countText = totalCount !== undefined && totalCount !== logs.length
      ? `${logs.length} of ${totalCount} entries`
      : `${logs.length} entries`;
    if (el.logsCountInfo) el.logsCountInfo.textContent = countText;

    if (el.logsTabBadge) {
      if (errorCount > 0) {
        el.logsTabBadge.textContent = String(errorCount);
        el.logsTabBadge.hidden = false;
      } else {
        el.logsTabBadge.hidden = true;
      }
    }
  }

  function copyServerLogsToClipboard() {
    if (!state.logs.entries || state.logs.entries.length === 0) {
      toast("No logs to copy.");
      return;
    }
    const lines = state.logs.entries.map((e) =>
      `[${e.timestamp || ""}] [${(e.level || "INFO").toUpperCase()}] [${e.logger || ""}] ${e.message || ""}`
    );
    navigator.clipboard.writeText(lines.join("\n")).then(() => {
      toast("Logs copied to clipboard.");
    }).catch(() => {
      toast("Failed to copy logs to clipboard.");
    });
  }

  function clearLocalLogsView() {
    state.logs.entries = [];
    showLogsEmpty("Log view cleared", "Click Refresh to re-fetch logs from the server.");
  }

  let logSearchDebounceTimer = null;
  function handleLogsSearchInput() {
    const val = el.logsSearchInput.value;
    if (el.logsClearSearchBtn) {
      el.logsClearSearchBtn.hidden = !val;
    }
    clearTimeout(logSearchDebounceTimer);
    logSearchDebounceTimer = setTimeout(() => {
      loadServerLogs();
    }, 250);
  }

  if (el.logsLevelSelect) {
    el.logsLevelSelect.addEventListener("change", () => loadServerLogs());
  }
  if (el.logsSearchInput) {
    el.logsSearchInput.addEventListener("input", handleLogsSearchInput);
  }
  if (el.logsClearSearchBtn) {
    el.logsClearSearchBtn.addEventListener("click", () => {
      el.logsSearchInput.value = "";
      el.logsClearSearchBtn.hidden = true;
      loadServerLogs();
    });
  }
  if (el.logsRefreshBtn) {
    el.logsRefreshBtn.addEventListener("click", () => loadServerLogs());
  }
  if (el.logsAutoRefresh) {
    el.logsAutoRefresh.addEventListener("change", () => {
      if (el.logsAutoRefresh.checked) {
        startLogsAutoRefresh();
      } else {
        stopLogsAutoRefresh();
      }
    });
  }
  if (el.logsCopyBtn) {
    el.logsCopyBtn.addEventListener("click", copyServerLogsToClipboard);
  }
  if (el.logsClearViewBtn) {
    el.logsClearViewBtn.addEventListener("click", clearLocalLogsView);
  }

  // ---------------------------------------------------------------
  // Single Sign-On (SSO) & Regulatory Compliance
  // ---------------------------------------------------------------
  function showLoginScreen({ preserveError = false, errorMessage = null } = {}) {
    if (el.startupLoading) el.startupLoading.hidden = true;
    if (el.app) {
      el.app.hidden = true;
      el.app.setAttribute("aria-hidden", "true");
    }
    if (el.loginScreen) {
      el.loginScreen.hidden = false;
      el.loginScreen.removeAttribute("aria-hidden");
    }
    if (el.loginErrorMsg) {
      if (errorMessage) {
        el.loginErrorMsg.textContent = errorMessage;
        el.loginErrorMsg.hidden = false;
      } else if (!preserveError) {
        el.loginErrorMsg.hidden = true;
      }
    }
  }

  function showMainApp() {
    if (el.startupLoading) el.startupLoading.hidden = true;
    if (el.loginScreen) {
      el.loginScreen.hidden = true;
      el.loginScreen.setAttribute("aria-hidden", "true");
    }
    if (el.app) {
      const wasHidden = el.app.hidden;
      el.app.hidden = false;
      el.app.removeAttribute("aria-hidden");
      // A chat restored while the app was hidden could not scroll yet.
      if (wasHidden) finishScrollUpdate(true);
    }
    updateTabVisibilityUI();
    renderSSOUserState();
    renderNetwork();
    renderUsageChart();
    renderMarkersTimeline();
    updateLogsSessionDisplay();
    if (el.messageInput) el.messageInput.focus();
  }

  function renderSSOUserState() {
    const user = state.authUser;
    if (user && state.ssoEnabled !== false) {
      if (el.ssoUserProfile) el.ssoUserProfile.hidden = false;
      const displayName = user.name || user.username || user.email || "User";
      const displayEmail = (user.email && user.email !== displayName) ? user.email : (user.username || "");
      if (el.ssoUserName) el.ssoUserName.textContent = displayName;
      if (el.ssoUserAvatar) {
        el.ssoUserAvatar.src = user.avatar_url || `https://api.dicebear.com/7.x/initials/svg?seed=${encodeURIComponent(displayName)}`;
      }
      if (el.ssoProviderBadge) el.ssoProviderBadge.textContent = (user.provider || "SSO").toUpperCase();
      if (el.ssoDropdownName) el.ssoDropdownName.textContent = displayName;
      if (el.ssoDropdownEmail) el.ssoDropdownEmail.textContent = displayEmail;
      if (el.ssoDropdownProvider) {
        el.ssoDropdownProvider.textContent = `${(user.provider || "SSO").toUpperCase()} Authenticated`;
      }
    } else {
      if (el.ssoUserProfile) el.ssoUserProfile.hidden = true;
      if (el.ssoUserDropdown) el.ssoUserDropdown.hidden = true;
    }
  }

  async function checkSSOProviders() {
    const baseUrl = currentBaseUrl();
    if (!baseUrl) {
      state.ssoEnabled = false;
      return { ok: true, enabled: false, reason: "no_base_url", visibleCount: 0 };
    }
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timeoutId = controller ? window.setTimeout(() => controller.abort(), 3000) : null;
    try {
      const fetchOpts = {
        method: "GET",
        headers: authHeaders(),
      };
      if (controller) fetchOpts.signal = controller.signal;
      const res = await fetch(`${baseUrl}/auth/providers`, fetchOpts);
      if (res.ok) {
        const data = await res.json();
        const providers = Array.isArray(data.providers) ? data.providers : [];
        const ssoEnabled = Boolean(data.sso_enabled || providers.some((p) => p.configured));
        state.ssoEnabled = ssoEnabled;
        state.ssoProviders = providers;

        // In login screen, selectively show only providers that are actually configured
        const providerBtns = [
          { id: "google", el: el.loginBtnGoogle },
          { id: "github", el: el.loginBtnGitHub },
          { id: "microsoft", el: el.loginBtnMicrosoft },
          { id: "outlook", el: el.loginBtnOutlook },
        ];
        let visibleCount = 0;
        for (const item of providerBtns) {
          if (item.el) {
            const p = providers.find((x) => x.id === item.id);
            const isConfigured = Boolean(p && p.configured);
            item.el.hidden = !isConfigured;
            item.el.style.display = isConfigured ? "" : "none";
            if (isConfigured) visibleCount += 1;
          }
        }

        return { ok: true, enabled: ssoEnabled, reason: "ok", visibleCount };
      }
      // Server responded with HTTP error (e.g. 500/502/503): fail closed rather than bypassing auth
      if (res.status >= 500) {
        state.ssoEnabled = null;
        return { ok: false, enabled: true, reason: "http_5xx", status: res.status, visibleCount: 0 };
      }
      state.ssoEnabled = false;
      return { ok: false, enabled: false, reason: "http_4xx", status: res.status, visibleCount: 0 };
    } catch (err) {
      console.warn("Failed to query SSO providers:", err);
      if (err && err.name === "AbortError") {
        state.ssoEnabled = null;
        return { ok: false, enabled: true, reason: "timeout", visibleCount: 0 };
      }
      // Network unreachable / backend offline in local standalone mode: open app so user can configure Base URL;
      // connect() will immediately re-check SSO once any live backend responds.
      state.ssoEnabled = false;
      return { ok: false, enabled: false, reason: "offline", visibleCount: 0 };
    } finally {
      if (timeoutId !== null) window.clearTimeout(timeoutId);
    }
  }

  async function checkSSOSession() {
    const baseUrl = currentBaseUrl();
    const token = state.ssoToken || localStorage.getItem("pa_sso_token");
    if (!baseUrl) {
      state.authUser = null;
      renderSSOUserState();
      return false;
    }
    let isSameOrigin = false;
    try {
      isSameOrigin = new URL(baseUrl, window.location.href).origin === window.location.origin;
    } catch {
      isSameOrigin = false;
    }
    if (!token && !isSameOrigin) {
      state.authUser = null;
      renderSSOUserState();
      return false;
    }
    try {
      const headers = { ...authHeaders() };
      if (token) headers.Authorization = `Bearer ${token}`;
      const fetchOpts = { method: "GET", headers };
      if (isSameOrigin) fetchOpts.credentials = "include";
      const res = await fetch(`${baseUrl}/auth/session`, fetchOpts);
      if (res.ok) {
        const data = await res.json();
        if (data.authenticated && data.user) {
          state.authUser = data.user;
          if (data.token || token) {
            state.ssoToken = data.token || token;
            localStorage.setItem("pa_sso_token", state.ssoToken);
          }
          renderSSOUserState();
          return true;
        }
        // Explicit unauthenticated response: clear stale token
        state.authUser = null;
        state.ssoToken = null;
        localStorage.removeItem("pa_sso_token");
        renderSSOUserState();
        return false;
      }
      if (res.status === 401 || res.status === 403) {
        state.authUser = null;
        state.ssoToken = null;
        localStorage.removeItem("pa_sso_token");
        renderSSOUserState();
        return false;
      }
      // Transient 5xx: preserve stored token so a temporary outage doesn't force logout
      return false;
    } catch (err) {
      console.warn("Failed to verify SSO session:", err);
      return false;
    }
  }

  // Set by startSSOFlow, checked by the message listener below
  let ssoPopupWindow = null;
  let ssoBackendOrigin = null;

  async function startSSOFlow(provider) {
    const baseUrl = currentBaseUrl();
    if (!baseUrl) {
      if (el.loginErrorMsg) {
        el.loginErrorMsg.textContent = "Please configure a valid backend Server URL first.";
        el.loginErrorMsg.hidden = false;
      } else {
        toast("Please configure a valid backend Server URL first.");
      }
      return;
    }
    if (el.loginErrorMsg) el.loginErrorMsg.hidden = true;

    const returnUrl = window.location.href.split("?")[0].split("#")[0];
    const loginUrl = `${baseUrl}/auth/login/${encodeURIComponent(provider)}?redirect_uri=${encodeURIComponent(returnUrl)}`;
    try {
      ssoBackendOrigin = new URL(baseUrl, window.location.href).origin;
    } catch {
      ssoBackendOrigin = null;
    }

    const w = 520, h = 680;
    const y = window.top.outerHeight / 2 + window.top.screenY - (h / 2);
    const x = window.top.outerWidth / 2 + window.top.screenX - (w / 2);

    const popup = window.open(
      loginUrl,
      "sso_auth_popup",
      `toolbar=no, location=no, directories=no, status=no, menubar=no, scrollbars=yes, resizable=yes, copyhistory=no, width=${w}, height=${h}, top=${y}, left=${x}`
    );
    ssoPopupWindow = popup || null;

    if (!popup || popup.closed || typeof popup.closed === "undefined") {
      window.location.href = loginUrl;
      return;
    }

    toast(`Connecting to ${provider.toUpperCase()} SSO...`);
  }

  window.addEventListener("message", async (event) => {
    const expectedBackendOrigin = ssoBackendOrigin || (() => {
      try {
        const base = currentBaseUrl();
        return base ? new URL(base, window.location.href).origin : null;
      } catch {
        return null;
      }
    })();
    const allowedOrigins = new Set([window.location.origin]);
    if (expectedBackendOrigin) allowedOrigins.add(expectedBackendOrigin);
    if (!allowedOrigins.has(event.origin)) {
      return;
    }
    if (!ssoPopupWindow || event.source !== ssoPopupWindow) {
      return;
    }
    if (event.data && event.data.type === "SSO_AUTH_SUCCESS") {
      ssoPopupWindow = null;
      const { token, user } = event.data;
      if (token) {
        state.ssoToken = token;
        localStorage.setItem("pa_sso_token", token);
      }
      const verified = await checkSSOSession();
      if (!verified) {
        showLoginScreen({ errorMessage: "Authentication could not be verified. Please sign in again." });
        return;
      }
      const displayUser = state.authUser || user || {};
      renderSSOUserState();
      showMainApp();
      toast(`Signed in as ${displayUser.name || displayUser.email || "User"}`);
      connect().catch(() => {});
    } else if (event.data && event.data.type === "SSO_AUTH_ERROR") {
      ssoPopupWindow = null;
      const err = event.data.error || "Authentication failed.";
      if (el.loginErrorMsg) {
        el.loginErrorMsg.textContent = err;
        el.loginErrorMsg.hidden = false;
      }
      toast(err);
    }
  });

  async function ssoLogout() {
    const baseUrl = currentBaseUrl();
    const token = state.ssoToken || localStorage.getItem("pa_sso_token");

    // Immediately reset state, credentials and transition UI
    state.ssoToken = null;
    state.authUser = null;
    localStorage.removeItem("pa_sso_token");
    sessionStorage.clear();
    if (el.loginErrorMsg) {
      el.loginErrorMsg.textContent = "";
      el.loginErrorMsg.hidden = true;
    }
    renderSSOUserState();
    if (state.ssoEnabled) {
      showLoginScreen();
    } else {
      showMainApp();
    }
    toast("Signed out successfully.");

    // Revoke token on server asynchronously without blocking UI
    if (baseUrl && token) {
      try {
        fetch(`${baseUrl}/auth/logout`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          credentials: "include",
        }).catch(() => {});
      } catch {
        // Ignore
      }
    }
  }

  async function exportUserData() {
    const baseUrl = currentBaseUrl();
    if (!baseUrl) {
      toast("Not connected.");
      return;
    }
    try {
      const res = await fetch(`${baseUrl}/auth/user/export`, {
        method: "GET",
        headers: { ...authHeaders() },
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const filename = `process-architect-user-data-${new Date().toISOString().slice(0, 10)}.json`;
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast("Data export downloaded.");
    } catch (err) {
      toast(`Export failed: ${err.message}`);
    }
  }

  async function deleteUserData() {
    if (!confirm("Are you sure you want to permanently delete your account and all associated data under GDPR Article 17 / CCPA? This cannot be undone.")) {
      return;
    }
    const baseUrl = currentBaseUrl();
    if (!baseUrl) return;
    try {
      const res = await fetch(`${baseUrl}/auth/user/data`, {
        method: "DELETE",
        headers: { ...authHeaders() },
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      clearLocalChatState();
      state.ssoToken = null;
      state.authUser = null;
      localStorage.removeItem("pa_sso_token");
      renderSSOUserState();
      showLoginScreen();
      toast("Your account and all associated data have been permanently deleted.");
    } catch (err) {
      toast(`Deletion failed: ${err.message}`);
    }
  }

  async function showComplianceDoc(type) {
    const baseUrl = currentBaseUrl();
    let title = "Legal & Compliance";
    let endpoint = "";
    if (type === "privacy") {
      title = "Privacy Policy (GDPR & CCPA)";
      endpoint = "/auth/compliance/privacy-policy";
    } else if (type === "terms") {
      title = "Terms of Service";
      endpoint = "/auth/compliance/terms";
    } else if (type === "notice") {
      title = "Notice at Collection";
      endpoint = "/auth/compliance/notice";
    }

    if (el.complianceModalTitle) el.complianceModalTitle.textContent = title;
    if (el.complianceModalBody) el.complianceModalBody.innerHTML = "<p>Loading document…</p>";
    if (el.complianceModal) el.complianceModal.hidden = false;

    if (type === "cookies") {
      title = "Cookie & Storage Preferences";
      if (el.complianceModalTitle) el.complianceModalTitle.textContent = title;
      if (el.complianceModalBody) {
        el.complianceModalBody.innerHTML = `
          <p>Manage your cookie and storage preferences in compliance with the EU ePrivacy Directive and GDPR Article 6:</p>
          <div style="margin: 16px 0; padding: 14px; background: rgba(255,255,255,0.04); border-radius: 8px;">
            <h4 style="margin: 0 0 4px;">Strictly Necessary Cookies (Required)</h4>
            <p style="font-size: 12.5px; color: var(--text-muted); margin: 0 0 10px;">Essential for authentication sessions, anti-CSRF state tokens, and session directory isolation. Cannot be disabled.</p>
            <label style="display: flex; align-items: center; gap: 8px; font-size: 13px;">
              <input type="checkbox" checked disabled> Always Active
            </label>
          </div>
          <div style="margin: 16px 0; padding: 14px; background: rgba(255,255,255,0.04); border-radius: 8px;">
            <h4 style="margin: 0 0 4px;">Preference & Functional Storage (Optional)</h4>
            <p style="font-size: 12.5px; color: var(--text-muted); margin: 0 0 10px;">Remembers your theme mode (automatic, light, or dark) and voice playback preferences locally in your browser.</p>
            <label style="display: flex; align-items: center; gap: 8px; font-size: 13px; cursor: pointer;">
              <input type="checkbox" id="prefStorageCheckbox" checked> Enable Preference Storage
            </label>
          </div>
        `;
      }
      return;
    }

    try {
      if (baseUrl && endpoint) {
        const res = await fetch(`${baseUrl}${endpoint}`);
        if (res.ok) {
          const data = await res.json();
          if (data.markdown && el.complianceModalBody) {
            el.complianceModalBody.innerHTML = renderMarkdownLite(data.markdown);
            return;
          }
        }
      }
    } catch {
      // Fallback
    }

    if (el.complianceModalBody) {
      el.complianceModalBody.innerHTML = `<p>Document not available. Please verify backend connection.</p>`;
    }
  }

  function checkCookieConsent() {
    const consent = localStorage.getItem("pa_cookie_consent");
    if (!consent && el.cookieConsentBanner) {
      el.cookieConsentBanner.hidden = false;
    }
  }

  function setCookieConsent(type) {
    localStorage.setItem("pa_cookie_consent", JSON.stringify({
      level: type,
      timestamp: new Date().toISOString(),
    }));
    if (el.cookieConsentBanner) {
      el.cookieConsentBanner.hidden = true;
    }
    toast(`Cookie preferences saved (${type === "all" ? "Accept All" : "Strictly Necessary"}).`);
  }

  // Wire SSO & Compliance event listeners
  if (el.loginBtnGoogle) el.loginBtnGoogle.addEventListener("click", () => startSSOFlow("google"));
  if (el.loginBtnGitHub) el.loginBtnGitHub.addEventListener("click", () => startSSOFlow("github"));
  if (el.loginBtnMicrosoft) el.loginBtnMicrosoft.addEventListener("click", () => startSSOFlow("microsoft"));
  if (el.loginBtnOutlook) el.loginBtnOutlook.addEventListener("click", () => startSSOFlow("outlook"));

  if (el.loginTermsLink) el.loginTermsLink.addEventListener("click", (e) => { e.preventDefault(); showComplianceDoc("terms"); });
  if (el.loginPrivacyLink) el.loginPrivacyLink.addEventListener("click", (e) => { e.preventDefault(); showComplianceDoc("privacy"); });
  if (el.loginCookiePrefBtn) el.loginCookiePrefBtn.addEventListener("click", () => showComplianceDoc("cookies"));
  if (el.loginNoticeAtCollBtn) el.loginNoticeAtCollBtn.addEventListener("click", () => showComplianceDoc("notice"));

  if (el.ssoProfilePill) {
    el.ssoProfilePill.addEventListener("click", (e) => {
      e.stopPropagation();
      if (el.ssoUserDropdown) el.ssoUserDropdown.hidden = !el.ssoUserDropdown.hidden;
    });
  }

  // Wire Tab Visibility dropdown listeners
  if (el.tabVisibilityBtn) {
    el.tabVisibilityBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (!el.tabVisibilityDropdown) return;
      const isHidden = el.tabVisibilityDropdown.hidden;
      el.tabVisibilityDropdown.hidden = !isHidden;
      el.tabVisibilityBtn.setAttribute("aria-expanded", String(!isHidden));
    });
  }

  if (el.tabShowAllBtn) {
    el.tabShowAllBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      setAllOtherTabsVisibility(true);
      toast("Showing all tabs");
    });
  }

  if (el.tabChatOnlyBtn) {
    el.tabChatOnlyBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      setAllOtherTabsVisibility(false);
      toast("Showing main chat tab only");
    });
  }

  if (el.tabVisibilityDropdown) {
    el.tabVisibilityDropdown.addEventListener("change", (e) => {
      const target = e.target;
      if (target && target.dataset && target.dataset.tabTarget) {
        toggleTabVisibility(target.dataset.tabTarget, target.checked);
      }
    });
    el.tabVisibilityDropdown.addEventListener("click", (e) => {
      e.stopPropagation();
    });
  }

  document.addEventListener("click", () => {
    if (el.ssoUserDropdown && !el.ssoUserDropdown.hidden) {
      el.ssoUserDropdown.hidden = true;
    }
    if (el.tabVisibilityDropdown && !el.tabVisibilityDropdown.hidden) {
      el.tabVisibilityDropdown.hidden = true;
      if (el.tabVisibilityBtn) {
        el.tabVisibilityBtn.setAttribute("aria-expanded", "false");
      }
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (el.tabVisibilityDropdown && !el.tabVisibilityDropdown.hidden) {
        el.tabVisibilityDropdown.hidden = true;
        if (el.tabVisibilityBtn) {
          el.tabVisibilityBtn.setAttribute("aria-expanded", "false");
          el.tabVisibilityBtn.focus();
        }
      }
      if (el.ssoUserDropdown && !el.ssoUserDropdown.hidden) {
        el.ssoUserDropdown.hidden = true;
      }
    }
  });

  if (el.ssoExportDataBtn) el.ssoExportDataBtn.addEventListener("click", exportUserData);
  if (el.ssoCookiePrefBtn) el.ssoCookiePrefBtn.addEventListener("click", () => showComplianceDoc("cookies"));
  if (el.ssoPrivacyBtn) el.ssoPrivacyBtn.addEventListener("click", () => showComplianceDoc("privacy"));
  if (el.ssoDeleteDataBtn) el.ssoDeleteDataBtn.addEventListener("click", deleteUserData);
  if (el.ssoSignOutBtn) el.ssoSignOutBtn.addEventListener("click", ssoLogout);

  if (el.cookieAcceptAllBtn) el.cookieAcceptAllBtn.addEventListener("click", () => setCookieConsent("all"));
  if (el.cookieRejectOptionalBtn) el.cookieRejectOptionalBtn.addEventListener("click", () => setCookieConsent("necessary"));
  if (el.cookieManageBtn) el.cookieManageBtn.addEventListener("click", () => showComplianceDoc("cookies"));

  if (el.complianceModalCloseBtn) el.complianceModalCloseBtn.addEventListener("click", () => { if (el.complianceModal) el.complianceModal.hidden = true; });
  if (el.complianceModalDismissBtn) el.complianceModalDismissBtn.addEventListener("click", () => { if (el.complianceModal) el.complianceModal.hidden = true; });

  // ---------------------------------------------------------------
  // Init
  // ---------------------------------------------------------------
  async function init() {
    try {
      initTabVisibility();
      applyTheme();
      applyVoiceSettings();
      if (el.faviconLink) el.faviconLink.setAttribute("href", faviconDataUri(false));
      if (window.matchMedia) {
        window.matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", () => {
          if (state.theme === "system") applyTheme();
        });
      }

      // The last address that connected, else the page's own backend.
      // connect() below then highlights the backend that answers there.
      el.baseUrlInput.value = state.baseUrl || pageOrigin() || PRESETS.adk.baseUrl;
      el.apiKeyInput.value = state.apiKey || "";
      highlightPreset(Object.keys(PRESETS).find((name) => presetBaseUrl(name) === currentBaseUrl()) || "custom");

      // A ?session=<id> in the URL (a permalink someone shared, or this same
      // browser's own address bar surviving a reload some other way than the
      // usual settings-blob restore above) resumes that session server-side
      // even when this browser has no local transcript for it -- the local
      // history list is just a client-side cache, the live conversation
      // state itself lives server-side keyed by session id.
      let urlSessionId = null;
      try {
        urlSessionId = new URLSearchParams(window.location.search).get("session") || null;
      } catch {
        // Ignore URL parsing errors.
      }

      if (state.sessionId) {
        restoreSessionOnLoad(state.sessionId);
      } else if (urlSessionId) {
        const hasLocalHistory = loadSessionHistory().some((s) => s.sessionId === urlSessionId);
        restoreSessionOnLoad(urlSessionId);
        if (!hasLocalHistory) {
          toast("Resuming a shared session — earlier messages aren't available in this browser.");
        }
      } else {
        const draftMarkers = loadDraftMarkers();
        if (draftMarkers.length > 0) {
          replayTranscriptIntoView([], draftMarkers);
        }
        updateActiveChatTitleUi();
        renderSessionHistoryList();
      }

      setStatus("unknown", "Not connected");
      renderNetwork();
      renderUsageChart();
      renderMarkersTimeline();
      updateLogsSessionDisplay();
    } catch (startupErr) {
      console.error("WebClient startup hydration error:", startupErr);
    }

    // Check for token or error in URL query (OAuth redirect callback)
    let hasUrlToken = false;
    let pendingSsoError = null;
    try {
      const urlObj = new URL(window.location.href);
      const token = urlObj.searchParams.get("token");
      const ssoError = urlObj.searchParams.get("sso_error");
      if (token) {
        hasUrlToken = true;
        state.ssoToken = token;
        localStorage.setItem("pa_sso_token", token);
        urlObj.searchParams.delete("token");
        window.history.replaceState({}, document.title, urlObj.pathname + urlObj.search + urlObj.hash);
      } else if (ssoError) {
        pendingSsoError = ssoError;
        if (el.loginErrorMsg) {
          el.loginErrorMsg.textContent = ssoError;
          el.loginErrorMsg.hidden = false;
        }
        toast(ssoError);
        urlObj.searchParams.delete("sso_error");
        window.history.replaceState({}, document.title, urlObj.pathname + urlObj.search + urlObj.hash);
      }
    } catch {
      // Ignore URL parsing errors
    }

    // Check if the server has any OAuth / SSO providers configured
    const ssoCheck = await checkSSOProviders();
    if (!ssoCheck.enabled) {
      // Server has no OAuth settings configured (or is offline for local standalone URL setup).
      // Bypass the login screen and show the main app directly.
      state.authUser = null;
      renderSSOUserState();
      showMainApp();
      connect().catch(() => {});
      checkCookieConsent();
      return;
    }

    // Fail-closed when /auth/providers timed out or returned HTTP 5xx
    if (!ssoCheck.ok) {
      const msg = ssoCheck.reason === "timeout"
        ? "Authentication service timed out. Please refresh to retry."
        : `Authentication service unavailable (HTTP ${ssoCheck.status || "error"}). Please refresh to retry.`;
      showLoginScreen({ errorMessage: msg });
      checkCookieConsent();
      return;
    }

    // Determine initial view: verify active SSO session first
    const hasToken = hasUrlToken || Boolean(state.ssoToken) || Boolean(localStorage.getItem("pa_sso_token"));
    if (hasToken || !pendingSsoError) {
      const isAuthenticated = await checkSSOSession();
      if (isAuthenticated) {
        showMainApp();
        connect().catch(() => {});
        checkCookieConsent();
        return;
      }
    }

    // Default to gated full-page login screen if SSO is enabled but user is not authenticated
    const noProvidersMsg = ssoCheck.visibleCount === 0
      ? "Single Sign-On is enabled on the server, but no supported login providers are configured."
      : null;
    showLoginScreen({
      preserveError: Boolean(pendingSsoError),
      errorMessage: pendingSsoError || noProvidersMsg,
    });
    checkCookieConsent();
  }

  init().catch((err) => {
    console.error(err);
    if (state.ssoEnabled === false) {
      showMainApp();
    } else {
      showLoginScreen({ errorMessage: "Application failed to initialize. Please refresh the page." });
    }
  });
})();
