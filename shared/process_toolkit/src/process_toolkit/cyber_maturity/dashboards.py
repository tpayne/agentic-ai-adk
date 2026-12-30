"""Dashboard, heatmap, journey, confidence, weighting, prioritization and scenario charts for the
cybersecurity maturity report, deck and workbook. They follow the FinOps / ITSM chart set, drawn on
the framework's own scale and only from captured or derived values."""

from __future__ import annotations

import math
import os
import textwrap
from typing import Any, Dict, List, Optional, Tuple

import matplotlib.patches as patches
import matplotlib.pyplot as plt
import numpy as np

from .spec import CyberFrameworkSpec

_NAVY, _SLATE, _BORDER, _LIGHT = "#0F172A", "#475569", "#CBD5E1", "#F8FAFC"
_TARGET, _MUTED = "#7EA96B", "#94A3B8"
_CONFIDENCE_COLORS = {"High": "#16A34A", "Medium": "#2563EB", "Low": "#D97706"}
_PHASE_COLORS = ("#DBEAFE", "#CCFBF1", "#EDE9FE")


def rag(spec: CyberFrameworkSpec, score: float) -> Tuple[str, str]:
    """(tile fill, strong colour) for a score, on the framework's own thresholds."""
    if score < spec.heatmap_red_max:
        return "#FEE2E2", "#B91C1C"
    if score < spec.heatmap_amber_max:
        return "#FEF3C7", "#B45309"
    return "#DCFCE7", "#15803D"


def assessed_domains(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [d for d in profile["domains"] if d["assessed"] and d.get("current_score") is not None]


def rated_items(domain: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [p for p in domain["practices"] if p["assessed"] and p.get("current_score") is not None]


def item_label(domain: Dict[str, Any], item: Dict[str, Any]) -> str:
    short = str(item["short_name"]).removeprefix(f"{domain['code']} ")
    return f"{item['id']} {short}" + ("*" if item.get("rating_inherited") else "")


def domain_title(domain: Dict[str, Any]) -> str:
    return f"{domain['display_name']} ({domain['code']})"


def _save(spec: CyberFrameworkSpec, fig: Any, out_dir: str, name: str, footer_y: float = 0.004, extra: str = "") -> str:
    fig.text(0.5, footer_y, textwrap.fill(extra + spec.trademark_notice_short, int(fig.get_figwidth() * 13)),
             ha="center", va="bottom", fontsize=6.3, color="#64748B", style="italic")
    path = os.path.join(out_dir, f"{spec.schema_type}_{name}.png")
    fig.savefig(path, dpi=180, bbox_inches="tight", pad_inches=0.08, facecolor="white")
    plt.close(fig)
    return path


def _box(ax: Any, x: float, y: float, w: float, h: float, fill: str, edge: str = "none", lw: float = 1.0, r: float = 0.06) -> None:
    ax.add_patch(patches.FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}", facecolor=fill, edgecolor=edge, linewidth=lw))


def _inch_axes(fig: Any, left: float, bottom: float, width: float, height: float) -> Any:
    """Axes placed and scaled in inches, so text and boxes keep their size on any figure."""
    fw, fh = fig.get_size_inches()
    ax = fig.add_axes([left / fw, bottom / fh, width / fw, height / fh])
    ax.set_xlim(0, width)
    ax.set_ylim(0, height)
    ax.axis("off")
    return ax


def _gauge(ax: Any, spec: CyberFrameworkSpec, cx: float, cy: float, r: float, value: float, color: str, label: str, benchmark: Optional[float]) -> None:
    top = spec.score_max
    ax.add_patch(patches.Wedge((cx, cy), r, 0, 180, width=r * 0.32, facecolor="#E2E8F0"))
    ax.add_patch(patches.Wedge((cx, cy), r, 180 - 180 * max(0.0, min(1.0, value / top)), 180, width=r * 0.32, facecolor=color))
    if benchmark is not None:
        a = math.pi * (1 - max(0.0, min(1.0, benchmark / top)))
        ax.plot([cx + r * 0.62 * math.cos(a), cx + r * 1.07 * math.cos(a)], [cy + r * 0.62 * math.sin(a), cy + r * 1.07 * math.sin(a)], color=_NAVY, lw=1.6)
    ax.text(cx, cy + r * 0.08, f"{value:.2f}", ha="center", va="bottom", fontsize=9.5, fontweight="bold", color=_NAVY)
    ax.text(cx, cy - 0.05, label, ha="center", va="top", fontsize=6.6, fontweight="bold", color=_SLATE)


_ROW, _HEAD = 0.36, 0.95


def card_height(domain: Dict[str, Any]) -> float:
    return _HEAD + _ROW * len(rated_items(domain)) + 0.25


def _draw_card(fig: Any, spec: CyberFrameworkSpec, dom: Dict[str, Any], left: float, bottom: float, width: float, height: float, display_weight: Optional[float] = None) -> None:
    ax = _inch_axes(fig, left, bottom, width, height)
    _box(ax, 0.02, 0.02, width - 0.04, height - 0.04, "white", _BORDER, 1.1)
    _box(ax, 0.02, height - 0.09, width - 0.04, 0.07, dom["color_hex"], r=0.02)
    # The gauges take the right of the header.
    title = textwrap.fill(dom["display_name"], int((width - 2.0) * 11.5))
    ax.text(0.15, height - 0.2, title, ha="left", va="top", fontsize=9.2, fontweight="bold", color=_NAVY, linespacing=1.05)
    lines = title.count("\n") + 1
    w_pct = dom["weight"] if display_weight is None else display_weight
    ax.text(0.15, height - 0.27 - lines * 0.145, f"{dom['code']}  |  {dom['current_maturity']}  |  Weight {w_pct:.1f}%",
            ha="left", va="top", fontsize=7.4, color=_SLATE)
    _gauge(ax, spec, width - 1.4, height - 0.68, 0.38, dom["current_score"], "#3B7CB8", "CURRENT", dom.get("benchmark_score"))
    if dom.get("target_score") is not None:
        _gauge(ax, spec, width - 0.5, height - 0.68, 0.38, dom["target_score"], _TARGET, "TARGET", dom.get("benchmark_score"))
    label_w = min(2.0, width * 0.42)
    x0, span = label_w + 0.2, width - label_w - 0.65
    y = height - _HEAD - _ROW
    for tick in range(int(spec.score_max) + 1):
        tx = x0 + span * tick / spec.score_max
        ax.plot([tx, tx], [0.15, height - _HEAD], color="#E2E8F0", lw=0.7, zorder=0)
        ax.text(tx, 0.12, str(tick), ha="center", va="center", fontsize=6.2, color=_MUTED)
    for p in rated_items(dom):
        ax.text(x0 - 0.07, y + _ROW / 2, textwrap.fill(item_label(dom, p), int(label_w * 13.5)), ha="right", va="center", fontsize=6.9, color=_NAVY, linespacing=1.0)
        for offset, value, color in ((0.18, p.get("target_score"), _TARGET), (0.04, p["current_score"], "#3B7CB8")):
            if value is not None:
                ax.add_patch(patches.Rectangle((x0, y + offset), span * value / spec.score_max, 0.13, facecolor=color))
                ax.text(x0 + span * value / spec.score_max + 0.04, y + offset + 0.06, f"{value:.1f}", ha="left", va="center", fontsize=6.4, fontweight="bold", color=_NAVY)
        y -= _ROW


def _legend(ax: Any, x: float, y: float, spec: CyberFrameworkSpec, starred: bool) -> None:
    for color, label, width in (("#3B7CB8", "Current", 0.75), (_TARGET, "Target", 0.7), (_NAVY, "Illustrative benchmark (gauge needle)", 2.4)):
        ax.add_patch(patches.Rectangle((x, y - 0.05), 0.12, 0.1, facecolor=color))
        ax.text(x + 0.17, y, label, ha="left", va="center", fontsize=7.4, color=_SLATE)
        x += width
    if starred:
        ax.text(x, y, f"* Carries its {spec.group_label_singular.lower()}'s rating", ha="left", va="center", fontsize=7.4, color=_SLATE)


def render_dashboard(spec: CyberFrameworkSpec, profile: Dict[str, Any], out_dir: str, columns: int, per_page: int, name: str) -> List[str]:
    """Pages of domain cards: gauges on top, one current/target bar pair per item."""
    domains = assessed_domains(profile)
    total_w = sum(float(d.get("weight") or 0.0) for d in domains)
    pages = []
    for start in range(0, len(domains), per_page):
        part = domains[start:start + per_page]
        cols = min(columns, len(part))
        rows = [part[i:i + cols] for i in range(0, len(part), cols)]
        heights = [max(card_height(d) for d in row) for row in rows]
        card_w, gap, top = 4.3, 0.15, 0.7
        fig_w, fig_h = cols * (card_w + gap) + gap, sum(heights) + gap * len(rows) + top + 0.25
        fig = plt.figure(figsize=(fig_w, fig_h), dpi=180, facecolor="white")
        head = _inch_axes(fig, 0, fig_h - top, fig_w, top)
        page = f" ({start // per_page + 1} of {math.ceil(len(domains) / per_page)})" if len(domains) > per_page else ""
        overall = f" — Overall {profile['overall_current']:.2f} / {spec.score_max:g}" if profile.get("overall_current") is not None else ""
        head.text(fig_w / 2, top - 0.17, f"{spec.short_name} Maturity Dashboard{page}{overall}", ha="center", va="center", fontsize=11.5, fontweight="bold", color=_NAVY)
        _legend(head, gap + 0.05, 0.14, spec, any(p.get("rating_inherited") for d in part for p in rated_items(d)))
        y = fig_h - top
        for row, height in zip(rows, heights):
            y -= height
            for c, dom in enumerate(row):
                disp_w = (float(dom["weight"]) * 100.0 / total_w) if total_w > 0 else float(dom["weight"])
                _draw_card(fig, spec, dom, gap + c * (card_w + gap), y, card_w, height, display_weight=disp_w)
            y -= gap
        pages.append(_save(spec, fig, out_dir, f"{name}_{len(pages) + 1}"))
    return pages


def render_domain_cards(spec: CyberFrameworkSpec, profile: Dict[str, Any], out_dir: str) -> Dict[str, str]:
    domains = assessed_domains(profile)
    total_w = sum(float(d.get("weight") or 0.0) for d in domains)
    cards = {}
    for dom in domains:
        width, height = 6.6, card_height(dom)
        fig = plt.figure(figsize=(width, height), dpi=180, facecolor="white")
        disp_w = (float(dom["weight"]) * 100.0 / total_w) if total_w > 0 else float(dom["weight"])
        _draw_card(fig, spec, dom, 0, 0, width, height, display_weight=disp_w)
        path = os.path.join(out_dir, f"{spec.schema_type}_card_{dom['key']}.png")
        fig.savefig(path, dpi=180, facecolor="white")
        plt.close(fig)
        cards[dom["key"]] = path
    return cards


def render_heatmap(spec: CyberFrameworkSpec, profile: Dict[str, Any], out_dir: str) -> Optional[str]:
    """Traffic-light tiles for every rated item, one column per domain."""
    domains = assessed_domains(profile)
    if not domains:
        return None
    items = [p for d in domains for p in rated_items(d)]
    cols = len(domains) if len(domains) <= 6 else math.ceil(len(domains) / 2)
    rows = [domains[i:i + cols] for i in range(0, len(domains), cols)]
    col_w, gap, tile, head_h, top = max(1.95, 6.0 / cols), 0.12, 0.46, 0.5, 0.95
    heights = [head_h + tile * max(len(rated_items(d)) for d in row) for row in rows]
    fig_w, fig_h = cols * (col_w + gap) + gap, sum(heights) + 0.2 * len(rows) + top + 0.2
    fig = plt.figure(figsize=(fig_w, fig_h), dpi=180, facecolor="white")
    ax = _inch_axes(fig, 0, 0, fig_w, fig_h)
    ax.text(fig_w / 2, fig_h - 0.2, f"{spec.short_name} Maturity Heatmap ({len(items)} {spec.item_label_plural})", ha="center", va="center", fontsize=12.5, fontweight="bold", color=_NAVY)
    legend = [(rag(spec, spec.heatmap_red_max - 0.01), f"Red: below {spec.heatmap_red_max:g}"),
              (rag(spec, spec.heatmap_red_max), f"Amber: {spec.heatmap_red_max:g} to below {spec.heatmap_amber_max:g}"),
              (rag(spec, spec.heatmap_amber_max), f"Green: {spec.heatmap_amber_max:g} and above")]
    x = fig_w / 2 - 3.1
    for (fill, edge), text in legend:
        _box(ax, x, fig_h - 0.62, 0.2, 0.18, fill, edge, r=0.03)
        ax.text(x + 0.27, fig_h - 0.53, text, ha="left", va="center", fontsize=8, color=_SLATE)
        x += 2.1
    marks = (["* carries its " + spec.group_label_singular.lower() + "'s rating"] if any(p.get("rating_inherited") for p in items) else []) + (
        ["! low-confidence evidence"] if any(p.get("confidence_label") in ("Low", "Assumed") for p in items) else [])
    if marks:
        ax.text(fig_w / 2, fig_h - 0.79, "   ".join(marks), ha="center", va="center", fontsize=7.4, color=_SLATE)
    y = fig_h - top
    for row, height in zip(rows, heights):
        for c, dom in enumerate(row):
            left = gap + c * (col_w + gap)
            _box(ax, left, y - head_h + 0.06, col_w, head_h - 0.06, dom["color_hex"])
            ax.text(left + col_w / 2, y - head_h / 2 + 0.03, textwrap.fill(dom["short_name"], int(col_w * 12)) + f"\n{dom['current_score']:.2f} ({dom['current_maturity']})",
                    ha="center", va="center", fontsize=7.8, fontweight="bold", color="white", linespacing=1.1)
            for i, p in enumerate(rated_items(dom)):
                ty = y - head_h - (i + 1) * tile + 0.05
                fill, strong = rag(spec, p["current_score"])
                _box(ax, left, ty, col_w, tile - 0.06, fill, strong, 0.9)
                flag = "!" if p.get("confidence_label") in ("Low", "Assumed") else ""
                ax.text(left + 0.07, ty + (tile - 0.06) / 2, textwrap.fill(item_label(dom, p) + flag, int((col_w - 0.5) * 14)), ha="left", va="center", fontsize=6.7, fontweight="bold", color=_NAVY, linespacing=1.0)
                _box(ax, left + col_w - 0.43, ty + 0.09, 0.37, 0.22, strong, r=0.04)
                ax.text(left + col_w - 0.245, ty + 0.2, f"{p['current_score']:.1f}", ha="center", va="center", fontsize=7.6, fontweight="bold", color="white")
        y -= height + 0.2
    return _save(spec, fig, out_dir, "practice_heatmap")


def render_journey(spec: CyberFrameworkSpec, profile: Dict[str, Any], out_dir: str) -> Optional[str]:
    """Current, 12-month target and, when a separate one was captured, the longer-term aspiration."""
    domains = assessed_domains(profile)
    if not domains or not any(d.get("target_score") is not None for d in domains):
        return None
    labels = [textwrap.fill(d["short_name"], 11, break_long_words=False) for d in domains] + ["Overall"]
    current = [d["current_score"] for d in domains] + [profile.get("overall_current")]
    target = [d.get("target_score") for d in domains] + [profile.get("overall_target")]
    future = longer_term_score(profile)
    fig, ax = plt.subplots(figsize=(11.5, 4.7), dpi=180, facecolor="white")
    x = np.arange(len(labels))
    series = [(-0.2, current, "#2563EB", "Current baseline"), (0.2, target, "#0D9488", "12-month target")]
    for offset, values, color, label in series:
        heights = [np.nan if v is None else v for v in values]
        ax.bar(x + offset, heights, 0.38, color=color, label=label)
        for xi, v in zip(x + offset, values):
            if v is not None:
                ax.text(xi, v + spec.score_max * 0.012, f"{v:.1f}", ha="center", va="bottom", fontsize=8, fontweight="bold", color=color)
    if future is not None:
        ax.plot([len(labels) - 1.45, len(labels) - 0.55], [future, future], color="#7C3AED", lw=2.4, label=f"Longer-term aspiration, overall ({future:.2f})")
    ax.axvline(len(labels) - 1.5, color=_BORDER, lw=1)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=7.4, fontweight="bold", color=_NAVY)
    ax.set_ylim(0, spec.score_max * 1.12)
    ax.set_yticks(range(int(spec.score_max) + 1))
    ax.set_ylabel(f"Score ({spec.scale_label})", fontsize=8.5, color=_SLATE)
    ax.set_title(f"{spec.short_name} Maturity Journey", fontsize=11.5, fontweight="bold", color=_NAVY, pad=24)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, fontsize=8.2, frameon=False)
    ax.grid(axis="y", ls="--", alpha=0.35)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    return _save(spec, fig, out_dir, "maturity_journey", footer_y=-0.06)


def longer_term_score(profile: Dict[str, Any]) -> Optional[float]:
    """The aspiration beyond 12 months, only when it says more than the target does."""
    future, target = profile.get("overall_future"), profile.get("overall_target")
    if isinstance(future, bool) or not isinstance(future, (int, float)) or not math.isfinite(future):
        return None
    return float(future) if target is None or future > target + 0.005 else None


def render_confidence(spec: CyberFrameworkSpec, conf_info: Dict[str, Any], low_items: List[Dict[str, Any]], out_dir: str) -> Optional[str]:
    areas = [a for a in (conf_info.get("by_area") or []) if isinstance(a.get("confidence_pct"), (int, float))]
    if not areas:
        return None
    height = max(3.4, 0.36 * len(areas) + 1.2)
    fig, axes = plt.subplots(1, 2 if low_items else 1, figsize=(11.5, height), dpi=180, facecolor="white", squeeze=False, gridspec_kw={"width_ratios": [1.7, 1]} if low_items else None)
    ax = axes[0][0]
    y = np.arange(len(areas))
    ax.barh(y, [a["confidence_pct"] for a in areas], height=0.6, color=[_CONFIDENCE_COLORS.get(a.get("confidence_label"), "#DC2626") for a in areas])
    for yi, a in zip(y, areas):
        n = int(a.get("evidence_count") or 1)
        ax.text(a["confidence_pct"] + 1.5, yi, f"{a['confidence_pct']:.0f}% ({a.get('confidence_label') or '—'}), {n} item{'s' if n != 1 else ''}", va="center", fontsize=7.8, color=_NAVY)
    ax.set_yticks(y)
    ax.set_yticklabels([textwrap.fill(str(a["area"]), 34) for a in areas], fontsize=8, color=_NAVY)
    ax.invert_yaxis()
    ax.set_xlim(0, 140)
    ax.set_xticks(range(0, 101, 20))
    ax.set_xlabel("Evidence confidence (%)", fontsize=8.5, color=_SLATE)
    ax.set_title(f"Evidence Confidence by {spec.group_label_singular} — Overall {conf_info['overall_confidence_pct']:.0f}% ({conf_info['overall_confidence_label']})", fontsize=10.5, fontweight="bold", color=_NAVY)
    ax.grid(axis="x", ls="--", alpha=0.35)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    if low_items:
        wl = axes[0][1]
        wl.axis("off")
        wl.set_xlim(0, 1)
        wl.set_ylim(0, 1)
        _box(wl, 0.0, 0.0, 1.0, 1.0, "#FFFBEB", "#D97706", r=0.02)
        wl.text(0.5, 0.94, "VERIFY FIRST: LOW-CONFIDENCE RATINGS", ha="center", va="center", fontsize=8.6, fontweight="bold", color="#92400E")
        shown = low_items[:8]
        for i, p in enumerate(shown):
            wl.text(0.05, 0.85 - i * 0.1, textwrap.shorten(f"{p['id']} {p['name']}", 44, placeholder="…"), va="center", fontsize=7.6, color=_NAVY)
            wl.text(0.95, 0.85 - i * 0.1, f"{p['current_score']:.2f}", va="center", ha="right", fontsize=7.8, fontweight="bold", color="#B45309")
        if len(low_items) > len(shown):
            wl.text(0.05, 0.04, f"and {len(low_items) - len(shown)} more", va="center", fontsize=7.4, color=_SLATE)
    fig.tight_layout()
    return _save(spec, fig, out_dir, "confidence_summary", footer_y=-0.03)


def render_weighting(spec: CyberFrameworkSpec, profile: Dict[str, Any], out_dir: str) -> Optional[str]:
    """Domain weights beside the items that move the overall score most."""
    domains = assessed_domains(profile) or profile["domains"]
    items = sorted(((p, d) for d in domains for p in d["practices"] if p["assessed"]), key=lambda x: -x[0]["weight"])[:10]
    total = sum(d["weight"] for d in domains) or 100.0
    item_total = sum(p["weight"] for d in domains for p in d["practices"] if p["assessed"]) or 100.0
    fig, axes = plt.subplots(1, 2 if items else 1, figsize=(11.5, 4.8), dpi=180, facecolor="white", squeeze=False)
    panels = [(axes[0][0], [(textwrap.fill(d["display_name"], 32), d["weight"] / total * 100, d["color_hex"]) for d in domains], f"{spec.group_label_singular} Weights")]
    if items:
        panels.append((axes[0][1], [(textwrap.fill(item_label(d, p), 30), p["weight"] / item_total * 100, d["color_hex"]) for p, d in items], f"Top {len(items)} Weighted {spec.item_label_plural}"))
    for ax, rows, title in panels:
        y = np.arange(len(rows))
        ax.barh(y, [r[1] for r in rows], height=0.62, color=[r[2] for r in rows])
        for yi, r in zip(y, rows):
            ax.text(r[1] * 1.0 + max(v[1] for v in rows) * 0.015, yi, f"{r[1]:.1f}%", va="center", fontsize=8, fontweight="bold", color=_NAVY)
        ax.set_yticks(y)
        ax.set_yticklabels([r[0] for r in rows], fontsize=7.8, color=_NAVY)
        ax.invert_yaxis()
        ax.set_xlim(0, max(r[1] for r in rows) * 1.18)
        ax.set_title(title, fontsize=10.5, fontweight="bold", color=_NAVY)
        ax.set_xlabel("Share of overall score (%)", fontsize=8.2, color=_SLATE)
        ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    return _save(spec, fig, out_dir, "weighting_model", footer_y=-0.035)


def render_scenario(spec: CyberFrameworkSpec, data: Dict[str, Any], out_dir: str) -> Optional[str]:
    """The simulator's 12-month what-if, drawn apart from the assessor's own estimate."""
    from .simulation import simulate_cyber_impact

    sim = simulate_cyber_impact(spec, data)
    levers = sim.get("simulated_levers") or []
    if sim.get("status") != "SUCCESS" or not levers:
        return None
    steps = sim["monthly_trajectory"]
    months, values = [s["month"] for s in steps], [s["cumulative_risk_reduction"] / 1000 for s in steps]
    fig, (ax, side) = plt.subplots(1, 2, figsize=(11.5, 4.8), dpi=180, facecolor="white", gridspec_kw={"width_ratios": [1.45, 1]})
    for phase, color in zip(dict.fromkeys(s["phase"] for s in steps), _PHASE_COLORS):
        span = [s["month"] for s in steps if s["phase"] == phase]
        ax.axvspan(span[0] - 0.5, span[-1] + 0.5, color=color, alpha=0.6, zorder=0, label=phase)
    ax.plot(months, values, color=spec.accent_color_hex, lw=2.6, marker="o", ms=4)
    ax.fill_between(months, 0, values, color=spec.accent_color_hex, alpha=0.12)
    ax.annotate(rf"\${values[-1]:,.0f}K by month 12", (12, values[-1]), xytext=(-6, 10), textcoords="offset points", ha="right", fontsize=9, fontweight="bold", color=_NAVY)
    ax.set_xlim(0.5, 12.5)
    ax.set_xticks(months)
    ax.set_ylim(0, max(values) * 1.35 or 1)
    ax.set_xlabel("Month", fontsize=8.5, color=_SLATE)
    ax.set_ylabel(r"Cumulative modeled risk reduction (\$K)", fontsize=8.5, color=_SLATE)
    ax.set_title("12-Month Modeled Scenario", fontsize=11, fontweight="bold", color=_NAVY)
    ax.legend(loc="upper left", fontsize=7.4, frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    side.axis("off")
    side.set_xlim(0, 1)
    side.set_ylim(0, 1)
    side.text(0, 0.98, "MODELED LEVERS (per year, once complete)", va="top", fontsize=9, fontweight="bold", color=_NAVY)
    y = 0.88
    for lever in levers[:5]:
        side.text(0, y, textwrap.shorten(lever["category"], 48, placeholder="…"), va="top", fontsize=8.2, fontweight="bold", color=spec.primary_color_hex)
        side.text(0, y - 0.045, lever["benefit_range_label"].replace("$", r"\$"), va="top", fontsize=8.2, fontweight="bold", color="#0D9488")
        side.text(0, y - 0.09, textwrap.fill(lever["action"], 62), va="top", fontsize=7.3, color=_SLATE)
        y -= 0.2
    fig.tight_layout()
    return _save(spec, fig, out_dir, "impact_scenario", footer_y=-0.045, extra="Formula-based what-if. Separate from the assessor's estimate. Not validated. ")
