# Consultant-Facing Feature Review & Roadmap

## 1. Purpose and scope

A blind feature review of three areas of this platform, from the perspective of a
professional consultant delivering client engagements with it:

1. **FinOps Maturity Assessment** (`shared/process_toolkit/src/process_toolkit/finops/`)
2. **ITSM Maturity Assessment** (`shared/process_toolkit/src/process_toolkit/itsm_maturity/`)
3. **WebClient** (`samples/WebClient/ProcessEngineering/`)

The review was done by independently re-reading the actual code and example artifacts in
each area (not from memory or prior session context), then cross-checking every proposed
gap against the code before listing it, per the standing instruction to report only real
gaps. This document is both the review's findings and a prioritized backlog: everything
under "Implemented this round" shipped on branch `feature/consultant-pro-addons`; everything
under "Backlog" did not, and is written so a future session can pick an item up directly
without re-deriving the investigation.

## 2. What shipped this round

Five finite, low-risk, high-value additions, chosen because each is independently useful,
testable, and doesn't require new cross-service wiring (new artifact types, new MCP tools,
new agent registrations) — see §4 for why that mattered.

### 2.1 Automatic PPTX speaker notes (all deck types)

`presentation.py`'s shared `_add_content_slide`, `_add_cover_slide`, and
`_add_executive_callout_banner` helpers now populate every slide's speaker notes
automatically — the category/title baseline on every content slide, plus the executive
callout banner's headline/detail appended on top for the large majority of slides that have
one. This applies to **every** deck type built through `presentation.py`
(FinOps, ITSM Maturity, Design, Process, EA, ITSM), not just the two this review targeted,
since they all share these same builder functions. A presenter handed the deck who didn't
build it now has real per-slide talking points instead of a blank notes pane.

Test: `tests/docgen/test_presentation.py::test_decks_populate_speaker_notes_on_every_slide`.

### 2.2 "12-Month Modeled Efficiency Scenario" slide (FinOps + ITSM Maturity decks)

Both products already had a fully-built, tested, formula-driven what-if simulation engine
(`finops/simulation.py::simulate_finops_savings_and_risk`,
`itsm_maturity/simulation.py::simulate_itsm_maturity_impact`) — confirmed by grep to be
**completely unreferenced by any docgen code**, reachable only as a standalone agent tool.
Each produces a 12-month monthly trajectory and a ranked list of modeled
recommendations/levers with (for ITSM) defensible Low/Expected/High benefit ranges.

Added one new chart function per product
(`itsm_maturity_charts.py::render_efficiency_scenario_chart`,
`finops_charts.py::render_efficiency_scenario_chart`) and one new deck slide per product,
inserted immediately after the existing assessor-captured efficiency waterfall slide. The
new slide is explicitly, repeatedly labeled "MODELED SCENARIO (Independent What-If
Simulation)" / "illustrative, not a committed forecast" / "does not override the Executive
Summary's own captured benefit range" — additive, never a silent replacement, consistent
with this codebase's pervasive zero-fabrication convention. The slide (and its agenda
entry) is omitted entirely when the simulation has no usable baseline data, same as every
other conditional slide in these decks.

Two real bugs were caught and fixed while building this (both before merge, not shipped
broken):
- A benefit-range string like `"$390K - $720K/yr"` has two literal `$` characters, which
  matplotlib's mathtext parser treats as a paired math-mode delimiter — it silently
  rendered the middle of the string in italic math typesetting. Fixed by escaping every
  `$` before passing such strings to `ax.text`.
- The FinOps simulation can include a recommendation whose own projected savings rounds to
  $0 (e.g. commitment coverage already exceeds the 80% target) — filtered out before
  display rather than showing a misleading "$0/yr" line.

Tests:
`tests/docgen/test_presentation.py::test_finops_deck_modeled_efficiency_scenario_slide_is_additive_and_zero_fabrication`,
`tests/itsm_maturity/test_itsm_maturity_docgen_and_legal.py::TestItsmMaturityDocgenAndLegalCompliance::test_modeled_efficiency_scenario_slide_is_additive_and_zero_fabrication`
— both assert the slide appears with the right disclaimers AND disappears entirely when
baseline data is stripped (zero-fabrication check).

### 2.3 WebClient: print-friendly stylesheet

`public/style.css` gained an `@media print` block: hides the sidebar, topbar, tab bar,
composer, per-message copy buttons, and popovers; lets the (normally
`overflow-y: auto`-clipped) chat transcript grow to its full natural height instead of
printing only whatever was scrolled into view. Generalizes to whichever tab is currently
active (`.tab-panel:not([hidden])`), not just the Chat tab.

### 2.4 WebClient: per-code-block copy buttons

The existing Copy button copies an entire reply; pulling one snippet out of a long answer
required manual selection. `app.js` now attaches a small floating Copy button to every
rendered `<pre>` block (via a new `addCodeBlockCopyButtons(bubble)` helper, called
everywhere a message bubble's markdown is rendered — including the "stopped mid-stream"
path, which the prior single-call-site version of this feature would have missed).

### 2.5 WebClient: shareable/permalink session URLs

`setSessionId` now keeps the address bar's `?session=<id>` query param in sync via
`history.replaceState` (no extra back-button entries), and `init()` reads it back on load
as a fallback when this browser has no locally-remembered session — so a link copied out of
the address bar and opened in a different browser/device resumes that conversation
server-side (the local history list was always just a client-side transcript cache; the
live session state itself already lived server-side keyed by session id). Shows a toast
when resuming a session this browser has no local transcript for, so the user understands
why earlier messages aren't visible.

Tests for 2.3–2.5: `samples/WebClient/ProcessEngineering/tests/test_print_and_code_copy.py`
(new file).

## 3. Full capability inventories and gap analysis

The three research passes read the actual source for each area in full before concluding
anything was missing. Condensed capability inventories (abbreviated — see the actual
source files cited for exact line numbers) and the gaps that did **not** make it into this
round, in priority order within each area.

### 3.1 FinOps Maturity Assessment — already has

Full FinOps Foundation 2026 taxonomy (4 domains, 22 capabilities, 8 scorecard areas) with
legacy-schema migration; 6 named weighting presets with pinned-override redistribution
math; a full update/recalculation pipeline preferring observed billing data over
self-reported claims; multi-format ETL (CSV/DOCX/PPTX/PDF/email/XLSX/JSON/XML/VSDX/images)
with FOCUS billing-CSV hint extraction; a 9-tab Excel workbook with full round-trip
import/export and byte-exact formula parity between Excel and Python; a 1200-line Word
report and a ~15–18-slide executive deck with 10 distinct chart types; a static-benchmark
gauge/overview system; and the simulation engine described in §2.2. ~104 tests, zero
skip/xfail markers.

### 3.2 FinOps — backlog (not done this round)

1. **Live cloud billing API connectors** (AWS Cost Explorer/CUR, Azure Cost Management, GCP
   Billing export). Confirmed absent — no billing-SDK imports anywhere in `finops/*.py`;
   all cost data is manual questionnaire entry or static file drop via `etl.py`. This is the
   single highest-value gap for a real ongoing FinOps engagement (continuously-refreshed
   cost data instead of one-time self-reported answers), and the largest to build —
   **effort: L**. Needs: a per-provider credentials/config model, a scheduled or on-demand
   pull job, a mapping layer from each provider's cost/usage schema into the
   `finops_data.json` domain fields the rest of the pipeline already consumes, and a
   decision on where credentials live (this is a security-sensitive feature; don't start it
   without a clear answer to "whose cloud account does this connect to, and how are the
   keys scoped/rotated/revoked").
2. **Sourced/segmented external benchmarking.** The only "benchmark" today is a hardcoded
   constant per capability (`finops_charts.py`, scattered literals like `lines 133, 158,
   182…`) or an assessor-typed override. A real segmented (industry/company-size) benchmark
   dataset, refreshed periodically, would materially strengthen the peer-comparison
   deliverable. **Effort: M** — mostly a data-sourcing problem, not a code problem; the
   rendering/override plumbing already exists and would barely change.
3. **Parameterized/interactive what-if scenario comparison.** *Partly done (December 2026):* both
   simulation engines take an `assumptions` override, exposed as arguments on both ports' simulation
   agents. Still open: rendering scenarios side by side in the deck. Original note: §2.2 wires the simulation
   engine in as one fixed scenario. `simulate_finops_savings_and_risk` hardcodes its own
   targets (80% coverage, 35% discount rate, fixed waste-rate table). A natural next step:
   let the assessor vary those assumptions and render 2–3 scenarios side by side on the same
   slide/chart. **Effort: M** — the engine's signature would need an optional
   assumptions-override dict (keep the current call as the default scenario, add a second
   explicit call for a variant), and the new chart from this round would need a
   multi-series variant.
4. **Confidence-interval / Monte Carlo savings modeling.** Both the simulation engine and
   `executive_summary.estimated_savings_percentage` produce single deterministic point
   figures or a manually-entered min/max — not a modeled confidence band. **Effort: M/L**.
5. **Persona-tailored exports.** The deck's own content already recommends "Build
   Persona-Tailored Dashboards" for Executive/Finance/Engineering audiences
   (`presentation.py` FinOps section, action-recommendation text) but no such differentiated
   export exists — every stakeholder gets the identical deck. **Effort: M**.
6. **Ticketing export of recommendations/roadmap.** See §3.5 — shared with ITSM, written up
   once there since the wiring investigation applies identically to both products.
7. **Formal approval/sign-off workflow.** Only a flat `document_metadata.revisions` text log
   and a `status` string exist; no reviewer states, approvals, or audit trail of who
   approved what — relevant for regulated-industry engagements. **Effort: M**.

### 3.3 ITSM Maturity Assessment — already has

4 domains × 24 practices × 8 scorecard areas with per-level observable-evidence anchors; a
5-orthogonal-dimension scoring model (Governance/Process/People/Automation/Metrics); a
formal Confidence model (High/Medium/Low/Assumed) with uncertainty bands; explicit
benchmark-source attribution; 6-stage service-lifecycle placement; Fragile-Heroics /
Execution-Lag classification rules against 11 separately-tracked operational KPIs; a
capability-vs-KPI correlation engine; a deterministic CIO "Top-10 Questions" generator; a
pre-generation consistency gate (blocks conflicting manual-vs-5D scores, KPI contradictions,
broken recommendation traceability, financial-reconciliation drift) that raises rather than
silently generating something misleading; 6 industry weighting profile presets with
regulatory recommendation text; the simulation engine from §2.2; a ~24-slide deck and a
full Word report; a 3983-line Excel export/import module. Extensive test coverage
specifically proving the zero-fabrication guarantees (e.g. a stripped-baseline test must
make the relevant slide disappear, not render with zeros).

### 3.4 ITSM — backlog (not done this round)

1. **Live ITSM-tool API connector** (ServiceNow, Jira Service Management, Freshservice).
   Confirmed absent by the same method as the FinOps equivalent — only local CSV ingestion
   exists, and platform *names* appear only as free-text questionnaire choices. Same
   priority/effort/security caveats as §3.2 item 1. **Effort: L**.
2. **Automated multi-period snapshot diffing.** *Done (December 2026) for FinOps and ITSM:*
   `process_toolkit/assessment/baselines.py` saves named baselines and compares the current
   assessment with one; the WebClient compares with a previously downloaded JSON, which covers gaps
   longer than a session. Still open: a chart/slide of the differences, and feeding
   `maturity_history` automatically. Original note: `maturity_history` already exists in the
   schema and renders as a trend chart, but it's populated manually/by the LLM — there's no
   tool that saves a dated snapshot of the current assessment and auto-diffs it against the
   prior persisted run for a governed quarterly re-assessment cycle. **Effort: M**. Sketch:
   a new `itsm_maturity/history.py::snapshot_and_diff(data)` that reads the previously
   persisted `itsm_maturity_data.json` (if any) before the new one overwrites it, extracts
   the same fields `extract_maturity_history` already knows how to read, appends a dated
   entry, and returns a structured diff (score deltas per domain/practice) for the caller to
   surface as a new chart/slide.
3. **Structured RACI / process-interaction map.** "RACI" today appears only as example
   evidence text inside a couple of practice rubrics — no RACI data model, chart, or
   cross-practice interaction diagram exists. **Effort: M**.
4. **Formal CAB (Change Advisory Board) maturity sub-model.** CAB is one rubric choice
   inside practice 3.2 only; no dedicated cadence/membership/approval-SLA tracking. Note:
   the separate, non-maturity `itsm_sections.py` pipeline (plain ITSM process documents, not
   this maturity assessment) already has its own CAB-members section that could inform the
   data model here. **Effort: S/M**.
5. **Staff training/certification tracking.** Currently qualitative choice-field text inside
   practice 1.6 only; no structured completion %, certification registry, or skills matrix.
   **Effort: S/M**.
6. **Deeper vendor/supplier governance module.** Supplier/SIAM is a single practice (4.5)
   with aggregate fields; no per-vendor contract/OLA/QBR registry or risk tiering.
   **Effort: M**.
7. **Scored stakeholder survey instrument.** `stakeholder_interviews` captures qualitative
   text only; no statistically-rolled-up CSAT/eNPS-style survey scoring. **Effort: S**.

### 3.5 Shared backlog item — ticketing-export CSV (FinOps + ITSM)

*Partly done (December 2026):* the WebClient's Artefact Browser exports
`actionable_recommendations` as CSV for either backend, built in the browser so no port needs new
wiring. Roadmap items and a server-side or tool-specific export are still open.

Both products' `actionable_recommendations`/`roadmap` are rendered into documents only —
there's no export path into a Jira/ServiceNow/Asana-importable backlog, so turning a
one-time assessment into an operational backlog means manually retyping every
recommendation. This is high-value and was investigated in detail this round but
**deliberately not implemented**, because doing it properly (so the feature is actually
usable through either backend, not a dead-end API only one port exposes) touches a lot of
coordinated surface area. Full investigation, so a future session doesn't have to redo it:

**Core function** (new, pure, shared): a module like
`shared/process_toolkit/src/process_toolkit/docgen/ticketing_export.py` with one function,
e.g. `build_recommendations_ticketing_csv(recommendations: List[Dict], roadmap: Optional[List[Dict]], schema_label: str) -> str`,
returning a generic CSV (Summary, Priority, Effort, Benefit Low, Benefit High, Target
Phase/Timeframe columns) that any of Jira/ServiceNow/Asana's own CSV-import mapping UI can
consume — deliberately generic rather than chasing one vendor's exact proprietary schema,
since those vary a lot and change over time. Both products' `actionable_recommendations`
already share compatible field names (`id`/`priority`/`effort`/`benefit_low_usd`/
`benefit_high_usd` or ITSM's equivalents), so one function serves both.

**Wiring** (the part that makes this genuinely usable, not a half-built dead end) — this
repo's established pattern for "a new generated artifact file the web client can list and
download" touches ALL of the following, confirmed by reading the existing FinOps/ITSM
deck+spreadsheet wiring as a template:

1. `process_toolkit` — the new export function above, callable from both
   `finops/` and `itsm_maturity/` (or from each product's own thin wrapper calling the
   shared function).
2. `process_interface` — a thin wrapper re-exporting a filename constant and materializing
   the artifact, mirroring the existing `project_plan_export.py` wrapper pattern.
3. `samples/MCP/ProcessToolkitServer/server.py` — a new MCP tool exposing the export.
4. **Both ports' generic document-listing machinery** needs a new file-extension case, not
   just a new artifact name — confirmed by reading
   `samples/GCP/ProcessEngineering/process_agents/common/artifact_downloads.py` and
   `samples/Neurosan/ProcessEngineering/coded_tools/common/artifact_downloads.py` (same
   contract, developed in tandem, per that file's own header comment): add a
   `list_output_csvs()` next to the existing `list_output_documents()` /
   `list_output_presentations()` / `list_output_spreadsheets()` (same body shape, just
   filtering `.csv`); include it in whichever web route currently calls
   `list_output_documents() + list_output_presentations() + list_output_spreadsheets()`
   (`GET /artifacts/documents` in each port's `cli.py`); and add a `.csv` entry to
   `download_document`'s `mimetypes_by_ext` dict (currently only `.docx`/`.pptx`/`.xlsx` —
   anything else 404s) in both ports.
5. **GCP + Neurosan agent/instruction wiring** — a new tool/step so an agent actually offers
   to generate this export when asked, mirroring how `export_project_plan` or
   `export_itsm_maturity_spreadsheet` are wired into each port's instructions.
6. **WebClient** — confirmed this needs almost no change: the "Documents" popover
   (`app.js`'s `loadDocumentsPopover`/`downloadDocument`) already lists *whatever* `GET
   /artifacts/documents` returns, generically, by filename+extension. The one required
   change is adding a `.csv` entry to `DOCUMENT_MIME_BY_EXT` in `app.js` (currently only
   `.docx`/`.pptx`/`.xlsx`) so it gets a correct MIME type and doesn't fall back to
   mislabeling it as a Word document.
7. **Tests** at every layer above, following each existing sibling artifact's own test
   coverage as the template (e.g. the PERT/CPM feature plan referenced in this session's own
   history lists the exact equivalent test files for a structurally identical "new generated
   artifact" feature).

**Effort: M** overall — individually small steps, but spread across ~6 files/ports, which is
why it wasn't done in the same pass as the smaller, single-file items in §2.

### 3.6 WebClient — already has

A hand-rolled SSE streaming chat client (not `EventSource`, so auth headers can be sent)
with retry/backoff, turn cancellation, command history recall, a self-contained
markdown-lite renderer, voice input/output, desktop notifications, file attachments
(click-to-pick), full local session history with purge-older-than-3-days; an Agent Network
graph tab, an Artefact Browser (JSON tree viewer across 9 pipeline types), a Diagrams tab
covering 8 distinct diagram kinds (drawio/mxGraph, Visio-sourced flow graphs, Gantt project
plans, server-rendered PERT/CPM PNGs), a Token Usage cost-estimate tab, a Server Logs tab
with credential redaction; full SSO login (Google/GitHub/Microsoft/Outlook, PKCE+CSRF) with
a GDPR/CCPA compliance UI (cookie consent, data export, account deletion); light/dark theme
following OS preference; responsive layout down to ~520px; zero build step or external CDN
dependency.

### 3.7 WebClient — backlog (not done this round)

1. **Drag-and-drop file upload.** Composer only supports click-to-browse today; no
   `dragover`/`drop` handlers exist anywhere in `app.js`. **Effort: S** — self-contained,
   good candidate for a quick follow-up pass.
2. **In-conversation search.** "Search" exists only for the Server Logs tab; no way to find
   text across the current/past transcript. **Effort: M**.
3. **Per-user-scoped local history / multi-tenant isolation at the client layer.** The
   session-history `localStorage` keys are single global keys, not namespaced by the
   authenticated SSO user — on a shared machine, a second logged-in user sees the first
   user's session-history list/snippets client-side even though SSO gates the app itself.
   Worth fixing even though it's not a server-side data leak (SSO still controls what the
   *backend* will do with any given session id) — it's a local-UI information leak between
   two people sharing a browser profile. **Effort: M**.
4. **Command palette / broader keyboard shortcuts.** Only Ctrl/Cmd+B/I and history recall
   (↑/↓) exist today; no shortcut for New Chat, tab switching, or a `Ctrl+K`-style palette.
   **Effort: M**.
5. **Branding/white-label customization.** "Process Architect" name/mark is hardcoded in
   `index.html`; no config surface to retheme for a client-facing consultant deployment
   without editing source. Relevant specifically because this is consultant-facing tooling —
   a consultant presenting this to THEIR client probably doesn't want "Process Architect"
   branding on screen. **Effort: M**.
6. **Conversation branching / regenerate-last-reply.** Only Stop (cancel) and starting a
   brand-new turn exist; no "regenerate" or "edit-and-resend" affordance. **Effort: M**.
7. **Real-time collaboration / multi-device live session continuation.** Explicitly
   out of scope per the WebClient's own README ("Known limitations" — one backend session
   at a time, no server push to other clients); would require a real backend push
   component this static client deliberately avoids today. **Effort: L**, and arguably a
   different architecture decision rather than an incremental feature.

## 4. Why these five and not more

Every backlog item above was sized and scoped during the research pass. The five shipped
this round were chosen because each is independently complete and testable within this one
branch:

- They don't require new cross-service wiring (no new MCP tool, no new agent registration,
  no new artifact-listing route) — §3.5's writeup on the ticketing-export feature is the
  concrete illustration of how much that wiring actually costs once a feature needs it.
- None of them required a product/security decision only the user can make (credential
  storage for a live billing API connector, whose cloud account a connector talks to,
  which CSV schema a specific ticketing tool actually wants).
- Each has a clear, verifiable "done" state with a test that would fail if the feature
  regressed, matching this codebase's own established testing bar.

The backlog is ordered within each section by value-to-a-consulting-engagement first,
effort second — items 1 in §3.2 and §3.4 (live billing/ITSM-tool connectors) are the
single highest-value gap in the whole review, but both are **L** effort and need an
explicit decision about credentials/security scope before any code should be written, so
they're flagged rather than started.
