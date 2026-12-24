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
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .json_store import load_template, persist_final_json, validate_json
from .simulation import parse_incident_count, parse_money_to_usd
from .spec import CyberFrameworkSpec
from .spreadsheet import import_spreadsheet, set_nested_val
from .update import recalculate_maturities_and_score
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

        def _bool_rate(col_names: Tuple[str, ...], true_vals: Tuple[str, ...] = ("true", "yes", "1", "y", "met", "pass", "passed", "enabled", "enrolled", "vaulted")) -> Optional[float]:
            col = next((headers[k] for k in col_names if k in headers), None)
            if not col:
                return None
            vals = [str(r.get(col, "")).strip().lower() for r in rows if str(r.get(col, "")).strip()]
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

        # Vulnerability / Patch SLA %
        vuln_rate = _bool_rate(("patched_within_sla", "patch_sla_met", "vuln_sla_met", "remediated_in_sla", "within_sla"))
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
        tprm = _bool_rate(("vendor_assessed", "third_party_assessed", "annual_assessment_complete"))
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
                return {
                    "status": "LITERAL_JSON_RESTORE",
                    "directory": os.path.abspath(directory),
                    "files": supported,
                    "literal_json_path": os.path.abspath(sole_path),
                    "literal_data": obj,
                    "chunks": [],
                    "message": f"Detected sole canonical {spec.display_name} JSON '{supported[0]}' suitable for literal restore.",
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
            res = import_spreadsheet(spec, file_path=fpath, persist=False, seed_from_baseline=False)
            if res.get("status") == "SUCCESS" and res.get("extracted_fields_count", 0) > 0:
                if preparsed_xlsx is None:
                    preparsed_xlsx = res["data"]
                else:
                    _merge_dict_prefer_captured(preparsed_xlsx, res["data"])
                continue
            # Non-questionnaire workbook: fall through to text chunk extraction below
        if ext == ".csv":
            hints = extract_csv_cyber_telemetry_hints(fpath)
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
        "message": f"Found {len(supported)} asset(s) ({len(all_chunks)} chunk(s)) ready for {spec.display_name} ETL extraction.",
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
                from .validation import parse_numeric_kpi
                ex_num = parse_numeric_kpi(existing)
                if ex_num is not None and abs(ex_num - float(obs_val)) >= 3.0:
                    combined = f"{existing} (Claimed) vs {obs_str} (Observed in {fname})"
                    op_kpis[kpi_field] = combined
                    if d_key:
                        set_nested_val(merged, f"{spec.domains_key}.{d_key}.{kpi_field}", combined)
                    conflicts.append(
                        f"Telemetry discrepancy on {kpi_field}: narrative claimed '{existing}' vs CSV '{fname}' observed '{obs_str}'."
                    )
                    continue
            op_kpis[kpi_field] = f"{obs_str} (Observed in {fname})"
            if d_key:
                set_nested_val(merged, f"{spec.domains_key}.{d_key}.{kpi_field}", f"{obs_str} (Observed in {fname})")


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
) -> Dict[str, Any]:
    """Deterministically merges partial chunk extractions, pre-parsed Excel, and empirical CSV
    telemetry hints into a single validated cybersecurity assessment JSON."""
    merged = copy.deepcopy(base_data) if isinstance(base_data, dict) else load_template(spec)
    merged["assessment_type"] = spec.schema_type
    merged["framework_version"] = spec.framework_version
    merged["standard_reference"] = spec.standard_reference

    collected_files: List[str] = list(source_files or [])
    if isinstance(preparsed_xlsx_data, dict):
        _merge_dict_prefer_captured(merged, preparsed_xlsx_data)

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
        cleaned = {k: v for k, v in frag.items() if not k.startswith("_") and k != "source_file"}
        _merge_dict_prefer_captured(merged, cleaned)

    conflicts: List[str] = []
    if csv_telemetry_hints:
        for fn in csv_telemetry_hints:
            if fn not in collected_files:
                collected_files.append(fn)
        _apply_csv_hints(spec, merged, csv_telemetry_hints, conflicts)

    # Renumber findings & recommendations cleanly if missing IDs
    for idx, f in enumerate(merged.get("observations_and_findings") or [], start=1):
        if isinstance(f, dict) and not f.get("id"):
            f["id"] = f"FIND-{idx:02d}"
    for idx, r in enumerate(merged.get("actionable_recommendations") or [], start=1):
        if isinstance(r, dict) and not r.get("id"):
            r["id"] = f"REC-{idx:02d}"

    # Sync typed spend/exposure/incident counts
    es = merged.setdefault("executive_summary", {})
    if es.get("annual_security_spend_estimate") and not es.get("annual_security_spend_usd"):
        usd = parse_money_to_usd(es["annual_security_spend_estimate"])
        if usd is not None:
            es["annual_security_spend_usd"] = usd
    if es.get("annual_cyber_risk_exposure_estimate") and not es.get("annual_cyber_risk_exposure_usd"):
        usd = parse_money_to_usd(es["annual_cyber_risk_exposure_estimate"])
        if usd is not None:
            es["annual_cyber_risk_exposure_usd"] = usd
    if es.get("annual_security_incidents") and not es.get("annual_security_incidents_count"):
        cnt = parse_incident_count(es["annual_security_incidents"])
        if cnt is not None:
            es["annual_security_incidents_count"] = cnt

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

    return {
        "status": "SUCCESS" if (not persist or persist_msg.startswith("SUCCESS")) else "ERROR",
        "is_valid": bool(val["valid"]),
        "validation_issues": list(val["issues"]),
        "source_files": sorted(set(collected_files)),
        "expected_chunk_count": expected_chunk_count,
        "discrepancies": conflicts,
        "conflicts_detected": conflicts,
        "persisted": persist and persist_msg.startswith("SUCCESS"),
        "persist_message": persist_msg,
        "data": merged,
    }
