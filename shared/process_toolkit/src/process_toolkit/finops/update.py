"""FinOps Assessment Update & Synchronization Module.

Allows updating an existing FinOps assessment JSON state, re-evaluating domain maturities,
and automatically re-generating the Word document report and Excel questionnaire spreadsheet
in lockstep.
"""

import datetime
import logging
import os
import re
from typing import Any, Dict, List, Optional

from process_toolkit import paths
from ..docgen.generation import create_standard_doc_from_file
from ..schema.finops_json import (
    load_master_finops_json,
    load_finops_template,
    persist_final_finops_json,
)
from .spreadsheet import (
    ID_TO_TARGET_FIELD,
    export_finops_assessment_spreadsheet,
    _extract_clean_number,
    _set_nested_val,
    _get_nested_val,
)

logger = logging.getLogger("process_toolkit.finops.update")


def _recalculate_maturities_and_score(data: Dict[str, Any]) -> None:
    """Recalculates domain-level maturities and executive composite maturity score."""
    domains = data.setdefault("domains", {})

    # Evaluate cost allocation
    alloc = domains.get("cost_allocation_and_metadata", {})
    alloc_pct_str = alloc.get("allocation_percentage")
    alloc_num = _extract_clean_number(alloc_pct_str)
    if alloc_num is not None:
        if alloc_num >= 80.0:
            alloc["maturity"] = "Run"
        elif alloc_num >= 50.0:
            alloc["maturity"] = "Walk"
        else:
            alloc["maturity"] = "Crawl"

    # Evaluate rate optimization. Thresholds must match spreadsheet.py's
    # own OPT-RATE-01 maturity_formula (_pct_formula(50, 75)) -- CONFIRMED
    # AS A REAL BUG: this used to hardcode 80/60 independently, so the
    # same coverage value could show "Run" in the regenerated Excel
    # questionnaire but "Walk" after an update_finops_assessment call.
    rate = domains.get("rate_optimization", {})
    cov_str = rate.get("commitment_coverage_percentage")
    cov_num = _extract_clean_number(cov_str)
    if cov_num is not None:
        if cov_num >= 75.0:
            rate["maturity"] = "Run"
        elif cov_num >= 50.0:
            rate["maturity"] = "Walk"
        else:
            rate["maturity"] = "Crawl"

    # Evaluate budgeting & forecasting. CONFIRMED AS A REAL BUG: this read
    # "variance_percentage", a key that matches neither spreadsheet.py's
    # canonical target_field (historical_variance_percentage) nor the
    # schema/template's own field (variance_threshold_percentage) -- an NL
    # update to forecast variance was silently invisible to the exported
    # spreadsheet and Word report.
    bf = domains.get("budgeting_and_forecasting", {})
    var_str = bf.get("historical_variance_percentage")
    var_num = _extract_clean_number(var_str)
    cadence = str(bf.get("forecasting_cadence", "")).lower()
    if var_num is not None:
        if var_num <= 5.0 or "continuous" in cadence or "monthly" in cadence:
            bf["maturity"] = "Run"
        elif var_num <= 15.0 or "quarterly" in cadence:
            bf["maturity"] = "Walk"
        else:
            bf["maturity"] = "Crawl"

    # Evaluate network & data transfer
    net = domains.get("network_and_data_transfer", {})
    egress_str = net.get("egress_spend_percentage")
    egress_num = _extract_clean_number(egress_str)
    if egress_num is not None:
        if egress_num <= 5.0:
            net["maturity"] = "Run"
        elif egress_num <= 12.0:
            net["maturity"] = "Walk"
        else:
            net["maturity"] = "Crawl"

    # Evaluate AI & data platforms. Must match spreadsheet.py's own
    # OPT-TECH-03 choice-based maturity_formula exactly -- CONFIRMED AS A
    # REAL BUG: the old substring heuristic ("service"/"monthly"/"in
    # progress") didn't match the real Walk-level choice text, "Per-
    # Project / GPU Cluster Allocation", silently downgrading it to Crawl.
    ai_plat = domains.get("ai_and_data_platforms", {})
    ai_track = str(ai_plat.get("ai_spend_tracking_granularity", "")).strip()
    if ai_track == "Per-Model / Per-Feature Token Attribution":
        ai_plat["maturity"] = "Run"
    elif ai_track == "Per-Project / GPU Cluster Allocation":
        ai_plat["maturity"] = "Walk"
    elif ai_track:
        ai_plat["maturity"] = "Crawl"

    # Calculate overall composite average score across domains
    maturity_map = {"Crawl": 1.5, "Walk": 3.0, "Run": 4.5}
    domain_scores: List[float] = []
    for d_key, d_val in domains.items():
        if isinstance(d_val, dict):
            mat = d_val.get("maturity")
            if mat in maturity_map:
                domain_scores.append(maturity_map[mat])

    exec_summary = data.setdefault("executive_summary", {})
    if domain_scores:
        avg_score = round(sum(domain_scores) / len(domain_scores), 2)
        exec_summary["maturity_score"] = avg_score
        if avg_score >= 3.8:
            exec_summary["overall_maturity"] = "Run"
        elif avg_score >= 2.3:
            exec_summary["overall_maturity"] = "Walk"
        else:
            exec_summary["overall_maturity"] = "Crawl"


def _parse_metrics_from_text(text: str) -> Dict[str, Any]:
    """Extracts known FinOps metrics from freeform user request text."""
    inferred: Dict[str, Any] = {}
    if not text:
        return inferred

    # Commitment coverage: e.g. "commitment coverage to 85%"
    m = re.search(r"(?:commitment coverage|coverage percentage|coverage)[\s\w]*?(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m:
        inferred["domains.rate_optimization.commitment_coverage_percentage"] = f"{m.group(1)}%"

    # Commitment utilization: e.g. "commitment utilization to 95%"
    m = re.search(r"(?:commitment utilization|utilization percentage|utilization)[\s\w]*?(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m:
        inferred["domains.rate_optimization.commitment_utilization_percentage"] = f"{m.group(1)}%"

    # Cost allocation: e.g. "allocation to 88%" or "allocated percentage 88%"
    m = re.search(r"(?:cost allocation|allocation percentage|allocation|allocated)[\s\w]*?(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m:
        inferred["domains.cost_allocation_and_metadata.allocation_percentage"] = f"{m.group(1)}%"

    # Annual cloud spend: e.g. "annual spend of $18,500,000"
    m = re.search(r"(?:annual cloud spend|annual spend|total cloud spend|total spend)[\s\w:]*?(\$[\d,]+(?:\.\d+)?(?:k|m|b)?)", text, re.IGNORECASE)
    if m:
        inferred["executive_summary.annual_cloud_spend_estimate"] = m.group(1)

    # Forecast variance: e.g. "forecast variance to 6%"
    m = re.search(r"(?:forecast variance|budget variance|variance)[\s\w]*?(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m:
        inferred["domains.budgeting_and_forecasting.historical_variance_percentage"] = f"{m.group(1)}%"

    # Egress spend: e.g. "egress to 5.2%"
    m = re.search(r"(?:egress spend|egress percentage|egress)[\s\w]*?(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m:
        inferred["domains.network_and_data_transfer.egress_spend_percentage"] = f"{m.group(1)}%"

    # Organization name: e.g. "organization name Acme Corp" or "legal name to Acme Global"
    m = re.search(r"(?:organization name|company name|legal name)[\s:to]+([A-Za-z0-9\s,\.\-&]+?)(?:\.|$|\n|,)", text, re.IGNORECASE)
    if m:
        name_val = m.group(1).strip()
        if name_val and len(name_val) > 2:
            inferred["document_metadata.organization_name"] = name_val

    return inferred


def update_finops_assessment(
    update_request: str,
    field_updates: Optional[Dict[str, Any]] = None,
    regenerate_report: bool = True,
    regenerate_spreadsheet: bool = True,
    spreadsheet_output_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Updates an existing FinOps assessment baseline based on specific requests,
    re-evaluating maturity scores and updating the JSON state, Word document report,
    and Excel questionnaire spreadsheet in lockstep.

    Args:
        update_request: Natural language description of the requested updates.
        field_updates: Optional explicit dictionary of field paths and new values
                       (e.g., {"domains.rate_optimization.commitment_coverage_percentage": "82%"}).
        regenerate_report: Whether to regenerate the Word assessment report (.docx). Defaults to True.
        regenerate_spreadsheet: Whether to regenerate the Excel questionnaire (.xlsx). Defaults to True.
        spreadsheet_output_path: Optional custom path for the generated Excel file.

    Returns:
        Dict containing status, updated fields, file paths, and overall maturity summary.
    """
    logger.info("Processing FinOps update request: %s", update_request)

    # 1. Load existing assessment JSON or template fallback
    data = load_master_finops_json()
    if not data or not isinstance(data, dict) or not data.get("domains"):
        logger.info("No master FinOps data found; loading template fallback.")
        data = load_finops_template()

    # 2. Collect field updates
    all_updates: Dict[str, Any] = {}
    if field_updates:
        all_updates.update(field_updates)

    inferred_updates = _parse_metrics_from_text(update_request)
    for k, v in inferred_updates.items():
        if k not in all_updates:
            all_updates[k] = v

    if not all_updates and not update_request:
        return {
            "status": "NOOP",
            "message": "No updates specified or detected in the update request.",
            "updated_fields": [],
            "json_updated": False,
        }

    # 3. Apply updates to the JSON structure
    applied_keys: List[str] = []
    for field_path, val in all_updates.items():
        # Check if field_path is a question ID (e.g. UUC-01, OPT-RATE-01)
        resolved_path = ID_TO_TARGET_FIELD.get(field_path, field_path)
        _set_nested_val(data, resolved_path, val)
        applied_keys.append(resolved_path)

    # 4. Re-calculate domain maturities and composite score
    _recalculate_maturities_and_score(data)

    # 5. Append revision record
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    doc_meta = data.setdefault("document_metadata", {})
    revisions = doc_meta.setdefault("revisions", [])
    revisions.append({
        "timestamp": now_iso,
        "request": update_request,
        "updated_fields": applied_keys,
    })

    # 6. Persist updated JSON
    persist_msg = persist_final_finops_json(data)
    logger.info("Persisted updated FinOps JSON: %s", persist_msg)

    report_path: Optional[str] = None
    if regenerate_report:
        try:
            report_path = create_standard_doc_from_file(schema_type="finops")
            logger.info("Regenerated FinOps Word report: %s", report_path)
        except Exception as e:
            logger.error("Failed to regenerate Word report: %s", e)
            report_path = f"Error regenerating report: {e}"

    spreadsheet_path: Optional[str] = None
    if regenerate_spreadsheet:
        try:
            spreadsheet_path = export_finops_assessment_spreadsheet(
                output_path=spreadsheet_output_path,
                data=data,
            )
            logger.info("Regenerated FinOps spreadsheet: %s", spreadsheet_path)
        except Exception as e:
            logger.error("Failed to regenerate spreadsheet: %s", e)
            spreadsheet_path = f"Error regenerating spreadsheet: {e}"

    return {
        "status": "SUCCESS",
        "message": f"Successfully updated FinOps assessment based on request: '{update_request}'",
        "updated_fields": applied_keys,
        "json_updated": True,
        "report_path": report_path,
        "spreadsheet_path": spreadsheet_path,
        "overall_maturity": data.get("executive_summary", {}).get("overall_maturity", "Unknown"),
        "maturity_score": data.get("executive_summary", {}).get("maturity_score", 0.0),
    }
