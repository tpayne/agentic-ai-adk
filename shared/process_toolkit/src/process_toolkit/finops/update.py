"""FinOps Assessment Update & Synchronization Module.

Allows updating an existing FinOps assessment JSON state, re-evaluating domain maturities,
and automatically re-generating the Word document report and Excel questionnaire spreadsheet
in lockstep.
"""

import copy
import datetime
import logging
import os
import re
from typing import Any, Dict, Iterable, List, Optional

from process_toolkit import paths
from ..assessment.guards import files_note, flatten_sections, is_preset_field, unused_field_problems
from ..assessment.quoted_figures import mark_replaced_figures
from ..assessment.views import saved_rating_views
from ..assessment.ratings import RatingSnapshot, domains_to_rerate, mark_calculated_ratings, snapshot_ratings
from ..assessment.text_metrics import find_metric_either_way, find_money, metric_clauses, next_record_id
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
    _eval_numeric_maturity_formula,
    _extract_clean_number,
    _set_nested_val,
    _get_nested_val,
    parse_savings_pct_range,
    parse_spend_to_usd,
)
from .capability_fields import (
    FinOpsCapabilityError,
    has_current_rating,
    is_questionnaire_row,
    match_capability_name,
    prepare_capabilities_for_save,
    standardize_capability_row,
)
from .taxonomy import legacy_domain_effective_weight
from .weights import (
    DEFAULT_CAPABILITY_WEIGHTS,
    DEFAULT_SCORECARD_AREA_WEIGHTS,
    DOMAIN_DISPLAY_NAMES,
    LEGACY_CAPABILITY_ALIASES,
    PRESET_ALIASES,
    WEIGHTING_PRESETS,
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


def _domain_field_scores(data: Dict[str, Any], domain_key: str) -> List[float]:
    """Scores EVERY answered question (both choice-based and numeric) whose
    `target_field` belongs to `domains.<domain_key>` using each item's exact
    Excel `maturity_formula` (via `_eval_choice_maturity_formula` /
    `_eval_numeric_maturity_formula`), preserving observed-vs-claimed extraction
    for ETL discrepancy strings and excluding blanks and N/A answers."""
    maturity_map = {"Crawl": 1.5, "Walk": 3.0, "Run": 4.5}
    prefix = f"domains.{domain_key}."
    seen_ids: set = set()
    scores: List[float] = []
    for item in ID_TO_ITEM.values():
        iid = item.get("id")
        if iid in seen_ids:
            continue
        seen_ids.add(iid)
        target = item.get("target_field", "")
        if not target.startswith(prefix):
            continue
        answer = _get_nested_val(data, target)
        if answer is None or not str(answer).strip():
            continue
        ans_str = str(answer).strip()
        mat: Optional[str] = None
        if item.get("choices"):
            mat = _eval_choice_maturity_formula(item, ans_str)
        elif "{row}" in str(item.get("maturity_formula") or ""):
            num = _extract_observed_metric_number(ans_str)
            mat = _eval_numeric_maturity_formula(item, num, raw_value=answer)
        if mat in maturity_map:
            scores.append(maturity_map[mat])
    return scores


def _set_domain_maturity_from_scores(domain: Dict[str, Any], scores: List[float]) -> None:
    if not scores:
        return
    avg = sum(scores) / len(scores)
    domain["maturity"] = "Run" if avg >= 3.8 else ("Walk" if avg >= 2.3 else "Crawl")


def _snapshot_ratings(data: Dict[str, Any]) -> Dict[str, RatingSnapshot]:
    return snapshot_ratings(data, "domains", _domain_field_scores)


def _recalculate_maturities_and_score(
    data: Dict[str, Any],
    before: Optional[Dict[str, RatingSnapshot]] = None,
    updated_fields: Iterable[str] = (),
) -> None:
    """Recalculates domain-level maturities using multi-question averaging matching the
    Excel Scorecard, and updates the executive composite maturity score.

    Every domain is re-rated unless `before` (from `_snapshot_ratings`) is given, in which
    case only those the update affected are; see `domains_to_rerate`."""
    domains = data.setdefault("domains", {})

    scores = {k: _domain_field_scores(data, k) for k, v in domains.items() if isinstance(v, dict)}
    for d_key in domains_to_rerate(data, "domains", scores, ("Crawl", "Walk", "Run"), before, updated_fields):
        _set_domain_maturity_from_scores(domains[d_key], scores[d_key])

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

    # Drops weight clauses ("Rate Optimization weight to 20%") without losing sibling
    # metric clauses ("apply banking weights and update commitment coverage to 72%").
    metric_text = metric_clauses(text)

    def _set_pct(path: str, label: str, not_after: Optional[str] = None) -> None:
        value = find_metric_either_way(label, metric_text, not_after=not_after)
        if value is not None:
            inferred[path] = f"{value}%"

    _set_pct(
        "domains.rate_optimization.commitment_coverage_percentage",
        r"commitment coverage|(?:reservations?|ri|savings plans?|cuds?) coverage|coverage percentage|coverage",
        not_after=r"tag|tags|tagging|label|labels|labell?ing|test|monitoring|policy|allocation",
    )
    _set_pct(
        "domains.rate_optimization.commitment_utilization_percentage",
        r"commitment utilization|utilization percentage|utilization",
        not_after=r"cpu|gpu|compute|memory|disk|storage|cluster|node|resource|instance|license|capacity",
    )
    _set_pct(
        "domains.cost_allocation_and_metadata.allocation_percentage",
        r"cost allocation|allocation percentage|allocation|allocated",
    )
    _set_pct(
        "domains.budgeting_and_forecasting.historical_variance_percentage",
        r"forecast variance|budget variance|variance",
    )
    _set_pct(
        "domains.network_and_data_transfer.egress_spend_percentage",
        r"egress spend|egress percentage|egress",
    )

    spend = find_money(r"annual cloud spend|annual spend|total cloud spend|total spend", metric_text)
    if spend:
        inferred["executive_summary.annual_cloud_spend_estimate"] = spend

    # Organization name: e.g. "organization name Acme Corp" or "legal name to Acme Global"
    m = re.search(r"(?:organization name|company name|legal name)[\s:to]+([A-Za-z0-9\s,\.\-&]+?)(?:\.|$|\n|,)", text, re.IGNORECASE)
    if m:
        name_val = m.group(1).strip()
        if name_val and len(name_val) > 2:
            inferred["document_metadata.organization_name"] = name_val

    return inferred


def _refresh_question_rows(data: Dict[str, Any], updated_fields: Iterable[str]) -> None:
    """Gives the workbook's question rows the values just updated. A row kept the old 75% coverage and its Run rating."""
    updated = set(updated_fields)
    for row in data.get("capabilities") or []:
        if not isinstance(row, dict) or "metric_raw" not in row or row.get("target_field") not in updated:
            continue
        answer = _get_nested_val(data, row["target_field"])
        item = ID_TO_ITEM.get(row.get("id"))
        if answer in (None, "") or not item:
            continue
        number = _extract_observed_metric_number(answer)
        level = _eval_choice_maturity_formula(item, str(answer)) if item.get("choices") else (
            _eval_numeric_maturity_formula(item, number, raw_value=answer) if "{row}" in str(item.get("maturity_formula") or "") else None)
        row.update(metric_raw=str(answer), metric_normalized=number)
        if level:
            row.update(maturity_level=level, score={"Crawl": 1.5, "Walk": 3.0, "Run": 4.5}.get(level))


def _saved_views(data: Dict[str, Any]) -> Dict[str, Any]:
    from ..docgen.finops_charts import resolve_finops_framework_profile

    from .validation import summarize_finops_lens_bottlenecks

    lenses = summarize_finops_lens_bottlenecks(data).get("lens_current_averages")
    return saved_rating_views(
        "FinOps", "finops", 5, resolve_finops_framework_profile(data), "capabilities", lenses,
        lambda c: f"{c.get('domain_title')} (cloud domain level {c['current_score']:g})" if c.get("rating_inherited") else "",
    )


_FINOPS_LENS_KEYS = ("knowledge", "process", "metrics", "adoption", "automation")


def _clamp_lens_int(val: Any) -> int:
    try:
        return max(0, min(4, int(round(float(val)))))
    except (TypeError, ValueError):
        return 0


def _upsert_finops_capabilities(
    data: Dict[str, Any],
    capability_updates: List[Dict[str, Any]],
) -> List[str]:
    """Upserts capability assessment rows in `data['capabilities']` by framework
    capability, or by id for a row already saved under that id.

    Raises FinOpsCapabilityError, changing nothing, if any update cannot be used."""
    caps = data.get("capabilities")
    if not isinstance(caps, list):
        caps = []

    def _row_with_id(row_id: str) -> Optional[Dict[str, Any]]:
        return next(
            (r for r in caps if row_id and isinstance(r, dict) and str(r.get("id") or "").strip().lower() == row_id.lower()),
            None,
        )

    accepted: List[tuple] = []
    issues: List[str] = []
    for upd in capability_updates:
        row = None
        if isinstance(upd, dict) and not (upd.get("capability") or upd.get("name")):
            # Only an id: it may be the id of a saved row rather than a framework id.
            row = _row_with_id(str(upd.get("id") or "").strip())
            if row is not None and not is_questionnaire_row(row):
                upd = {**upd, "capability": row.get("capability") or row.get("name")}
        if row is not None and is_questionnaire_row(row):
            accepted.append((upd, None, row))
            continue
        new_upd, spec, problems = standardize_capability_row(upd)
        if not problems and spec is not None:
            problems = [
                f"{spec.name}: {k} is '{new_upd[k]}', which is not a score from 1 to 5"
                for k in ("current_score", "target_score", "industry_benchmark")
                if isinstance(new_upd.get(k), (int, float)) and new_upd[k] < 1.0
            ]
        issues.extend(problems)
        if not problems:
            accepted.append((new_upd, spec, row))
    if issues:
        raise FinOpsCapabilityError(list(dict.fromkeys(issues)))

    data["capabilities"] = caps
    applied: List[str] = []
    for upd, spec, target_row in accepted:
        if target_row is None and spec is not None:
            matches = [
                row for row in caps
                if isinstance(row, dict)
                and (has_current_rating(row) or not is_questionnaire_row(row))
                and match_capability_name(row.get("capability") or row.get("name") or row.get("id")) is spec
            ]
            # If an old file holds several, update the one the report shows: the last rated.
            target_row = next((r for r in reversed(matches) if has_current_rating(r)), matches[-1] if matches else None)
        if target_row is None:
            upd_id = str(upd.get("id") or "").strip()
            target_row = {
                "id": upd_id if upd_id and _row_with_id(upd_id) is None else (spec.id if spec else upd_id),
                "domain": upd.get("domain") or (DOMAIN_DISPLAY_NAMES.get(spec.domain_key, "") if spec else ""),
            }
            caps.append(target_row)

        for k, v in upd.items():
            if k == "id":
                continue  # ids are links from findings and recommendations, so a saved one stays
            if k in ("current_score", "target_score", "industry_benchmark") and v is not None:
                # Checked above. Never pulled into range: that saved a 9 as a top rating
                # of 5.0, and a 0.4 as 1.0.
                target_row[k] = round(v, 2) if isinstance(v, (int, float)) else v
            else:
                target_row[k] = v

        applied.append(f"capabilities.{target_row.get('capability') or target_row.get('id')}")
    return applied


def _upsert_finops_lens_assessments(
    data: Dict[str, Any],
    lens_updates: List[Dict[str, Any]],
) -> List[str]:
    """Upserts 5-Lens assessment rows in `data['lens_assessments']`, clamping 0-4
    scores and recalculating 0-20 totals automatically."""
    rows = data.setdefault("lens_assessments", [])
    if not isinstance(rows, list):
        rows = []
        data["lens_assessments"] = rows
    applied: List[str] = []

    for upd in lens_updates:
        if not isinstance(upd, dict):
            continue
        cap_name = str(upd.get("capability") or upd.get("name") or "").strip()
        if not cap_name:
            continue
        group = str(upd.get("target_group") or upd.get("stakeholder_group") or "FinOps / Engineering").strip()

        target_row = None
        for row in rows:
            if not isinstance(row, dict):
                continue
            r_cap = str(row.get("capability") or "").strip().lower()
            r_grp = str(row.get("target_group") or "").strip().lower()
            if r_cap == cap_name.lower() and r_grp == group.lower():
                target_row = row
                break

        if target_row is None:
            target_row = {
                "capability": cap_name,
                "target_group": group,
                "current_lenses": {k: 0 for k in _FINOPS_LENS_KEYS},
                "target_lenses": {k: 3 for k in _FINOPS_LENS_KEYS},
            }
            rows.append(target_row)

        cur_src = upd.get("current_lenses") if isinstance(upd.get("current_lenses"), dict) else {}
        tgt_src = upd.get("target_lenses") if isinstance(upd.get("target_lenses"), dict) else {}

        cur_block = target_row.setdefault("current_lenses", {k: 0 for k in _FINOPS_LENS_KEYS})
        for lk in _FINOPS_LENS_KEYS:
            if lk in cur_src:
                cur_block[lk] = _clamp_lens_int(cur_src[lk])
            elif lk in upd:
                cur_block[lk] = _clamp_lens_int(upd[lk])
            elif lk not in cur_block:
                cur_block[lk] = 0
        cur_block["total"] = sum(_clamp_lens_int(cur_block.get(lk, 0)) for lk in _FINOPS_LENS_KEYS)

        if tgt_src or isinstance(target_row.get("target_lenses"), dict):
            tgt_block = target_row.setdefault("target_lenses", {k: 3 for k in _FINOPS_LENS_KEYS})
            for lk in _FINOPS_LENS_KEYS:
                if lk in tgt_src:
                    tgt_block[lk] = _clamp_lens_int(tgt_src[lk])
                elif lk not in tgt_block:
                    tgt_block[lk] = 3
            tgt_block["total"] = sum(_clamp_lens_int(tgt_block.get(lk, 0)) for lk in _FINOPS_LENS_KEYS)

        if upd.get("notes"):
            target_row["notes"] = str(upd["notes"])
        if upd.get("evidence_source"):
            target_row["evidence_source"] = str(upd["evidence_source"])

        applied.append(f"lens_assessments.{cap_name}({group})")
    return applied


def _upsert_finops_list_records(
    data: Dict[str, Any],
    list_key: str,
    records: List[Dict[str, Any]],
    id_prefix: str,
) -> List[str]:
    """Upserts findings or recommendations by id or title without creating duplicates."""
    existing = data.setdefault(list_key, [])
    if not isinstance(existing, list):
        existing = []
        data[list_key] = existing
    applied: List[str] = []

    for rec in records:
        if not isinstance(rec, dict):
            continue
        rec_id = str(rec.get("id") or "").strip()
        rec_title = str(rec.get("title") or rec.get("finding") or rec.get("recommendation") or "").strip()
        if not rec_id and not rec_title:
            continue

        matched = None
        for item in existing:
            if not isinstance(item, dict):
                continue
            i_id = str(item.get("id") or "").strip()
            i_title = str(item.get("title") or item.get("finding") or item.get("recommendation") or "").strip()
            if (rec_id and i_id and i_id.lower() == rec_id.lower()) or (
                rec_title and i_title and i_title.lower() == rec_title.lower()
            ):
                matched = item
                break

        if matched is None:
            new_item = dict(rec)
            if not new_item.get("id"):
                new_item["id"] = next_record_id(existing, id_prefix)
            existing.append(new_item)
            applied.append(f"{list_key}.{new_item['id']}")
        else:
            matched.update(rec)
            applied.append(f"{list_key}.{matched.get('id') or rec_title}")
    return applied


def _apply_finops_scope_filter(
    data: Dict[str, Any],
    exclude_areas: Optional[List[str]] = None,
    include_areas: Optional[List[str]] = None,
    filter_uncovered: bool = False,
) -> Dict[str, Any]:
    """Prunes uncovered or explicitly excluded FinOps domains/capabilities."""
    domains = data.get("domains")
    removed_domains: List[str] = []
    removed_caps: List[str] = []

    excl = [str(x).strip().lower() for x in (exclude_areas or []) if str(x).strip()]
    incl = [str(x).strip().lower() for x in (include_areas or []) if str(x).strip()]

    def _matches(name: str, terms: List[str]) -> bool:
        n_low = str(name or "").lower().replace("_", " ").strip()
        if not n_low:
            return False  # "" is a substring of every term, so a blank name would match anything
        return any(t.replace("_", " ") in n_low or n_low in t.replace("_", " ") for t in terms)

    if isinstance(domains, dict):
        for d_key in list(domains.keys()):
            d_val = domains.get(d_key)
            drop = False
            if excl and _matches(d_key, excl):
                drop = True
            elif incl and not _matches(d_key, incl):
                drop = True
            elif filter_uncovered:
                if not isinstance(d_val, dict):
                    drop = True
                else:
                    meaningful = [
                        v for k, v in d_val.items()
                        if k != "maturity" and v is not None and str(v).strip() not in ("", "Not assessed", "N/A", "None")
                    ]
                    if not meaningful and not str(d_val.get("maturity") or "").strip():
                        drop = True
            if drop:
                domains.pop(d_key, None)
                removed_domains.append(d_key)

    caps = data.get("capabilities")
    if isinstance(caps, list):
        kept_caps = []
        for c in caps:
            if not isinstance(c, dict):
                continue
            c_name = str(c.get("capability") or c.get("name") or "")
            c_dom = str(c.get("domain") or "")
            drop = False
            if excl and (_matches(c_name, excl) or _matches(c_dom, excl)):
                drop = True
            elif incl and not (_matches(c_name, incl) or _matches(c_dom, incl)):
                drop = True
            elif filter_uncovered and c.get("current_score") is None and c.get("assessed") is False:
                drop = True
            if drop:
                removed_caps.append(c_name or str(c.get("id")))
            else:
                kept_caps.append(c)
        data["capabilities"] = kept_caps

    return {"removed_domains": removed_domains, "removed_capabilities": removed_caps}


def _resolve_preset(name: str) -> str:
    key = str(name).strip().lower().replace("-", "_").replace(" ", "_")
    canonical = key if key in WEIGHTING_PRESETS else PRESET_ALIASES.get(key)
    if not canonical:
        raise ValueError(f"Unknown weighting preset {name!r}. Choose one of: {', '.join(WEIGHTING_PRESETS)}.")
    return canonical


def unused_fields(field_updates: Optional[Dict[str, Any]], data: Dict[str, Any]) -> List[str]:
    """Problems with field updates that nothing in the assessment reads."""
    paths_ = [ID_TO_TARGET_FIELD.get(p, p) for p in field_updates or {} if not is_preset_field(str(p), "capability_weights")]
    return unused_field_problems(paths_, load_finops_template(), data, "domains", ID_TO_TARGET_FIELD.values())


def update_finops_assessment(
    update_request: str,
    field_updates: Optional[Dict[str, Any]] = None,
    regenerate_report: bool = True,
    regenerate_spreadsheet: bool = True,
    spreadsheet_output_path: Optional[str] = None,
    regenerate_deck: Optional[bool] = None,
    capability_updates: Optional[List[Dict[str, Any]]] = None,
    lens_updates: Optional[List[Dict[str, Any]]] = None,
    findings_to_add: Optional[List[Dict[str, Any]]] = None,
    recommendations_to_add: Optional[List[Dict[str, Any]]] = None,
    apply_suggested_ratings: bool = False,
    interview_notes: Optional[str] = None,
    exclude_areas: Optional[List[str]] = None,
    include_areas: Optional[List[str]] = None,
    filter_uncovered: bool = False,
) -> Dict[str, Any]:
    """Updates an existing FinOps assessment baseline from chat interactions or structured
    assessment updates, re-evaluating maturity scores and updating the JSON state, Word report
    (.docx), PowerPoint executive deck (.pptx), and Excel questionnaire (.xlsx) in lockstep.

    Args:
        update_request: Natural language description of the requested updates.
        field_updates: Optional explicit dictionary of field paths and new values
                       (e.g., {"domains.rate_optimization.commitment_coverage_percentage": "82%"}).
        regenerate_report: Whether to regenerate the Word assessment report (.docx). Defaults to True.
        regenerate_spreadsheet: Whether to regenerate the Excel questionnaire (.xlsx). Defaults to True.
        spreadsheet_output_path: Optional custom path for the generated Excel file.
        regenerate_deck: Whether to regenerate the PowerPoint executive deck (.pptx).
                         Defaults to matching `regenerate_report` (True by default).
        capability_updates: Optional list of capability dicts to upsert into `capabilities`.
        lens_updates: Optional list of 5-Lens assessment dicts to upsert into `lens_assessments`
                      (auto-computing 0-20 totals from 0-4 lens scores).
        findings_to_add: Optional list of finding dicts to upsert into `observations_and_findings`.
        recommendations_to_add: Optional list of recommendation dicts to upsert into `actionable_recommendations`.
        apply_suggested_ratings: If True, runs `suggest_finops_maturity_rating` against the saved
                                 assessment + optional `interview_notes` and commits the objective
                                 ratings into the baseline JSON.
        interview_notes: Optional raw chat/interview notes used when `apply_suggested_ratings=True`.
        exclude_areas: Optional list of FinOps domains/capabilities to exclude from outputs.
        include_areas: Optional list of FinOps domains/capabilities to restrict scope to.
        filter_uncovered: If True, removes unassessed/uncovered domains & capabilities.

    Returns:
        Dict containing status, updated fields, file paths (report, deck, spreadsheet),
        consistency report, and overall maturity summary.
    """
    logger.info("Processing FinOps update request: %s", update_request)

    # 1. Load existing assessment JSON or template fallback
    data = load_master_finops_json()
    if not data or not isinstance(data, dict):
        logger.info("No master FinOps data found; loading template fallback.")
        data = load_finops_template()
    before = copy.deepcopy(data)
    ratings_before = _snapshot_ratings(data)
    saved_data = {"capabilities": list(data.get("capabilities") or [])}

    field_updates = flatten_sections(field_updates, {k: v for k, v in data.items() if k != "capability_weights"})

    # 2. Collect field updates and capability weight updates
    all_updates: Dict[str, Any] = {}
    weight_cap_updates: Dict[str, float] = {}
    weight_dom_updates: Dict[str, float] = {}
    weight_sc_updates: Dict[str, float] = {}
    weight_preset: Optional[str] = None
    weight_rationale: Optional[str] = None

    if field_updates:
        for k, v in field_updates.items():
            if isinstance(v, str) and is_preset_field(k, "capability_weights"):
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
    has_structured_updates = bool(
        capability_updates
        or lens_updates
        or findings_to_add
        or recommendations_to_add
        or apply_suggested_ratings
    )
    has_scope_filter = bool(exclude_areas or include_areas or filter_uncovered)
    if not all_updates and not has_weight_changes and not has_structured_updates and not has_scope_filter and not update_request:
        return {
            "status": "NOOP",
            "message": "No updates specified or detected in the update request.",
            "updated_fields": [],
            "json_updated": False,
        }

    # 3. Apply updates to the JSON structure
    problems = unused_fields(field_updates, data)
    if weight_preset:
        try:
            weight_preset = _resolve_preset(weight_preset)
        except ValueError as e:
            problems.append(str(e))
    if problems:
        return {
            "status": "ERROR",
            "message": "ERROR: Nothing was saved. " + "; ".join(problems),
            "updated_fields": [],
            "json_updated": False,
        }

    applied_keys: List[str] = []
    for field_path, val in all_updates.items():
        # Check if field_path is a question ID (e.g. UUC-01, OPT-RATE-01)
        resolved_path = ID_TO_TARGET_FIELD.get(field_path, field_path)
        _set_nested_val(data, resolved_path, val)
        applied_keys.append(resolved_path)
    _refresh_question_rows(data, applied_keys)

    # Checked before scoring, so a rating that cannot be used never changes the result.
    try:
        if capability_updates:
            applied_keys.extend(_upsert_finops_capabilities(data, capability_updates))
        data, capability_issues = prepare_capabilities_for_save(data, saved_data)
        if capability_issues:
            raise FinOpsCapabilityError(capability_issues)
    except FinOpsCapabilityError as e:
        logger.info("FinOps update rejected, nothing saved: %s", e)
        return {
            "status": "ERROR",
            "message": f"ERROR: Nothing was saved. {e}",
            "updated_fields": [],
            "json_updated": False,
        }

    if lens_updates:
        applied_keys.extend(_upsert_finops_lens_assessments(data, lens_updates))

    if findings_to_add:
        applied_keys.extend(_upsert_finops_list_records(data, "observations_and_findings", findings_to_add, "FIND"))

    if recommendations_to_add:
        applied_keys.extend(_upsert_finops_list_records(data, "actionable_recommendations", recommendations_to_add, "REC"))

    suggested_summary: Optional[Dict[str, Any]] = None
    if apply_suggested_ratings:
        from .validation import suggest_finops_maturity_rating

        suggested_summary = suggest_finops_maturity_rating(
            json_content=data,
            interview_notes=interview_notes or update_request,
        )
        if suggested_summary.get("has_data"):
            domains_blk = data.setdefault("domains", {})
            for dr in suggested_summary.get("domain_ratings") or []:
                area_key = dr.get("area_key")
                if area_key and area_key != "five_lens_composite":
                    dom_obj = domains_blk.setdefault(area_key, {})
                    if isinstance(dom_obj, dict):
                        dom_obj["maturity"] = dr.get("suggested_rating")
                        if dr.get("confidence"):
                            dom_obj["evidence_confidence"] = dr["confidence"]
                        applied_keys.append(f"domains.{area_key}.maturity")

    scope_filter_summary: Optional[Dict[str, Any]] = None
    if has_scope_filter:
        scope_filter_summary = _apply_finops_scope_filter(
            data,
            exclude_areas=exclude_areas,
            include_areas=include_areas,
            filter_uncovered=filter_uncovered,
        )
        applied_keys.append("scope_filter")

    # Keep typed executive_summary financial metrics synchronized when display strings are updated
    es = data.setdefault("executive_summary", {})
    if "executive_summary.annual_cloud_spend_estimate" in applied_keys and "executive_summary.annual_cloud_spend_usd" not in applied_keys:
        parsed_usd = parse_spend_to_usd(es.get("annual_cloud_spend_estimate"))
        es["annual_cloud_spend_usd"] = parsed_usd
        if parsed_usd is not None and not es.get("currency"):
            es["currency"] = "USD"
    if "executive_summary.estimated_savings_percentage" in applied_keys:
        p_min, p_max = parse_savings_pct_range(es.get("estimated_savings_percentage"))
        if "executive_summary.estimated_savings_pct_min" not in applied_keys:
            es["estimated_savings_pct_min"] = p_min
        if "executive_summary.estimated_savings_pct_max" not in applied_keys:
            es["estimated_savings_pct_max"] = p_max

    text_note = mark_replaced_figures(before, data, ("domains", "executive_summary"))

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

    # 4. Re-calculate affected domain maturities and the weighted composite score
    _recalculate_maturities_and_score(data, ratings_before, applied_keys)
    mark_calculated_ratings(data, "domains", ratings_before, applied_keys)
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

    effective_regenerate_deck = regenerate_report if regenerate_deck is None else bool(regenerate_deck)
    deck_path: Optional[str] = None
    if effective_regenerate_deck:
        try:
            from ..docgen.presentation import create_executive_deck
            org = (data.get("document_metadata") or {}).get("organization_name") or "FinOps Assessment"
            deck_path = create_executive_deck(process_name=str(org), schema_type="finops")
            logger.info("Regenerated FinOps PowerPoint executive deck: %s", deck_path)
        except Exception as e:
            logger.error("Failed to regenerate PowerPoint deck: %s", e)
            deck_path = f"Error regenerating deck: {e}"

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

    from .validation import validate_finops_consistency

    consistency = validate_finops_consistency(data)

    message = (
        f"Successfully updated FinOps assessment based on request: '{update_request}'"
        if applied_keys
        else (
            "No specific value was recognised in the request, so no assessment input was changed. "
            "Scores were recalculated and the requested deliverables regenerated from the saved data."
        )
    )
    return {
        "status": "SUCCESS",
        "message": message,
        "updated_fields": applied_keys,
        "json_updated": True,
        "report_path": report_path,
        "deck_path": deck_path,
        "spreadsheet_path": spreadsheet_path,
        "overall_maturity": data.get("executive_summary", {}).get("overall_maturity", "Unknown"),
        "maturity_score": data.get("executive_summary", {}).get("maturity_score", 0.0),
        "weights_note": format_domain_weights_note(resolved_weights),
        "domain_weights": resolved_weights["domain_weights"],
        "scope_filter_summary": scope_filter_summary,
        "suggested_rating_summary": suggested_summary,
        "consistency": consistency,
        "rating_scale": "1 to 5",
        **({"text_note": text_note} if text_note else {}),
        "files_note": files_note(
            {"docx": regenerate_report, "pptx": effective_regenerate_deck, "xlsx": regenerate_spreadsheet},
            {"docx": report_path, "pptx": deck_path, "xlsx": spreadsheet_path},
            lambda kind: any(f.lower().endswith(f".{kind}") and "finops" in f.lower() for f in os.listdir(paths.output_path(""))),
        ),
        **_saved_views(data),
    }
