"""Standalone FastMCP server exposing shared/process_toolkit's document,
diagram, and workbook generation to MCP clients outside the Neuro-San and
ADK ProcessEngineering agent apps -- those two keep calling process_toolkit
in-process through their own coded_tools/process_agents wrappers and never
touch this server at all; this is a separate integration surface for a
third-party consumer.

Run directly for Streamable HTTP (the default -- a standing network
service any MCP client can connect to at http://<host>:<port>/mcp):

    uv run python server.py

Or over stdio, for a client that launches this as a subprocess:

    uv run python server.py --transport stdio

Or over HTTPS, by pointing at a real (or, for local testing, self-signed)
certificate/key pair -- both are required together:

    uv run python server.py --ssl-certfile cert.pem --ssl-keyfile key.pem

PROCESS_TOOLKIT_MCP_SSL_CERTFILE / _SSL_KEYFILE (optional; no default --
plain HTTP unless both are set) are the env-var equivalents of
--ssl-certfile/--ssl-keyfile, for container deployments that mount
certificates at a fixed path rather than passing CLI flags.
PROCESS_TOOLKIT_MCP_SSL_KEYFILE_PASSWORD decrypts an encrypted private key,
if needed.

PROCESS_TOOLKIT_MCP_OUTPUT_DIR (default: "<this dir>/output") sets the
absolute root every generated artifact is written under -- process_toolkit's
own paths.output_dir() otherwise defaults to a *relative*, cwd-dependent
"output", which isn't safe for a server process a caller can launch from
anywhere. PROCESS_TOOLKIT_MCP_HOST / PROCESS_TOOLKIT_MCP_PORT configure the
Streamable HTTP bind address (defaults 0.0.0.0:8765).

PROCESS_TOOLKIT_MCP_RATE_LIMIT_ENABLED (default: "true") / _PER_SECOND
(default: 5.0) / _BURST (default: 10) bound how fast one connecting IP can
call tools under Streamable HTTP -- every tool here can trigger real disk
I/O (writing a .docx/.xlsx), so an unthrottled third-party caller could
otherwise flood the server with generation requests. See
_rate_limit_client_id's own docstring for why this is scoped to tool calls
and keyed by connecting IP rather than any MCP-protocol session concept,
and tests/conftest.py's own comment for why the test suite disables this
entirely for the shared in-memory server.mcp instance every other test in
this project calls through.
"""

import argparse
import base64
import os
from contextlib import contextmanager
from typing import Any, Optional

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_http_request
from fastmcp.server.middleware.middleware import Middleware, MiddlewareContext
from fastmcp.server.middleware.rate_limiting import RateLimitingMiddleware
from process_toolkit import paths
from process_toolkit.portfolio_backlog.portfolio_backlog import (
    load_portfolio_backlog as _load_portfolio_backlog,
    save_portfolio_backlog as _save_portfolio_backlog,
)
from process_toolkit.docgen.edge_inference import generate_clean_diagram
from process_toolkit.docgen.vsdx_export import build_cloudarch_vsdx, build_process_design_vsdx
from process_toolkit.docgen.project_plan_export import (
    PORTFOLIO_BACKLOG_PERT_CPM_FILENAME, PORTFOLIO_BACKLOG_PROJECT_PLAN_FILENAME,
    PROPOSAL_RESPONSE_PERT_CPM_FILENAME, PROPOSAL_RESPONSE_PROJECT_PLAN_FILENAME,
    build_portfolio_backlog_project_plan, build_proposal_response_project_plan,
    parse_mspdi_project,
)
from process_toolkit.itsm.simulation import simulate_itsm_risk_and_coverage as _simulate_itsm_risk_and_coverage
from process_toolkit.assessment.baselines import (
    compare_assessment_to_baseline as _compare_assessment_to_baseline,
    list_assessment_baselines as _list_assessment_baselines,
    save_assessment_baseline as _save_assessment_baseline,
)
from process_toolkit.assessment.confidence_report import (
    build_assessment_confidence_profile as _build_assessment_confidence_profile,
    get_saved_assessment_confidence_report as _get_saved_assessment_confidence_report,
)
from process_toolkit.schema.finops_json import (
    diagnose_finops_missing_fields as _diagnose_finops_missing_fields,
)
from process_toolkit.finops.etl import (
    etl_merge_finops_extractions as _etl_merge_finops_extractions,
    inspect_finops_directory_assets as _inspect_finops_directory_assets,
)
from process_toolkit.finops.validation import (
    suggest_finops_maturity_rating as _suggest_finops_maturity_rating,
    summarize_finops_lens_bottlenecks as _summarize_finops_lens_bottlenecks,
    validate_finops_consistency as _validate_finops_consistency,
)
from process_toolkit.finops.simulation import (
    simulate_finops_savings_and_risk as _simulate_finops_savings_and_risk,
)
from process_toolkit.finops.spreadsheet import (
    export_finops_assessment_spreadsheet as _export_finops_assessment_spreadsheet,
    import_finops_assessment_spreadsheet as _import_finops_assessment_spreadsheet,
)
from process_toolkit.finops.interview import (
    next_finops_assessment_question as _next_finops_assessment_question,
    record_finops_interview_response as _record_finops_interview_response,
)
from process_toolkit.finops.update import (
    update_finops_assessment as _update_finops_assessment,
)
from process_toolkit.schema.itsm_maturity_json import (
    diagnose_itsm_maturity_missing_fields as _diagnose_itsm_maturity_missing_fields,
)
from process_toolkit.itsm_maturity.etl import (
    etl_merge_itsm_maturity_extractions as _etl_merge_itsm_maturity_extractions,
    inspect_itsm_maturity_directory_assets as _inspect_itsm_maturity_directory_assets,
)
from process_toolkit.itsm_maturity.validation import (
    suggest_itsm_maturity_rating as _suggest_itsm_maturity_rating,
    summarize_itsm_dimension_bottlenecks as _summarize_itsm_dimension_bottlenecks,
    validate_itsm_maturity_consistency as _validate_itsm_maturity_consistency,
)
from process_toolkit.itsm_maturity.simulation import (
    simulate_itsm_maturity_impact as _simulate_itsm_maturity_impact,
)
from process_toolkit.itsm_maturity.spreadsheet import (
    export_itsm_maturity_spreadsheet as _export_itsm_maturity_spreadsheet,
    import_itsm_maturity_spreadsheet as _import_itsm_maturity_spreadsheet,
)
from process_toolkit.itsm_maturity.interview import (
    next_itsm_maturity_assessment_question as _next_itsm_maturity_assessment_question,
    record_itsm_maturity_interview_response as _record_itsm_maturity_interview_response,
)
from process_toolkit.itsm_maturity.update import (
    update_itsm_maturity_assessment as _update_itsm_maturity_assessment,
)
from process_toolkit.schema.c2m2_json import (
    diagnose_c2m2_missing_fields as _diagnose_c2m2_missing_fields,
)
from process_toolkit.c2m2.etl import (
    etl_merge_c2m2_extractions as _etl_merge_c2m2_extractions,
    inspect_c2m2_directory_assets as _inspect_c2m2_directory_assets,
)
from process_toolkit.cyber_maturity.validation import (
    CyberMaturityMissingCriticalDataError as _CyberMaturityMissingCriticalDataError,
)
from process_toolkit.c2m2.validation import (
    suggest_c2m2_rating as _suggest_c2m2_rating,
    summarize_c2m2_dimension_bottlenecks as _summarize_c2m2_dimension_bottlenecks,
    validate_c2m2_consistency as _validate_c2m2_consistency,
)
from process_toolkit.c2m2.simulation import (
    simulate_c2m2_impact as _simulate_c2m2_impact,
)
from process_toolkit.c2m2.spreadsheet import (
    export_c2m2_spreadsheet as _export_c2m2_spreadsheet,
    import_c2m2_spreadsheet as _import_c2m2_spreadsheet,
)
from process_toolkit.c2m2.interview import (
    next_c2m2_assessment_question as _next_c2m2_assessment_question,
    record_c2m2_interview_response as _record_c2m2_interview_response,
)
from process_toolkit.c2m2.update import (
    update_c2m2_assessment as _update_c2m2_assessment,
)
from process_toolkit.schema.nist_csf_json import (
    diagnose_nist_csf_missing_fields as _diagnose_nist_csf_missing_fields,
)
from process_toolkit.nist_csf.etl import (
    etl_merge_nist_csf_extractions as _etl_merge_nist_csf_extractions,
    inspect_nist_csf_directory_assets as _inspect_nist_csf_directory_assets,
)
from process_toolkit.nist_csf.validation import (
    suggest_nist_csf_rating as _suggest_nist_csf_rating,
    summarize_nist_csf_dimension_bottlenecks as _summarize_nist_csf_dimension_bottlenecks,
    validate_nist_csf_consistency as _validate_nist_csf_consistency,
)
from process_toolkit.nist_csf.simulation import (
    simulate_nist_csf_impact as _simulate_nist_csf_impact,
)
from process_toolkit.nist_csf.spreadsheet import (
    export_nist_csf_spreadsheet as _export_nist_csf_spreadsheet,
    import_nist_csf_spreadsheet as _import_nist_csf_spreadsheet,
)
from process_toolkit.nist_csf.interview import (
    next_nist_csf_assessment_question as _next_nist_csf_assessment_question,
    record_nist_csf_interview_response as _record_nist_csf_interview_response,
)
from process_toolkit.nist_csf.update import (
    update_nist_csf_assessment as _update_nist_csf_assessment,
)
from process_toolkit.drawio.persistence import load_drawio_xml as _load_drawio_xml, reset_drawio_xml as _reset_drawio_xml
from process_toolkit.cloudarch.simulation import simulate_cloudarch_architecture as _simulate_cloudarch_architecture
from process_toolkit.cloudarch.attack_simulation import simulate_cloudarch_attack as _simulate_cloudarch_attack
from process_toolkit.cloudarch.finops import estimate_cloudarch_finops as _estimate_cloudarch_finops
from process_toolkit.schema.master_json import load_master_json as _load_master_json
from process_toolkit.schema.subprocess_json import save_subprocess_flow as _save_subprocess_flow
from process_toolkit.iac.generation import save_iac_files as _save_iac_files
from process_toolkit.feedback.iteration_feedback import (
    load_iteration_feedback as _load_iteration_feedback,
    save_iteration_feedback as _save_iteration_feedback,
    reset_approval_state as _reset_approval_state,
    reset_feedback_channels as _reset_feedback_channels,
    format_review_status_summary as _format_review_status_summary,
)
from process_toolkit.agentic_web import (
    get_agent_card as _get_agent_card,
    get_agent_manifest as _get_agent_manifest,
    get_all_workflows as _get_all_workflows,
    get_artifact_contract as _get_artifact_contract,
    get_workflow as _get_workflow,
    list_all_artifact_contracts as _list_all_artifact_contracts,
    search_capabilities as _search_capabilities,
    wrap_artifact_envelope as _wrap_artifact_envelope,
)
from process_toolkit.ingestion.image_interpreter import (
    import_image as _import_image,
)

import dispatch

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUTPUT_DIR = os.environ.get("PROCESS_TOOLKIT_MCP_OUTPUT_DIR") or os.path.join(THIS_DIR, "output")
paths.OUTPUT_DIR = os.path.abspath(DEFAULT_OUTPUT_DIR)
os.makedirs(paths.OUTPUT_DIR, exist_ok=True)

# Files process_toolkit itself writes into a session dir that are never a
# generated artifact a caller asked for -- excluded from list_artifacts so
# the catalog only ever shows real outputs.
_NON_ARTIFACT_FILENAMES = {paths.SESSION_META_FILENAME}

mcp = FastMCP("process-toolkit")


def _rate_limit_client_id(context: MiddlewareContext) -> str:
    """Keys the rate limiter by the connecting IP under Streamable HTTP --
    the only transport where multiple distinct, concurrent real clients
    actually exist. fastmcp_context.session_id looked like the right key
    at first, but isn't: confirmed directly (even against a real
    Streamable HTTP connection, not just the in-memory test transport) that
    FastMCP mints a NEW session_id on every single tool call, not once per
    connection -- keying on it would silently rate-limit nothing at all,
    since every call would always look like a brand-new client with a
    full, untouched bucket.

    Under stdio there is exactly one client per server process by
    construction, so the fallback below applies one shared budget for that
    process's whole lifetime -- correct there, not an approximation. The
    same fallback also covers this project's own in-memory test transport
    (get_http_request() has nothing to find), which is why
    tests/conftest.py disables rate limiting entirely for the shared
    server.mcp instance every other test in this project calls through --
    the actual enforcement logic is instead proven in
    tests/test_server_helpers.py against short-lived, dedicated FastMCP
    instances."""
    try:
        request = get_http_request()
    except RuntimeError:
        return "non-http-client"
    return (request.client.host if request.client else None) or "non-http-client"


class ToolCallRateLimitingMiddleware(Middleware):
    """Wraps fastmcp's own RateLimitingMiddleware, but only for tool calls.

    RateLimitingMiddleware's own on_request hook fires for every MCP
    message (initialize, tools/list, discover, ...), not just tools/call --
    throttling administrative traffic the same as the actual, disk-writing
    tool invocations isn't the intent here, so this only implements
    on_call_tool, leaving on_request at the base class's pass-through."""

    def __init__(self, **kwargs: Any) -> None:
        self._delegate = RateLimitingMiddleware(**kwargs)

    async def on_call_tool(self, context: MiddlewareContext, call_next: Any) -> Any:
        return await self._delegate.on_request(context, call_next)


def _rate_limiting_enabled() -> bool:
    return os.environ.get("PROCESS_TOOLKIT_MCP_RATE_LIMIT_ENABLED", "true").strip().lower() not in (
        "0", "false", "no", "off",
    )


if _rate_limiting_enabled():
    mcp.add_middleware(ToolCallRateLimitingMiddleware(
        max_requests_per_second=float(os.environ.get("PROCESS_TOOLKIT_MCP_RATE_LIMIT_PER_SECOND", "5.0")),
        burst_capacity=int(os.environ.get("PROCESS_TOOLKIT_MCP_RATE_LIMIT_BURST", "10")),
        get_client_id=_rate_limit_client_id,
    ))


def _domain_or_error(schema_type: str) -> dispatch.DomainOps:
    canonical = dispatch.resolve_schema_type(schema_type)
    ops = dispatch.DOMAINS.get(canonical)
    if ops is None:
        raise ToolError(
            f"Unknown schema_type '{schema_type}'. Expected one of: {sorted(dispatch.DOMAINS)}."
        )
    return ops


@contextmanager
def _session(session_id: Optional[str]):
    # paths.use_session is itself a @contextmanager -- calling it only
    # builds the generator, it doesn't run sanitize_session_id's check
    # until __enter__ actually executes. A try/except around the call
    # (rather than around entering the `with`) would never catch
    # anything, since __enter__ happens later, inside our own caller's
    # `with _session(...):` statement -- wrapping that entry here is
    # what actually converts the raw ValueError into a ToolError.
    try:
        with paths.use_session(session_id):
            yield
    except ValueError as error:
        raise ToolError(str(error)) from error


def _snapshot_mtimes(directory: str, suffix: str) -> dict[str, float]:
    if not os.path.isdir(directory):
        return {}
    return {
        name: os.path.getmtime(os.path.join(directory, name))
        for name in os.listdir(directory)
        if name.endswith(suffix)
    }


def _new_or_changed(before: dict[str, float], directory: str, suffix: str) -> list[str]:
    after = _snapshot_mtimes(directory, suffix)
    return sorted(name for name, mtime in after.items() if before.get(name) != mtime)


def _encode_file(path: str) -> dict[str, Any]:
    with open(path, "rb") as f:
        content = f.read()
    return {
        "filename": os.path.basename(path),
        "base64": base64.b64encode(content).decode("ascii"),
        "size_bytes": len(content),
    }


def _safe_artifact_path(filename: str) -> str:
    """Mirrors the existing per-port safe_output_file_path's own guard
    (basename-only, then confirm the resolved path is really inside the
    session's output dir) -- duplicated here rather than imported, since
    that helper lives in each port's own coded_tools/process_agents
    package, not in process_toolkit itself, exactly like the two ports
    already duplicate it between each other."""
    base_dir = os.path.abspath(paths.output_dir())
    candidate = os.path.abspath(os.path.join(base_dir, os.path.basename(filename or "")))
    if not filename or not candidate.startswith(base_dir + os.sep):
        raise ToolError(f"No such artifact: {filename!r}")
    if not os.path.isfile(candidate):
        raise ToolError(f"No such artifact: {filename!r}")
    return candidate


@mcp.tool
def list_schema_types() -> list[str]:
    """Lists the schema_type values accepted by every other tool on this
    server (load_template, load_context, validate_json, persist_json,
    generate_document, generate_diagram)."""
    return sorted(dispatch.DOMAINS)


@mcp.tool
def load_template(schema_type: str) -> dict:
    """Returns the blank/example JSON shape for `schema_type`."""
    return _domain_or_error(schema_type).load_template()


@mcp.tool
def load_context(schema_type: str, session_id: Optional[str] = None) -> dict:
    """Returns the current saved JSON for `schema_type` within `session_id`
    (or the bare template if nothing has been persisted yet)."""
    ops = _domain_or_error(schema_type)
    with _session(session_id):
        return ops.load_context()


@mcp.tool
def validate_json(schema_type: str, data: dict) -> dict:
    """Structurally validates `data` against `schema_type`'s schema.
    Returns {"valid": bool, "issues": [...]}. This is a structural check
    only (required fields, stable ids, non-empty acceptance criteria,
    etc.) -- it does not and cannot check whether the content is
    factually correct."""
    ops = _domain_or_error(schema_type)
    return ops.validate(data)


@mcp.tool
def persist_json(schema_type: str, data: dict, session_id: Optional[str] = None) -> dict:
    """Validates then writes `data` as the baseline JSON for `schema_type`
    within `session_id`. For requirements/proposal_response/
    test_specification -- which have no native "persist only if valid"
    step in process_toolkit itself -- this server composes validate_json
    and the domain's own save function at this boundary instead, so every
    schema_type gets the same contract here even though process_toolkit's
    own save_* for those three stays intentionally unvalidated."""
    ops = _domain_or_error(schema_type)
    with _session(session_id):
        message = ops.persist(data)
    return {"message": message, "success": message.startswith("SUCCESS")}


@mcp.tool
def generate_document(
    schema_type: str,
    session_id: Optional[str] = None,
    variant: Optional[str] = None,
    process_name: str = "Process",
) -> dict:
    """Generates the Word document(s) for `schema_type` from its currently
    persisted JSON (call persist_json first). `variant` only matters for
    "design" ("hld"|"lld"|"both") and "enterprise_architecture" ("vision"|"definition"|
    "both") -- ignored for every other schema_type. Returns the produced
    file(s) as base64, since an external MCP client has no shared
    filesystem with this server."""
    _domain_or_error(schema_type)
    with _session(session_id):
        directory = paths.output_dir()
        before = _snapshot_mtimes(directory, ".docx")
        message = dispatch.generate_document_for(schema_type, process_name, variant)
        changed = _new_or_changed(before, directory, ".docx")
        documents = [_encode_file(os.path.join(directory, name)) for name in changed]
    return {"message": message, "documents": documents}


@mcp.tool
def generate_executive_deck(
    schema_type: Optional[str] = None,
    session_id: Optional[str] = None,
    process_name: str = "Process",
) -> dict:
    """Generates an executive-ready PowerPoint presentation deck (.pptx)
    from the session's persisted data (FinOps, Design, Process, Enterprise Architecture, etc.).
    Returns {"message": message, "deck": deck} where deck is {"filename": ..., "base64": ...}
    or None if generation failed."""
    if schema_type:
        _domain_or_error(schema_type)
    with _session(session_id):
        from process_toolkit.finops.validation import FinOpsMissingCriticalDataError
        from process_toolkit.itsm_maturity.validation import ItsmMaturityMissingCriticalDataError

        directory = paths.output_dir()
        before = _snapshot_mtimes(directory, ".pptx")
        try:
            message = dispatch.generate_executive_deck_for(schema_type, process_name)
        except (
            _CyberMaturityMissingCriticalDataError,
            FinOpsMissingCriticalDataError,
            ItsmMaturityMissingCriticalDataError,
        ) as exc:
            return {"message": f"ERROR: {exc}", "deck": None}
        changed = _new_or_changed(before, directory, ".pptx")
        deck = _encode_file(os.path.join(directory, changed[0])) if changed else None
    return {"message": message, "deck": deck}


@mcp.tool
def generate_diagram(schema_type: str, session_id: Optional[str] = None) -> dict:
    """Generates the whole-document flow/architecture diagram for
    `schema_type` (meaningful for "design" and "process" only -- "enterprise_architecture"'s
    and "itsm"'s diagrams are per-section and rendered inline by
    generate_document instead; requirements/proposal_response/
    test_specification have no diagram at all). Returns {"message": ...,
    "diagram": null} rather than fabricating a diagram when the schema_type
    has none."""
    ops = _domain_or_error(schema_type)
    if not ops.has_diagram:
        return {
            "message": f"NOT_APPLICABLE: '{schema_type}' has no whole-document diagram to generate.",
            "diagram": None,
        }
    with _session(session_id):
        directory = paths.output_dir()
        before = _snapshot_mtimes(directory, ".png")
        message = generate_clean_diagram(schema_type)
        changed = _new_or_changed(before, directory, ".png")
        diagram = _encode_file(os.path.join(directory, changed[0])) if changed else None
    return {"message": message, "diagram": diagram}


@mcp.tool
def export_process_design_vsdx(schema_type: str, session_id: Optional[str] = None) -> dict:
    """On-demand Visio (.vsdx) export of the whole-document flow/
    architecture diagram for `schema_type` ("design" or "process" only --
    same has_diagram gate as generate_diagram, since there is nothing to
    export for a schema_type with no whole-document diagram at all).
    Unlike generate_diagram/generate_document, this never runs as part of
    any generate/review pipeline -- it's a standalone action an MCP client
    calls explicitly. Returns {"message": ..., "vsdx": null} when the
    schema_type has no diagram, or when the underlying export itself
    reports an error (its own message, prefixed "ERROR:", is still
    returned either way for the caller to relay)."""
    ops = _domain_or_error(schema_type)
    if not ops.has_diagram:
        return {
            "message": f"NOT_APPLICABLE: '{schema_type}' has no whole-document diagram to export.",
            "vsdx": None,
        }
    with _session(session_id):
        directory = paths.output_dir()
        before = _snapshot_mtimes(directory, ".vsdx")
        message = build_process_design_vsdx(schema_type)
        changed = _new_or_changed(before, directory, ".vsdx")
        vsdx = _encode_file(os.path.join(directory, changed[0])) if changed else None
    return {"message": message, "vsdx": vsdx}


@mcp.tool
def export_cloudarch_vsdx(session_id: Optional[str] = None) -> dict:
    """On-demand Visio (.vsdx) export of the currently saved cloud-
    architecture diagram (load_drawio's own cloudarch_drawio.xml) for
    `session_id`. Standalone -- never runs as part of any cloudarch
    pipeline. Returns {"message": ..., "vsdx": null} when nothing has
    been generated yet, or on export failure (the message itself,
    prefixed "ERROR:", is still returned either way)."""
    with _session(session_id):
        directory = paths.output_dir()
        before = _snapshot_mtimes(directory, ".vsdx")
        message = build_cloudarch_vsdx()
        changed = _new_or_changed(before, directory, ".vsdx")
        vsdx = _encode_file(os.path.join(directory, changed[0])) if changed else None
    return {"message": message, "vsdx": vsdx}


@mcp.tool
def export_project_plan(
    schema_type: str,
    start_date: Optional[str] = None,
    resources: Optional[list[dict[str, Any]]] = None,
    target_duration_weeks: Optional[float] = None,
    holiday_calendar: Optional[str] = None,
    include_phase_gates: Optional[bool] = None,
    session_id: Optional[str] = None,
) -> dict:
    """On-demand Microsoft Project / ProjectLibre interchange-format (MSPDI
    XML) export of an ILLUSTRATIVE project plan, for schema_type
    "portfolio_backlog" or "proposal_response" ONLY -- no other schema_type
    has a project plan at all. Durations are computed at render time only
    (never written back into either saved JSON) since neither schema has a
    real date/duration field. `start_date` (ISO "YYYY-MM-DD") defaults to
    today when omitted. `resources` is an optional list of {"name": str,
    "allocation_percent": number}, rendered as MSPDI Resources/Assignments
    (every resource assigned to every leaf task -- neither source schema has
    any finer-grained role-to-task mapping to assign more precisely than
    that). `holiday_calendar`, if set to "uk", marks real UK bank holidays
    as non-working Calendar Exceptions so the scheduler actually skips them
    (any other value is ignored, not guessed). `target_duration_weeks` is a
    POST-HOC check only -- if the sequenced plan overruns it, a WARNING is
    appended to the message and to the root task's own Notes, never
    silently compressed to force a fit. Never runs as part of either
    domain's own generate/review pipeline -- this is a standalone action an
    MCP client calls explicitly. A PERT/CPM network diagram (same mxGraph/
    draw.io XML format the cloud architecture diagram uses) is always
    generated alongside the project plan -- returned under "pert_cpm".
    Returns {"message": ..., "project_plan": null, "pert_cpm": null} for an
    unsupported schema_type, or when the underlying export itself reports
    an error (its own message, prefixed "ERROR:", is still returned either
    way for the caller to relay)."""
    if schema_type not in ("portfolio_backlog", "proposal_response"):
        return {
            "message": f"NOT_APPLICABLE: '{schema_type}' has no project plan to export.",
            "project_plan": None,
            "pert_cpm": None,
        }
    with _session(session_id):
        directory = paths.output_dir()
        # Empty suffix -- "".endswith("") is always True, so this snapshots
        # EVERY file regardless of extension. Needed because this one call
        # can now write two files of DIFFERENT extensions (the MSPDI
        # project plan, ".xml", and its companion PERT/CPM diagram,
        # ".png") -- a single hardcoded suffix (the previous ".xml") would
        # silently miss whichever file didn't match it.
        before = _snapshot_mtimes(directory, "")
        if schema_type == "portfolio_backlog":
            message = build_portfolio_backlog_project_plan(
                start_date, resources, target_duration_weeks, holiday_calendar, include_phase_gates,
            )
            plan_filename = PORTFOLIO_BACKLOG_PROJECT_PLAN_FILENAME
            pert_cpm_filename = PORTFOLIO_BACKLOG_PERT_CPM_FILENAME
        else:
            message = build_proposal_response_project_plan(
                start_date, resources, target_duration_weeks, holiday_calendar,
            )
            plan_filename = PROPOSAL_RESPONSE_PROJECT_PLAN_FILENAME
            pert_cpm_filename = PROPOSAL_RESPONSE_PERT_CPM_FILENAME
        # Looked up by their own known filenames rather than the previous
        # "take changed[0]" shortcut -- that assumed exactly one file
        # could ever change per call, which broke the moment a second
        # (pert_cpm) file started being written in the same call.
        changed = _new_or_changed(before, directory, "")
        project_plan = _encode_file(os.path.join(directory, plan_filename)) if plan_filename in changed else None
        pert_cpm = _encode_file(os.path.join(directory, pert_cpm_filename)) if pert_cpm_filename in changed else None
    return {"message": message, "project_plan": project_plan, "pert_cpm": pert_cpm}


@mcp.tool
def inspect_project_plan(
    schema_type: str = "portfolio_backlog",
    session_id: Optional[str] = None,
) -> dict:
    """Parses and returns structured quality and schedule metrics for the exported project plan (MSPDI XML).
    `schema_type` is 'portfolio_backlog' or 'proposal_response'.
    Returns structured metrics: start_date, finish_date, total_tasks, summary_tasks, leaf_tasks,
    total_resources, total_assignments, total_cost, and phase breakdown with concurrency info.
    """
    if schema_type not in ("portfolio_backlog", "proposal_response"):
        return {
            "status": "NOT_APPLICABLE",
            "message": f"NOT_APPLICABLE: '{schema_type}' has no project plan to inspect.",
        }
    with _session(session_id):
        directory = paths.output_dir()
        filename = (
            PORTFOLIO_BACKLOG_PROJECT_PLAN_FILENAME
            if schema_type == "portfolio_backlog"
            else PROPOSAL_RESPONSE_PROJECT_PLAN_FILENAME
        )
        plan_path = os.path.join(directory, filename)
        if not os.path.exists(plan_path):
            return {
                "status": "NOT_FOUND",
                "message": f"No exported project plan found at {plan_path}. Run export_project_plan first.",
            }
        parsed = parse_mspdi_project(plan_path)
        if not parsed:
            return {"status": "ERROR", "message": f"Failed to parse MSPDI project plan at {plan_path}."}
        tasks = parsed.get("tasks", [])
        summary_tasks = [t for t in tasks if t.get("is_summary")]
        leaf_tasks = [t for t in tasks if not t.get("is_summary")]
        resources = parsed.get("resources", [])
        assignments = parsed.get("assignments", [])
        phases = [
            {
                "id": st.get("id"),
                "name": st.get("name"),
                "start": st.get("start"),
                "finish": st.get("finish"),
                "duration": st.get("duration"),
            }
            for st in summary_tasks
        ]
        return {
            "status": "OK",
            "plan_path": plan_path,
            "title": parsed.get("title"),
            "start_date": parsed.get("start_date"),
            "finish_date": parsed.get("finish_date"),
            "total_tasks": len(tasks),
            "summary_tasks": len(summary_tasks),
            "leaf_tasks": len(leaf_tasks),
            "total_resources": len(resources),
            "total_assignments": len(assignments),
            "total_cost": parsed.get("total_cost", 0.0),
            "phases": phases,
        }


@mcp.tool
def generate_portfolio_backlog(backlog: dict, session_id: Optional[str] = None) -> dict:
    """Saves `backlog` (the Enterprise Agile Portfolio Backlog JSON shape)
    and renders its Excel workbook in one call -- mirrors
    process_toolkit's own save_portfolio_backlog, which validates and
    renders together rather than as separate steps, unlike every other
    schema_type on this server."""
    with _session(session_id):
        directory = paths.output_dir()
        message = _save_portfolio_backlog(backlog, None)
        workbook = None
        if message.startswith("SUCCESS"):
            for name in os.listdir(directory):
                if name.endswith(".xlsx"):
                    workbook = _encode_file(os.path.join(directory, name))
                    break
    return {"message": message, "workbook": workbook}


@mcp.tool
def load_portfolio_backlog_json(session_id: Optional[str] = None) -> dict:
    """Returns the currently saved Enterprise Agile Portfolio Backlog JSON
    for `session_id` (status "NOT_FOUND" if nothing has been generated
    yet)."""
    with _session(session_id):
        return _load_portfolio_backlog(None)


@mcp.tool
def list_artifacts(session_id: Optional[str] = None) -> list[dict]:
    """Lists every generated artifact currently on disk for `session_id`
    (filename, size_bytes, modified_at), independent of which tool
    produced it."""
    with _session(session_id):
        directory = paths.output_dir()
        entries = []
        for name in sorted(os.listdir(directory)):
            if name in _NON_ARTIFACT_FILENAMES:
                continue
            full_path = os.path.join(directory, name)
            if not os.path.isfile(full_path):
                continue
            entries.append({
                "filename": name,
                "size_bytes": os.path.getsize(full_path),
                "modified_at": os.path.getmtime(full_path),
            })
        return entries


@mcp.tool
def get_artifact(filename: str, session_id: Optional[str] = None) -> dict:
    """Returns one artifact from `session_id`'s output directory as
    base64, by filename as reported by list_artifacts/generate_document/
    generate_diagram/generate_portfolio_backlog."""
    with _session(session_id):
        return _encode_file(_safe_artifact_path(filename))


@mcp.tool
def import_image(
    image_base64: Optional[str] = None,
    image_path: Optional[str] = None,
    filename: str = "image.png",
    target_type: str = "process",
    session_id: Optional[str] = None,
) -> dict:
    """Imports a JPG/PNG process diagram, flowchart, or architecture spec image,
    interprets it with a multimodal model (or OCR fallback), translates it to the
    canonical process, requirements, or cloud architecture Draw.io schema, and persists it for `session_id`.

    Provide either `image_base64` (base64-encoded image data) or `image_path`
    (path on server filesystem).
    `target_type` must be "process", "requirements", or "cloudarch".
    """
    if not image_base64 and not image_path:
        raise ToolError("Either image_base64 or image_path must be provided.")

    target = (target_type or "process").lower().strip()
    if target not in ("process", "requirements", "cloudarch", "architecture", "drawio"):
        raise ToolError(f"Invalid target_type: {target_type!r}. Must be 'process', 'requirements', or 'cloudarch'.")

    with _session(session_id):
        if image_base64:
            import shutil, tempfile
            tmp_dir = tempfile.mkdtemp()
            safe_name = os.path.basename(filename) if filename else "image.png"
            tmp_path = os.path.join(tmp_dir, safe_name)
            data = base64.b64decode(image_base64)
            with open(tmp_path, "wb") as f:
                f.write(data)
            try:
                return _import_image(tmp_path, target_type=target, session_id=session_id)
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)
        else:
            return _import_image(image_path, target_type=target, session_id=session_id)


@mcp.tool
def load_drawio(session_id: Optional[str] = None) -> dict:
    """Returns the currently saved cloud-architecture diagram's XML for
    `session_id` -- {"status": "NOT_FOUND"|"OK"|"ERROR", "xml": str|None}."""
    with _session(session_id):
        return _load_drawio_xml()


@mcp.tool
def reset_drawio(session_id: Optional[str] = None) -> dict:
    """Removes any saved cloud-architecture diagram (plus its concurrency-
    lock/debug-dump siblings) for `session_id`, so a session's first touch
    of the cloudarch subsystem never inherits a diagram a different,
    unrelated session left behind."""
    with _session(session_id):
        _reset_drawio_xml()
    return {"status": "OK"}


@mcp.tool
def simulate_architecture(xml_content: Optional[str] = None, session_id: Optional[str] = None) -> str:
    """Runs the cloud-architecture resilience/scalability/latency
    simulation. `xml_content` defaults to the session's currently saved
    diagram (via load_drawio) when omitted. Returns a JSON-encoded string
    (not a dict) -- matching process_toolkit.cloudarch.simulation's own
    return type exactly, including its own {"error": ...} shape on
    failure (this tool never raises for a missing diagram/bad input)."""
    with _session(session_id):
        return _simulate_cloudarch_architecture(xml_content)


@mcp.tool
def simulate_attack(xml_content: Optional[str] = None, session_id: Optional[str] = None) -> str:
    """Runs the cloud-architecture attack-path simulation (unauthenticated
    access, lateral movement, privilege escalation, data exfiltration,
    credential compromise). Same xml_content/return-shape contract as
    simulate_architecture."""
    with _session(session_id):
        return _simulate_cloudarch_attack(xml_content)


@mcp.tool
def estimate_finops(xml_content: Optional[str] = None, session_id: Optional[str] = None) -> str:
    """Estimates cloud-architecture cost and optimization opportunities.
    Same xml_content/return-shape contract as simulate_architecture."""
    with _session(session_id):
        return _estimate_cloudarch_finops(xml_content)


@mcp.tool
def simulate_itsm_risk(session_id: Optional[str] = None) -> dict:
    """Runs the ITSM structural risk/coverage analysis over the session's
    currently saved itsm_data.json -- role-concentration bottlenecks,
    missing incident escalation paths, SLA entries missing a measurement
    window, configuration items with an outsized blast radius, and
    process areas with no RACI governance entry. Not a timing simulation
    -- itsm_data.json has no duration/date fields to model one from, by
    design."""
    with _session(session_id):
        return _simulate_itsm_risk_and_coverage()


@mcp.tool
def save_assessment_baseline(schema_type: str, label: str = "", session_id: Optional[str] = None) -> dict:
    """Saves a copy of the session's current maturity assessment as a named baseline to
    measure progress against later. `schema_type` is "finops", "itsm_maturity", "c2m2", or "nist_csf"."""
    with _session(session_id):
        return _save_assessment_baseline(dispatch.resolve_schema_type(schema_type), label)


@mcp.tool
def list_assessment_baselines(schema_type: str, session_id: Optional[str] = None) -> dict:
    """Lists the session's saved baselines for "finops", "itsm_maturity", "c2m2", or "nist_csf", newest first."""
    with _session(session_id):
        return _list_assessment_baselines(dispatch.resolve_schema_type(schema_type))


@mcp.tool
def compare_assessment_to_baseline(
    schema_type: str, baseline_id: str = "", session_id: Optional[str] = None
) -> dict:
    """Compares the session's current "finops", "itsm_maturity", "c2m2", or "nist_csf" assessment with a saved
    baseline (by id or label; the most recent if omitted). Returns changes in overall score,
    domain ratings, scored items, KPIs and recommendations, with caveats on comparability."""
    with _session(session_id):
        return _compare_assessment_to_baseline(dispatch.resolve_schema_type(schema_type), baseline_id)


@mcp.tool
def get_assessment_confidence_report(
    schema_type: str, session_id: Optional[str] = None
) -> dict:
    """Returns the saved assessment's confidence level and why, assumptions made during the
    assessment, evidence gaps to close, and the resulting confidence level once closed.
    `schema_type` is "finops", "itsm_maturity", "c2m2", or "nist_csf"."""
    with _session(session_id):
        return _get_saved_assessment_confidence_report(dispatch.resolve_schema_type(schema_type))


@mcp.tool
def build_assessment_confidence_profile(
    schema_type: str, data: Optional[dict] = None
) -> dict:
    """Computes the deterministic confidence, assumptions, and evidence-gaps report for
    a supplied maturity assessment JSON payload."""
    try:
        return _build_assessment_confidence_profile(dispatch.resolve_schema_type(schema_type), data or {})
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool
def diagnose_finops_missing_fields(
    data: Optional[dict] = None, session_id: Optional[str] = None
) -> dict:
    """Diagnoses missing or incomplete domains and fields in a FinOps assessment
    JSON object and returns completion percentage and guided interview questions.
    If `data` is omitted or empty, evaluates the session's currently saved
    finops_data.json."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["finops"].load_context()
        return _diagnose_finops_missing_fields(data)


@mcp.tool
def summarize_finops_lens_bottlenecks(
    data: Optional[dict] = None, session_id: Optional[str] = None
) -> dict:
    """Computes real per-lens (Knowledge/Process/Metrics/Adoption/Automation)
    current vs. target averages from a FinOps assessment's captured
    lens_assessments, identifying the lowest-scoring bottleneck lens and the
    strongest lens. Returns {"has_data": false} if no per-lens scores were
    captured -- callers must report that plainly rather than inventing a
    bottleneck. If `data` is omitted or empty, evaluates the session's
    currently saved finops_data.json."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["finops"].load_context()
        return _summarize_finops_lens_bottlenecks(data)


@mcp.tool
def suggest_finops_maturity_rating(
    data: Optional[dict] = None,
    interview_notes: Optional[str] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Computes an objective suggested FinOps Foundation maturity rating (Crawl / Walk / Run,
    1.0-5.0 scale) from the session's saved partial/full FinOps assessment and/or free-form
    interview notes, comparing objective evidence against subjective self-ratings."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["finops"].load_context()
        return _suggest_finops_maturity_rating(json_content=data, interview_notes=interview_notes)


@mcp.tool
def validate_finops_consistency(
    data: Optional[dict] = None, session_id: Optional[str] = None
) -> dict:
    """Runs the unified deterministic FinOps consistency, financial reconciliation,
    overlapping-savings, evidence-confidence, coverage, and narrative-contradiction
    validation gate against the provided or session-saved finops_data.json."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["finops"].load_context()
        return _validate_finops_consistency(data)


@mcp.tool
def simulate_finops(
    data: Optional[dict] = None,
    session_id: Optional[str] = None,
    assumptions: Optional[dict] = None,
) -> dict:
    """Runs a FinOps financial optimization and savings simulation over the
    session's saved FinOps assessment baseline (or provided `data`), calculating
    rate optimization sensitivity (commitment coverage vs on-demand), workload
    waste reclamation (idle resources and rightsizing), and 12-month spend
    trajectory.

    `assumptions` runs a what-if scenario by overriding any of these percentages (0-100):
    `target_commitment_coverage_pct`,
    `blended_commitment_discount_pct`,
    `compute_pool_share_pct`,
    `workload_recapture_pct`."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["finops"].load_context()
        return _simulate_finops_savings_and_risk(data, assumptions)


@mcp.tool
def export_finops_spreadsheet(
    output_path: Optional[str] = None,
    data: Optional[dict] = None,
    session_id: Optional[str] = None,
    blank_template: bool = False,
) -> str:
    """Exports a structured question/answer spreadsheet (.xlsx) for the FinOps assessment.
    When `blank_template=True` (or when `data` is omitted and no persisted baseline exists),
    emits the full blank questionnaire template. Otherwise validates critical data and
    exports only captured assessment sections.
    Returns the absolute path to the generated spreadsheet."""
    with _session(session_id):
        # An explicit empty dict means "omitted" here too, same as None --
        # otherwise it skips _export_finops_assessment_spreadsheet's own
        # baseline-load fallback and gets validated as real (empty) data.
        return _export_finops_assessment_spreadsheet(
            output_path, data or None, blank_template=blank_template
        )


@mcp.tool
def import_finops_spreadsheet(
    file_path: Optional[str] = None,
    persist: Optional[bool] = True,
    seed_from_baseline: Optional[bool] = True,
    session_id: Optional[str] = None,
) -> dict:
    """Imports a completed FinOps question/answer spreadsheet (.xlsx) and updates
    or populates the session's FinOps assessment JSON state.

    Set `seed_from_baseline` to false for a new assessment, so nothing from the saved one is kept."""
    with _session(session_id):
        return _import_finops_assessment_spreadsheet(
            file_path,
            persist=persist is not False,
            seed_from_baseline=True if seed_from_baseline is None else bool(seed_from_baseline),
        )


@mcp.tool
def inspect_finops_directory_assets(
    directory: str,
    max_chars: int = 150000,
    chunk_max_tokens: int = 30000,
    chunk_overlap_tokens: int = 200,
    max_chunks: int = 20,
    session_id: Optional[str] = None,
) -> dict:
    """Scans a directory of heterogeneous FinOps source assets (.txt, .md, .csv,
    .docx, .pptx, .pdf, .eml, .msg, .xls, .xlsx, .xml, .json, .vsdx, .vsdm, and
    images), pre-parses any populated FinOps questionnaire workbooks, extracts
    deterministic FOCUS/billing CSV hints, and returns token-budgeted chunks for
    multi-asset ETL import."""
    with _session(session_id):
        return _inspect_finops_directory_assets(
            directory=directory,
            max_chars=max_chars,
            chunk_max_tokens=chunk_max_tokens,
            chunk_overlap_tokens=chunk_overlap_tokens,
            max_chunks=max_chunks,
        )


@mcp.tool
def etl_merge_finops_extractions(
    extractions: list[dict],
    source_directory: str = "",
    source_files: Optional[list[str]] = None,
    base_data: Optional[dict] = None,
    persist: Optional[bool] = True,
    expected_chunk_count: Optional[int] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Deterministically ETL-merges 1..N partial FinOps JSON extractions (from
    questionnaire spreadsheets, billing hints, and single-pass or map-reduce chunk
    extractions) into one schema-validated finops_data.json with deduplication,
    conflict reporting, provenance, and zero fabricated uncaptured domains.
    Pass expected_chunk_count (the chunk_count a prior inspect_finops_directory_assets
    call reported) to get a chunk_coverage_warning if fewer extractions were
    merged than chunks actually existed."""
    with _session(session_id):
        return _etl_merge_finops_extractions(
            extractions=extractions,
            source_directory=source_directory,
            source_files=source_files,
            base_data=base_data,
            persist=persist is not False,
            expected_chunk_count=expected_chunk_count,
        )


@mcp.tool
def update_finops_assessment(
    update_request: str,
    field_updates: Optional[dict] = None,
    regenerate_report: Optional[bool] = True,
    regenerate_spreadsheet: Optional[bool] = True,
    spreadsheet_output_path: Optional[str] = None,
    regenerate_deck: Optional[bool] = None,
    capability_updates: Optional[list[dict]] = None,
    lens_updates: Optional[list[dict]] = None,
    findings_to_add: Optional[list[dict]] = None,
    recommendations_to_add: Optional[list[dict]] = None,
    apply_suggested_ratings: bool = False,
    interview_notes: Optional[str] = None,
    exclude_areas: Optional[list[str]] = None,
    include_areas: Optional[list[str]] = None,
    filter_uncovered: bool = False,
    session_id: Optional[str] = None,
) -> dict:
    """Updates the session's existing FinOps assessment baseline from chat interactions
    or structured updates — including KPI metrics, capability scores, 5-Lens ratings
    (0-4 each, auto-totalled 0-20), findings, recommendations, accepted objective ratings,
    scope filters, and capability/domain weighting presets. Re-evaluates maturities and
    regenerates Word report (.docx), PowerPoint deck (.pptx), and Excel workbook (.xlsx)
    in lockstep. capability_updates items are {capability (FinOps Framework name),
    current_score (1-5), target_score, current_situation, recommendation, confidence,
    evidence_source}; one that cannot be matched returns status ERROR and saves nothing."""
    with _session(session_id):
        return _update_finops_assessment(
            update_request=update_request,
            field_updates=field_updates,
            regenerate_report=regenerate_report is not False,
            regenerate_spreadsheet=regenerate_spreadsheet is not False,
            spreadsheet_output_path=spreadsheet_output_path,
            regenerate_deck=regenerate_deck,
            capability_updates=capability_updates,
            lens_updates=lens_updates,
            findings_to_add=findings_to_add,
            recommendations_to_add=recommendations_to_add,
            apply_suggested_ratings=apply_suggested_ratings,
            interview_notes=interview_notes,
            exclude_areas=exclude_areas,
            include_areas=include_areas,
            filter_uncovered=filter_uncovered,
        )


@mcp.tool
def next_finops_assessment_question(
    scope_areas: Optional[list[str]] = None,
    data: Optional[dict] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Returns the single next outstanding FinOps self-assessment question for an
    agent-driven guided SME interview, honoring already-captured fields, optional
    partial scope_areas, 'not_known' flags, and 'not_applicable' exclusions."""
    with _session(session_id):
        return _next_finops_assessment_question(scope_areas=scope_areas, data=data)


@mcp.tool
def record_finops_interview_response(
    step_id: str = "",
    response_status: str = "answered",
    answer_text: str = "",
    field_updates: Optional[dict] = None,
    capability_updates: Optional[list[dict]] = None,
    lens_updates: Optional[list[dict]] = None,
    findings_to_add: Optional[list[dict]] = None,
    scope_areas: Optional[list[str]] = None,
    organization_name: Optional[str] = None,
    finalize_and_generate: bool = False,
    session_id: Optional[str] = None,
) -> dict:
    """Records one turn of a guided FinOps self-assessment interview ('start',
    'answered', 'not_known', 'not_applicable', or 'finalize'), persists the answer
    to finops_data.json without fabricating missing info, and returns the next
    question — or finalizes objective ratings and generates Word/PowerPoint/Excel."""
    with _session(session_id):
        return _record_finops_interview_response(
            step_id=step_id,
            response_status=response_status,
            answer_text=answer_text,
            field_updates=field_updates,
            capability_updates=capability_updates,
            lens_updates=lens_updates,
            findings_to_add=findings_to_add,
            scope_areas=scope_areas,
            organization_name=organization_name,
            finalize_and_generate=finalize_and_generate,
        )

@mcp.tool
def diagnose_itsm_maturity_missing_fields(
    data: Optional[dict] = None, session_id: Optional[str] = None
) -> dict:
    """Diagnoses missing or incomplete domains and fields in a Vendor-Neutral ITSM
    Maturity assessment JSON object and returns completion percentage and guided
    discovery interview questions. Evaluates the session's saved itsm_maturity_data.json
    when `data` is omitted."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["itsm_maturity"].load_context()
        return _diagnose_itsm_maturity_missing_fields(data)


@mcp.tool
def summarize_itsm_dimension_bottlenecks(
    data: Optional[dict] = None, session_id: Optional[str] = None
) -> dict:
    """Computes real per-dimension (Governance & Policy, Process & Workflow,
    People & Culture, Technology & Automation, Metrics & Continual Improvement)
    current vs. target averages from captured dimension_assessments, identifying
    the lowest-scoring bottleneck dimension and strongest dimension."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["itsm_maturity"].load_context()
        return _summarize_itsm_dimension_bottlenecks(data)


@mcp.tool
def suggest_itsm_maturity_rating(
    data: Optional[dict] = None,
    interview_notes: Optional[str] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Computes an objective suggested Vendor-Neutral ITSM Maturity rating (Initial -> Optimizing,
    1.0-5.0 scale) from the session's saved partial/full ITSM maturity assessment and/or free-form
    discovery notes, comparing objective evidence against subjective self-ratings and flagging Fragile Heroics."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["itsm_maturity"].load_context()
        return _suggest_itsm_maturity_rating(json_content=data, interview_notes=interview_notes)


@mcp.tool
def validate_itsm_maturity_consistency(
    data: Optional[dict] = None, session_id: Optional[str] = None
) -> dict:
    """Runs the deterministic Vendor-Neutral ITSM Maturity consistency gate
    (checking 5-dimension derived practice scores, KPI/SLA alignment, foreign-key
    traceability, benefit ranges, and Fragile Heroics rules) against the provided
    or session-saved itsm_maturity_data.json."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["itsm_maturity"].load_context()
        return _validate_itsm_maturity_consistency(data)


@mcp.tool
def simulate_itsm_maturity(
    data: Optional[dict] = None,
    session_id: Optional[str] = None,
    assumptions: Optional[dict] = None,
) -> dict:
    """Runs a 12-month ITSM operational efficiency simulation over the session's
    saved ITSM maturity baseline (or provided `data`), modeling Self-Service
    Deflection, FCR/KCS Shift-Left, Proactive Problem Repeat Reduction, and
    Change Failure Rate Reduction strictly from captured baseline metrics.

    `assumptions` runs a what-if scenario by overriding any of these percentages (0-100):
    `target_self_service_deflection_pct`,
    `target_first_contact_resolution_pct`,
    `target_repeat_incident_pct`,
    `target_change_failure_rate_pct`."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["itsm_maturity"].load_context()
        return _simulate_itsm_maturity_impact(data, assumptions)


@mcp.tool
def export_itsm_maturity_spreadsheet(
    output_path: Optional[str] = None,
    data: Optional[dict] = None,
    session_id: Optional[str] = None,
    blank_template: bool = False,
    exclude_areas: Optional[list[str]] = None,
    include_areas: Optional[list[str]] = None,
) -> str:
    """Exports a bidirectional 13-tab Vendor-Neutral ITSM Maturity Questionnaire
    spreadsheet (.xlsx). Emits the blank template when `blank_template=True`
    (or when no baseline exists), otherwise validates critical data and exports
    captured sections."""
    with _session(session_id):
        return _export_itsm_maturity_spreadsheet(
            output_path,
            data or None,
            blank_template=blank_template,
            exclude_areas=exclude_areas,
            include_areas=include_areas,
        )


@mcp.tool
def import_itsm_maturity_spreadsheet(
    file_path: Optional[str] = None,
    persist: Optional[bool] = True,
    seed_from_baseline: Optional[bool] = True,
    session_id: Optional[str] = None,
) -> dict:
    """Imports a completed Vendor-Neutral ITSM Maturity Questionnaire workbook (.xlsx)
    and updates or populates the session's itsm_maturity_data.json state.

    Set `seed_from_baseline` to false for a new assessment, so nothing from the saved one is kept."""
    with _session(session_id):
        return _import_itsm_maturity_spreadsheet(
            file_path,
            persist=persist is not False,
            seed_from_baseline=True if seed_from_baseline is None else bool(seed_from_baseline),
        )


@mcp.tool
def inspect_itsm_maturity_directory_assets(
    directory: str,
    max_chars: int = 150000,
    chunk_max_tokens: int = 30000,
    chunk_overlap_tokens: int = 200,
    max_chunks: int = 20,
    session_id: Optional[str] = None,
) -> dict:
    """Scans a directory of heterogeneous ITSM source assets (.txt, .md, .csv,
    .docx, .pptx, .pdf, .xls, .xlsx, .json, etc.), pre-parses populated ITSM
    maturity workbooks, extracts deterministic ticket/change telemetry CSV hints
    (FCR, MTTR, CFR, SLA compliance, repeat rate), and returns token-budgeted
    chunks for multi-asset ETL import."""
    with _session(session_id):
        return _inspect_itsm_maturity_directory_assets(
            directory=directory,
            max_chars=max_chars,
            chunk_max_tokens=chunk_max_tokens,
            chunk_overlap_tokens=chunk_overlap_tokens,
            max_chunks=max_chunks,
        )


@mcp.tool
def etl_merge_itsm_maturity_extractions(
    extractions: list[dict],
    source_directory: str = "",
    source_files: Optional[list[str]] = None,
    base_data: Optional[dict] = None,
    persist: Optional[bool] = True,
    expected_chunk_count: Optional[int] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Deterministically ETL-merges 1..N partial ITSM maturity JSON extractions
    into one schema-validated itsm_maturity_data.json with deduplication,
    conflict reporting, provenance, and zero fabricated uncaptured domains."""
    with _session(session_id):
        return _etl_merge_itsm_maturity_extractions(
            extractions=extractions,
            source_directory=source_directory,
            source_files=source_files,
            base_data=base_data,
            persist=persist is not False,
            expected_chunk_count=expected_chunk_count,
        )


@mcp.tool
def update_itsm_maturity_assessment(
    update_request: str,
    field_updates: Optional[dict] = None,
    regenerate_report: Optional[bool] = True,
    regenerate_spreadsheet: Optional[bool] = True,
    spreadsheet_output_path: Optional[str] = None,
    exclude_areas: Optional[list[str]] = None,
    include_areas: Optional[list[str]] = None,
    filter_uncovered: bool = False,
    regenerate_deck: Optional[bool] = None,
    practice_updates: Optional[list[dict]] = None,
    dimension_updates: Optional[list[dict]] = None,
    findings_to_add: Optional[list[dict]] = None,
    recommendations_to_add: Optional[list[dict]] = None,
    interview_updates: Optional[list[dict]] = None,
    apply_suggested_ratings: bool = False,
    interview_notes: Optional[str] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Updates the session's existing ITSM maturity assessment baseline from chat
    interactions or structured updates — including telemetry KPIs, practice assessments
    (scores 1-5), 5-Dimension ratings (0-4 each, auto-totalled 0-20; a score off its scale
    returns status ERROR and saves nothing), findings, recommendations,
    stakeholder interviews, accepted objective ratings, industry weight presets, and
    scope filtering. Re-evaluates derived maturities and regenerates Word report (.docx),
    PowerPoint deck (.pptx), and Excel workbook (.xlsx) in lockstep."""
    with _session(session_id):
        return _update_itsm_maturity_assessment(
            update_request=update_request,
            field_updates=field_updates,
            regenerate_report=regenerate_report is not False,
            regenerate_spreadsheet=regenerate_spreadsheet is not False,
            spreadsheet_output_path=spreadsheet_output_path,
            exclude_areas=exclude_areas,
            include_areas=include_areas,
            filter_uncovered=filter_uncovered,
            regenerate_deck=regenerate_deck,
            practice_updates=practice_updates,
            dimension_updates=dimension_updates,
            findings_to_add=findings_to_add,
            recommendations_to_add=recommendations_to_add,
            interview_updates=interview_updates,
            apply_suggested_ratings=apply_suggested_ratings,
            interview_notes=interview_notes,
        )


@mcp.tool
def next_itsm_maturity_assessment_question(
    scope_areas: Optional[list[str]] = None,
    data: Optional[dict] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Returns the single next outstanding Vendor-Neutral ITSM Maturity
    self-assessment question for an agent-driven guided SME interview, honoring
    already-captured fields, partial scope_areas, 'not_known', and 'not_applicable'."""
    with _session(session_id):
        return _next_itsm_maturity_assessment_question(scope_areas=scope_areas, data=data)


@mcp.tool
def record_itsm_maturity_interview_response(
    step_id: str = "",
    response_status: str = "answered",
    answer_text: str = "",
    field_updates: Optional[dict] = None,
    practice_updates: Optional[list[dict]] = None,
    dimension_updates: Optional[list[dict]] = None,
    findings_to_add: Optional[list[dict]] = None,
    interview_updates: Optional[list[dict]] = None,
    scope_areas: Optional[list[str]] = None,
    organization_name: Optional[str] = None,
    finalize_and_generate: bool = False,
    session_id: Optional[str] = None,
) -> dict:
    """Records one turn of a guided ITSM Maturity self-assessment interview ('start',
    'answered', 'not_known', 'not_applicable', or 'finalize'), persists the answer
    to itsm_maturity_data.json without fabricating missing info, and returns the next
    question — or finalizes objective ratings and generates Word/PowerPoint/Excel."""
    with _session(session_id):
        return _record_itsm_maturity_interview_response(
            step_id=step_id,
            response_status=response_status,
            answer_text=answer_text,
            field_updates=field_updates,
            practice_updates=practice_updates,
            dimension_updates=dimension_updates,
            findings_to_add=findings_to_add,
            interview_updates=interview_updates,
            scope_areas=scope_areas,
            organization_name=organization_name,
            finalize_and_generate=finalize_and_generate,
        )


# ------------------------------------------------------------------ C2M2 v2.1 MCP Tools


@mcp.tool
def diagnose_c2m2_missing_fields(
    data: Optional[dict] = None, session_id: Optional[str] = None
) -> dict:
    """Diagnoses missing or incomplete domains and fields in a C2M2 v2.1 cybersecurity
    maturity assessment JSON object and returns completion percentage and guided discovery questions."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["c2m2"].load_context()
        return _diagnose_c2m2_missing_fields(data)


@mcp.tool
def summarize_c2m2_dimension_bottlenecks(
    data: Optional[dict] = None, session_id: Optional[str] = None
) -> dict:
    """Computes per-dimension averages (0-4 scale) from captured C2M2 dimension_assessments,
    identifying the weakest bottleneck dimension and strongest dimension."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["c2m2"].load_context()
        return _summarize_c2m2_dimension_bottlenecks(data)


@mcp.tool
def suggest_c2m2_rating(
    data: Optional[dict] = None,
    interview_notes: Optional[str] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Computes an objective suggested C2M2 v2.1 rating (MIL0-MIL3, 0.0-3.0 scale) from saved
    assessment data and/or raw discovery notes, flagging Fragile Heroics and Paper Compliance."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["c2m2"].load_context()
        return _suggest_c2m2_rating(json_content=data, interview_notes=interview_notes or "")


@mcp.tool
def validate_c2m2_consistency(
    data: Optional[dict] = None, session_id: Optional[str] = None
) -> dict:
    """Runs the deterministic C2M2 v2.1 consistency, scale-range, and non-endorsement audit."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["c2m2"].load_context()
        return _validate_c2m2_consistency(data)


@mcp.tool
def simulate_c2m2(
    data: Optional[dict] = None,
    session_id: Optional[str] = None,
    assumptions: Optional[dict] = None,
) -> dict:
    """Runs a 12-month cybersecurity risk-reduction & SOC efficiency simulation over the
    session's saved C2M2 assessment baseline (Low/Expected/High ranges, optional what-if assumptions)."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["c2m2"].load_context()
        return _simulate_c2m2_impact(data, assumptions)


@mcp.tool
def export_c2m2_spreadsheet(
    output_path: Optional[str] = None,
    data: Optional[dict] = None,
    session_id: Optional[str] = None,
    blank_template: Optional[bool] = False,
) -> dict:
    """Exports a bidirectional multi-tab C2M2 v2.1 Questionnaire & Scorecard workbook (.xlsx)."""
    with _session(session_id):
        try:
            return _export_c2m2_spreadsheet(
                data=data or None,
                output_path=output_path,
                blank_template=bool(blank_template),
            )
        except _CyberMaturityMissingCriticalDataError as exc:
            return {"status": "ERROR", "error": str(exc)}


@mcp.tool
def import_c2m2_spreadsheet(
    file_path: Optional[str] = None,
    persist: Optional[bool] = True,
    seed_from_baseline: Optional[bool] = True,
    session_id: Optional[str] = None,
) -> dict:
    """Imports a completed C2M2 v2.1 Questionnaire workbook (.xlsx) into c2m2_data.json.

    `file_path` may also be a folder that holds one completed workbook. Set `seed_from_baseline` to
    false for a new assessment, so nothing from the saved one is kept."""
    with _session(session_id):
        return _import_c2m2_spreadsheet(
            file_path=file_path or "",
            persist=True if persist is None else bool(persist),
            seed_from_baseline=True if seed_from_baseline is None else bool(seed_from_baseline),
        )


@mcp.tool
def inspect_c2m2_directory_assets(
    directory: str,
    max_chars: int = 150000,
    chunk_max_tokens: int = 30000,
    chunk_overlap_tokens: int = 200,
    max_chunks: int = 20,
    session_id: Optional[str] = None,
) -> dict:
    """Scans a directory of cybersecurity assets (.docx, .csv, .pptx, .md, .xlsx, .pdf, .json)
    for C2M2 ETL import, extracting empirical security CSV telemetry hints and token-budgeted chunks."""
    with _session(session_id):
        return _inspect_c2m2_directory_assets(
            directory=directory,
            max_chars=max_chars,
            chunk_max_tokens=chunk_max_tokens,
            chunk_overlap_tokens=chunk_overlap_tokens,
            max_chunks=max_chunks,
        )


@mcp.tool
def etl_merge_c2m2_extractions(
    extractions: list[dict],
    source_directory: Optional[str] = None,
    source_files: Optional[list[str]] = None,
    preparsed_xlsx_data: Optional[dict] = None,
    csv_telemetry_hints: Optional[dict] = None,
    base_data: Optional[dict] = None,
    persist: Optional[bool] = True,
    expected_chunk_count: Optional[int] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Deterministically ETL-merges 1..N partial C2M2 extractions + Excel + CSV telemetry hints
    into validated c2m2_data.json with discrepancy flagging and provenance. Extractions may carry
    `practice_responses` rows ({"id": "ASSET-1a", "response": "Largely Implemented", "notes": ...})."""
    with _session(session_id):
        return _etl_merge_c2m2_extractions(
            extractions=extractions,
            source_directory=source_directory or "",
            source_files=source_files,
            preparsed_xlsx_data=preparsed_xlsx_data,
            csv_telemetry_hints=csv_telemetry_hints,
            base_data=base_data,
            persist=True if persist is None else bool(persist),
            expected_chunk_count=expected_chunk_count,
        )


@mcp.tool
def update_c2m2_assessment(
    update_request: Optional[str] = None,
    field_updates: Optional[dict] = None,
    practice_updates: Optional[list[dict]] = None,
    dimension_updates: Optional[list[dict]] = None,
    findings_to_add: Optional[list[dict]] = None,
    recommendations_to_add: Optional[list[dict]] = None,
    interview_updates: Optional[list[dict]] = None,
    apply_suggested_ratings: Optional[bool] = False,
    interview_notes: Optional[str] = None,
    exclude_areas: Optional[list[str]] = None,
    include_areas: Optional[list[str]] = None,
    filter_uncovered: Optional[bool] = False,
    regenerate_report: Optional[bool] = True,
    regenerate_deck: Optional[bool] = True,
    regenerate_spreadsheet: Optional[bool] = True,
    session_id: Optional[str] = None,
) -> dict:
    """Updates the session's saved C2M2 assessment (strictly enforcing 0-3 MIL and 0-4 dimension scales;
    refusing off-scale scores without saving) and regenerates Word/PPTX/Excel in lockstep.

    Individual practices are answered with `field_updates={"practice_responses.ASSET-1a": "Largely Implemented"}`
    (or `{"response": ..., "notes": ...}`; an empty value clears it), or in `update_request` text such as
    "ASSET-1a and ASSET-1b are largely implemented". Responses: Fully, Largely, Partially or Not Implemented.
    They set the objective's MIL and override a typed score, which is reported in `warnings`."""
    with _session(session_id):
        return _update_c2m2_assessment(
            update_request=update_request or "",
            field_updates=field_updates,
            practice_updates=practice_updates,
            dimension_updates=dimension_updates,
            findings_to_add=findings_to_add,
            recommendations_to_add=recommendations_to_add,
            interview_updates=interview_updates,
            apply_suggested_ratings=bool(apply_suggested_ratings),
            interview_notes=interview_notes or "",
            exclude_areas=exclude_areas,
            include_areas=include_areas,
            filter_uncovered=bool(filter_uncovered),
            regenerate_report=True if regenerate_report is None else bool(regenerate_report),
            regenerate_deck=True if regenerate_deck is None else bool(regenerate_deck),
            regenerate_spreadsheet=True if regenerate_spreadsheet is None else bool(regenerate_spreadsheet),
        )


@mcp.tool
def next_c2m2_assessment_question(
    data: Optional[dict] = None,
    scope_areas: Optional[list[str]] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Returns the next outstanding C2M2 v2.1 guided self-assessment question, with the domain's
    individual practices (ID, MIL, summary, saved response) and the response scale."""
    with _session(session_id):
        return _next_c2m2_assessment_question(scope_areas=scope_areas, data=data or None)


@mcp.tool
def record_c2m2_interview_response(
    step_id: Optional[str] = None,
    response_status: Optional[str] = "answered",
    answer_text: Optional[str] = None,
    field_updates: Optional[dict] = None,
    practice_updates: Optional[list[dict]] = None,
    dimension_updates: Optional[list[dict]] = None,
    findings_to_add: Optional[list[dict]] = None,
    interview_updates: Optional[list[dict]] = None,
    scope_areas: Optional[list[str]] = None,
    organization_name: Optional[str] = None,
    finalize_and_generate: Optional[bool] = False,
    session_id: Optional[str] = None,
) -> dict:
    """Records one turn of a guided C2M2 v2.1 SME self-assessment interview. Practice responses may be
    written in `answer_text` ("ASSET-1a: largely implemented") or passed in `field_updates`
    ({"practice_responses.ASSET-1a": "Largely Implemented"})."""
    with _session(session_id):
        return _record_c2m2_interview_response(
            step_id=step_id or "",
            response_status=response_status or "answered",
            answer_text=answer_text or "",
            field_updates=field_updates,
            practice_updates=practice_updates,
            dimension_updates=dimension_updates,
            findings_to_add=findings_to_add,
            interview_updates=interview_updates,
            scope_areas=scope_areas,
            organization_name=organization_name or "",
            finalize_and_generate=bool(finalize_and_generate),
        )


# ------------------------------------------------------------------ NIST CSF 2.0 MCP Tools


@mcp.tool
def diagnose_nist_csf_missing_fields(
    data: Optional[dict] = None, session_id: Optional[str] = None
) -> dict:
    """Diagnoses missing or incomplete functions and fields in a NIST CSF 2.0 assessment JSON
    and returns completion percentage and guided discovery questions."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["nist_csf"].load_context()
        return _diagnose_nist_csf_missing_fields(data)


@mcp.tool
def summarize_nist_csf_dimension_bottlenecks(
    data: Optional[dict] = None, session_id: Optional[str] = None
) -> dict:
    """Computes per-dimension averages (0-4 scale) from captured NIST CSF 2.0 dimension_assessments."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["nist_csf"].load_context()
        return _summarize_nist_csf_dimension_bottlenecks(data)


@mcp.tool
def suggest_nist_csf_rating(
    data: Optional[dict] = None,
    interview_notes: Optional[str] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Computes an objective suggested NIST CSF 2.0 rating (Tier 1-4, 1.0-4.0 scale) from saved
    assessment data and/or raw discovery notes, flagging Fragile Heroics and Paper Compliance."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["nist_csf"].load_context()
        return _suggest_nist_csf_rating(json_content=data, interview_notes=interview_notes or "")


@mcp.tool
def validate_nist_csf_consistency(
    data: Optional[dict] = None, session_id: Optional[str] = None
) -> dict:
    """Runs the deterministic NIST CSF 2.0 consistency, Tier 1-4 scale-range, and non-endorsement audit."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["nist_csf"].load_context()
        return _validate_nist_csf_consistency(data)


@mcp.tool
def simulate_nist_csf(
    data: Optional[dict] = None,
    session_id: Optional[str] = None,
    assumptions: Optional[dict] = None,
) -> dict:
    """Runs a 12-month cybersecurity risk-reduction & SOC efficiency simulation over the
    session's saved NIST CSF 2.0 baseline (Low/Expected/High ranges, optional what-if assumptions)."""
    with _session(session_id):
        if not data:
            data = dispatch.DOMAINS["nist_csf"].load_context()
        return _simulate_nist_csf_impact(data, assumptions)


@mcp.tool
def export_nist_csf_spreadsheet(
    output_path: Optional[str] = None,
    data: Optional[dict] = None,
    session_id: Optional[str] = None,
    blank_template: Optional[bool] = False,
) -> dict:
    """Exports a bidirectional multi-tab NIST CSF 2.0 Questionnaire & Scorecard workbook (.xlsx)."""
    with _session(session_id):
        try:
            return _export_nist_csf_spreadsheet(
                data=data or None,
                output_path=output_path,
                blank_template=bool(blank_template),
            )
        except _CyberMaturityMissingCriticalDataError as exc:
            return {"status": "ERROR", "error": str(exc)}


@mcp.tool
def import_nist_csf_spreadsheet(
    file_path: Optional[str] = None,
    persist: Optional[bool] = True,
    seed_from_baseline: Optional[bool] = True,
    session_id: Optional[str] = None,
) -> dict:
    """Imports a completed NIST CSF 2.0 Questionnaire workbook (.xlsx) into nist_csf_data.json.

    `file_path` may also be a folder that holds one completed workbook. Set `seed_from_baseline` to
    false for a new assessment, so nothing from the saved one is kept."""
    with _session(session_id):
        return _import_nist_csf_spreadsheet(
            file_path=file_path or "",
            persist=True if persist is None else bool(persist),
            seed_from_baseline=True if seed_from_baseline is None else bool(seed_from_baseline),
        )


@mcp.tool
def inspect_nist_csf_directory_assets(
    directory: str,
    max_chars: int = 150000,
    chunk_max_tokens: int = 30000,
    chunk_overlap_tokens: int = 200,
    max_chunks: int = 20,
    session_id: Optional[str] = None,
) -> dict:
    """Scans a directory of cybersecurity assets for NIST CSF 2.0 ETL import, extracting empirical
    security CSV telemetry hints and token-budgeted chunks."""
    with _session(session_id):
        return _inspect_nist_csf_directory_assets(
            directory=directory,
            max_chars=max_chars,
            chunk_max_tokens=chunk_max_tokens,
            chunk_overlap_tokens=chunk_overlap_tokens,
            max_chunks=max_chunks,
        )


@mcp.tool
def etl_merge_nist_csf_extractions(
    extractions: list[dict],
    source_directory: Optional[str] = None,
    source_files: Optional[list[str]] = None,
    preparsed_xlsx_data: Optional[dict] = None,
    csv_telemetry_hints: Optional[dict] = None,
    base_data: Optional[dict] = None,
    persist: Optional[bool] = True,
    expected_chunk_count: Optional[int] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Deterministically ETL-merges 1..N partial NIST CSF 2.0 extractions + Excel + CSV telemetry hints
    into validated nist_csf_data.json with discrepancy flagging and provenance. Extractions may hold
    `subcategory_responses` rows ({"id": "GV.OC-01", "response": "Largely Implemented", "notes": ...})."""
    with _session(session_id):
        return _etl_merge_nist_csf_extractions(
            extractions=extractions,
            source_directory=source_directory or "",
            source_files=source_files,
            preparsed_xlsx_data=preparsed_xlsx_data,
            csv_telemetry_hints=csv_telemetry_hints,
            base_data=base_data,
            persist=True if persist is None else bool(persist),
            expected_chunk_count=expected_chunk_count,
        )


@mcp.tool
def update_nist_csf_assessment(
    update_request: Optional[str] = None,
    field_updates: Optional[dict] = None,
    category_updates: Optional[list[dict]] = None,
    dimension_updates: Optional[list[dict]] = None,
    findings_to_add: Optional[list[dict]] = None,
    recommendations_to_add: Optional[list[dict]] = None,
    interview_updates: Optional[list[dict]] = None,
    apply_suggested_ratings: Optional[bool] = False,
    interview_notes: Optional[str] = None,
    exclude_areas: Optional[list[str]] = None,
    include_areas: Optional[list[str]] = None,
    filter_uncovered: Optional[bool] = False,
    regenerate_report: Optional[bool] = True,
    regenerate_deck: Optional[bool] = True,
    regenerate_spreadsheet: Optional[bool] = True,
    session_id: Optional[str] = None,
) -> dict:
    """Updates the session's saved NIST CSF 2.0 assessment (strictly enforcing 1-4 Tier and 0-4 dimension scales;
    refusing off-scale scores without saving) and regenerates Word/PPTX/Excel in lockstep.

    Individual subcategories are answered with `field_updates={"subcategory_responses.GV.OC-01": "Largely Implemented"}`
    (Fully, Largely, Partially or Not Implemented; an empty value clears one) or in `update_request` text.
    A category is rated once all its subcategories are answered, which overrides a typed score and is reported in `warnings`."""
    with _session(session_id):
        return _update_nist_csf_assessment(
            update_request=update_request or "",
            field_updates=field_updates,
            category_updates=category_updates,
            dimension_updates=dimension_updates,
            findings_to_add=findings_to_add,
            recommendations_to_add=recommendations_to_add,
            interview_updates=interview_updates,
            apply_suggested_ratings=bool(apply_suggested_ratings),
            interview_notes=interview_notes or "",
            exclude_areas=exclude_areas,
            include_areas=include_areas,
            filter_uncovered=bool(filter_uncovered),
            regenerate_report=True if regenerate_report is None else bool(regenerate_report),
            regenerate_deck=True if regenerate_deck is None else bool(regenerate_deck),
            regenerate_spreadsheet=True if regenerate_spreadsheet is None else bool(regenerate_spreadsheet),
        )


@mcp.tool
def next_nist_csf_assessment_question(
    data: Optional[dict] = None,
    scope_areas: Optional[list[str]] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Returns the next outstanding NIST CSF 2.0 guided self-assessment question, with the function's
    individual subcategories (ID, summary, saved response) and the response scale."""
    with _session(session_id):
        return _next_nist_csf_assessment_question(scope_areas=scope_areas, data=data or None)


@mcp.tool
def record_nist_csf_interview_response(
    step_id: Optional[str] = None,
    response_status: Optional[str] = "answered",
    answer_text: Optional[str] = None,
    field_updates: Optional[dict] = None,
    category_updates: Optional[list[dict]] = None,
    dimension_updates: Optional[list[dict]] = None,
    findings_to_add: Optional[list[dict]] = None,
    interview_updates: Optional[list[dict]] = None,
    scope_areas: Optional[list[str]] = None,
    organization_name: Optional[str] = None,
    finalize_and_generate: Optional[bool] = False,
    session_id: Optional[str] = None,
) -> dict:
    """Records one turn of a guided NIST CSF 2.0 SME self-assessment interview. Subcategory responses may be
    written out in `answer_text` ("GV.OC-01: largely implemented") or sent as `field_updates`
    ({"subcategory_responses.GV.OC-01": "Largely Implemented"})."""
    with _session(session_id):
        return _record_nist_csf_interview_response(
            step_id=step_id or "",
            response_status=response_status or "answered",
            answer_text=answer_text or "",
            field_updates=field_updates,
            category_updates=category_updates,
            dimension_updates=dimension_updates,
            findings_to_add=findings_to_add,
            interview_updates=interview_updates,
            scope_areas=scope_areas,
            organization_name=organization_name or "",
            finalize_and_generate=bool(finalize_and_generate),
        )


@mcp.tool
def save_iac(files: dict[str, str], session_id: Optional[str] = None) -> dict:
    """Persists the complete set of Infrastructure-as-Code files
    ({relative_filename: content}) for `session_id`, overwriting any
    previous IaC generation for this session first. Returns
    {sanitized_relative_filename: ...} -- the server-side path itself
    isn't meaningful to a remote caller, so this returns just the
    sanitized filenames (process_interface's own save_iac_files mirrors
    the same content locally too, since it already has it in hand)."""
    with _session(session_id):
        written = _save_iac_files(files)
    return {"files_written": sorted(written.keys())}


@mcp.tool
def load_master_json(schema_type: Optional[str] = None, session_id: Optional[str] = None) -> dict:
    """Generic reader for whichever of design_data.json/process_data.json
    exists for `session_id` -- `schema_type` ("design"|"process") reads
    exactly that file; omitted, it auto-detects by most-recently-modified.
    Equivalent to load_context("design"/"process") when schema_type is
    given explicitly; this tool exists for the auto-detect case only
    load_master_json itself supports."""
    with _session(session_id):
        return _load_master_json(schema_type)


@mcp.tool
def save_subprocess_flow(step_name: str, flow: dict, session_id: Optional[str] = None) -> dict:
    """Persists a generated subprocess flow for one parent-process step
    (output/<session_id>/subprocesses/<safe_name>.json). Returns
    {"status": "OK"|"ERROR", ...} -- never raises for invalid input,
    matching process_toolkit's own contract."""
    with _session(session_id):
        return _save_subprocess_flow(step_name, flow)


@mcp.tool
def load_feedback(reset_data: bool = True, channel: str = "", session_id: Optional[str] = None) -> dict:
    """Reads the named review-feedback mailbox for `session_id`, then
    drains it (unless reset_data=False) so a later, unrelated read never
    sees stale content. channel="" is the single unchanneled mailbox most
    pipelines use; named channels (e.g. "compliance", "simulation") let
    multiple reviewers in the same pipeline keep separate mailboxes."""
    with _session(session_id):
        return _load_iteration_feedback(reset_data=reset_data, channel=channel)


@mcp.tool
def save_feedback(feedback_data: Any, channel: str = "", session_id: Optional[str] = None) -> dict:
    """Normalizes a reviewer's payload, updates the cumulative approval
    state for any approval marker found in it, and writes the mailbox for
    `session_id`/`channel`."""
    with _session(session_id):
        message = _save_iteration_feedback(feedback_data, channel=channel)
    return {"message": message, "success": message.startswith("SUCCESS")}


@mcp.tool
def reset_approval_state(session_id: Optional[str] = None) -> dict:
    """Clears stale approval/stop-counter state left over from an earlier,
    unrelated pipeline run for `session_id`. Call once before a fresh
    generate/review loop starts."""
    with _session(session_id):
        _reset_approval_state()
    return {"status": "OK"}


@mcp.tool
def reset_feedback_channels(session_id: Optional[str] = None) -> dict:
    """Clears every known feedback mailbox for `session_id` left over from
    an earlier, unrelated pipeline run."""
    with _session(session_id):
        _reset_feedback_channels()
    return {"status": "OK"}


@mcp.tool
def review_status_summary(channels: Optional[list[str]] = None, session_id: Optional[str] = None) -> str:
    """Deterministically renders each named channel's CURRENT mailbox
    state (APPROVED, or every open issue's own persisted text) into one
    plain-text summary for `session_id`, without draining any mailbox.
    channels defaults to process_toolkit's own default
    ("compliance", "simulation") when omitted."""
    with _session(session_id):
        if channels is None:
            return _format_review_status_summary()
        return _format_review_status_summary(channels)


@mcp.tool
def get_agent_manifest(base_url: str = "") -> dict:
    """Returns ProcessEngineering's own agent discovery manifest (this project's own
    Agent Discovery API, not an implementation of the external "Open Agentic Web"
    standard)."""
    return _get_agent_manifest(base_url=base_url)


@mcp.tool
def list_agents(
    query: Optional[str] = None,
    category: Optional[str] = None,
    artifact: Optional[str] = None,
    agent_type: Optional[str] = None,
) -> list[dict]:
    """Lists machine-readable Agent Cards for all specialist networks."""
    return _search_capabilities(
        query=query,
        category=category,
        artifact=artifact,
        agent_type=agent_type,
    )


@mcp.tool
def get_agent_card(name: str) -> dict:
    """Returns detailed Agent Card metadata for a specialist agent by name."""
    card = _get_agent_card(name)
    if card is None:
        raise ToolError(f"No agent card found for '{name}'")
    return card


@mcp.tool
def list_workflows() -> list[dict]:
    """Lists all published engineering lifecycle workflows."""
    return _get_all_workflows()


@mcp.tool
def get_workflow(workflow_name: str) -> dict:
    """Returns a specific engineering lifecycle workflow definition."""
    wf = _get_workflow(workflow_name)
    if wf is None:
        raise ToolError(f"No workflow definition found for '{workflow_name}'")
    return wf


@mcp.tool
def list_artifact_contracts() -> list[dict]:
    """Lists all standardized artifact contracts across the platform."""
    return _list_all_artifact_contracts()


@mcp.tool
def get_artifact_contract(artifact_type: str) -> dict:
    """Returns a specific standardized artifact contract schema."""
    contract = _get_artifact_contract(artifact_type)
    if contract is None:
        raise ToolError(f"No artifact contract found for '{artifact_type}'")
    return contract


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transport", choices=["http", "stdio"], default="http")
    parser.add_argument("--host", default=os.environ.get("PROCESS_TOOLKIT_MCP_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PROCESS_TOOLKIT_MCP_PORT", "8765")))
    parser.add_argument(
        "--ssl-certfile", default=os.environ.get("PROCESS_TOOLKIT_MCP_SSL_CERTFILE"),
        help="Serve over HTTPS using this certificate. Requires --ssl-keyfile too.",
    )
    parser.add_argument(
        "--ssl-keyfile", default=os.environ.get("PROCESS_TOOLKIT_MCP_SSL_KEYFILE"),
        help="Private key for --ssl-certfile. Requires --ssl-certfile too.",
    )
    args = parser.parse_args()

    if bool(args.ssl_certfile) != bool(args.ssl_keyfile):
        parser.error("--ssl-certfile and --ssl-keyfile must be given together, not just one.")
    if args.transport == "stdio" and (args.ssl_certfile or args.ssl_keyfile):
        parser.error("--ssl-certfile/--ssl-keyfile only apply to --transport http (stdio has no network socket).")
    return args


def _uvicorn_ssl_config(args: argparse.Namespace) -> dict[str, Any]:
    if not args.ssl_certfile:
        return {}
    config: dict[str, Any] = {"ssl_certfile": args.ssl_certfile, "ssl_keyfile": args.ssl_keyfile}
    keyfile_password = os.environ.get("PROCESS_TOOLKIT_MCP_SSL_KEYFILE_PASSWORD")
    if keyfile_password:
        config["ssl_keyfile_password"] = keyfile_password
    return config


if __name__ == "__main__":
    args = _parse_args()
    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(
            transport="http", host=args.host, port=args.port,
            uvicorn_config=_uvicorn_ssl_config(args),
        )
