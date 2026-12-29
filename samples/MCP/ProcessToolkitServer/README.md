# ProcessToolkitServer

A standalone [FastMCP](https://gofastmcp.com) server that exposes
`shared/process_toolkit`'s document, diagram, and workbook generation to MCP
clients outside this repo's two agent apps (`samples/Neurosan/ProcessEngineering`,
`samples/GCP/ProcessEngineering`).

**This is not used by either of those two agent apps.** They keep calling
`process_toolkit` in-process through their own `coded_tools`/`process_agents`
wrapper code, as before. This server is a separate integration surface for a
third-party MCP client that wants the same document/diagram/workbook
generation without being either of those agent apps.

## What it exposes

`process_toolkit` validates and persists a JSON "baseline" per artifact type,
then renders that baseline into a `.docx`/`.png`/`.xlsx`. This server exposes
that same shape as a small, `schema_type`-parameterized tool set rather than
one tool per domain per operation:

| Tool | Purpose |
| --- | --- |
| `list_schema_types()` | The `schema_type` values every other tool accepts: `c2m2`, `design`, `enterprise_architecture`, `finops`, `itsm`, `itsm_maturity`, `nist_csf`, `process`, `requirements`, `proposal_response`, `test_specification`. |
| `load_template(schema_type)` | The blank/example JSON shape for that domain. |
| `load_context(schema_type, session_id?)` | The currently saved JSON for that domain within a session (or the template, if nothing saved yet). |
| `validate_json(schema_type, data)` | Structural validation only -- `{"valid": bool, "issues": [...]}`. Never checks factual correctness. |
| `persist_json(schema_type, data, session_id?)` | Writes `data` as the domain's baseline. Validates first for `design`/`enterprise_architecture`/`itsm`/`finops`/`itsm_maturity`/`c2m2`/`nist_csf`/`process` (each has a native `persist_final_*` in process_toolkit that does); `requirements`/`proposal_response`/`test_specification` are plain, zero-validation writes, matching process_toolkit's own `save_*` functions exactly (their own docstrings document this as intentional -- an in-progress draft can be saved before it passes `validate_json`'s structural checks). Call `validate_json` separately first if you want to know before persisting. |
| `generate_document(schema_type, session_id?, variant?, process_name?)` | Renders the Word document(s) from the persisted baseline. `variant` matters only for `design` (`"hld"\|"lld"\|"both"`) and `enterprise_architecture` (`"vision"\|"definition"\|"both"`). Returns the produced file(s) as base64. |
| `generate_executive_deck(schema_type?, session_id?, process_name?)` | Generates a professional 16:9 widescreen PowerPoint presentation deck (`.pptx`) with native charts, KPI cards, structured tables, and phased roadmap timeline from the persisted session data (FinOps, Design, Process, Enterprise Architecture, etc.). Returns the produced deck as base64. |
| `generate_diagram(schema_type, session_id?)` | Renders the whole-document flow/architecture diagram -- only meaningful for `design` and `process`. Every other `schema_type` returns `{"diagram": null}` with a `NOT_APPLICABLE` message rather than fabricating one. |
| `export_process_design_vsdx(schema_type, session_id?)` | On-demand Visio (`.vsdx`) export of the whole-document flow/architecture diagram -- same `design`/`process` gate as `generate_diagram`. Never runs as part of any generate/review flow; a standalone action the caller invokes explicitly. Returns the produced file as base64, `null` if `schema_type` has no diagram. |
| `export_cloudarch_vsdx(session_id?)` | On-demand Visio (`.vsdx`) export of the currently saved cloud-architecture diagram (`load_drawio`'s own XML). Returns `{"vsdx": null}` with an `ERROR:`-prefixed message if nothing has been saved yet. |
| `export_project_plan(schema_type, start_date?, resources?, target_duration_weeks?, holiday_calendar?, session_id?)` | On-demand Microsoft Project / ProjectLibre interchange-format (MSPDI XML) export of an illustrative project plan -- `schema_type` must be `"portfolio_backlog"` or `"proposal_response"`, the only two domains with a project plan at all. Durations are computed at render time only (neither schema has a real date/duration field); `start_date` (ISO `"YYYY-MM-DD"`) defaults to today. `resources` is an optional `[{"name": str, "allocation_percent": number}, ...]`, rendered as MSPDI Resources/Assignments (every resource assigned to every leaf task). `holiday_calendar="uk"` marks real UK bank holidays as non-working exceptions so the scheduler skips them. When `target_duration_weeks` is specified, leaf task durations are calibrated against the target working-day window along the DAG longest path, and any residual overrun appends a `WARNING`. A companion PERT/CPM network diagram is generated alongside the project plan and returned under `"pert_cpm"`. |
| `inspect_project_plan(schema_type?, session_id?)` | Parses and returns structured quality and schedule metrics for the exported MSPDI XML project plan (start/finish dates, durations, total/summary/leaf task counts, resource/assignment counts, total cost, and phase breakdown with concurrency info). |
| `generate_portfolio_backlog(backlog, session_id?)` | Saves an Enterprise Agile Portfolio Backlog and renders its Excel workbook in one call (this domain validates and renders together, unlike every other `schema_type`). |
| `load_portfolio_backlog_json(session_id?)` | The currently saved portfolio backlog JSON. |
| `simulate_itsm_risk(session_id?)` | Structural risk/coverage analysis over the currently saved ITSM process document -- role-concentration bottlenecks, missing escalation paths, missing SLA measurement fields, outsized CI blast radius, RACI coverage gaps. Not a timing/cost simulation; the `itsm` schema has no duration/date fields to model one from. |
| `get_assessment_confidence_report(schema_type, session_id?)` / `build_assessment_confidence_profile(schema_type, data?)` | Confidence level and why, assumptions, evidence gaps, and the estimated confidence once they are closed, for the saved `finops`, `itsm_maturity`, `c2m2` or `nist_csf` assessment, or for one passed as `data`. |
| `save_assessment_baseline(schema_type, label?, session_id?)` / `list_assessment_baselines(schema_type, session_id?)` / `compare_assessment_to_baseline(schema_type, baseline_id?, session_id?)` | Saves named copies of a `finops`, `itsm_maturity`, `c2m2`, or `nist_csf` assessment and reports what changed since one was saved (score, domain ratings, KPIs, recommendations), with caveats where the two are not comparable. |
| `diagnose_finops_missing_fields(data?, session_id?)` | Diagnoses missing or incomplete domains and fields in a FinOps assessment JSON object and returns completion percentage and guided interview questions. Evaluates the saved `finops_data.json` if `data` is omitted. |
| `summarize_finops_lens_bottlenecks(data?, session_id?)` | Computes real per-lens averages (Knowledge, Process, Metrics, Adoption, Automation) across captured `lens_assessments`, identifying bottleneck and strongest lenses. |
| `suggest_finops_maturity_rating(data?, interview_notes?, session_id?)` | Computes an evidence-grounded objective suggested FinOps maturity rating (`Crawl` / `Walk` / `Run`, 1.0–5.0) from a partial or complete saved assessment and/or raw interview notes, comparing objective ratings against subjective self-ratings (`Confirmed` / `Likely Over-Rated` / `Likely Under-Rated`) and marking uncovered domains as `Not Rated (Insufficient Evidence)`. |
| `validate_finops_consistency(data?, session_id?)` | Runs the deterministic FinOps consistency, financial reconciliation, overlapping-savings, evidence-confidence, coverage, and narrative-contradiction gate on `finops_data.json`. |
| `simulate_finops(data?, session_id?, assumptions?)` | Runs a 12-month FinOps financial optimization and savings simulation with sequential netting (workload waste recapture first, then commitment coverage gap to 80%). `assumptions` overrides the modelled percentages for a what-if run. |
| `export_finops_spreadsheet(output_path?, data?, blank_template?, session_id?)` / `import_finops_spreadsheet(file_path?, persist?, session_id?)` | Exports or imports the bidirectional 14-tab FinOps discovery, 5-Lens, and weighted maturity Excel workbook (`.xlsx`). |
| `inspect_finops_directory_assets(directory, ...)` / `etl_merge_finops_extractions(extractions, ...)` | Multi-asset FinOps discovery directory inspection (`.xlsx` pre-parse, deterministic FOCUS/billing CSV hints, chunking) and deterministic ETL merge into `finops_data.json`. |
| `update_finops_assessment(update_request, field_updates?, regenerate_report?, regenerate_spreadsheet?, spreadsheet_output_path?, session_id?)` | Applies metric updates and capability/domain weighting presets (`enterprise_default`, `regulated_banking`, `cost_reduction_sprint`, `equal`), regenerating Word report and Excel workbook in lockstep. |
| `diagnose_itsm_maturity_missing_fields(data?, session_id?)` | Diagnoses missing or incomplete domains and fields in a Vendor-Neutral ITSM Maturity assessment (`itsm_maturity_data.json`) and returns completion percentage and guided discovery interview questions. |
| `suggest_itsm_maturity_rating(data?, interview_notes?, session_id?)` | Computes an evidence-grounded objective suggested Vendor-Neutral ITSM maturity rating (`Initial` / `Developing` / `Defined` / `Managed` / `Optimizing`, 1.0–5.0) from 5-Dimension practice assessments and/or raw interview notes, comparing objective vs. subjective ratings, flagging Fragile Heroics and low-confidence areas, and marking uncovered domains as `Not Rated (Insufficient Evidence)`. |
| `validate_itsm_maturity_consistency(data?, session_id?)` | Runs the deterministic Vendor-Neutral ITSM Maturity consistency gate (5-dimension derived scores, KPI/SLA alignment, traceability, benefit ranges, and Fragile Heroics). |
| `summarize_itsm_dimension_bottlenecks(data?, session_id?)` | Computes real per-dimension averages (Governance & Policy, Process & Workflow, People & Culture, Technology & Automation, Metrics & Continual Improvement) across captured `dimension_assessments`. |
| `simulate_itsm_maturity(data?, session_id?, assumptions?)` | Runs a deterministic 12-month ITSM operational efficiency simulation (Self-Service Deflection, FCR/KCS Shift-Left, Proactive Problem Repeat Reduction, Change Failure Rate reduction) strictly from captured baseline metrics. `assumptions` overrides the target percentages for a what-if run. |
| `export_itsm_maturity_spreadsheet(output_path?, data?, blank_template?, session_id?)` / `import_itsm_maturity_spreadsheet(file_path?, persist?, session_id?)` | Exports or imports the bidirectional 13-tab Vendor-Neutral ITSM Maturity discovery & scoring Excel workbook (`.xlsx`). |
| `inspect_itsm_maturity_directory_assets(directory, ...)` / `etl_merge_itsm_maturity_extractions(extractions, ...)` | Multi-asset ITSM discovery directory inspection (literal JSON restore, `.xlsx` pre-parse, deterministic CSV ticket/change telemetry hints, chunking) and deterministic ETL merge into `itsm_maturity_data.json`. |
| `update_itsm_maturity_assessment(update_request, field_updates?, exclude_areas?, include_areas?, filter_uncovered?, regenerate_report?, regenerate_spreadsheet?, session_id?)` | Applies telemetry updates, practice weighting presets (`enterprise_default`, `regulated_banking`, `public_sector`, `healthcare`, `saas_digital_native`, `high_velocity_devops`, `equal`), or scope filtering to omit uncovered/excluded areas, regenerating Word report and Excel workbook in lockstep. |
| `diagnose_c2m2_missing_fields` / `summarize_c2m2_dimension_bottlenecks` / `suggest_c2m2_rating` / `validate_c2m2_consistency` / `simulate_c2m2` / `export_c2m2_spreadsheet` / `import_c2m2_spreadsheet` / `inspect_c2m2_directory_assets` / `etl_merge_c2m2_extractions` / `update_c2m2_assessment` / `next_c2m2_assessment_question` / `record_c2m2_interview_response` | Full 12-tool **C2M2 v2.1** cybersecurity maturity toolset (10 Domains, 43 Objectives, MIL0–MIL3 0.0–3.0 scale, 5-Dimension diagnostics, Fragile Heroics / Paper Compliance detection, multi-asset ETL, guided interviews, risk-reduction simulation with what-if assumptions, and lockstep DOCX/PPTX/XLSX generation). All 356 practices can be answered one by one: `next_c2m2_assessment_question` lists them, and `update_c2m2_assessment` / `record_c2m2_interview_response` save responses, e.g. `field_updates={"practice_responses.ASSET-1a": "Largely Implemented"}`. |
| `diagnose_nist_csf_missing_fields` / `summarize_nist_csf_dimension_bottlenecks` / `suggest_nist_csf_rating` / `validate_nist_csf_consistency` / `simulate_nist_csf` / `export_nist_csf_spreadsheet` / `import_nist_csf_spreadsheet` / `inspect_nist_csf_directory_assets` / `etl_merge_nist_csf_extractions` / `update_nist_csf_assessment` / `next_nist_csf_assessment_question` / `record_nist_csf_interview_response` | Full 12-tool **NIST CSF 2.0** cybersecurity assessment toolset (6 Core Functions, 22 Categories `GV.OC`–`RC.CO`, Implementation Tiers 1–4 1.0–4.0 scale, 5-Dimension diagnostics, Fragile Heroics / Paper Compliance detection, multi-asset ETL, guided interviews, risk-reduction simulation with what-if assumptions, and lockstep DOCX/PPTX/XLSX generation). All 106 subcategories can be answered one by one: `next_nist_csf_assessment_question` lists them, and `update_nist_csf_assessment` / `record_nist_csf_interview_response` save responses, e.g. `{"subcategory_responses.GV.OC-01": "Largely Implemented"}`. |
| `import_image(image_base64?, image_path?, filename?, target_type?, session_id?)` | Imports a JPG/PNG process diagram, flowchart, or architecture spec image, interprets it via multimodal model (or OCR fallback), translates to canonical `process_data.json`, `requirements_summary.json`, or `cloudarch_drawio.xml`, and persists it for `session_id`. `target_type` is `"process"`, `"requirements"`, or `"cloudarch"`. |
| `list_artifacts(session_id?)` | Every generated file currently on disk for a session. |
| `get_artifact(filename, session_id?)` | One artifact, as base64 -- since an external MCP client has no shared filesystem with this server. |

`enterprise_architecture`'s and `itsm`'s diagrams are rendered per-section, inline inside
`generate_document` itself -- there's no single whole-document diagram to ask
for separately, so `generate_diagram("enterprise_architecture"|"itsm", ...)` reports
`NOT_APPLICABLE` rather than an error. Same for
`requirements`/`proposal_response`/`test_specification`, which have no
diagram at all.

### Session isolation

Every stateful tool takes an optional `session_id`. Concurrent callers using
different `session_id` values never see each other's generated files --
internally this wraps each call in `process_toolkit.paths.use_session(...)`,
the same mechanism both agent apps use for their own concurrent chat sessions.
Omitting `session_id` resolves to a single shared `"default"` session.

## Running the server

```bash
uv sync
uv run python server.py                        # Streamable HTTP on http://0.0.0.0:8765/mcp
uv run python server.py --transport stdio       # stdio, for a client that launches this as a subprocess
uv run python server.py --ssl-certfile cert.pem --ssl-keyfile key.pem   # HTTPS -- see below
```

Environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `PROCESS_TOOLKIT_MCP_OUTPUT_DIR` | `<this dir>/output` | Absolute root every generated artifact is written under. |
| `PROCESS_TOOLKIT_MCP_HOST` | `0.0.0.0` | Streamable HTTP bind host. |
| `PROCESS_TOOLKIT_MCP_PORT` | `8765` | Streamable HTTP bind port. |
| `PROCESS_TOOLKIT_MCP_SSL_CERTFILE` / `_SSL_KEYFILE` | unset (plain HTTP) | Env-var equivalents of `--ssl-certfile`/`--ssl-keyfile`, below. |
| `PROCESS_TOOLKIT_MCP_SSL_KEYFILE_PASSWORD` | unset | Decrypts an encrypted private key, if needed. |
| `PROCESS_TOOLKIT_MCP_RATE_LIMIT_ENABLED` | `true` | Set to `false`/`0`/`no`/`off` to disable rate limiting entirely. |
| `PROCESS_TOOLKIT_MCP_RATE_LIMIT_PER_SECOND` | `5.0` | Sustained tool calls/second admitted per connecting IP. |
| `PROCESS_TOOLKIT_MCP_RATE_LIMIT_BURST` | `10` | Burst capacity on top of the sustained rate. |

### HTTPS

`--ssl-certfile`/`--ssl-keyfile` (or their env-var equivalents) terminate TLS
directly in the server process via uvicorn, the same mechanism
`samples/Neurosan/ProcessEngineering`'s own `ns run` relies on for its HTTP
layer. Both flags are required together -- passing just one is a startup
error, not a silent fallback to plain HTTP. They only apply to
`--transport http`; combining them with `--transport stdio` is also a
startup error, since stdio has no network socket to terminate TLS on.

For local testing, generate a self-signed cert (the one-liner
`tests/test_server.py`'s own `_generate_self_signed_cert` helper uses, via
Python's `cryptography` package, works too):

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 1 \
  -keyout key.pem -out cert.pem -subj "/CN=localhost"
uv run python server.py --ssl-certfile cert.pem --ssl-keyfile key.pem
```

For a real deployment, mount a real certificate/key pair into the container
(see the Docker section below) rather than baking one into the image.

### Rate limiting

Every tool here can trigger real disk I/O (writing a `.docx`/`.xlsx`), so an
unthrottled caller could flood the server with generation requests. Tool
calls (only -- `tools/list`/`initialize`/etc. are never throttled) are
rate-limited per connecting IP under Streamable HTTP, using a token-bucket
algorithm ([`fastmcp`'s own `RateLimitingMiddleware`](https://gofastmcp.com),
scoped down to `tools/call` only). Exceeding the limit returns a clean MCP
error ("Rate limit exceeded for client: \<ip\>"), not a crash.

This is IP-keyed, not connection- or session-keyed: FastMCP's own
`session_id` turned out to be minted fresh on every single tool call (even
under a real, already-established Streamable HTTP connection), not once per
connection, so it can't be used to recognize "the same caller" across calls.
Under stdio there's exactly one client per server process by construction,
so the whole process shares one budget there -- correct, not an
approximation, for that transport.

## Docker

The build context must be the **repo root**, not this directory, because
`pyproject.toml`'s `[tool.uv.sources]` entry for `process-toolkit` points
outside it (`../../../shared/process_toolkit`) -- mirrors
`samples/Neurosan/ProcessEngineering`'s own Dockerfile for the same reason.

```bash
# from the repo root
docker build -f samples/MCP/ProcessToolkitServer/Dockerfile -t process-toolkit-mcp .
docker run --rm -p 8765:8765 process-toolkit-mcp
```

The server is then reachable at `http://localhost:8765/mcp`. Mount a volume
over `/app/samples/MCP/ProcessToolkitServer/output` if generated artifacts
need to survive a container restart.

To serve HTTPS from the container, mount a real cert/key pair and point the
env vars at the mounted paths:

```bash
docker run --rm -p 8765:8765 \
  -v /path/to/certs:/certs:ro \
  -e PROCESS_TOOLKIT_MCP_SSL_CERTFILE=/certs/cert.pem \
  -e PROCESS_TOOLKIT_MCP_SSL_KEYFILE=/certs/key.pem \
  process-toolkit-mcp
```

## Connecting from another MCP client

Any MCP client in any language can connect to the Streamable HTTP endpoint
directly:

```
http://<host>:8765/mcp
```

Typical flow: `load_template("enterprise_architecture")` -> fill in the data -> `validate_json`
-> `persist_json` -> `generate_document` -> `get_artifact` for each returned
filename (decode its `base64` field to get the real `.docx`/`.png`/`.xlsx`
bytes).

## Reference client

`client.py` is a small [fastmcp](https://gofastmcp.com) client used to prove
the server works end-to-end -- it is not meant to be the only way to consume
this server, just a worked example and the fixture this project's own
verification runs against.

```bash
uv run python server.py &                      # start the server
uv run python client.py demo                    # runs the Enterprise Architecture vision-document flow above
                                                 # against http://127.0.0.1:8765/mcp
uv run python client.py demo --stdio            # same demo, launching the server over stdio instead
```

The demo writes the generated `.docx` into `demo_downloads/` so you can open
it and confirm it's a real, non-empty document.

## Tests

```bash
uv run pytest
```

Five test files covering unit, helper, dispatch, MCP protocol, and domain tool integration:

| File | Level | Covers |
| --- | --- | --- |
| `tests/test_server.py` | Integration (real MCP protocol) | Every tool called through `fastmcp.Client`'s in-memory transport, plus tests that start the server with `transport="http"` on an ephemeral port and connect over a real Streamable HTTP socket (both plain and TLS, the latter against a locally-generated self-signed cert) -- proving the network path itself works, not just the tool functions in isolation. |
| `tests/test_server_helpers.py` | Unit | `server.py`'s internal helpers (`_domain_or_error`, `_session`, `_snapshot_mtimes`/`_new_or_changed`, `_encode_file`, `_safe_artifact_path`, `_rate_limit_client_id`, `_rate_limiting_enabled`, `_parse_args`'s SSL-flag validation, `_uvicorn_ssl_config`) called directly as plain Python functions, plus the `ToolCallRateLimitingMiddleware` class exercised against short-lived, dedicated FastMCP instances (never the shared `server.mcp` singleton -- see `tests/conftest.py`'s own comment for why). |
| `tests/test_dispatch.py` | Unit | `dispatch.py`'s `DOMAINS` table (every domain has the right callables, variant-kwarg/diagram flags match reality) and the `_validate_then_save`/`generate_document_for` composition helpers, using stub validate/save functions rather than real domain logic. |
| `tests/test_new_tools.py` | Integration (domain tools) | FinOps, Vendor-Neutral ITSM Maturity, objective maturity rating (`suggest_*_maturity_rating`), consistency gates (`validate_*_consistency`), Visio/MSPDI export, image import, and Agentic Web discovery tools. |
| `tests/test_cyber_maturity_tools.py` | Integration (C2M2 & NIST CSF 2.0 MCP tools) | All 24 C2M2 v2.1 and NIST CSF 2.0 MCP tools, `data={}`/missing-baseline error handling, null-argument schema tolerance, baselines, Word reports, and executive decks over `fastmcp.Client`. |

The unit layer caught a real bug during development: `_session`'s
`try/except` originally wrapped the *call* to `paths.use_session(session_id)`
rather than its `__enter__` -- since `use_session` is itself a
`@contextmanager`, calling it only builds the generator, so
`sanitize_session_id`'s validation (which runs on `__enter__`) raised a raw
`ValueError` straight through the MCP boundary instead of a clean
`ToolError`. `tests/test_server_helpers.py::TestSession::test_an_unsafe_session_id_raises_a_tool_error_not_a_raw_value_error`
caught it; `tests/test_server.py`'s matching regression test proves the fix
holds through the real tool-call path too.

## Trademark & Non-Affiliation Notice

This MCP server is an independent, MIT-licensed open-source integration layer.
All referenced third-party frameworks, standards, and trademarks—including **ITIL®**
(PeopleCert / AXELOS Limited), **ISO®** (International Organization for Standardization),
**TOGAF®** (The Open Group), **FinOps®** (FinOps Foundation / The Linux Foundation),
**SAFe®** (Scaled Agile, Inc.), **KCS®** (Consortium for Service Innovation), **C2M2**
(U.S. Department of Energy / CESER & Carnegie Mellon University SEI), and **NIST CSF 2.0**
(National Institute of Standards and Technology)—remain
the property of their respective owners. This server and its generated outputs are not
affiliated with, endorsed by, sponsored by, or certified by any of these organizations.
See [THIRD_PARTY_NOTICES.md](../../../THIRD_PARTY_NOTICES.md) for full notices.
