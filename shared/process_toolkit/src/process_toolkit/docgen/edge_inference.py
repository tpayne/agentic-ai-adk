"""Infers a process (or design-document) flow diagram's nodes/edges from
the normalized JSON on disk and renders it as a PNG. Ported near-verbatim
from the ADK sample's process_agents/common/edge_inference_agent.py --
pure networkx/matplotlib, no ADK dependency, no LLM call.

The design-document branch (_infer_edges_from_design_json) has no caller
in this port yet -- no design-document pipeline writes design_data.json
(see the project README's "Remaining work") -- but is ported anyway since
it's pure and self-contained, and detect_schema_type_from_disk's dispatch
already needs to know about both files to stay future-proof for when that
pipeline lands.
"""

import os
import json
import logging
from typing import List, Tuple, Any, Dict

import matplotlib as mpl
# Runs inside asyncio.to_thread (every CodedTool.invoke does), i.e. a
# background thread -- matplotlib's default interactive GUI backend requires
# the main thread and warns the moment pyplot is used from anywhere else.
# This module only ever calls plt.savefig(), never plt.show(), so the
# non-interactive "Agg" backend is strictly correct, not a workaround. Must
# be set before pyplot is imported (backend is selected at import time).
mpl.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import networkx as nx  # noqa: E402
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch

from process_toolkit import paths
from process_toolkit.docgen.diagram_style import add_fitted_text, fit_title
from process_toolkit.filenames import safe_filename_component
from process_toolkit.schema.process_json import (
    PROCESS_JSON_FILENAME,
    DESIGN_JSON_FILENAME,
    detect_schema_type_from_disk,
)

logger = logging.getLogger("ProcessArchitect.EdgeInference")


# ============================================================
#  JSON LOADING (GENERIC)
# ============================================================

def _load_process_json() -> dict | None:
    path = paths.output_path(PROCESS_JSON_FILENAME)
    try:
        if not os.path.exists(path):
            logger.error(f"Process JSON not found at {path}")
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        logger.exception("Failed to load process JSON")
        return None


def _load_design_json() -> dict | None:
    path = paths.output_path(DESIGN_JSON_FILENAME)
    try:
        if not os.path.exists(path):
            logger.error(f"Design document JSON not found at {path}")
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        logger.exception("Failed to load design document JSON")
        return None


# ============================================================
#  STEP ORDERING (GENERIC)
# ============================================================

def _order_steps(steps: list[dict]) -> list[dict]:
    """
    Priority: 1) step_number (numeric) 2) step_id 3) step 4) original order.
    """
    if not steps:
        return []

    if any("step_number" in s for s in steps):
        with_num = [s for s in steps if isinstance(s.get("step_number"), (int, float))]
        without_num = [s for s in steps if not isinstance(s.get("step_number"), (int, float))]
        with_num_sorted = sorted(with_num, key=lambda s: s["step_number"])
        return with_num_sorted + without_num

    def _parse_id(val: Any) -> float:
        try:
            return float(val)
        except Exception:
            return float("inf")

    if any("step_id" in s for s in steps):
        return sorted(steps, key=lambda s: _parse_id(s.get("step_id")))

    if any("step" in s for s in steps):
        with_step = [s for s in steps if isinstance(s.get("step"), (int, float))]
        without_step = [s for s in steps if not isinstance(s.get("step"), (int, float))]
        with_step_sorted = sorted(with_step, key=lambda s: s["step"])
        return with_step_sorted + without_step

    return steps


# ============================================================
#  SWIMLANE HELPERS
# ============================================================

def _get_lane(step: dict) -> str:
    lane = (
        step.get("lane")
        or step.get("responsible_party")
        or step.get("responsibleRole")
        or "Process"
    )
    if isinstance(lane, str) and lane.strip():
        return lane.strip()
    return "Process"


def _normalize_node_label(name: str) -> str:
    return name.strip()


# ============================================================
#  LABEL ENRICHMENT
# ============================================================

def _extract_step_metrics(step: dict) -> List[str]:
    """Extract up to 1 metric name from a step-level metrics structure."""
    metrics = step.get("metrics")
    if not metrics:
        return []

    names: List[str] = []
    if isinstance(metrics, dict):
        names = list(metrics.keys())
    elif isinstance(metrics, list):
        for m in metrics:
            if isinstance(m, str):
                names.append(m)
            elif isinstance(m, dict):
                n = m.get("name") or m.get("metric_name")
                if isinstance(n, str) and n.strip():
                    names.append(n.strip())

    seen = set()
    deduped = []
    for n in names:
        if n not in seen:
            seen.add(n)
            deduped.append(n)
    return deduped[:1]


def _build_enriched_label(base_name: str, step: dict) -> str:
    lines = [base_name]

    duration = step.get("estimated_duration") or step.get("duration")
    if isinstance(duration, str) and duration.strip():
        lines.append(f"Duration: {duration.strip()}")

    metric_names = _extract_step_metrics(step)
    if metric_names:
        lines.append(f"Metric: {metric_names[0]}")

    return "\n".join(lines)


def _build_enriched_component_label(base_name: str, component: dict) -> str:
    lines = [base_name]

    owner = component.get("owner")
    if isinstance(owner, str) and owner.strip():
        lines.append(f"Owner: {owner.strip()}")

    tech_stack = component.get("technology_stack")
    if isinstance(tech_stack, list) and tech_stack:
        first = next((t for t in tech_stack if isinstance(t, str) and t.strip()), None)
        if first:
            lines.append(f"Tech: {first.strip()}")

    return "\n".join(lines)


# ============================================================
#  DEPENDENCY RESOLUTION (GENERIC)
# ============================================================

def _build_id_index(steps: list[dict]) -> Dict[str, dict]:
    index: Dict[str, dict] = {}
    for s in steps:
        if not isinstance(s, dict):
            continue

        if "step_number" in s:
            index[f"step_number:{s.get('step_number')}"] = s
        if "step_id" in s:
            index[f"step_id:{s.get('step_id')}"] = s
        if "step" in s:
            index[f"step:{s.get('step')}"] = s

        name = s.get("step_name") or s.get("name")
        if isinstance(name, str) and name.strip():
            index[f"step_name:{name.strip()}"] = s

    return index


def _resolve_dependency(dep: Any, index: Dict[str, dict]) -> dict | None:
    keys = [f"step_number:{dep}", f"step_id:{dep}", f"step:{dep}"]
    if isinstance(dep, str) and dep.strip():
        keys.append(f"step_name:{dep.strip()}")
    for k in keys:
        if k in index:
            return index[k]
    return None


# ============================================================
#  EDGE INFERENCE -- PROCESS SCHEMA (GENERIC + HARD FALLBACK)
# ============================================================

def _infer_edges_from_process_json() -> Tuple[str | None, List[Tuple[str, str]], Dict[str, str], Dict[str, str]]:
    """Infer, from process_data.json: process_name, edges (linear +
    branching), lane_map, label_map. ALWAYS returns at least one edge."""
    data = _load_process_json()
    if not data or not isinstance(data, dict):
        logger.debug("No valid process JSON; using fallback Start->End")
        return "process", [("Start", "End")], {"Start": "Process", "End": "Process"}, {"Start": "Start", "End": "End"}

    process_name = data.get("process_name") or "process"

    raw_steps = data.get("process_steps") or []
    if not isinstance(raw_steps, list):
        logger.debug("process_steps is not a list; using fallback Start->End")
        return process_name, [("Start", "End")], {"Start": "Process", "End": "Process"}, {"Start": "Start", "End": "End"}

    valid_steps: List[dict] = []
    for s in raw_steps:
        if isinstance(s, dict):
            name = s.get("step_name") or s.get("name")
            if isinstance(name, str) and name.strip():
                valid_steps.append(s)
        elif isinstance(s, str) and s.strip():
            valid_steps.append({"name": s.strip()})

    if not valid_steps:
        logger.debug("No valid steps inferred; using fallback Start->End")
        return process_name, [("Start", "End")], {"Start": "Process", "End": "Process"}, {"Start": "Start", "End": "End"}

    ordered_steps = _order_steps(valid_steps)

    node_labels: List[str] = []
    lane_map: Dict[str, str] = {}
    label_map: Dict[str, str] = {}
    for s in ordered_steps:
        raw_name = s.get("step_name") or s.get("name")
        if not isinstance(raw_name, str):
            continue
        base_label = _normalize_node_label(raw_name)
        if not base_label:
            continue
        if base_label not in node_labels:
            node_labels.append(base_label)
        lane_map[base_label] = _get_lane(s)
        label_map[base_label] = _build_enriched_label(base_label, s)

    edges: List[Tuple[str, str]] = []
    if len(node_labels) == 1:
        only = node_labels[0]
        edges = [("Start", only), (only, "End")]
        lane_map["Start"] = "Process"
        lane_map["End"] = "Process"
        label_map.setdefault("Start", "Start")
        label_map.setdefault("End", "End")
    else:
        for i in range(len(node_labels) - 1):
            edges.append((node_labels[i], node_labels[i + 1]))

    id_index = _build_id_index(ordered_steps)
    for s in ordered_steps:
        this_name = s.get("step_name") or s.get("name")
        if not isinstance(this_name, str) or not this_name.strip():
            continue
        this_label = _normalize_node_label(this_name)

        deps = s.get("dependencies") or []
        if not isinstance(deps, list):
            continue

        for dep in deps:
            pred = _resolve_dependency(dep, id_index)
            if not pred:
                continue
            pred_name = pred.get("step_name") or pred.get("name")
            if not isinstance(pred_name, str) or not pred_name.strip():
                continue
            pred_label = _normalize_node_label(pred_name)
            if pred_label != this_label:
                edge = (pred_label, this_label)
                if edge not in edges:
                    edges.append(edge)

    if not edges:
        logger.debug("No edges inferred; using fallback Start->End")
        edges = [("Start", "End")]
        lane_map["Start"] = "Process"
        lane_map["End"] = "Process"
        label_map.setdefault("Start", "Start")
        label_map.setdefault("End", "End")

    return process_name, edges, lane_map, label_map


# ============================================================
#  EDGE INFERENCE -- DESIGN DOCUMENT SCHEMA (GENERIC + HARD FALLBACK)
# ============================================================

def _infer_edges_from_design_json() -> Tuple[str | None, List[Tuple[str, str]], Dict[str, str], Dict[str, str]]:
    """Infer, from design_data.json: doc_name, edges (integration_points +
    component dependencies + sequence flows), lane_map, label_map. ALWAYS
    returns at least one edge."""
    data = _load_design_json()
    if not data or not isinstance(data, dict):
        logger.debug("No valid design document JSON; using fallback Start->End")
        return "design", [("Start", "End")], {"Start": "Component", "End": "Component"}, {"Start": "Start", "End": "End"}

    metadata = data.get("document_metadata") or {}
    doc_name = None
    if isinstance(metadata, dict):
        doc_name = metadata.get("title") or metadata.get("system_name")
    doc_name = doc_name or "design"

    hld = data.get("high_level_design") or {}
    lld = data.get("low_level_design") or {}

    raw_components = []
    integration_points = []
    if isinstance(hld, dict) and isinstance(hld.get("components"), list) and hld.get("components"):
        raw_components = hld.get("components")
        if isinstance(hld.get("integration_points"), list):
            integration_points = hld.get("integration_points")
    elif isinstance(lld, dict) and isinstance(lld.get("components"), list):
        raw_components = lld.get("components")

    if not isinstance(raw_components, list):
        raw_components = []

    valid_components: List[dict] = []
    for c in raw_components:
        if isinstance(c, dict):
            name = c.get("component_name")
            if isinstance(name, str) and name.strip():
                valid_components.append(c)
        elif isinstance(c, str) and c.strip():
            valid_components.append({"component_name": c.strip()})

    if not valid_components:
        logger.debug("No valid design components inferred; using fallback Start->End")
        return doc_name, [("Start", "End")], {"Start": "Component", "End": "Component"}, {"Start": "Start", "End": "End"}

    node_names: List[str] = []
    lane_map: Dict[str, str] = {}
    label_map: Dict[str, str] = {}
    for c in valid_components:
        raw_name = c.get("component_name")
        if not isinstance(raw_name, str):
            continue
        base_name = _normalize_node_label(raw_name)
        if not base_name:
            continue
        if base_name not in node_names:
            node_names.append(base_name)
        owner = c.get("owner")
        lane_map[base_name] = owner.strip() if isinstance(owner, str) and owner.strip() else "Component"
        label_map[base_name] = _build_enriched_component_label(base_name, c)

    edges: List[Tuple[str, str]] = []

    if isinstance(integration_points, list):
        for ip in integration_points:
            if not isinstance(ip, dict):
                continue
            # "source"/"target" are the schema-correct keys (see design.hocon's
            # "EXACT FIELD SHAPES"), but the design agent has been observed
            # inventing "source_component"/"target_component" by analogy with
            # component_name -- accepted here as a fallback so an already-
            # generated document with the wrong keys still gets a correct
            # diagram instead of silently dropping the edge, the same
            # defensive reasoning as the prose-steps fallback in
            # generate_uml_diagram.
            source = ip.get("source") or ip.get("source_component")
            target = ip.get("target") or ip.get("target_component")
            if not (isinstance(source, str) and source.strip() and isinstance(target, str) and target.strip()):
                continue
            source_label = _normalize_node_label(source)
            target_label = _normalize_node_label(target)
            if source_label in node_names and target_label in node_names and source_label != target_label:
                edge = (source_label, target_label)
                if edge not in edges:
                    edges.append(edge)

    for c in valid_components:
        this_name = c.get("component_name")
        if not isinstance(this_name, str) or not this_name.strip():
            continue
        this_label = _normalize_node_label(this_name)

        deps = c.get("dependencies") or []
        if not isinstance(deps, list):
            continue

        for dep in deps:
            if not isinstance(dep, str) or not dep.strip():
                continue
            dep_label = _normalize_node_label(dep)
            if dep_label in node_names and dep_label != this_label:
                edge = (dep_label, this_label)
                if edge not in edges:
                    edges.append(edge)

    if not edges:
        sequence_flows = lld.get("detailed_sequence_flows") if isinstance(lld, dict) else None
        if isinstance(sequence_flows, list):
            for flow in sequence_flows:
                if not isinstance(flow, dict):
                    continue
                steps = flow.get("steps")
                if not isinstance(steps, list):
                    continue
                ordered_steps = sorted(
                    (s for s in steps if isinstance(s, dict)),
                    key=lambda s: s.get("step_number") if isinstance(s.get("step_number"), (int, float)) else 0,
                )
                for step in ordered_steps:
                    source = step.get("from_participant")
                    target = step.get("to_participant")
                    if not (isinstance(source, str) and source.strip() and isinstance(target, str) and target.strip()):
                        continue
                    source_label = _normalize_node_label(source)
                    target_label = _normalize_node_label(target)
                    if source_label in node_names and target_label in node_names and source_label != target_label:
                        edge = (source_label, target_label)
                        if edge not in edges:
                            edges.append(edge)

    if not edges:
        if len(node_names) == 1:
            only = node_names[0]
            edges = [("Start", only), (only, "End")]
            lane_map["Start"] = "Component"
            lane_map["End"] = "Component"
            label_map.setdefault("Start", "Start")
            label_map.setdefault("End", "End")
        else:
            logger.debug(
                "No integration_points/dependencies/sequence_flows inferred between %d "
                "components; falling back to declaration-order chain", len(node_names)
            )
            for i in range(len(node_names) - 1):
                edges.append((node_names[i], node_names[i + 1]))

    if not edges:
        logger.debug("No edges inferred; using fallback Start->End")
        edges = [("Start", "End")]
        lane_map["Start"] = "Component"
        lane_map["End"] = "Component"
        label_map.setdefault("Start", "Start")
        label_map.setdefault("End", "End")

    return doc_name, edges, lane_map, label_map


# ============================================================
#  EDGE INFERENCE -- DISPATCHER (BOTH SCHEMAS)
# ============================================================

def _infer_edges_from_json(schema_type: str | None = None) -> Tuple[str | None, List[Tuple[str, str]], Dict[str, str], Dict[str, str]]:
    """Schema-aware dispatcher: picks between the process-schema and
    design-document-schema edge inference logic.

    schema_type: pass "process"/"design" whenever the caller already knows
    which document it's rendering for (every real caller does -- see
    generate_clean_diagram's own docstring for why this matters). Only
    omit it to fall back to detect_schema_type_from_disk(), which picks a
    FIXED preference (always "process") whenever both process_data.json
    and design_data.json exist -- not a real disambiguation, just a
    last-resort guess for callers with no other signal."""
    resolved = schema_type or detect_schema_type_from_disk()
    if resolved == "design":
        return _infer_edges_from_design_json()
    return _infer_edges_from_process_json()


# ============================================================
#  DIAGRAM GENERATION (ALWAYS PRODUCES SOMETHING, BOTH SCHEMAS)
# ============================================================

def generate_clean_diagram(schema_type: str | None = None) -> str:
    """
    Generates a refined flow diagram as a PNG, for EITHER a business
    process (BPMN-style swimlane diagram) or an architectural design
    document (component/integration diagram). Saved to
    output/<name>_flow.png. Returns a message indicating success/failure.

    schema_type: pass "process" or "design" whenever the caller already
    knows which one it means -- e.g. the process pipeline's own diagram
    step always means "process", the design pipeline's own diagram step
    always means "design", regardless of what else happens to exist in
    output/. Confirmed directly against a real session: omitting this
    (the previous, only, behavior) falls back to
    detect_schema_type_from_disk(), which always resolves to "process"
    whenever BOTH files exist -- so the design pipeline's own diagram step
    silently rendered a stale PROCESS diagram instead of the design
    document it had just built, every time an unrelated process_data.json
    also happened to be sitting in output/. Only genuinely domain-agnostic
    callers (e.g. "regenerate whichever document already exists") should
    omit this and accept the disk-based guess.

    schema_type="requirements"/"proposal_response" are both deliberate
    no-ops, not errors: neither a requirements register nor a proposal
    response has a flow/architecture diagram at all (unlike
    process/design). Without this explicit case, either would fall
    through to the "process" branch below (is_design is only ever true
    for "design") and either error confusingly or -- worse -- silently
    render a stale, unrelated process diagram if a process_data.json
    happens to coexist, exactly the class of contamination bug this
    function's own docstring already documents above for a missing
    schema_type.
    """
    logger.debug("Generating flow diagram...")

    if schema_type == "requirements":
        return "SKIPPED: Requirements summaries have no flow/architecture diagram to generate."
    if schema_type == "proposal_response":
        return "SKIPPED: Proposal responses have no flow/architecture diagram to generate."
    if schema_type == "test_specification":
        return "SKIPPED: Test specifications have no flow/architecture diagram to generate."
    if schema_type in ("enterprise_architecture", "ea", "togaf"):
        # Enterprise Architecture documents have several independent diagrams
        # (capability map, application communication, data flow, technology
        # portfolio), each rendered inline per-section via generate_uml_diagram.
        return "SKIPPED: Enterprise Architecture documents render their diagrams inline per-section; no separate whole-document flow diagram exists."
    if schema_type == "itsm":
        # Same reasoning as the "togaf" branch above -- ITSM documents have
        # several independent flow diagrams (incident, problem, change,
        # request fulfillment) plus a CI relationship diagram, each
        # rendered inline per-section via generate_uml_diagram, not one
        # whole-document overview diagram.
        return "SKIPPED: ITSM process documents render their diagrams inline per-process; no separate whole-document flow diagram exists."
    if schema_type in ("itsm_maturity", "smm", "itsm_assessment"):
        return "SKIPPED: Vendor-neutral ITSM maturity assessments render maturity charts and dashboards inline; no separate flow diagram exists."
    if schema_type == "finops":
        return "SKIPPED: FinOps assessments render maturity charts and dashboards inline; no separate flow diagram exists."
    if schema_type in ("c2m2", "c2m2_maturity", "c2m2_assessment", "cyber_c2m2"):
        return "SKIPPED: C2M2 assessments render maturity charts and dashboards inline; no separate flow diagram exists."
    if schema_type in ("nist_csf", "nist_csf_2", "nist_csf_2_0", "csf", "csf_2", "nist_csf_maturity", "nist_csf_assessment"):
        return "SKIPPED: NIST CSF 2.0 assessments render maturity charts and dashboards inline; no separate flow diagram exists."

    try:
        is_design = (schema_type or detect_schema_type_from_disk()) == "design"

        result = _infer_edges_from_json(schema_type)
        if not result:
            if is_design:
                return "ERROR: Could not infer edges. Ensure output/design_data.json exists."
            return "ERROR: Could not infer edges. Ensure output/process_data.json exists."

        inferred_name, inferred_edges, lane_map, label_map = result
        default_title = "System Architecture" if is_design else "Process Architecture"
        final_name = (inferred_name or default_title).strip()
        edges = inferred_edges or []

        G = nx.DiGraph()
        G.add_edges_from(edges)

        default_lane = "Component" if is_design else "Process"
        for n in G.nodes():
            lane_map.setdefault(n, default_lane)
            label_map.setdefault(n, n)

        start_nodes = [n for n, d in G.in_degree() if d == 0]
        end_nodes = [n for n, d in G.out_degree() if d == 0]

        x_spacing, y_spacing = 5.0, -4.0
        nodes = list(G.nodes())

        # Overall flow sequence (topological order across the whole graph)
        # drives BOTH axes below -- X directly, and lane (Y) ordering
        # indirectly. Falls back to the original node order if the graph
        # has a cycle (topological_sort is undefined then).
        try:
            sequence_order = list(nx.topological_sort(G))
        except nx.NetworkXUnfeasible:
            sequence_order = nodes
        x_index = {n: i for i, n in enumerate(sequence_order)}

        # Lane order follows each lane's FIRST appearance in the flow
        # sequence, not alphabetical. Alphabetical lane ordering has no
        # relation to process flow, so a step's lane can jump to a
        # visually distant row even when it directly follows the
        # previous step -- producing a zigzagging diagram with long
        # diagonal edges that read as crossed/confusing, even once X
        # position is correctly sequence-ordered. Any lane never reached
        # by sequence_order (shouldn't normally happen) is still
        # included, alphabetically, after the ones that are.
        lanes = []
        for n in sequence_order:
            lane = lane_map.get(n, default_lane)
            if lane not in lanes:
                lanes.append(lane)
        remaining_lanes = sorted(set(lane_map.get(n, default_lane) for n in nodes) - set(lanes))
        lanes += remaining_lanes
        lane_y_indices = {lane: idx for idx, lane in enumerate(lanes)}

        pos = {}
        for n in nodes:
            lane = lane_map.get(n, default_lane)
            y = lane_y_indices[lane] * y_spacing
            x = x_index.get(n, 0) * x_spacing
            pos[n] = (x, y)
        x_vals = [point[0] for point in pos.values()]
        y_vals = [point[1] for point in pos.values()]

        if is_design:
            card_width, card_height = 3.5, 1.95
            x_min, x_max = min(x_vals), max(x_vals)
            y_min, y_max = min(y_vals), max(y_vals)
            left, right = x_min - 7.0, x_max + 3.0
            bottom, top = y_min - 2.5, y_max + 3.0
            plot_width, plot_height = right - left, top - bottom
            fig_width = min(13.0, max(9.0, plot_width * 0.66))
            fig_height = fig_width * plot_height / plot_width
            fig, ax = plt.subplots(figsize=(fig_width, fig_height), facecolor="#F4F7FB")
            fig.subplots_adjust(left=0, right=1, top=1, bottom=0)
            ax.set_facecolor("#F4F7FB")
            ax.set_xlim(left, right)
            ax.set_ylim(bottom, top)
            ax.set_aspect("equal", adjustable="box")

            ax.add_patch(FancyBboxPatch(
                (left, top - 1.55), plot_width, 1.55,
                boxstyle="round,pad=0.02,rounding_size=0.18",
                facecolor="#14243A", edgecolor="none", zorder=1,
            ))
            ax.text(
                left + 0.45, top - 0.55, "SYSTEM ARCHITECTURE",
                color="#77D6C1", fontsize=9, fontweight="bold",
                va="center", ha="left", zorder=2,
            )
            fit_title(
                ax, final_name, left + 0.45, top - 1.08, plot_width - 5.2,
                color="white", fontweight="bold", ha="left", zorder=2,
            )
            ax.text(
                right - 0.35, top - 0.82, f"{len(nodes):02d} ARCHITECTURE COMPONENTS",
                color="#D3DFEC", fontsize=8, fontweight="bold",
                va="center", ha="right", zorder=2,
            )

            lane_colors = ["#E9EFF7", "#EEF3F8"]
            for index, lane in enumerate(lanes):
                y_coord = lane_y_indices[lane] * y_spacing
                ax.axhspan(
                    y_coord - 1.85, y_coord + 1.85,
                    color=lane_colors[index % len(lane_colors)], zorder=0,
                )
                add_fitted_text(
                    ax, lane.upper(), left + 0.25, y_coord, 2.8, 0.65,
                    fontsize=8, min_fontsize=5.5, color="#64758A",
                    fontweight="bold", ha="left", zorder=1,
                )

            node_cards = {}
            for node in nodes:
                x, y = pos[node]
                card = FancyBboxPatch(
                    (x - card_width / 2, y - card_height / 2),
                    card_width, card_height,
                    boxstyle="round,pad=0.04,rounding_size=0.14",
                    facecolor="white", edgecolor="#D8E1EC", linewidth=1.0, zorder=3,
                )
                ax.add_patch(card)
                node_cards[node] = card

            for source, target in G.edges:
                ax.add_patch(FancyArrowPatch(
                    pos[source], pos[target],
                    patchA=node_cards[source], patchB=node_cards[target],
                    arrowstyle="-|>", mutation_scale=14,
                    connectionstyle="arc3,rad=0.1",
                    color="#7C91AA", linewidth=1.6, zorder=2,
                    shrinkA=4, shrinkB=4,
                ))

            palette = ["#2878B8", "#7258B5", "#178C83", "#D08034"]
            for index, node in enumerate(nodes, start=1):
                x, y = pos[node]
                color = palette[(index - 1) % len(palette)]
                label_lines = label_map.get(node, node).splitlines()
                ax.add_patch(Circle(
                    (x - card_width / 2 + 0.3, y + 0.48), 0.16,
                    facecolor=color, edgecolor="none", zorder=4,
                ))
                ax.text(
                    x - card_width / 2 + 0.3, y + 0.48, f"{index:02d}",
                    color="white", fontsize=6.5, fontweight="bold",
                    ha="center", va="center", zorder=5,
                )
                add_fitted_text(
                    ax, label_lines[0],                     x - card_width / 2 + 0.58, y + 0.4,
                    card_width - 0.82, 0.75, fontsize=9.5, min_fontsize=6.5,
                    color="#1C2D43", fontweight="bold", ha="left", zorder=5,
                )
                if len(label_lines) > 1:
                    add_fitted_text(
                        ax, " | ".join(label_lines[1:]), x - card_width / 2 + 0.28,
                        y - 0.12, card_width - 0.56, 0.6,
                        fontsize=7, min_fontsize=5.5, color="#64758A",
                        ha="left", va="top", zorder=5,
                    )
                ax.add_patch(FancyBboxPatch(
                    (x - card_width / 2 + 0.28, y - card_height / 2 + 0.12),
                    0.42, 0.05, boxstyle="round,pad=0.01,rounding_size=0.02",
                    facecolor=color, edgecolor="none", zorder=5,
                ))
            ax.axis("off")
        else:
            card_width, card_height = 3.55, 1.95
            x_min, x_max = min(x_vals), max(x_vals)
            y_min, y_max = min(y_vals), max(y_vals)
            left, right = x_min - 7.0, x_max + 3.0
            bottom, top = y_min - 2.45, y_max + 3.0
            plot_width, plot_height = right - left, top - bottom
            fig_width = min(13.0, max(9.0, plot_width * 0.66))
            fig_height = fig_width * plot_height / plot_width
            fig, ax = plt.subplots(figsize=(fig_width, fig_height), facecolor="#F4F7FB")
            fig.subplots_adjust(left=0, right=1, top=1, bottom=0)
            ax.set_facecolor("#F4F7FB")
            ax.set_xlim(left, right)
            ax.set_ylim(bottom, top)
            ax.set_aspect("equal", adjustable="box")

            ax.add_patch(FancyBboxPatch(
                (left, top - 1.55), plot_width, 1.55,
                boxstyle="round,pad=0.02,rounding_size=0.18",
                facecolor="#14243A", edgecolor="none", zorder=1,
            ))
            ax.text(
                left + 0.45, top - 0.55, "PROCESS FLOW",
                color="#77D6C1", fontsize=9, fontweight="bold",
                va="center", ha="left", zorder=2,
            )
            fit_title(
                ax, final_name, left + 0.45, top - 1.08, plot_width - 5.2,
                color="white", fontweight="bold", ha="left", zorder=2,
            )
            ax.text(
                right - 0.35, top - 0.82, f"{len(nodes):02d} PROCESS STEPS",
                color="#D3DFEC", fontsize=8, fontweight="bold",
                va="center", ha="right", zorder=2,
            )

            lane_colors = ["#E9EFF7", "#EEF3F8"]
            for index, lane in enumerate(lanes):
                y_coord = lane_y_indices[lane] * y_spacing
                ax.axhspan(
                    y_coord - 1.95, y_coord + 1.95,
                    color=lane_colors[index % len(lane_colors)], zorder=0,
                )
                add_fitted_text(
                    ax, lane.upper(), left + 0.25, y_coord, 2.8, 0.65,
                    fontsize=8, min_fontsize=5.5, color="#64758A",
                    fontweight="bold", ha="left", zorder=1,
                )

            node_cards = {}
            for node in nodes:
                x, y = pos[node]
                card = FancyBboxPatch(
                    (x - card_width / 2, y - card_height / 2),
                    card_width, card_height,
                    boxstyle="round,pad=0.04,rounding_size=0.14",
                    facecolor="white", edgecolor="#D8E1EC", linewidth=1.0, zorder=3,
                )
                ax.add_patch(card)
                node_cards[node] = card

            for source, target in G.edges:
                ax.add_patch(FancyArrowPatch(
                    pos[source], pos[target],
                    patchA=node_cards[source], patchB=node_cards[target],
                    arrowstyle="-|>", mutation_scale=14,
                    connectionstyle="arc3,rad=0.1",
                    color="#7C91AA", linewidth=1.6, zorder=2,
                    shrinkA=4, shrinkB=4,
                ))

            for index, node in enumerate(nodes, start=1):
                x, y = pos[node]
                if node in start_nodes:
                    color = "#178C83"
                elif node in end_nodes:
                    color = "#D08034"
                else:
                    color = "#2878B8"
                label_lines = label_map.get(node, node).splitlines()
                ax.add_patch(Circle(
                    (x - card_width / 2 + 0.3, y + 0.5), 0.16,
                    facecolor=color, edgecolor="none", zorder=4,
                ))
                ax.text(
                    x - card_width / 2 + 0.3, y + 0.5, f"{index:02d}",
                    color="white", fontsize=6.5, fontweight="bold",
                    ha="center", va="center", zorder=5,
                )
                add_fitted_text(
                    ax, label_lines[0],                     x - card_width / 2 + 0.58, y + 0.4,
                    card_width - 0.82, 0.75, fontsize=9.5, min_fontsize=6.5,
                    color="#1C2D43", fontweight="bold", ha="left", zorder=5,
                )
                if len(label_lines) > 1:
                    add_fitted_text(
                        ax, " | ".join(label_lines[1:]), x - card_width / 2 + 0.28,
                        y - 0.12, card_width - 0.56, 0.6,
                        fontsize=7, min_fontsize=5.5, color="#64758A",
                        ha="left", va="top", zorder=5,
                    )
                ax.add_patch(FancyBboxPatch(
                    (x - card_width / 2 + 0.28, y - card_height / 2 + 0.12),
                    0.42, 0.05, boxstyle="round,pad=0.01,rounding_size=0.02",
                    facecolor=color, edgecolor="none", zorder=5,
                ))
            ax.axis("off")

        default_out_filename = "design_flow.png" if is_design else "process_flow.png"
        out_filename = default_out_filename
        if final_name:
            out_filename = f"{safe_filename_component(final_name.lower())}_flow.png"
        out_path = paths.output_path(out_filename)

        plt.savefig(out_path, dpi=220, facecolor="#F4F7FB")
        plt.close(fig)

        return f"Diagram successfully generated at {out_path}"

    except Exception as e:
        logger.error(f"Failed to generate diagram: {e}")
        return f"Diagram generation failed: {str(e)}"
