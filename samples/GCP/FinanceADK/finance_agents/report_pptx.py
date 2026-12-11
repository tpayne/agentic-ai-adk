# report_pptx.py
"""
Executive-summary PowerPoint for a risk-level portfolio (output of recommend_portfolio).

Slides: title · recommendation at a glance · why · holdings (and why each) · allocation ·
track record · risk assessment · projections · key risks & method · next steps.
Charts are native PowerPoint charts (editable, data behind them), every slide has speaker
notes, and all numbers come from the recommendation result — nothing is generated here.

Usage: ``build_executive_summary(result) -> bytes`` (a .pptx file).
"""
from __future__ import annotations

import io
import math
from datetime import date
from typing import Any, Dict, List, Optional, Sequence

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

# ----------------------------------------------------------------------------- design
TEAL = RGBColor(0x0F, 0x76, 0x6E)        # dominant (matches the web client accent)
TEAL_DARK = RGBColor(0x0B, 0x3B, 0x38)   # title / closing backgrounds
MINT = RGBColor(0xCC, 0xFB, 0xF1)
CARD = RGBColor(0xF1, 0xF5, 0xF4)
AMBER = RGBColor(0xD9, 0x77, 0x06)       # single sharp accent
INK = RGBColor(0x1F, 0x29, 0x37)
MUTED = RGBColor(0x5B, 0x64, 0x70)
GRID = RGBColor(0xE2, 0xE8, 0xE6)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
INDEX_GREY = RGBColor(0x94, 0xA3, 0xB8)
RATING = {"Low": RGBColor(0x15, 0x80, 0x3D), "Moderate": RGBColor(0xB4, 0x53, 0x09),
          "High": RGBColor(0xB9, 0x1C, 0x1C), "n/a": MUTED}
HEAD, BODY = "Cambria", "Calibri"
W, H = Inches(13.333), Inches(7.5)
MARGIN = Inches(0.6)


def _pct(x: Optional[float], dp: int = 1, signed: bool = False) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    return f"{x * 100:+.{dp}f}%" if signed else f"{x * 100:.{dp}f}%"


def _num(x: Optional[float], dp: int = 2) -> str:
    return "—" if x is None else f"{x:.{dp}f}"


def _money(cur: str, v: Optional[float]) -> str:
    return "—" if v is None else f"{cur}{v:,.0f}"


# ----------------------------------------------------------------------------- primitives
def _text(slide, x, y, w, h, runs, *, size=14, color=INK, bold=False, font=BODY, align=PP_ALIGN.LEFT,
          anchor=MSO_ANCHOR.TOP, name=None, line_spacing=None):
    """Add a text box. `runs` is a str, or a list of paragraphs, each a str or list of (text, opts)."""
    tb = slide.shapes.add_textbox(x, y, w, h)
    if name:
        tb.name = name
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    paras = runs if isinstance(runs, list) else [runs]
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        if line_spacing:
            p.line_spacing = line_spacing
        for text, opts in ([(para, {})] if isinstance(para, str) else para):
            r = p.add_run()
            r.text = text
            f = r.font
            f.name = opts.get("font", font)
            f.size = Pt(opts.get("size", size))
            f.bold = opts.get("bold", bold)
            f.italic = opts.get("italic", False)
            f.color.rgb = opts.get("color", color)
        if isinstance(para, list) and para and para[0][1].get("space_after"):
            p.space_after = Pt(para[0][1]["space_after"])
    return tb


def _box(slide, x, y, w, h, fill=CARD, shape=MSO_SHAPE.ROUNDED_RECTANGLE, name=None, radius=0.06):
    s = slide.shapes.add_shape(shape, x, y, w, h)
    s.fill.solid()
    s.fill.fore_color.rgb = fill
    s.line.fill.background()
    s.shadow.inherit = False
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = radius
    if name:
        s.name = name
    return s


def _chip(slide, x, y, text, color, *, w=Inches(1.9), fill=WHITE, size=12):
    b = _box(slide, x, y, w, Inches(0.38), fill=fill, radius=0.5)
    tf = b.text_frame
    tf.margin_left = tf.margin_right = Inches(0.08)
    tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = text
    r.font.size, r.font.bold, r.font.name = Pt(size), True, BODY
    r.font.color.rgb = color
    return b


def _bg(slide, color):
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color


class Deck:
    def __init__(self, result: Dict[str, Any]):
        self.r = result
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = W, H
        self.blank = self.prs.slide_layouts[6]
        self.footer = (f"{result['display_name']} · {result['risk_level'].capitalize()}-risk portfolio · "
                       f"Executive summary · Educational analysis, not financial advice")
        self.n = 0

    def slide(self, title: Optional[str] = None, kicker: Optional[str] = None, dark: bool = False):
        s = self.prs.slides.add_slide(self.blank)
        self.n += 1
        _bg(s, TEAL_DARK if dark else WHITE)
        if title:
            _text(s, MARGIN, Inches(0.45), W - 2 * MARGIN, Inches(0.75), title, size=32, bold=True,
                  font=HEAD, color=WHITE if dark else INK, name="Title")
        if kicker:
            _text(s, MARGIN, Inches(1.2), W - 2 * MARGIN, Inches(0.4), kicker, size=15,
                  color=MINT if dark else MUTED, name="Subtitle")
        if not dark:
            _text(s, MARGIN, H - Inches(0.45), Inches(10.5), Inches(0.3), self.footer, size=10, color=MUTED,
                  name="Footer")
            _text(s, W - MARGIN - Inches(1), H - Inches(0.45), Inches(1), Inches(0.3), str(self.n), size=10,
                  color=MUTED, align=PP_ALIGN.RIGHT, name="Slide number")
        return s

    def save(self) -> bytes:
        buf = io.BytesIO()
        self.prs.save(buf)
        return buf.getvalue()


# ----------------------------------------------------------------------------- charts
def _style_chart(chart, *, legend: bool, size=12, pct_axis: bool = False, money_axis: Optional[str] = None,
                 number_format: Optional[str] = None):
    chart.font.size = Pt(size)
    chart.font.name = BODY
    chart.font.color.rgb = MUTED
    chart.has_title = False
    chart.has_legend = legend
    if legend:
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
        chart.legend.font.size = Pt(size)
    try:
        va = chart.value_axis
        va.has_major_gridlines = True
        va.major_gridlines.format.line.color.rgb = GRID
        va.format.line.fill.background()
        va.tick_labels.font.size = Pt(size)
        fmt = number_format or ("0%" if pct_axis else (f'"{money_axis}"#,##0' if money_axis else None))
        if fmt:
            va.tick_labels.number_format = fmt
            va.tick_labels.number_format_is_linked = False
        ca = chart.category_axis
        ca.tick_labels.font.size = Pt(size)
        ca.format.line.color.rgb = GRID
        ca.has_major_gridlines = False
    except (ValueError, AttributeError):  # e.g. doughnut charts have no axes
        pass


def _date_axis(chart, months: int):
    """Label a date category axis every `months` months (python-pptx has no API for this)."""
    ax = chart._chartSpace.find(".//" + qn("c:dateAx"))
    if ax is None:
        return
    for tag in ("c:baseTimeUnit", "c:majorUnit", "c:majorTimeUnit"):
        old = ax.find(qn(tag))
        if old is not None:
            ax.remove(old)
    # schema order after c:lblOffset: baseTimeUnit, majorUnit, majorTimeUnit, minorUnit, ...
    anchor = ax.find(qn("c:lblOffset"))
    idx = list(ax).index(anchor) + 1 if anchor is not None else len(ax)
    for k, (tag, val) in enumerate((("c:baseTimeUnit", "days"), ("c:majorUnit", str(months)),
                                     ("c:majorTimeUnit", "months"))):
        el = etree.Element(qn(tag))
        el.set("val", val)
        ax.insert(idx + k, el)


def _series_colors(chart, colors: Sequence[RGBColor], *, line: bool, widths: Sequence[float] = (),
                   dashes: Sequence[Optional[str]] = ()):
    for i, s in enumerate(chart.plots[0].series):
        c = colors[i % len(colors)]
        if line:
            s.format.line.color.rgb = c
            s.format.line.width = Pt(widths[i] if i < len(widths) else 2.25)
            s.smooth = False
            if i < len(dashes) and dashes[i]:
                s.format.line.dash_style = dashes[i]
            s.marker.style = None
            from pptx.enum.chart import XL_MARKER_STYLE
            s.marker.style = XL_MARKER_STYLE.NONE
        else:
            s.format.fill.solid()
            s.format.fill.fore_color.rgb = c


# ----------------------------------------------------------------------------- slides
def _title_slide(d: Deck):
    r = d.r
    s = d.slide(dark=True)
    _text(s, MARGIN, Inches(1.5), Inches(11), Inches(0.4), "EXECUTIVE SUMMARY", size=14, bold=True, color=AMBER)
    _text(s, MARGIN, Inches(2.0), Inches(12), Inches(1.6),
          f"{r['display_name']}: {r['risk_level']}-risk portfolio recommendation", size=44, bold=True,
          font=HEAD, color=WHITE, name="Title")
    _text(s, MARGIN, Inches(3.75), Inches(11.5), Inches(1.0), r["why"]["headline"], size=18, color=MINT,
          name="Subtitle")
    meta = (f"{date.today():%d %B %Y}   ·   {len(r['holdings'])} holdings   ·   {r['period']} look-back   ·   "
            f"{r['weighting'].replace('_', ' ')} weighting")
    _text(s, MARGIN, Inches(5.2), Inches(11.5), Inches(0.4), meta, size=14, color=WHITE)
    status = r["review"]["review_status"]
    _chip(s, MARGIN, Inches(5.8), f"QA: {status}", RATING["Low"] if status == "Accepted" else RATING["Moderate"])
    _chip(s, MARGIN + Inches(2.05), Inches(5.8), f"Overall risk: {r['risk_assessment']['overall_rating']}",
          RATING.get(r["risk_assessment"]["overall_rating"], MUTED), w=Inches(2.4))
    _text(s, MARGIN, H - Inches(0.75), Inches(12), Inches(0.4),
          "Educational analysis generated from public market data (Yahoo Finance). Not financial advice.",
          size=11, color=MINT)
    s.notes_slide.notes_text_frame.text = (
        f"This deck summarises a {r['risk_label'].lower()} portfolio built from the {r['display_name']}. "
        f"{r['why']['headline']} The QA check status is {status}.")


def _glance_slide(d: Deck):
    r = d.r
    p, b, pj = r["portfolio_stats"], r["benchmark_stats"], r["projections"]
    s = d.slide("The recommendation at a glance", r["strategy"])
    cards = [
        ("Expected return (CAPM)", _pct(pj.get("expected_return")), f"Index: {_pct(pj.get('benchmark_expected_return'))} a year"),
        ("Volatility", _pct(p.get("annualized_volatility")), f"Index: {_pct(b.get('annualized_volatility'))}"),
        ("Beta vs index", _num(p.get("beta")), "Index: 1.00"),
        ("Worst fall (back-test)", _pct(p.get("max_drawdown")), f"Index: {_pct(b.get('max_drawdown'))}"),
    ]
    cw, gap, y = Inches(2.85), Inches(0.25), Inches(1.95)
    for i, (label, val, sub) in enumerate(cards):
        x = MARGIN + i * (cw + gap)
        _box(s, x, y, cw, Inches(2.1), name=f"Stat card {i + 1}")
        _text(s, x + Inches(0.25), y + Inches(0.2), cw - Inches(0.5), Inches(0.4), label, size=14, color=MUTED, bold=True)
        _text(s, x + Inches(0.25), y + Inches(0.6), cw - Inches(0.5), Inches(0.9), val, size=40, bold=True,
              color=TEAL, font=HEAD)
        _text(s, x + Inches(0.25), y + Inches(1.55), cw - Inches(0.5), Inches(0.4), sub, size=13, color=MUTED)
    by = Inches(4.4)
    _box(s, MARGIN, by, W - 2 * MARGIN, Inches(2.2), fill=MINT, name="Bottom line")
    _text(s, MARGIN + Inches(0.3), by + Inches(0.25), Inches(2.5), Inches(0.4), "Bottom line", size=16, bold=True,
          color=TEAL_DARK, font=HEAD)
    reasons = r["why"]["reasons"][:3]
    paras = [[(f"{x['title']}: ", {"bold": True, "color": TEAL_DARK, "space_after": 6}), (x["text"], {"color": INK})]
             for x in reasons]
    _text(s, MARGIN + Inches(0.3), by + Inches(0.7), W - 2 * MARGIN - Inches(0.6), Inches(1.45), paras, size=14)
    s.notes_slide.notes_text_frame.text = (
        "Expected return uses CAPM (risk-free rate plus beta times an equity risk premium), not the back-test, "
        f"which is in-sample. {pj.get('method', '')}")


def _why_slide(d: Deck):
    r = d.r
    s = d.slide("Why this portfolio", "Every reason below is computed from the same data the selection used")
    reasons = r["why"]["reasons"][:6]
    y0, step = Inches(1.75), Inches(5.05) / max(len(reasons), 1)
    for i, x in enumerate(reasons):
        y = y0 + i * step
        c = _box(s, MARGIN, y + Inches(0.02), Inches(0.46), Inches(0.46), fill=TEAL, shape=MSO_SHAPE.OVAL,
                 name=f"Reason {i + 1} marker")
        tf = c.text_frame
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        run = p.add_run()
        run.text = str(i + 1)
        run.font.size, run.font.bold, run.font.color.rgb, run.font.name = Pt(16), True, WHITE, BODY
        _text(s, MARGIN + Inches(0.65), y, Inches(7.0), step - Inches(0.05),
              [[(x["title"], {"bold": True, "size": 15, "color": INK})], [(x["text"], {"size": 13, "color": MUTED})]])
    cov = r["coverage"]
    cd = CategoryChartData()
    steps = [("Analysed", cov.get("with_sufficient_history")), ("Positive returns", cov.get("positive_returns")),
             ("In beta band", cov.get("in_beta_band"))]
    if cov.get("eligible") != cov.get("in_beta_band"):
        steps.append(("Below vol. cap", cov.get("eligible")))
    steps.append(("Selected", len(r["holdings"])))
    steps = [(k, v) for k, v in steps if v is not None]
    cd.categories = [k for k, _ in steps]
    cd.add_series("Stocks", [v for _, v in steps])
    x0, fw = Inches(8.55), Inches(4.18)
    _text(s, x0, Inches(1.85), fw, Inches(0.4), "Selection funnel", size=16, bold=True, font=HEAD)
    gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, x0, Inches(2.3), fw, Inches(3.6), cd)
    gf.name = "Selection funnel chart"
    ch = gf.chart
    _style_chart(ch, legend=False, number_format="0")
    ch.category_axis.reverse_order = True
    ch.value_axis.visible = False
    ch.value_axis.has_major_gridlines = False
    _series_colors(ch, [TEAL], line=False)
    plot = ch.plots[0]
    plot.gap_width = 60
    plot.has_data_labels = True
    plot.data_labels.font.size = Pt(13)
    plot.data_labels.font.color.rgb = INK
    plot.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
    _text(s, x0, Inches(6.0), fw, Inches(0.6),
          f"{cov['with_sufficient_history']} {r['display_name']} constituents screened; "
          f"fundamentals checked for {cov['fundamentals_checked']}.", size=12, color=MUTED)
    s.notes_slide.notes_text_frame.text = " ".join(f"{i + 1}. {x['title']}: {x['text']}" for i, x in enumerate(reasons))


def _holdings_slides(d: Deck):
    r = d.r
    rows = r["holdings"]
    per = 12
    for part in range(0, len(rows), per):
        chunk = rows[part:part + per]
        title = "What we hold, and why" + (" (continued)" if part else "")
        s = d.slide(title, f"Sorted by weight · {r['weighting'].replace('_', ' ')} weighting · "
                           "returns and volatility over the look-back")
        cols = ["Holding", "Weight", "Beta", "Return", "Volatility", "Sharpe", "Why it is in the portfolio"]
        widths = [1.55, 0.8, 0.62, 0.8, 0.95, 0.72, 6.69]
        tbl_h = Inches(0.36) * (len(chunk) + 1)
        gf = s.shapes.add_table(len(chunk) + 1, len(cols), MARGIN, Inches(1.65), Inches(sum(widths)), tbl_h)
        gf.name = "Holdings table"
        t = gf.table
        for i, wd in enumerate(widths):
            t.columns[i].width = Inches(wd)
        for j, c in enumerate(cols):
            _cell(t.cell(0, j), c, bold=True, color=WHITE, fill=TEAL, align=PP_ALIGN.LEFT if j in (0, 6) else PP_ALIGN.RIGHT)
        for i, h in enumerate(chunk, start=1):
            fill = CARD if i % 2 == 0 else WHITE
            name = h["symbol"] + (f"\n{h['sector']}" if h.get("sector") else "")
            vals = [name, _pct(h["weight"]), _num(h["beta"]), _pct(h["annualized_return"], 0),
                    _pct(h["annualized_volatility"], 0), _num(h["sharpe_ratio"]), _short_why(h["why"])]
            for j, v in enumerate(vals):
                _cell(t.cell(i, j), v, fill=fill, size=10.5 if j in (0, 6) else 12, tight=True,
                      align=PP_ALIGN.LEFT if j in (0, 6) else PP_ALIGN.RIGHT, bold=(j == 0))
        s.notes_slide.notes_text_frame.text = "\n".join(f"{h['symbol']}: {h['why']}" for h in chunk)


def _short_why(why: str) -> str:
    """Drop the trailing weight clause (the weight has its own column) to keep rows short."""
    parts = [p.strip() for p in why.rstrip(".").split(";")]
    keep = [p for p in parts if "weight" not in p]
    text = "; ".join(keep) + "."
    return text if len(text) <= 230 else text[:227].rsplit(" ", 1)[0] + "…"   # max 2 lines per row


def _cell(cell, text, *, bold=False, color=INK, fill=WHITE, size=12, align=PP_ALIGN.LEFT, tight=False):
    cell.fill.solid()
    cell.fill.fore_color.rgb = fill
    cell.margin_left = cell.margin_right = Inches(0.08)
    cell.margin_top = cell.margin_bottom = Inches(0.01 if tight else 0.03)
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf = cell.text_frame
    tf.word_wrap = True
    lines = str(text).split("\n")
    for k, line in enumerate(lines):
        p = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
        p.alignment = align
        r = p.add_run()
        r.text = line
        r.font.size = Pt(size if k == 0 else max(9, size - 2))
        r.font.bold = bold if k == 0 else False
        r.font.name = BODY
        r.font.color.rgb = color if k == 0 else MUTED


def _allocation_slide(d: Deck):
    r = d.r
    s = d.slide("Where the money goes", "Position weights and sector mix")
    hs = r["holdings"]
    cd = CategoryChartData()
    cd.categories = [h["symbol"] for h in hs]
    cd.add_series("Weight", [h["weight"] for h in hs])
    _text(s, MARGIN, Inches(1.8), Inches(6), Inches(0.4), "Weight by holding", size=16, bold=True, font=HEAD)
    gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, MARGIN, Inches(2.25), Inches(6.0), Inches(4.5), cd)
    gf.name = "Weights chart"
    ch = gf.chart
    _style_chart(ch, legend=False, pct_axis=True, size=11)
    ch.category_axis.reverse_order = True
    ch.value_axis.visible = False
    ch.value_axis.has_major_gridlines = False
    _series_colors(ch, [TEAL], line=False)
    pl = ch.plots[0]
    pl.gap_width = 45
    pl.has_data_labels = True
    pl.data_labels.number_format = "0.0%"
    pl.data_labels.number_format_is_linked = False
    pl.data_labels.font.size = Pt(11)
    pl.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END

    sec = r["risk_assessment"].get("sector_weights") or {}
    x0 = Inches(7.0)
    _text(s, x0, Inches(1.8), Inches(5.7), Inches(0.4), "Sector mix", size=16, bold=True, font=HEAD)
    if sec and list(sec) != ["Unclassified"]:
        cd2 = CategoryChartData()
        cd2.categories = list(sec)
        cd2.add_series("Sector weight", list(sec.values()))
        gf2 = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, x0, Inches(2.25), Inches(5.7), Inches(4.5), cd2)
        gf2.name = "Sector chart"
        c2 = gf2.chart
        _style_chart(c2, legend=False, pct_axis=True, size=11)
        c2.category_axis.reverse_order = True
        c2.value_axis.visible = False
        c2.value_axis.has_major_gridlines = False
        _series_colors(c2, [AMBER], line=False)
        p2 = c2.plots[0]
        p2.gap_width = 45
        p2.has_data_labels = True
        p2.data_labels.number_format = "0%"
        p2.data_labels.number_format_is_linked = False
        p2.data_labels.font.size = Pt(11)
        p2.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
    else:
        _box(s, x0, Inches(2.3), Inches(5.7), Inches(1.2))
        _text(s, x0 + Inches(0.3), Inches(2.5), Inches(5.1), Inches(0.9),
              "Sector data was not fetched (run with fundamentals checking on to include it).", size=14, color=MUTED)
    top = max(hs, key=lambda h: h["weight"])
    s.notes_slide.notes_text_frame.text = (
        f"Largest position: {top['symbol']} at {_pct(top['weight'])}. Sector weights: "
        + ", ".join(f"{k} {_pct(v, 0)}" for k, v in sec.items()) + ".")


def _track_slide(d: Deck):
    r = d.r
    curve = r.get("equity_curve") or []
    p, b = r["portfolio_stats"], r["benchmark_stats"]
    s = d.slide("Track record over the look-back",
                f"Growth of 100 · portfolio vs {r['display_name']} · daily-rebalanced back-test")
    if len(curve) > 1:
        step = max(1, len(curve) // 130)
        pts = curve[::step] + ([curve[-1]] if (len(curve) - 1) % step else [])
        cd = CategoryChartData()
        cd.categories = [date.fromisoformat(c["date"]) for c in pts]
        cd.categories.number_format = "mmm yy"
        cd.add_series("Portfolio", [c["portfolio"] for c in pts])
        cd.add_series(r["display_name"], [c["benchmark"] for c in pts])
        gf = s.shapes.add_chart(XL_CHART_TYPE.LINE, MARGIN, Inches(1.8), Inches(8.4), Inches(4.7), cd)
        gf.name = "Back-test chart"
        ch = gf.chart
        _style_chart(ch, legend=True, number_format="0", size=12)
        _series_colors(ch, [TEAL, INDEX_GREY], line=True, widths=(2.75, 2.0))
        lo = min(min(c["portfolio"], c["benchmark"]) for c in pts)
        hi = max(max(c["portfolio"], c["benchmark"]) for c in pts)
        ch.value_axis.minimum_scale = math.floor(lo / 10) * 10
        ch.value_axis.maximum_scale = math.ceil(hi / 10) * 10
        span_m = (date.fromisoformat(curve[-1]["date"]) - date.fromisoformat(curve[0]["date"])).days / 30.4
        _date_axis(ch, months=max(1, round(span_m / 6)))      # about 6 labels whatever the look-back
    x0, cw = Inches(9.4), Inches(3.33)
    stats = [("Total return", _pct(p.get("total_return"), 0), _pct(b.get("total_return"), 0)),
             ("Sharpe ratio", _num(p.get("sharpe_ratio")), _num(b.get("sharpe_ratio"))),
             ("Worst fall", _pct(p.get("max_drawdown")), _pct(b.get("max_drawdown")))]
    for i, (label, pv, bv) in enumerate(stats):
        y = Inches(1.8) + i * Inches(1.25)
        _box(s, x0, y, cw, Inches(1.1), name=f"Track stat {i + 1}")
        _text(s, x0 + Inches(0.2), y + Inches(0.12), cw - Inches(0.4), Inches(0.35), label, size=13, bold=True, color=MUTED)
        _text(s, x0 + Inches(0.2), y + Inches(0.45), cw - Inches(0.4), Inches(0.55),
              [[(pv, {"size": 26, "bold": True, "color": TEAL, "font": HEAD}),
                (f"   index {bv}", {"size": 13, "color": MUTED})]])
    _text(s, x0, Inches(5.65), cw, Inches(0.9),
          "In-sample: holdings were chosen with this same history, so the back-test flatters the portfolio. "
          "No costs or taxes.", size=12, color=AMBER)
    s.notes_slide.notes_text_frame.text = (
        f"Over {r['period']} the portfolio returned {_pct(p.get('total_return'))} vs {_pct(b.get('total_return'))} "
        "for the index. This is an in-sample back-test and overstates what to expect going forward.")


def _risk_slide(d: Deck):
    r = d.r
    ra = r["risk_assessment"]
    s = d.slide("Risk assessment", f"Overall risk rating: {ra['overall_rating']} · each measure rated Low / Moderate / High")
    rows = ra["metrics"][:9]
    gf = s.shapes.add_table(len(rows) + 1, 4, MARGIN, Inches(1.75), Inches(7.4), Inches(0.42) * (len(rows) + 1))
    gf.name = "Risk table"
    t = gf.table
    for i, wd in enumerate((3.6, 1.3, 1.3, 1.2)):
        t.columns[i].width = Inches(wd)
    for j, c in enumerate(["Measure", "Portfolio", "Index", "Rating"]):
        _cell(t.cell(0, j), c, bold=True, color=WHITE, fill=TEAL, align=PP_ALIGN.LEFT if j == 0 else PP_ALIGN.RIGHT)
    for i, m in enumerate(rows, start=1):
        f = _pct if m["format"] == "pct" else (lambda v: _num(v, 1 if "holdings" in m["metric"] else 2))
        fill = CARD if i % 2 == 0 else WHITE
        _cell(t.cell(i, 0), m["metric"], fill=fill, size=12)
        _cell(t.cell(i, 1), f(m["portfolio"]), fill=fill, align=PP_ALIGN.RIGHT, size=12)
        _cell(t.cell(i, 2), f(m["benchmark"]) if m["benchmark"] is not None else "—", fill=fill, align=PP_ALIGN.RIGHT, size=12)
        _cell(t.cell(i, 3), m["rating"], fill=fill, align=PP_ALIGN.RIGHT, bold=True, size=12,
              color=RATING.get(m["rating"], MUTED))
    x0 = Inches(8.4)
    _text(s, x0, Inches(1.75), Inches(4.3), Inches(0.4), "If the market falls…", size=16, bold=True, font=HEAD)
    cd = CategoryChartData()
    cd.categories = [f"Market {_pct(x['market_move'], 0)}" for x in ra["stress_tests"]]
    cd.add_series("Portfolio (beta-implied)", [x["portfolio_move"] for x in ra["stress_tests"]])
    cd.add_series("Index", [x["market_move"] for x in ra["stress_tests"]])
    gf2 = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, x0, Inches(2.2), Inches(4.3), Inches(3.6), cd)
    gf2.name = "Stress test chart"
    c2 = gf2.chart
    _style_chart(c2, legend=True, pct_axis=True, size=11)
    _series_colors(c2, [TEAL, INDEX_GREY], line=False)
    from pptx.enum.chart import XL_TICK_LABEL_POSITION
    c2.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
    c2.value_axis.tick_labels.number_format = '0%;-0%'
    for ser in c2.plots[0].series:
        ser.invert_if_negative = False
    p2 = c2.plots[0]
    p2.gap_width = 70
    p2.has_data_labels = True
    p2.data_labels.number_format = '0%;-0%'
    p2.data_labels.number_format_is_linked = False
    p2.data_labels.font.size = Pt(11)
    p2.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
    _text(s, x0, Inches(5.9), Inches(4.3), Inches(0.7),
          "Beta-based estimate. In real sell-offs correlations rise and falls can be larger.", size=12, color=MUTED)
    s.notes_slide.notes_text_frame.text = "Key risks: " + " ".join(ra["key_risks"])


def _projection_slide(d: Deck):
    r = d.r
    pj = r["projections"]
    if not pj:
        return
    cur = pj["currency"]
    sv = pj["start_value"]
    s = d.slide(f"What {cur}{sv:,.0f} could become",
                f"Expected return {_pct(pj['expected_return'])} a year (CAPM) · range shows the 5th to 95th percentile")
    fan = pj["fan"]
    cd = CategoryChartData()
    cd.categories = [f"Year {f['year']}" if f["year"] else "Today" for f in fan]
    cd.add_series("Good case (95th pct)", [f["p95"] for f in fan])
    cd.add_series("Median", [f["p50"] for f in fan])
    cd.add_series("Poor case (5th pct)", [f["p5"] for f in fan])
    cd.add_series(f"{r['display_name']} median", [f["benchmark_p50"] for f in fan])
    gf = s.shapes.add_chart(XL_CHART_TYPE.LINE, MARGIN, Inches(1.8), Inches(7.2), Inches(4.8), cd)
    gf.name = "Projection chart"
    ch = gf.chart
    _style_chart(ch, legend=True, money_axis=cur, size=12)
    from pptx.enum.dml import MSO_LINE_DASH_STYLE as D
    _series_colors(ch, [TEAL, TEAL, TEAL, INDEX_GREY], line=True, widths=(1.5, 3.0, 1.5, 2.0),
                   dashes=(D.DASH, None, D.DASH, D.ROUND_DOT))
    x0 = Inches(8.2)
    gf2 = s.shapes.add_table(4, 4, x0, Inches(1.85), Inches(4.5), Inches(0.5) * 4)
    gf2.name = "Projection table"
    t = gf2.table
    for i, wd in enumerate((0.9, 1.15, 1.6, 0.85)):
        t.columns[i].width = Inches(wd)
    for j, c in enumerate(["After", "Median", "Range (5th–95th)", "Chance of loss"]):
        _cell(t.cell(0, j), c, bold=True, color=WHITE, fill=TEAL, size=11,
              align=PP_ALIGN.LEFT if j == 0 else PP_ALIGN.RIGHT)
    for i, hz in enumerate(pj["horizons"], start=1):
        po = hz["portfolio"]
        fill = CARD if i % 2 == 0 else WHITE
        _cell(t.cell(i, 0), f"{hz['years']} yr" + ("s" if hz["years"] > 1 else ""), fill=fill, size=12)
        _cell(t.cell(i, 1), _money(cur, po["p50"]), fill=fill, size=12, align=PP_ALIGN.RIGHT, bold=True)
        _cell(t.cell(i, 2), f"{_money(cur, po['p5'])} – {_money(cur, po['p95'])}", fill=fill, size=12, align=PP_ALIGN.RIGHT)
        _cell(t.cell(i, 3), _pct(po["probability_of_loss"], 0), fill=fill, size=12, align=PP_ALIGN.RIGHT)
    _text(s, x0, Inches(4.05), Inches(4.5), Inches(2.6),
          [[("How this is projected", {"bold": True, "size": 14, "color": INK, "space_after": 4})],
           [(pj["method"], {"size": 12, "color": MUTED})]])
    s.notes_slide.notes_text_frame.text = (
        f"{pj['method']} Five-year median {_money(cur, pj['horizons'][-1]['portfolio']['p50'])} versus "
        f"{_money(cur, pj['horizons'][-1]['benchmark']['p50'])} for the index. Projections are illustrative, not forecasts.")


def _risks_slide(d: Deck):
    r = d.r
    ra = r["risk_assessment"]
    s = d.slide("Key risks and how the analysis was done")
    risks = ra["key_risks"][:5]
    y0 = Inches(1.5)
    _text(s, MARGIN, y0, Inches(6.6), Inches(0.4), "Key risks", size=18, bold=True, font=HEAD)
    for i, k in enumerate(risks):
        y = y0 + Inches(0.55) + i * Inches(0.95)
        c = _box(s, MARGIN, y + Inches(0.03), Inches(0.4), Inches(0.4), fill=AMBER, shape=MSO_SHAPE.OVAL,
                 name=f"Risk {i + 1} marker")
        tf = c.text_frame
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        run = p.add_run()
        run.text = "!"
        run.font.size, run.font.bold, run.font.color.rgb = Pt(16), True, WHITE
        _text(s, MARGIN + Inches(0.6), y, Inches(6.0), Inches(0.9), k, size=13, color=INK)
    x0, bw = Inches(7.6), Inches(5.13)
    _box(s, x0, y0, bw, Inches(4.4), name="Method card")
    method = [
        [("Method", {"bold": True, "size": 18, "font": HEAD, "color": INK, "space_after": 8})],
        [(f"Universe: {r['coverage']['with_sufficient_history']} {r['display_name']} constituents "
          f"({_source_name(r.get('constituents_source'))}).", {"space_after": 6})],
        [(f"Selection: {r['strategy']}", {"space_after": 6})],
        [("Diversification: candidates highly correlated with stocks already chosen are skipped; "
          f"a single holding is capped at {_pct(r.get('weight_cap'), 0)}.", {"space_after": 6})],
        [(f"Data: daily prices over {r['period']} (Yahoo Finance); risk-free rate "
          f"{_pct(r['risk_free_rate_decimal'], 2)} ({r['risk_free_source']}).", {"space_after": 6})],
        [("Limits: past prices only; the back-test is in-sample; no costs, taxes or currency effects.", {})],
    ]
    _text(s, x0 + Inches(0.3), y0 + Inches(0.25), bw - Inches(0.6), Inches(4.6), method, size=14, color=MUTED)
    s.notes_slide.notes_text_frame.text = " ".join(risks)


def _source_name(src: Optional[str]) -> str:
    s = (src or "").lower()
    return "Wikipedia" if "wikipedia" in s else "built-in fallback list" if "fallback" in s else (src or "index list")


def _next_slide(d: Deck):
    r = d.r
    s = d.slide("Suggested next steps", dark=True)
    steps = [
        ("Check fit", "Compare these holdings with existing exposures to avoid doubling up on the same stocks or sectors."),
        ("Size it", f"Decide how much to allocate given a {r['risk_assessment']['overall_rating'].lower()} overall risk rating "
                    "and the worst-case figures on the projections slide."),
        ("Monitor", "Re-run monthly; rebalance when a weight drifts more than 5 points or a holding leaves its beta band."),
        ("Get advice", "This is educational analysis. Speak to a regulated financial adviser before investing."),
    ]
    cw, gap, y = Inches(2.85), Inches(0.25), Inches(2.1)
    for i, (head, text) in enumerate(steps):
        x = MARGIN + i * (cw + gap)
        _box(s, x, y, cw, Inches(3.0), fill=RGBColor(0x13, 0x4E, 0x4A), name=f"Step {i + 1}")
        _text(s, x + Inches(0.25), y + Inches(0.25), cw - Inches(0.5), Inches(0.6), f"{i + 1}", size=36, bold=True,
              color=AMBER, font=HEAD)
        _text(s, x + Inches(0.25), y + Inches(1.0), cw - Inches(0.5), Inches(0.45), head, size=18, bold=True, color=WHITE)
        _text(s, x + Inches(0.25), y + Inches(1.5), cw - Inches(0.5), Inches(2.0), text, size=14, color=MINT)
    _text(s, MARGIN, H - Inches(0.8), Inches(12), Inches(0.4),
          "Generated by the Finance ADK sample from public market data. Not financial advice.", size=11, color=MINT)
    s.notes_slide.notes_text_frame.text = "Next steps: " + " ".join(f"{h}: {t}" for h, t in steps)


def build_executive_summary(result: Dict[str, Any]) -> bytes:
    """Build the executive-summary deck for a recommend_portfolio result and return .pptx bytes."""
    if not result or "holdings" not in result or "why" not in result:
        raise ValueError("A recommend_portfolio result is required.")
    d = Deck(result)
    for fn in (_title_slide, _glance_slide, _why_slide, _holdings_slides, _allocation_slide, _track_slide,
               _risk_slide, _projection_slide, _risks_slide, _next_slide):
        fn(d)
    return d.save()


def report_filename(result: Dict[str, Any]) -> str:
    safe = "".join(ch if ch.isalnum() else "_" for ch in f"{result.get('index', 'index')}_{result.get('risk_level', '')}")
    return f"portfolio_{safe}_{date.today():%Y%m%d}.pptx".lower()
