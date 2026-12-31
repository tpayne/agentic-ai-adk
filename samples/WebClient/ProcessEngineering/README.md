# Process Architect — Web Client

A small, static, backend-agnostic chat UI for the Process Architect REST API. No build step, no
framework, no server-side code of its own — open `public/index.html` (or serve the `public/`
directory) in a browser, point it at a running backend, and chat.

It works against **either** ProcessEngineering backend, unmodified, because both now expose the
*exact same* REST contract:

| Backend | Where | How to start it (non-colliding ports, HTTP for local testing) |
|---|---|---|
| ADK (Google ADK) | `samples/GCP/ProcessEngineering` | `python -m process_agents.agent -d --http -p 8080` |
| neuro-san | `samples/Neurosan/ProcessEngineering` | `uv run python cli.py -d --flask --http -p 8081` |

(Both default to HTTPS on port 443 with no flags — `--http -p <port>` above is just a
convenient, non-privileged way to run either, or both side by side, for local testing.
`--http` serves plain HTTP so there's no self-signed-certificate browser warning to click
through; the **ADK**/**Neuro-SAN** presets in the sidebar point at exactly these two ports.)

Both expose:

```
GET    /status                  -> {"status": "live", "backend": "adk"|"ns"}
POST   /chat                    {"query": "...", "session_id": "..." (optional)}
                                 -> {"status": "ok", "session_id": "...", "query": "...", "response": "..."}
POST   /chat/stream              same body; text/event-stream of progress/delta/done events instead
POST   /chat/<session_id>/stop   Cancels the session's running turn
DELETE /chat/<session_id>       -> {"status": "ok", "session_id": "...", "cleared": true|false}
GET    /artifacts/<name>        "process", "design", "requirements", "proposal_response",
                                 "test_specification", "portfolio_backlog", "enterprise_architecture",
                                 "itsm", "finops", "itsm_maturity", "c2m2", or "nist_csf" ->
                                 {"status": "ok", "name": "...", "data": {...the parsed
                                 output/process_data.json / design_data.json /
                                 requirements_summary.json / proposal_response.json /
                                 test_specification.json / portfolio_backlog.json /
                                 ea_data.json / itsm_data.json / finops_data.json /
                                 itsm_maturity_data.json / c2m2_data.json / nist_csf_data.json...}};
                                 "cloudarch" -> same envelope, but "data" is the raw
                                 output/cloudarch_drawio.xml TEXT instead of parsed JSON; 404 if
                                 that pipeline hasn't produced an artifact yet
GET    /artifacts/<name>/download  Downloads the artifact file (JSON, XML, Visio .vsdx, MSPDI, PERT PNG, or IaC ZIP)
GET    /artifacts/<name>/confidence  "finops", "itsm_maturity", "c2m2" or "nist_csf" -> {"status": "ok", "name": "...",
                                 "confidence": {...confidence level and why, assumptions, evidence gaps, estimated
                                 confidence once they are closed...}}; 400 for another artifact, 404 if none is saved
GET    /artifacts/documents     Every generated deliverable of the session (.docx, .pptx, .xlsx, project plan .xml, PERT/CPM .png, Visio .vsdx, IaC .zip)
GET    /artifacts/documents/<filename>/download  One of those files
GET    /agents/<name>/instructions  An agent's prompt, read-only (used by the Agent Network tab)
GET    /logs                    Session-scoped server logs: ?session_id=...&level=all|info|warning|error&search=...
GET    /chat/<session_id>/logs  Same as above with session_id in the URL path
GET    /auth/providers          List supported SSO providers (Google, GitHub, Microsoft, Outlook)
GET    /auth/login/<provider>   Initiate OAuth 2.0 / OIDC login flow with PKCE & CSRF protection
GET    /auth/callback/<provider> Complete OAuth flow, verify state, and issue session
GET    /auth/session            Current authenticated user session metadata
POST   /auth/logout             Revoke active SSO session
GET    /auth/compliance/notice  Notice at Collection & GDPR/CCPA disclosures
GET    /auth/compliance/privacy-policy Comprehensive GDPR/CCPA Privacy Policy
GET    /auth/compliance/terms   Standard Terms of Service
GET    /auth/user/export        GDPR Article 15 & 20 Data Portability Export
DELETE /auth/user/data          GDPR Article 17 Right to Erasure / Data Deletion


```

Same request/response shapes, same `Authorization: Bearer <key>` / `X-API-Key` auth header
convention, same rate-limiting and loopback-only-unless-authenticated posture. This page doesn't
know or care which one it's talking to — it just needs a Base URL.

## Running it

Both backends already serve this web client directly at `GET /` (so opening the backend's own URL in a browser works out of the box). You can also open or serve the three static files directly:

```bash
# From this directory:
cd samples/WebClient/ProcessEngineering/public

# Option 1: Python's built-in static server (no dependencies)
python3 -m http.server 5500
# then open http://localhost:5500

# Option 2: open the file directly in a browser
open index.html          # macOS
xdg-open index.html      # Linux
```

Either way, nothing is installed and nothing talks to the network except the REST calls you make
to whichever backend Base URL you configure in the sidebar.

## Using it

1. Start a backend (see the table above) and note its URL, e.g. `https://127.0.0.1:8443`.
2. Open this client. Served by a backend, it connects to that backend by itself, or
   to the address it last connected to in this browser. To use another
   one, click **ADK** or **Neuro-SAN**, which connects at once, or type a URL and click **Connect**.
   Requests always go to the address shown. The status pill turns green once `GET /status` succeeds,
   and the highlighted button is the backend that answered.
3. If the backend has an API key configured (`webApiKey` / `WEBAPIKEY` — see each backend's own
   README), paste it into the **API key** field. It's sent as `Authorization: Bearer <key>` on
   every request and is only ever stored in this browser's own `localStorage`, never anywhere
   else.
4. Type a message and press Enter to send (Shift+Enter for a line break) — see **Composing a
   message** below for the full editing toolbar. The response streams in live — a small italic
   note above the reply shows which agent/tool is currently active, and the text fills in as it's
   produced rather than appearing all at once after a long silent wait. The session id returned by
   the first event is reused automatically for every turn after that, so the conversation actually
   continues rather than starting fresh each time.
5. Use **+ New chat** to start a separate conversation; it does not delete the previous one.
   Reopen saved conversations from **Chat History** in the sidebar. Give any conversation a custom
   title in the chat toolbar or via the pencil (**Rename**) button in **Chat History** — leave it
   blank and the client automatically guesses a concise title from the chat contents, active
   pipeline, agent headings, or attached files. Use **Delete session** to remove the active
   conversation and its generated files from the backend.

The sidebar's **Connection Details**, **Session Information**, **Chat History** and **Preferences**
sections start folded: click a heading to open or close it, and the browser remembers your choice.
**+ New chat** sits above them.

The text size control (**Tt**) above the chat makes every message, table and chart smaller (**−**) or larger (**+**),
from 80% to 200%. The circular arrow (**Reset**) goes back to 100%. The browser remembers the size; printing ignores it.

## Composing a message

The message box is a rich-text editor, not a plain text field, with a small toolbar above it:

| Button | Does |
|---|---|
| **B** | Bold the selection (or what you type next) — `Ctrl`/`Cmd`+`B` also works. |
| *I* | Italicize the selection — `Ctrl`/`Cmd`+`I` also works. |
| List icon | Toggle a bullet list. Enter adds a new item while inside one; Shift+Enter still works too. |
| Paperclip icon | **Attach file(s)** — attach up to 4 files (8 MB each, e.g. completed workbooks, CSVs, briefs, or JSON backups) to the chat turn. |
| Mic icon | **Voice input** — see below. |
| Bookmark+ icon (`Alt+Shift+M`) | **Add marker note** — drops a timestamped timeline marker & annotation at the current point in the chat (you can also click the bookmark icon, **Mark with a note**, on any individual message). |
| Bookmark icon (with badge) | **Marker Notes timeline** — opens the collapsible timeline drawer to search, filter by category, edit/delete, and click any marker to jump directly back to that point in the conversation. |
| Grid/layout icon | **Auto-arrange chat** — tidies resized assistant reply bubbles back into a clean layout. |
| Download icon | **Save chat** — exports the transcript (including a Timeline Markers index and inline marker callouts) as Markdown. |

The box expands automatically as you type (up to a max height, then scrolls) and supports full
multi-line input: **Enter sends**, **Shift+Enter inserts a line break** within the same message.
What you type is converted to the same lightweight markdown the agents' own replies use — so
`**bold**`/`*italic*`/bullets round-trip through the exact same renderer on both sides of the
conversation — and that markdown is what's actually sent as the backend's `query`, not raw HTML.

**Command history**: **↑**/**↓** recall previously sent messages, bash-style — press ↑ on an empty
box (or with the cursor on the first line of a multi-line draft) to step backward through what
you've sent, ↓ to step forward again. If you'd started typing something new before you began
recalling, ↓ past the newest history entry restores that unsent draft rather than leaving the box
empty. Within a multi-line draft, ↑/↓ move the cursor normally until it's actually on the first/last
line — they don't hijack ordinary cursor movement. History persists for the page session (cleared on
reload, but **not** by **+ New chat** — a message is still worth recalling even after starting a
fresh conversation) and only stores the plain text actually sent, not its rich formatting.

**Resizable box**: drag the handle in the box's bottom-right corner to resize it in either
direction — wider to see more of a long line, taller for more room to work with a longer draft.
Height still also grows automatically as you type (up to a generous cap), independent of any
manual resize; it resets to the default size on reload.

**Attachments** stay listed under the message they were sent with, including after a reload or when
switching chats, and in the **Save chat** export. Attachment payloads are also cached locally per
chat session (in browser IndexedDB, cleaned up automatically when a session is deleted, purged or drops off the history list)
so retrying an earlier prompt re-sends its original documents too.

**Message queue**: while a reply is still streaming, the composer stays unlocked so you can keep
typing (and attaching files) and press **Enter** (or click the queue button beside **Stop**) to
queue follow-up messages. Queued messages appear in a compact tray above the composer and send
automatically in order when the current reply finishes. Each queued item offers three actions:
**→** (**Send now**, stopping the current reply if one is in flight and sending that item next),
**Edit** (inline editing with **Enter** to save and **Esc** to cancel), and **Delete**. Stopping a
reply manually or hitting an error pauses the queue without discarding it so you can edit, delete,
or click **→** to resume. If a reply finishes while you are editing a queued item, the queue waits
and carries on once you save or cancel. Switching or clearing a chat clears the queue.

**Quote & retry**: every agent reply includes a **Quote** icon next to **Copy** and **Speak** —
click it to attach that reply (or just the text you highlighted inside that bubble) as a standard
quoted-reply bar above the composer, then type your follow-up context and send (or dismiss it with
**×** / **Esc**); it is sent as a standard Markdown blockquote (`> …`) and rendered as a blockquote
in chat. Every user prompt bubble in chat history also includes a **Retry prompt** icon next to
**Copy prompt** so you can re-send (or queue while busy) any earlier prompt together with any
documents originally attached to it (even across chat switches or reloads).

**Save chat** exports the full conversation so far (every finalized turn, not just the current one)
as a `.md` file. In Chromium-based browsers this opens a real **Save As** dialog (the File System
Access API); in browsers without it (Firefox, Safari as of this writing) it triggers a normal
file download instead — either way, you end up with a timestamped
`process-architect-chat-<date>.md` file containing the transcript.

## Voice input and output

Both directions use the browser's own built-in Web Speech APIs — no server round trip, no
external service, no API key, nothing to configure. Either half is simply unavailable (and its
controls disabled, with an explanatory tooltip) in a browser that doesn't implement the
corresponding API — as of this writing that's mainly Chromium-based browsers (Chrome, Edge) for
input; output (speech synthesis) is far more broadly supported.

**Voice input** (dictate instead of typing): click the mic icon in the composer toolbar to start
recording — it turns red and pulses while listening. Speak, then click it again (or just stop
talking for a while) to end that recording. Recognized speech is inserted at the cursor in the
message box, same as typing it, so it can be mixed with typed text, edited, or dictated again
before you actually hit Send — nothing is sent automatically just because it was recognized.
Starting a new recording session appends to whatever's already there rather than replacing it.
Sending a message (or starting a new one while a recording is still active) stops that recording
first.

**Voice output** (hear a reply instead of reading it): every agent reply gets a small speaker
icon next to the copy icon in its meta row (same hover-to-reveal behavior; hovering an icon shows a
floating label saying what it does — user messages also include a matching **Copy prompt** icon
next to their timestamp and marker button). Clicking it reads
that reply aloud via the browser's built-in text-to-speech — reusing the same markdown-lite
renderer used to display the reply first, so formatting syntax (`**bold**`, bullets, table
pipes, …) is never read aloud literally. While that reply is playing, its icon becomes
a **Stop speaking** square (staying visible even after the mouse moves away, unlike Copy) — click it to stop
partway through. Only one reply speaks at a time: clicking Speak on a different message (or
sending a new one) cancels whatever was already playing, reverting its button back to Speak,
rather than queuing or overlapping. Nothing is spoken automatically — this is strictly on request,
per reply.

**Theme mode, mute and volume**, under **Preferences** at the bottom of the sidebar. Theme follows the system setting by
default, with explicit Light and Dark options; the selection persists in this browser's
`localStorage`. The speaker button mutes/unmutes voice output entirely (muting instantly cancels
anything currently speaking), and the slider sets playback volume from 0–100%. Both voice
preferences persist in `localStorage`. The mute setting also gates the turn-completion
chime/notification below — "voice off" means both.

## Turn-completion notification

When a turn finishes (however it finishes — a normal reply, a stopped turn, or an error) and
voice isn't muted (see **Mute and volume** above), this page plays a short chime — generated on
the fly via the Web Audio API, no sound file bundled — scaled by the same volume slider as speech
output.

If this tab isn't the one you're currently looking at, it also asks the browser for permission
(the first time it would matter, never on page load) to show a real OS-level desktop
notification, and gives the tab's favicon a small red badge plus a "🔔 Reply ready" prefix on the
title until you switch back to it. A web page can't literally bounce a dock icon or flash a
taskbar entry itself — those are OS/browser-chrome capabilities, not something page content can
trigger directly — but a desktop notification is usually the thing that actually DOES draw that
attention on your OS (showing a banner, badging/bouncing the app icon, etc., entirely according to
however your own OS and browser have notifications configured), and the favicon/title badge is a
reliable fallback wherever notifications are denied or unsupported, visible in any taskbar/dock
preview of the tab regardless.

## Streaming

Every turn is sent to `POST /chat/stream` first — the same endpoint both backends' CLIs now
expose (see each backend's own README) — and the UI updates live as `progress`/`delta`/`done`
events arrive:

- **`progress`** events ("CloudArch_Pipeline — Calling Reviewer...") show up as a small italic
  note above the reply, so a long multi-agent turn doesn't look like it's hung. Once the turn
  finishes, that note is replaced by a small collapsed **"Thinking (N steps)"** disclosure in the
  same spot — click it to expand the full list of every `progress` event seen during that turn
  (which agent/tool, and what it reported), so the trace that led to the response stays inspectable
  after the fact instead of vanishing the moment the reply lands. Collapsed by default to keep the
  transcript uncluttered; dropped entirely for a turn that had no progress events at all.
- **`pipeline`** events set the colored **Pipeline** label at the top of the chat ("FinOps
  Assessment", "Cloud Architecture", ...). Both backends send one when their router hands the request
  to a pipeline, so the label shows the real routing and is never guessed from the text. It changes
  whenever the chat moves to another pipeline, reads "Working…" beside it while that pipeline runs,
  then stays as the last pipeline used, and is saved with the chat. It says "None yet" in a new chat,
  or when the backend does not report a pipeline. The names are defined once for both backends, in
  `shared/process_interface/src/process_interface/pipelines.py`; the colors are in `style.css`.
- **`job_started`** events (sent when a job is expected to be slow) show a progress bar above the
  reply with the time elapsed and an estimate of the time left. If the job overruns, the bar says so
  instead of sitting at 100%. Any turn still running after 20 seconds with no such event gets a plain
  "Still working" indicator, so a slow turn never looks like a crash.
- **`delta`** events update the reply's text as it's produced. While streaming, this is rendered
  as **plain text**, deliberately not run through the markdown-lite renderer — a delta is an
  in-progress fragment (e.g. an unclosed &#96;&#96;&#96;code block&#96;&#96;&#96;), and parsing
  that as markdown mid-stream renders broken HTML far more often than it renders anything useful.
- **`done`** finalizes the reply: the complete text is rendered through the real markdown-lite
  renderer exactly once, and the copy/speak buttons and timestamp are added.

A reply that names generated Word, PowerPoint or Excel files gets a **download button** for each one
the server has (`GET /artifacts/documents`). A failed turn offers **Try again**, which resends the same
message and attachments without adding it to the chat twice, and **Open server logs**. Nothing is
retried after a partial answer unless you click, since a turn can cost money.

While a turn is streaming, the composer's **Send** button is replaced by a red **Stop** button.
Clicking it calls `POST /chat/<session_id>/stop` on the connected backend — a **real** cancellation
of the backend's in-flight model call (see each backend's own README for the mechanics), not just
the client giving up on the connection, which on its own would NOT stop the actual turn (or its real
token cost) from running to completion regardless. The cancelled turn's own response arrives as one
final **`stopped`** event over the same connection, carrying whatever partial text/token usage had
accrued up to that point — rendered in the transcript with a muted dashed border and a small
"Stopped" badge instead of the usual timestamp, distinct from both a normal reply and an error (the
user asked for this, it isn't a failure). Any partial usage from a stopped turn is still recorded on
the **Token Usage** tab like any other turn.

If `/chat/stream` isn't reachable at all (an older backend without it, a network hiccup before the
stream even starts), the client transparently falls back to the non-streaming `POST /chat` — the
same retry-with-backoff request the very first version of this client always used — so the turn
still completes, just without the live updates. If the connection instead drops *mid-stream*
(after some text has already appeared), it is **not** silently retried, since re-sending the same
query could trigger a second, duplicate, possibly-billable model call — instead the partial text
stays on screen with an inline error appended.

## Agent Network tab

The **Agent Network** tab (next to **Chat**, with a live badge showing how many agents have been
invoked so far) builds a call graph of the session as it happens, entirely from the `origin` field
on each `progress` SSE event — no backend change was needed for this, since that field was already
part of the streaming contract (see **Streaming** above).

- **Solid arrows ("Calls into")** come from neuro-san's own dotted origin paths (e.g.
  `process_architect.cloudarch.CloudArch_Pipeline.CloudArch_Reviewer_Agent`), which already encode
  the full caller hierarchy for that network — split on `.` and rendered as a tree.
- **Dashed arrows ("Handed off to")** connect whichever node was active immediately before to the
  next one whenever control moves somewhere NOT already covered by a hierarchy edge. This is what
  makes the graph useful for the ADK backend too, whose `origin` is just a flat agent name with no
  nesting info of its own (see `_stream_chat_turn`'s own docstring) — the dashed edges are the only
  signal available there, and they still work the same way for neuro-san whenever control actually
  jumps across branches (e.g. one pipeline handing off to an unrelated one) rather than just going
  one level deeper into the same one.
- The node currently streaming pulses; its ring stops once that turn's `done`/`error` arrives.
  A node's size and the small count badge both grow with how many times it's been invoked.

**Click any node** to open a detail panel: the node's full path, which backend/session it belongs
to, total invocation count, and a reverse-chronological list of every recorded invocation — each
with its timestamp, the progress text seen at that moment, and the user query that triggered it.
This is the "debugging a chat session" view: if an agent did something unexpected, click it and see
exactly when, how many times, and in response to what.

**Zoom and pan** for larger graphs: the **+**/**−** buttons and the reset-view button in the
bottom-right corner, the mouse wheel, and click-and-drag all work. The view auto-fits the whole
graph by default and keeps re-fitting as new nodes stream in — the moment you manually zoom or
drag, that stops (your view is left alone) until you hit reset, which snaps back to auto-fitting
everything again.

The graph (and its detail data) is scoped to the current session — **+ New chat** clears it along
with the transcript, and switching Base URL/API key without starting a new chat does not retroactively
relabel anything already recorded.

## Artefact Browser tab

The **Artefact Browser** tab is a read-only, hierarchical viewer for whichever pipeline's current
output the connected backend has on disk — `output/process_data.json`, `output/design_data.json`,
`output/requirements_summary.json`, `output/proposal_response.json`,
`output/test_specification.json`, `output/portfolio_backlog.json`, `output/ea_data.json`,
`output/itsm_data.json`, `output/finops_data.json`, `output/itsm_maturity_data.json`, `output/c2m2_data.json`, or `output/nist_csf_data.json` —
fetched via the new `GET /artifacts/<name>` endpoint above. Unlike the Chat and Agent Network tabs
(built entirely from data already flowing over the streaming contract), this one needed a new
backend route, since the web client is a static page with no filesystem access of its own: both
backends serve it identically, deliberately as a raw file read rather than reusing each project's
own `load_master_process_json`/`load_master_design_json` helpers, which silently fall back to a
blank template when the file is missing — this tab needs a real 404 to tell "genuinely not
generated yet" apart from "here's an empty template".

- A dropdown (**Process JSON** / **Design JSON** / **Requirements JSON** / **Proposal Response
  JSON** / **Test Specification JSON** / **Portfolio Backlog JSON** / **Enterprise Architecture JSON** / **ITSM
  JSON** / **FinOps Assessment JSON** / **ITSM Maturity Assessment JSON** / **C2M2 Cybersecurity Assessment JSON** / **NIST CSF 2.0 Assessment JSON**) picks which
  artifact to load — a plain `<select>` rather than a row of toggle buttons, so a future artefact
  type doesn't keep widening the toolbar. The icon-only refresh button (top-right of the toolbar,
  next to the dropdown) re-fetches the currently selected one on demand — this tab never
  auto-refreshes on its own, since the underlying file only changes when a pipeline run finishes,
  not on any predictable schedule the client could poll against.
- The tree starts at the root, top-left, with children expanding down and to the right as you open
  them — click the small arrow to expand or collapse a node; this state is tracked per JSON path
  (e.g. `$.process_steps[2].substeps[0]`) and preserved across re-renders within the same load.
- **Click a row** (not just its arrow) to open a detail panel showing that node's own direct
  properties — for an object, its immediate fields with each one's type and a short preview; for an
  array, its items the same way; for a primitive, the full value. It deliberately does NOT dump
  everything nested below the clicked node — that's what expanding (or clicking into) a child row
  is for.
- FinOps, ITSM maturity, C2M2, and NIST CSF 2.0 artifacts also show an **assessment overview** above the tree when the
  corresponding values are present: maturity/target/benchmark scores, confidence, spend or savings,
  domain maturity, strengths, gaps, and priority actions. The full assessment remains available in
  the tree below; missing summary fields are omitted rather than inferred. C2M2 assessments also show
  how many of the 356 practices have been answered, and with what response, and NIST CSF 2.0 assessments
  show the same for the 106 subcategories.
  - **Export actions (CSV)** saves the recommendations, one per row, for a spreadsheet or tracker.
  - **Compare…** takes an assessment JSON you downloaded earlier (it is read in the browser, not
    uploaded) and shows what changed: overall score, domain ratings, capability or practice scores,
    and metrics. Values captured on one side only are marked *not comparable*, and ratings that moved
    without any change to their inputs are marked *re-rated*. Use this to measure progress
    across sessions: server-side baselines are removed with their session.
- Switching the artifact, or hitting refresh, clears any open detail panel and resets the tree back
  to just the root expanded, since an expand/selection state built against one artifact's shape has
  no guaranteed correspondence to the other's (or to a re-run pipeline's updated shape).
- Built the same way as the Agent Network graph: DOM nodes via `document.createElement`/
  `.textContent`, never `innerHTML` string concatenation, since the JSON being rendered is arbitrary
  backend output and could contain HTML-like strings.

## Diagrams tab

The **Diagrams** tab (next to **Artefact Browser**) renders the connected backend's generated
diagrams — Cloud Architecture Draw.io (`output/cloudarch_drawio.xml`), Visio `.vsdx` diagrams
(Process, Design, ITSM), MSPDI Gantt project plans, and PERT/CPM schedule charts (plus IaC ZIP
download) — fetched via `GET /artifacts/<name>`. For Cloud Architecture (`name=cloudarch`), the
endpoint returns the raw XML text instead of parsed JSON.

**This is a summary rendering, not a full drawio client.** It's built from scratch, by this page,
specifically for this project's own generated diagrams — it does not aim to (and will not)
faithfully render arbitrary drawio files the way a real drawio editor/viewer would. See the
specific gaps called out below (icons, edge-label placement); treat anything this tab shows as a
useful at-a-glance summary, not a substitute for opening the actual file in a real drawio client
if you need the exact, complete picture.

Unlike the Agent Network graph (which has no real diagram to draw from and lays itself out from
scratch), this tab parses the actual mxGraph/drawio XML and draws it as a real diagram: every
shape's position, size, fill/border color, and label come straight out of that XML's own
`<mxCell>`/`<mxGeometry>` elements — the same file a real drawio editor would open. **Real
AWS/Azure/GCP provider icons are not rendered** — no stencil/icon library is bundled, consistent
with this page's own no-external-dependency rule. Instead, each icon cell's `shape=mxgraph.<...>`
style token is classified into one of a small set of generic SERVICE-CATEGORY glyphs (compute,
database, storage, load balancer, queue, API gateway, network, container, security, CDN, DNS,
user, or a generic cloud outline as the fallback) — hand-drawn inline SVG, colored with whichever
icon color the generator actually chose for that component — so a database at least looks like a
database rather than every service rendering as an identical flat box; it's a recognizable
approximation, not the literal official pictogram. Edge labels are placed at the connecting line's
geometric midpoint rather than the generator's own exact collision-avoided position — close
enough for a readable diagram, not a pixel-perfect reproduction.

- Click the refresh icon (same spot as Process/Design's own) to (re-)load the current diagram —
  this tab never auto-refreshes, for the same reason Process/Design doesn't: the file only changes
  when the CloudArch pipeline finishes a run, not on any predictable schedule.
- **Export PNG** (the download icon next to refresh, same icon as **Save chat**) exports the
  *entire* diagram as a PNG — at its own full native size regardless of whatever zoom/pan level
  you're currently looking at, and rendered at 2x pixel density so labels and icons stay legible
  rather than looking blown up from a small on-screen view. Tries a real **Save As** dialog first
  (same File System Access API behavior as Save Chat), falling back to a plain download where
  that's unavailable.
- **Zoom and pan** are identical in every respect to the Agent Network tab's own controls: the
  **+**/**−**/reset-view buttons in the bottom-right corner, the mouse wheel, and click-and-drag all
  work the same way, and the view auto-fits the whole diagram by default until you manually zoom or
  drag, at which point Reset snaps back to auto-fitting.
- If no diagram has been generated yet, or the file can't be parsed, the panel shows the same
  "nothing here yet" empty state (with the reason) that every other data-driven tab uses.

## Token Usage tab

The **Token Usage** tab charts token usage per turn as the conversation moves on, and estimates
what it cost. Every `/chat`/`/chat/stream` response from either backend now carries a `"usage"`
field:

```json
{"prompt_tokens": 1234, "completion_tokens": 567, "total_tokens": 1801, "model": "gemini-3.8-flash"}
```

(or `null` for a turn that made no LLM calls) -- see each backend's own README for exactly how it's
computed there; the two arrive at the same shape very differently (ADK accumulates real
`usage_metadata` off the event stream itself; neuro-san surfaces its own built-in, already-aggregated
token accounting), but the client doesn't need to know which one it's talking to.

- **One bar per turn**, height = that turn's own `total_tokens` -- NOT a running cumulative total,
  so the chart genuinely rises and falls turn to turn, with a thin dashed trend line connecting each
  bar's peak. A bar is colored **green** (light), **amber** (moderate), or **red** (heavy) by fixed
  thresholds on that turn's token count (2,000 / 8,000 by default -- see `USAGE_THRESHOLDS` in
  `app.js` if your own usage patterns call for different cutoffs). Fixed, not relative to the
  session's own range, so "red" means roughly the same thing from one conversation to the next
  rather than always being whatever the single biggest turn so far happened to be.
- **Narrow, tightly-packed, left-justified bars** -- a fixed per-bar width/gap, not stretched to fill
  the canvas, so the chart reads as a graph rather than a handful of wide step-diagram blocks. The
  content starts at the left edge and simply grows wider as more turns arrive (same philosophy as the
  Agent Network graph's own "natural size" layout) -- it does not re-flow or shrink existing bars to
  keep fitting the visible width.
- **Zoom and pan**, identical to the Agent Network tab: the **+**/**−**/reset-view buttons in the
  bottom-right corner, the mouse wheel, and click-and-drag all work. The view auto-fits (anchored to
  the left, not centered) by default and keeps re-fitting as new turns stream in; manually zooming or
  dragging stops that until Reset is clicked.
- **Click a bar** for that turn's exact breakdown (prompt/completion/total tokens, estimated cost,
  reported model, the query that triggered it) in the same detail-panel pattern as the Agent Network
  and Process/Design tabs.
- **Model**, shown read-only above the chart, is never picked manually -- it's whatever the connected
  backend itself reports: `GET /status`'s `model` field for the ADK original's one static model, or a
  turn's own `usage.model` for neuro-san (which can genuinely invoke different models turn to turn,
  since its own token accounting reports the real model(s) actually used). The backend's own config is
  the source of truth for which model ran, so there's nothing to select.
- **Estimated cost** (per turn, in its detail panel, and summed for the whole session in the stats
  bar) is computed client-side from a small built-in reference table of current public per-1M-token
  rates (`MODEL_PRICING` in `app.js`, covering the models this project's own `properties`/`config`
  files are actually set up to use -- Gemini 3.x Flash, Gemini 2.5 Flash/Pro, Claude Sonnet
  5/Opus 4.8/Haiku 4.5, GPT-4o, Bedrock Claude Sonnet 4.5 -- checked against each provider's own
  pricing page as of 2026-10), looked up by the auto-detected model above. An exact match isn't
  required -- a reported model string that's a more specific/versioned variant of a table entry (e.g.
  a backend reporting `gemini-3.8-flash-002`) still resolves via a prefix match (`findPricingByModelName`
  in `app.js`) rather than silently showing nothing. Only shows `—` (with a tooltip naming the
  unmatched model) when nothing in the table is even a prefix match, rather than guessing a
  possibly-wrong price. Clearly an *estimate* either way: pricing pages change, promotional rates
  expire, and the table may not match a negotiated/enterprise rate.
- The chart (and the detected model) is scoped to the current session -- **+ New chat** clears the
  turn history the same way it clears the Agent Network graph.

## Server Logs tab

The **Server Logs** tab allows you to inspect real-time log output generated by the backend server for **your active session only**:

- **Strict session scoping**: Only logs emitted for the current session id are queried and displayed. Other concurrent user sessions are completely isolated.
- **Automatic credential redaction**: Any sensitive credentials (such as `WEBAPIKEY`, `GEMINI_API_KEY`, Google `AIza...` keys, OpenAI `sk-...` keys, `Bearer` tokens, `Basic` authorization, PEM private keys, or passwords) are automatically redacted into safe tokens (`[REDACTED_API_KEY]`, `Bearer [REDACTED_TOKEN]`, `password=[REDACTED]`) before ever leaving the server.
- **Level filtering**: Dropdown filter supporting **ALL**, **INFO**, **WARNING**, and **ERROR** entries.
- **Search filtering**: Debounced real-time substring search across log messages and logger names.
- **Auto-refresh**: Automatically polls for new server logs every 3 seconds while the tab is active.
- **Copy to clipboard**: One-click copy of the filtered log view formatted with timestamps, levels, and logger names.

## Single Sign-On (SSO) & US/EU Regulatory Compliance

The application includes enterprise-grade Single Sign-On (SSO) authentication and regulatory compliance features:

### Supported SSO Providers
- **Google**: Sign in with Google (OpenID Connect / Google Identity).
- **GitHub**: Sign in with GitHub (OAuth 2.0).
- **Microsoft**: Sign in with Microsoft (Microsoft Identity Platform / Entra ID v2.0).
- **Outlook**: Sign in with Outlook (Personal Microsoft accounts and Office 365).

### UI & CLI Experiences
- **Login Modal**: Modern, standard-compliant branded login buttons ("Continue with Google", "Continue with GitHub", "Sign in with Microsoft", "Sign in with Outlook") and fallback manual API key entry.
- **User Profile Pill**: Topbar user widget displaying avatar, name, email, and identity provider badge with an account dropdown.
- **CLI SSO Login**: Authenticate directly from the terminal:
  ```bash
  python cli.py --login [google|github|microsoft|outlook]
  python cli.py --whoami
  python cli.py --logout
  ```

### US & EU Regulatory Compliance
- **EU GDPR (Regulation 2016/679) & ePrivacy**:
  - **Data Minimization (Art. 5(1)(c))**: Requests strictly minimal identity scopes (`openid`, `profile`, `email`).
  - **Lawful Basis & Consent (Art. 6 & 7)**: Explicit consent notice before sign-in.
  - **Right of Access & Portability (Art. 15 & 20)**: "Download My Data" button exporting full JSON profile and session audit metadata (`GET /auth/user/export`).
  - **Right to Erasure (Art. 17)**: "Delete Account & Data" action permanently deleting account records, tokens, and associated artifacts (`DELETE /auth/user/data`).
  - **Cookie Consent Banner**: ePrivacy compliant cookie categorization (Strictly Necessary vs Preferences) with Accept All, Reject Optional, and Preferences modal.
- **US State Privacy Laws (CCPA / CPRA)**:
  - **Notice at Collection (§ 1798.100)**: Transparently detailing categories of data collected and business purposes.
  - **"Do Not Sell or Share My Personal Information" Guarantee**: Explicit guarantee that personal information is never sold or shared for behavioral advertising.
- **Security Standards (NIST SP 800-63B & RFC 7636)**:
  - **PKCE (Proof Key for Code Exchange)** on all authorization requests.
  - **Cryptographic anti-CSRF state tokens** validated upon callback.
  - **Secure Cookies**: `HttpOnly`, `SameSite=Lax`, and `Secure` (over HTTPS).

## Why CORS just works

This is a page served from one origin (`file://`, or whatever host serves `public/`) calling a
REST API on another (the backend's own host:port) — normally a CORS problem. Both backends'
`build_web_app` now reflect the request's `Origin` header on every response (including the
preflight `OPTIONS` request this page's browser sends automatically) rather than requiring a
server-side allowlist, since neither backend uses cross-origin cookies for authentication: this
client always sends the session id explicitly in the `POST /chat` body instead, so there's no
credential being carried cross-origin for a permissive CORS policy to leak.

## Design notes

- **No external dependencies.** No CDN fonts, no bundled chat/markdown library — the small
  markdown-lite renderer in `app.js` (bold/italic/inline code/code blocks/links/lists/headings
  1–6/tables and chart blocks) is self-contained, so the page keeps working with no internet
  access beyond the REST calls themselves.
- **Inline charts, dashboards & diagrams in agent replies.** Fenced `chart` or `diagram` blocks
  containing JSON render locally inside the chat bubble as safe, theme-aware SVGs with **Expand**
  (native `<dialog closedby="any">` lightbox) and **PNG** (2× resolution export) controls.
  - **Charts & executive visuals:** `bar` (single-series, multi-series grouped, horizontal, benchmark
    line), `line` (single/multi-series), `heatmap` (`blue`, `rag` Red/Amber/Green, `confidence`, and
    custom `cellLabels`), `gauge` (classic arc or multi-band FinOps, ITSM maturity, C2M2 (0–3), or NIST CSF 2.0
    (1–4) maturity speedometer with `target` and `benchmark` markers), `radar` (5-Lens / 5-Dimension spider chart), `waterfall`
    (cost/savings bridge), `matrix`/`scatter` (2×2 prioritization matrix), and `donut`/`pie`.
  - **Process & architecture diagrams:** `swimlane` (actor lanes, tasks, decisions, handoff arrows),
    `pert` (PERT/CPM activity network with automatic critical-path highlighting), `gantt` (project
    plan/MMP timeline with summaries and milestones), and `architecture`/`flow` (zoned cloud/system
    diagrams).
  - **Live session artifact embeds (`"type": "artifact"`):** embeds the connected session's real
    generated artifacts directly in chat (`cloudarch`, `process_flow_vsdx`, `design_flow_vsdx`,
    `cloudarch_vsdx`, `portfolio_backlog_project_plan`, `proposal_response_project_plan`,
    `portfolio_backlog_pert_cpm`, `proposal_response_pert_cpm`, plus auto-visualized `process`,
    `design`, `itsm`, `finops`, `itsm_maturity`, `c2m2`, `nist_csf`, and `enterprise_architecture` JSON artifacts) with
    **Refresh** and **Diagrams Tab** shortcuts. For example:
    ```chart
    {"type":"line","title":"Requests","data":[{"label":"Mon","value":12},{"label":"Tue","value":18}]}
    ```
    Invalid or unsupported chart blocks remain visible as source text.
- **Resizable chat replies.** The transcript spans the available page width. Drag the subtle
  resize handle on an assistant reply bubble to adjust its width and height; **Auto-arrange chat**
  restores the default size and returns to the latest message.
- **Retry with backoff.** Used for the `/chat` fallback path (see Streaming above): a request that
  fails with a transient network error or a `429`/`502`/`503`/`504` is retried automatically (up to
  2 extra attempts, exponential backoff) — a `400`/`401` is not retried, since retrying the exact
  same malformed/unauthenticated request won't change the outcome.
- **Not `EventSource`.** The browser's native `EventSource` API is GET-only and can't send custom
  headers, so there'd be no way to attach `Authorization`/`X-API-Key` to a streamed request when an
  API key is configured. `app.js` instead reads `/chat/stream`'s response body directly via
  `fetch()` + `ReadableStream`, parsing the same `data: {...}\n\n` framing SSE uses by hand — same
  wire format, just read manually instead of through `EventSource`.
- **Theme mode** — follows the OS preference by default, with Light and Dark selections saved
  locally.
- **Responsive** — the sidebar collapses behind a menu button below ~860px wide.

## Known limitations

- This talks to one backend session at a time. Switching the Base URL or API key does not
  automatically end the previous backend's session server-side — click **+ New chat** first if you
  want the old one cleaned up before switching.
- The markdown-lite renderer intentionally covers common constructs used in agent responses
  (see above), but is not a full CommonMark implementation (for example, nested blockquotes).
- The Diagrams tab renders real positions/sizes/colors from the diagram XML, but not the
  literal AWS/Azure/GCP provider icons (generic service-category glyphs instead, no bundled
  stencil library — see that tab's own section above) or the generator's exact edge-label
  placement (midpoint approximation instead).
- Voice input (dictation) requires `SpeechRecognition` support, which as of this writing is
  Chromium-based browsers only (Chrome, Edge) — the mic button is disabled elsewhere. Voice output
  (speech synthesis) is far more broadly supported.
- The turn-completion notification can't literally bounce a dock icon or flash a taskbar entry —
  no web page can trigger those OS/browser-chrome behaviors directly (see that section above for
  what it does instead, and why that's usually close enough in practice).
