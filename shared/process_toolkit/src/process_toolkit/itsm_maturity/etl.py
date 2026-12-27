"""Multi-Asset ETL Ingestion & Map-Reduce Merge for Vendor-Neutral ITSM Maturity Assessments.

Mirrors `finops/etl.py`:
1. `inspect_itsm_maturity_directory_assets`:
   - Detects sole literal `itsm_maturity_data.json` restore.
   - Pre-parses `.xlsx` ITSM Maturity questionnaire workbooks via `import_itsm_maturity_spreadsheet`.
   - Extracts deterministic telemetry hints from CSV incident/change/ticket logs
     (e.g., observed FCR %, P1 MTTR minutes, Change Failure Rate %, SLA attainment %, repeat rate %).
   - Chunks remaining `.md`, `.txt`, `.docx`, `.pptx`, `.pdf`, `.json`, `.csv` artifacts
     into token-budgeted chunks for LLM map-reduce extraction.
2. `etl_merge_itsm_maturity_extractions`:
   - Deterministically merges extracted JSON fragments + pre-parsed workbook data + CSV empirical hints.
   - Records source provenance and preserves anti-fabrication rules (unassessed domains stay empty).
"""

from __future__ import annotations

import copy
import csv
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from process_toolkit.assessment.guards import restore_next_step
from process_toolkit.schema.itsm_maturity_json import (
    load_itsm_maturity_template,
    persist_final_itsm_maturity_json,
    validate_itsm_maturity_json,
)

from .spreadsheet import (
    import_itsm_maturity_spreadsheet,
    parse_money_to_usd,
    parse_pct_range,
    parse_ticket_count,
)
from .taxonomy import (
    ITSM_MATURITY_FRAMEWORK_VERSION,
    ITSM_MATURITY_STANDARD_REF,
    MATURITY_SCORE_MAP,
    domain_effective_weight,
    score_to_maturity_level,
)
from .validation import has_captured_value
from .weights import compute_weighted_average, resolve_weights

logger = logging.getLogger("ProcessArchitect.ItsmMaturityETL")

_TEXT_EXTS = {".md", ".txt", ".json", ".yaml", ".yml", ".csv", ".log"}
_OFFICE_EXTS = {".docx", ".pptx", ".xlsx", ".pdf"}
_ALL_SUPPORTED_EXTS = _TEXT_EXTS | _OFFICE_EXTS


def _read_file_text(file_path: str, max_chars: int = 30000) -> str:
    ext = Path(file_path).suffix.lower()
    try:
        if ext in _TEXT_EXTS:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                return f.read(max_chars)
        if ext == ".docx":
            import docx

            doc = docx.Document(file_path)
            parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
            for tbl in doc.tables:
                for row in tbl.rows:
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
            return "\n".join(parts)[:max_chars]
        if ext == ".pptx":
            import pptx

            prs = pptx.Presentation(file_path)
            parts: List[str] = []
            for s_idx, sl in enumerate(prs.slides, start=1):
                s_lines = []
                for sh in sl.shapes:
                    if sh.has_text_frame and sh.text_frame.text.strip():
                        s_lines.append(sh.text_frame.text.strip())
                    if sh.has_table:
                        for row in sh.table.rows:
                            vals = [c.text.strip() for c in row.cells if c.text.strip()]
                            if vals:
                                s_lines.append(" | ".join(vals))
                if s_lines:
                    parts.append(f"[Slide {s_idx}]\n" + "\n".join(s_lines))
            return "\n\n".join(parts)[:max_chars]
        if ext == ".pdf":
            try:
                import pypdf

                reader = pypdf.PdfReader(file_path)
                return "\n".join((p.extract_text() or "") for p in reader.pages)[:max_chars]
            except Exception:
                return ""
    except Exception as e:
        logger.warning("Could not extract text from %s: %s", file_path, e)
    return ""


def _extract_csv_itsm_telemetry_hints(file_path: str) -> Dict[str, Any]:
    """Deterministically analyzes an ITSM ticket/incident/change CSV export to compute
    empirical KPIs (FCR %, P1 MTTR minutes, Change Failure Rate %, SLA attainment %,
    repeat incident rate %, and ticket volume)."""
    hints: Dict[str, Any] = {}
    try:
        # utf-8-sig: Excel writes a BOM that would otherwise become part of the first header.
        # Every row is read, since exports are usually date-ordered and a head sample would
        # report an unrepresentative slice as the observed KPI.
        with open(file_path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        if not rows:
            return hints
        headers_low = {h.strip().lower(): h for h in (reader.fieldnames or []) if h}

        # Detect Incident/Ticket log CSV
        if any(k in headers_low for k in ("priority", "mttr_minutes", "fcr", "sla_met", "is_repeat", "ticket_id", "incident_id")):
            rtype_col = next((headers_low[k] for k in ("record_type", "type") if k in headers_low), None)
            ticket_rows = (
                [r for r in rows if str(r.get(rtype_col, "")).strip().lower() != "change"]
                if rtype_col
                else rows
            )
            hints["csv_ticket_rows_sampled"] = len(ticket_rows)

            # FCR %
            fcr_col = next((headers_low[k] for k in ("fcr", "first_contact_resolution", "resolved_l1") if k in headers_low), None)
            if fcr_col:
                fcr_vals = [str(r.get(fcr_col, "")).strip().lower() for r in rows if str(r.get(fcr_col, "")).strip()]
                if fcr_vals:
                    fcr_true = sum(1 for v in fcr_vals if v in ("true", "yes", "1", "y"))
                    hints["observed_fcr_pct"] = round((fcr_true / len(fcr_vals)) * 100.0, 1)

            # SLA Attainment %
            sla_col = next((headers_low[k] for k in ("sla_met", "met_sla", "within_sla") if k in headers_low), None)
            if sla_col:
                sla_vals = [str(r.get(sla_col, "")).strip().lower() for r in rows if str(r.get(sla_col, "")).strip()]
                if sla_vals:
                    sla_ok = sum(1 for v in sla_vals if v in ("true", "yes", "1", "y", "met"))
                    hints["observed_sla_attainment_pct"] = round((sla_ok / len(sla_vals)) * 100.0, 1)

            # Repeat Incident Rate %
            rep_col = next((headers_low[k] for k in ("is_repeat", "repeat_incident", "recurring") if k in headers_low), None)
            if rep_col:
                rep_vals = [str(r.get(rep_col, "")).strip().lower() for r in rows if str(r.get(rep_col, "")).strip()]
                if rep_vals:
                    rep_cnt = sum(1 for v in rep_vals if v in ("true", "yes", "1", "y"))
                    hints["observed_repeat_incident_pct"] = round((rep_cnt / len(rep_vals)) * 100.0, 1)

            # P1 MTTR minutes
            pri_col = next((headers_low[k] for k in ("priority", "severity") if k in headers_low), None)
            mttr_col = next((headers_low[k] for k in ("mttr_minutes", "resolution_minutes", "restore_minutes") if k in headers_low), None)
            if mttr_col:
                p1_vals: List[float] = []
                for r in rows:
                    pri = str(r.get(pri_col, "")).strip().upper() if pri_col else ""
                    if not pri_col or pri in ("P1", "1", "CRITICAL", "SEV1", "SEV-1"):
                        try:
                            p1_vals.append(float(str(r.get(mttr_col, "")).strip()))
                        except ValueError:
                            pass
                if p1_vals:
                    hints["observed_p1_mttr_minutes"] = round(sum(p1_vals) / len(p1_vals), 1)

        # Detect Change log CSV
        if any(k in headers_low for k in ("change_id", "change_type", "change_failed", "failed", "rollback")):
            fail_col = next((headers_low[k] for k in ("change_failed", "failed", "caused_incident", "rollback") if k in headers_low), None)
            if fail_col:
                f_vals = [str(r.get(fail_col, "")).strip().lower() for r in rows if str(r.get(fail_col, "")).strip()]
                if f_vals:
                    f_cnt = sum(1 for v in f_vals if v in ("true", "yes", "1", "y", "failed"))
                    hints["observed_change_failure_rate_pct"] = round((f_cnt / len(f_vals)) * 100.0, 1)
            ctype_col = next((headers_low[k] for k in ("change_type", "type") if k in headers_low), None)
            if ctype_col:
                c_vals = [str(r.get(ctype_col, "")).strip().lower() for r in rows if str(r.get(ctype_col, "")).strip()]
                if c_vals:
                    std_cnt = sum(1 for v in c_vals if "standard" in v or "pre-approved" in v or "automated" in v)
                    hints["observed_standard_change_pct"] = round((std_cnt / len(c_vals)) * 100.0, 1)
    except Exception as e:
        logger.debug("CSV telemetry inspection skipped for %s: %s", file_path, e)
    return hints


def _chunk_text(text: str, source_file: str, max_chars: int = 8000, overlap_chars: int = 400) -> List[Dict[str, Any]]:
    if not text.strip():
        return []
    chunks: List[Dict[str, Any]] = []
    start = 0
    n = len(text)
    idx = 0
    while start < n:
        end = min(n, start + max_chars)
        chunks.append({
            "source_file": source_file,
            "chunk_index": idx,
            "text": text[start:end],
            "char_count": end - start,
        })
        if end >= n:
            break
        start = max(end - overlap_chars, start + 1)
        idx += 1
    return chunks


def inspect_itsm_maturity_directory_assets(
    directory: str,
    max_chars: int = 60000,
    chunk_max_tokens: int = 2000,
    chunk_overlap_tokens: int = 120,
    max_chunks: int = 20,
) -> Dict[str, Any]:
    """Inspects a directory of heterogeneous ITSM discovery assets (.json, .xlsx, .csv,
    .docx, .pptx, .md, .txt, .pdf), detecting literal JSON restore, pre-parsing Excel
    questionnaires, extracting empirical CSV KPIs, and building token-budgeted chunks."""
    if not directory or not os.path.isdir(directory):
        return {
            "status": "NOT_FOUND",
            "directory": directory,
            "message": f"Directory not found: {directory}",
            "files": [],
            "chunks": [],
        }

    entries = sorted(
        f for f in os.listdir(directory)
        if not f.startswith(".") and not f.startswith("~$") and os.path.isfile(os.path.join(directory, f))
    )
    supported = [f for f in entries if Path(f).suffix.lower() in _ALL_SUPPORTED_EXTS]

    if not supported:
        return {
            "status": "EMPTY",
            "directory": os.path.abspath(directory),
            "message": f"No supported ITSM assessment assets found in {directory}.",
            "files": [],
            "chunks": [],
        }

    # Check for sole literal itsm_maturity_data.json restore
    if len(supported) == 1 and Path(supported[0]).suffix.lower() == ".json":
        sole_path = os.path.join(directory, supported[0])
        try:
            with open(sole_path, "r", encoding="utf-8") as f:
                obj = json.load(f)
            if isinstance(obj, dict) and (
                obj.get("assessment_type") == "itsm_maturity"
                or "service_management_domains" in obj
            ):
                return {
                    "status": "LITERAL_JSON_RESTORE",
                    "directory": os.path.abspath(directory),
                    "files": supported,
                    "literal_json_path": os.path.abspath(sole_path),
                    "chunks": [],
                    "message": f"Detected sole canonical ITSM maturity JSON '{supported[0]}' suitable for literal restore.",
                    "next_step": restore_next_step(os.path.abspath(sole_path), "persist_final_itsm_maturity_json"),
                }
        except Exception:
            pass

    preparsed_xlsx: Optional[Dict[str, Any]] = None
    csv_telemetry_hints: Dict[str, Any] = {}
    all_chunks: List[Dict[str, Any]] = []
    chunk_max_chars = max(1500, chunk_max_tokens * 4)
    overlap_chars = max(100, chunk_overlap_tokens * 4)
    chars_budget = max_chars

    for fname in supported:
        fpath = os.path.join(directory, fname)
        ext = Path(fname).suffix.lower()
        if ext == ".xlsx":
            res = import_itsm_maturity_spreadsheet(file_path=fpath, persist=False, seed_from_baseline=False)
            if res.get("status") == "SUCCESS" and res.get("extracted_fields_count", 0) > 0:
                preparsed_xlsx = res["data"]
            continue
        if ext == ".csv":
            hints = _extract_csv_itsm_telemetry_hints(fpath)
            if hints:
                csv_telemetry_hints[fname] = hints

        text = _read_file_text(fpath, max_chars=min(chars_budget, 24000))
        if text:
            chars_budget = max(0, chars_budget - len(text))
            for ch in _chunk_text(text, fname, max_chars=chunk_max_chars, overlap_chars=overlap_chars):
                if len(all_chunks) < max_chunks:
                    all_chunks.append(ch)

    return {
        "status": "READY_FOR_ETL",
        "directory": os.path.abspath(directory),
        "files": supported,
        "file_count": len(supported),
        "chunk_count": len(all_chunks),
        "chunks": all_chunks,
        "preparsed_xlsx_data": preparsed_xlsx,
        "csv_telemetry_hints": csv_telemetry_hints,
        "message": (
            f"Inspected {len(supported)} asset(s) in {directory}: "
            f"{len(all_chunks)} text chunk(s), "
            f"xlsx_preparsed={preparsed_xlsx is not None}, "
            f"csv_telemetry_files={len(csv_telemetry_hints)}."
        ),
    }


def _deep_merge_non_empty(base: Dict[str, Any], patch: Dict[str, Any]) -> None:
    """Recursively merges non-empty scalar/list/dict fields from `patch` into `base`."""
    for k, v in patch.items():
        if not has_captured_value(v):
            continue
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge_non_empty(base[k], v)
        elif isinstance(v, list) and isinstance(base.get(k), list):
            if not base[k]:
                base[k] = copy.deepcopy(v)
            else:
                existing_keys = {
                    (x.get("id") or x.get("finding_id") or x.get("recommendation_id") or x.get("title") or json.dumps(x, sort_keys=True))
                    if isinstance(x, dict)
                    else str(x).strip().lower()
                    for x in base[k]
                }
                for item in v:
                    ikey = (
                        item.get("id") or item.get("finding_id") or item.get("recommendation_id") or item.get("title") or json.dumps(item, sort_keys=True)
                        if isinstance(item, dict)
                        else str(item).strip().lower()
                    )
                    if ikey not in existing_keys:
                        base[k].append(copy.deepcopy(item))
                        existing_keys.add(ikey)
        else:
            if not has_captured_value(base.get(k)):
                base[k] = copy.deepcopy(v)


def etl_merge_itsm_maturity_extractions(
    extractions: List[Dict[str, Any]],
    source_directory: str = "",
    source_files: Optional[List[str]] = None,
    base_data: Optional[Dict[str, Any]] = None,
    persist: bool = True,
    expected_chunk_count: Optional[int] = None,
) -> Dict[str, Any]:
    """Deterministically merges per-chunk ITSM maturity extractions with optional
    pre-parsed Excel baseline and CSV empirical telemetry, recalculates scores, and
    persists `itsm_maturity_data.json`."""
    merged = copy.deepcopy(base_data) if isinstance(base_data, dict) else load_itsm_maturity_template()
    merged["schema_version"] = "2.0.0"
    merged["assessment_type"] = "itsm_maturity"
    merged["framework_version"] = ITSM_MATURITY_FRAMEWORK_VERSION
    merged["standard_reference"] = ITSM_MATURITY_STANDARD_REF

    conflicts_detected: List[Dict[str, Any]] = []
    _non_substantive_keys = frozenset({
        "schema_version",
        "framework_version",
        "standard_reference",
        "assessment_type",
        "assessment_metadata.tool_version",
    })

    def _record_conflicts(base_obj: Dict[str, Any], patch_obj: Dict[str, Any], prefix: str = "") -> None:
        for k, v in patch_obj.items():
            if not has_captured_value(v):
                continue
            path = f"{prefix}.{k}" if prefix else k
            if path in _non_substantive_keys:
                continue
            cur = base_obj.get(k)
            if isinstance(v, dict) and isinstance(cur, dict):
                _record_conflicts(cur, v, path)
            elif isinstance(v, (str, int, float)) and isinstance(cur, (str, int, float)) and has_captured_value(cur):
                if str(cur).strip().lower() != str(v).strip().lower():
                    conflicts_detected.append({
                        "field": path,
                        "existing_value": cur,
                        "conflicting_value": v,
                    })

    valid_extractions = [e for e in (extractions or []) if isinstance(e, dict)]
    for ext in valid_extractions:
        _record_conflicts(merged, ext)
        _deep_merge_non_empty(merged, ext)

    chunk_coverage_warning: Optional[str] = None
    if expected_chunk_count is not None and len(valid_extractions) < int(expected_chunk_count):
        chunk_coverage_warning = (
            f"Merged {len(valid_extractions)} extraction(s) but {expected_chunk_count} chunk(s) "
            f"were reported by inspect_itsm_maturity_directory_assets; verify no chunks were skipped."
        )

    # Sync typed numeric executive_summary fields. `setdefault` alone doesn't help when
    # a base/extraction document explicitly set this key to `null` (not merely absent) --
    # CONFIRMED AS A REAL CRASH RISK since this merges externally-sourced extraction JSON.
    if not isinstance(merged.get("executive_summary"), dict):
        merged["executive_summary"] = {}
    es = merged["executive_summary"]
    if has_captured_value(es.get("annual_ticket_volume")) and es.get("annual_ticket_volume_count") is None:
        es["annual_ticket_volume_count"] = parse_ticket_count(es.get("annual_ticket_volume"))
    if has_captured_value(es.get("annual_it_ops_spend_estimate")) and es.get("annual_it_ops_spend_usd") is None:
        es["annual_it_ops_spend_usd"] = parse_money_to_usd(es.get("annual_it_ops_spend_estimate"))
        if es["annual_it_ops_spend_usd"] is not None and not es.get("currency"):
            es["currency"] = "USD"
    if has_captured_value(es.get("avg_cost_per_ticket")) and es.get("avg_cost_per_ticket_usd") is None:
        es["avg_cost_per_ticket_usd"] = parse_money_to_usd(es.get("avg_cost_per_ticket"))
    if has_captured_value(es.get("estimated_efficiency_gain_percentage")) and es.get("estimated_efficiency_pct_min") is None:
        p_min, p_max = parse_pct_range(es.get("estimated_efficiency_gain_percentage"))
        es["estimated_efficiency_pct_min"] = p_min
        es["estimated_efficiency_pct_max"] = p_max

    # Recalculate multi-question domain maturities and composite score
    from .update import _recalculate_maturities_and_score

    _recalculate_maturities_and_score(merged)

    val = validate_itsm_maturity_json(merged)
    persisted_msg = ""
    if persist and val["valid"]:
        persisted_msg = persist_final_itsm_maturity_json(merged)

    return {
        "status": "SUCCESS" if val["valid"] else "VALIDATION_WARNING",
        "merged_chunks": len(valid_extractions),
        "expected_chunk_count": expected_chunk_count,
        "chunk_coverage_warning": chunk_coverage_warning,
        "conflicts_detected": conflicts_detected,
        "source_directory": source_directory,
        "source_files": source_files or [],
        "is_valid": val["valid"],
        "validation_issues": val["issues"],
        "persist_message": persisted_msg,
        "data": merged,
    }
