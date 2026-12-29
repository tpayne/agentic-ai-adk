"""16:9 executive PowerPoint (.pptx) deck for cybersecurity maturity assessments (C2M2 v2.1 & NIST CSF 2.0),
built on the slide helpers, style and slide order of the FinOps and ITSM decks."""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Optional, Tuple

from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from process_toolkit import paths

from .areas import find_domain
from .charts import generate_chart_bundle, has_inherited_ratings
from .dashboards import assessed_domains, longer_term_score, rag, rated_items
from .spec import CyberFrameworkSpec
from .validation import (
    build_executive_top_10_qa,
    correlate_capability_vs_performance,
    enforce_consistency_gate,
    extract_dimension_scores_0_to_20,
    extract_low_confidence_items,
    extract_maturity_history,
    extract_top_risks,
    get_captured_organization_name,
    get_captured_roadmap_phases,
    has_captured_adoption_playbook,
    has_captured_value,
    rank_recommendations_by_profile,
    summarize_dimension_bottlenecks,
    validate_critical_data,
)

_PHASES = (
    ("phase_1_quick_wins", "PHASE 1: QUICK WINS", "Days 0–90"),
    ("phase_2_foundations", "PHASE 2: CORE FOUNDATIONS", "Months 3–6"),
    ("phase_3_scale_and_culture", "PHASE 3: RESILIENT SCALE", "Months 6–12"),
)


def _fmt(value: Optional[float]) -> str:
    return "—" if value is None else f"{value:.2f}"


def _text(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        value = "; ".join(str(x).strip() for x in value if str(x).strip())
    return str(value).strip() if has_captured_value(value) else ""


def _first_step(rec: Dict[str, Any]) -> str:
    plan = rec.get("action_plan")
    steps = plan if isinstance(plan, list) else str(plan or "").splitlines()
    step = next((s for s in steps if s), "")
    if isinstance(step, dict):
        step = step.get("detail") or step.get("step") or step.get("description") or step.get("title") or ""
    return str(step).strip().lstrip("0123456789. ")


# The small label above each title, as on the FinOps and ITSM slides.
_SECTION_LABELS = (
    ("Executive Summary", "SECURITY OVERVIEW"), ("Executive Briefing", "EXECUTIVE Q&A"), ("Maturity Overview", "BENCHMARKING"), ("Heatmap", "HEATMAP"),
    ("Self-Evaluation", "SELF-EVALUATION"), ("Maturity Journey", "MATURITY JOURNEY"), ("Maturity Trend", "MATURITY TREND"), ("Weighting Model", "WEIGHTING MODEL"),
    ("Maturity Dashboard", "MATURITY DASHBOARD"), ("Indicative Value", "VALUE MODEL"), ("Modeled Scenario", "MODELED SCENARIO"), ("Evidence Confidence", "CONFIDENCE"),
    ("Security KPIs", "KPI CORRELATION"), ("5-Dimension Scores", "5-DIMENSION ASSESSMENT"), ("5-Dimension Radar", "5-DIMENSION RADAR"), ("Cybersecurity Risk", "TOP RISKS"),
    ("Critical Security Gaps", "GAP ANALYSIS"), ("Implementation Effort", "PRIORITIZATION MATRIX"), ("Recommendations", "ACTION PLAN"), ("Roadmap", "ROADMAP"),
    ("Adoption Playbook", "ADOPTION PLAYBOOK"), ("Next Steps", "CALL TO ACTION"),
)


def _section_label(title: str, group: str) -> str:
    if title == f"{group} Evaluations":
        return f"{group.upper()} EVALUATIONS"
    return next((label for part, label in _SECTION_LABELS if part in title), "")


class _Deck:
    """One deck being built: the shared slide helpers plus what every slide needs to know."""

    def __init__(self, spec: CyberFrameworkSpec, data: Dict[str, Any], org: str, bundle: Dict[str, Any]) -> None:
        # presentation.py dispatches to this module, so it can only be imported once a deck is built.
        from process_toolkit.docgen import presentation

        self.ui, self.spec, self.data, self.org, self.bundle = presentation, spec, data, org, bundle
        self.profile, self.conf = bundle["profile"], bundle["confidence"]
        self.es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}
        self.domains = assessed_domains(self.profile)
        self.items = [p for d in self.domains for p in rated_items(d)]
        self.recs = rank_recommendations_by_profile(spec, data)
        self.findings = [f for f in (data.get("observations_and_findings") or []) if isinstance(f, dict) and has_captured_value(f)]
        self.group, self.plural = spec.group_label_singular, spec.item_label_plural
        self.prs = presentation._init_widescreen_presentation()
        self.tag = spec.display_name
        self.current, self.target, self.benchmark = (self.profile.get(k) for k in ("overall_current", "overall_target", "overall_benchmark"))

    def image(self, key: str) -> Optional[str]:
        path = self.bundle.get(key)
        return path if isinstance(path, str) and os.path.isfile(path) else None

    def slide(self, title: str, number: int) -> Tuple[Any, int, int, int, int]:
        return self.ui._add_content_slide(self.prs, title, _section_label(title, self.group) or self.tag, number)

    def card(self, slide: Any, x: int, y: int, w: int, h: int, head: str, lines: List[str], color: RGBColor,
             fill: Optional[RGBColor] = None, bullet: str = "•  ") -> Any:
        box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, int(x), int(y), int(w), int(h))
        box.adjustments[0] = 0.04
        box.fill.solid()
        box.fill.fore_color.rgb = fill or self.ui.COLOR_CARD_BG
        box.line.color.rgb = color
        tf = box.text_frame
        tf.word_wrap, tf.vertical_anchor = True, MSO_ANCHOR.TOP
        tf.margin_left = tf.margin_right = Inches(0.18)
        tf.margin_top, tf.margin_bottom = Inches(0.12), Inches(0.08)
        for i, text in enumerate([head, *lines]):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.text = text if i == 0 else f"{bullet}{text}"
            p.alignment = PP_ALIGN.LEFT
            p.font.name, p.font.bold = "Arial", i == 0
            p.font.size = Pt(11.5 if i == 0 else 10.5)
            p.font.color.rgb = color if i == 0 else self.ui.COLOR_DARK_NAVY
            p.space_before = Pt(0 if i == 0 else 4)
        return box

    def fit(self, cards: List[Any], largest: float = 12.5) -> None:
        self.ui._autofit_card_group(cards, min_body_pt=9.0, max_body_pt=largest, max_header_pt=13.0, max_fill=0.88)

    def picture(self, title: str, path: str, head: str, detail: str = "") -> Callable[[int], None]:
        """A chart filling the slide, with the point it makes in the banner underneath."""
        def draw(number: int) -> None:
            slide, x, y, w, h = self.slide(title, number)
            banner_h = Inches(0.72)
            pic = self.ui._add_contained_picture(slide, path, x, y, w, h - banner_h - Inches(0.12), center_y=True)
            banner = self.ui._add_executive_callout_banner(slide, x, y + h - banner_h, w, banner_h, head, detail)
            self.ui._add_dissolve_animations(slide, [([pic], 1500)], click_steps=[[banner]])
        return draw

    def table(self, title: str, headers: List[str], rows: List[List[str]], widths: List[float], head: str = "", detail: str = "",
              row_h: float = 0.4) -> Callable[[int], None]:
        def draw(number: int) -> None:
            slide, x, y, w, h = self.slide(title, number)
            banner_h = Inches(0.72) if head else 0
            room = h - banner_h - (Inches(0.15) if head else 0)
            columns = [int(w * share / sum(widths)) for share in widths]
            align = [PP_ALIGN.LEFT if any(len(str(r[i])) > 14 for r in rows) else PP_ALIGN.CENTER for i in range(len(headers))]
            table_shape = self.ui._add_styled_table(
                slide, x, y, w, room, headers, rows, columns, align,
                min_pt=7.0, max_pt=10.5, max_fill=0.94,
            )
            table = table_shape.table
            for c, header in enumerate(headers):
                if header in ("Severity", "Impact", "Effort"):  # here High is bad news, not a good rating
                    for r, row in enumerate(rows, start=1):
                        if str(row[c]).lower() == "high":
                            for run in table.cell(r, c).text_frame.paragraphs[0].runs:
                                run.font.color.rgb = self.ui.COLOR_RED_TEXT
            if head:
                self.ui._add_executive_callout_banner(slide, x, y + h - banner_h, w, banner_h, head, detail)
        return draw

    def cut(self, value: Any, limit: int) -> str:
        return self.ui._summarize_for_slide(_text(value), max(limit, 180)) if _text(value) else "—"

    @staticmethod
    def axis_label(value: Any, limit: int = 28) -> str:
        """The first whole words of a name: a chart axis has no room for more."""
        label = ""
        for word in _text(value).split():
            if label and len(label) + 1 + len(word) > limit:
                break
            label = f"{label} {word}".strip()
        return label.rstrip(",;:-&/ ") or "—"


def _cover(deck: _Deck) -> None:
    spec, meta = deck.spec, deck.data.get("document_metadata") if isinstance(deck.data.get("document_metadata"), dict) else {}
    cards = [("Client / Organization", deck.org)]
    for label, key in (("Lead Assessor", "assessor"), ("Date", "assessment_date"), ("Assessment Scope", "scope")):
        if has_captured_value(meta.get(key)):
            cards.append((label, deck.ui._summarize_list_like_text(str(meta[key]), max_chars=160)))
    badge = None
    if deck.current is not None:
        badge = f"{deck.profile['overall_current_maturity']}  |  {'Provisional' if has_inherited_ratings(deck.profile) else 'Weighted'} {deck.current:.2f}"
        badge += f" → Target {deck.target:.2f} of {spec.score_max:g}" if deck.target is not None else f" of {spec.score_max:g}"
        if deck.benchmark is not None:
            badge += f"  (Illustrative benchmark {deck.benchmark:.2f})"
    deck.ui._add_cover_slide(
        deck.prs, f"{deck.org} — {spec.short_name} Cybersecurity Maturity Assessment", "Capability Evaluation, Priority Risks & Remediation Roadmap",
        f"{spec.framework_version}", cards, badge, footnote=spec.trademark_notice_full,
    )


def _executive_summary(deck: _Deck, number: int) -> None:
    ui, es, spec = deck.ui, deck.es, deck.spec
    slide, x, y, w, h = deck.slide("Executive Summary & Security Baseline", number)
    kpis = []
    if deck.current is not None:
        sub = " | ".join(s for s in (f"Target {deck.target:.2f}" if deck.target is not None else "", f"Bench {deck.benchmark:.2f}" if deck.benchmark is not None else "") if s)
        kpis.append((f"{deck.profile['overall_current_maturity']} ({deck.current:.2f})", "Weighted Score (Provisional)" if has_inherited_ratings(deck.profile) else "Weighted Maturity Score", sub or spec.scale_label, ui.COLOR_PRIMARY_BLUE))
    if deck.items:
        kpis.append((f"{len(deck.items)} / {len(spec.practices)}", f"{deck.plural} Rated", f"Across {len(deck.domains)} of {len(spec.domains)} {spec.group_label_plural.lower()}", ui.COLOR_ROYAL_BLUE))
    if deck.conf.get("has_data"):
        kpis.append((f"{deck.conf['overall_confidence_pct']:.0f}%", "Evidence Confidence", f"{deck.conf['overall_confidence_label']}, {deck.conf['evidence_count']} evidence items", ui.COLOR_TEAL))
    pos = deck.bundle.get("benefit_position")
    if pos and pos.get("range_high_usd"):
        kpis.append((f"${pos['range_low_usd'] / 1e6:.1f}M–${pos['range_high_usd'] / 1e6:.1f}M", "Est. Annual Value", "Gross, unvalidated estimate", ui.COLOR_INDIGO))
    gap = Inches(0.2)
    if kpis:
        kw = int((w - gap * (len(kpis) - 1)) / len(kpis))
        for i, (value, label, sub, color) in enumerate(kpis):
            ui._add_kpi_card(slide, x + (kw + gap) * i, y, kw, Inches(1.22), value, label, sub, color)
        y, h = y + Inches(1.4), h - Inches(1.4)
    strengths, gaps = ([_text(v) for v in (es.get(k) or []) if has_captured_value(v)][:4] for k in ("key_strengths", "critical_gaps"))
    lower = [c for c in (("KEY STRENGTHS", strengths, ui.COLOR_GREEN_TEXT, ui.COLOR_GREEN_FILL), ("CRITICAL GAPS", gaps, ui.COLOR_RED_TEXT, ui.COLOR_RED_FILL)) if c[1]]
    if has_captured_value(es.get("executive_takeaway")):
        th = Inches(1.3) if lower else h
        deck.fit([deck.card(slide, x, y, w, th, "EXECUTIVE TAKEAWAY", [_text(es["executive_takeaway"])], ui.COLOR_ROYAL_BLUE, bullet="")])
        y, h = y + th + Inches(0.15), h - th - Inches(0.15)
    if lower:
        cw = int((w - gap * (len(lower) - 1)) / len(lower))
        deck.fit([deck.card(slide, x + (cw + gap) * i, y, cw, h, head, lines, color, fill) for i, (head, lines, color, fill) in enumerate(lower)])


def _dimension_bars(deck: _Deck, rows: List[Tuple[str, float, Optional[float]]]) -> Callable[[int], None]:
    def draw(number: int) -> None:
        slide, x, y, w, h = deck.slide(f"5-Dimension Scores by {deck.group}: Current vs. Target", number)
        shape = deck.ui._add_clustered_column_chart(
            slide, x, y, int(w * 0.68), h, [r[0] for r in rows], [("Current (0-20)", [r[1] for r in rows]), ("Target (0-20)", [r[2] for r in rows])],
        )
        chart = shape.chart
        axis = chart.value_axis
        axis.minimum_scale, axis.maximum_scale, axis.major_unit = 0, 20, 5
        axis.tick_labels.font.size = chart.category_axis.tick_labels.font.size = Pt(9)
        axis.major_gridlines.format.line.color.rgb = deck.ui.COLOR_CARD_BORDER
        plot = chart.plots[0]
        plot.gap_width, plot.overlap, plot.has_data_labels = 60, -5, True
        plot.data_labels.font.size, plot.data_labels.number_format, plot.data_labels.number_format_is_linked = Pt(8), "0.0", False
        for series, color in zip(plot.series, (deck.ui.COLOR_PRIMARY_BLUE, deck.ui.COLOR_TEAL)):
            series.format.fill.solid()
            series.format.fill.fore_color.rgb = color
        low, high = min(rows, key=lambda r: r[1]), max(rows, key=lambda r: r[1])
        gaps = [(r[2] - r[1], r[0]) for r in rows if r[2] is not None]
        lines = [f"Lowest: {low[0]} at {low[1]:g} of 20.", f"Highest: {high[0]} at {high[1]:g} of 20."]
        if gaps:
            lines.append(f"Average distance to target: {sum(g[0] for g in gaps) / len(gaps):.1f} points.")
        lines.append("Each area is scored 0–4 on policy, process, workforce, technical controls and verification.")
        deck.fit([deck.card(slide, x + int(w * 0.7), y, int(w * 0.3), h, "WHAT THE SCORES SHOW", lines, deck.ui.COLOR_ROYAL_BLUE)], 13.5)
    return draw


def _radar(deck: _Deck, summary: Dict[str, Any], path: str) -> Callable[[int], None]:
    def draw(number: int) -> None:
        slide, x, y, w, h = deck.slide("5-Dimension Radar & Root-Cause Bottleneck", number)
        pic = deck.ui._add_contained_picture(slide, path, x, y, int(w * 0.58), h, center_y=True)
        rx, rw = x + int(w * 0.6), int(w * 0.4)
        ranked = sorted(summary["dimensions"], key=lambda d: d["current_avg"])
        rows = [[d["dimension"], _fmt(d["current_avg"]), _fmt(d.get("target_avg")), f"{d['gap']:+.2f}" if d.get("gap") is not None else "—"] for d in ranked]
        deck.ui._add_styled_table(slide, rx, y, rw, Inches(2.7), ["Dimension (0–4)", "Current", "Target", "Gap"], rows, [int(rw * s) for s in (0.49, 0.17, 0.17, 0.17)])
        card = deck.card(slide, rx, y + Inches(3.0), rw, h - Inches(3.0), "ROOT-CAUSE BOTTLENECK", [
            f"{summary['weakest_dimension']} is the weakest dimension at {summary['weakest_avg']:.2f} of 4.",
            f"{summary['strongest_dimension']} is the strongest at {summary['strongest_avg']:.2f}.",
            "A weak dimension holds back every area that depends on it, so fixing it lifts more than one score.",
        ], deck.ui.COLOR_ROYAL_BLUE)
        deck.fit([card], 13.0)
        deck.ui._add_dissolve_animations(slide, [([pic], 1500)])
    return draw


def _roadmap(deck: _Deck, phases: Dict[str, List[str]]) -> Callable[[int], None]:
    def draw(number: int) -> None:
        ui = deck.ui
        slide, x, y, w, h = deck.slide("Phased Remediation Roadmap", number)
        shown = [p for p in _PHASES if phases.get(p[0])]
        gap = Inches(0.2)
        cw = int((w - gap * (len(shown) - 1)) / len(shown))
        cards = []
        for i, (key, title, when) in enumerate(shown):
            left, color = x + (cw + gap) * i, (ui.COLOR_PRIMARY_BLUE, ui.COLOR_TEAL, ui.COLOR_INDIGO)[i]
            arrow = slide.shapes.add_shape(MSO_SHAPE.PENTAGON, left, y, cw, Inches(0.75))
            arrow.fill.solid()
            arrow.fill.fore_color.rgb = color
            arrow.line.fill.background()
            for j, (text, size) in enumerate(((title, 12.5), (when, 10.5))):
                p = arrow.text_frame.paragraphs[0] if j == 0 else arrow.text_frame.add_paragraph()
                p.text, p.alignment = text, PP_ALIGN.CENTER
                p.font.name, p.font.size, p.font.bold, p.font.color.rgb = "Arial", Pt(size), j == 0, ui.COLOR_WHITE
            cards.append(deck.card(slide, left, y + Inches(0.9), cw, h - Inches(1.75), "WHAT HAPPENS", phases[key][:6], color))
        deck.fit(cards, 13.0)
        ui._add_executive_callout_banner(
            slide, x, y + h - Inches(0.7), w, Inches(0.7), "Timings are planning assumptions",
            "Confirm them against change approval, procurement lead times and maintenance windows before committing to dates.",
        )
    return draw


def _card_columns(deck: _Deck, title: str, cards: List[Tuple[str, List[str]]], columns: int) -> Callable[[int], None]:
    def draw(number: int) -> None:
        slide, x, y, w, h = deck.slide(title, number)
        colors = (deck.ui.COLOR_ROYAL_BLUE, deck.ui.COLOR_TEAL, deck.ui.COLOR_INDIGO, deck.ui.COLOR_PRIMARY_BLUE)
        cols = min(columns, len(cards))
        rows, gap = -(-len(cards) // cols), Inches(0.2)
        cw, ch = int((w - gap * (cols - 1)) / cols), int((h - gap * (rows - 1)) / rows)
        drawn = [
            deck.card(slide, x + (i % cols) * (cw + gap), y + (i // cols) * (ch + gap), cw, ch, head, lines, colors[i % len(colors)], bullet="•  " if len(lines) > 1 else "")
            for i, (head, lines) in enumerate(cards)
        ]
        deck.fit(drawn, 14.0)
    return draw


def _content(deck: _Deck) -> List[Tuple[str, Callable[[int], None]]]:
    """(agenda entry, builder) for every slide the captured data supports, in the ITSM deck's order."""
    spec, data, profile, es = deck.spec, deck.data, deck.profile, deck.es
    slides: List[Tuple[str, Callable[[int], None]]] = []
    lowest = min(deck.domains, key=lambda d: d["current_score"]) if deck.domains else None
    highest = max(deck.domains, key=lambda d: d["current_score"]) if deck.domains else None

    def picture(entry: str, path: Optional[str], head: str, detail: str = "") -> None:
        if path:
            slides.append((entry, deck.picture(entry, path, head, detail)))

    if deck.current is not None or any(has_captured_value(es.get(k)) for k in ("executive_takeaway", "key_strengths", "critical_gaps")):
        slides.append(("Executive Summary & Security Baseline", lambda n: _executive_summary(deck, n)))
    qa = build_executive_top_10_qa(spec, data, profile, deck.conf)
    if len(qa) >= 3:
        title = f"Executive Briefing: Top {len(qa)} Questions"
        slides.append((title, deck.table(title, ["#", "Question", "Answer"], [[str(q["num"]), q["question"], deck.cut(q["answer"], 230)] for q in qa], [0.4, 4.0, 7.3], row_h=0.48)))
    if lowest and highest:
        picture(f"{spec.short_name} Maturity Overview", deck.image("executive_overview"),
                f"Strongest: {highest['display_name']} ({highest['current_score']:.2f}). Weakest: {lowest['display_name']} ({lowest['current_score']:.2f}).",
                (f"Overall {_fmt(deck.current)} against a 12-month target of {_fmt(deck.target)}." if deck.target is not None else "") + " The benchmark is illustrative, not a measured industry average.")
    if len(deck.items) >= 4:
        red = sum(rag(spec, p["current_score"]) == rag(spec, spec.heatmap_red_max - 0.01) for p in deck.items)
        picture(f"{spec.item_label_singular} Maturity Heatmap", deck.image("practice_heatmap"),
                f"{red} of {len(deck.items)} {spec.items_text} are in the red band, below {spec.heatmap_red_max:g}.",
                "Asterisked ratings are carried from the wider area and need assessing on their own." if has_inherited_ratings(profile) else "Each tile is a rating assessed on its own.")
    evaluated = [d for d in profile["domains"] if d.get("practice_evaluation")]
    if evaluated:
        rows = [
            [f"{d['display_name']} ({d['code']})", f"{e['answered']} of {e['total']}", *(str(n) for n in e["counts"].values()), *(((e["level_label"] or "—"), str(len(e["gaps"])) if e["level"] is not None else "—") if spec.cumulative_levels else (f"{e['performed']} of {e['answered']}", str(len(e["gaps"]))))]
            for d in evaluated for e in [d["practice_evaluation"]]
        ]
        levels = spec.cumulative_levels
        slides.append((spec.self_evaluation_title, deck.table(
            spec.self_evaluation_title, [deck.group, "Answered", "Fully", "Largely", "Partially", "Not", *(("Level reached", "Gaps to next level") if levels else ("Fully or Largely", "Still to do"))], rows,
            [4.2, 1.3, 0.9, 0.9, 1.0, 0.8, 1.3, 1.6], "A level is reached only when every practice up to it is Fully or Largely Implemented" if levels
            else f"A {spec.item_text} is rated from its {spec.sub_practice_label_plural.lower()} once all of them are answered",
            "Levels can therefore be lower than the weighted scores. The report lists the practices that hold each area back." if levels
            else f"The rating is the average response, this utility's own method: {spec.short_name} sets no rule for it.", row_h=0.4)))
    if len(deck.items) >= 4 and deck.target is not None:
        future = longer_term_score(profile)
        picture("Maturity Journey", deck.image("maturity_journey"), f"The 12-month plan moves the overall score from {_fmt(deck.current)} to {_fmt(deck.target)}.",
                f"The longer-term aspiration is {future:.2f}." if future is not None else "")
    history = extract_maturity_history(spec, data, profile)
    if history:
        past = [h for h in history if h["status"] not in ("target", "vision", "projected")]
        change = f"Overall maturity moved from {past[0]['overall_score']:.2f} ({past[0]['period']}) to {past[-1]['overall_score']:.2f} ({past[-1]['period']})." if len(past) > 1 else "Maturity by assessment period."
        picture("Maturity Trend", deck.image("maturity_trend"), change, "Dashed periods are plans, not results.")
    if deck.domains:
        top = max(deck.domains, key=lambda d: d["weight"])
        weights = profile.get("weights") or {}
        picture("Scoring & Weighting Model", deck.image("weighting_model"),
                f"Active profile: {str(weights.get('preset') or 'default').replace('_', ' ').title()}. Heaviest {deck.group.lower()}: {top['display_name']}.",
                "Weights are normalized to 100% across what was assessed.")
    pages = [p for p in (deck.bundle.get("dashboard_wide") or []) if os.path.isfile(p)]
    for n, page in enumerate(pages, start=1):
        picture("Maturity Dashboard" + (f" ({n} of {len(pages)})" if len(pages) > 1 else ""), page, f"Current and target rating of every assessed {spec.item_text}",
                "Blue is current, green is target, and the dark needle on each gauge is the illustrative benchmark.")
    pos = deck.bundle.get("benefit_position")
    if pos:
        overlap = pos.get("overlapping_recommendation_ids") or []
        picture("Indicative Value by Recommendation", deck.image("benefits_by_recommendation"), "Gross, unvalidated estimates of reduced risk and released capacity",
                f"The total will be lower where benefits overlap ({', '.join(overlap)})." if overlap else "Validate these before using them in a business case.")
    picture("12-Month Modeled Scenario", deck.image("impact_scenario"), "A formula-based what-if, separate from the assessor's estimate",
            "It uses the captured KPIs, spend and risk exposure. The two figures will not match, and neither is validated.")
    captured = data.get(spec.domains_key) if isinstance(data.get(spec.domains_key), dict) else {}
    if deck.domains:
        total_w = sum(float(d.get("weight") or 0.0) for d in deck.domains)
        rows = []
        for d in deck.domains:
            detail = captured.get(d["key"]) if isinstance(captured.get(d["key"]), dict) else {}
            finding = detail.get("findings")
            finding = finding[0] if isinstance(finding, list) and finding else finding
            rec = next((r for r in deck.recs if find_domain(spec, r.get("domain")) == d["key"]), None)
            disp_w = (float(d["weight"]) * 100.0 / total_w) if total_w > 0 else float(d["weight"])
            rows.append([d["display_name"], f"{disp_w:.0f}%", f"{d['current_score']:.2f} ({d['current_maturity']})", _fmt(d.get("target_score")), deck.cut(finding, 105), deck.cut((rec or {}).get("title"), 80)])
        slides.append((f"{deck.group} Evaluations", deck.table(f"{deck.group} Evaluations", [deck.group, "Weight", "Current", "Target", "What We Found", "Priority Action"], rows, [2.5, 0.7, 1.2, 0.7, 3.9, 2.9], row_h=0.5)))
    if deck.conf.get("has_data"):
        low = extract_low_confidence_items(profile)
        picture("Evidence Confidence", deck.image("confidence_summary"), f"Overall evidence confidence is {deck.conf['overall_confidence_pct']:.0f}% ({deck.conf['overall_confidence_label']}).",
                f"Verify {len(low)} low-confidence ratings before committing Phase 2 spend." if low else "This rates the evidence collected, not how mature each area is.")
    slides.append((
        "Assessment Confidence, Assumptions & Evidence Gaps",
        lambda n: deck.ui._add_confidence_assumptions_gaps_slide(deck.prs, spec.schema_type, data, n, "CONFIDENCE & ASSUMPTIONS"),
    ))
    corr = correlate_capability_vs_performance(spec, data, profile)
    if corr:
        flags = [c for c in corr if c["classification"] in ("Fragile Heroics", "Paper Compliance / Execution Lag")]
        rows = [[deck.cut(c["kpi_label"], 58), str(c["kpi_value"]), c["kpi_status"], c["practice_id"], _fmt(c["capability_score"]), c["classification"]] for c in corr[:11]]
        slides.append(("Security KPIs vs. Capability Maturity", deck.table(
            "Security KPIs vs. Capability Maturity", ["Security KPI", "Observed", "KPI Status", spec.item_label_singular, "Capability", "What It Suggests"], rows, [4.2, 1.0, 1.4, 1.6, 1.0, 2.8],
            f"{len(flags)} KPI{'s' if len(flags) != 1 else ''} out of step with capability: {', '.join(f['kpi_label'] for f in flags[:2])}" if flags else "KPIs and capability maturity point the same way",
            "Fragile Heroics: good results from individual effort. Paper Compliance: a documented control that is not delivering.", row_h=0.37)))
    names = {k: d.short_name.split(" (")[0] for d in spec.domains for k in (d.key, d.code, d.display_name)}
    bars = []
    for rec in (data.get("dimension_assessments") or []):
        if isinstance(rec, dict):
            scored = extract_dimension_scores_0_to_20(rec, spec.item_name_field)
            if scored["current_total"] is not None:
                area = str(rec.get("domain") or rec.get("function") or "")
                bars.append((names.get(area, deck.axis_label(scored["practice"])) if scored["practice"] == "Item" or area in names else deck.axis_label(scored["practice"]), scored["current_total"], scored["target_total"]))
    if bars:
        slides.append((f"5-Dimension Scores by {deck.group}", _dimension_bars(deck, bars[:12])))
    summary = summarize_dimension_bottlenecks(spec, data)
    if summary.get("has_data") and deck.image("dimension_radar"):
        slides.append(("5-Dimension Radar & Root-Cause Bottleneck", _radar(deck, summary, deck.image("dimension_radar"))))
    risks = extract_top_risks(spec, data, limit=5)
    if risks:
        title = f"Top {len(risks)} Cybersecurity Risks" if len(risks) > 1 else "Top Cybersecurity Risk"
        rows = [[str(r.get("id") or f"R{n}"), _text(r.get("severity")) or "—", deck.cut(r.get("title"), 110), deck.cut(r.get("impact"), 110), deck.cut(r.get("mitigation"), 170)] for n, r in enumerate(risks, 1)]
        slides.append((title, deck.table(title, ["ID", "Severity", "Risk", "Impact", "Mitigation"], rows, [0.6, 1.0, 3.6, 1.6, 4.9], "Mitigations map to the prioritized recommendations", "Each risk needs an accountable owner and a review date.", row_h=0.72)))
    if deck.findings:
        slides.append(("Critical Security Gaps & Findings", lambda n: deck.ui._render_finding_cards(*deck.slide("Critical Security Gaps & Findings", n)[:4], deck.findings)))
    if deck.recs:
        first = deck.recs[0]
        picture("Risk Reduction vs. Implementation Effort", deck.image("roi_matrix"), f"Start with {first.get('id') or 'the first recommendation'}: {deck.cut(first.get('title'), 120)}",
                "Position reflects priority, effort and estimated value. Values are gross and unvalidated.")
        rows = [[str(r.get("id") or r.get("recommendation_id") or ""), _text(r.get("priority")) or "—", deck.cut(r.get("title"), 105), _text(r.get("effort")) or "—", _text(r.get("horizon")) or "—",
                 deck.cut(r.get("owner"), 40), deck.cut(r.get("operational_impact") or r.get("financial_impact"), 135)] for r in deck.recs[:8]]
        slides.append(("Prioritized Remediation Recommendations", deck.table("Prioritized Remediation Recommendations", ["ID", "Priority", "Recommendation", "Effort", "Timeframe", "Owner", "Expected Result"], rows, [0.8, 0.8, 3.4, 0.8, 1.2, 1.7, 3.6], row_h=0.62)))
    phases = get_captured_roadmap_phases(data)
    if any(phases.get(p[0]) for p in _PHASES):
        slides.append(("Phased Remediation Roadmap", _roadmap(deck, phases)))
    playbook = data.get("adoption_playbook")
    if has_captured_adoption_playbook(data) and isinstance(playbook, dict):
        cards = [(str(k).replace("_", " ").upper(), [str(x) for x in v] if isinstance(v, list) else [_text(v)]) for k, v in playbook.items() if has_captured_value(v)]
        if all(len(lines) == 1 for _, lines in cards):
            slides.append(("Adoption Playbook & Operating Model", deck.table("Adoption Playbook & Operating Model", ["Area", "What Was Agreed"], [[" ".join(w if w == "OCM" else w.capitalize() for w in head.split()), lines[0]] for head, lines in cards], [3.0, 8.7], row_h=0.7)))
        else:
            slides.append(("Adoption Playbook & Operating Model", _card_columns(deck, "Adoption Playbook & Operating Model", cards[:6], 2 if len(cards) in (2, 4) else 3)))
    if deck.recs:
        cards = []
        for r in deck.recs[:4]:
            lines = [line for line in (f"First step: {_first_step(r)}" if _first_step(r) else "", f"Owner: {_text(r.get('owner')) or 'to be assigned'}",
                                       f"Success measure: {_text(r.get('success_measure')) or 'to be agreed'}", f"Timeframe: {_text(r.get('horizon'))}" if _text(r.get("horizon")) else "") if line]
            cards.append((f"{r.get('id') or ''}  {deck.cut(r.get('title'), 90)}".strip(), lines))
        slides.append(("Governance & Immediate Next Steps", _card_columns(deck, "Governance & Immediate Next Steps", cards, 2)))
    return slides


def _summary(deck: _Deck, number: int) -> None:
    spec, points = deck.spec, []
    if deck.domains:
        lowest = min(deck.domains, key=lambda d: d["current_score"])
        points.append(f"Largest gap: {lowest['display_name']} at {lowest['current_score']:.2f} of {spec.score_max:g}.")
    if deck.recs:
        points.append("First actions: " + "; ".join(deck.cut(r.get("title"), 110) for r in deck.recs[:2]) + ".")
    if deck.conf.get("has_data"):
        points.append(f"Evidence confidence is {deck.conf['overall_confidence_pct']:.0f}% ({deck.conf['overall_confidence_label']}).")
    if deck.bundle.get("benefit_position"):
        points.append("Value estimates are gross and unvalidated. Confirm them before approving a business case.")
    points.append("Next: confirm owners, agree success measures, and schedule the first phase.")
    headline = f"{deck.org} is at {deck.profile['overall_current_maturity']} ({deck.current:.2f} of {spec.score_max:g})" if deck.current is not None else f"{deck.org}: {spec.short_name} assessment"
    if deck.current is not None and deck.target is not None:
        headline += f", with a 12-month target of {deck.target:.2f}."
    deck.ui._add_summary_qa_slide(deck.prs, headline, points, deck.tag, number)


def generate_cyber_deck(
    spec: CyberFrameworkSpec,
    data: Dict[str, Any],
    process_name: Optional[str] = None,
    output_path: Optional[str] = None,
) -> str:
    """Generates the 16:9 executive deck (.pptx) for a C2M2 or NIST CSF 2.0 assessment.
    Slides with nothing captured behind them are left out, and the agenda lists what remains."""
    label = f"{spec.display_name} executive deck"
    validate_critical_data(spec, data, artifact_label=label)
    data = enforce_consistency_gate(spec, data, artifact_label=label, strict=True, auto_sync=True)["data"]
    org = get_captured_organization_name(data) or process_name or spec.short_name
    safe_org = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in org).strip("_") or spec.schema_type
    out_file = output_path or paths.output_path(f"{safe_org}_{spec.short_name.replace(' ', '_')}_Executive_Deck.pptx")
    os.makedirs(os.path.dirname(os.path.abspath(out_file)), exist_ok=True)

    deck = _Deck(spec, data, org, generate_chart_bundle(spec, data))
    slides = [*_content(deck), ("Summary, Conclusion & Q&A", lambda n: _summary(deck, n))]
    _cover(deck)
    deck.ui._add_agenda_slide(deck.prs, [title for title, _ in slides], deck.tag, 2)
    for number, (_, draw) in enumerate(slides, start=3):
        draw(number)
    deck.ui._apply_deck_footer(deck.prs, f"{org}  |  {spec.trademark_notice_short}")
    deck.prs.save(out_file)
    return os.path.abspath(out_file)
