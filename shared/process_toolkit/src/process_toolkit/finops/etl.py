"""Deterministic multi-asset directory inspection and ETL merging for FinOps imports.

Supports importing a directory containing multiple heterogeneous assets across
all toolkit-supported file types (.txt, .md, .csv, .docx, .pptx, .pdf, .eml,
.msg, .xls, .xlsx, .xml, .json, .vsdx, .vsdm, and images):
1. `inspect_finops_directory_assets(directory)` reads the directory via the
   shared `load_directory_context` engine (preserving token-budgeted `chunks`,
   `images`, `files_processed`, and `files_skipped`), detects any literal
   `finops_data.json` restores, deterministically pre-parses any populated
   FinOps Foundation questionnaire `.xlsx` workbooks without overwriting or
   discarding sibling files, and extracts deterministic FOCUS / billing CSV
   summary hints where present.
2. `etl_merge_finops_extractions(extractions, ...)` merges 1..N partial FinOps
   JSON extractions (structured spreadsheet imports + LLM single-pass or
   map-reduce chunk extractions) into a single clean, deduplicated,
   schema-validated `finops_data.json` with source provenance, conflict
   reporting, and zero fabricated uncaptured domains.
"""

from __future__ import annotations

import copy
import csv
import datetime
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Set, Tuple

import openpyxl

from process_toolkit.assessment.guards import MERGE_AGAIN, drop_unknown_levels, drop_unsupported_levels, record_self_assessment, restore_next_step
from ..schema.finops_json import (
    diagnose_finops_missing_fields,
    load_finops_template,
    persist_final_finops_json,
    validate_finops_json,
)
from .capability_fields import standardize_capability_row, with_standard_capability_fields
from .spreadsheet import import_finops_assessment_spreadsheet
from .update import _recalculate_maturities_and_score
from .validation import has_captured_value

logger = logging.getLogger("process_toolkit.finops.etl")

# Sheet titles that identify a workbook exported by this toolkit's FinOps questionnaire
_QUESTIONNAIRE_MARKER_SHEETS = frozenset({
    "overview & scope",
    "understand usage & cost",
    "optimize - rates & commit",
    "optimize - workload & waste",
    "5-lens assessment",
    "maturity scorecard & grading",
    "capability weights & config",
})

_FOCUS_COST_COLUMNS = ("effectivecost", "billedcost", "listcost", "contractedcost")
_FOCUS_PROVIDER_COLUMNS = ("providername", "provider", "cloudprovider", "cloud")
_FOCUS_COMMITMENT_COLUMNS = ("commitmentdiscountstatus", "pricingcategory", "chargecategory")
_FOCUS_TAG_COLUMNS = ("tags", "costcenter", "cost_center", "owner", "environment")

# Sentinel phrases indicating a domain was explicitly NOT evaluated / out of scope
# rather than containing real captured evidence.
_UNASSESSED_SENTINEL_RE = re.compile(
    r"^\s*(?:"
    r"not\s+(?:evaluated|assessed|applicable|covered|included|measured|in\s+scope|reviewed|captured|provided|tracked|addressed)\b"
    r"|out\s+of\s+scope\b"
    r"|no\s+(?:data|evidence|information)\b"
    r"|n\s*/\s*a\b"
    r"|none\b"
    r"|tbd\b"
    r"|unknown\b"
    r")",
    re.IGNORECASE,
)

_DOMAIN_DISPLAY_LABELS: Dict[str, str] = {
    "cost_allocation_and_metadata": "Cost Allocation & Metadata",
    "budgeting_and_forecasting": "Budgeting & Forecasting",
    "rate_optimization": "Rate Optimization",
    "workload_optimization": "Workload Optimization",
    "unit_economics_and_kpis": "Unit Economics & KPIs",
    "organizational_governance_and_culture": "Organizational Governance & Culture",
    "network_and_data_transfer": "Network & Data Transfer",
    "ai_and_data_platforms": "AI & Data Platforms",
    "sustainability": "Cloud Sustainability",
}


def _is_unassessed_sentinel(text: Any) -> bool:
    """Returns True if `text` is a placeholder stating a domain was not evaluated / out of scope."""
    if not isinstance(text, str):
        return False
    s = text.strip()
    if not s:
        return True
    return bool(_UNASSESSED_SENTINEL_RE.match(s))


def _truncate_title(text: str, max_len: int = 120) -> str:
    """Truncates a recommendation title cleanly at the first sentence or last
    word boundary rather than slicing mid-word."""
    s = re.sub(r"\s+", " ", (text or "").strip())
    if len(s) <= max_len:
        return s
    # Prefer the first complete sentence if it fits reasonably within max_len
    m_sent = re.match(r"^(.+?[.!?])(?:\s+|$)", s)
    if m_sent and 20 <= len(m_sent.group(1)) <= max_len:
        return m_sent.group(1).strip()
    cut = s[: max_len - 3].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{cut}..." if cut else s[: max_len - 3] + "..."


def _sanitize_domain_payload(dom_val: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str], List[str]]:
    """Cleans a domain dict from an extraction before merging:
    - Strips unassessed/out-of-scope sentinel strings (e.g., 'NOT evaluated during this baseline self-assessment')
    - Normalizes list-valued `findings` / `recommendations` into clean prose strings
      while returning the individual clean items for optional promotion into top-level
      `observations_and_findings` / `actionable_recommendations`.
    """
    cleaned: Dict[str, Any] = {}
    extracted_findings: List[str] = []
    extracted_recs: List[str] = []

    for key, val in dom_val.items():
        if val is None:
            continue
        if key in ("findings", "recommendations"):
            items: List[str] = []
            if isinstance(val, str):
                if not _is_unassessed_sentinel(val):
                    items.append(val.strip())
            elif isinstance(val, list):
                for item in val:
                    s = str(item).strip() if item is not None else ""
                    if s and not _is_unassessed_sentinel(s):
                        items.append(s)
            items = _dedupe_str_list(items)
            if not items:
                continue
            if key == "findings":
                extracted_findings.extend(items)
            else:
                extracted_recs.extend(items)
            cleaned[key] = "\n".join(items)
        elif isinstance(val, str):
            if _is_unassessed_sentinel(val):
                continue
            cleaned[key] = val.strip()
        elif isinstance(val, list):
            if all(isinstance(x, str) for x in val):
                kept = [x.strip() for x in val if not _is_unassessed_sentinel(x)]
                if kept:
                    cleaned[key] = _dedupe_str_list(kept)
            elif val:
                cleaned[key] = val
        elif isinstance(val, dict):
            sub_clean = {
                sk: sv for sk, sv in val.items()
                if sv is not None and not (isinstance(sv, str) and _is_unassessed_sentinel(sv))
            }
            if sub_clean:
                cleaned[key] = sub_clean
        else:
            cleaned[key] = val

    return cleaned, extracted_findings, extracted_recs


def _is_literal_finops_json(path: str) -> Optional[Dict[str, Any]]:
    """Returns parsed dict if `path` is a FinOps assessment JSON export."""
    if not path.lower().endswith(".json"):
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            parsed = json.load(f)
    except Exception:
        return None
    if not isinstance(parsed, dict):
        return None
    has_finops_markers = (
        isinstance(parsed.get("document_metadata"), dict)
        and (
            "domains" in parsed
            or "executive_summary" in parsed
            or "lens_assessments" in parsed
            or "maturity_matrix" in parsed
        )
    )
    return parsed if has_finops_markers else None


def _is_finops_questionnaire_xlsx(path: str) -> bool:
    """Checks whether an .xlsx file contains our FinOps questionnaire tabs."""
    if not path.lower().endswith(".xlsx"):
        return False
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            sheet_titles = {s.strip().lower() for s in wb.sheetnames}
        finally:
            wb.close()
        return len(sheet_titles.intersection(_QUESTIONNAIRE_MARKER_SHEETS)) >= 2
    except Exception:
        return False


def _extract_billing_csv_hints(path: str, filename: str) -> Optional[Dict[str, Any]]:
    """Extracts deterministic FinOps / FOCUS billing summary hints from a CSV."""
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                return None
            field_map: Dict[str, str] = {}
            for name in reader.fieldnames:
                if not name:
                    continue
                norm = re.sub(r"[^a-z0-9]", "", name.lower())
                if norm in field_map and field_map[norm] != name:
                    # Two distinct headers normalize to the same key (e.g.
                    # "Billed Cost" and "BilledCost") -- keep the first one
                    # seen and log the collision instead of silently
                    # discarding one column's worth of billing data.
                    logger.warning(
                        "CSV %s: columns %r and %r both normalize to %r -- keeping %r for FinOps hint extraction.",
                        filename, field_map[norm], name, norm, field_map[norm],
                    )
                    continue
                field_map[norm] = name
            cost_col = next((field_map[k] for k in _FOCUS_COST_COLUMNS if k in field_map), None)
            if not cost_col:
                # Fall back to any column containing "cost" or "spend"
                for norm, orig in field_map.items():
                    if "cost" in norm or "spend" in norm:
                        cost_col = orig
                        break
            if not cost_col:
                return None

            provider_col = next((field_map[k] for k in _FOCUS_PROVIDER_COLUMNS if k in field_map), None)
            commit_col = next((field_map[k] for k in _FOCUS_COMMITMENT_COLUMNS if k in field_map), None)
            tag_col = next((field_map[k] for k in _FOCUS_TAG_COLUMNS if k in field_map), None)

            row_count = 0
            total_cost = 0.0
            tagged_cost = 0.0
            committed_cost = 0.0
            providers: Set[str] = set()
            is_focus = any(k in field_map for k in ("effectivecost", "billedcost", "billingaccountid"))

            for row in reader:
                row_count += 1
                raw_cost = (row.get(cost_col) or "").strip().replace(",", "").replace("$", "")
                val = 0.0
                if raw_cost:
                    try:
                        val = float(raw_cost)
                    except ValueError:
                        val = 0.0
                total_cost += val

                if provider_col and (row.get(provider_col) or "").strip():
                    providers.add((row.get(provider_col) or "").strip())

                if tag_col:
                    tag_val = (row.get(tag_col) or "").strip()
                    if tag_val and tag_val not in ("{}", "[]", "null", "None", "N/A", "untagged"):
                        tagged_cost += val

                if commit_col:
                    c_val = (row.get(commit_col) or "").strip().lower()
                    if (
                        c_val
                        and "unused" not in c_val
                        and "uncommitted" not in c_val
                        and "on-demand" not in c_val
                        and "ondemand" not in c_val
                        and re.search(r"\b(used|commit\w*|reserved|savings|cud)\b", c_val)
                    ):
                        committed_cost += val

            if row_count == 0:
                return None

            hint: Dict[str, Any] = {
                "file": filename,
                "row_count": row_count,
                "cost_column": cost_col,
                "total_cost": round(total_cost, 2),
                "focus_detected": is_focus,
            }
            if providers:
                hint["providers"] = sorted(providers)
            if tag_col and total_cost > 0:
                hint["tagged_spend_percentage"] = f"{round((tagged_cost / total_cost) * 100.0, 1)}%"
            if commit_col and total_cost > 0:
                hint["committed_spend_percentage"] = f"{round((committed_cost / total_cost) * 100.0, 1)}%"
            return hint
    except Exception:
        return None


def inspect_finops_directory_assets(
    directory: str,
    max_chars: int = 150000,
    chunk_max_tokens: int = 30000,
    chunk_overlap_tokens: int = 200,
    max_chunks: int = 20,
) -> Dict[str, Any]:
    """Reads and classifies all supported FinOps source assets in `directory`.

    Combines:
    - Universal multi-format extraction via `load_directory_context` (text,
      markdown, CSV, Word, PowerPoint, PDF, email, Excel, XML, JSON, Visio,
      and images — with token-budgeted `chunks` for large directories).
    - Detection of literal `finops_data.json` restores.
    - Deterministic pre-ETL of any FinOps questionnaire `.xlsx` files via
      `import_finops_assessment_spreadsheet(..., persist=False)` while still
      retaining every other file in the directory for synthesis/merging.
    - Deterministic FOCUS/billing `.csv` cost/tagging/commitment hints.
    """
    from ..ingestion.extractors import load_directory_context

    dir_ctx = load_directory_context(
        directory,
        max_chars=max_chars,
        chunk_max_tokens=chunk_max_tokens,
        chunk_overlap_tokens=chunk_overlap_tokens,
        max_chunks=max_chunks,
    )
    if dir_ctx.get("status") != "OK":
        return dir_ctx

    resolved = dir_ctx["directory"]
    is_file = os.path.isfile(resolved)
    base_dir = os.path.dirname(resolved) if is_file else resolved

    literal_finops_json_files: List[str] = []
    literal_finops_data: Optional[Dict[str, Any]] = None
    questionnaire_files: List[str] = []
    structured_spreadsheet_extractions: List[Dict[str, Any]] = []
    deterministic_etl_hints: List[Dict[str, Any]] = []
    asset_inventory: List[Dict[str, str]] = []

    for fname in dir_ctx.get("files_processed", []):
        full_path = os.path.join(base_dir, fname)
        ext = os.path.splitext(fname)[1].lower()

        if ext == ".json":
            parsed_finops = _is_literal_finops_json(full_path)
            if parsed_finops is not None:
                literal_finops_json_files.append(fname)
                if literal_finops_data is None:
                    literal_finops_data = parsed_finops
                asset_inventory.append({"file": fname, "category": "literal_finops_json"})
                continue

        if ext == ".xlsx" and _is_finops_questionnaire_xlsx(full_path):
            questionnaire_files.append(fname)
            asset_inventory.append({"file": fname, "category": "finops_questionnaire_xlsx"})
            try:
                # seed_from_baseline=False: this is a fresh inspection of
                # THIS file's own content, not an update to the current
                # session -- without it, the returned "extraction" would
                # silently inherit every field from whatever assessment
                # happens to be persisted from a prior, unrelated session.
                imp = import_finops_assessment_spreadsheet(
                    file_path=full_path, persist=False, seed_from_baseline=False,
                )
            except Exception:
                logger.exception("Failed to parse questionnaire spreadsheet %s during directory inspection.", fname)
                imp = {"status": "ERROR"}
            if imp.get("status") == "SUCCESS" and isinstance(imp.get("data"), dict):
                extracted = imp["data"]
                extracted.setdefault("assessment_metadata", {})["source_files"] = [fname]
                structured_spreadsheet_extractions.append(extracted)
            continue

        if ext == ".csv":
            csv_hint = _extract_billing_csv_hints(full_path, fname)
            if csv_hint:
                deterministic_etl_hints.append(csv_hint)
                asset_inventory.append({"file": fname, "category": "billing_or_cost_csv"})
            else:
                asset_inventory.append({"file": fname, "category": "tabular_csv"})
            continue

        if ext in (".xlsx", ".xls"):
            asset_inventory.append({"file": fname, "category": "spreadsheet"})
        elif ext in (".pdf", ".docx", ".pptx", ".txt", ".md", ".eml", ".msg"):
            asset_inventory.append({"file": fname, "category": "document"})
        elif ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff", ".vsdx", ".vsdm"):
            asset_inventory.append({"file": fname, "category": "diagram_or_image"})
        else:
            asset_inventory.append({"file": fname, "category": "structured_data"})

    # A literal restore applies ONLY when a single FinOps JSON is the sole asset
    # in the directory, period -- a skipped sibling file (unsupported
    # extension, corrupt file, empty OCR) still means a second asset
    # genuinely existed and must not be silently dropped by taking this
    # verbatim-restore shortcut.
    is_sole_literal_restore = (
        len(literal_finops_json_files) == 1
        and len(dir_ctx.get("files_processed", [])) == 1
        and not dir_ctx.get("files_skipped")
        and literal_finops_data is not None
    )

    result = dict(dir_ctx)
    result.update({
        "asset_inventory": asset_inventory,
        "literal_finops_json_files": literal_finops_json_files,
        "is_sole_literal_restore": is_sole_literal_restore,
        **({
            "literal_json_path": os.path.abspath(os.path.join(base_dir, literal_finops_json_files[0])),
            "combined_text": "",
            "chunks": [],
            "next_step": restore_next_step(os.path.abspath(os.path.join(base_dir, literal_finops_json_files[0])), "persist_final_finops_json"),
        } if is_sole_literal_restore else {}),
        "finops_questionnaire_files": questionnaire_files,
        "structured_spreadsheet_extractions": structured_spreadsheet_extractions,
        "deterministic_etl_hints": deterministic_etl_hints,
    })
    return result


def _is_non_empty_scalar(val: Any) -> bool:
    if val is None or isinstance(val, (dict, list)):
        return False
    if isinstance(val, str):
        return bool(val.strip())
    return True


def _norm_key(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _merge_prose_field(existing: str, incoming: str) -> str:
    ex = (existing or "").strip()
    inc = (incoming or "").strip()
    if not inc:
        return ex
    if not ex:
        return inc
    if _norm_key(inc) in _norm_key(ex):
        return ex
    if _norm_key(ex) in _norm_key(inc):
        return inc
    return f"{ex}\n\n{inc}"


def _dedupe_str_list(items: List[Any]) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for item in items:
        s = str(item).strip() if item is not None else ""
        if not s:
            continue
        k = _norm_key(s)
        if k not in seen:
            seen.add(k)
            out.append(s)
    return out


def _merge_dict_scalars(
    target: Dict[str, Any],
    incoming: Dict[str, Any],
    section_prefix: str,
    conflicts: List[Dict[str, Any]],
    prose_fields: Set[str] = frozenset(),
    conflict_tracked_fields: Set[str] = frozenset(),
) -> None:
    """Merges scalar and list fields from `incoming` into `target` without
    clobbering existing captured values or fabricating missing ones.

    Any two genuinely differing values for the same field are ALWAYS
    recorded in `conflicts`, regardless of `conflict_tracked_fields` --
    that set only controls which value-resolution POLICY applies (pin the
    first captured value outright vs. prefer the longer/more-specific
    string for descriptive text), never whether a disagreement is reported.
    An allowlist that only covered a handful of fields previously meant any
    OTHER differing field was resolved silently with zero trace.
    """
    for key, val in incoming.items():
        if val is None:
            continue
        if isinstance(val, str):
            val_clean = val.strip()
            if not val_clean:
                continue
            existing = target.get(key)
            if isinstance(existing, str) and existing.strip():
                if key in prose_fields:
                    target[key] = _merge_prose_field(existing, val_clean)
                elif _norm_key(existing) != _norm_key(val_clean):
                    conflicts.append({
                        "field": f"{section_prefix}.{key}",
                        "kept_value": existing.strip(),
                        "alternate_value": val_clean,
                    })
                    # Prefer more specific/longer value for descriptive text
                    # not in the "pin the first captured value" policy set.
                    if (
                        key not in conflict_tracked_fields
                        and key not in ("maturity", "maturity_level", "status", "version")
                        and len(val_clean) > len(existing.strip())
                    ):
                        target[key] = val_clean
            else:
                target[key] = val_clean
        elif isinstance(val, (int, float, bool)):
            existing = target.get(key)
            if existing is None or existing == "":
                target[key] = val
            elif existing != val:
                conflicts.append({
                    "field": f"{section_prefix}.{key}",
                    "kept_value": existing,
                    "alternate_value": val,
                })
        elif isinstance(val, list):
            if not val:
                continue
            existing_list = target.get(key)
            if not isinstance(existing_list, list):
                existing_list = []
            if all(isinstance(x, str) for x in val) and all(isinstance(x, str) for x in existing_list):
                target[key] = _dedupe_str_list(existing_list + val)
            else:
                # Merge list of dicts/mixed items deduplicating by normalized JSON
                seen = {json.dumps(x, sort_keys=True, default=str) for x in existing_list}
                merged_list = list(existing_list)
                for item in val:
                    sig = json.dumps(item, sort_keys=True, default=str)
                    if sig not in seen:
                        seen.add(sig)
                        merged_list.append(item)
                target[key] = merged_list


_COVERAGE_FIELD = "domains.rate_optimization.commitment_coverage_percentage"


def _check_claimed_coverage(merged: Dict[str, Any], source_directory: str, conflicts: List[Dict[str, Any]]) -> str:
    """Compares the claimed commitment coverage with the billing export, and returns what to tell the user.

    CONFIRMED AS A REAL PRODUCTION BUG: a claimed 75% was rated Run and used in the savings simulation although the billing
    export and the interview notes both said 44%. The export's share counts all spend, not only what can be committed, so it
    replaces the claim only when another document states the same figure."""
    from .update import _refresh_question_rows

    rates = (merged.get("domains") or {}).get("rate_optimization")
    if not isinstance(rates, dict) or not os.path.isdir(source_directory or ""):
        return ""
    saved = str(rates.get("commitment_coverage_percentage") or "")
    claimed = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*%?\s*", saved)
    if not claimed:
        return ""
    for name in sorted(os.listdir(source_directory)):
        hints = _extract_billing_csv_hints(os.path.join(source_directory, name), name) if name.lower().endswith(".csv") else None
        measured = re.match(r"\d+(?:\.\d+)?", str((hints or {}).get("committed_spend_percentage") or ""))
        if not measured or float(claimed.group(1)) - float(measured.group(0)) < 5:
            continue
        share = float(measured.group(0))
        read = inspect_finops_directory_assets(source_directory)
        text = f"{read.get('combined_text') or ''} {' '.join(map(str, read.get('chunks') or []))}"
        stated = re.search(rf"coverage[^.\n%]{{0,60}}?\b{share:g}(?:\.0+)?\s*%|\b{share:g}(?:\.0+)?\s*%[^.\n%]{{0,40}}?coverage", text, re.IGNORECASE)
        claim = f"{float(claimed.group(1)):g}%"
        if stated:
            rates["commitment_coverage_percentage"] = f"{claim} (Claimed) vs {share:g}% (Observed in FOCUS CSV)"
            _refresh_question_rows(merged, [_COVERAGE_FIELD])
            note = f"Commitment coverage was claimed as {claim}, but {name} and another source show {share:g}%. The rating and simulations use {share:g}%."
        else:
            note = f"Commitment coverage was claimed as {claim}, but only {share:g}% of all spend in {name} is committed. The claim is still used; check it against the coverage report."
        conflicts.append({"field": _COVERAGE_FIELD, "kept_value": f"{share:g}%" if stated else claim, "alternate_value": claim if stated else f"{share:g}%", "description": note})
        return note
    return ""


_ALLOCATION_FIELD = "domains.cost_allocation_and_metadata.allocation_percentage"


def _check_claimed_allocation(merged: Dict[str, Any], source_directory: str, conflicts: List[Dict[str, Any]]) -> str:
    """Compares the claimed allocation with the share of spend that carries owner tags in the billing export.

    CONFIRMED AS A REAL PRODUCTION BUG: a claimed 85% was rated Run although the export shows 67.5% tagged spend."""
    from .update import _refresh_question_rows

    area = (merged.get("domains") or {}).get("cost_allocation_and_metadata")
    if not isinstance(area, dict) or not os.path.isdir(source_directory or ""):
        return ""
    claimed = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*%?\s*", str(area.get("allocation_percentage") or ""))
    if not claimed:
        return ""
    for name in sorted(os.listdir(source_directory)):
        hints = _extract_billing_csv_hints(os.path.join(source_directory, name), name) if name.lower().endswith(".csv") else None
        measured = re.match(r"\d+(?:\.\d+)?", str((hints or {}).get("tagged_spend_percentage") or ""))
        if not measured or float(claimed.group(1)) - float(measured.group(0)) < 5:
            continue
        claim, share = f"{float(claimed.group(1)):g}%", f"{float(measured.group(0)):g}%"
        area["allocation_percentage"] = f"{claim} (Claimed) vs {share} (Observed in FOCUS CSV)"
        _refresh_question_rows(merged, [_ALLOCATION_FIELD])
        note = f"Cost allocation was claimed as {claim}, but only {share} of spend in {name} carries owner tags. The rating uses {share}; if the rest is allocated by account, say so and correct it."
        conflicts.append({"field": _ALLOCATION_FIELD, "kept_value": share, "alternate_value": claim, "description": note})
        return note
    return ""


def etl_merge_finops_extractions(
    extractions: List[Dict[str, Any]],
    source_directory: str = "",
    source_files: Optional[List[str]] = None,
    base_data: Optional[Dict[str, Any]] = None,
    persist: bool = True,
    expected_chunk_count: Optional[int] = None,
    preserve_capability_metadata: bool = False,
) -> Dict[str, Any]:
    """Deterministically merges 1..N partial FinOps JSON extractions (from
    structured questionnaire workbooks, billing CSV hints, and/or single-pass
    or map-reduce chunk extractions) into one canonical `finops_data.json`.

    Never fabricates uncaptured domains, metrics, or dummy client defaults.
    Deduplicates findings, recommendations, capabilities, 5-Lens assessments,
    maturity matrix entries, and roadmap items; globally renumbers FND/REC IDs;
    records provenance in `assessment_metadata`; recalculates weighted maturity
    strictly over captured domains; validates; and optionally persists.

    `expected_chunk_count` (the `chunk_count` a prior inspect_finops_directory_assets
    call reported) is an OPTIONAL deterministic cross-check: the caller's own
    instructions ask it to call the chunk extractor exactly that many times
    and self-check its own count, but nothing previously verified that at the
    merge step -- a model that silently skipped chunks still produced a
    "SUCCESS" merge with no trace. When provided and the actual number of
    extractions merged falls short, a `chunk_coverage_warning` is surfaced.

    `preserve_capability_metadata` is an opt-in for deterministic extractors
    that emit maturity/confidence without narrative evidence. It defaults to
    false so existing LLM and questionnaire merge behavior is unchanged.
    """
    if not isinstance(extractions, list) or not extractions:
        return {
            "status": "ERROR",
            "message": "No FinOps extractions were provided to merge.",
            "is_valid": False,
            "validation_issues": ["extractions list is empty"],
        }

    merged = copy.deepcopy(base_data) if isinstance(base_data, dict) and base_data else load_finops_template()
    merged = with_standard_capability_fields(merged)
    rejected_capabilities: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []
    collected_sources: List[str] = list(source_files or [])

    doc_meta_tracked = {"organization_name", "scope", "industry_sector"}
    exec_tracked = {"annual_cloud_spend_estimate", "overall_maturity", "maturity_score", "estimated_savings_percentage"}
    domain_prose_fields = {"findings", "recommendations"}
    domain_tracked = {
        "maturity",
        "maturity_level",
        "allocation_percentage",
        "commitment_coverage_percentage",
        "commitment_utilization_percentage",
        "historical_variance_percentage",
        "variance_threshold_percentage",
        "egress_spend_percentage",
    }

    cap_by_key: Dict[str, Dict[str, Any]] = {}
    lens_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    matrix_by_key: Dict[str, Dict[str, Any]] = {}
    findings_seen: Set[str] = set()
    finding_key_by_source_id: Dict[Tuple[int, str], str] = {}
    finding_links: List[Tuple[Dict[str, Any], Tuple[int, str]]] = []
    merged_findings: List[Dict[str, Any]] = []
    recs_seen: Set[str] = set()
    merged_recs: List[Dict[str, Any]] = []
    domain_findings_candidates: List[Tuple[str, str]] = []
    domain_recs_candidates: List[Tuple[str, str]] = []
    glossary_by_term: Dict[str, Dict[str, Any]] = {}
    scopes_acc: List[str] = list(merged.get("scopes") or [])

    # Seed existing collections if base_data already carried items
    for cap in merged.get("capabilities") or []:
        if isinstance(cap, dict) and has_captured_value(cap):
            ck = _norm_key(cap.get("capability") or cap.get("name") or cap.get("id") or cap.get("topic"))
            if ck:
                cap_by_key[ck] = copy.deepcopy(cap)
    for la in merged.get("lens_assessments") or []:
        if isinstance(la, dict) and la.get("capability"):
            lk = (_norm_key(la.get("capability")), _norm_key(la.get("target_group") or "Enterprise"))
            lens_by_key[lk] = copy.deepcopy(la)
    for mm in merged.get("maturity_matrix") or []:
        if isinstance(mm, dict) and has_captured_value(mm):
            mk = _norm_key(mm.get("capability_id") or mm.get("name"))
            if mk:
                matrix_by_key[mk] = copy.deepcopy(mm)
    for fnd in merged.get("observations_and_findings") or []:
        if isinstance(fnd, dict) and has_captured_value(fnd):
            fk = _norm_key(fnd.get("description") or fnd.get("title") or json.dumps(fnd, sort_keys=True))
            if fk and fk not in findings_seen:
                findings_seen.add(fk)
                merged_findings.append(copy.deepcopy(fnd))
            # IDs are only unique within one source, so remember what each one meant there.
            src_id = str(fnd.get("finding_id") or fnd.get("id") or "").strip()
            if fk and src_id:
                finding_key_by_source_id[(id(merged), src_id)] = fk
    for rec in merged.get("actionable_recommendations") or []:
        if isinstance(rec, dict) and has_captured_value(rec):
            rk = _norm_key(rec.get("title") or rec.get("description") or json.dumps(rec, sort_keys=True))
            if rk and rk not in recs_seen:
                recs_seen.add(rk)
                merged_rec = copy.deepcopy(rec)
                merged_recs.append(merged_rec)
                if str(rec.get("finding_id") or "").strip():
                    finding_links.append((merged_rec, (id(merged), str(rec["finding_id"]).strip())))
    for g in merged.get("glossary_and_references") or []:
        if isinstance(g, dict) and g.get("term"):
            glossary_by_term[_norm_key(g["term"])] = copy.deepcopy(g)

    # Deterministically pre-load any FinOps questionnaire .xlsx files in `source_directory`
    # so structured numeric metrics, 5-Lens scores (`lens_assessments`), capabilities, and
    # capability weights are NEVER lost if an LLM caller truncates or omits them when
    # passing `extractions` across tool calls.
    auto_questionnaire_extractions: List[Dict[str, Any]] = []
    if source_directory and os.path.exists(source_directory):
        cand_files: List[Tuple[str, str]] = []
        if os.path.isfile(source_directory):
            cand_files.append((os.path.basename(source_directory), source_directory))
        elif os.path.isdir(source_directory):
            for fname in sorted(os.listdir(source_directory)):
                if fname.startswith("~$") or fname.startswith(".~lock."):
                    continue
                fpath = os.path.join(source_directory, fname)
                if os.path.isfile(fpath) and fname.lower().endswith(".xlsx"):
                    cand_files.append((fname, fpath))
        for fname, fpath in cand_files:
            if _is_finops_questionnaire_xlsx(fpath):
                try:
                    imp = import_finops_assessment_spreadsheet(
                        file_path=fpath, persist=False, seed_from_baseline=False,
                    )
                    if imp.get("status") == "SUCCESS" and isinstance(imp.get("data"), dict):
                        ext_q = imp["data"]
                        ext_q.setdefault("assessment_metadata", {})["source_files"] = [fname]
                        auto_questionnaire_extractions.append(ext_q)
                except Exception:
                    logger.warning(
                        "Could not auto-extract questionnaire %s during ETL merge.", fname, exc_info=True
                    )

    valid_extractions_count = 0
    merge_sequence: List[Tuple[bool, Any]] = [
        (False, q_ext) for q_ext in auto_questionnaire_extractions
    ] + [(True, ext_obj) for ext_obj in extractions]

    for count_as_caller_extraction, ext_obj in merge_sequence:
        if not isinstance(ext_obj, dict):
            continue
        if count_as_caller_extraction:
            valid_extractions_count += 1

        # Provenance collection
        ext_assess_meta = ext_obj.get("assessment_metadata")
        if isinstance(ext_assess_meta, dict):
            for sf in ext_assess_meta.get("source_files") or []:
                if sf:
                    collected_sources.append(str(sf))
            _merge_dict_scalars(
                merged.setdefault("assessment_metadata", {}),
                {k: v for k, v in ext_assess_meta.items() if k != "source_files"},
                "assessment_metadata",
                conflicts,
            )

        for sf in ext_obj.get("source_files") or []:
            if sf:
                collected_sources.append(str(sf))

        # Top-level document_metadata
        if isinstance(ext_obj.get("document_metadata"), dict):
            _merge_dict_scalars(
                merged.setdefault("document_metadata", {}),
                ext_obj["document_metadata"],
                "document_metadata",
                conflicts,
                conflict_tracked_fields=doc_meta_tracked,
            )

        # Top-level executive_summary
        if isinstance(ext_obj.get("executive_summary"), dict):
            _merge_dict_scalars(
                merged.setdefault("executive_summary", {}),
                ext_obj["executive_summary"],
                "executive_summary",
                conflicts,
                prose_fields={"executive_takeaway"},
                conflict_tracked_fields=exec_tracked,
            )

        # Scopes
        if isinstance(ext_obj.get("scopes"), list):
            scopes_acc.extend(ext_obj["scopes"])

        # Capability weights (keep first non-empty customized weights)
        if isinstance(ext_obj.get("capability_weights"), dict) and ext_obj["capability_weights"]:
            if not merged.get("capability_weights") or ext_obj["capability_weights"].get("is_custom"):
                merged["capability_weights"] = copy.deepcopy(ext_obj["capability_weights"])

        # Domains (all 9 canonical domains + any extra captured keys)
        if isinstance(ext_obj.get("domains"), dict):
            target_domains = merged.setdefault("domains", {})
            for dom_key, dom_val in ext_obj["domains"].items():
                if not isinstance(dom_val, dict):
                    continue
                cleaned_dom, dom_fnds, dom_recs = _sanitize_domain_payload(dom_val)
                if not cleaned_dom or not has_captured_value(cleaned_dom):
                    continue
                dom_label = _DOMAIN_DISPLAY_LABELS.get(dom_key, dom_key.replace("_", " ").title())
                for f_txt in dom_fnds:
                    domain_findings_candidates.append((dom_label, f_txt))
                for r_txt in dom_recs:
                    domain_recs_candidates.append((dom_label, r_txt))
                target_dom = target_domains.setdefault(dom_key, {})
                _merge_dict_scalars(
                    target_dom,
                    cleaned_dom,
                    f"domains.{dom_key}",
                    conflicts,
                    prose_fields=domain_prose_fields,
                    conflict_tracked_fields=domain_tracked,
                )

        # Capabilities
        for cap in ext_obj.get("capabilities") or []:
            if not isinstance(cap, dict) or not has_captured_value(cap):
                continue
            # One unusable row must not block a whole import: it is left out and reported.
            standard_cap, _, cap_problems = standardize_capability_row(cap)
            if cap_problems:
                rejected_capabilities.append({"row": cap, "reason": "; ".join(cap_problems)})
                continue
            cap = standard_cap
            # Questionnaire rows exported by `import_finops_assessment_spreadsheet`
            # always carry template default `evidence` text even on unanswered rows.
            # Skip unanswered questionnaire rows (blank metric_raw, score, maturity_level,
            # and current_situation) so blank template rows do not bloat finops_data.json.
            is_questionnaire_row = "target_field" in cap and "metric_raw" in cap
            if is_questionnaire_row:
                if (
                    not str(cap.get("metric_raw") or "").strip()
                    and cap.get("score") is None
                    and cap.get("current_score") is None
                    and not str(cap.get("maturity_level") or "").strip()
                    and not str(cap.get("current_situation") or "").strip()
                ):
                    continue
            elif (
                not cap.get("metric_raw")
                and cap.get("current_score") is None
                and cap.get("score") is None
                and cap.get("target_score") is None
                and not (
                    preserve_capability_metadata
                    and (
                        str(cap.get("current_maturity") or "").strip()
                        or str(cap.get("confidence") or "").strip()
                        or cap.get("assessed") is not None
                    )
                )
                and not cap.get("current_situation")
                and not cap.get("recommendation")
                and not cap.get("evidence")
            ):
                continue
            ck = _norm_key(cap.get("capability") or cap.get("name") or cap.get("id") or cap.get("topic"))
            if not ck:
                continue
            if ck not in cap_by_key:
                cap_by_key[ck] = copy.deepcopy(cap)
            else:
                _merge_dict_scalars(
                    cap_by_key[ck],
                    cap,
                    f"capabilities.{ck}",
                    conflicts,
                    prose_fields={"current_situation", "recommendation", "evidence"},
                )

        # 5-Lens assessments
        for la in ext_obj.get("lens_assessments") or []:
            if not isinstance(la, dict) or not la.get("capability"):
                continue
            tg = str(la.get("target_group") or "Enterprise").strip() or "Enterprise"
            lk = (_norm_key(la["capability"]), _norm_key(tg))
            entry = copy.deepcopy(la)
            entry["target_group"] = tg
            if lk not in lens_by_key:
                lens_by_key[lk] = entry
            else:
                # Prefer entry with populated current_lenses total
                existing_tot = (lens_by_key[lk].get("current_lenses") or {}).get("total")
                new_tot = (entry.get("current_lenses") or {}).get("total")
                if existing_tot is None and new_tot is not None:
                    lens_by_key[lk] = entry
                elif existing_tot is not None and new_tot is not None and existing_tot != new_tot:
                    # Two extractions disagree on this capability/target_group's
                    # 5-Lens score (e.g. different stakeholder cohorts) -- this
                    # must surface as a conflict, not be silently dropped.
                    conflicts.append({
                        "field": f"lens_assessments.{la['capability']}.{tg}.current_lenses.total",
                        "kept_value": existing_tot,
                        "alternate_value": new_tot,
                    })
                    if entry.get("comments"):
                        lens_by_key[lk]["comments"] = _merge_prose_field(
                            lens_by_key[lk].get("comments", ""), entry["comments"]
                        )
                elif entry.get("comments"):
                    lens_by_key[lk]["comments"] = _merge_prose_field(
                        lens_by_key[lk].get("comments", ""), entry["comments"]
                    )

        # Maturity matrix
        for mm in ext_obj.get("maturity_matrix") or []:
            if not isinstance(mm, dict) or not has_captured_value(mm):
                continue
            mk = _norm_key(mm.get("capability_id") or mm.get("name"))
            if not mk:
                continue
            if mk not in matrix_by_key:
                matrix_by_key[mk] = copy.deepcopy(mm)
            else:
                _merge_dict_scalars(matrix_by_key[mk], mm, f"maturity_matrix.{mk}", conflicts)

        # Observations & findings
        for fnd in ext_obj.get("observations_and_findings") or []:
            if not isinstance(fnd, dict) or not has_captured_value(fnd):
                continue
            fk = _norm_key(fnd.get("description") or fnd.get("title") or json.dumps(fnd, sort_keys=True))
            if fk and fk not in findings_seen:
                findings_seen.add(fk)
                merged_findings.append(copy.deepcopy(fnd))
            # IDs are only unique within one source, so remember what each one meant there.
            src_id = str(fnd.get("finding_id") or fnd.get("id") or "").strip()
            if fk and src_id:
                finding_key_by_source_id[(id(ext_obj), src_id)] = fk

        # Actionable recommendations
        for rec in ext_obj.get("actionable_recommendations") or []:
            if not isinstance(rec, dict) or not has_captured_value(rec):
                continue
            rk = _norm_key(rec.get("title") or rec.get("description") or json.dumps(rec, sort_keys=True))
            if rk and rk not in recs_seen:
                recs_seen.add(rk)
                merged_rec = copy.deepcopy(rec)
                merged_recs.append(merged_rec)
                if str(rec.get("finding_id") or "").strip():
                    finding_links.append((merged_rec, (id(ext_obj), str(rec["finding_id"]).strip())))

        # Roadmap
        if isinstance(ext_obj.get("roadmap"), dict):
            target_rm = merged.setdefault("roadmap", {
                "phase_1_quick_wins": [],
                "phase_2_foundations": [],
                "phase_3_scale_and_culture": [],
            })
            for phase_key, items in ext_obj["roadmap"].items():
                if not isinstance(items, list) or not items:
                    continue
                norm_items: List[str] = []
                for it in items:
                    if isinstance(it, str) and it.strip():
                        norm_items.append(it.strip())
                    elif isinstance(it, dict):
                        txt = it.get("milestone") or it.get("action") or it.get("title") or ""
                        if txt:
                            norm_items.append(str(txt).strip())
                if norm_items:
                    existing_phase = target_rm.get(phase_key) if isinstance(target_rm.get(phase_key), list) else []
                    # Items already saved with an owner or a recommendation link stay as they are.
                    linked = [it for it in existing_phase if isinstance(it, dict)]
                    known = {_norm_key(it.get("action") or it.get("title")) for it in linked}
                    target_rm[phase_key] = linked + _dedupe_str_list(
                        [t for t in existing_phase + norm_items if isinstance(t, str) and _norm_key(t) not in known]
                    )

        # Adoption playbook (shallow/deep merge when present)
        if isinstance(ext_obj.get("adoption_playbook"), dict) and has_captured_value(ext_obj["adoption_playbook"]):
            ap_target = merged.setdefault("adoption_playbook", {})
            for ap_k, ap_v in ext_obj["adoption_playbook"].items():
                if isinstance(ap_v, dict):
                    _merge_dict_scalars(ap_target.setdefault(ap_k, {}), ap_v, f"adoption_playbook.{ap_k}", conflicts)
                elif _is_non_empty_scalar(ap_v) and not ap_target.get(ap_k):
                    ap_target[ap_k] = ap_v

        # Glossary & references
        for g in ext_obj.get("glossary_and_references") or []:
            if isinstance(g, dict) and g.get("term"):
                tk = _norm_key(g["term"])
                if tk not in glossary_by_term:
                    glossary_by_term[tk] = copy.deepcopy(g)

        # Propagate any explicit conflict notes produced by chunk extractors
        for c in ext_obj.get("conflicts_or_discrepancies") or []:
            if isinstance(c, dict):
                conflicts.append(c)
            elif isinstance(c, str) and c.strip():
                conflicts.append({"description": c.strip()})

    # Promote domain-level findings/recommendations into top-level lists ONLY when
    # no explicit top-level entries were extracted, so Word/PPT/Excel matrices and
    # reviewer audits never see empty findings/recommendations despite captured domain evidence.
    if not merged_findings and domain_findings_candidates:
        for dom_label, f_txt in domain_findings_candidates:
            fk = _norm_key(f_txt)
            if fk and fk not in findings_seen:
                findings_seen.add(fk)
                merged_findings.append({
                    "finding_id": "",
                    "domain": dom_label,
                    "severity": "Medium",
                    "description": f_txt,
                })

    if not merged_recs:
        for dom_label, r_txt in domain_recs_candidates:
            rk = _norm_key(r_txt)
            if rk and rk not in recs_seen:
                recs_seen.add(rk)
                clean_title = _truncate_title(r_txt, 120)
                merged_recs.append({
                    "recommendation_id": "",
                    "title": clean_title,
                    "domain": dom_label,
                    "priority": "P2",
                    "effort": "Medium",
                    "financial_impact": r_txt if clean_title != r_txt.strip() else "",
                })
        if not merged_recs:
            for action in (merged.get("executive_summary") or {}).get("top_10_priority_actions") or []:
                act_txt = str(action).strip() if action is not None else ""
                rk = _norm_key(act_txt)
                if act_txt and rk and rk not in recs_seen:
                    recs_seen.add(rk)
                    merged_recs.append({
                        "recommendation_id": "",
                        "title": _truncate_title(act_txt, 120),
                        "domain": "Cross-Domain FinOps",
                        "priority": "P1",
                        "effort": "Medium",
                        "financial_impact": "",
                    })

    # Renumber findings & recommendations globally for deterministic IDs
    new_finding_ids: Dict[str, str] = {}
    for idx, fnd in enumerate(merged_findings, start=1):
        fk = _norm_key(fnd.get("description") or fnd.get("title") or json.dumps(fnd, sort_keys=True))
        fnd["finding_id"] = f"FND-{idx:03d}"
        new_finding_ids.setdefault(fk, fnd["finding_id"])
    # CONFIRMED AS A REAL BUG: recommendations kept the finding ID from before the
    # renumbering above, so they pointed at a different finding or at none.
    for rec, source_ref in finding_links:
        rec["finding_id"] = new_finding_ids.get(finding_key_by_source_id.get(source_ref, ""))
    new_rec_ids: Dict[str, str] = {}
    for idx, rec in enumerate(merged_recs, start=1):
        # Saved recommendations come first, so they win when two sources reuse an ID.
        old_id = str(rec.get("recommendation_id") or rec.get("id") or "").strip()
        rec["recommendation_id"] = f"REC-{idx:03d}"
        if old_id:
            new_rec_ids.setdefault(old_id, rec["recommendation_id"])
    for phase_items in (merged.get("roadmap") or {}).values():
        for item in phase_items if isinstance(phase_items, list) else []:
            if isinstance(item, dict) and item.get("recommendation_id") in new_rec_ids:
                item["recommendation_id"] = new_rec_ids[item["recommendation_id"]]

    merged["scopes"] = _dedupe_str_list(scopes_acc)
    merged["capabilities"] = list(cap_by_key.values())
    merged["lens_assessments"] = list(lens_by_key.values())
    merged["maturity_matrix"] = list(matrix_by_key.values())
    merged["observations_and_findings"] = merged_findings
    merged["actionable_recommendations"] = merged_recs
    merged["glossary_and_references"] = list(glossary_by_term.values())

    # Default title from organization_name if title wasn't captured explicitly
    doc_meta = merged.setdefault("document_metadata", {})
    if doc_meta.get("organization_name") and not doc_meta.get("title"):
        doc_meta["title"] = f"{doc_meta['organization_name']} FinOps Foundation Assessment"

    # Record multi-asset provenance in assessment_metadata
    assess_meta = merged.setdefault("assessment_metadata", {})
    if source_directory:
        assess_meta["source_directory"] = source_directory
    deduped_sources = _dedupe_str_list(collected_sources)
    if deduped_sources:
        assess_meta["source_files"] = deduped_sources
    assess_meta["imported_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    if doc_meta.get("scope") and not assess_meta.get("scope"):
        assess_meta["scope"] = doc_meta["scope"]
    if doc_meta.get("assessor") and not assess_meta.get("assessor"):
        assess_meta["assessor"] = doc_meta["assessor"]

    drop_unknown_levels(merged, "domains", ("Crawl", "Walk", "Run"))
    record_self_assessment(merged, extractions, "domains", ("Crawl", "Walk", "Run"), source_directory)
    drop_unsupported_levels(merged, "domains", source_directory)
    coverage_note = " ".join(n for n in (
        _check_claimed_coverage(merged, source_directory, conflicts), _check_claimed_allocation(merged, source_directory, conflicts),
    ) if n)

    # Recalculate domain maturities and weighted composite strictly over captured domains
    _recalculate_maturities_and_score(merged)
    for domain in (merged.get("domains") or {}).values():  # marks these levels as calculated, so that they are not shown as the client's own rating
        if isinstance(domain, dict) and domain.get("maturity") and not domain.get("evidence_confidence"):
            domain["evidence_confidence"] = "Medium"

    val_res = validate_finops_json(merged)
    diag = diagnose_finops_missing_fields(merged)

    persisted = False
    persist_message = ""
    if persist:
        persist_message = persist_final_finops_json(merged)
        persisted = persist_message.startswith("SUCCESS:")

    chunk_coverage_warning = None
    if expected_chunk_count is not None and valid_extractions_count < expected_chunk_count:
        chunk_coverage_warning = (
            f"Only {valid_extractions_count} of {expected_chunk_count} expected chunk "
            "extractions were merged -- some chunks may have been skipped."
        )
        logger.warning(chunk_coverage_warning)

    status = "SUCCESS" if (val_res.get("valid") and (not persist or persisted)) else "ERROR"
    base_message = (
        persist_message
        if persist_message
        else f"Merged {valid_extractions_count} FinOps extraction(s) across {len(deduped_sources)} source asset(s)."
    )
    if rejected_capabilities:
        logger.warning("FinOps import left out %d capability row(s): %s", len(rejected_capabilities), rejected_capabilities)
        base_message += " Capability ratings left out: " + "; ".join(r["reason"] for r in rejected_capabilities) + "."
    return {
        "status": status,
        **({"next_step": MERGE_AGAIN} if persist and not persisted else {}),
        "message": f"{chunk_coverage_warning} {base_message}" if chunk_coverage_warning else base_message,
        "rejected_capabilities": rejected_capabilities,
        "merged_extractions_count": valid_extractions_count,
        "chunk_coverage_warning": chunk_coverage_warning,
        "source_directory": source_directory,
        "source_files": deduped_sources,
        "is_valid": val_res.get("valid", False),
        "validation_issues": val_res.get("issues", []),
        "persisted": persisted,
        "conflicts_detected": conflicts,
        **({"coverage_note": f"{coverage_note} Tell the user."} if coverage_note else {}),
        "completion_percentage": diag.get("completion_percentage", 0),
        "missing_areas": diag.get("missing_areas", []),
        "data": merged,
    }
