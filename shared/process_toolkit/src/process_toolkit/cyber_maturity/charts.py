"""High-resolution Matplotlib executive dashboard & chart generators for
Cybersecurity Maturity Assessments (C2M2 v2.1 & NIST CSF 2.0).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import tempfile
import textwrap
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.patches as patches
import matplotlib.pyplot as plt
import numpy as np

from .areas import find_domain, find_item
from .practice_evaluation import evaluate_practices
from .spec import (
    CONFIDENCE_SCORE_FACTORS,
    CONFIDENCE_UNCERTAINTY_BANDS,
    CYBER_DIMENSION_KEYS,
    CYBER_DIMENSIONS,
    CyberFrameworkSpec,
)
from .validation import (
    compute_assessment_confidence,
    compute_benefit_position,
    extract_dimension_scores_0_to_20,
    extract_maturity_history,
    has_captured_dimension_assessments,
    has_captured_recommendations,
    has_captured_value,
    normalize_captured_domains,
)
from .weights import compute_weighted_average, format_domain_weights_note, resolve_industry_profile

logger = logging.getLogger("ProcessArchitect.CyberMaturityCharts")

_NAVY = "#0F172A"
_SLATE = "#475569"
_LIGHT = "#F8FAFC"
_BORDER = "#CBD5E1"
_GREEN = "#16A34A"
_AMBER = "#D97706"
_RED = "#DC2626"

_CHART_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_CHART_CACHE_MAX = 8


def clear_cyber_chart_cache() -> None:
    _CHART_CACHE.clear()


def _safe_render(name: str, fn: Callable[..., Optional[str]], *args: Any, **kwargs: Any) -> Optional[str]:
    open_before = set(plt.get_fignums())
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        logger.warning("Cyber maturity chart render failed for '%s': %s", name, e)
        for num in set(plt.get_fignums()) - open_before:
            plt.close(num)
        return None


def _number(value: Any) -> Optional[float]:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return round(float(value), 2) if ok else None


def resolve_profile(spec: CyberFrameworkSpec, data: Dict[str, Any]) -> Dict[str, Any]:
    """Resolves the complete Domain/Function x Practice/Category maturity profile from captured data.
    Unassessed items stay `assessed=False` with `None` scores (never fabricated)."""
    exec_sum = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
    ind_prof = resolve_industry_profile(spec, data)
    resolved_w = ind_prof["weights"]
    pw_map = resolved_w["practice_weights"]

    conf_info = compute_assessment_confidence(spec, data)
    conf_by_area: Dict[str, Dict[str, Any]] = {}
    for ca in (conf_info.get("by_area") or []):
        if isinstance(ca, dict) and ca.get("area"):
            item = find_item(spec, ca["area"])
            area_id = find_domain(spec, ca["area"]) or (item.id if item else None)
            if area_id:
                conf_by_area.setdefault(area_id, ca)

    explicit: Dict[str, Dict[str, Any]] = {}
    for p in (data.get(spec.items_key) or []):
        if not isinstance(p, dict):
            continue
        item = find_item(spec, p.get("id")) or find_item(
            spec, p.get(spec.item_name_field) or p.get("practice") or p.get("category") or p.get("name")
        )
        if item:
            explicit[item.id] = p
    excluded = set((data.get("assessment_metadata") or {}).get("excluded_items") or []) - set(explicit)

    # Diagnostic rows describe either one item or a whole domain; the latter only stand in for a missing rating.
    dims_by_item: Dict[str, List[Tuple[float, float, bool]]] = {}
    dims_by_domain: Dict[str, List[float]] = {}
    for rec in (data.get("dimension_assessments") or []):
        if not isinstance(rec, dict):
            continue
        parsed = extract_dimension_scores_0_to_20(rec, spec.item_name_field)
        c_sc = spec.derive_score_from_dimensions(parsed["current"])
        if c_sc is None:
            continue
        t_sc = spec.derive_score_from_dimensions(parsed["target"])
        item = find_item(spec, rec.get(spec.item_name_field) or rec.get("practice") or rec.get("category") or rec.get("id"))
        if item:
            dims_by_item.setdefault(item.id, []).append(
                (c_sc, t_sc if t_sc is not None else min(spec.score_max, round(c_sc + 0.7, 2)), t_sc is not None)
            )
        else:
            d_key = find_domain(spec, rec.get("domain_key") or rec.get("domain") or rec.get("function") or rec.get(spec.item_name_field))
            if d_key:
                dims_by_domain.setdefault(d_key, []).append(c_sc)

    captured_domains = normalize_captured_domains(spec, data)
    domain_mat_scores: Dict[str, float] = {}
    for dk, dv in captured_domains.items():
        m_lbl = dv.get("maturity")
        if has_captured_value(m_lbl):
            domain_mat_scores[dk] = spec.label_to_score_fn(str(m_lbl), (spec.score_min + spec.score_max) / 2.0)

    for dk, scores in dims_by_domain.items():
        domain_mat_scores.setdefault(dk, round(sum(scores) / len(scores), 2))

    practice_results = evaluate_practices(spec, data)
    domains_out: List[Dict[str, Any]] = []
    all_assessed_weighted_cur: List[Tuple[float, float]] = []
    all_assessed_weighted_tgt: List[Tuple[float, float]] = []
    all_assessed_weighted_bmk: List[Tuple[float, float]] = []
    all_assessed_unweighted_cur: List[float] = []
    all_conf_weighted_cur: List[Tuple[float, float]] = []
    all_uncertainties: List[float] = []

    for d in spec.domains:
        d_practices_out: List[Dict[str, Any]] = []
        d_cur_pairs: List[Tuple[float, float]] = []
        d_tgt_pairs: List[Tuple[float, float]] = []
        d_bmk_pairs: List[Tuple[float, float]] = []

        for p in spec.practices:
            if p.domain_key != d.key:
                continue
            w = float(pw_map.get(p.name, p.default_weight))
            ex = explicit.get(p.id)
            bmk_sc = _number((ex or {}).get("industry_benchmark"))
            if bmk_sc is None:
                bmk_sc = p.industry_benchmark

            if (ex and ex.get("assessed") is False) or p.id in excluded:
                d_practices_out.append({
                    "id": p.id, "name": p.name, "short_name": p.short_name, "domain_key": d.key,
                    "weight": w, "assessed": False, "rating_inherited": False,
                    "current_score": None, "target_score": None, "benchmark_score": bmk_sc,
                    "current_maturity": "", "confidence_label": "", "evidence_quality": "", "notes": "",
                })
                continue

            cur_sc: Optional[float] = None
            tgt_sc: Optional[float] = None
            rating_inherited = False

            # 0. Practice responses settle the rating when they cover enough of the item
            by_practice = practice_results["items"].get(p.id)
            if by_practice and by_practice["level"] is not None:
                cur_sc = float(by_practice["level"])
            # 1. Prefer explicit score when explicitly overridden, else 5-dimension derived score
            elif ex and ex.get("score_source") == "explicit" and isinstance(ex.get("current_score"), (int, float)) and not isinstance(ex.get("current_score"), bool):
                cur_sc = round(float(ex["current_score"]), 2)
            elif ex and isinstance(ex.get("current_dimensions"), dict):
                cur_sc = spec.derive_score_from_dimensions(ex["current_dimensions"])
            dim_rows = dims_by_item.get(p.id) or []
            if cur_sc is None and dim_rows:
                cur_sc = round(sum(v[0] for v in dim_rows) / len(dim_rows), 2)
            # 2. Explicit practice/category score
            if cur_sc is None and ex:
                if isinstance(ex.get("current_score"), (int, float)) and not isinstance(ex.get("current_score"), bool):
                    cur_sc = round(float(ex["current_score"]), 2)
                elif has_captured_value(ex.get("current_maturity")):
                    cur_sc = spec.label_to_score_fn(str(ex["current_maturity"]), spec.score_min)
            # 3. Inherited from domain rating (marked provisional!)
            if cur_sc is None and p.domain_data_key in domain_mat_scores:
                cur_sc = domain_mat_scores[p.domain_data_key]
                rating_inherited = True

            if cur_sc is not None:
                # A stated target wins, then the item's own dimension targets, then its diagnostic rows.
                tgt_sc = _number((ex or {}).get("target_score"))
                if tgt_sc is None and isinstance((ex or {}).get("target_dimensions"), dict):
                    tgt_sc = spec.derive_score_from_dimensions(ex["target_dimensions"])
                if tgt_sc is None:
                    if dim_rows and (any(v[2] for v in dim_rows) or not (ex or {}).get("current_dimensions")):
                        tgt_sc = round(sum(v[1] for v in dim_rows) / len(dim_rows), 2)
                    else:
                        tgt_sc = min(spec.score_max, round(max(cur_sc + 0.6, bmk_sc + 0.3), 2))
                conf_lbl = str((ex or {}).get("evidence_confidence") or (ex or {}).get("confidence") or "").strip()
                if not conf_lbl:
                    ca = conf_by_area.get(p.id) or conf_by_area.get(d.key)
                    conf_lbl = str(ca.get("confidence_label") or "") if ca else ("Low" if rating_inherited else "Medium")
                unc = CONFIDENCE_UNCERTAINTY_BANDS.get(conf_lbl, 0.25)
                cfac = CONFIDENCE_SCORE_FACTORS.get(conf_lbl, 0.85)
                all_uncertainties.append(unc)
                all_conf_weighted_cur.append((cur_sc, w * cfac))
                d_cur_pairs.append((cur_sc, w))
                d_tgt_pairs.append((tgt_sc, w))
                d_bmk_pairs.append((bmk_sc, w))
                all_assessed_weighted_cur.append((cur_sc, w))
                all_assessed_weighted_tgt.append((tgt_sc, w))
                all_assessed_weighted_bmk.append((bmk_sc, w))
                all_assessed_unweighted_cur.append(cur_sc)

            d_practices_out.append({
                "id": p.id,
                "name": p.name,
                "short_name": p.short_name,
                "domain_key": d.key,
                "weight": w,
                "assessed": cur_sc is not None,
                "rating_inherited": rating_inherited,
                "practice_evaluation": by_practice,
                "current_score": cur_sc,
                "target_score": tgt_sc,
                "benchmark_score": bmk_sc,
                "current_maturity": spec.score_to_level_fn(cur_sc) if cur_sc is not None else "",
                "confidence_label": conf_lbl if cur_sc is not None else "",
                "evidence_quality": str((ex or {}).get("evidence_quality") or ""),
                "notes": str((ex or {}).get("notes") or (ex or {}).get("evidence") or (ex or {}).get("current_situation") or ""),
            })

        dom_cur = compute_weighted_average(d_cur_pairs)
        dom_tgt = compute_weighted_average(d_tgt_pairs)
        dom_bmk = compute_weighted_average(d_bmk_pairs)
        domains_out.append({
            "key": d.key,
            "code": d.code,
            "number": d.number,
            "display_name": d.display_name,
            "short_name": d.short_name,
            "color_hex": d.color_hex,
            "weight": float((resolved_w.get("domain_weights") or {}).get(d.key, 0.0)),
            "assessed": dom_cur is not None,
            "current_score": dom_cur,
            "target_score": dom_tgt,
            "benchmark_score": dom_bmk,
            "current_maturity": spec.score_to_level_fn(dom_cur) if dom_cur is not None else "",
            "practices": d_practices_out,
            "practice_evaluation": practice_results["domains"].get(d.key),
        })

    overall_cur = compute_weighted_average(all_assessed_weighted_cur)
    overall_tgt = compute_weighted_average(all_assessed_weighted_tgt)
    overall_bmk = compute_weighted_average(all_assessed_weighted_bmk)
    unweighted_cur = round(sum(all_assessed_unweighted_cur) / len(all_assessed_unweighted_cur), 2) if all_assessed_unweighted_cur else None
    conf_weighted = compute_weighted_average(all_conf_weighted_cur)
    overall_unc = round(sum(all_uncertainties) / len(all_uncertainties), 2) if all_uncertainties else None

    if overall_cur is None and isinstance(exec_sum.get("maturity_score"), (int, float)):
        overall_cur = round(float(exec_sum["maturity_score"]), 2)
    if overall_tgt is None and isinstance(exec_sum.get("target_maturity_score"), (int, float)):
        overall_tgt = round(float(exec_sum["target_maturity_score"]), 2)
    if overall_bmk is None and isinstance(exec_sum.get("industry_benchmark_score"), (int, float)):
        overall_bmk = round(float(exec_sum["industry_benchmark_score"]), 2)

    return {
        "framework": spec.display_name,
        "scale_label": spec.scale_label,
        "score_min": spec.score_min,
        "score_max": spec.score_max,
        "overall_current": overall_cur,
        "overall_current_maturity": spec.score_to_level_fn(overall_cur) if overall_cur is not None else "",
        "overall_target": overall_tgt,
        "overall_future": exec_sum.get("future_maturity_score"),
        "overall_benchmark": overall_bmk,
        "unweighted_current": unweighted_cur,
        "confidence_weighted_current": conf_weighted,
        "overall_uncertainty_band": overall_unc,
        "weights": resolved_w,
        "domains": domains_out,
    }


def has_inherited_ratings(profile: Dict[str, Any]) -> bool:
    return any(
        p.get("assessed") and p.get("rating_inherited")
        for d in (profile.get("domains") or [])
        for p in (d.get("practices") or [])
    )


def _score_color(spec: CyberFrameworkSpec, score: float) -> str:
    if score < spec.heatmap_red_max:
        return _RED
    if score < spec.heatmap_amber_max:
        return _AMBER
    return _GREEN


def _render_domains_map(spec: CyberFrameworkSpec, profile: Dict[str, Any], out_dir: str) -> Optional[str]:
    assessed_doms = [d for d in profile["domains"] if d["assessed"]] or profile["domains"]
    n = len(assessed_doms)
    cols = min(5, max(2, math.ceil(n / 2)))
    rows = math.ceil(n / cols)
    fig, ax = plt.subplots(figsize=(11.5, max(4.2, rows * 2.55)), dpi=180)
    ax.set_xlim(0, cols)
    ax.set_ylim(0, rows)
    ax.axis("off")
    fig.patch.set_facecolor("white")

    fig.suptitle(
        f"{spec.display_name} — {spec.group_label_plural} & {spec.item_label_plural} Scope Map",
        fontsize=13, fontweight="bold", color=_NAVY, y=0.98,
    )
    for idx, d in enumerate(assessed_doms):
        r = rows - 1 - (idx // cols)
        c = idx % cols
        box = patches.FancyBboxPatch(
            (c + 0.05, r + 0.07), 0.90, 0.86,
            boxstyle="round,pad=0.02,rounding_size=0.06",
            facecolor=_LIGHT, edgecolor=d["color_hex"], linewidth=1.8,
        )
        ax.add_patch(box)
        hdr = patches.FancyBboxPatch(
            (c + 0.05, r + 0.72), 0.90, 0.21,
            boxstyle="round,pad=0.02,rounding_size=0.04",
            facecolor=d["color_hex"], edgecolor="none",
        )
        ax.add_patch(hdr)
        ax.text(
            c + 0.50, r + 0.825,
            d["code"] if d["code"] == d["short_name"] else f"{d['code']}\n{textwrap.shorten(d['short_name'], width=28, placeholder='…')}",
            ha="center", va="center", fontsize=8.0, fontweight="bold", color="white",
        )
        score_txt = (
            f"Score: {d['current_score']:.2f}/{spec.score_max:g} ({d['current_maturity']})"
            if d["assessed"] and d["current_score"] is not None
            else "Not Assessed"
        )
        ax.text(c + 0.50, r + 0.64, score_txt, ha="center", va="center", fontsize=7.6, fontweight="bold", color=_NAVY)
        p_lines = []
        for p in d["practices"][:6]:
            tag = f"{p['current_score']:.1f}" if p["assessed"] and p["current_score"] is not None else "—"
            p_lines.append(f"• {textwrap.shorten(p['short_name'].removeprefix(d['code'] + ' '), 24, placeholder='…')} ({tag})")
        ax.text(c + 0.09, r + 0.55, "\n".join(p_lines), ha="left", va="top", fontsize=7.0, color=_SLATE, linespacing=1.35)

    fig.text(0.5, 0.01, spec.trademark_notice_short, ha="center", fontsize=6.5, color="#64748B", style="italic")
    out_path = os.path.join(out_dir, f"{spec.schema_type}_domains_map.png")
    fig.savefig(out_path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out_path


def _render_executive_overview(spec: CyberFrameworkSpec, profile: Dict[str, Any], conf_info: Dict[str, Any], out_dir: str) -> Optional[str]:
    assessed_doms = [d for d in profile["domains"] if d["assessed"] and d["current_score"] is not None]
    if not assessed_doms and profile.get("overall_current") is None:
        return None

    fig = plt.figure(figsize=(11.5, 5.4), dpi=180, facecolor="white")
    gs = fig.add_gridspec(2, 3, width_ratios=[1.0, 0.45, 2.45], height_ratios=[1, 1], wspace=0.1, hspace=0.45)

    # Panel 1: Overall Maturity Semi-Gauge
    ax_g = fig.add_subplot(gs[:, 0])
    ax_g.set_aspect("equal")
    ax_g.set_xlim(-1.25, 1.25)
    ax_g.set_ylim(-0.35, 1.25)
    ax_g.axis("off")
    cur = profile.get("overall_current") or spec.score_min
    tgt = profile.get("overall_target")
    bmk = profile.get("overall_benchmark")
    span = max(0.01, spec.score_max - spec.score_min)
    frac = max(0.0, min(1.0, (cur - spec.score_min) / span))

    # Background arc
    theta_bg = np.linspace(np.pi, 0, 120)
    ax_g.plot(np.cos(theta_bg), np.sin(theta_bg), color="#E2E8F0", linewidth=16, solid_capstyle="round")
    theta_fg = np.linspace(np.pi, np.pi * (1.0 - frac), max(2, int(120 * frac)))
    ax_g.plot(np.cos(theta_fg), np.sin(theta_fg), color=_score_color(spec, cur), linewidth=16, solid_capstyle="round")

    prov_tag = " (provisional)" if has_inherited_ratings(profile) else ""
    ax_g.text(0, 0.38, f"{cur:.2f}", ha="center", va="center", fontsize=24, fontweight="bold", color=_NAVY)
    ax_g.text(0, 0.14, f"/ {spec.score_max:g} ({spec.scale_label})", ha="center", va="center", fontsize=9, color=_SLATE)
    ax_g.text(0, -0.04, f"{profile.get('overall_current_maturity')}{prov_tag}", ha="center", va="center", fontsize=10, fontweight="bold", color=spec.primary_color_hex)
    sub_parts = []
    if tgt is not None:
        sub_parts.append(f"Target: {tgt:.2f}")
    if bmk is not None:
        sub_parts.append(f"Ref. Bmk: {bmk:.2f}")
    if sub_parts:
        ax_g.text(0, -0.22, "  |  ".join(sub_parts), ha="center", va="center", fontsize=8, color=_SLATE)
    ax_g.set_title("Composite Maturity", fontsize=10.5, fontweight="bold", color=_NAVY, pad=6)

    # Panel 2: Horizontal Bar Chart by Domain/Function (spans right 2 columns)
    ax_b = fig.add_subplot(gs[:, 2])  # the narrow middle column leaves room for the area names
    if assessed_doms:
        labels = [textwrap.shorten(f"{d['code']} {d['short_name']}", 24, placeholder="…") for d in assessed_doms]
        y = np.arange(len(labels))
        cur_vals = [float(d["current_score"]) for d in assessed_doms]
        tgt_vals = [float(d["target_score"]) if d.get("target_score") is not None else float(d["current_score"]) for d in assessed_doms]
        bmk_vals = [float(d["benchmark_score"]) if d.get("benchmark_score") is not None else None for d in assessed_doms]

        bars = ax_b.barh(y, cur_vals, height=0.52, color=[_score_color(spec, v) for v in cur_vals], alpha=0.9, label="Current")
        ax_b.scatter(tgt_vals, y, color=spec.primary_color_hex, marker="D", s=45, zorder=5, label="12-Month Target")
        valid_bmk = [(b, yi) for b, yi in zip(bmk_vals, y) if b is not None]
        if valid_bmk:
            ax_b.scatter([v[0] for v in valid_bmk], [v[1] for v in valid_bmk], color="#64748B", marker="|", s=140, linewidths=2.2, zorder=4, label="Illustrative Benchmark")
        for bar, v in zip(bars, cur_vals):
            ax_b.text(v + 0.06, bar.get_y() + bar.get_height() / 2, f"{v:.2f}", va="center", fontsize=8, fontweight="bold", color=_NAVY)
        ax_b.set_yticks(y)
        ax_b.set_yticklabels(labels, fontsize=8.5, color=_NAVY)
        ax_b.invert_yaxis()
        ax_b.set_xlim(max(0.0, spec.score_min - 0.1), spec.score_max + 0.45)
        ax_b.set_xlabel(f"Maturity Score ({spec.scale_label})", fontsize=8.5, color=_SLATE)
        ax_b.grid(axis="x", linestyle="--", alpha=0.35)
        ax_b.spines["top"].set_visible(False)
        ax_b.spines["right"].set_visible(False)
        ax_b.legend(loc="upper center", bbox_to_anchor=(0.5, -0.11), ncol=3, fontsize=7.5, frameon=False)
        ax_b.set_title(f"Assessed {spec.group_label_plural} — Current vs. Target & Illustrative Benchmark", fontsize=10, fontweight="bold", color=_NAVY)
    else:
        ax_b.axis("off")

    fig.suptitle(f"{spec.display_name} — Executive Maturity Overview", fontsize=12.5, fontweight="bold", color=_NAVY, y=0.99)
    fig.text(0.5, -0.04, spec.trademark_notice_short, ha="center", fontsize=6.5, color="#64748B", style="italic")
    out_path = os.path.join(out_dir, f"{spec.schema_type}_executive_overview.png")
    fig.savefig(out_path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out_path


def _render_practice_heatmap(spec: CyberFrameworkSpec, profile: Dict[str, Any], out_dir: str, columns: int = 1) -> Optional[str]:
    """One bar per rated item, weakest first. Two columns keep a long list readable on a slide."""
    assessed = [
        (d["short_name"], p)
        for d in profile["domains"]
        for p in d["practices"]
        if p["assessed"] and p["current_score"] is not None
    ]
    if not assessed:
        return None
    assessed.sort(key=lambda x: x[1]["current_score"])
    per_col = math.ceil(len(assessed) / columns)
    fig_h = max(4.2, per_col * (0.36 if per_col <= 28 else 0.3) + 1.5)
    fig, axes = plt.subplots(1, columns, figsize=(11.2 if columns == 1 else 16.5, fig_h), dpi=180, facecolor="white", squeeze=False)
    for n, ax in enumerate(axes[0]):
        part = assessed[n * per_col:(n + 1) * per_col]
        labels = [textwrap.shorten(f"{p['id']} {p['name']}", 52, placeholder="…") for _, p in part]
        scores = [float(p["current_score"]) for _, p in part]
        targets = [float(p["target_score"]) if p.get("target_score") is not None else float(p["current_score"]) for _, p in part]
        y = np.arange(len(labels))
        ax.barh(y, scores, height=0.62, color=[_score_color(spec, s) for s in scores], alpha=0.88, label="Current Score")
        ax.scatter(targets, y, color=spec.primary_color_hex, marker="D", s=34, zorder=5, label="Target Score")
        for yi, sc, (_, p) in zip(y, scores, part):
            tag = f"{sc:.2f} ({p['current_maturity']})" + ("*" if p.get("rating_inherited") else "")
            ax.text(sc + 0.05, yi, tag, va="center", fontsize=7.5, color=_NAVY)
        ax.set_yticks(y)
        ax.set_yticklabels(labels, fontsize=8, color=_NAVY)
        ax.set_ylim(per_col - 0.4, -0.6)  # weakest at the top, same row height in every column
        ax.set_xlim(max(0.0, spec.score_min - 0.1), spec.score_max + 0.75)
        ax.set_xlabel(f"Score ({spec.scale_label})", fontsize=8.5, color=_SLATE)
        ax.grid(axis="x", linestyle="--", alpha=0.35)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    title = f"{spec.short_name} {spec.item_label_plural} RAG Priority Heatmap (Weakest First)"
    if columns == 1:
        axes[0][0].set_title(title, fontsize=11, fontweight="bold", color=_NAVY)
    else:
        fig.suptitle(title, fontsize=13, fontweight="bold", color=_NAVY, y=0.94)
        fig.subplots_adjust(wspace=0.62)
    axes[0][-1].legend(loc="lower right", fontsize=8)
    fig.text(0.5, 0.01, "* Inherited from parent domain rating (provisional).  " + spec.trademark_notice_short, ha="center", fontsize=6.5, color="#64748B", style="italic")

    out_path = os.path.join(out_dir, f"{spec.schema_type}_practice_heatmap{'_wide' if columns > 1 else ''}.png")
    fig.savefig(out_path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out_path


def _render_dimension_radar(spec: CyberFrameworkSpec, data: Dict[str, Any], out_dir: str) -> Optional[str]:
    from .validation import summarize_dimension_bottlenecks
    summary = summarize_dimension_bottlenecks(spec, data)
    dims = summary.get("dimensions") or []
    if len(dims) < 3:
        return None

    labels = [d["dimension"] for d in dims]
    cur_vals = [float(d["current_avg"]) for d in dims]
    tgt_vals = [float(d["target_avg"]) if d.get("target_avg") is not None else min(4.0, float(d["current_avg"]) + 1.0) for d in dims]

    angles = np.linspace(0, 2 * np.pi, len(labels), endpoint=False).tolist()
    angles += angles[:1]
    cur_plot = cur_vals + cur_vals[:1]
    tgt_plot = tgt_vals + tgt_vals[:1]

    fig, ax = plt.subplots(figsize=(6.8, 5.6), subplot_kw=dict(polar=True), dpi=180, facecolor="white")
    ax.plot(angles, cur_plot, color=spec.accent_color_hex, linewidth=2.2, label="Current Avg (0-4)")
    ax.fill(angles, cur_plot, color=spec.accent_color_hex, alpha=0.22)
    ax.plot(angles, tgt_plot, color=spec.primary_color_hex, linewidth=1.8, linestyle="--", label="Target Avg (0-4)")
    ax.set_xticks(angles[:-1])
    ax.set_xticklabels(labels, fontsize=8.5, fontweight="bold", color=_NAVY)
    ax.set_ylim(0, 4.0)
    ax.set_yticks([1, 2, 3, 4])
    ax.set_yticklabels(["1", "2", "3", "4"], fontsize=7.5, color=_SLATE)
    ax.set_title(f"{spec.short_name} 5-Dimension Diagnostic Radar (0-4 Scale)", fontsize=11, fontweight="bold", color=_NAVY, pad=20)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.08), ncol=2, fontsize=8, frameon=False)
    fig.text(0.5, -0.05, spec.trademark_notice_short, ha="center", fontsize=6.5, color="#64748B", style="italic")

    out_path = os.path.join(out_dir, f"{spec.schema_type}_dimension_radar.png")
    fig.savefig(out_path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out_path


def _render_weighting_model(spec: CyberFrameworkSpec, profile: Dict[str, Any], out_dir: str) -> Optional[str]:
    doms = profile.get("domains") or []
    if not doms:
        return None
    fig, ax = plt.subplots(figsize=(10.5, max(3.8, len(doms) * 0.42 + 1.2)), dpi=180, facecolor="white")
    labels = [f"{d['code']} · {d['short_name']}" for d in doms]
    weights = [float(d["weight"]) for d in doms]
    colors = [d["color_hex"] for d in doms]
    y = np.arange(len(labels))
    bars = ax.barh(y, weights, height=0.58, color=colors, alpha=0.9)
    for bar, w in zip(bars, weights):
        ax.text(w + 0.3, bar.get_y() + bar.get_height() / 2, f"{w:.1f}%", va="center", fontsize=8.5, fontweight="bold", color=_NAVY)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8.5, color=_NAVY)
    ax.invert_yaxis()
    ax.set_xlim(0, max(weights, default=20) + 6)
    ax.set_xlabel("Weight Share (%)", fontsize=8.5, color=_SLATE)
    ax.set_title(textwrap.fill(f"{spec.short_name} Active Weighting Model — {format_domain_weights_note(spec, profile['weights'])}", 95), fontsize=9.8, fontweight="bold", color=_NAVY)
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.text(0.5, 0.01, spec.trademark_notice_short, ha="center", fontsize=6.5, color="#64748B", style="italic")

    out_path = os.path.join(out_dir, f"{spec.schema_type}_weighting_model.png")
    fig.savefig(out_path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out_path


def _render_benefits_by_recommendation(spec: CyberFrameworkSpec, data: Dict[str, Any], out_dir: str) -> Optional[str]:
    recs = [
        r for r in (data.get("actionable_recommendations") or [])
        if isinstance(r, dict) and isinstance(r.get("benefit_expected_usd"), (int, float)) and float(r["benefit_expected_usd"]) > 0
    ]
    if not recs:
        return None
    recs.sort(key=lambda r: float(r["benefit_expected_usd"]), reverse=True)
    recs = recs[:10]
    fig, ax = plt.subplots(figsize=(10.5, max(3.6, len(recs) * 0.45 + 1.2)), dpi=180, facecolor="white")
    labels = [f"{r.get('id', 'REC')}: {textwrap.shorten(str(r.get('title', '')), 42, placeholder='…')}" for r in recs]
    vals = [float(r["benefit_expected_usd"]) / 1_000.0 for r in recs]
    y = np.arange(len(labels))
    bars = ax.barh(y, vals, height=0.58, color=spec.secondary_color_hex, alpha=0.9)
    for bar, v in zip(bars, vals):
        lbl = f"${v / 1000:.2f}M" if v >= 1000 else f"${v:,.0f}K"
        ax.text(v + max(vals) * 0.015, bar.get_y() + bar.get_height() / 2, lbl, va="center", fontsize=8, fontweight="bold", color=_NAVY)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8.2, color=_NAVY)
    ax.invert_yaxis()
    ax.set_xlim(0, max(vals) * 1.18)
    ax.set_xlabel("Indicative Annual Risk-Reduction / Efficiency Value ($K USD, Gross & Unvalidated)", fontsize=8.5, color=_SLATE)
    ax.set_title(f"{spec.short_name} — Quantified Benefits by Recommendation (Gross, Unvalidated)", fontsize=10.5, fontweight="bold", color=_NAVY)
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.text(0.5, 0.01, "Gross per-recommendation modeled estimates (not netted for overlap). " + spec.trademark_notice_short, ha="center", fontsize=6.5, color="#64748B", style="italic")

    out_path = os.path.join(out_dir, f"{spec.schema_type}_benefits_by_rec.png")
    fig.savefig(out_path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out_path


def _render_maturity_trend(spec: CyberFrameworkSpec, data: Dict[str, Any], profile: Dict[str, Any], out_dir: str) -> Optional[str]:
    history = extract_maturity_history(spec, data, profile)
    if len(history) < 2:
        return None
    x = np.arange(len(history))
    scores = [h["overall_score"] for h in history]
    projected = [h["status"] in ("target", "vision", "projected") for h in history]
    fig, ax = plt.subplots(figsize=(10.0, 4.0), dpi=180, facecolor="white")
    for i in range(1, len(history)):
        ax.plot(x[i - 1:i + 1], scores[i - 1:i + 1], color=spec.primary_color_hex, linewidth=2.2, linestyle="--" if projected[i] else "-")
    for xi, sc, proj, h in zip(x, scores, projected, history):
        ax.scatter([xi], [sc], s=60, zorder=5, color="white" if proj else spec.primary_color_hex, edgecolor=spec.primary_color_hex, linewidth=1.8)
        ax.annotate(f"{sc:.2f} ({h['level']})", (xi, sc), textcoords="offset points", xytext=(0, 10), ha="center", fontsize=8.5, fontweight="bold", color=_NAVY)
    ax.set_xticks(x)
    ax.set_xticklabels([textwrap.shorten(h["period"], 22, placeholder="…") for h in history], fontsize=8.5, color=_NAVY)
    ax.set_xlim(-0.5, len(history) - 0.5)
    ax.set_ylim(spec.score_min, spec.score_max * 1.12)
    ax.set_ylabel(f"Score ({spec.scale_label})", fontsize=8.5, color=_SLATE)
    ax.set_title(f"{spec.short_name} Maturity Trend (dashed = planned)", fontsize=11, fontweight="bold", color=_NAVY)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.text(0.5, -0.01, spec.trademark_notice_short, ha="center", fontsize=6.5, color="#64748B", style="italic")
    out_path = os.path.join(out_dir, f"{spec.schema_type}_maturity_trend.png")
    fig.savefig(out_path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out_path


def generate_chart_bundle(spec: CyberFrameworkSpec, data: Dict[str, Any], out_dir: Optional[str] = None) -> Dict[str, Any]:
    """Generates and caches all high-resolution Matplotlib charts for a C2M2 or NIST CSF 2.0 report/deck."""
    sig = hashlib.sha256(
        (spec.schema_type + ":" + json.dumps(data, sort_keys=True, default=str)).encode("utf-8")
    ).hexdigest()[:16]
    if out_dir is None and sig in _CHART_CACHE:
        cached = _CHART_CACHE[sig]
        if all(not p or os.path.isfile(p) for k, p in cached.items() if k.endswith("_path") or k in ("domains_map", "executive_overview", "practice_heatmap", "practice_heatmap_wide", "dimension_radar", "weighting_model", "benefits_by_recommendation", "maturity_trend")):
            _CHART_CACHE.move_to_end(sig)
            return cached

    work_dir = out_dir or tempfile.mkdtemp(prefix=f"{spec.schema_type}_charts_")
    os.makedirs(work_dir, exist_ok=True)

    profile = resolve_profile(spec, data)
    conf_info = compute_assessment_confidence(spec, data)
    benefit_pos = compute_benefit_position(data)

    rated = sum(1 for d in profile["domains"] for p in d["practices"] if p["assessed"] and p["current_score"] is not None)
    bundle = {
        "profile": profile,
        "confidence": conf_info,
        "benefit_position": benefit_pos,
        "domains_map": _safe_render("domains_map", _render_domains_map, spec, profile, work_dir),
        "executive_overview": _safe_render("executive_overview", _render_executive_overview, spec, profile, conf_info, work_dir),
        "practice_heatmap": _safe_render("practice_heatmap", _render_practice_heatmap, spec, profile, work_dir),
        "practice_heatmap_wide": _safe_render("practice_heatmap_wide", _render_practice_heatmap, spec, profile, work_dir, 2) if rated > 28 else None,
        "dimension_radar": _safe_render("dimension_radar", _render_dimension_radar, spec, data, work_dir),
        "weighting_model": _safe_render("weighting_model", _render_weighting_model, spec, profile, work_dir),
        "benefits_by_recommendation": _safe_render("benefits_by_recommendation", _render_benefits_by_recommendation, spec, data, work_dir),
        "maturity_trend": _safe_render("maturity_trend", _render_maturity_trend, spec, data, profile, work_dir),
    }

    if out_dir is None:
        _CHART_CACHE[sig] = bundle
        while len(_CHART_CACHE) > _CHART_CACHE_MAX:
            _CHART_CACHE.popitem(last=False)
    return bundle
