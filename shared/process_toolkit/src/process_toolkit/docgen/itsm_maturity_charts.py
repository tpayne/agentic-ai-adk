"""High-resolution Matplotlib executive dashboard & chart generators for
Vendor-Neutral IT Service Management (ITSM) Maturity Assessments.

Framework & Trademark Notice:
    Independent, MIT-licensed open-source utility structured around vendor-neutral
    IT Service Management (ITSM) best practices (informed by general service-management
    principles and ISO/IEC 20000-1 concepts). ITIL(R) is a registered trademark of
    PeopleCert / AXELOS Limited; ISO(R) is a registered trademark of ISO. Not affiliated
    with, endorsed by, sponsored by, or certified by PeopleCert, AXELOS Limited, or ISO.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import logging
import math
import os
import re
import textwrap
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches
from matplotlib import patheffects
import numpy as np

from process_toolkit.assessment.guards import delete_chart_folder
from process_toolkit.itsm_maturity.spreadsheet import parse_money_to_usd, parse_pct_range
from process_toolkit.itsm_maturity.taxonomy import (
    CONFIDENCE_SCORE_FACTORS,
    CONFIDENCE_UNCERTAINTY_BANDS,
    DOMAIN_DISPLAY_NAMES,
    DOMAIN_WEIGHT_KEYS,
    HEATMAP_LEGEND_BANDS,
    ITSM_DIMENSIONS,
    ITSM_DIMENSION_KEYS,
    ITSM_DOMAINS,
    ITSM_PRACTICES,
    MATURITY_SCORE_MAX,
    MATURITY_SCORE_MIN,
    SCORECARD_AREA_BY_ID,
    SERVICE_LIFECYCLE_COLORS,
    SERVICE_LIFECYCLE_STAGES,
    TRADEMARK_NOTICE_SHORT,
    derive_maturity_from_5_dimensions,
    maturity_label_to_score,
    score_to_maturity_level,
)
from process_toolkit.itsm_maturity.validation import (
    apply_platform_terminology,
    audit_double_counting_and_question_depth,
    compute_assessment_confidence,
    compute_efficiency_position,
    has_captured_adoption_playbook,
    has_captured_dimension_assessments,
    has_captured_recommendations,
    has_captured_value,
    normalize_captured_domains,
    summarize_lifecycle_coverage,
)
from process_toolkit.itsm_maturity.weights import (
    compute_weighted_average,
    format_domain_weights_note,
    resolve_industry_profile,
    resolve_weights,
)

logger = logging.getLogger("ProcessArchitect.ItsmMaturityCharts")

# Palette
_NAVY = "#0F172A"
_BLUE = "#1E3A8A"
_SKY = "#0284C7"
_TEAL = "#0D9488"
_GREEN = "#16A34A"
_AMBER = "#D97706"
_ORANGE = "#EA580C"
_RED = "#DC2626"
_PURPLE = "#7C3AED"
_SLATE = "#475569"
_LIGHT = "#F8FAFC"
_BORDER = "#CBD5E1"

_CHART_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_CHART_CACHE_MAX = 8


def _evict_oldest_bundle() -> None:
    delete_chart_folder(_CHART_CACHE.popitem(last=False)[1].get("chart_dir"))


def clear_itsm_maturity_chart_cache() -> None:
    while _CHART_CACHE:
        _evict_oldest_bundle()


atexit.register(clear_itsm_maturity_chart_cache)


def _safe_render(name: str, fn: Callable[..., Optional[str]], *args: Any, **kwargs: Any) -> Optional[str]:
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        logger.warning("ITSM maturity chart render failed for '%s': %s", name, e)
        return None


def extract_dimension_scores_0_to_20(rec: Dict[str, Any]) -> Dict[str, Any]:
    """Extracts normalized 0-4 per-dimension and 0-20 total current/target scores."""
    c_nested = rec.get("current_dimensions") if isinstance(rec.get("current_dimensions"), dict) else {}
    t_nested = rec.get("target_dimensions") if isinstance(rec.get("target_dimensions"), dict) else {}
    cur: Dict[str, Optional[float]] = {}
    tgt: Dict[str, Optional[float]] = {}
    for k in ITSM_DIMENSION_KEYS:
        cv = rec.get(f"{k}_current")
        if cv is None:
            cv = c_nested.get(k)
        cur[k] = float(cv) if isinstance(cv, (int, float)) and not isinstance(cv, bool) else None
        tv = rec.get(f"{k}_target")
        if tv is None:
            tv = t_nested.get(k)
        tgt[k] = float(tv) if isinstance(tv, (int, float)) and not isinstance(tv, bool) else None

    c_vals = [v for v in cur.values() if v is not None]
    t_vals = [v for v in tgt.values() if v is not None]
    c_tot = round(sum(c_vals), 1) if c_vals else None
    t_tot = round(sum(t_vals), 1) if t_vals else None
    if c_tot is None and isinstance(rec.get("current_score"), (int, float)):
        c_tot = round(float(rec["current_score"]), 1)
    if t_tot is None and isinstance(rec.get("target_score"), (int, float)):
        t_tot = round(float(rec["target_score"]), 1)
    return {
        "practice": str(rec.get("practice") or "Practice").strip(),
        "target_group": str(rec.get("target_group") or "").strip(),
        "current": cur,
        "target": tgt,
        "current_total": c_tot,
        "target_total": t_tot,
        "gap": round(c_tot - t_tot, 1) if (c_tot is not None and t_tot is not None) else None,
    }


def resolve_itsm_maturity_profile(data: Dict[str, Any]) -> Dict[str, Any]:
    """Resolves the complete 4-Domain × 24-Practice maturity profile from captured data.

    Unassessed practices are marked `assessed=False` with `None` scores and empty
    narratives — never fabricated or diluted.
    """
    exec_sum = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    ind_prof = resolve_industry_profile(data)
    resolved_w = ind_prof["weights"]
    pw_map = resolved_w["practice_weights"]
    target_overrides = ind_prof.get("target_overrides") or {}
    is_specialized_profile = ind_prof.get("canonical_profile") not in ("enterprise_default", "equal")

    # Confidence lookup per scorecard area (Item 8)
    conf_info = compute_assessment_confidence(data)
    conf_by_area_low: Dict[str, Dict[str, Any]] = {}
    for ca in (conf_info.get("by_area") or []):
        if isinstance(ca, dict) and ca.get("area"):
            conf_by_area_low[str(ca["area"]).strip().lower()] = ca

    # Index explicit practice_assessments by id or lowercase name
    explicit_by_id: Dict[str, Dict[str, Any]] = {}
    explicit_by_name: Dict[str, Dict[str, Any]] = {}
    for p in (data.get("practice_assessments") or []):
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "").strip()
        pname = str(p.get("practice") or p.get("name") or "").strip().lower()
        if pid and "." in pid:
            explicit_by_id[pid] = p
        if pname and (
            p.get("current_score") is not None
            or p.get("current_maturity")
            or isinstance(p.get("current_dimensions"), dict)
            or p.get("assessed") is False
        ):
            explicit_by_name[pname] = p

    # Index dimension_assessments by practice name (Item 1: derive 1.0-4.8 maturity directly from 5 dimensions)
    dim_by_name: Dict[str, List[Tuple[float, float, Dict[str, Any]]]] = {}
    for rec in (data.get("dimension_assessments") or []):
        if not isinstance(rec, dict):
            continue
        parsed = extract_dimension_scores_0_to_20(rec)
        c5 = derive_maturity_from_5_dimensions(parsed["current"])
        if c5 is None and parsed["current_total"] is not None:
            c5 = round(MATURITY_SCORE_MIN + (parsed["current_total"] / 20.0) * (MATURITY_SCORE_MAX - MATURITY_SCORE_MIN), 2)
        if c5 is not None:
            t5 = derive_maturity_from_5_dimensions(parsed["target"])
            if t5 is None:
                t5 = (
                    round(MATURITY_SCORE_MIN + (parsed["target_total"] / 20.0) * (MATURITY_SCORE_MAX - MATURITY_SCORE_MIN), 2)
                    if parsed["target_total"] is not None
                    else min(MATURITY_SCORE_MAX, round(c5 + 0.9, 2))
                )
            dim_by_name.setdefault(parsed["practice"].lower(), []).append((c5, t5, parsed["current"]))

    # Index maturity_matrix
    mat_by_name: Dict[str, Dict[str, Any]] = {}
    for m in (data.get("maturity_matrix") or []):
        if isinstance(m, dict) and m.get("name"):
            mat_by_name[str(m["name"]).strip().lower()] = m

    captured_domains = normalize_captured_domains(data)

    domains_out: List[Dict[str, Any]] = []
    all_assessed_pairs: List[Tuple[float, float]] = []
    all_conf_weighted_pairs: List[Tuple[float, float]] = []
    all_uncertainty_pairs: List[Tuple[float, float]] = []
    all_target_pairs: List[Tuple[float, float]] = []
    all_bench_pairs: List[Tuple[float, float]] = []
    assessed_practice_count = 0

    for dom in ITSM_DOMAINS:
        dom_practices: List[Dict[str, Any]] = []
        dom_cur_pairs: List[Tuple[float, float]] = []
        dom_tgt_pairs: List[Tuple[float, float]] = []
        dom_bench_pairs: List[Tuple[float, float]] = []

        const_practices = [p for p in ITSM_PRACTICES if p.domain_key == dom.key]
        for idx, p_spec in enumerate(const_practices):
            explicit = explicit_by_id.get(p_spec.id) or explicit_by_name.get(p_spec.name.lower())
            dim_matches = dim_by_name.get(p_spec.name.lower()) or []
            for al in p_spec.aliases:
                if not explicit:
                    explicit = explicit_by_name.get(al.lower())
                if not dim_matches:
                    dim_matches = dim_by_name.get(al.lower()) or []
            mat_match = mat_by_name.get(p_spec.name.lower())
            dom_dict = captured_domains.get(p_spec.domain_data_key, {})
            dom_mat = dom_dict.get("maturity") or dom_dict.get("maturity_level")

            explicit_dims = explicit.get("current_dimensions") if isinstance((explicit or {}).get("current_dimensions"), dict) else None
            explicit_dim_score = derive_maturity_from_5_dimensions(explicit_dims) if explicit_dims else None
            explicit_has_score = bool(
                explicit and (
                    explicit_dim_score is not None
                    or explicit.get("current_score") is not None
                    or has_captured_value(explicit.get("current_maturity"))
                )
            )
            mat_has_score = bool(
                mat_match and (mat_match.get("score") is not None or has_captured_value(mat_match.get("current_level")))
            )
            dom_has_mat = bool(dom_dict and has_captured_value(dom_mat))

            assessed = bool(explicit_has_score or dim_matches or mat_has_score or dom_has_mat)
            if explicit and explicit.get("assessed") is False:
                assessed = False

            p_w = float(pw_map.get(p_spec.name, p_spec.default_weight))
            bench = round(float(explicit.get("industry_benchmark", p_spec.industry_benchmark)), 1) if explicit else p_spec.industry_benchmark

            if not assessed:
                dom_practices.append({
                    "id": p_spec.id,
                    "name": p_spec.name,
                    "short_name": p_spec.short_name,
                    "domain_number": dom.number,
                    "domain_title": dom.display_name,
                    "lifecycle_stage": p_spec.lifecycle_stage,
                    "description": p_spec.description,
                    "assessed": False,
                    "weight_pct": round(p_w, 2),
                    "current_score": None,
                    "target_score": None,
                    "gap": None,
                    "industry_benchmark": bench,
                    "current_maturity": None,
                    "target_maturity": None,
                    "scoring_basis": None,
                    "confidence": None,
                    "confidence_pct": None,
                    "low_confidence_flag": False,
                    "current_situation": "",
                    "recommendation": "",
                    "action_items": [],
                    "benefits": [],
                })
                continue

            # Item 1: Derive Practice Maturity directly from 5-Dimension model whenever dimension scores exist
            scoring_basis = "Direct / Questionnaire"
            if explicit_dim_score is not None:
                c_score = round(min(MATURITY_SCORE_MAX, max(MATURITY_SCORE_MIN, explicit_dim_score)), 2)
                scoring_basis = "5-Dimension Model"
            elif dim_matches and not (explicit and explicit.get("current_score") is not None):
                c_score = round(min(MATURITY_SCORE_MAX, sum(x[0] for x in dim_matches) / len(dim_matches)), 2)
                scoring_basis = "5-Dimension Model"
            elif explicit and explicit.get("current_score") is not None:
                c_score = round(min(MATURITY_SCORE_MAX, max(0.0, float(explicit["current_score"]))), 2)
                if dim_matches:
                    scoring_basis = "5-Dimension Validated"
            elif explicit and has_captured_value(explicit.get("current_maturity")):
                c_score = maturity_label_to_score(explicit.get("current_maturity"))
            elif mat_match and mat_match.get("score") is not None:
                c_score = round(min(MATURITY_SCORE_MAX, max(0.0, float(mat_match["score"]))), 2)
            else:
                # No answer of its own: it carries the rating of its wider service area.
                scoring_basis = "Wider service area"
                base = maturity_label_to_score(dom_mat, default=2.5)
                c_score = round(min(MATURITY_SCORE_MAX, max(MATURITY_SCORE_MIN, base)), 2)

            # Item 4: Real Industry Profile target overrides apply dynamically when a sector profile is selected
            explicit_t_dims = explicit.get("target_dimensions") if isinstance((explicit or {}).get("target_dimensions"), dict) else None
            explicit_t_dim_score = derive_maturity_from_5_dimensions(explicit_t_dims) if explicit_t_dims else None
            if is_specialized_profile and p_spec.id in target_overrides:
                t_score = round(min(MATURITY_SCORE_MAX, max(c_score + 0.3, float(target_overrides[p_spec.id]))), 1)
            elif explicit_t_dim_score is not None:
                t_score = round(min(MATURITY_SCORE_MAX, explicit_t_dim_score), 1)
            elif explicit and explicit.get("target_score") is not None:
                t_score = round(min(MATURITY_SCORE_MAX, max(0.0, float(explicit["target_score"]))), 1)
            elif dim_matches:
                t_score = round(min(MATURITY_SCORE_MAX, sum(x[1] for x in dim_matches) / len(dim_matches)), 1)
            else:
                t_score = round(min(MATURITY_SCORE_MAX, max(c_score + 0.8, 3.8)), 1)

            # Item 8: Per-practice Confidence & Low-Confidence flagging
            sc_id = DOMAIN_WEIGHT_KEYS.get(p_spec.domain_data_key)
            area_short = SCORECARD_AREA_BY_ID[sc_id].short_domain.lower() if sc_id in SCORECARD_AREA_BY_ID else ""
            area_conf = conf_by_area_low.get(area_short, {})
            p_conf = str((explicit or {}).get("confidence") or area_conf.get("confidence") or "").strip() or None
            p_conf_pct = (
                float(area_conf["confidence_pct"])
                if area_conf.get("confidence_pct") is not None
                else ({"High": 100.0, "Medium": 70.0, "Low": 40.0, "Assumed": 20.0}.get(p_conf) if p_conf else None)
            )
            low_conf_flag = bool(p_conf in ("Low", "Assumed"))
            uncert_band = CONFIDENCE_UNCERTAINTY_BANDS.get(p_conf, 0.2) if p_conf else None
            conf_factor = CONFIDENCE_SCORE_FACTORS.get(p_conf, 1.0) if p_conf else 1.0

            assessed_practice_count += 1
            dom_cur_pairs.append((c_score, p_w))
            dom_tgt_pairs.append((t_score, p_w))
            dom_bench_pairs.append((bench, p_w))
            all_assessed_pairs.append((c_score, p_w))
            all_conf_weighted_pairs.append((c_score, p_w * conf_factor))
            if uncert_band is not None:
                all_uncertainty_pairs.append((uncert_band, p_w))
            all_target_pairs.append((t_score, p_w))
            all_bench_pairs.append((bench, p_w))

            raw_sit = str((explicit or {}).get("current_situation") or dom_dict.get("findings") or "").strip()
            raw_rec = str((explicit or {}).get("recommendation") or dom_dict.get("recommendations") or "").strip()

            dom_practices.append({
                "id": p_spec.id,
                "name": p_spec.name,
                "short_name": p_spec.short_name,
                "domain_number": dom.number,
                "domain_title": dom.display_name,
                "lifecycle_stage": p_spec.lifecycle_stage,
                "description": p_spec.description,
                "assessed": True,
                "weight_pct": round(p_w, 2),
                "current_score": round(c_score, 1),
                "score_exact": c_score,
                "score_display": f"{round(c_score, 1):.1f} ± {uncert_band:.1f}" if low_conf_flag and uncert_band is not None else f"{round(c_score, 1):.1f}",
                "uncertainty_band": uncert_band,
                "target_score": t_score,
                "gap": round(t_score - c_score, 1),
                "industry_benchmark": bench,
                "current_maturity": score_to_maturity_level(c_score),
                "target_maturity": score_to_maturity_level(t_score),
                "scoring_basis": scoring_basis,
                "rating_inherited": scoring_basis == "Wider service area",
                "confidence": p_conf,
                "confidence_pct": p_conf_pct,
                "low_confidence_flag": low_conf_flag,
                "current_situation": apply_platform_terminology(raw_sit, data),
                "recommendation": apply_platform_terminology(raw_rec, data),
                "action_items": [apply_platform_terminology(str(a), data) for a in ((explicit or {}).get("action_items") or [])],
                "benefits": list((explicit or {}).get("benefits") or []),
            })

        dom_assessed = bool(dom_cur_pairs)
        dom_cur = compute_weighted_average(dom_cur_pairs) if dom_assessed else None
        dom_tgt = compute_weighted_average(dom_tgt_pairs) if dom_assessed else None
        dom_bench = compute_weighted_average(dom_bench_pairs) if dom_assessed else None
        dom_future = min(4.8, round(max((dom_tgt or 3.8) + 0.6, 4.4), 2)) if dom_assessed else None
        domains_out.append({
            "key": dom.key,
            "number": dom.number,
            "title": dom.display_name,
            "short_name": dom.short_name,
            "color": dom.color_hex,
            "assessed": dom_assessed,
            "weight_pct": round(float(resolved_w["domain_weights"].get(dom.key, 25.0)), 1),
            "current_score": dom_cur,
            "target_score": dom_tgt,
            "future_score": dom_future,
            "benchmark_score": dom_bench,
            "current_maturity": score_to_maturity_level(dom_cur) if dom_cur is not None else None,
            "practices": dom_practices,
        })

    w_cur = compute_weighted_average(all_assessed_pairs)
    w_conf_cur = compute_weighted_average(all_conf_weighted_pairs)
    w_uncert = compute_weighted_average(all_uncertainty_pairs) if all_uncertainty_pairs else None
    w_tgt = compute_weighted_average(all_target_pairs)
    w_bench = compute_weighted_average(all_bench_pairs)
    unweighted_cur = (
        round(sum(sc for sc, _ in all_assessed_pairs) / len(all_assessed_pairs), 2)
        if all_assessed_pairs else None
    )
    if w_cur is None and isinstance(exec_sum.get("maturity_score"), (int, float)):
        w_cur = round(float(exec_sum["maturity_score"]), 2)
    if w_tgt is None and isinstance(exec_sum.get("target_maturity_score"), (int, float)):
        w_tgt = round(float(exec_sum["target_maturity_score"]), 2)
    if w_bench is None and isinstance(exec_sum.get("industry_benchmark_score"), (int, float)):
        w_bench = round(float(exec_sum["industry_benchmark_score"]), 2)
    w_future = (
        round(float(exec_sum["future_maturity_score"]), 2)
        if isinstance(exec_sum.get("future_maturity_score"), (int, float))
        else (min(4.8, round(max((w_tgt or 3.8) + 0.5, 4.4), 2)) if w_cur is not None else None)
    )

    profile_out = {
        "domains": domains_out,
        "assessed_practice_count": assessed_practice_count,
        "total_practice_count": len(ITSM_PRACTICES),
        "overall_current": round(w_cur, 2) if w_cur is not None else None,
        "confidence_weighted_current": round(w_conf_cur, 2) if w_conf_cur is not None else None,
        "overall_uncertainty_band": round(w_uncert, 2) if w_uncert is not None else None,
        "unweighted_current": unweighted_cur,
        "overall_target": round(w_tgt, 2) if w_tgt is not None else None,
        "overall_future": w_future,
        "overall_benchmark": round(w_bench, 2) if w_bench is not None else None,
        "overall_current_maturity": score_to_maturity_level(w_cur) if w_cur is not None else None,
        "weights": resolved_w,
        "weights_note": format_domain_weights_note(resolved_w),
        "industry_profile": ind_prof,
        "double_counting_audit": audit_double_counting_and_question_depth(data),
    }
    profile_out["lifecycle_coverage"] = summarize_lifecycle_coverage(profile_out)
    return profile_out


def compute_operational_efficiency_bridge(data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Baseline spend and expected yearly benefit behind the efficiency estimate.
    Returns None when either annual IT ops spend or efficiency gain % was not captured."""
    exec_sum = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}

    typed_spend = exec_sum.get("annual_it_ops_spend_usd")
    if isinstance(typed_spend, (int, float)) and not isinstance(typed_spend, bool) and math.isfinite(typed_spend) and typed_spend > 0:
        baseline_m = float(typed_spend) / 1_000_000.0
    else:
        parsed = parse_money_to_usd(exec_sum.get("annual_it_ops_spend_estimate"))
        if parsed is None or parsed <= 0:
            return None
        baseline_m = parsed / 1_000_000.0

    def _valid_pct(v: Any) -> Optional[float]:
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0.0 <= v <= 100.0 else None

    raw_eff = exec_sum.get("estimated_efficiency_gain_percentage")
    p_min = _valid_pct(exec_sum.get("estimated_efficiency_pct_min"))
    p_max = _valid_pct(exec_sum.get("estimated_efficiency_pct_max"))
    if p_min is not None and p_max is not None:
        lo, hi = min(p_min, p_max), max(p_min, p_max)
        target_pct = (lo + hi) / 2.0
        label = f"{lo:g}%" if lo == hi else f"{lo:g}% - {hi:g}%"
        if has_captured_value(raw_eff):
            r_min, r_max = parse_pct_range(raw_eff)
            if r_min is not None and r_max is not None and abs(((r_min + r_max) / 2.0) - target_pct) <= 0.5:
                label = str(raw_eff)
    elif p_min is not None:
        target_pct = p_min
        label = f"{p_min:g}%"
    elif p_max is not None:
        target_pct = p_max
        label = f"{p_max:g}%"
    else:
        if not has_captured_value(raw_eff):
            return None
        r_min, r_max = parse_pct_range(raw_eff)
        if r_min is None:
            return None
        target_pct = (r_min + (r_max if r_max is not None else r_min)) / 2.0
        label = str(raw_eff)

    baseline_m = round(max(0.1, baseline_m), 2)
    target_pct = min(40.0, max(1.0, target_pct))

    # Anchor total expected savings to canonical single-source dollar totals when captured
    # (executive_summary.estimated_annual_savings_usd_expected or sum of actionable_recommendations),
    # eliminating rounding drift between the executive summary and recommendations backlog.
    typed_exp = exec_sum.get("estimated_annual_savings_usd_expected")
    rec_exps = [
        float(r["benefit_expected_usd"])
        for r in (data.get("actionable_recommendations") or [])
        if isinstance(r, dict)
        and isinstance(r.get("benefit_expected_usd"), (int, float))
        and not isinstance(r.get("benefit_expected_usd"), bool)
        and math.isfinite(float(r["benefit_expected_usd"]))
        and float(r["benefit_expected_usd"]) > 0
    ]
    if isinstance(typed_exp, (int, float)) and not isinstance(typed_exp, bool) and math.isfinite(float(typed_exp)) and float(typed_exp) > 0:
        total_sav_m = round(float(typed_exp) / 1_000_000.0, 2)
    elif rec_exps:
        total_sav_m = round(sum(rec_exps) / 1_000_000.0, 2)
    else:
        total_sav_m = round(baseline_m * (target_pct / 100.0), 2)
    total_sav_m = min(round(baseline_m * 0.45, 2), max(0.01, total_sav_m))

    return {
        "baseline_m": baseline_m,
        "total_savings_m": total_sav_m,
        "target_pct": target_pct,
        "efficiency_range_label": label,
    }


# ==============================================================================
# MATPLOTLIB CHART RENDERERS
# ==============================================================================


def _add_chart_footer(fig: Any, notice: str = TRADEMARK_NOTICE_SHORT) -> None:
    """Renders the vendor-neutral trademark disclaimer cleanly inside the figure width
    (wrapping to 2 centered lines on narrower figures so it never clips horizontally)."""
    fig_w = float(fig.get_figwidth()) if hasattr(fig, "get_figwidth") else 10.5
    max_chars = max(84, int(fig_w * 12.2))
    footer_txt = textwrap.fill(notice, width=max_chars)
    fs = 6.3 if "\n" in footer_txt else 6.6
    fig.text(
        0.5, 0.008, footer_txt,
        ha="center", va="bottom", fontsize=fs, color=_SLATE, style="italic",
        linespacing=1.15,
    )


def _save_chart(fig: Any, out_path: str, dpi: int = 220, pad_inches: float = 0.08) -> None:
    """Saves chart with tight bounding box and safe padding so legends, labels,
    titles, and trademark footers never clip at figure boundaries."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=dpi, bbox_inches="tight", pad_inches=pad_inches, facecolor="#FFFFFF")
    plt.close(fig)


def _chars_per_axis_unit(ax: Any, fontsize: float, bold: bool = True) -> float:
    """Character-count calibration shared by _fit_label_to_width/_fit_label_to_lines/
    _axis_text_width: estimated axis units (of `ax`'s own coordinate system) occupied by one
    average character at `fontsize`, given the actual physical width `ax` occupies in its
    figure. Consistent with this module's existing textwrap-based long-text handling
    elsewhere (e.g. _add_chart_footer) -- a character-count heuristic, not pixel-perfect text
    measurement, deliberately conservative (slightly UNDER-fills the available width) rather
    than risking a residual overlap."""
    pos = ax.get_position()
    ax_width_in = max(0.1, pos.width * ax.figure.get_figwidth())
    xlim = ax.get_xlim()
    axis_span = abs(xlim[1] - xlim[0]) or 100.0
    char_w_pt = fontsize * (0.62 if bold else 0.56)
    return (char_w_pt / 72.0) * (axis_span / ax_width_in)


def _fit_label_to_width(ax: Any, text: str, max_width_axis_units: float, fontsize: float, bold: bool = True) -> str:
    """Shortens a single-line label (word-boundary truncation + ellipsis via textwrap.shorten)
    so it fits within `max_width_axis_units` of `ax`'s own coordinate system.

    CONFIRMED AS A REAL BUG this fixes: long practice/capability names (e.g. "1.6 Product Model
    & Continual Improvement") drawn with no width awareness at all, so they either overlapped a
    score badge drawn at a fixed position, or spilled straight past their own card's border."""
    if not text:
        return text
    max_chars = max(3, int(max_width_axis_units / _chars_per_axis_unit(ax, fontsize, bold)))
    return textwrap.shorten(text, width=max_chars, placeholder="…")


_LABEL_NUMERIC_PREFIX_RE = re.compile(r"^(\d+(?:\.\d+)*\s+)")


def _fit_label_to_lines(
    ax: Any, text: str, max_width_axis_units: float, fontsize: float, max_lines: int = 2, bold: bool = True,
    single_line_leeway: float = 1.0,
) -> str:
    """Wraps a label to at most `max_lines` lines (word-boundary wrap via textwrap.wrap) so it
    fits within `max_width_axis_units`, appending an ellipsis to the last line if content still
    had to be cut. Use when the shape has vertical room for more than one line -- prefer
    _fit_label_to_width for single-line-height containers.

    `single_line_leeway` > 1.0 gives the (deliberately conservative, see
    _chars_per_axis_unit) single-line fit check some extra benefit of the doubt before
    committing to a wrap -- useful in narrow columns where the baseline conservatism was
    folding labels that would actually have fit on one line.

    Wrapped continuation lines get a hanging indent matching a leading "N.N " numeric
    prefix (e.g. "1.1 Strategy & Portfolio" wraps as "1.1 Strategy &" / "    Portfolio"
    instead of flush-left), so the label reads as one wrapped phrase rather than a prefix
    stacked over an unrelated second line.

    CONFIRMED AS A REAL BUG this fixes: long bullet text (e.g. "Embed Continual Improvement
    backlog into quarterly IT OKRs") drawn as a single unwrapped line, spilling past its stage
    card's right border."""
    if not text:
        return text
    max_chars = max(3, int(max_width_axis_units / _chars_per_axis_unit(ax, fontsize, bold)))
    if len(text) <= max_chars * single_line_leeway:
        return text
    prefix_m = _LABEL_NUMERIC_PREFIX_RE.match(text)
    indent = " " * len(prefix_m.group(1)) if prefix_m else ""
    lines = textwrap.wrap(text, width=max_chars, subsequent_indent=indent)[:max_lines]
    if lines and len(" ".join(l.strip() for l in lines)) < len(text):
        lines[-1] = lines[-1].rstrip(".,; ") + "…"
    return "\n".join(lines) if lines else text


def _axis_text_width(ax: Any, text: str, fontsize: float, bold: bool = True) -> float:
    """Inverse of _fit_label_to_width's own calibration: estimates how many of `ax`'s own
    axis units `text` will occupy at `fontsize`, so a sibling label can reserve exactly that
    much space rather than risk a fixed-offset collision with it."""
    return len(text) * _chars_per_axis_unit(ax, fontsize, bold)


def render_domains_practices_map(profile: Dict[str, Any], out_path: str) -> Optional[str]:
    """Renders the Domain x Practice Architecture Map, strictly filtering to
    assessed domains & practices when running on a partial assessment (mirrors FinOps)."""
    assessed_doms = [d for d in profile["domains"] if d["assessed"]]
    if not assessed_doms:
        return None

    total_p = profile.get("total_practice_count", len(ITSM_PRACTICES))
    assessed_p_count = profile.get("assessed_practice_count", 0)
    is_partial = len(assessed_doms) < len(profile["domains"]) or assessed_p_count < total_p

    fig, ax = plt.subplots(figsize=(11.5, 5.4), dpi=180)
    fig.patch.set_facecolor("white")
    ax.axis("off")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)

    title_txt = (
        f"Assessed ITSM Scope — {len(assessed_doms)} Domain{'s' if len(assessed_doms) != 1 else ''} × {assessed_p_count} Assessed Practice{'s' if assessed_p_count != 1 else ''}"
        if is_partial
        else f"Enterprise IT Service Management (ITSM) Framework — 4 Domains × {total_p} Practices"
    )
    ax.text(50, 99, title_txt, ha="center", va="center", fontsize=12.0, fontweight="bold", color=_NAVY)
    # Wrapped: on one line it ran wider than the figure, and the layout shrank the map to make room.
    ax.text(50, 93.4, textwrap.fill(profile.get("weights_note", ""), 125), ha="center", va="center", fontsize=7.6, color=_SLATE, linespacing=1.05)

    n_cols = len(assessed_doms)
    gap = 2.0 if n_cols <= 2 else 1.6
    max_span = 96.0 if n_cols >= 3 else (76.0 if n_cols == 2 else 46.0)
    col_w = (max_span - gap * (n_cols - 1)) / n_cols
    x0 = (100.0 - max_span) / 2.0

    # Re-normalize domain weights across assessed domains when partial
    w_sum = sum(float(d.get("weight_pct") or 0.0) for d in assessed_doms) or 100.0
    # CONFIRMED AS A REAL BUG: both the domain header ("D1: Strategy &
    # Governance") and the per-practice name line (worst case "1.6  Product
    # Model & Continual Improvement", more than 1.6x any other practice name)
    # were drawn as unconstrained single-line ax.text calls with no width fit
    # at all -- they rendered past their own box's right edge straight into
    # the next column's box, producing garbled overlapping text. Wrap both to
    # at most 2 lines within their own column width instead.
    hdr_h = 11.5
    for d_idx, dom in enumerate(assessed_doms):
        cx = x0 + d_idx * (col_w + gap)
        hdr = patches.FancyBboxPatch((cx, 78.0), col_w, hdr_h, boxstyle="round,pad=0.5", facecolor=dom["color"], edgecolor="none")
        ax.add_patch(hdr)
        hdr_txt = _fit_label_to_lines(ax, f"D{dom['number']}: {dom['short_name']}", col_w - 2.2, fontsize=8.8, max_lines=2)
        ax.text(cx + col_w / 2, 78.0 + hdr_h - 1.6, hdr_txt, ha="center", va="top", fontsize=8.8, fontweight="bold", color="white", linespacing=1.05)
        eff_dom_w = (float(dom["weight_pct"]) / w_sum * 100.0) if is_partial else float(dom["weight_pct"])
        ax.text(cx + col_w / 2, 78.0 + 1.3, f"Weight: {eff_dom_w:.0f}%", ha="center", va="bottom", fontsize=7.8, color="#E2E8F0")

        pracs = [p for p in dom["practices"] if p["assessed"] and p["current_score"] is not None]
        n_p = max(1, len(pracs))
        step = min(13.0, 66.0 / n_p)
        box_h = max(7.2, step - 1.6)
        for p_idx, p in enumerate(pracs):
            py = 75.5 - (p_idx + 1) * step + 1.0
            box = patches.FancyBboxPatch((cx, py), col_w, box_h, boxstyle="round,pad=0.35", facecolor="#EFF6FF", edgecolor=dom["color"], linewidth=0.95)
            ax.add_patch(box)
            name_txt = _fit_label_to_lines(ax, f"{p['id']}  {p['short_name']}", col_w - 2.2, fontsize=7.6, max_lines=2)
            ax.text(cx + 0.8, py + box_h - 0.9, name_txt, ha="left", va="top", fontsize=7.6, fontweight="bold", color=_NAVY, linespacing=1.05)
            score_txt = f"{p['current_score']:.1f}/5 ({p['current_maturity']})"
            ax.text(cx + 0.8, py + 0.9, f"{score_txt}  |  {p['weight_pct']:.1f}%", ha="left", va="bottom", fontsize=6.9, color=_SLATE)

    _add_chart_footer(fig)
    plt.tight_layout(rect=[0, 0.05, 1, 1])
    _save_chart(fig, out_path)
    return out_path


def render_maturity_heatmap(profile: Dict[str, Any], out_path: str) -> Optional[str]:
    """Item 12: Consulting Traffic-Light Practice Maturity Heatmap across assessed domains & practices only."""
    assessed_doms = [
        d for d in profile["domains"]
        if d["assessed"] and any(p["assessed"] and p.get("current_score") is not None for p in d["practices"])
    ]
    if not assessed_doms:
        return None

    fig, ax = plt.subplots(figsize=(11.5, 5.4), dpi=180)
    fig.patch.set_facecolor("white")
    ax.axis("off")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)

    ax.text(50, 96.5, "Enterprise ITSM Practice Maturity Heatmap (Capability Traffic-Light View)",
            ha="center", va="center", fontsize=11.8, fontweight="bold", color=_NAVY)

    # Item 7: Explicit Visual Heatmap Color Legend Swatch Bar (+ Low-Confidence indicator)
    leg_items = [
        ("#FEE2E2", "#B91C1C", "Red (< 2.3): Critical Gap"),
        ("#FEF3C7", "#B45309", "Amber (2.3–2.9): Developing / Defined"),
        ("#DCFCE7", "#047857", "Green (>= 3.0): Defined / Managed+"),
        ("#F1F5F9", "#475569", "[H/M/L!]: Evidence Confidence (! = Low)"),
    ]
    # CONFIRMED AS A REAL BUG: pill width was a hardcoded constant (22.2/22.8)
    # with no relation to each label's actual rendered width, so longer
    # labels (e.g. "Amber (2.3-2.9): Developing / Defined") sat flush against
    # the pill edge and the longest one ("...Evidence Confidence (! = Low)")
    # spilled past its own pill boundary. Size each pill to its own text.
    leg_fontsize = 7.2
    text_start_offset = 2.8
    leg_gap = 1.3
    pill_widths = [text_start_offset + _axis_text_width(ax, lbl, leg_fontsize, bold=True) + 1.3 for _, _, lbl in leg_items]
    avail_w = 95.0
    total_w = sum(pill_widths) + leg_gap * (len(leg_items) - 1)
    if total_w > avail_w:
        shrink = avail_w / total_w
        pill_widths = [pw * shrink for pw in pill_widths]
        total_w = avail_w
    lx = (100.0 - total_w) / 2.0
    for (bg_c, bd_c, lbl), sw_w in zip(leg_items, pill_widths):
        pill_bg = patches.FancyBboxPatch((lx, 88.8), sw_w, 4.4, boxstyle="round,pad=0.25", facecolor=bg_c, edgecolor=bd_c, linewidth=0.9)
        ax.add_patch(pill_bg)
        dot = patches.FancyBboxPatch((lx + 0.6, 89.8), 1.6, 2.4, boxstyle="round,pad=0.1", facecolor=bd_c, edgecolor="none")
        ax.add_patch(dot)
        ax.text(lx + text_start_offset, 91.0, lbl, ha="left", va="center", fontsize=leg_fontsize, fontweight="bold", color=_NAVY)
        lx += sw_w + leg_gap

    n_cols = len(assessed_doms)
    gap = 2.0 if n_cols <= 2 else 1.5
    max_span = 96.5 if n_cols >= 3 else (76.0 if n_cols == 2 else 46.0)
    col_w = (max_span - gap * (n_cols - 1)) / n_cols
    x0 = (100.0 - max_span) / 2.0

    for d_idx, dom in enumerate(assessed_doms):
        cx = x0 + d_idx * (col_w + gap)
        hdr = patches.FancyBboxPatch((cx, 78.2), col_w, 7.8, boxstyle="round,pad=0.4", facecolor=dom["color"], edgecolor="none")
        ax.add_patch(hdr)
        ax.text(cx + col_w / 2, 82.1, f"D{dom['number']}: {dom['short_name']}", ha="center", va="center", fontsize=8.6, fontweight="bold", color="white")

        pracs = [p for p in dom["practices"] if p["assessed"] and p.get("current_score") is not None]
        n_p = max(1, len(pracs))
        step = min(13.0, 66.5 / n_p)
        box_h = max(7.4, step - 1.5)
        for p_idx, p in enumerate(pracs):
            py = 76.0 - (p_idx + 1) * step + 1.0
            sc = float(p["current_score"])
            if sc >= 3.6:
                bg, badge_col, badge_txt = "#DCFCE7", "#15803D", f"{sc:.1f}"
            elif sc >= 3.0:
                bg, badge_col, badge_txt = "#ECFDF5", "#047857", f"{sc:.1f}"
            elif sc >= 2.3:
                bg, badge_col, badge_txt = "#FEF3C7", "#B45309", f"{sc:.1f}"
            else:
                bg, badge_col, badge_txt = "#FEE2E2", "#B91C1C", f"{sc:.1f}"
            badge_txt = f"{sc:.1f}±{p['uncertainty_band']:.1f}" if (p.get("low_confidence_flag") and p.get("uncertainty_band")) else f"{sc:.1f}"
            card = patches.FancyBboxPatch((cx, py), col_w, box_h, boxstyle="round,pad=0.3", facecolor=bg, edgecolor=badge_col, linewidth=1.0)
            ax.add_patch(card)
            conf_tag = ""
            if p.get("confidence"):
                c_ch = p["confidence"][0].upper()
                conf_tag = f" [{c_ch}!]" if p.get("low_confidence_flag") else f" [{c_ch}]"
            pill_w = 6.4 if "±" in badge_txt else 4.2
            label_avail_w = col_w - pill_w - 1.4
            # Wrap to 2 lines (each tile has the vertical room) instead of a
            # mid-phrase single-line ellipsis cut -- a wrapped full name reads
            # as a clean summary rather than an awkward "...Portfolio…" cutoff.
            label_txt = _fit_label_to_lines(ax, f"{p['id']} {p['short_name']}{conf_tag}", label_avail_w, fontsize=7.0, max_lines=3)
            ax.text(cx + 0.7, py + box_h * 0.55, label_txt, ha="left", va="center", fontsize=7.0, fontweight="bold", color=_NAVY, linespacing=1.05)
            pill = patches.FancyBboxPatch((cx + col_w - pill_w - 0.6, py + box_h * 0.22), pill_w, box_h * 0.56, boxstyle="round,pad=0.2", facecolor=badge_col, edgecolor="none")
            ax.add_patch(pill)
            ax.text(cx + col_w - pill_w / 2 - 0.6, py + box_h * 0.50, badge_txt, ha="center", va="center", fontsize=7.0 if "±" in badge_txt else 7.5, fontweight="bold", color="white")

    _add_chart_footer(fig)
    plt.tight_layout(rect=[0, 0.05, 1, 1])
    _save_chart(fig, out_path)
    return out_path


def render_lifecycle_coverage_chart(profile: Dict[str, Any], out_path: str) -> Optional[str]:
    """Item 10: Visual Service Lifecycle Coverage Map across Strategize -> Design -> Transition -> Operate -> Improve."""
    stages = profile.get("lifecycle_coverage") or []
    if not stages:
        return None

    fig, ax = plt.subplots(figsize=(11.5, 4.9), dpi=180)
    fig.patch.set_facecolor("white")
    ax.axis("off")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)

    ax.text(50, 95.5, "Service Lifecycle Coverage Map (Strategize → Design → Transition → Operate → Assure → Improve)",
            ha="center", va="center", fontsize=11.4, fontweight="bold", color=_NAVY)
    ax.text(50, 90.5, "Design (Catalog, ORR, SLA/XLA) separated cleanly from Assure (SRE, Continuity/DR, Security) and Operate",
            ha="center", va="center", fontsize=8.2, color=_SLATE)

    n = len(stages)
    gap = 1.6
    max_span = 96.0 if n >= 4 else (78.0 if n == 3 else 56.0)
    col_w = (max_span - gap * (n - 1)) / n
    x0 = (100.0 - max_span) / 2.0
    min_card_bottom = 100.0

    for idx, st in enumerate(stages):
        cx = x0 + idx * (col_w + gap)
        st_name = st["stage"]
        col = SERVICE_LIFECYCLE_COLORS.get(st_name, _BLUE)
        is_design = st_name == "Design"

        # Stage header card (extra highlight ring on Design per practitioner request)
        hdr = patches.FancyBboxPatch((cx, 73.5), col_w, 12.5, boxstyle="round,pad=0.45", facecolor=col, edgecolor="#0F172A" if is_design else "none", linewidth=1.6 if is_design else 0)
        ax.add_patch(hdr)
        ax.text(cx + col_w / 2, 82.2, st_name.upper(), ha="center", va="center", fontsize=9.2, fontweight="bold", color="white")
        ax.text(cx + col_w / 2, 76.8, f"Avg {st['avg_current']:.2f}/5 ({st['assessed_count']}/{st['total_count']})", ha="center", va="center", fontsize=7.6, color="#E2E8F0")

        # Arrow connector to next stage
        if idx < n - 1:
            ax.annotate("", xy=(cx + col_w + gap - 0.1, 79.8), xytext=(cx + col_w + 0.1, 79.8),
                        arrowprops=dict(arrowstyle="->", color=_SLATE, lw=1.6))

        # Practice pills inside stage
        pracs = st.get("practices") or []
        n_p = max(1, len(pracs))
        step = min(10.8, 62.0 / n_p)
        box_h = max(6.8, step - 1.4)
        for p_i, p_lbl in enumerate(pracs):
            py = 70.5 - (p_i + 1) * step + 0.8
            min_card_bottom = min(min_card_bottom, py)
            card = patches.FancyBboxPatch((cx, py), col_w, box_h, boxstyle="round,pad=0.3", facecolor="#EFF6FF" if is_design else "#F8FAFC", edgecolor=col, linewidth=1.0)
            ax.add_patch(card)
            # Wrap to 3 lines instead of a single-line ellipsis cut -- with 6
            # lifecycle columns most practice names (e.g. "1.1 Strategy &
            # Portfolio") don't fit col_w on one line, and truncating them all
            # to "X.X Name &…" makes distinct practices read as identical.
            # single_line_leeway gives the conservative width estimate some
            # benefit of the doubt so short-ish labels that do fit in this
            # narrow a column aren't folded onto 2 lines unnecessarily.
            p_lbl_fit = _fit_label_to_lines(ax, p_lbl, col_w - 1.4, fontsize=7.0, max_lines=3, single_line_leeway=1.22)
            ax.text(cx + 0.7, py + box_h / 2, p_lbl_fit, ha="left", va="center", fontsize=7.0, fontweight="bold", color=_NAVY, linespacing=1.0)

    # CONFIRMED AS A REAL BUG: a fixed ylim(0, 100) left a large dead strip
    # below the shortest-column cards baked permanently into the saved PNG
    # (bbox_inches="tight" can't remove it -- the full-bleed axes patch
    # spans the entire figure regardless of how little of it has content).
    # Tightening ylim to just clear the lowest card lets the populated
    # region fill the whole canvas instead.
    ax.set_ylim(max(0.0, min_card_bottom - 4.0), 100)

    _add_chart_footer(fig)
    plt.tight_layout(rect=[0, 0.05, 1, 1])
    _save_chart(fig, out_path)
    return out_path


def render_maturity_journey(profile: Dict[str, Any], out_path: str) -> Optional[str]:
    """Item 14: 3-Horizon Maturity Journey View (Current -> Target 12m -> Future Optimized 24m) per domain."""
    assessed_doms = [d for d in profile["domains"] if d["assessed"] and d["current_score"] is not None]
    if not assessed_doms:
        return None

    fig, ax = plt.subplots(figsize=(10.5, 4.6), dpi=180)
    fig.patch.set_facecolor("white")

    # CONFIRMED AS A REAL BUG: `d["target_score"] or 3.8` / `d["future_score"] or
    # 4.5` / `profile["overall_current"] or 2.5` fabricated bars for any
    # assessed domain/overall figure that genuinely had no captured target/
    # future/current value. NaN lets matplotlib simply omit that bar.
    def _or_nan(v: Optional[float]) -> float:
        return v if v is not None else float("nan")

    labels = [d["short_name"] for d in assessed_doms] + ["Overall\nComposite"]
    cur_v = [d["current_score"] for d in assessed_doms] + [_or_nan(profile.get("overall_current"))]
    tgt_v = [_or_nan(d["target_score"]) for d in assessed_doms] + [_or_nan(profile.get("overall_target"))]
    fut_v = [_or_nan(d["future_score"]) for d in assessed_doms] + [_or_nan(profile.get("overall_future"))]

    x = np.arange(len(labels))
    w = 0.25
    b1 = ax.bar(x - w, cur_v, width=w, color=_BLUE, label="Current Baseline")
    b2 = ax.bar(x, tgt_v, width=w, color=_TEAL, label="12-Month Target")
    b3 = ax.bar(x + w, fut_v, width=w, color=_PURPLE, label="Strategic Vision (24m+ / Aspirational)")

    for bars, col in ((b1, _NAVY), (b2, _TEAL), (b3, _PURPLE)):
        for bar in bars:
            h_v = bar.get_height()
            if math.isnan(h_v):
                continue
            ax.text(bar.get_x() + bar.get_width() / 2.0, h_v + 0.08, f"{h_v:.1f}", ha="center", va="bottom", fontsize=7.8, fontweight="bold", color=col)

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.8, fontweight="bold")
    ax.set_ylim(0, 5.5)
    ax.set_ylabel(f"Capability Maturity Score ({MATURITY_SCORE_MIN:.1f} - {MATURITY_SCORE_MAX:.1f})", fontsize=9)
    ax.set_title(
        "Service Management Maturity Journey: Current Baseline → 12-Month Target → Strategic Vision",
        fontsize=10.5, fontweight="bold", color=_NAVY, pad=24,
    )
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(
        loc="lower center", bbox_to_anchor=(0.5, 1.01),
        ncol=3, fontsize=8.2, frameon=False,
    )
    _add_chart_footer(fig)
    fig.tight_layout(rect=[0.0, 0.06, 1.0, 0.97])
    _save_chart(fig, out_path)
    return out_path


def render_confidence_summary_chart(
    confidence_info: Dict[str, Any],
    out_path: str,
    profile: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Item 15 & Release Hardening #3/#8: Assessment Confidence Heatmap by Service Management Area
    plus (when profile is supplied) a right-hand Low-Confidence Practice Watchlist."""
    areas = confidence_info.get("by_area") if isinstance(confidence_info, dict) else None
    if not areas:
        return None

    from process_toolkit.itsm_maturity.validation import extract_low_confidence_practices

    low_pracs = extract_low_confidence_practices(profile, include_medium_if_none=False) if isinstance(profile, dict) else []
    has_watchlist = bool(low_pracs)

    def _short_ev_quality(raw_q: Any) -> str:
        s = str(raw_q or "").strip()
        replacements = (
            ("System Telemetry / Audit Verified", "Telemetry / Audit"),
            ("Stakeholder Interview / Workshop", "Stakeholder Workshop"),
            ("Documented & Sampled", "Documented & Sampled"),
        )
        for old, new in replacements:
            if s.lower() == old.lower():
                return new
        return s

    if has_watchlist:
        fig = plt.figure(figsize=(10.6, 4.7), dpi=220)
        fig.patch.set_facecolor("#FFFFFF")
        ax = fig.add_axes([0.23, 0.19, 0.41, 0.69])
    else:
        fig, ax = plt.subplots(figsize=(9.8, 4.5), dpi=220)
        fig.patch.set_facecolor("#FFFFFF")

    labels = [a["area"] for a in areas]
    pcts = [float(a["confidence_pct"]) for a in areas]
    confs = [a["confidence"] for a in areas]
    colors = [
        _GREEN if c == "High" else (_BLUE if c == "Medium" else (_AMBER if c == "Low" else _RED))
        for c in confs
    ]

    y = np.arange(len(labels))
    ax.barh(y, pcts, color=colors, height=0.58)
    for i, (pct, clbl, a) in enumerate(zip(pcts, confs, areas)):
        q_lbl = _short_ev_quality(a.get("evidence_quality", ""))
        txt = f"{pct:.0f}% ({clbl}) — {q_lbl}" if q_lbl else f"{pct:.0f}% ({clbl})"
        label = ax.text(pct + 2.5, i, txt, va="center", fontsize=7.2 if has_watchlist else 7.6, fontweight="bold", color=_NAVY)
        # White outline, so the 80% threshold line does not run through the words.
        label.set_path_effects([patheffects.withStroke(linewidth=3, foreground="white")])

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8.0 if has_watchlist else 8.4, fontweight="bold")
    ax.invert_yaxis()
    ax.set_xlim(0, 215 if has_watchlist else 205)
    ax.set_xticks([0, 20, 40, 60, 80, 100])
    ax.set_xlabel("Evidence Confidence (%)", fontsize=8.4)
    ax.set_title(
        f"Confidence Heatmap — Overall: {confidence_info['overall_confidence_pct']:.0f}% ({confidence_info['overall_confidence_label']})",
        fontsize=9.8 if has_watchlist else 10.4, fontweight="bold", color=_NAVY, pad=10,
    )
    ax.axvline(80, color=_GREEN, linestyle="--", alpha=0.5, linewidth=1)
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    if has_watchlist:
        ax_w = fig.add_axes([0.665, 0.14, 0.325, 0.77])
        ax_w.set_xlim(0, 100)
        ax_w.set_ylim(0, 100)
        ax_w.axis("off")
        ax_w.add_patch(patches.FancyBboxPatch(
            (1, 1), 98, 98,
            boxstyle="round,pad=0.3,rounding_size=2.0",
            facecolor="#FFFBEB", edgecolor="#D97706", linewidth=1.1, zorder=1,
        ))
        ax_w.text(50, 92.5, "⚠ LOW-CONFIDENCE WATCHLIST", ha="center", va="center", fontsize=8.3, fontweight="bold", color="#92400E")
        ax_w.text(50, 85.5, "Verify via platform telemetry before Phase 2 spend", ha="center", va="center", fontsize=6.6, style="italic", color="#78350F")

        shown = low_pracs[:5]
        # CONFIRMED AS A REAL BUG: the card height cap (15.5) was tuned for
        # the worst case of 5 watchlist items, but when fewer than that are
        # shown (the common case) that same cramped cap was still applied
        # even though plenty of vertical room was unused below -- leaving no
        # room for a wrapped 2-line practice name and forcing a mid-phrase
        # ellipsis cut instead (e.g. "1.6 Product Model & Continual…").
        step = min(25.0, 74.0 / max(1, len(shown)))
        for idx_l, lp in enumerate(shown):
            cy_top = 79.0 - idx_l * step
            cy_bot = cy_top - (step - 2.2)
            card_h = step - 2.2
            ax_w.add_patch(patches.FancyBboxPatch(
                (4, cy_bot), 92, card_h,
                boxstyle="round,pad=0.2,rounding_size=1.2",
                facecolor="#FFFFFF", edgecolor="#F59E0B", linewidth=0.8, zorder=2,
            ))
            score_disp = f"{lp['score_display']}"
            score_w = _axis_text_width(ax_w, score_disp, fontsize=7.4)
            label_disp = _fit_label_to_lines(
                ax_w, f"{lp['id']} {lp['short_name']}", (93 - 7) - score_w - 2.5, fontsize=7.4,
                max_lines=2,
            )
            ax_w.text(
                7, cy_bot + card_h * 0.70,
                label_disp,
                ha="left", va="center", fontsize=7.4, fontweight="bold", color=_NAVY, zorder=3, linespacing=1.05,
            )
            ax_w.text(
                93, cy_bot + card_h * 0.78,
                score_disp,
                ha="right", va="center", fontsize=7.4, fontweight="bold", color="#B45309", zorder=3,
            )
            ax_w.text(
                7, cy_bot + card_h * 0.16,
                f"{lp['confidence']} ({lp['confidence_pct']:.0f}%) · {lp['evidence_quality']}",
                ha="left", va="center", fontsize=6.4, color=_SLATE, zorder=3,
            )
    else:
        fig.tight_layout(rect=[0.0, 0.08, 1.0, 0.97])

    _add_chart_footer(fig)
    _save_chart(fig, out_path)
    return out_path


def render_maturity_trend_chart(data: Dict[str, Any], profile: Dict[str, Any], out_path: str) -> Optional[str]:
    """Release Hardening #14: Multi-Year Maturity Trend Trajectory (Observed History -> Current -> Target -> Vision)
    with confidence uncertainty band on current baseline and horizontal Reference Benchmark line.
    Returns None when no `maturity_history` was captured (zero fabrication)."""
    from process_toolkit.itsm_maturity.validation import extract_maturity_history

    hist = extract_maturity_history(data, profile)
    if len(hist) < 2:
        return None

    fig, ax = plt.subplots(figsize=(10.5, 4.4), dpi=220)
    fig.patch.set_facecolor("#FFFFFF")

    periods = [h["period"] for h in hist]
    scores = [float(h["overall_score"]) for h in hist]
    statuses = [h["status"] for h in hist]
    x = np.arange(len(periods))

    # Split observed/current vs projected target/vision segments
    obs_idx = [i for i, st in enumerate(statuses) if st in ("observed", "baseline", "current")]
    proj_idx = [i for i, st in enumerate(statuses) if st not in ("observed", "baseline", "current")]

    if obs_idx:
        ax.plot([x[i] for i in obs_idx], [scores[i] for i in obs_idx], color=_NAVY, linewidth=2.8, marker="o", markersize=8, label="Observed / Current Baseline", zorder=4)
    if proj_idx:
        # CONFIRMED AS A REAL BUG: when obs_idx is empty (no entry tagged
        # observed/baseline/current -- reachable, since status defaults to
        # "observed" only when the field is omitted, not when every entry
        # explicitly sets a different status), this used to prepend
        # proj_idx[0] onto a segment that already starts with proj_idx[0],
        # duplicating the first plotted point.
        seg_x = [x[i] for i in proj_idx]
        seg_y = [scores[i] for i in proj_idx]
        if obs_idx:
            seg_x = [x[obs_idx[-1]]] + seg_x
            seg_y = [scores[obs_idx[-1]]] + seg_y
        ax.plot(seg_x, seg_y, color=_TEAL, linewidth=2.6, linestyle="--", marker="D", markersize=7.5, label="Planned Trajectory (Target → Vision)", zorder=4)

    # Confidence uncertainty band on current point
    for i, h in enumerate(hist):
        unc = h.get("uncertainty_band")
        if unc and unc > 0:
            ax.errorbar(x[i], scores[i], yerr=unc, fmt="none", ecolor=_AMBER, elinewidth=2.2, capsize=6, label=f"Confidence Band (±{unc:.2f})", zorder=5)
        lbl = f"{scores[i]:.2f}" + (f" (±{unc:.2f})" if unc else "")
        ax.text(x[i], scores[i] + (unc or 0.0) + 0.16, lbl, ha="center", va="bottom", fontsize=8.4, fontweight="bold", color=_NAVY if i in obs_idx else _TEAL)
        if h.get("note"):
            short_n = textwrap.fill(h["note"], width=22)
            ax.text(x[i], max(0.35, scores[i] - 0.42), short_n, ha="center", va="top", fontsize=6.7, color=_SLATE)

    bench = profile.get("overall_benchmark")
    if bench is not None:
        ax.axhline(bench, color=_AMBER, linestyle=":", linewidth=1.6, label=f"Reference Benchmark ({bench:.2f})", zorder=2)

    ax.set_xticks(x)
    ax.set_xticklabels(periods, fontsize=8.8, fontweight="bold")
    ax.set_xlim(-0.35, len(periods) - 0.65)
    ax.set_ylim(0.0, 5.4)
    ax.set_ylabel(f"Composite Capability Maturity ({MATURITY_SCORE_MIN:.1f} - {MATURITY_SCORE_MAX:.1f})", fontsize=8.8)
    ax.set_title("Multi-Year ITSM Capability Maturity Trajectory & Target Horizon", fontsize=10.6, fontweight="bold", color=_NAVY, pad=24)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=4, fontsize=7.6, frameon=False)

    _add_chart_footer(fig)
    fig.tight_layout(rect=[0.0, 0.07, 1.0, 0.96])
    _save_chart(fig, out_path)
    return out_path


def _draw_gauge(ax: Any, score: float, benchmark: Optional[float], title: str, accent: str) -> None:
    ax.set_xlim(-1.25, 1.25)
    ax.set_ylim(-0.25, 1.4)
    ax.axis("off")
    ax.set_aspect("equal")

    # Background arc segments (Initial -> Optimizing)
    seg_colors = [_RED, _ORANGE, _AMBER, _SKY, _GREEN]
    for i, col in enumerate(seg_colors):
        t1 = 180 - i * 36
        t2 = 180 - (i + 1) * 36
        wedge = patches.Wedge((0, 0), 1.0, t2, t1, width=0.22, facecolor=col, alpha=0.22, edgecolor="white", linewidth=1.2)
        ax.add_patch(wedge)

    # Filled active arc. CONFIRMED AS A REAL BUG: this divided by a literal 5.0
    # instead of MATURITY_SCORE_MAX (4.8) -- the same ceiling-mismatch pattern
    # already fixed in resolve_itsm_maturity_profile -- so a genuinely maxed-out
    # "Optimizing" score (4.8) rendered at 96% of the arc and labelled "/ 5.0",
    # visually implying the organization hadn't reached the real top of the scale.
    frac = max(0.0, min(1.0, score / MATURITY_SCORE_MAX))
    fill_end = 180 - frac * 180
    active = patches.Wedge((0, 0), 1.0, fill_end, 180, width=0.22, facecolor=accent, edgecolor="none")
    ax.add_patch(active)

    # Pointer: a rim-side tick (like the benchmark tick below) rather than a
    # full center-to-rim needle. CONFIRMED AS A REAL BUG: a full-radius needle
    # crosses directly through the big score number for any near-vertical
    # angle (i.e. any score near the middle of the scale), since the number is
    # drawn at (0, 0.28) directly along that radius.
    ang = math.radians(fill_end)
    ax.plot(
        [0.80 * math.cos(ang), 1.08 * math.cos(ang)], [0.80 * math.sin(ang), 1.08 * math.sin(ang)],
        color=_NAVY, linewidth=3.2, solid_capstyle="round", zorder=6,
    )

    if benchmark is not None:
        b_ang = math.radians(180 - max(0.0, min(1.0, benchmark / MATURITY_SCORE_MAX)) * 180)
        ax.plot([0.78 * math.cos(b_ang), 1.05 * math.cos(b_ang)], [0.78 * math.sin(b_ang), 1.05 * math.sin(b_ang)], color=_AMBER, linewidth=2.4)

    ax.text(0, 0.28, f"{score:.2f}", ha="center", va="center", fontsize=20, fontweight="bold", color=_NAVY)
    ax.text(0, 0.06, f"/ {MATURITY_SCORE_MAX:.1f}  ({score_to_maturity_level(score)})", ha="center", va="center", fontsize=8.5, fontweight="bold", color=accent)
    ax.text(0, 1.26, title, ha="center", va="center", fontsize=10, fontweight="bold", color=_NAVY)


def render_executive_maturity_overview(profile: Dict[str, Any], out_path: str) -> Optional[str]:
    cur = profile.get("overall_current")
    if cur is None:
        return None
    # CONFIRMED AS A REAL BUG (anti-fabrication violation): this used to fabricate
    # a "Target State Maturity" of cur+1.0 whenever no real target was ever
    # captured, rendering it in a gauge indistinguishable from a genuine captured
    # target. Only draw the target gauge when a real target score exists.
    tgt = profile.get("overall_target")
    bench = profile.get("overall_benchmark")

    fig = plt.figure(figsize=(11.5, 4.8), dpi=180)
    fig.patch.set_facecolor("white")
    gs = fig.add_gridspec(1, 3, width_ratios=[1.0, 1.0, 1.65], wspace=0.22)

    _draw_gauge(fig.add_subplot(gs[0]), cur, bench, "Current (Provisional)" if has_inherited_ratings(profile) else "Current Weighted Maturity", _BLUE)
    ax_tgt = fig.add_subplot(gs[1])
    if tgt is not None:
        _draw_gauge(ax_tgt, tgt, bench, "Target State Maturity", _TEAL)
    else:
        ax_tgt.axis("off")
        ax_tgt.text(0.5, 0.55, "Target State Maturity", ha="center", va="center", fontsize=10, fontweight="bold", color=_NAVY, transform=ax_tgt.transAxes)
        ax_tgt.text(0.5, 0.35, "Not yet captured", ha="center", va="center", fontsize=9, color="#64748B", transform=ax_tgt.transAxes)

    ax = fig.add_subplot(gs[2])
    assessed_doms = [d for d in profile["domains"] if d["assessed"] and d["current_score"] is not None]
    # CONFIRMED AS A REAL BUG: a single-line domain name (e.g. "Transition &
    # Design") rendered wider than the actual margin between this axis and the
    # gauge subplots to its left, so the tick label bled back into the gauge's
    # arc. Wrapping the name across two lines keeps each line short enough to
    # fit the available margin.
    labels = [f"{textwrap.fill(d['short_name'], width=14)}\n({d['weight_pct']:.0f}%)" for d in assessed_doms]
    y = np.arange(len(assessed_doms))
    c_vals = [d["current_score"] for d in assessed_doms]
    # CONFIRMED AS A REAL BUG: `d["target_score"] or 4.0` / `d["benchmark_score"]
    # or 2.7` fabricated a target/benchmark bar for any assessed domain that
    # genuinely had no captured target/benchmark (reachable: a domain can be
    # "assessed" via current_score alone with zero target data). Using NaN
    # instead of a fake constant means matplotlib simply omits that bar/marker.
    t_vals = [d["target_score"] if d["target_score"] is not None else float("nan") for d in assessed_doms]
    b_vals = [d["benchmark_score"] if d["benchmark_score"] is not None else float("nan") for d in assessed_doms]

    ax.barh(y + 0.18, c_vals, height=0.32, color=_BLUE, label="Current")
    ax.barh(y - 0.18, t_vals, height=0.32, color=_TEAL, alpha=0.85, label="Target")
    ax.scatter(b_vals, y + 0.18, color=_AMBER, zorder=5, s=42, marker="D", label="Illustrative Benchmark")
    for idx, (cv, tv) in enumerate(zip(c_vals, t_vals)):
        if cv >= 0.9:
            ax.text(cv - 0.12, idx + 0.18, f"{cv:.1f}", va="center", ha="right", fontsize=8.0, fontweight="bold", color="white", zorder=4)
        else:
            ax.text(cv + 0.10, idx + 0.18, f"{cv:.1f}", va="center", ha="left", fontsize=8.0, fontweight="bold", color=_NAVY, zorder=4)
        if not math.isnan(tv):
            ax.text(tv + 0.08, idx - 0.18, f"{tv:.1f}", va="center", ha="left", fontsize=8.0, fontweight="bold", color=_TEAL, zorder=4)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8.5, fontweight="bold")
    ax.invert_yaxis()
    ax.set_xlim(0, 5.55)
    ax.set_xlabel(f"Maturity Score ({MATURITY_SCORE_MIN:.1f} - {MATURITY_SCORE_MAX:.1f})", fontsize=8.6, labelpad=6)
    dom_title = (
        "4-Domain Maturity Breakdown vs. Illustrative Benchmark"
        if len(assessed_doms) == len(profile["domains"])
        else f"Assessed Domain Maturity vs. Illustrative Benchmark ({len(assessed_doms)} of {len(profile['domains'])} Domains)"
    )
    ax.set_title(dom_title, fontsize=10.2, fontweight="bold", color=_NAVY, pad=24)
    ax.grid(axis="x", linestyle="--", alpha=0.4)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(
        loc="lower center", bbox_to_anchor=(0.5, 1.01),
        ncol=3, fontsize=7.9, frameon=False, handletextpad=0.4, columnspacing=1.0,
    )

    _add_chart_footer(fig)
    fig.subplots_adjust(left=0.04, right=0.97, top=0.84, bottom=0.17, wspace=0.26)
    _save_chart(fig, out_path)
    return out_path


def render_weighting_model_chart(profile: Dict[str, Any], out_path: str) -> str:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 4.8), dpi=180, gridspec_kw={"width_ratios": [1.0, 1.4]})
    fig.patch.set_facecolor("white")

    all_doms = profile["domains"]
    assessed_doms = [d for d in all_doms if d.get("assessed")]
    is_partial = 0 < len(assessed_doms) < len(all_doms)
    doms = assessed_doms if assessed_doms else all_doms

    raw_dom_sum = sum(float(d["weight_pct"]) for d in doms) or 100.0
    sizes = [round(float(d["weight_pct"]) / raw_dom_sum * 100.0, 1) if is_partial else float(d["weight_pct"]) for d in doms]
    colors = [d["color"] for d in doms]
    labels = [f"{d['short_name']}\n({sz:.0f}%)" for d, sz in zip(doms, sizes)]
    ax1.pie(sizes, labels=labels, colors=colors, startangle=90, wedgeprops={"width": 0.42, "edgecolor": "white"}, textprops={"fontsize": 8.5})
    ax1.set_title(
        "Assessed Domain Weight Share (100%)" if is_partial else "4-Domain Weight Distribution (100%)",
        fontsize=10, fontweight="bold", color=_NAVY,
    )

    assessed_pracs = [p for d in doms for p in d["practices"] if p.get("assessed")]
    all_p = assessed_pracs if assessed_pracs else [p for d in doms for p in d["practices"]]
    p_partial = bool(assessed_pracs) and len(assessed_pracs) < profile.get("total_practice_count", len(ITSM_PRACTICES))
    raw_p_sum = sum(float(p["weight_pct"]) for p in all_p) or 100.0
    top_p = sorted(all_p, key=lambda x: x["weight_pct"], reverse=True)[:10]
    plot_w = [round(float(p["weight_pct"]) / raw_p_sum * 100.0, 1) if p_partial else float(p["weight_pct"]) for p in top_p]
    y = np.arange(len(top_p))
    ax2.barh(y, plot_w, color=_SKY, height=0.6)
    for i, wv in enumerate(plot_w):
        ax2.text(wv + max(plot_w) * 0.02, i, f"{wv:.1f}%", va="center", fontsize=8, fontweight="bold", color=_NAVY)
    ax2.set_yticks(y)
    ax2.set_yticklabels([f"{p['id']} {p['short_name']}" for p in top_p], fontsize=8.2)
    ax2.invert_yaxis()
    ax2.set_xlim(0, max(plot_w) * 1.24)
    ax2.set_xlabel("Effective Practice Weight (%)" if p_partial else "Practice Weight (%)", fontsize=8.5)
    ax2.set_title(
        f"Assessed Practice Weights ({len(all_p)} Assessed, Re-Normalized)" if p_partial else "Top 10 Highest-Weighted ITSM Practices",
        fontsize=10, fontweight="bold", color=_NAVY,
    )
    ax2.grid(axis="x", linestyle="--", alpha=0.4)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    preset_raw = str((profile.get("weights") or {}).get("preset") or "enterprise_default")
    preset_lbl = preset_raw.replace("_", " ").title()
    dom_summary = "  |  ".join(f"{d['short_name']} {sz:.0f}%" for d, sz in zip(doms, sizes))
    fig.suptitle(
        f"Practice Weighting Model — {preset_lbl} (Normalized to 100%)",
        fontsize=11.0, fontweight="bold", color=_NAVY, y=0.985,
    )
    fig.text(
        0.5, 0.925, textwrap.fill(dom_summary, width=124),
        ha="center", va="top", fontsize=8.4, fontweight="bold", color=_SLATE,
    )
    _add_chart_footer(fig)
    plt.tight_layout(rect=[0.0, 0.06, 1.0, 0.88])
    _save_chart(fig, out_path)
    return out_path


def render_full_maturity_dashboard(profile: Dict[str, Any], out_path: str) -> Optional[str]:
    assessed_doms = [
        d for d in profile["domains"]
        if d["assessed"] and any(p["assessed"] and p.get("current_score") is not None for p in d["practices"])
    ]
    if not assessed_doms:
        return None

    n_dom = len(assessed_doms)
    if n_dom == 1:
        fig, ax_single = plt.subplots(1, 1, figsize=(9.6, 4.4), dpi=180)
        axes_flat = [ax_single]
    elif n_dom == 2:
        fig, axes = plt.subplots(1, 2, figsize=(11.8, 4.8), dpi=180)
        axes_flat = list(axes.flatten())
    else:
        fig, axes = plt.subplots(2, 2, figsize=(12.0, 7.2), dpi=180)
        axes_flat = list(axes.flatten())
    fig.patch.set_facecolor("white")

    for idx, ax in enumerate(axes_flat):
        if idx >= n_dom:
            ax.axis("off")
            continue
        dom = assessed_doms[idx]
        pracs = [p for p in dom["practices"] if p["assessed"] and p["current_score"] is not None]
        y = np.arange(len(pracs))
        c_v = [p["current_score"] for p in pracs]
        # CONFIRMED AS A REAL BUG: `p["target_score"] or 4.0` fabricated a target
        # bar for any assessed practice with no captured target; NaN lets
        # matplotlib simply omit that bar instead.
        t_v = [p["target_score"] if p["target_score"] is not None else float("nan") for p in pracs]
        b_v = [p["industry_benchmark"] for p in pracs]
        ax.barh(y + 0.17, c_v, height=0.30, color=dom["color"], label="Current")
        ax.barh(y - 0.17, t_v, height=0.30, color="#94A3B8", alpha=0.75, label="Target")
        ax.scatter(b_v, y + 0.17, color=_AMBER, s=28, marker="D", zorder=5, label="Benchmark")
        for j, (cv, tv) in enumerate(zip(c_v, t_v)):
            # CONFIRMED AS A REAL BUG: a fixed `cv + 0.07` offset put the value label directly
            # under the benchmark diamond whenever the benchmark sat close to (or past) the
            # current score. Anchor past whichever of the two is further right instead, so the
            # label never collides with the marker.
            bv_j = b_v[j]
            bv_safe = bv_j if isinstance(bv_j, (int, float)) and math.isfinite(bv_j) else cv
            label_x = max(cv, bv_safe) + 0.10
            ax.text(label_x, j + 0.17, f"{cv:.1f}", va="center", fontsize=7.5, fontweight="bold", color=_NAVY)
        ax.set_yticks(y)
        ax.set_yticklabels([f"{p['id']} {p['short_name']}" for p in pracs], fontsize=8)
        ax.invert_yaxis()
        ax.set_xlim(0, 5.4)
        ax.set_title(f"D{dom['number']}: {dom['title']} ({dom['current_score']:.1f}/{MATURITY_SCORE_MAX:.1f})", fontsize=9.2, fontweight="bold", color=dom["color"])
        ax.grid(axis="x", linestyle="--", alpha=0.35)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        if idx == 0:
            ax.legend(loc="lower right", fontsize=7.2)

    ov = profile.get("overall_current")
    total_p = profile.get("total_practice_count", len(ITSM_PRACTICES))
    assessed_p = profile.get("assessed_practice_count", 0)
    scope_lbl = (
        f"4 Domains × {total_p} Practices"
        if n_dom == len(profile["domains"]) and assessed_p == total_p
        else f"{n_dom} Assessed Domain{'s' if n_dom != 1 else ''} × {assessed_p} Practice{'s' if assessed_p != 1 else ''}"
    )
    fig.suptitle(
        f"Service Management Maturity Dashboard ({scope_lbl}) — Composite: {ov:.2f}/{MATURITY_SCORE_MAX:.1f} ({profile.get('overall_current_maturity')})"
        if ov is not None else f"Service Management Maturity Dashboard ({scope_lbl})",
        fontsize=11.2, fontweight="bold", color=_NAVY, y=0.98,
    )
    _add_chart_footer(fig)
    plt.tight_layout(rect=[0, 0.05, 1, 0.94])
    _save_chart(fig, out_path)
    return out_path


def render_domain_practice_card(dom: Dict[str, Any], out_path: str) -> Optional[str]:
    pracs = [p for p in dom["practices"] if p["assessed"] and p["current_score"] is not None]
    if not pracs:
        return None
    fig, ax = plt.subplots(figsize=(9.2, 3.6), dpi=180)
    fig.patch.set_facecolor("white")
    y = np.arange(len(pracs))
    c_v = [p["current_score"] for p in pracs]
    # CONFIRMED AS A REAL BUG: same fabrication pattern as render_full_maturity_dashboard.
    t_v = [p["target_score"] if p["target_score"] is not None else float("nan") for p in pracs]
    b_v = [p["industry_benchmark"] for p in pracs]

    ax.barh(y + 0.18, c_v, height=0.32, color=dom["color"], label="Current Score")
    ax.barh(y - 0.18, t_v, height=0.32, color=_TEAL, alpha=0.75, label="Target Score")
    ax.scatter(b_v, y + 0.18, color=_AMBER, s=40, marker="D", zorder=5, label="Illustrative Benchmark")
    for j, (cv, tv) in enumerate(zip(c_v, t_v)):
        ax.text(cv + 0.08, j + 0.18, f"{cv:.1f}", va="center", fontsize=8, fontweight="bold", color=_NAVY)
        if not math.isnan(tv):
            ax.text(tv + 0.08, j - 0.18, f"{tv:.1f}", va="center", fontsize=8, color=_TEAL)

    ax.set_yticks(y)
    ax.set_yticklabels([f"{p['id']} {p['name']} ({p['weight_pct']:.1f}%)" for p in pracs], fontsize=8.3)
    ax.invert_yaxis()
    ax.set_xlim(0, 5.55)
    ax.set_xlabel(f"Maturity Score ({MATURITY_SCORE_MIN:.1f} - {MATURITY_SCORE_MAX:.1f})", fontsize=8.5)
    ax.set_title(
        f"Domain {dom['number']}: {dom['title']} — Weighted Avg {dom['current_score']:.2f}/{MATURITY_SCORE_MAX:.1f}",
        fontsize=10, fontweight="bold", color=dom["color"], pad=22,
    )
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(
        loc="lower center", bbox_to_anchor=(0.5, 1.01),
        ncol=3, fontsize=7.6, frameon=False,
    )
    _add_chart_footer(fig)
    fig.tight_layout(rect=[0.0, 0.07, 1.0, 0.97])
    _save_chart(fig, out_path)
    return out_path


# Lower bounds of Developing, Defined, Managed and Optimizing (see score_to_maturity_level)
_LEVEL_THRESHOLDS = (1.6, 2.6, 3.6, 4.4)


def _report_card(dom: Dict[str, Any]) -> Dict[str, Any]:
    """An ITSM domain in the shape the shared dashboard card draws."""
    return {
        "number": f"{dom['number']}.0",
        "title": dom["title"],
        "short_label": dom["short_name"].upper(),
        "assessed": dom["assessed"],
        "current_score": dom["current_score"],
        "target_score": dom["target_score"],
        "industry_benchmark": dom["benchmark_score"],
        "gauge_dividers": _LEVEL_THRESHOLDS,
        "capabilities": [
            {**p, "short_name": f"{p['id']} {textwrap.fill(p['short_name'], 24)}"}
            for p in dom["practices"] if p["assessed"] and p.get("current_score") is not None
        ],
    }


def render_report_domain_card(dom: Dict[str, Any], out_path: str) -> Optional[str]:
    """The domain card at the start of each report domain section, as in the FinOps report."""
    from .finops_charts import render_domain_capability_card

    card = _report_card(dom)
    return render_domain_capability_card(card, out_path) if card["capabilities"] else None


def render_report_dashboard(profile: Dict[str, Any], out_path: str) -> Optional[str]:
    """Six-panel dashboard in the FinOps report's layout: overall gauges, domain overview,
    and one card per domain. None below three assessed domains, where it is mostly empty."""
    from .finops_charts import (
        HEX_BORDER, HEX_CURRENT_BLUE, HEX_DOMAIN_BLUE, HEX_MUTED, HEX_NAVY, HEX_SLATE, HEX_TARGET_GREEN,
        FancyBboxPatch, _draw_domain_card_on_axes, _draw_semi_gauge,
    )

    domains = [d for d in profile["domains"] if d["assessed"] and d.get("current_score") is not None]
    if len(domains) < 3 or profile.get("overall_current") is None:
        return None
    provisional = has_inherited_ratings(profile)

    fig = plt.figure(figsize=(13.5, 7.2), dpi=220)
    fig.patch.set_facecolor("#FFFFFF")

    def panel(rect: List[float]) -> Any:
        ax = fig.add_axes(rect)
        ax.set_xlim(0, 100)
        ax.set_ylim(0, 82)
        ax.axis("off")
        ax.add_patch(FancyBboxPatch(
            (0.5, 0.5), 99, 81, boxstyle="round,pad=0.3,rounding_size=2.0",
            facecolor="#FFFFFF", edgecolor=HEX_BORDER, linewidth=1.1, zorder=1,
        ))
        return ax

    ax = panel([0.01, 0.53, 0.30, 0.45])
    ax.text(50, 74.5, "ITSM MATURITY ASSESSMENT", ha="center", va="center", fontsize=10.2, fontweight="bold", color=HEX_DOMAIN_BLUE)
    ax.text(50, 68.0, "OVERALL MATURITY vs. ILLUSTRATIVE BENCHMARK", ha="center", va="center", fontsize=7.0, fontweight="bold", color=HEX_MUTED)
    for i, level in enumerate(("Initial", "Developing", "Defined", "Managed", "Optimizing")):
        x, active = 12 + i * 19, level == profile.get("overall_current_maturity")
        ax.add_patch(FancyBboxPatch(
            (x - 8.4, 52), 16.8, 9, boxstyle="round,pad=0.25,rounding_size=1.2", linewidth=0.8, zorder=2,
            facecolor=HEX_DOMAIN_BLUE if active else "#EFF6FF", edgecolor=HEX_DOMAIN_BLUE,
        ))
        ax.text(x, 56.5, level.upper(), ha="center", va="center", fontsize=5.7, fontweight="bold", zorder=3,
                color="#FFFFFF" if active else HEX_DOMAIN_BLUE)
    bench = profile.get("overall_benchmark")
    for x, key, color, label in (
        (27, "overall_current", HEX_CURRENT_BLUE, "CURRENT (PROVISIONAL)" if provisional else "CURRENT RATING"),
        (73, "overall_target", HEX_TARGET_GREEN, "TARGET RATING"),
    ):
        if profile.get(key) is not None:
            _draw_semi_gauge(
                ax, x, 20, 18.0, profile[key], color, label, f"Benchmark {bench:.1f}" if bench is not None else "",
                benchmark=bench, font_scale=0.88, dividers=_LEVEL_THRESHOLDS,
            )

    ax = panel([0.01, 0.055, 0.30, 0.45])
    ax.text(50, 75.0, "OVERVIEW", ha="center", va="center", fontsize=10.2, fontweight="bold", color=HEX_NAVY)
    ax = fig.add_axes([0.115, 0.11, 0.18, 0.31])
    for i, dom in enumerate(domains):
        for offset, value, color in ((-0.17, dom["target_score"], HEX_TARGET_GREEN), (0.17, dom["current_score"], HEX_CURRENT_BLUE)):
            if value is not None:
                ax.barh(i + offset, value, height=0.34, color=color, zorder=3)
                ax.text(value - 0.1, i + offset, f"{value:.1f}", va="center", ha="right", fontsize=6.8, fontweight="bold", color="#FFFFFF", zorder=4)
    ax.set_xlim(0, 5.2)
    ax.set_xticks([1, 2, 3, 4, 5])
    ax.set_yticks(range(len(domains)))
    ax.set_yticklabels([textwrap.fill(d["short_name"].upper(), 14) for d in domains], fontsize=6.4, fontweight="bold", color=HEX_SLATE)
    ax.invert_yaxis()
    ax.tick_params(axis="both", length=0)
    ax.tick_params(axis="x", labelsize=6.8, colors=HEX_SLATE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(HEX_BORDER)
    ax.spines["left"].set_color(HEX_SLATE)

    rects = ([0.33, 0.53, 0.32, 0.45], [0.33, 0.055, 0.32, 0.45], [0.67, 0.53, 0.32, 0.45], [0.67, 0.055, 0.32, 0.45])
    for dom, rect in zip(domains, rects):
        _draw_domain_card_on_axes(fig, rect, _report_card(dom), compact=True)

    fig.text(
        0.50, 0.010,
        "LEGEND:  Blue = Current Rating   |   Green = Target Rating   |   Black Tick = Illustrative Reference Benchmark",
        ha="center", va="bottom", fontsize=9.4, fontweight="bold", color=HEX_NAVY,
    )
    note = profile.get("weights_note") or ""
    if provisional:
        note += "   |   * Rating carried from the wider service area"
    fig.text(0.50, -0.016, note, ha="center", va="bottom", fontsize=8.6, color=HEX_MUTED)
    _save_chart(fig, out_path, pad_inches=0.06)
    return out_path


def has_inherited_ratings(profile: Dict[str, Any]) -> bool:
    return any(p.get("rating_inherited") for d in profile["domains"] for p in d["practices"])


def render_savings_by_recommendation(data: Dict[str, Any], bridge: Dict[str, Any], out_path: str) -> Optional[str]:
    """What each recommendation quantifies, with no projected end-state spend."""
    from .finops_charts import render_savings_breakdown

    position = compute_efficiency_position(data)
    if not position:
        return None
    return render_savings_breakdown(
        [(r["id"], r["title"], r["expected_usd"] / 1e6) for r in position["recommendations"]],
        position["quantified_usd"] / 1e6,
        position["range_low_usd"] / 1e6,
        # Expected values sit inside the recommendations' own ranges, so only the part of the
        # estimate that no recommendation covers is drawn as unscoped.
        (position["quantified_usd"] + position["unscoped_high_usd"]) / 1e6,
        bridge["baseline_m"], out_path,
        chart_title="Efficiency opportunity",
        total_label="Quantified total (gross,\nexpected values)",
        axis_label="Estimated benefit ($M per year)",
        range_label=(position["range_low_usd"] / 1e6, position["range_high_usd"] / 1e6),
    )


_SCENARIO_PHASE_COLORS = {
    "Phase 1: Quick Wins": "#DCFCE7",
    "Phase 2: Foundations": "#DBEAFE",
    "Phase 3: Scale & Culture": "#EDE9FE",
}


def render_efficiency_scenario_chart(data: Dict[str, Any], out_path: str) -> Optional[str]:
    """Renders simulate_itsm_maturity_impact's 12-month trajectory as its own
    explicitly-labeled "modeled scenario" chart -- an independent, formula-driven
    what-if simulation, additive to (never replacing) the assessor-captured
    executive_summary benefit range shown elsewhere in the deck. Returns None
    when the simulation has no usable baseline or produced zero levers, matching
    this module's zero-fabrication convention of omitting slides with no data."""
    from process_toolkit.itsm_maturity.simulation import simulate_itsm_maturity_impact

    sim = simulate_itsm_maturity_impact(data)
    if sim.get("status") != "SUCCESS" or not sim.get("simulated_levers"):
        return None

    trajectory = sim["monthly_trajectory"]
    months = [t["month"] for t in trajectory]
    cum_k = [t["cumulative_savings"] / 1000.0 for t in trajectory]
    phases = [t["phase"] for t in trajectory]

    fig = plt.figure(figsize=(11.5, 4.8), dpi=180)
    fig.patch.set_facecolor("white")
    gs = fig.add_gridspec(1, 2, width_ratios=[1.55, 1.0], wspace=0.30)

    ax = fig.add_subplot(gs[0])
    start_idx = 0
    for i in range(1, len(months) + 1):
        if i == len(months) or phases[i] != phases[start_idx]:
            ax.axvspan(
                months[start_idx] - 0.5, months[i - 1] + 0.5,
                color=_SCENARIO_PHASE_COLORS.get(phases[start_idx], "#F1F5F9"), alpha=0.55, zorder=0,
            )
            start_idx = i
    ax.plot(months, cum_k, color=_BLUE, linewidth=2.6, marker="o", markersize=4, zorder=3)
    ax.fill_between(months, 0, cum_k, color=_BLUE, alpha=0.12, zorder=2)
    ax.set_xlim(0.5, 12.5)
    ax.set_xticks(months)
    top_val = max(cum_k) if cum_k else 0.0
    ax.set_ylim(0, top_val * 1.22 if top_val > 0 else 1.0)
    ax.set_xlabel("Month", fontsize=8.6)
    ax.set_ylabel("Cumulative Modeled Savings ($K)", fontsize=8.6)
    ax.set_title("12-Month Modeled Efficiency Scenario", fontsize=11, fontweight="bold", color=_NAVY, pad=12)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    if cum_k:
        ax.annotate(
            f"${cum_k[-1]:,.0f}K by Month 12", xy=(months[-1], cum_k[-1]), xytext=(-6, 12),
            textcoords="offset points", ha="right", fontsize=8.6, fontweight="bold", color=_NAVY,
        )
    legend_handles = [
        patches.Patch(facecolor=col, alpha=0.55, label=lbl.split(": ", 1)[1])
        for lbl, col in _SCENARIO_PHASE_COLORS.items() if lbl in set(phases)
    ]
    if legend_handles:
        ax.legend(handles=legend_handles, loc="upper left", fontsize=7.2, frameon=False)

    ax2 = fig.add_subplot(gs[1])
    ax2.axis("off")
    ax2.set_xlim(0, 100)
    ax2.set_ylim(0, 100)
    ax2.text(2, 97, "MODELED LEVERS", fontsize=9.4, fontweight="bold", color=_NAVY, va="top")
    y = 88
    for lv in sim["simulated_levers"][:4]:
        label = _fit_label_to_lines(ax2, lv["action"], 96, fontsize=7.4, max_lines=2)
        ax2.text(2, y, label, fontsize=7.4, fontweight="bold", color=_NAVY, va="top", linespacing=1.15)
        y -= 10.5 if "\n" in label else 6.5
        # CONFIRMED AS A REAL BUG: a range label like "$390K - $720K/yr" has two
        # literal "$" characters, which matplotlib's mathtext parser treats as a
        # paired math-mode delimiter -- it silently rendered "390K -" in italic
        # math typesetting instead of plain text. Escape every "$" so it's always
        # drawn literally, regardless of how many appear in one string.
        ax2.text(2, y, lv.get("benefit_range_label", "").replace("$", r"\$"), fontsize=7.6, color=_TEAL, fontweight="bold", va="top")
        y -= 10.5
    ax2.axhline(y + 4, xmin=0.02, xmax=0.98, color="#CBD5E1", linewidth=0.9)
    total_range_escaped = sim.get("projected_savings_range_label", "").replace("$", r"\$")
    ax2.text(
        2, max(3, y - 3), f"Total Modeled Range:\n{total_range_escaped}",
        fontsize=8.2, fontweight="bold", color=_NAVY, va="top", linespacing=1.2,
    )

    fig.text(
        0.5, 0.965,
        "ILLUSTRATIVE WHAT-IF MODEL — independent simulation derived from captured baseline metrics. "
        "Not a committed forecast; does not override the Executive Summary's own captured benefit range.",
        ha="center", va="top", fontsize=7.4, style="italic", color=_SLATE,
    )
    _add_chart_footer(fig)
    fig.subplots_adjust(left=0.07, right=0.97, top=0.82, bottom=0.14, wspace=0.30)
    _save_chart(fig, out_path)
    return out_path


def render_5dim_radar_dashboard(data: Dict[str, Any], out_path: str) -> Optional[str]:
    records = [r for r in (data.get("dimension_assessments") or []) if isinstance(r, dict) and has_captured_value(r)]
    if not records:
        return None
    parsed = [extract_dimension_scores_0_to_20(r) for r in records]
    cur_avgs = []
    tgt_avgs = []
    for k in ITSM_DIMENSION_KEYS:
        cv = [p["current"][k] for p in parsed if p["current"][k] is not None]
        tv = [p["target"][k] for p in parsed if p["target"][k] is not None]
        cur_avgs.append(sum(cv) / len(cv) if cv else 0.0)
        tgt_avgs.append(sum(tv) / len(tv) if tv else 3.5)

    angles = np.linspace(0, 2 * np.pi, len(ITSM_DIMENSIONS), endpoint=False).tolist()
    angles += angles[:1]
    c_plot = cur_avgs + cur_avgs[:1]
    t_plot = tgt_avgs + tgt_avgs[:1]

    fig = plt.figure(figsize=(9.6, 5.2), dpi=220)
    fig.patch.set_facecolor("white")
    ax = fig.add_subplot(111, polar=True)
    ax.plot(angles, t_plot, color=_TEAL, linewidth=2.2, linestyle="--", label="Target (0-4)")
    ax.fill(angles, t_plot, color=_TEAL, alpha=0.12)
    ax.plot(angles, c_plot, color=_BLUE, linewidth=2.6, label="Current (0-4)")
    ax.fill(angles, c_plot, color=_BLUE, alpha=0.22)
    ax.set_theta_offset(math.pi / 2)
    ax.set_theta_direction(-1)
    ax.set_xticks(angles[:-1])
    # CONFIRMED AS A REAL BUG: a single-newline replace left "Metrics & Continual
    # Improvement"'s second line ("& Continual Improvement", 23 chars) far wider
    # than the other 4 dimension labels. bbox_inches="tight" crops the saved PNG
    # to its furthest-out artist, so that one long line sat almost flush against
    # the saved image's own left edge (and hence the slide margin once placed).
    # A width-balanced wrap keeps every label's widest line comparable.
    ax.set_xticklabels([textwrap.fill(d, width=13) for d in ITSM_DIMENSIONS], fontsize=8.5, fontweight="bold")
    # Anchor side labels on their inner edge: centred, long names ran across the outer ring.
    for label, angle in zip(ax.get_xticklabels(), angles):
        side = math.sin(angle)
        label.set_horizontalalignment("center" if abs(side) < 0.1 else ("left" if side > 0 else "right"))
    ax.tick_params(axis="x", pad=12)
    ax.set_ylim(0, 4.0)
    ax.set_yticks([1, 2, 3, 4])
    ax.set_title("5-Dimension Orthogonal Maturity Radar (0-4 Scale)", fontsize=11, fontweight="bold", color=_NAVY, pad=26)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, -0.18), ncol=2, frameon=False, fontsize=8.6)
    _add_chart_footer(fig)
    fig.tight_layout(rect=[0.0, 0.08, 1.0, 0.97])
    _save_chart(fig, out_path, pad_inches=0.22)
    return out_path


def render_roi_effort_matrix(
    data: Dict[str, Any], out_path: str, *,
    footer: str = TRADEMARK_NOTICE_SHORT, title: str = "OPERATIONAL IMPACT vs. IMPLEMENTATION EFFORT",
) -> Optional[str]:
    """Renders a 2-panel Operational Impact vs. Implementation Effort Matrix matching
    FinOps's zero-collision layout:
    - Left panel: 4-quadrant scatter plot with crisp numbered circles (1..N)
    - Right panel: Numbered INITIATIVE KEY card list with wrapped titles & benefit ranges."""
    recs = [r for r in (data.get("actionable_recommendations") or []) if isinstance(r, dict) and has_captured_value(r)][:6]
    if not recs:
        return None

    def _effort_x(eff_raw: Any) -> float:
        e = str(eff_raw or "Medium").strip().lower()
        if "low" in e:
            return 2.4
        if "high" in e:
            return 7.7
        return 5.2

    def _impact_y(rec: Dict[str, Any]) -> float:
        pri = str(rec.get("priority") or "P2").strip().upper()
        base = 7.7 if pri == "P1" else (5.9 if pri == "P2" else 3.4)
        exp_usd = rec.get("benefit_expected_usd")
        if isinstance(exp_usd, (int, float)) and math.isfinite(float(exp_usd)) and float(exp_usd) > 0:
            bonus = min(1.0, max(-0.4, (float(exp_usd) - 400_000.0) / 450_000.0))
            base = max(1.9, min(8.2, base + bonus * 0.7))
        return round(base, 2)

    points: List[Dict[str, Any]] = []
    for idx, r in enumerate(recs, start=1):
        pri = str(r.get("priority") or "P2").strip().upper()
        eff = str(r.get("effort") or "Medium").strip().title()
        rid = str(r.get("id") or r.get("recommendation_id") or f"REC-{idx:02d}")
        rec_title = str(r.get("title") or "Modernization Initiative").strip()
        horizon = str(r.get("horizon") or "").strip()
        low_u = r.get("benefit_low_usd")
        high_u = r.get("benefit_high_usd")
        if isinstance(low_u, (int, float)) and isinstance(high_u, (int, float)) and low_u > 0 and high_u > 0:
            ben_str = f"${int(round(low_u / 1000))}K–${int(round(high_u / 1000))}K/yr"
        else:
            ben_str = str(r.get("financial_impact") or "").split("(")[0].strip()
        col = "#059669" if pri == "P1" else (_BLUE if pri == "P2" else _PURPLE)
        points.append({
            "idx": idx,
            "id": rid,
            "priority": pri,
            "effort": eff,
            "title": rec_title,
            "horizon": horizon,
            "benefit": ben_str,
            "x": _effort_x(eff),
            "y": _impact_y(r),
            "color": col,
        })

    # Deterministic de-collision so numbered bubbles never overlap each other or quadrant headers
    for _ in range(8):
        for i in range(len(points)):
            for j in range(i + 1, len(points)):
                dx = points[j]["x"] - points[i]["x"]
                dy = points[j]["y"] - points[i]["y"]
                dist = math.hypot(dx, dy)
                if dist < 1.15:
                    shift_x = 0.62 if dx >= 0 else -0.62
                    shift_y = 0.42 if dy >= 0 else -0.42
                    points[i]["x"] = max(1.1, min(8.9, points[i]["x"] - shift_x * 0.5))
                    points[j]["x"] = max(1.1, min(8.9, points[j]["x"] + shift_x * 0.5))
                    points[i]["y"] = max(1.8, min(8.1, points[i]["y"] - shift_y * 0.5))
                    points[j]["y"] = max(1.8, min(8.1, points[j]["y"] + shift_y * 0.5))

    fig = plt.figure(figsize=(11.2, 4.75), dpi=220)
    fig.patch.set_facecolor("#FFFFFF")

    # Left card frame
    ax_lbg = fig.add_axes([0.01, 0.08, 0.54, 0.90])
    ax_lbg.set_xlim(0, 100)
    ax_lbg.set_ylim(0, 50)
    ax_lbg.axis("off")
    ax_lbg.add_patch(patches.FancyBboxPatch(
        (0.5, 0.5), 99, 49,
        boxstyle="round,pad=0.3,rounding_size=1.4",
        facecolor="#FFFFFF", edgecolor="#CBD5E1", linewidth=1.1, zorder=1,
    ))
    ax_lbg.text(
        50, 46.5, title,
        ha="center", va="center", fontsize=9.4, fontweight="bold", color=_NAVY,
    )

    # Quadrant scatter axes inside left card
    ax = fig.add_axes([0.075, 0.19, 0.45, 0.67])
    ax.set_facecolor("#FFFFFF")
    ax.axvspan(0, 5, ymin=0.5, ymax=1.0, color="#DCFCE7", alpha=0.50, zorder=0)
    ax.axvspan(5, 10, ymin=0.5, ymax=1.0, color="#DBEAFE", alpha=0.50, zorder=0)
    ax.axvspan(0, 5, ymin=0.0, ymax=0.5, color="#FEF3C7", alpha=0.40, zorder=0)
    ax.axvspan(5, 10, ymin=0.0, ymax=0.5, color="#FEE2E2", alpha=0.35, zorder=0)
    ax.axhline(5.0, color=_SLATE, linestyle="--", linewidth=0.95, zorder=1)
    ax.axvline(5.0, color=_SLATE, linestyle="--", linewidth=0.95, zorder=1)

    ax.text(0.35, 9.65, "QUICK WINS\n(High Impact / Low Effort)", ha="left", va="top", fontsize=7.2, fontweight="bold", color="#166534")
    ax.text(9.65, 9.65, "STRATEGIC BETS\n(High Impact / Higher Effort)", ha="right", va="top", fontsize=7.2, fontweight="bold", color="#1E40AF")
    ax.text(0.35, 0.35, "TACTICAL FILL-INS", ha="left", va="bottom", fontsize=7.0, fontweight="bold", color="#92400E")
    ax.text(9.65, 0.35, "DEFER / RE-SCOPE", ha="right", va="bottom", fontsize=7.0, fontweight="bold", color="#991B1B")

    for pt in points:
        ax.scatter(pt["x"], pt["y"], s=320, color=pt["color"], edgecolor="#FFFFFF", linewidth=1.8, zorder=5)
        ax.text(pt["x"], pt["y"], str(pt["idx"]), ha="center", va="center", fontsize=8.8, fontweight="bold", color="#FFFFFF", zorder=6)

    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)
    ax.set_xticks([2.0, 5.0, 8.0])
    ax.set_xticklabels(["Low", "Medium", "High"], fontsize=7.8, fontweight="bold", color=_SLATE)
    ax.set_yticks([2.0, 5.0, 8.0])
    ax.set_yticklabels(["Low", "Med", "High"], fontsize=7.8, fontweight="bold", color=_SLATE)
    ax.set_xlabel("Implementation Effort & Complexity →", fontsize=8.2, fontweight="bold", color=_SLATE, labelpad=4)
    ax.set_ylabel("Operational & Financial Impact →", fontsize=8.2, fontweight="bold", color=_SLATE, labelpad=4)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#94A3B8")
    ax.spines["bottom"].set_color("#94A3B8")

    # Right card: Numbered Initiative Key
    ax_key = fig.add_axes([0.565, 0.08, 0.425, 0.90])
    ax_key.set_xlim(0, 100)
    ax_key.set_ylim(0, 50)
    ax_key.axis("off")
    ax_key.add_patch(patches.FancyBboxPatch(
        (0.5, 0.5), 99, 49,
        boxstyle="round,pad=0.3,rounding_size=1.4",
        facecolor="#FFFFFF", edgecolor="#CBD5E1", linewidth=1.1, zorder=1,
    ))
    ax_key.text(3.5, 46.5, "INITIATIVE KEY", ha="left", va="center", fontsize=9.4, fontweight="bold", color=_NAVY)

    # Compact priority legend pills top-right
    for lx, plbl, pcol in ((62.0, "P1", "#059669"), (74.5, "P2", _BLUE), (87.0, "P3", _PURPLE)):
        ax_key.add_patch(patches.FancyBboxPatch(
            (lx, 44.7), 10.2, 3.6,
            boxstyle="round,pad=0.15,rounding_size=0.8",
            facecolor=pcol, edgecolor="none", zorder=2,
        ))
        ax_key.text(lx + 5.1, 46.5, plbl, ha="center", va="center", fontsize=6.9, fontweight="bold", color="#FFFFFF", zorder=3)

    n_pts = max(1, len(points))
    usable_h = 41.0
    step_y = usable_h / n_pts
    card_h = min(6.2, step_y - 0.9)
    for i, pt in enumerate(points):
        cy_top = 42.6 - i * step_y
        cy_bot = cy_top - card_h
        ax_key.add_patch(patches.FancyBboxPatch(
            (2.8, cy_bot), 94.4, card_h,
            boxstyle="round,pad=0.2,rounding_size=0.9",
            facecolor="#F8FAFC", edgecolor="#E2E8F0", linewidth=0.8, zorder=2,
        ))
        # Numbered circle badge (scatter stays perfectly circular regardless of axes aspect ratio)
        ax_key.scatter([7.0], [cy_bot + card_h * 0.50], s=215, color=pt["color"], edgecolor="none", zorder=3)
        ax_key.text(7.0, cy_bot + card_h * 0.50, str(pt["idx"]), ha="center", va="center", fontsize=7.8, fontweight="bold", color="#FFFFFF", zorder=4)

        title_lines = textwrap.wrap(pt["title"], width=48)[:2]
        if len(title_lines) == 2 and len(" ".join(title_lines)) < len(pt["title"]):
            title_lines[1] = title_lines[1].rstrip(".,; ") + "…"
        title_str = "\n".join(title_lines)
        ax_key.text(
            12.2, cy_bot + card_h * 0.67, title_str,
            ha="left", va="center", fontsize=7.1, fontweight="bold", color=_NAVY,
            linespacing=1.08, parse_math=False, zorder=3,
        )
        meta_parts = [pt["id"], pt["priority"], f"{pt['effort']} Effort"]
        if pt["benefit"]:
            meta_parts.append(pt["benefit"])
        if pt["horizon"]:
            meta_parts.append(pt["horizon"])
        ax_key.text(
            12.2, cy_bot + card_h * 0.19, "  |  ".join(meta_parts),
            ha="left", va="center", fontsize=6.4, color=_SLATE, parse_math=False, zorder=3,
        )

    _add_chart_footer(fig, footer)
    _save_chart(fig, out_path)
    return out_path


def render_adoption_ocm_playbook(profile: Dict[str, Any], out_path: str) -> str:
    fig, ax = plt.subplots(figsize=(10.5, 4.2), dpi=180)
    fig.patch.set_facecolor("white")
    ax.axis("off")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)

    ax.text(50, 92, "3-Stage Service Management Adoption & Organizational Change (OCM) Playbook",
            ha="center", va="center", fontsize=11.5, fontweight="bold", color=_NAVY)

    stages = [
        ("Stage 1: Stabilize (0-30 Days)", _BLUE, 4, [
            "• Charter ITSM Practice Owners & MIM Bridge",
            "• Automate top 5 high-volume catalog requests",
            "• Enforce P1 PIR & KCS knowledge capture",
        ]),
        ("Stage 2: Standardize (30-90 Days)", _TEAL, 36, [
            "• Pre-approve Standard Changes + CI/CD gates",
            "• Deploy auto-discovered Tier-1 CMDB mapping",
            "• Launch proactive Problem trend reviews",
        ]),
        ("Stage 3: Optimize (90-180 Days)", _PURPLE, 68, [
            "• Roll out AIOps correlation & self-healing",
            "• Pair contractual SLAs with user XLAs/DEX",
            "• Embed Continual Improvement backlog into quarterly IT OKRs",
        ]),
    ]
    for title, col, x_pos, bullets in stages:
        card = patches.FancyBboxPatch((x_pos, 24), 28, 56, boxstyle="round,pad=1.0", facecolor=_LIGHT, edgecolor=col, linewidth=2.0)
        ax.add_patch(card)
        hdr = patches.FancyBboxPatch((x_pos, 67), 28, 13, boxstyle="round,pad=0.6", facecolor=col, edgecolor="none")
        ax.add_patch(hdr)
        ax.text(x_pos + 14, 73.5, title, ha="center", va="center", fontsize=8.8, fontweight="bold", color="white")
        for b_i, b_txt in enumerate(bullets):
            b_txt_fit = _fit_label_to_lines(ax, b_txt, 28 - 1.2 - 1.0, fontsize=8.0, max_lines=2, bold=False)
            ax.text(x_pos + 1.2, 57 - b_i * 12, b_txt_fit, ha="left", va="center", fontsize=8.0, color=_NAVY, linespacing=1.15)

    ax.text(50, 12, "OCM Adoption Curve:  Awareness  →  Acceptance  →  Standard Adoption  →  Embedded Advocacy",
            ha="center", va="center", fontsize=9.0, fontweight="bold", color=_SLATE)
    _add_chart_footer(fig)
    plt.tight_layout(rect=[0, 0.05, 1, 1])
    _save_chart(fig, out_path)
    return out_path


def generate_itsm_maturity_chart_bundle(data: Dict[str, Any], out_dir: Optional[str] = None) -> Dict[str, Any]:
    """Generates and caches all applicable high-res charts for the captured ITSM maturity payload."""
    import tempfile

    payload_hash = hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
    cached = None if out_dir else _CHART_CACHE.get(payload_hash)
    if cached:
        all_exist = all(
            (os.path.isfile(v) if isinstance(v, str) else True)
            for k, v in cached.items()
            if k not in ("profile", "efficiency_bridge", "chart_dir", "domain_charts", "report_domain_charts")
        )
        if all_exist:
            _CHART_CACHE.move_to_end(payload_hash)
            return cached

    # A folder of its own: with one shared by name, another process could read a picture that was still being written.
    own_dir = None if out_dir else tempfile.mkdtemp(prefix="itsm_maturity_charts_")
    out_dir = out_dir or own_dir
    os.makedirs(out_dir, exist_ok=True)

    from process_toolkit.itsm_maturity.validation import compute_assessment_confidence

    profile = resolve_itsm_maturity_profile(data)
    bridge = compute_operational_efficiency_bridge(data)
    conf_info = compute_assessment_confidence(data)
    has_assessed = profile["assessed_practice_count"] > 0

    domains_map = (
        _safe_render("domains_map", render_domains_practices_map, profile, os.path.join(out_dir, "itsm_mat_domains_map.png"))
        if has_assessed
        else None
    )
    exec_overview = (
        _safe_render("executive_overview", render_executive_maturity_overview, profile, os.path.join(out_dir, "itsm_mat_exec_overview.png"))
        if has_assessed or profile["overall_current"] is not None
        else None
    )
    weighting_model = (
        _safe_render("weighting_model", render_weighting_model_chart, profile, os.path.join(out_dir, "itsm_mat_weighting_model.png"))
        if has_assessed or has_captured_value(data.get("practice_weights"))
        else None
    )
    full_dashboard = (
        _safe_render("full_dashboard", render_full_maturity_dashboard, profile, os.path.join(out_dir, "itsm_mat_full_dashboard.png"))
        if has_assessed
        else None
    )
    maturity_heatmap = (
        _safe_render("maturity_heatmap", render_maturity_heatmap, profile, os.path.join(out_dir, "itsm_mat_heatmap.png"))
        if has_assessed
        else None
    )
    maturity_journey = (
        _safe_render("maturity_journey", render_maturity_journey, profile, os.path.join(out_dir, "itsm_mat_journey.png"))
        if has_assessed
        else None
    )
    lifecycle_coverage = (
        _safe_render("lifecycle_coverage", render_lifecycle_coverage_chart, profile, os.path.join(out_dir, "itsm_mat_lifecycle.png"))
        if has_assessed
        else None
    )
    confidence_summary = (
        _safe_render("confidence_summary", render_confidence_summary_chart, conf_info, os.path.join(out_dir, "itsm_mat_confidence.png"), profile)
        if conf_info.get("has_data")
        else None
    )
    maturity_trend = (
        _safe_render("maturity_trend", render_maturity_trend_chart, data, profile, os.path.join(out_dir, "itsm_mat_trend.png"))
        if has_captured_value(data.get("maturity_history"))
        else None
    )
    efficiency_scenario = _safe_render(
        "efficiency_scenario", render_efficiency_scenario_chart, data, os.path.join(out_dir, "itsm_mat_efficiency_scenario.png"),
    )
    dim_radar = (
        _safe_render("dimension_radar", render_5dim_radar_dashboard, data, os.path.join(out_dir, "itsm_mat_5dim_radar.png"))
        if has_captured_dimension_assessments(data)
        else None
    )
    roi_matrix = (
        _safe_render("roi_matrix", render_roi_effort_matrix, data, os.path.join(out_dir, "itsm_mat_roi_matrix.png"))
        if has_captured_recommendations(data)
        else None
    )
    adoption_playbook = (
        _safe_render("adoption_playbook", render_adoption_ocm_playbook, profile, os.path.join(out_dir, "itsm_mat_adoption_playbook.png"))
        if has_captured_adoption_playbook(data)
        else None
    )

    domain_charts: Dict[str, str] = {}
    for dom in profile["domains"]:
        if not dom["assessed"]:
            continue
        p = _safe_render(f"domain_card[{dom['key']}]", render_domain_practice_card, dom, os.path.join(out_dir, f"itsm_mat_dom_{dom['key']}.png"))
        if p:
            domain_charts[dom["key"]] = p

    # Drawn in the FinOps report's style. A dashboard needs three domains; below that, full_dashboard stands in.
    report_dashboard = (
        _safe_render("report_dashboard", render_report_dashboard, profile, os.path.join(out_dir, "itsm_mat_report_dashboard.png"))
        if has_assessed
        else None
    )
    report_domain_charts = {
        dom["key"]: path for dom in profile["domains"] if dom["assessed"]
        if (path := _safe_render(
            f"report_domain_card[{dom['key']}]", render_report_domain_card, dom,
            os.path.join(out_dir, f"itsm_mat_report_dom_{dom['key']}.png"),
        ))
    }
    savings_by_recommendation = (
        _safe_render(
            "savings_by_recommendation", render_savings_by_recommendation, data, bridge,
            os.path.join(out_dir, "itsm_mat_savings_by_recommendation.png"),
        )
        if bridge
        else None
    )

    bundle = {
        "profile": profile,
        "efficiency_bridge": bridge,
        "confidence_info": conf_info,
        "domains_map": domains_map,
        "executive_overview": exec_overview,
        "weighting_model": weighting_model,
        "full_dashboard": full_dashboard,
        "maturity_heatmap": maturity_heatmap,
        "maturity_journey": maturity_journey,
        "maturity_trend": maturity_trend,
        "lifecycle_coverage": lifecycle_coverage,
        "confidence_summary": confidence_summary,
        "efficiency_scenario": efficiency_scenario,
        "dimension_radar": dim_radar,
        "roi_matrix": roi_matrix,
        "adoption_playbook": adoption_playbook,
        "domain_charts": domain_charts,
        "report_dashboard": report_dashboard,
        "report_domain_charts": report_domain_charts,
        "savings_by_recommendation": savings_by_recommendation,
    }
    if own_dir:
        bundle["chart_dir"] = own_dir
        _CHART_CACHE[payload_hash] = bundle
        while len(_CHART_CACHE) > _CHART_CACHE_MAX:
            _evict_oldest_bundle()
    return bundle
