"""Multi-Asset ETL Ingestion & Deterministic Map-Reduce Merge for Cybersecurity Maturity
Assessments (C2M2 v2.1 & NIST CSF 2.0).

Supports:
1. `inspect_directory_assets`:
   - Detects sole literal `c2m2_data.json` / `nist_csf_data.json` restore.
   - Pre-parses `.xlsx` questionnaire workbooks via `import_spreadsheet`.
   - Extracts deterministic cybersecurity telemetry hints from CSV vulnerability/SOC/IAM exports
     (Critical Vuln Patch SLA %, MTTD hours, MTTR containment hours, MFA %, EDR/SIEM %, PAM %,
      Phishing Click %, Backup Recovery Pass %, Asset Inventory %, Third-Party Assessment %).
   - Chunks remaining `.md`, `.txt`, `.docx`, `.pptx`, `.pdf`, `.json`, `.csv` assets.
2. `etl_merge_extractions`:
   - Deterministically merges partial extraction fragments + pre-parsed Excel + CSV empirical hints.
   - Tracks provenance (`source_files`) and flags narrative-vs-telemetry discrepancies without
     fabricating unassessed domains/functions.
"""

from __future__ import annotations

import copy
import csv
import json
import logging
import math
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from process_toolkit.assessment.text_metrics import next_record_id

from .areas import convert_former_items, norm
from .field_names import use_standard_field_names
from .json_store import fill_empty_sections, load_template, persist_final_json, validate_json
from .parsing import parse_kpi_value
from .practice_evaluation import (
    captured_responses,
    find_practice,
    normalize_response,
    response_issues,
    set_response,
)
from .spec import CyberFrameworkSpec
from .spreadsheet import import_spreadsheet
from .update import parse_metrics_from_text, recalculate_maturities_and_score, set_kpi_value, sync_typed_executive_fields
from .validation import has_captured_value

logger = logging.getLogger("ProcessArchitect.CyberMaturityETL")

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
            parts = []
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


# Rows a control does not apply to, or has no result for, say nothing about its pass rate.
_NOT_A_RESULT = frozenset({"", "-", "n/a", "na", "none", "null", "unknown", "not applicable", "not tested", "pending", "exempt"})


def extract_csv_cyber_telemetry_hints(file_path: str) -> Dict[str, Any]:
    """Deterministically analyzes a security operations / vulnerability / IAM CSV export to compute
    empirical cybersecurity KPIs."""
    hints: Dict[str, Any] = {}
    try:
        with open(file_path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        if not rows:
            return hints
        headers = {h.strip().lower(): h for h in (reader.fieldnames or []) if h}
        hints["csv_rows_sampled"] = len(rows)

        def _only(rows_in: List[Dict[str, Any]], col_names: Tuple[str, ...], wanted: str) -> List[Dict[str, Any]]:
            """Rows whose `col_names` value matches `wanted`; every row when the export has no such column."""
            col = next((headers[k] for k in col_names if k in headers), None)
            return [r for r in rows_in if re.search(wanted, str(r.get(col) or ""), re.IGNORECASE)] if col else rows_in

        def _bool_rate(col_names: Tuple[str, ...], true_vals: Tuple[str, ...] = ("true", "yes", "1", "y", "met", "pass", "passed", "enabled", "enrolled", "vaulted"), sample: Optional[List[Dict[str, Any]]] = None) -> Optional[float]:
            col = next((headers[k] for k in col_names if k in headers), None)
            if not col:
                return None
            vals = [str(r.get(col) or "").strip().lower() for r in (rows if sample is None else sample)]
            vals = [v for v in vals if v not in _NOT_A_RESULT]
            if not vals:
                return None
            ok = sum(1 for v in vals if v in true_vals)
            return round((ok / len(vals)) * 100.0, 1)

        def _mean_float(col_names: Tuple[str, ...]) -> Optional[float]:
            col = next((headers[k] for k in col_names if k in headers), None)
            if not col:
                return None
            nums: List[float] = []
            for r in rows:
                try:
                    fv = float(str(r.get(col, "")).strip())
                    if math.isfinite(fv):
                        nums.append(fv)
                except ValueError:
                    pass
            return round(sum(nums) / len(nums), 1) if nums else None

        # Vulnerability / Patch SLA %. A plain "severity" column rates the vulnerability only in a
        # vulnerability export; in an incident export it rates the incident.
        severity_cols = ("vuln_severity", "vulnerability_severity", "cve_severity", "cvss_severity")
        if any(re.search(r"cve|cvss|vuln(?!_sla)|plugin", h) for h in headers):
            severity_cols += ("severity", "criticality")
        vuln_rate = _bool_rate(("patched_within_sla", "patch_sla_met", "vuln_sla_met", "remediated_in_sla", "within_sla"),
                               sample=_only(rows, severity_cols, r"\bcritical\b"))
        if vuln_rate is not None:
            hints["observed_critical_vuln_patch_sla_pct"] = vuln_rate

        # MTTD / MTTR hours
        mttd = _mean_float(("mttd_hours", "detect_hours", "time_to_detect_hours"))
        if mttd is not None:
            hints["observed_mttd_hours"] = mttd
        mttr = _mean_float(("mttr_hours", "mttr_containment_hours", "contain_hours", "containment_hours"))
        if mttr is not None:
            hints["observed_mttr_containment_hours"] = mttr

        # MFA coverage %
        mfa = _bool_rate(("mfa_enabled", "mfa_enrolled", "phishing_resistant_mfa"))
        if mfa is not None:
            hints["observed_mfa_coverage_pct"] = mfa

        # EDR / SIEM coverage %
        edr_only = _bool_rate(("edr_installed", "edr_deployed", "edr_siem_covered", "telemetry_covered"))
        siem_only = _bool_rate(("siem_ingested", "siem_logging"))
        if edr_only is not None and siem_only is not None:
            hints["observed_edr_siem_coverage_pct"] = round((edr_only + siem_only) / 2.0, 1)
            hints["observed_edr_only_pct"], hints["observed_siem_only_pct"] = edr_only, siem_only
        elif edr_only is not None:
            hints["observed_edr_siem_coverage_pct"] = edr_only
        elif siem_only is not None:
            hints["observed_edr_siem_coverage_pct"] = siem_only

        # PAM coverage %
        pam = _bool_rate(("pam_vaulted", "privileged_in_pam", "jit_enabled"))
        if pam is not None:
            hints["observed_pam_coverage_pct"] = pam

        # Phishing click rate %
        phish = _bool_rate(("phishing_clicked", "clicked_phish", "sim_clicked"), ("true", "yes", "1", "y", "clicked"))
        if phish is not None:
            hints["observed_phishing_click_rate_pct"] = phish

        # Backup recovery test pass %
        bkp = _bool_rate(("backup_test_passed", "backup_restore_verified", "recovery_passed", "immutable_backup_verified"))
        if bkp is not None:
            hints["observed_backup_recovery_pass_pct"] = bkp

        # Third-party assessed %
        tprm = _bool_rate(("vendor_assessed", "third_party_assessed", "annual_assessment_complete"),
                          sample=_only(rows, ("vendor_tier", "tier", "supplier_tier"), r"^\s*(?:t(?:ier)?[\s_-]*)?(?:1|one)\s*$"))
        if tprm is not None:
            hints["observed_third_party_assessed_pct"] = tprm

        # Asset inventory completeness %
        asset = _bool_rate(("in_asset_inventory", "cmdb_tracked", "asset_inventoried"))
        if asset is not None:
            hints["observed_asset_inventory_pct"] = asset

    except Exception as e:
        logger.debug("CSV security telemetry inspection skipped for %s: %s", file_path, e)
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


def inspect_directory_assets(
    spec: CyberFrameworkSpec,
    directory: str,
    max_chars: int = 60000,
    chunk_max_tokens: int = 2000,
    chunk_overlap_tokens: int = 120,
    max_chunks: int = 20,
) -> Dict[str, Any]:
    """Inspects a directory of heterogeneous cybersecurity assessment assets."""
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
            "message": f"No supported {spec.display_name} assessment assets found in {directory}.",
            "files": [],
            "chunks": [],
        }

    # Check for sole literal master JSON restore
    if len(supported) == 1 and Path(supported[0]).suffix.lower() == ".json":
        sole_path = os.path.join(directory, supported[0])
        try:
            with open(sole_path, "r", encoding="utf-8") as f:
                obj = json.load(f)
            if isinstance(obj, dict) and (
                obj.get("assessment_type") == spec.schema_type
                or spec.domains_key in obj
            ):
                from .source_facts import forget_source_facts

                forget_source_facts()  # the file is restored as it is
                return {
                    "status": "LITERAL_JSON_RESTORE",
                    "directory": os.path.abspath(directory),
                    "files": supported,
                    "literal_json_path": os.path.abspath(sole_path),
                    "chunks": [],
                    "message": f"Detected sole canonical {spec.display_name} JSON '{supported[0]}' suitable for literal restore.",
                    # Not the data itself: an agent that typed it again lost a rated category.
                    "next_step": (
                        f'Call the persist tool with json_content={json.dumps({"literal_json_path": os.path.abspath(sole_path)})}. It saves the file as it is; never type its content.'
                    ),
                    "report_note": "This is a saved assessment that was restored. No source document or telemetry was read again.",
                }
        except Exception:
            pass

    preparsed_xlsx: Optional[Dict[str, Any]] = None
    csv_telemetry_hints: Dict[str, Any] = {}
    all_chunks: List[Dict[str, Any]] = []
    chunk_max_chars = max(1500, chunk_max_tokens * 4)
    overlap_chars = max(100, chunk_overlap_tokens * 4)
    chars_budget = max_chars
    not_fully_read: List[str] = []
    workbooks_read: List[str] = []

    for fname in supported:
        fpath = os.path.join(directory, fname)
        ext = Path(fname).suffix.lower()
        if ext == ".xlsx":
            res = import_spreadsheet(spec, file_path=fpath, persist=False, seed_from_baseline=False)
            if res.get("status") == "SUCCESS" and res.get("extracted_fields_count", 0) > 0:
                if preparsed_xlsx is None:
                    preparsed_xlsx = res["data"]
                else:
                    _merge_dict_prefer_captured(preparsed_xlsx, res["data"])
                workbooks_read.append(fname)
                continue
            # Non-questionnaire workbook: fall through to text chunk extraction below
        if ext == ".csv":
            hints = extract_csv_cyber_telemetry_hints(fpath)
            if hints:
                csv_telemetry_hints[fname] = hints

        limit = min(chars_budget, 24000)
        text = _read_file_text(fpath, max_chars=limit + 1)
        cut_short = len(text) > limit
        text = text[:limit]
        if text:
            chars_budget = max(0, chars_budget - len(text))
            for ch in _chunk_text(text, fname, max_chars=chunk_max_chars, overlap_chars=overlap_chars):
                if len(all_chunks) < max_chunks:
                    all_chunks.append(ch)
                else:
                    cut_short = True
        if cut_short:
            not_fully_read.append(fname)

    return {
        "status": "READY_FOR_ETL",
        "directory": os.path.abspath(directory),
        "files": supported,
        "file_count": len(supported),
        "chunk_count": len(all_chunks),
        "chunks": all_chunks,
        "preparsed_xlsx_data": preparsed_xlsx,
        "workbooks_read": workbooks_read,
        "csv_telemetry_hints": csv_telemetry_hints,
        "files_not_fully_read": not_fully_read,
        "message": f"Found {len(supported)} asset(s) ({len(all_chunks)} chunk(s)) ready for {spec.display_name} ETL extraction."
        + (f" Too large to read completely, so tell the user: {', '.join(not_fully_read)}." if not_fully_read else ""),
    }


def _merge_dict_prefer_captured(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
    for k, v in src.items():
        if not has_captured_value(v):
            continue
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge_dict_prefer_captured(dst[k], v)
        elif isinstance(v, list) and isinstance(dst.get(k), list):
            if k in ("practice_assessments", "category_assessments"):
                by_id: Dict[str, Dict[str, Any]] = {}
                for row in dst[k]:
                    if isinstance(row, dict):
                        rk = str(row.get("id") or row.get("practice") or row.get("category") or row.get("name") or "").strip().lower()
                        if rk:
                            by_id[rk] = row
                for item in v:
                    if not isinstance(item, dict):
                        continue
                    rk = str(item.get("id") or item.get("practice") or item.get("category") or item.get("name") or "").strip().lower()
                    if rk and rk in by_id:
                        target = by_id[rk]
                        for fk, fv in item.items():
                            if not has_captured_value(fv):
                                continue
                            if fk in ("current_situation", "notes", "evidence", "recommendation") and has_captured_value(target.get(fk)):
                                if str(fv).strip() not in str(target[fk]):
                                    target[fk] = f"{target[fk]}; {fv}"
                            elif not has_captured_value(target.get(fk)):
                                target[fk] = copy.deepcopy(fv)
                    else:
                        cloned = copy.deepcopy(item)
                        dst[k].append(cloned)
                        if rk:
                            by_id[rk] = cloned
                continue
            existing = {json.dumps(x, sort_keys=True) if isinstance(x, dict) else str(x) for x in dst[k]}
            for item in v:
                key = json.dumps(item, sort_keys=True) if isinstance(item, dict) else str(item)
                if key not in existing:
                    dst[k].append(copy.deepcopy(item))
                    existing.add(key)
        else:
            if not has_captured_value(dst.get(k)):
                dst[k] = copy.deepcopy(v)


def _separate_colliding_ids(merged: Dict[str, Any], frag: Dict[str, Any]) -> Dict[str, Any]:
    """Each chunk numbers its own FIND-01 and REC-01, so records that are not the same get a free ID.

    References inside the fragment follow the new IDs. A record with the same ID and title is the
    same record: its new details are merged and it is not added twice.
    """
    frag = copy.deepcopy(frag)
    renamed: Dict[str, str] = {}
    for key, prefix in (("observations_and_findings", "FIND"), ("actionable_recommendations", "REC")):
        existing = [r for r in merged.get(key) or [] if isinstance(r, dict)]
        kept: List[Any] = []
        for rec in frag.get(key) or [] if isinstance(frag.get(key), list) else []:
            if not isinstance(rec, dict):
                continue
            rid = str(rec.get("id") or "").strip()
            title = norm(rec.get("title") or rec.get("description"))
            twin = next((r for r in existing if title and norm(r.get("title") or r.get("description")) == title), None)
            clash = next((r for r in [*existing, *kept] if rid and str(r.get("id") or "").strip() == rid), None)
            if twin is not None:
                if rid and twin.get("id") and rid != twin["id"]:
                    renamed[rid] = str(twin["id"])
                if rec.get("finding_id") in renamed:
                    rec["finding_id"] = renamed[rec["finding_id"]]
                _merge_dict_prefer_captured(twin, {k: v for k, v in rec.items() if k != "id"})
                continue
            if clash is not None:
                rec["id"] = renamed[rid] = next_record_id([*existing, *kept, *(r for r in frag[key] if isinstance(r, dict))], prefix)
            if rec.get("finding_id") in renamed:
                rec["finding_id"] = renamed[rec["finding_id"]]
            kept.append(rec)
        if key in frag:
            frag[key] = kept
    roadmap = frag.get("roadmap")
    if renamed and isinstance(roadmap, dict):
        pattern = re.compile("|".join(rf"(?<![\w-]){re.escape(i)}(?![\w-])" for i in renamed))
        for phase, lines in roadmap.items():
            if isinstance(lines, list):
                roadmap[phase] = [pattern.sub(lambda m: renamed[m.group(0)], str(ln)) for ln in lines]
    return frag


def _merge_practice_responses(spec: CyberFrameworkSpec, merged: Dict[str, Any], frag: Dict[str, Any]) -> List[str]:
    """Moves the fragment's practice responses into `merged`. The first response stays; others are reported."""
    rows = frag.pop(spec.responses_key, None)
    notes: List[str] = []
    for row in rows if spec.sub_practices and isinstance(rows, list) else []:
        if not isinstance(row, dict) or not str(row.get("response") or "").strip():
            continue
        problems = response_issues(spec, {spec.responses_key: [row]})
        if problems:
            notes.append(f"Left out: {problems[0]}")
            continue
        practice, response = find_practice(spec, row["id"]), normalize_response(row["response"])
        kept = captured_responses(spec, merged).get(practice.id)
        if kept is None:
            set_response(spec, merged, practice.id, response, str(row["notes"]) if row.get("notes") else None)
        elif kept["response"] != response:
            notes.append(f"{practice.id}: sources disagree ({kept['response']} and {response}); kept {kept['response']}.")
    return notes


def _apply_csv_hints(
    spec: CyberFrameworkSpec,
    merged: Dict[str, Any],
    csv_hints: Dict[str, Any],
    conflicts: List[str],
) -> None:
    hint_to_kpi = {
        "observed_critical_vuln_patch_sla_pct": ("critical_vuln_patch_sla_percentage", "%"),
        "observed_mttd_hours": ("mttd_hours", " hrs"),
        "observed_mttr_containment_hours": ("mttr_containment_hours", " hrs"),
        "observed_mfa_coverage_pct": ("mfa_coverage_percentage", "%"),
        "observed_edr_siem_coverage_pct": ("edr_siem_asset_coverage_percentage", "%"),
        "observed_pam_coverage_pct": ("privileged_access_pam_percentage", "%"),
        "observed_phishing_click_rate_pct": ("phishing_simulation_click_rate_percentage", "%"),
        "observed_backup_recovery_pass_pct": ("backup_recovery_test_success_percentage", "%"),
        "observed_third_party_assessed_pct": ("third_party_tier1_assessed_percentage", "%"),
        "observed_asset_inventory_pct": ("asset_inventory_completeness_percentage", "%"),
    }
    op_kpis = merged.setdefault("operational_kpis", {})
    for fname, file_hints in (csv_hints or {}).items():
        if not isinstance(file_hints, dict):
            continue
        for hk, (kpi_field, suffix) in hint_to_kpi.items():
            obs_val = file_hints.get(hk)
            if obs_val is None:
                continue
            obs_str = f"{obs_val}{suffix}"
            existing = op_kpis.get(kpi_field)
            d_key, _ = spec.kpi_domain_map.get(kpi_field, ("", ""))
            if not has_captured_value(existing) and d_key:
                existing = (merged.get(spec.domains_key) or {}).get(d_key, {}).get(kpi_field)
            if has_captured_value(existing):
                ex_num = parse_kpi_value(kpi_field, existing)
                if "(Observed in" in str(existing):
                    # Two exports measured this: keep the first and say so when they disagree.
                    if ex_num is not None and abs(ex_num - float(obs_val)) >= 3.0:
                        conflicts.append(
                            f"Telemetry exports disagree on {kpi_field}: kept '{existing}'; '{fname}' observed '{obs_str}'."
                        )
                    continue
                # An extractor that counted one column of this export has measured it too; nobody claimed that number.
                own_columns = [file_hints.get(k) for k in ("observed_edr_only_pct", "observed_siem_only_pct")] if hk == "observed_edr_siem_coverage_pct" else []
                counted_here = ex_num is not None and any(isinstance(v, (int, float)) and abs(ex_num - v) < 0.1 for v in own_columns)
                if ex_num is not None and abs(ex_num - float(obs_val)) >= 3.0 and not counted_here:
                    combined = f"{existing} (Claimed) vs {obs_str} (Observed in {fname})"
                    set_kpi_value(spec, merged, kpi_field, combined)
                    conflicts.append(
                        f"Telemetry discrepancy on {kpi_field}: narrative claimed '{existing}' vs CSV '{fname}' observed '{obs_str}'."
                    )
                    continue
            set_kpi_value(spec, merged, kpi_field, f"{obs_str} (Observed in {fname})")


def _drop_misfiled_log_coverage(spec: CyberFrameworkSpec, merged: Dict[str, Any]) -> None:
    """Clears an EDR/SIEM claim that is really the share of firewalls sending logs, which an extractor has filed there."""
    kpi = "edr_siem_asset_coverage_percentage"
    claimed = parse_kpi_value(kpi, (merged.get("operational_kpis") or {}).get(kpi))
    if claimed is None:
        return
    texts = [str(v) for f in merged.get("observations_and_findings") or [] if isinstance(f, dict) for v in (f.get("title"), f.get("description")) if v]
    gaps = (merged.get("executive_summary") or {}).get("critical_gaps")
    texts += [str(g) for g in gaps] if isinstance(gaps, list) else []
    stating = [t for t in texts if re.search(rf"(?<![\d.]){claimed:g}\s*(?:%|per\s?cent)", t, re.IGNORECASE)]
    if stating and all(re.search(r"firewall|log[\s-]+forward", t, re.IGNORECASE) and not re.search(r"\bedr\b|endpoint", t, re.IGNORECASE) for t in stating):
        merged["operational_kpis"].pop(kpi)
        domain = (merged.get(spec.domains_key) or {}).get(spec.kpi_domain_map.get(kpi, ("", ""))[0])
        if isinstance(domain, dict):
            domain.pop(kpi, None)


def _mark_disproved_strengths(merged: Dict[str, Any]) -> None:
    """Adds the observed value to a listed strength that telemetry contradicts, e.g. "96% MFA coverage"."""
    strengths = (merged.get("executive_summary") or {}).get("key_strengths")
    if not isinstance(strengths, list):
        return
    # "Management rates itself as strong" is a claim, not a strength.
    strengths[:] = [s for s in strengths if not re.search(r"\bself[\s-]*(?:assess|rat|scor)", str(s), re.IGNORECASE)]
    generic = {"percentage", "coverage", "critical", "test", "success", "rate", "hours", "asset", "assessed", "access", "completeness", "inventory"}
    for kpi, value in (merged.get("operational_kpis") or {}).items():
        both = re.match(r"\s*(\d+(?:\.\d+)?)\s*%?\s*\(Claimed\) vs (\d+(?:\.\d+)?\s*%?)", str(value))
        words = [w for w in str(kpi).split("_") if w not in generic and len(w) > 2]
        if not both or not words:
            continue
        for i, text in enumerate(strengths):
            if (
                isinstance(text, str) and "telemetry shows" not in text and re.search(rf"(?<![\d.]){re.escape(both.group(1))}\s*%", text)
                and any(re.search(rf"\b{w}", text, re.IGNORECASE) for w in words)
            ):
                strengths[i] = f"{text} (claimed; telemetry shows {both.group(2).strip()})"


def etl_merge_extractions(
    spec: CyberFrameworkSpec,
    extractions: List[Dict[str, Any]],
    *,
    source_directory: str = "",
    source_files: Optional[List[str]] = None,
    preparsed_xlsx_data: Optional[Dict[str, Any]] = None,
    csv_telemetry_hints: Optional[Dict[str, Any]] = None,
    base_data: Optional[Dict[str, Any]] = None,
    persist: bool = True,
    expected_chunk_count: Optional[int] = None,
    read_source_directory: bool = True,
) -> Dict[str, Any]:
    """Deterministically merges partial chunk extractions, pre-parsed Excel, and empirical CSV
    telemetry hints into a single validated cybersecurity assessment JSON.

    With read_source_directory, workbooks and telemetry are read from source_directory itself;
    without it, the directory is only recorded as the source."""
    merged = copy.deepcopy(base_data) if isinstance(base_data, dict) else load_template(spec)
    fill_empty_sections(spec, merged)
    merged["assessment_type"] = spec.schema_type
    merged["framework_version"] = spec.framework_version
    merged["standard_reference"] = spec.standard_reference

    conflicts: List[str] = []
    collected_files: List[str] = list(source_files or [])
    # An agent has passed these values on incomplete or in another shape, so read them from the folder again when it is there.
    if read_source_directory and source_directory and os.path.isdir(source_directory):
        found = inspect_directory_assets(spec, source_directory)
        preparsed_xlsx_data = found.get("preparsed_xlsx_data") or preparsed_xlsx_data
        csv_telemetry_hints = found.get("csv_telemetry_hints") or csv_telemetry_hints
        # Workbooks are read here and not by the extractor, so its files alone leave them out of the sources.
        collected_files += [f for f in found.get("workbooks_read") or [] if f not in collected_files]
    if isinstance(csv_telemetry_hints, dict) and any(str(k).startswith("observed_") for k in csv_telemetry_hints):
        exports = [f for f in collected_files if str(f).lower().endswith(".csv")]
        flat = {k: v for k, v in csv_telemetry_hints.items() if not isinstance(v, dict)}
        csv_telemetry_hints = {k: v for k, v in csv_telemetry_hints.items() if isinstance(v, dict)}
        csv_telemetry_hints.setdefault(exports[0] if len(exports) == 1 else "telemetry export", flat)

    if isinstance(preparsed_xlsx_data, dict):
        workbook = convert_former_items(spec, copy.deepcopy(preparsed_xlsx_data))
        conflicts.extend(_merge_practice_responses(spec, merged, workbook))
        _merge_dict_prefer_captured(merged, workbook)

    chunks_merged = 0
    for idx, frag in enumerate(extractions or []):
        if isinstance(frag, str):
            try:
                frag = json.loads(frag)
            except Exception:
                continue
        if not isinstance(frag, dict):
            continue
        sf = frag.get("source_file") or frag.get("_source_file")
        if sf and str(sf) not in collected_files:
            collected_files.append(str(sf))
        cleaned = {k: copy.deepcopy(v) for k, v in frag.items() if not k.startswith("_") and k != "source_file"}
        convert_former_items(spec, use_standard_field_names(spec, cleaned))  # before merging, which matches rows by ID
        conflicts.extend(_merge_practice_responses(spec, merged, cleaned))
        _merge_dict_prefer_captured(merged, _separate_colliding_ids(merged, cleaned))
        chunks_merged += 1

    if csv_telemetry_hints:
        for fn in csv_telemetry_hints:
            if fn not in collected_files:
                collected_files.append(fn)
        _drop_misfiled_log_coverage(spec, merged)
        _apply_csv_hints(spec, merged, csv_telemetry_hints, conflicts)

    for key, prefix in (("observations_and_findings", "FIND"), ("actionable_recommendations", "REC")):
        rows = merged.get(key) or []
        for row in rows:
            if isinstance(row, dict) and not row.get("id"):
                row["id"] = next_record_id(rows, prefix)

    # A spend or exposure the sources state only in the summary text still belongs in its own field.
    summary = merged.setdefault("executive_summary", {})
    for path, value in parse_metrics_from_text(spec, str(summary.get("executive_takeaway") or "")).items():
        section, _, field = path.rpartition(".")
        if section == "executive_summary" and not has_captured_value(summary.get(field)):
            summary[field] = value
    _mark_disproved_strengths(merged)
    sync_typed_executive_fields(merged)

    if collected_files or source_directory:
        am = merged.setdefault("assessment_metadata", {})
        if source_directory:
            am["source_directory"] = source_directory
        if collected_files:
            am["source_files"] = sorted(set(collected_files))

    recalculate_maturities_and_score(spec, merged)

    val = validate_json(spec, merged)
    persist_msg = ""
    if persist:
        if val["valid"]:
            persist_msg = persist_final_json(spec, merged)
        else:
            persist_msg = "VALIDATION_FAILED: " + "; ".join(val["issues"])

    coverage_warning: Optional[str] = None
    if isinstance(expected_chunk_count, int) and chunks_merged < expected_chunk_count:
        coverage_warning = (
            f"Only {chunks_merged} of {expected_chunk_count} chunk(s) were extracted and merged, "
            "so facts in the others are missing. Extract them before relying on this assessment."
        )

    return {
        "status": "SUCCESS" if (not persist or persist_msg.startswith("SUCCESS")) else "ERROR",
        "is_valid": bool(val["valid"]),
        "validation_issues": list(val["issues"]),
        "source_files": sorted(set(collected_files)),
        "expected_chunk_count": expected_chunk_count,
        "merged_chunk_count": chunks_merged,
        "chunk_coverage_warning": coverage_warning,
        "discrepancies": conflicts,
        "conflicts_detected": conflicts,
        "persisted": persist and persist_msg.startswith("SUCCESS"),
        "persist_message": persist_msg,
        "data": merged,
    }
