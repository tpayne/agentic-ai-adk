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

import hashlib
import json
import logging
import math
import os
import re
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import numpy as np

from process_toolkit.itsm_maturity.spreadsheet import parse_money_to_usd, parse_pct_range
from process_toolkit.itsm_maturity.taxonomy import (
    DOMAIN_DISPLAY_NAMES,
    ITSM_DIMENSIONS,
    ITSM_DIMENSION_KEYS,
    ITSM_DOMAINS,
    ITSM_PRACTICES,
    MATURITY_SCORE_MAX,
    MATURITY_SCORE_MIN,
    TRADEMARK_NOTICE_SHORT,
    maturity_label_to_score,
    score_to_maturity_level,
)
from process_toolkit.itsm_maturity.validation import (
    has_captured_adoption_playbook,
    has_captured_dimension_assessments,
    has_captured_recommendations,
    has_captured_value,
    normalize_captured_domains,
)
from process_toolkit.itsm_maturity.weights import (
    compute_weighted_average,
    format_domain_weights_note,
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


def clear_itsm_maturity_chart_cache() -> None:
    _CHART_CACHE.clear()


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
    """Resolves the complete 4-Domain × 20-Practice maturity profile from captured data.

    Unassessed practices are marked `assessed=False` with `None` scores and empty
    narratives — never fabricated or diluted.
    """
    exec_sum = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    resolved_w = resolve_weights(data)
    pw_map = resolved_w["practice_weights"]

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
        if pname and (p.get("current_score") is not None or p.get("current_maturity") or p.get("assessed") is False):
            explicit_by_name[pname] = p

    # Index dimension_assessments by practice name
    dim_by_name: Dict[str, List[Tuple[float, float]]] = {}
    for rec in (data.get("dimension_assessments") or []):
        if not isinstance(rec, dict):
            continue
        parsed = extract_dimension_scores_0_to_20(rec)
        if parsed["current_total"] is not None:
            c5 = round((parsed["current_total"] / 20.0) * MATURITY_SCORE_MAX, 2)
            t5 = round((parsed["target_total"] / 20.0) * MATURITY_SCORE_MAX, 2) if parsed["target_total"] is not None else min(MATURITY_SCORE_MAX, c5 + 0.9)
            dim_by_name.setdefault(parsed["practice"].lower(), []).append((c5, t5))

    # Index maturity_matrix
    mat_by_name: Dict[str, Dict[str, Any]] = {}
    for m in (data.get("maturity_matrix") or []):
        if isinstance(m, dict) and m.get("name"):
            mat_by_name[str(m["name"]).strip().lower()] = m

    captured_domains = normalize_captured_domains(data)

    domains_out: List[Dict[str, Any]] = []
    all_assessed_pairs: List[Tuple[float, float]] = []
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

            explicit_has_score = bool(
                explicit and (explicit.get("current_score") is not None or has_captured_value(explicit.get("current_maturity")))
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
                    "description": p_spec.description,
                    "assessed": False,
                    "weight_pct": round(p_w, 2),
                    "current_score": None,
                    "target_score": None,
                    "gap": None,
                    "industry_benchmark": bench,
                    "current_maturity": None,
                    "target_maturity": None,
                    "current_situation": "",
                    "recommendation": "",
                    "action_items": [],
                    "benefits": [],
                })
                continue

            if explicit and explicit.get("current_score") is not None:
                c_score = round(min(MATURITY_SCORE_MAX, max(0.0, float(explicit["current_score"]))), 1)
            elif explicit and has_captured_value(explicit.get("current_maturity")):
                c_score = maturity_label_to_score(explicit.get("current_maturity"))
            elif dim_matches:
                c_score = round(min(MATURITY_SCORE_MAX, sum(x[0] for x in dim_matches) / len(dim_matches)), 1)
            elif mat_match and mat_match.get("score") is not None:
                c_score = round(min(MATURITY_SCORE_MAX, max(0.0, float(mat_match["score"]))), 1)
            else:
                base = maturity_label_to_score(dom_mat, default=2.5)
                c_score = round(min(MATURITY_SCORE_MAX, max(MATURITY_SCORE_MIN, base)), 1)

            if explicit and explicit.get("target_score") is not None:
                t_score = round(min(MATURITY_SCORE_MAX, max(0.0, float(explicit["target_score"]))), 1)
            elif dim_matches:
                t_score = round(min(MATURITY_SCORE_MAX, sum(x[1] for x in dim_matches) / len(dim_matches)), 1)
            else:
                t_score = round(min(MATURITY_SCORE_MAX, max(c_score + 0.8, 3.8)), 1)

            assessed_practice_count += 1
            dom_cur_pairs.append((c_score, p_w))
            dom_tgt_pairs.append((t_score, p_w))
            dom_bench_pairs.append((bench, p_w))
            all_assessed_pairs.append((c_score, p_w))
            all_target_pairs.append((t_score, p_w))
            all_bench_pairs.append((bench, p_w))

            dom_practices.append({
                "id": p_spec.id,
                "name": p_spec.name,
                "short_name": p_spec.short_name,
                "domain_number": dom.number,
                "domain_title": dom.display_name,
                "description": p_spec.description,
                "assessed": True,
                "weight_pct": round(p_w, 2),
                "current_score": c_score,
                "target_score": t_score,
                "gap": round(t_score - c_score, 1),
                "industry_benchmark": bench,
                "current_maturity": str(explicit.get("current_maturity") or score_to_maturity_level(c_score)) if explicit else score_to_maturity_level(c_score),
                "target_maturity": str(explicit.get("target_maturity") or score_to_maturity_level(t_score)) if explicit else score_to_maturity_level(t_score),
                "current_situation": str((explicit or {}).get("current_situation") or dom_dict.get("findings") or "").strip(),
                "recommendation": str((explicit or {}).get("recommendation") or dom_dict.get("recommendations") or "").strip(),
                "action_items": list((explicit or {}).get("action_items") or []),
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
        else (min(4.8, round(max((w_tgt or 3.8) + 0.6, 4.4), 2)) if w_cur is not None else None)
    )

    return {
        "domains": domains_out,
        "assessed_practice_count": assessed_practice_count,
        "total_practice_count": len(ITSM_PRACTICES),
        "overall_current": round(w_cur, 2) if w_cur is not None else None,
        "unweighted_current": unweighted_cur,
        "overall_target": round(w_tgt, 2) if w_tgt is not None else None,
        "overall_future": w_future,
        "overall_benchmark": round(w_bench, 2) if w_bench is not None else None,
        "overall_current_maturity": score_to_maturity_level(w_cur) if w_cur is not None else None,
        "weights": resolved_w,
        "weights_note": format_domain_weights_note(resolved_w),
    }


def compute_operational_efficiency_bridge(data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Single source of truth for the Operational Efficiency & Cost-Avoidance Waterfall Bridge.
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
    total_sav_m = round(baseline_m * (target_pct / 100.0), 2)
    l1 = round(total_sav_m * 0.35, 2)
    l2 = round(total_sav_m * 0.28, 2)
    l3 = round(total_sav_m * 0.22, 2)
    l4 = round(total_sav_m - l1 - l2 - l3, 2)
    levers = [
        ("Self-Service &\nRequest Auto", l1),
        ("FCR & KCS\nShift-Left", l2),
        ("Problem &\nRepeat Cut", l3),
        ("Change &\nAIOps Gains", l4),
    ]
    total_sav_m = round(sum(v for _, v in levers), 2)
    optimized_m = round(baseline_m - total_sav_m, 2)
    realized_pct = round((total_sav_m / baseline_m) * 100.0, 1) if baseline_m > 0 else 0.0
    top_two_pct = round(((l1 + l2) / total_sav_m) * 100.0) if total_sav_m > 0 else 63
    return {
        "baseline_m": baseline_m,
        "total_savings_m": total_sav_m,
        "optimized_m": optimized_m,
        "realized_pct": realized_pct,
        "target_pct": target_pct,
        "efficiency_range_label": label,
        "levers": levers,
        "top_two_pct": top_two_pct,
    }


# ==============================================================================
# MATPLOTLIB CHART RENDERERS
# ==============================================================================


def _add_chart_footer(fig: Any) -> None:
    fig.text(0.5, 0.012, TRADEMARK_NOTICE_SHORT, ha="center", va="bottom", fontsize=7.5, color=_SLATE, style="italic")


def render_domains_practices_map(profile: Dict[str, Any], out_path: str) -> str:
    fig, ax = plt.subplots(figsize=(11.5, 5.8), dpi=180)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    ax.axis("off")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)

    ax.text(50, 96, f"Vendor-Neutral IT Service Management Maturity Framework (4 Domains × {profile.get('total_practice_count', len(ITSM_PRACTICES))} Practices)",
            ha="center", va="center", fontsize=12.0, fontweight="bold", color=_NAVY)
    ax.text(50, 91.5, profile.get("weights_note", ""), ha="center", va="center", fontsize=8.3, color=_SLATE)

    col_w = 22.8
    gap = 1.6
    x0 = 2.0
    for d_idx, dom in enumerate(profile["domains"]):
        cx = x0 + d_idx * (col_w + gap)
        hdr = patches.FancyBboxPatch((cx, 78.0), col_w, 9.5, boxstyle="round,pad=0.5", facecolor=dom["color"], edgecolor="none")
        ax.add_patch(hdr)
        ax.text(cx + col_w / 2, 84.3, f"D{dom['number']}: {dom['short_name']}", ha="center", va="center", fontsize=8.8, fontweight="bold", color="white")
        ax.text(cx + col_w / 2, 80.2, f"Weight: {dom['weight_pct']:.0f}%", ha="center", va="center", fontsize=7.8, color="#E2E8F0")

        n_p = max(1, len(dom["practices"]))
        step = 66.0 / n_p
        box_h = max(7.2, step - 1.6)
        for p_idx, p in enumerate(dom["practices"]):
            py = 75.5 - (p_idx + 1) * step + 1.0
            bg = "#EFF6FF" if p["assessed"] else "#F8FAFC"
            ec = dom["color"] if p["assessed"] else _BORDER
            box = patches.FancyBboxPatch((cx, py), col_w, box_h, boxstyle="round,pad=0.35", facecolor=bg, edgecolor=ec, linewidth=0.95)
            ax.add_patch(box)
            ax.text(cx + 0.8, py + box_h * 0.68, f"{p['id']}  {p['short_name']}", ha="left", va="center", fontsize=7.6, fontweight="bold", color=_NAVY)
            score_txt = f"{p['current_score']:.1f}/5 ({p['current_maturity']})" if p["assessed"] and p["current_score"] is not None else "Not Assessed"
            ax.text(cx + 0.8, py + box_h * 0.27, f"{score_txt}  |  {p['weight_pct']:.1f}%", ha="left", va="center", fontsize=6.9, color=_SLATE)

    _add_chart_footer(fig)
    plt.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def render_maturity_heatmap(profile: Dict[str, Any], out_path: str) -> Optional[str]:
    """Item 12: Consulting Traffic-Light Practice Maturity Heatmap across all assessed practices."""
    assessed = [p for d in profile["domains"] for p in d["practices"] if p["assessed"] and p["current_score"] is not None]
    if not assessed:
        return None

    fig, ax = plt.subplots(figsize=(11.5, 5.4), dpi=180)
    fig.patch.set_facecolor("white")
    ax.axis("off")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)

    ax.text(50, 96, "Enterprise ITSM Practice Maturity Heatmap (Capability Traffic-Light View)",
            ha="center", va="center", fontsize=11.8, fontweight="bold", color=_NAVY)
    ax.text(50, 91.5, "Red: <2.3 (Critical Gap)   |   Amber: 2.3–2.9 (Developing/Defined)   |   Green: >=3.0 (Defined/Managed+)",
            ha="center", va="center", fontsize=8.3, color=_SLATE)

    col_w = 23.0
    gap = 1.5
    x0 = 1.8
    for d_idx, dom in enumerate(profile["domains"][:4]):
        cx = x0 + d_idx * (col_w + gap)
        hdr = patches.FancyBboxPatch((cx, 79), col_w, 8.2, boxstyle="round,pad=0.4", facecolor=dom["color"], edgecolor="none")
        ax.add_patch(hdr)
        ax.text(cx + col_w / 2, 83.1, f"D{dom['number']}: {dom['short_name']}", ha="center", va="center", fontsize=8.6, fontweight="bold", color="white")

        n_p = max(1, len(dom["practices"]))
        step = 67.5 / n_p
        box_h = max(7.6, step - 1.5)
        for p_idx, p in enumerate(dom["practices"]):
            py = 76.8 - (p_idx + 1) * step + 1.0
            sc = p.get("current_score")
            if not p["assessed"] or sc is None:
                bg, badge_col, badge_txt = "#F8FAFC", _SLATE, "N/A"
            elif sc >= 3.6:
                bg, badge_col, badge_txt = "#DCFCE7", "#15803D", f"{sc:.1f}"
            elif sc >= 3.0:
                bg, badge_col, badge_txt = "#ECFDF5", "#047857", f"{sc:.1f}"
            elif sc >= 2.3:
                bg, badge_col, badge_txt = "#FEF3C7", "#B45309", f"{sc:.1f}"
            else:
                bg, badge_col, badge_txt = "#FEE2E2", "#B91C1C", f"{sc:.1f}"
            card = patches.FancyBboxPatch((cx, py), col_w, box_h, boxstyle="round,pad=0.3", facecolor=bg, edgecolor=badge_col, linewidth=1.0)
            ax.add_patch(card)
            ax.text(cx + 0.8, py + box_h * 0.55, f"{p['id']} {p['short_name']}", ha="left", va="center", fontsize=7.5, fontweight="bold", color=_NAVY)
            pill = patches.FancyBboxPatch((cx + col_w - 5.2, py + box_h * 0.22), 4.4, box_h * 0.56, boxstyle="round,pad=0.2", facecolor=badge_col, edgecolor="none")
            ax.add_patch(pill)
            ax.text(cx + col_w - 3.0, py + box_h * 0.50, badge_txt, ha="center", va="center", fontsize=7.6, fontweight="bold", color="white")

    _add_chart_footer(fig)
    plt.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def render_maturity_journey(profile: Dict[str, Any], out_path: str) -> Optional[str]:
    """Item 14: 3-Horizon Maturity Journey View (Current -> Target 12m -> Future Optimized 24m) per domain."""
    assessed_doms = [d for d in profile["domains"] if d["assessed"] and d["current_score"] is not None]
    if not assessed_doms:
        return None

    fig, ax = plt.subplots(figsize=(10.5, 4.6), dpi=180)
    fig.patch.set_facecolor("white")

    labels = [d["short_name"] for d in assessed_doms] + ["Overall\nComposite"]
    cur_v = [d["current_score"] for d in assessed_doms] + [profile["overall_current"] or 2.5]
    tgt_v = [d["target_score"] or 3.8 for d in assessed_doms] + [profile["overall_target"] or 3.8]
    fut_v = [d["future_score"] or 4.5 for d in assessed_doms] + [profile["overall_future"] or 4.5]

    x = np.arange(len(labels))
    w = 0.25
    b1 = ax.bar(x - w, cur_v, width=w, color=_BLUE, label="Current Baseline")
    b2 = ax.bar(x, tgt_v, width=w, color=_TEAL, label="Target State (12m)")
    b3 = ax.bar(x + w, fut_v, width=w, color=_PURPLE, label="Future Optimized (24m)")

    for bars, col in ((b1, _NAVY), (b2, _TEAL), (b3, _PURPLE)):
        for bar in bars:
            h_v = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2.0, h_v + 0.08, f"{h_v:.1f}", ha="center", va="bottom", fontsize=7.8, fontweight="bold", color=col)

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.8, fontweight="bold")
    ax.set_ylim(0, 5.4)
    ax.set_ylabel("Capability Maturity Score (1.0 - 5.0)", fontsize=9)
    ax.set_title("Service Management Maturity Journey: Current Baseline → Target (12m) → Future Optimized (24m)", fontsize=10.5, fontweight="bold", color=_NAVY)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper right", fontsize=8.2, frameon=True)
    _add_chart_footer(fig)
    fig.tight_layout(rect=[0.0, 0.04, 1.0, 0.96])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def render_confidence_summary_chart(confidence_info: Dict[str, Any], out_path: str) -> Optional[str]:
    """Item 15: Assessment Confidence Summary Chart by Service Management Area."""
    areas = confidence_info.get("by_area") if isinstance(confidence_info, dict) else None
    if not areas:
        return None

    fig, ax = plt.subplots(figsize=(9.5, 4.4), dpi=180)
    fig.patch.set_facecolor("white")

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
        ax.text(pct + 1.5, i, f"{pct:.0f}% ({clbl}) — {a.get('evidence_quality', '')}", va="center", fontsize=8.0, fontweight="bold", color=_NAVY)

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8.6, fontweight="bold")
    ax.invert_yaxis()
    ax.set_xlim(0, 145)
    ax.set_xlabel("Evidence Confidence (%)", fontsize=8.8)
    ax.set_title(
        f"Assessment Confidence Summary — Overall Confidence: {confidence_info['overall_confidence_pct']:.0f}% ({confidence_info['overall_confidence_label']})",
        fontsize=10.5, fontweight="bold", color=_NAVY,
    )
    ax.axvline(80, color=_GREEN, linestyle="--", alpha=0.5, linewidth=1)
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    _add_chart_footer(fig)
    fig.tight_layout(rect=[0.0, 0.04, 1.0, 0.96])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def _draw_gauge(ax: Any, score: float, benchmark: Optional[float], title: str, accent: str) -> None:
    ax.set_xlim(-1.25, 1.25)
    ax.set_ylim(-0.25, 1.25)
    ax.axis("off")
    ax.set_aspect("equal")

    # Background arc segments (Initial -> Optimizing)
    seg_colors = [_RED, _ORANGE, _AMBER, _SKY, _GREEN]
    for i, col in enumerate(seg_colors):
        t1 = 180 - i * 36
        t2 = 180 - (i + 1) * 36
        wedge = patches.Wedge((0, 0), 1.0, t2, t1, width=0.22, facecolor=col, alpha=0.22, edgecolor="white", linewidth=1.2)
        ax.add_patch(wedge)

    # Filled active arc
    frac = max(0.0, min(1.0, score / 5.0))
    fill_end = 180 - frac * 180
    active = patches.Wedge((0, 0), 1.0, fill_end, 180, width=0.22, facecolor=accent, edgecolor="none")
    ax.add_patch(active)

    # Needle
    ang = math.radians(fill_end)
    ax.plot([0, 0.72 * math.cos(ang)], [0, 0.72 * math.sin(ang)], color=_NAVY, linewidth=2.6)
    ax.add_patch(patches.Circle((0, 0), 0.06, facecolor=_NAVY))

    if benchmark is not None:
        b_ang = math.radians(180 - max(0.0, min(1.0, benchmark / 5.0)) * 180)
        ax.plot([0.78 * math.cos(b_ang), 1.05 * math.cos(b_ang)], [0.78 * math.sin(b_ang), 1.05 * math.sin(b_ang)], color=_AMBER, linewidth=2.4)

    ax.text(0, 0.28, f"{score:.2f}", ha="center", va="center", fontsize=20, fontweight="bold", color=_NAVY)
    ax.text(0, 0.06, f"/ 5.0  ({score_to_maturity_level(score)})", ha="center", va="center", fontsize=8.5, fontweight="bold", color=accent)
    ax.text(0, 1.15, title, ha="center", va="center", fontsize=10, fontweight="bold", color=_NAVY)


def render_executive_maturity_overview(profile: Dict[str, Any], out_path: str) -> Optional[str]:
    cur = profile.get("overall_current")
    if cur is None:
        return None
    tgt = profile.get("overall_target") or min(4.8, round(cur + 1.0, 1))
    bench = profile.get("overall_benchmark")

    fig = plt.figure(figsize=(11.5, 4.8), dpi=180)
    fig.patch.set_facecolor("white")
    gs = fig.add_gridspec(1, 3, width_ratios=[1.0, 1.0, 1.65], wspace=0.22)

    _draw_gauge(fig.add_subplot(gs[0]), cur, bench, "Current Weighted Maturity", _BLUE)
    _draw_gauge(fig.add_subplot(gs[1]), tgt, bench, "Target State Maturity", _TEAL)

    ax = fig.add_subplot(gs[2])
    assessed_doms = [d for d in profile["domains"] if d["assessed"] and d["current_score"] is not None]
    labels = [f"{d['short_name']}\n({d['weight_pct']:.0f}%)" for d in assessed_doms]
    y = np.arange(len(assessed_doms))
    c_vals = [d["current_score"] for d in assessed_doms]
    t_vals = [d["target_score"] or 4.0 for d in assessed_doms]
    b_vals = [d["benchmark_score"] or 2.7 for d in assessed_doms]

    ax.barh(y + 0.18, c_vals, height=0.32, color=_BLUE, label="Current")
    ax.barh(y - 0.18, t_vals, height=0.32, color=_TEAL, alpha=0.85, label="Target")
    ax.scatter(b_vals, y + 0.18, color=_AMBER, zorder=5, s=42, marker="D", label="Industry Benchmark")
    for idx, (cv, tv) in enumerate(zip(c_vals, t_vals)):
        ax.text(cv + 0.08, idx + 0.18, f"{cv:.1f}", va="center", fontsize=8, fontweight="bold", color=_NAVY)
        ax.text(tv + 0.08, idx - 0.18, f"{tv:.1f}", va="center", fontsize=8, color=_TEAL)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8.5, fontweight="bold")
    ax.invert_yaxis()
    ax.set_xlim(0, 5.4)
    ax.set_xlabel("Maturity Score (1.0 - 5.0)", fontsize=8.5)
    ax.set_title("4-Domain Maturity Breakdown vs. Benchmark", fontsize=10, fontweight="bold", color=_NAVY)
    ax.grid(axis="x", linestyle="--", alpha=0.4)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="lower right", fontsize=7.5, frameon=True)

    _add_chart_footer(fig)
    fig.subplots_adjust(left=0.05, right=0.96, top=0.93, bottom=0.08, wspace=0.22)
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def render_weighting_model_chart(profile: Dict[str, Any], out_path: str) -> str:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 4.8), dpi=180, gridspec_kw={"width_ratios": [1.0, 1.4]})
    fig.patch.set_facecolor("white")

    doms = profile["domains"]
    sizes = [d["weight_pct"] for d in doms]
    colors = [d["color"] for d in doms]
    labels = [f"{d['short_name']}\n({d['weight_pct']:.0f}%)" for d in doms]
    ax1.pie(sizes, labels=labels, colors=colors, startangle=90, wedgeprops={"width": 0.42, "edgecolor": "white"}, textprops={"fontsize": 8.5})
    ax1.set_title("4-Domain Weight Distribution (100%)", fontsize=10, fontweight="bold", color=_NAVY)

    all_p = [p for d in doms for p in d["practices"]]
    top_p = sorted(all_p, key=lambda x: x["weight_pct"], reverse=True)[:10]
    y = np.arange(len(top_p))
    ax2.barh(y, [p["weight_pct"] for p in top_p], color=_SKY, height=0.6)
    for i, p in enumerate(top_p):
        ax2.text(p["weight_pct"] + 0.15, i, f"{p['weight_pct']:.1f}%", va="center", fontsize=8, fontweight="bold", color=_NAVY)
    ax2.set_yticks(y)
    ax2.set_yticklabels([f"{p['id']} {p['short_name']}" for p in top_p], fontsize=8.2)
    ax2.invert_yaxis()
    ax2.set_xlim(0, max(p["weight_pct"] for p in top_p) + 2.0)
    ax2.set_xlabel("Practice Weight (%)", fontsize=8.5)
    ax2.set_title("Top 10 Highest-Weighted ITSM Practices", fontsize=10, fontweight="bold", color=_NAVY)
    ax2.grid(axis="x", linestyle="--", alpha=0.4)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.suptitle(profile.get("weights_note", "Scoring Methodology & Practice Weighting Model"), fontsize=10.5, fontweight="bold", color=_NAVY, y=0.98)
    _add_chart_footer(fig)
    plt.tight_layout(rect=[0, 0.04, 1, 0.94])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def render_full_maturity_dashboard(profile: Dict[str, Any], out_path: str) -> Optional[str]:
    assessed_doms = [d for d in profile["domains"] if d["assessed"]]
    if not assessed_doms:
        return None

    fig, axes = plt.subplots(2, 2, figsize=(12.0, 7.2), dpi=180)
    fig.patch.set_facecolor("white")
    axes_flat = axes.flatten()

    for idx, dom in enumerate(profile["domains"][:4]):
        ax = axes_flat[idx]
        pracs = [p for p in dom["practices"] if p["assessed"] and p["current_score"] is not None]
        if not pracs:
            ax.axis("off")
            ax.text(0.5, 0.5, f"D{dom['number']}: {dom['short_name']}\n(Not Assessed)", ha="center", va="center", fontsize=9.5, color=_SLATE)
            continue
        y = np.arange(len(pracs))
        c_v = [p["current_score"] for p in pracs]
        t_v = [p["target_score"] or 4.0 for p in pracs]
        b_v = [p["industry_benchmark"] for p in pracs]
        ax.barh(y + 0.17, c_v, height=0.30, color=dom["color"], label="Current")
        ax.barh(y - 0.17, t_v, height=0.30, color="#94A3B8", alpha=0.75, label="Target")
        ax.scatter(b_v, y + 0.17, color=_AMBER, s=28, marker="D", zorder=5, label="Benchmark")
        for j, (cv, tv) in enumerate(zip(c_v, t_v)):
            ax.text(cv + 0.07, j + 0.17, f"{cv:.1f}", va="center", fontsize=7.5, fontweight="bold", color=_NAVY)
        ax.set_yticks(y)
        ax.set_yticklabels([f"{p['id']} {p['short_name']}" for p in pracs], fontsize=8)
        ax.invert_yaxis()
        ax.set_xlim(0, 5.4)
        ax.set_title(f"D{dom['number']}: {dom['title']} ({dom['current_score']:.1f}/5)", fontsize=9.2, fontweight="bold", color=dom["color"])
        ax.grid(axis="x", linestyle="--", alpha=0.35)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        if idx == 0:
            ax.legend(loc="lower right", fontsize=7.2)

    ov = profile.get("overall_current")
    fig.suptitle(
        f"Full Service Management Maturity Dashboard (4 Domains × {profile.get('total_practice_count', len(ITSM_PRACTICES))} Practices) — Composite: {ov:.2f}/5.0 ({profile.get('overall_current_maturity')})"
        if ov is not None else "Full Service Management Maturity Dashboard",
        fontsize=11.5, fontweight="bold", color=_NAVY, y=0.98,
    )
    _add_chart_footer(fig)
    plt.tight_layout(rect=[0, 0.03, 1, 0.95])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def render_domain_practice_card(dom: Dict[str, Any], out_path: str) -> Optional[str]:
    pracs = [p for p in dom["practices"] if p["assessed"] and p["current_score"] is not None]
    if not pracs:
        return None
    fig, ax = plt.subplots(figsize=(9.2, 3.6), dpi=180)
    fig.patch.set_facecolor("white")
    y = np.arange(len(pracs))
    c_v = [p["current_score"] for p in pracs]
    t_v = [p["target_score"] or 4.0 for p in pracs]
    b_v = [p["industry_benchmark"] for p in pracs]

    ax.barh(y + 0.18, c_v, height=0.32, color=dom["color"], label="Current Score")
    ax.barh(y - 0.18, t_v, height=0.32, color=_TEAL, alpha=0.75, label="Target Score")
    ax.scatter(b_v, y + 0.18, color=_AMBER, s=40, marker="D", zorder=5, label="Industry Benchmark")
    for j, (cv, tv) in enumerate(zip(c_v, t_v)):
        ax.text(cv + 0.08, j + 0.18, f"{cv:.1f}", va="center", fontsize=8, fontweight="bold", color=_NAVY)
        ax.text(tv + 0.08, j - 0.18, f"{tv:.1f}", va="center", fontsize=8, color=_TEAL)

    ax.set_yticks(y)
    ax.set_yticklabels([f"{p['id']} {p['name']} ({p['weight_pct']:.1f}%)" for p in pracs], fontsize=8.3)
    ax.invert_yaxis()
    ax.set_xlim(0, 5.4)
    ax.set_xlabel("Maturity Score (1.0 - 5.0)", fontsize=8.5)
    ax.set_title(f"Domain {dom['number']}: {dom['title']} — Weighted Avg {dom['current_score']:.2f}/5.0", fontsize=10, fontweight="bold", color=dom["color"])
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="lower right", fontsize=7.5)
    _add_chart_footer(fig)
    fig.tight_layout(rect=[0.0, 0.04, 1.0, 0.96])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def render_efficiency_waterfall(bridge: Dict[str, Any], out_path: str) -> str:
    fig, ax = plt.subplots(figsize=(10.5, 4.6), dpi=180)
    fig.patch.set_facecolor("white")

    labels = ["Baseline\nIT Ops Spend"] + [lbl for lbl, _ in bridge["levers"]] + ["Target\nRun-Rate"]
    base = bridge["baseline_m"]
    opt = bridge["optimized_m"]
    levers = [v for _, v in bridge["levers"]]

    x = np.arange(len(labels))
    bottoms = [0.0]
    heights = [base]
    colors = [_NAVY]

    running = base
    for lv in levers:
        running -= lv
        bottoms.append(running)
        heights.append(lv)
        colors.append(_TEAL)
    bottoms.append(0.0)
    heights.append(opt)
    colors.append(_BLUE)

    ax.bar(x, heights, bottom=bottoms, color=colors, width=0.56, edgecolor="white", linewidth=1.2)
    ax.text(0, base + base * 0.02, f"${base:.2f}M", ha="center", va="bottom", fontsize=9, fontweight="bold", color=_NAVY)
    running = base
    for i, lv in enumerate(levers, start=1):
        ax.text(i, running + base * 0.02, f"-${lv:.2f}M", ha="center", va="bottom", fontsize=8.5, fontweight="bold", color=_TEAL)
        running -= lv
    ax.text(len(labels) - 1, opt + base * 0.02, f"${opt:.2f}M\n(-{bridge['realized_pct']:.1f}%)", ha="center", va="bottom", fontsize=9, fontweight="bold", color=_BLUE)

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.5, fontweight="bold")
    ax.set_ylim(0, base * 1.22)
    ax.set_ylabel("Annualized IT Service Ops Spend ($M)", fontsize=9)
    ax.set_title(
        f"Annualized Operational Efficiency Bridge (Expected -${bridge['total_savings_m']:.2f}M/yr | Range: {bridge['efficiency_range_label']})",
        fontsize=10.2, fontweight="bold", color=_NAVY,
    )
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    _add_chart_footer(fig)
    fig.tight_layout(rect=[0.0, 0.04, 1.0, 0.96])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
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

    fig = plt.figure(figsize=(8.8, 5.2), dpi=180)
    fig.patch.set_facecolor("white")
    ax = fig.add_subplot(111, polar=True)
    ax.plot(angles, t_plot, color=_TEAL, linewidth=2.2, linestyle="--", label="Target (0-4)")
    ax.fill(angles, t_plot, color=_TEAL, alpha=0.12)
    ax.plot(angles, c_plot, color=_BLUE, linewidth=2.6, label="Current (0-4)")
    ax.fill(angles, c_plot, color=_BLUE, alpha=0.22)
    ax.set_xticks(angles[:-1])
    ax.set_xticklabels([d.replace(" & ", "\n& ") for d in ITSM_DIMENSIONS], fontsize=8.5, fontweight="bold")
    ax.set_ylim(0, 4.0)
    ax.set_yticks([1, 2, 3, 4])
    ax.set_title("5-Dimension Orthogonal Maturity Radar (0-4 Scale)", fontsize=11, fontweight="bold", color=_NAVY, pad=18)
    ax.legend(loc="upper right", bbox_to_anchor=(1.22, 1.12), fontsize=8.5)
    _add_chart_footer(fig)
    fig.tight_layout(rect=[0.0, 0.04, 1.0, 0.95])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def render_roi_effort_matrix(data: Dict[str, Any], out_path: str) -> Optional[str]:
    recs = [r for r in (data.get("actionable_recommendations") or []) if isinstance(r, dict) and has_captured_value(r)][:8]
    if not recs:
        return None
    fig, ax = plt.subplots(figsize=(9.5, 4.8), dpi=180)
    fig.patch.set_facecolor("white")

    ax.axvspan(0, 5, ymin=0.5, ymax=1.0, color="#DCFCE7", alpha=0.45)
    ax.axvspan(5, 10, ymin=0.5, ymax=1.0, color="#DBEAFE", alpha=0.45)
    ax.axvspan(0, 5, ymin=0.0, ymax=0.5, color="#FEF3C7", alpha=0.35)
    ax.axvspan(5, 10, ymin=0.0, ymax=0.5, color="#FEE2E2", alpha=0.35)
    ax.axhline(5, color=_SLATE, linestyle="--", linewidth=1)
    ax.axvline(5, color=_SLATE, linestyle="--", linewidth=1)

    ax.text(2.5, 9.4, "QUICK WINS\n(High Impact / Low Effort)", ha="center", va="top", fontsize=8.5, fontweight="bold", color="#166534")
    ax.text(7.5, 9.4, "STRATEGIC BETS\n(High Impact / Higher Effort)", ha="center", va="top", fontsize=8.5, fontweight="bold", color="#1E40AF")
    ax.text(2.5, 0.6, "TACTICAL IMPROVEMENTS", ha="center", va="bottom", fontsize=8, fontweight="bold", color="#92400E")
    ax.text(7.5, 0.6, "DEFER / RE-SCOPE", ha="center", va="bottom", fontsize=8, fontweight="bold", color="#991B1B")

    eff_map = {"low": 2.4, "medium": 5.4, "high": 7.8}
    pri_map = {"p1": 8.0, "p2": 6.2, "p3": 3.8}
    for idx, r in enumerate(recs):
        e_str = str(r.get("effort") or "Medium").strip().lower()
        p_str = str(r.get("priority") or "P2").strip().lower()
        x_val = eff_map.get(e_str, 5.0) + ((idx % 3) - 1) * 0.65
        y_val = pri_map.get(p_str, 6.0) + (((idx + 1) % 3) - 1) * 0.55
        rid = str(r.get("id") or r.get("recommendation_id") or f"R{idx+1}")
        col = _RED if p_str == "p1" else (_BLUE if p_str == "p2" else _SLATE)
        ax.scatter(x_val, y_val, s=160, color=col, edgecolor="white", linewidth=1.5, zorder=5)
        ax.text(x_val + 0.22, y_val + 0.18, f"{rid}: {str(r.get('title') or '')[:32]}", fontsize=7.6, fontweight="bold", color=_NAVY)

    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)
    ax.set_xlabel("Implementation Effort & Complexity (Low -> High)", fontsize=9)
    ax.set_ylabel("Operational & Financial Impact (Low -> High)", fontsize=9)
    ax.set_title("ITSM Modernization Prioritization Matrix (Impact vs. Effort)", fontsize=10.5, fontweight="bold", color=_NAVY)
    _add_chart_footer(fig)
    fig.tight_layout(rect=[0.0, 0.04, 1.0, 0.96])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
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
            "• Embed CSI backlog into quarterly IT OKRs",
        ]),
    ]
    for title, col, x_pos, bullets in stages:
        card = patches.FancyBboxPatch((x_pos, 24), 28, 56, boxstyle="round,pad=1.0", facecolor=_LIGHT, edgecolor=col, linewidth=2.0)
        ax.add_patch(card)
        hdr = patches.FancyBboxPatch((x_pos, 67), 28, 13, boxstyle="round,pad=0.6", facecolor=col, edgecolor="none")
        ax.add_patch(hdr)
        ax.text(x_pos + 14, 73.5, title, ha="center", va="center", fontsize=8.8, fontweight="bold", color="white")
        for b_i, b_txt in enumerate(bullets):
            ax.text(x_pos + 1.2, 57 - b_i * 12, b_txt, ha="left", va="center", fontsize=8.0, color=_NAVY)

    ax.text(50, 12, "OCM Adoption Curve:  Awareness  →  Acceptance  →  Standard Adoption  →  Embedded Advocacy",
            ha="center", va="center", fontsize=9.0, fontweight="bold", color=_SLATE)
    _add_chart_footer(fig)
    plt.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def render_maturity_heatmap(profile: Dict[str, Any], out_path: str) -> Optional[str]:
    """Item 12: Consulting Traffic-Light Practice Maturity Heatmap across all assessed practices."""
    assessed = [p for d in profile["domains"] for p in d["practices"] if p["assessed"] and p["current_score"] is not None]
    if not assessed:
        return None

    fig, ax = plt.subplots(figsize=(11.5, 5.4), dpi=180)
    fig.patch.set_facecolor("white")
    ax.axis("off")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)

    ax.text(50, 96, "Enterprise ITSM Practice Maturity Heatmap (Capability Traffic-Light View)",
            ha="center", va="center", fontsize=11.8, fontweight="bold", color=_NAVY)
    ax.text(50, 91.5, "Red: <2.3 (Critical Gap)   |   Amber: 2.3–2.9 (Developing/Defined)   |   Green: >=3.0 (Defined/Managed+)",
            ha="center", va="center", fontsize=8.3, color=_SLATE)

    col_w = 23.0
    gap = 1.5
    x0 = 1.8
    for d_idx, dom in enumerate(profile["domains"][:4]):
        cx = x0 + d_idx * (col_w + gap)
        hdr = patches.FancyBboxPatch((cx, 79), col_w, 8.2, boxstyle="round,pad=0.4", facecolor=dom["color"], edgecolor="none")
        ax.add_patch(hdr)
        ax.text(cx + col_w / 2, 83.1, f"D{dom['number']}: {dom['short_name']}", ha="center", va="center", fontsize=8.6, fontweight="bold", color="white")

        n_p = max(1, len(dom["practices"]))
        step = 67.5 / n_p
        box_h = max(7.6, step - 1.5)
        for p_idx, p in enumerate(dom["practices"]):
            py = 76.8 - (p_idx + 1) * step + 1.0
            sc = p.get("current_score")
            if not p["assessed"] or sc is None:
                bg, badge_col, badge_txt = "#F8FAFC", _SLATE, "N/A"
            elif sc >= 3.6:
                bg, badge_col, badge_txt = "#DCFCE7", "#15803D", f"{sc:.1f}"
            elif sc >= 3.0:
                bg, badge_col, badge_txt = "#ECFDF5", "#047857", f"{sc:.1f}"
            elif sc >= 2.3:
                bg, badge_col, badge_txt = "#FEF3C7", "#B45309", f"{sc:.1f}"
            else:
                bg, badge_col, badge_txt = "#FEE2E2", "#B91C1C", f"{sc:.1f}"
            card = patches.FancyBboxPatch((cx, py), col_w, box_h, boxstyle="round,pad=0.3", facecolor=bg, edgecolor=badge_col, linewidth=1.0)
            ax.add_patch(card)
            ax.text(cx + 0.8, py + box_h * 0.55, f"{p['id']} {p['short_name']}", ha="left", va="center", fontsize=7.5, fontweight="bold", color=_NAVY)
            pill = patches.FancyBboxPatch((cx + col_w - 5.2, py + box_h * 0.22), 4.4, box_h * 0.56, boxstyle="round,pad=0.2", facecolor=badge_col, edgecolor="none")
            ax.add_patch(pill)
            ax.text(cx + col_w - 3.0, py + box_h * 0.50, badge_txt, ha="center", va="center", fontsize=7.6, fontweight="bold", color="white")

    _add_chart_footer(fig)
    plt.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def render_maturity_journey(profile: Dict[str, Any], out_path: str) -> Optional[str]:
    """Item 14: 3-Horizon Maturity Journey View (Current -> Target 12m -> Future Optimized 24m) per domain."""
    assessed_doms = [d for d in profile["domains"] if d["assessed"] and d["current_score"] is not None]
    if not assessed_doms:
        return None

    fig, ax = plt.subplots(figsize=(10.5, 4.6), dpi=180)
    fig.patch.set_facecolor("white")

    labels = [d["short_name"] for d in assessed_doms] + ["Overall\nComposite"]
    cur_v = [d["current_score"] for d in assessed_doms] + [profile["overall_current"] or 2.5]
    tgt_v = [d["target_score"] or 3.8 for d in assessed_doms] + [profile["overall_target"] or 3.8]
    fut_v = [d["future_score"] or 4.5 for d in assessed_doms] + [profile["overall_future"] or 4.5]

    x = np.arange(len(labels))
    w = 0.25
    b1 = ax.bar(x - w, cur_v, width=w, color=_BLUE, label="Current Baseline")
    b2 = ax.bar(x, tgt_v, width=w, color=_TEAL, label="Target State (12m)")
    b3 = ax.bar(x + w, fut_v, width=w, color=_PURPLE, label="Future Optimized (24m)")

    for bars, col in ((b1, _NAVY), (b2, _TEAL), (b3, _PURPLE)):
        for bar in bars:
            h_v = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2.0, h_v + 0.08, f"{h_v:.1f}", ha="center", va="bottom", fontsize=7.8, fontweight="bold", color=col)

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.8, fontweight="bold")
    ax.set_ylim(0, 5.4)
    ax.set_ylabel("Capability Maturity Score (1.0 - 5.0)", fontsize=9)
    ax.set_title("Service Management Maturity Journey: Current Baseline → Target (12m) → Future Optimized (24m)", fontsize=10.5, fontweight="bold", color=_NAVY)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper right", fontsize=8.2, frameon=True)
    _add_chart_footer(fig)
    fig.tight_layout(rect=[0.0, 0.04, 1.0, 0.96])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def render_confidence_summary_chart(confidence_info: Dict[str, Any], out_path: str) -> Optional[str]:
    """Item 15: Assessment Confidence Summary Chart by Service Management Area."""
    areas = confidence_info.get("by_area") if isinstance(confidence_info, dict) else None
    if not areas:
        return None

    fig, ax = plt.subplots(figsize=(9.5, 4.4), dpi=180)
    fig.patch.set_facecolor("white")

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
        ax.text(pct + 1.5, i, f"{pct:.0f}% ({clbl}) — {a.get('evidence_quality', '')}", va="center", fontsize=8.0, fontweight="bold", color=_NAVY)

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8.6, fontweight="bold")
    ax.invert_yaxis()
    ax.set_xlim(0, 145)
    ax.set_xlabel("Evidence Confidence (%)", fontsize=8.8)
    ax.set_title(
        f"Assessment Confidence Summary — Overall Confidence: {confidence_info['overall_confidence_pct']:.0f}% ({confidence_info['overall_confidence_label']})",
        fontsize=10.5, fontweight="bold", color=_NAVY,
    )
    ax.axvline(80, color=_GREEN, linestyle="--", alpha=0.5, linewidth=1)
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    _add_chart_footer(fig)
    fig.tight_layout(rect=[0.0, 0.04, 1.0, 0.96])
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


def generate_itsm_maturity_chart_bundle(data: Dict[str, Any], out_dir: Optional[str] = None) -> Dict[str, Any]:
    """Generates and caches all applicable high-res charts for the captured ITSM maturity payload."""
    import tempfile

    payload_hash = hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
    if not out_dir:
        out_dir = os.path.join(tempfile.gettempdir(), f"itsm_maturity_charts_{payload_hash}")
    os.makedirs(out_dir, exist_ok=True)
    cache_key = hashlib.sha256((os.path.abspath(out_dir) + "|" + payload_hash).encode("utf-8")).hexdigest()
    cached = _CHART_CACHE.get(cache_key)
    if cached:
        all_exist = all(
            (os.path.isfile(v) if isinstance(v, str) else True)
            for k, v in cached.items()
            if k not in ("profile", "efficiency_bridge", "domain_charts")
        )
        if all_exist:
            _CHART_CACHE.move_to_end(cache_key)
            return cached

    from process_toolkit.itsm_maturity.validation import compute_assessment_confidence

    profile = resolve_itsm_maturity_profile(data)
    bridge = compute_operational_efficiency_bridge(data)
    conf_info = compute_assessment_confidence(data)
    has_assessed = profile["assessed_practice_count"] > 0

    domains_map = _safe_render("domains_map", render_domains_practices_map, profile, os.path.join(out_dir, "itsm_mat_domains_map.png"))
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
    confidence_summary = (
        _safe_render("confidence_summary", render_confidence_summary_chart, conf_info, os.path.join(out_dir, "itsm_mat_confidence.png"))
        if conf_info.get("has_data")
        else None
    )
    efficiency_waterfall = (
        _safe_render("efficiency_waterfall", render_efficiency_waterfall, bridge, os.path.join(out_dir, "itsm_mat_efficiency_waterfall.png"))
        if bridge
        else None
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
        "confidence_summary": confidence_summary,
        "efficiency_waterfall": efficiency_waterfall,
        "dimension_radar": dim_radar,
        "roi_matrix": roi_matrix,
        "adoption_playbook": adoption_playbook,
        "domain_charts": domain_charts,
    }
    _CHART_CACHE[cache_key] = bundle
    while len(_CHART_CACHE) > _CHART_CACHE_MAX:
        _CHART_CACHE.popitem(last=False)
    return bundle
