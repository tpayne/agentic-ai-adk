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
from ..schema.finops_json import (
    load_master_finops_json,
    load_finops_template,
    persist_final_finops_json,
)
from .spreadsheet import (
    ID_TO_ITEM,
    ID_TO_TARGET_FIELD,
    export_finops_assessment_spreadsheet,
    _eval_choice_maturity_formula,
    _extract_clean_number,
    _set_nested_val,
    _get_nested_val,
)
from .taxonomy import legacy_domain_effective_weight
from .weights import (
    DEFAULT_CAPABILITY_WEIGHTS,
    DEFAULT_SCORECARD_AREA_WEIGHTS,
    DOMAIN_DISPLAY_NAMES,
    LEGACY_CAPABILITY_ALIASES,
    apply_weight_updates,
    compute_weighted_average,
    format_domain_weights_note,
    resolve_weights,
)

logger = logging.getLogger("process_toolkit.finops.update")


def _extract_observed_metric_number(val: Any) -> Optional[float]:
    """Extracts the numeric percentage/value used for deterministic maturity grading.

    When a multi-asset ETL metric string records a discrepancy between a
    self-assessed claim and empirical billing data — e.g.
    `"85% (Claimed) vs 67.5% (Observed in FOCUS CSV)"` or
    `"75% (Claimed) vs 44.0% (Observed in FOCUS CSV)"` — prefers the
    observed/actual/FOCUS/billing figure over the self-assessed claim so
    overstated claims do not inflate deterministic Crawl/Walk/Run grades.
    """
    if isinstance(val, str):
        text = val.strip()
        if re.search(r"\b(?:observed|actual|focus|billing|empirical)\b", text, re.IGNORECASE):
            # Look for number immediately before "(Observed..." or after "observed/actual/vs"
            m_before = re.search(
                r"(\d+(?:\.\d+)?)\s*%?\s*\(\s*(?:observed|actual|focus|billing|empirical)",
                text,
                re.IGNORECASE,
            )
            if m_before:
                return float(m_before.group(1))
            m_after = re.search(
                r"\b(?:observed|actual|focus|billing|empirical)[^0-9]{0,20}(\d+(?:\.\d+)?)",
                text,
                re.IGNORECASE,
            )
            if m_after:
                return float(m_after.group(1))
    return _extract_clean_number(val)


def _choice_field_scores(data: Dict[str, Any], domain_key: str) -> List[float]:
    """Scores every answered choice-based question whose target_field belongs to
    `domains.<domain_key>` using the item's own Excel maturity_formula (via
    `_eval_choice_maturity_formula`, the exact same evaluator the Excel importer
    uses), so an NL update averages the full multi-question picture -- including
    newly added sub-fields -- instead of a single legacy proxy field alone.
    N/A answers and blanks are excluded, matching the Scorecard's own averaging."""
    maturity_map = {"Crawl": 1.5, "Walk": 3.0, "Run": 4.5}
    prefix = f"domains.{domain_key}."
    seen_ids: set = set()
    scores: List[float] = []
    for item in ID_TO_ITEM.values():
        iid = item.get("id")
        if iid in seen_ids or not item.get("choices"):
            continue
        seen_ids.add(iid)
        target = item.get("target_field", "")
        if not target.startswith(prefix):
            continue
        answer = _get_nested_val(data, target)
        if not answer:
            continue
        mat = _eval_choice_maturity_formula(item, str(answer))
        if mat in maturity_map:
            scores.append(maturity_map[mat])
    return scores


def _set_domain_maturity_from_scores(domain: Dict[str, Any], scores: List[float]) -> None:
    if not scores:
        return
    avg = sum(scores) / len(scores)
    domain["maturity"] = "Run" if avg >= 3.8 else ("Walk" if avg >= 2.3 else "Crawl")


def _recalculate_maturities_and_score(data: Dict[str, Any]) -> None:
    """Recalculates domain-level maturities and executive composite maturity score."""
    domains = data.setdefault("domains", {})

    # Evaluate cost allocation. Averages the legacy allocation_percentage proxy
    # together with any answered choice-based sub-fields in this domain (e.g.
    # UUC-12's TBM / Product P&L mapping) rather than the proxy field alone.
    alloc = domains.get("cost_allocation_and_metadata", {})
    alloc_pct_str = alloc.get("allocation_percentage")
    alloc_num = _extract_observed_metric_number(alloc_pct_str)
    alloc_scores = _choice_field_scores(data, "cost_allocation_and_metadata")
    if alloc_num is not None:
        alloc_scores.append(4.5 if alloc_num >= 80.0 else (3.0 if alloc_num >= 50.0 else 1.5))
    _set_domain_maturity_from_scores(alloc, alloc_scores)

    # Evaluate rate optimization. The commitment_coverage_percentage threshold
    # must match spreadsheet.py's own OPT-RATE-01 maturity_formula
    # (_pct_formula(50, 75)) -- CONFIRMED AS A REAL BUG: this used to hardcode
    # 80/60 independently, so the same coverage value could show "Run" in the
    # regenerated Excel questionnaire but "Walk" after an update_finops_assessment
    # call. Also averages in every answered choice-based rate_optimization
    # sub-field (BYOL, commitment mix, staggered renewals, SaaS spend/license/
    # marketplace/commit governance, etc.) so this matches the Scorecard's own
    # multi-question average instead of silently reverting to a single proxy.
    rate = domains.get("rate_optimization", {})
    cov_str = rate.get("commitment_coverage_percentage")
    cov_num = _extract_observed_metric_number(cov_str)
    rate_scores = _choice_field_scores(data, "rate_optimization")
    if cov_num is not None:
        rate_scores.append(4.5 if cov_num >= 75.0 else (3.0 if cov_num >= 50.0 else 1.5))
    _set_domain_maturity_from_scores(rate, rate_scores)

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

    # Evaluate AI & data platforms. Averages every answered choice-based
    # ai_and_data_platforms sub-field (ai_spend_tracking_granularity,
    # ai_unit_cost_metric, gpu_utilization_tracking,
    # llm_model_routing_and_token_efficiency) via each item's own Excel
    # maturity_formula, exactly matching spreadsheet.py's grading and the
    # Scorecard's multi-question average -- CONFIRMED AS A REAL BUG: this
    # used to read only ai_spend_tracking_granularity via a hand-rolled
    # substring heuristic, so the 3 newer sub-fields this domain gained were
    # invisible to NL updates and a correctly-averaged Scorecard score could
    # be silently clobbered back down to a single-field result. "Not
    # Applicable" answers resolve to "N/A" via the item's own formula and are
    # excluded from the average, same as blanks.
    ai_plat = domains.get("ai_and_data_platforms", {})
    _set_domain_maturity_from_scores(ai_plat, _choice_field_scores(data, "ai_and_data_platforms"))

    # Calculate weighted composite average score across domains using capability_weights
    resolved_w = resolve_weights(data)
    sc_weights = resolved_w["scorecard_area_weights"]
    maturity_map = {"Crawl": 1.5, "Walk": 3.0, "Run": 4.5}
    weighted_pairs: List[tuple] = []
    for d_key, d_val in domains.items():
        if isinstance(d_val, dict):
            mat = d_val.get("maturity")
            if mat in maturity_map:
                w = legacy_domain_effective_weight(d_key, sc_weights)
                weighted_pairs.append((maturity_map[mat], float(w)))

    exec_summary = data.setdefault("executive_summary", {})
    avg_score: Optional[float] = None
    # If detailed capabilities or lens_assessments exist, align composite score with the
    # 22-capability weighted framework profile so JSON, Word, and PowerPoint match identically.
    if data.get("capabilities") or data.get("lens_assessments"):
        try:
            from ..docgen.finops_charts import resolve_finops_framework_profile
            prof = resolve_finops_framework_profile(data)
            if isinstance(prof.get("weighted_calculated_current"), (int, float)):
                avg_score = round(float(prof["weighted_calculated_current"]), 2)
        except Exception:
            avg_score = None
    if avg_score is None and weighted_pairs:
        avg_score = compute_weighted_average(weighted_pairs)

    if avg_score is not None:
        exec_summary["maturity_score"] = avg_score
        if avg_score >= 3.8:
            exec_summary["overall_maturity"] = "Run"
        elif avg_score >= 2.3:
            exec_summary["overall_maturity"] = "Walk"
        else:
            exec_summary["overall_maturity"] = "Crawl"


def _parse_weight_updates_from_text(text: str) -> Dict[str, Any]:
    """Parses capability/domain/scorecard percentage weight changes or presets from NL text."""
    result: Dict[str, Any] = {
        "preset": None,
        "domain_updates": {},
        "capability_updates": {},
        "scorecard_updates": {},
    }
    if not text or not re.search(r"weight|preset|equal|unweighted", text, re.IGNORECASE):
        return result

    t_low = text.lower()
    if re.search(r"regulated\s+bank|banking\s+weight|public\s+sector\s+weight", t_low):
        result["preset"] = "regulated_banking"
    elif re.search(r"cost[\s-]reduction\s+(?:sprint\s+)?weight", t_low):
        result["preset"] = "cost_reduction_sprint"
    elif re.search(r"equal\s+weight|unweighted", t_low):
        result["preset"] = "equal"
    elif re.search(r"default\s+weight|reset\s+.*weight", t_low):
        result["preset"] = "enterprise_default"

    # Match 4 FinOps Foundation Domains (e.g., "Optimize Cloud Usage & Cost weight to 40%")
    domain_aliases = {
        "understand_usage_and_cost": ["understand cloud usage & cost", "understand usage & cost", "understand usage and cost", "cost management"],
        "optimize_usage_and_cost": ["optimize cloud usage & cost", "optimize usage & cost", "optimize usage and cost", "cost optimization"],
        "quantify_business_value": ["quantify business value", "business value"],
        "manage_finops_practice": ["manage the finops practice", "manage finops practice", "finops practice"],
    }
    for dom_key, aliases in domain_aliases.items():
        for alias in aliases:
            pat = rf"(?:weight\s+(?:of\s+|for\s+)?)?{re.escape(alias)}[\s\w]*?(?:weight|at|to|=|:)\s*(?:to\s+|at\s+)?(\d+(?:\.\d+)?)\s*%"
            m = re.search(pat, text, re.IGNORECASE)
            if m:
                result["domain_updates"][dom_key] = float(m.group(1))
                break

    # Match 22 FinOps Foundation Capabilities (2026 canonical names + legacy 2024 aliases)
    for cap_name in DEFAULT_CAPABILITY_WEIGHTS:
        pat = rf"(?:weight\s+(?:of\s+|for\s+)?)?{re.escape(cap_name)}(?:\s+weight)?\s*(?:to|at|=|:|is)\s*(\d+(?:\.\d+)?)\s*%"
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            result["capability_updates"][cap_name] = float(m.group(1))
    for legacy_alias, canonical_name in LEGACY_CAPABILITY_ALIASES.items():
        if canonical_name in result["capability_updates"]:
            continue
        pat = rf"(?:weight\s+(?:of\s+|for\s+)?)?{re.escape(legacy_alias)}(?:\s+weight)?\s*(?:to|at|=|:|is)\s*(\d+(?:\.\d+)?)\s*%"
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            result["capability_updates"][canonical_name] = float(m.group(1))

    # Match CAP-001..CAP-008 scorecard area IDs
    for cap_id in DEFAULT_SCORECARD_AREA_WEIGHTS:
        pat = rf"{re.escape(cap_id)}(?:\s+weight)?\s*(?:to|at|=|:|is)\s*(\d+(?:\.\d+)?)\s*%"
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            result["scorecard_updates"][cap_id] = float(m.group(1))

    return result


def _parse_metrics_from_text(text: str) -> Dict[str, Any]:
    """Extracts known FinOps metrics from freeform user request text."""
    inferred: Dict[str, Any] = {}
    if not text:
        return inferred

    # Guard: avoid mis-parsing "Rate Optimization weight to 20%" or "Allocation weight to 15%"
    # as metric values, WITHOUT stripping sibling metric clauses joined by "and"/"with"/"then"
    # (e.g. "Apply regulated banking weights to our FinOps assessment and update commitment coverage to 72%.").
    clauses = re.split(r"[.,;\n]+|\b(?:and|then)\b", text, flags=re.IGNORECASE)
    metric_text = "; ".join(
        c.strip() for c in clauses
        if c.strip() and not re.search(r"\bweight(?:s|ed|ing)?\b", c, re.IGNORECASE)
    )

    # Commitment coverage: e.g. "commitment coverage to 85%"
    m = re.search(r"(?:commitment coverage|coverage percentage|coverage)[\s\w]*?(\d+(?:\.\d+)?)\s*%", metric_text, re.IGNORECASE)
    if m:
        inferred["domains.rate_optimization.commitment_coverage_percentage"] = f"{m.group(1)}%"

    # Commitment utilization: e.g. "commitment utilization to 95%"
    m = re.search(r"(?:commitment utilization|utilization percentage|utilization)[\s\w]*?(\d+(?:\.\d+)?)\s*%", metric_text, re.IGNORECASE)
    if m:
        inferred["domains.rate_optimization.commitment_utilization_percentage"] = f"{m.group(1)}%"

    # Cost allocation: e.g. "allocation to 88%" or "allocated percentage 88%"
    m = re.search(r"(?:cost allocation|allocation percentage|allocation|allocated)[\s\w]*?(\d+(?:\.\d+)?)\s*%", metric_text, re.IGNORECASE)
    if m:
        inferred["domains.cost_allocation_and_metadata.allocation_percentage"] = f"{m.group(1)}%"

    # Annual cloud spend: e.g. "annual spend of $18,500,000"
    m = re.search(r"(?:annual cloud spend|annual spend|total cloud spend|total spend)[\s\w:]*?(\$[\d,]+(?:\.\d+)?(?:k|m|b)?)", metric_text, re.IGNORECASE)
    if m:
        inferred["executive_summary.annual_cloud_spend_estimate"] = m.group(1)

    # Forecast variance: e.g. "forecast variance to 6%"
    m = re.search(r"(?:forecast variance|budget variance|variance)[\s\w]*?(\d+(?:\.\d+)?)\s*%", metric_text, re.IGNORECASE)
    if m:
        inferred["domains.budgeting_and_forecasting.historical_variance_percentage"] = f"{m.group(1)}%"

    # Egress spend: e.g. "egress to 5.2%"
    m = re.search(r"(?:egress spend|egress percentage|egress)[\s\w]*?(\d+(?:\.\d+)?)\s*%", metric_text, re.IGNORECASE)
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

    # 2. Collect field updates and capability weight updates
    all_updates: Dict[str, Any] = {}
    weight_cap_updates: Dict[str, float] = {}
    weight_dom_updates: Dict[str, float] = {}
    weight_sc_updates: Dict[str, float] = {}
    weight_preset: Optional[str] = None
    weight_rationale: Optional[str] = None

    if field_updates:
        for k, v in field_updates.items():
            if k == "capability_weights.preset":
                weight_preset = str(v)
            elif k == "capability_weights.rationale":
                weight_rationale = str(v)
            elif k.startswith("capability_weights.capability_weights."):
                cap_k = k[len("capability_weights.capability_weights."):]
                weight_cap_updates[cap_k] = float(_extract_clean_number(v) or 0.0)
            elif k.startswith("capability_weights.domain_weights."):
                dom_k = k[len("capability_weights.domain_weights."):]
                weight_dom_updates[dom_k] = float(_extract_clean_number(v) or 0.0)
            elif k.startswith("capability_weights.scorecard_area_weights."):
                sc_k = k[len("capability_weights.scorecard_area_weights."):]
                weight_sc_updates[sc_k] = float(_extract_clean_number(v) or 0.0)
            elif k == "capability_weights" and isinstance(v, dict):
                if v.get("preset"):
                    weight_preset = str(v["preset"])
                if v.get("rationale"):
                    weight_rationale = str(v["rationale"])
                for ck, cv in (v.get("capability_weights") or {}).items():
                    weight_cap_updates[ck] = float(_extract_clean_number(cv) or 0.0)
                for dk, dv in (v.get("domain_weights") or {}).items():
                    weight_dom_updates[dk] = float(_extract_clean_number(dv) or 0.0)
                for sk, sv in (v.get("scorecard_area_weights") or {}).items():
                    weight_sc_updates[sk] = float(_extract_clean_number(sv) or 0.0)
            else:
                all_updates[k] = v

    nl_weights = _parse_weight_updates_from_text(update_request)
    if nl_weights["preset"] and not weight_preset:
        weight_preset = nl_weights["preset"]
    for dk, dv in nl_weights["domain_updates"].items():
        weight_dom_updates.setdefault(dk, dv)
    for ck, cv in nl_weights["capability_updates"].items():
        weight_cap_updates.setdefault(ck, cv)
    for sk, sv in nl_weights["scorecard_updates"].items():
        weight_sc_updates.setdefault(sk, sv)

    inferred_updates = _parse_metrics_from_text(update_request)
    for k, v in inferred_updates.items():
        if k not in all_updates:
            all_updates[k] = v

    has_weight_changes = bool(weight_preset or weight_cap_updates or weight_dom_updates or weight_sc_updates or weight_rationale)
    if not all_updates and not has_weight_changes and not update_request:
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

    if has_weight_changes:
        apply_weight_updates(
            data,
            capability_updates=weight_cap_updates or None,
            domain_updates=weight_dom_updates or None,
            scorecard_updates=weight_sc_updates or None,
            preset=weight_preset,
            rationale=weight_rationale,
        )
        applied_keys.append("capability_weights")

    # 4. Re-calculate domain maturities and weighted composite score
    _recalculate_maturities_and_score(data)
    resolved_weights = resolve_weights(data)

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
    if persist_msg.startswith("ERROR:"):
        logger.error("Failed to persist updated FinOps JSON: %s", persist_msg)
        return {
            "status": "ERROR",
            "message": persist_msg,
            "updated_fields": applied_keys,
            "json_updated": False,
        }
    logger.info("Persisted updated FinOps JSON: %s", persist_msg)

    report_path: Optional[str] = None
    if regenerate_report:
        try:
            from ..docgen.generation import create_standard_doc_from_file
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
        "weights_note": format_domain_weights_note(resolved_weights),
        "domain_weights": resolved_weights["domain_weights"],
    }
