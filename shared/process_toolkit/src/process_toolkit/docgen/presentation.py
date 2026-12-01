"""Professional, executive-ready PowerPoint presentation deck generator (.pptx)
for architecture, FinOps, process engineering, and technical governance deliverables.

Generates 16:9 widescreen presentation decks featuring:
- C-level executive summaries and metric callout cards (KPI tiles)
- Native PowerPoint charts (Clustered Bar/Column, Horizon gap analysis)
- Polished tables with status badges and zebra striping
- Orthogonal 5-lens capability diagnostic breakdowns
- Phased implementation roadmap cards (30-60-90-180 days)
"""

import os
import re
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import pptx
from pptx.util import Inches, Pt
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION

from process_toolkit import paths
from process_toolkit.filenames import safe_filename_component
from process_toolkit.docgen.finops_charts import (
    extract_lens_scores_0_to_20,
    generate_finops_chart_bundle,
)
from process_toolkit.schema.process_json import detect_schema_type_from_disk
from process_toolkit.schema.finops_json import load_master_finops_json
from process_toolkit.schema.design_json import load_master_design_json
from process_toolkit.schema.process_json import load_master_process_json
from process_toolkit.schema.togaf_json import load_master_togaf_json
from process_toolkit.schema.itsm_json import load_master_itsm_json

logger = logging.getLogger("ProcessArchitect.PresentationGen")

# Widescreen 16:9 standard dimensions
SLIDE_WIDTH = Inches(13.333)
SLIDE_HEIGHT = Inches(7.5)

# Executive Color Palette
COLOR_DARK_NAVY = RGBColor(15, 23, 42)     # #0F172A
COLOR_DARK_SLATE = RGBColor(30, 41, 59)    # #1E293B
COLOR_MID_SLATE = RGBColor(71, 85, 105)    # #475569
COLOR_LIGHT_BG = RGBColor(248, 250, 252)   # #F8FAFC
COLOR_CARD_BG = RGBColor(241, 245, 249)    # #F1F5F9
COLOR_CARD_BORDER = RGBColor(203, 213, 225)# #CBD5E1
COLOR_PRIMARY_BLUE = RGBColor(37, 99, 235) # #2563EB
COLOR_ROYAL_BLUE = RGBColor(30, 58, 138)   # #1E3A8A
COLOR_TEAL = RGBColor(13, 148, 136)        # #0D9488
COLOR_INDIGO = RGBColor(79, 70, 229)       # #4F46E5
COLOR_WHITE = RGBColor(255, 255, 255)
COLOR_TEXT_DARK = RGBColor(15, 23, 42)
COLOR_TEXT_MUTED = RGBColor(100, 116, 139) # #64748B

# Status Pill Colors
COLOR_GREEN_FILL = RGBColor(220, 252, 231) # #DCFCE7
COLOR_GREEN_TEXT = RGBColor(22, 101, 52)   # #166534
COLOR_AMBER_FILL = RGBColor(254, 243, 199) # #FEF3C7
COLOR_AMBER_TEXT = RGBColor(146, 64, 14)   # #92400E
COLOR_RED_FILL = RGBColor(254, 226, 226)   # #FEE2E2
COLOR_RED_TEXT = RGBColor(153, 27, 27)     # #991B1B


def _init_widescreen_presentation() -> pptx.Presentation:
    """Initializes a blank 16:9 widescreen PowerPoint presentation."""
    prs = pptx.Presentation()
    prs.slide_width = SLIDE_WIDTH
    prs.slide_height = SLIDE_HEIGHT
    return prs


def _add_cover_slide(
    prs: pptx.Presentation,
    title: str,
    subtitle: str,
    category_kicker: str = "EXECUTIVE ASSESSMENT & STRATEGY OVERVIEW",
    metadata_items: Optional[List[Tuple[str, str]]] = None,
    badge_text: Optional[str] = None,
) -> Any:
    """Adds a dark navy executive cover slide."""
    blank_layout = prs.slide_layouts[6]
    slide = prs.slides.add_slide(blank_layout)

    # Full background fill
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_WIDTH, SLIDE_HEIGHT)
    bg.fill.solid()
    bg.fill.fore_color.rgb = COLOR_DARK_NAVY
    bg.line.color.rgb = COLOR_DARK_NAVY

    # Decorative top accent band
    band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_WIDTH, Inches(0.15))
    band.fill.solid()
    band.fill.fore_color.rgb = COLOR_PRIMARY_BLUE
    band.line.color.rgb = COLOR_PRIMARY_BLUE

    # Category kicker
    tx_kicker = slide.shapes.add_textbox(Inches(1.0), Inches(1.2), Inches(11.3), Inches(0.5))
    tf_k = tx_kicker.text_frame
    tf_k.word_wrap = True
    p_k = tf_k.paragraphs[0]
    p_k.text = category_kicker.upper()
    p_k.font.name = "Arial"
    p_k.font.size = Pt(11)
    p_k.font.bold = True
    p_k.font.color.rgb = COLOR_TEAL

    # Main Title
    tx_title = slide.shapes.add_textbox(Inches(1.0), Inches(1.7), Inches(11.3), Inches(1.8))
    tf_t = tx_title.text_frame
    tf_t.word_wrap = True
    p_t = tf_t.paragraphs[0]
    p_t.text = title
    p_t.font.name = "Arial"
    p_t.font.size = Pt(36)
    p_t.font.bold = True
    p_t.font.color.rgb = COLOR_WHITE

    # Subtitle
    tx_sub = slide.shapes.add_textbox(Inches(1.0), Inches(3.6), Inches(11.3), Inches(0.9))
    tf_s = tx_sub.text_frame
    tf_s.word_wrap = True
    p_s = tf_s.paragraphs[0]
    p_s.text = subtitle
    p_s.font.name = "Arial"
    p_s.font.size = Pt(16)
    p_s.font.color.rgb = RGBColor(203, 213, 225)

    # Optional Badge Pill (e.g. "Walk Maturity | 3.2 Score")
    if badge_text:
        badge = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.0), Inches(4.7), Inches(4.5), Inches(0.55))
        badge.fill.solid()
        badge.fill.fore_color.rgb = COLOR_ROYAL_BLUE
        badge.line.color.rgb = COLOR_PRIMARY_BLUE
        tf_b = badge.text_frame
        p_b = tf_b.paragraphs[0]
        p_b.text = f"★  {badge_text}"
        p_b.font.name = "Arial"
        p_b.font.size = Pt(13)
        p_b.font.bold = True
        p_b.font.color.rgb = COLOR_WHITE
        p_b.alignment = PP_ALIGN.CENTER

    # Metadata Cards at Bottom
    if metadata_items:
        card_w = Inches(2.6)
        card_h = Inches(1.1)
        start_x = Inches(1.0)
        gap = Inches(0.3)
        y_pos = Inches(5.6)

        for idx, (label, val) in enumerate(metadata_items[:4]):
            x_pos = start_x + idx * (card_w + gap)
            m_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x_pos, y_pos, card_w, card_h)
            m_card.fill.solid()
            m_card.fill.fore_color.rgb = COLOR_DARK_SLATE
            m_card.line.color.rgb = RGBColor(51, 65, 85)

            tf_m = m_card.text_frame
            tf_m.word_wrap = True
            p_lbl = tf_m.paragraphs[0]
            p_lbl.text = label.upper()
            p_lbl.font.name = "Arial"
            p_lbl.font.size = Pt(8)
            p_lbl.font.bold = True
            p_lbl.font.color.rgb = COLOR_TEXT_MUTED

            p_val = tf_m.add_paragraph()
            p_val.text = str(val)
            p_val.font.name = "Arial"
            p_val.font.size = Pt(11)
            p_val.font.bold = True
            p_val.font.color.rgb = COLOR_WHITE
            p_val.space_before = Pt(4)

    return slide


def _add_content_slide(
    prs: pptx.Presentation,
    title: str,
    category: str = "EXECUTIVE OVERVIEW",
    slide_num: Optional[int] = None,
) -> Tuple[Any, float, float, float, float]:
    """Adds a standard content slide with branded header and returns (slide, x, y, width, height) of content canvas."""
    blank_layout = prs.slide_layouts[6]
    slide = prs.slides.add_slide(blank_layout)

    # Clean background
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_WIDTH, SLIDE_HEIGHT)
    bg.fill.solid()
    bg.fill.fore_color.rgb = COLOR_LIGHT_BG
    bg.line.fill.background()

    # Header Top Bar Accent
    top_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_WIDTH, Inches(0.08))
    top_bar.fill.solid()
    top_bar.fill.fore_color.rgb = COLOR_PRIMARY_BLUE
    top_bar.line.fill.background()

    # Category Kicker
    tx_cat = slide.shapes.add_textbox(Inches(0.8), Inches(0.4), Inches(11.7), Inches(0.3))
    tf_c = tx_cat.text_frame
    p_c = tf_c.paragraphs[0]
    p_c.text = category.upper()
    p_c.font.name = "Arial"
    p_c.font.size = Pt(9)
    p_c.font.bold = True
    p_c.font.color.rgb = COLOR_PRIMARY_BLUE

    # Slide Title
    tx_t = slide.shapes.add_textbox(Inches(0.8), Inches(0.68), Inches(11.7), Inches(0.6))
    tf_t = tx_t.text_frame
    p_t = tf_t.paragraphs[0]
    p_t.text = title
    p_t.font.name = "Arial"
    p_t.font.size = Pt(20)
    p_t.font.bold = True
    p_t.font.color.rgb = COLOR_DARK_NAVY

    # Footer
    tx_f = slide.shapes.add_textbox(Inches(0.8), Inches(7.05), Inches(11.7), Inches(0.35))
    tf_f = tx_f.text_frame
    p_f = tf_f.paragraphs[0]
    p_f.text = f"Enterprise Architecture & FinOps Advisory | Confidential"
    p_f.font.name = "Arial"
    p_f.font.size = Pt(8)
    p_f.font.color.rgb = COLOR_TEXT_MUTED

    if slide_num:
        p_num = tf_f.add_paragraph()
        p_num.text = str(slide_num)
        p_num.font.name = "Arial"
        p_num.font.size = Pt(8)
        p_num.font.bold = True
        p_num.alignment = PP_ALIGN.RIGHT
        p_num.font.color.rgb = COLOR_TEXT_MUTED

    # Available Content Canvas: Left 0.8", Top 1.35", Width 11.7", Height 5.5"
    return slide, Inches(0.8), Inches(1.35), Inches(11.7), Inches(5.5)


def _add_kpi_card(
    slide: Any,
    left: float,
    top: float,
    width: float,
    height: float,
    value_text: str,
    label_text: str,
    sub_text: Optional[str] = None,
    accent_color: RGBColor = COLOR_PRIMARY_BLUE,
) -> Any:
    """Renders a styled executive KPI metric card."""
    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    card.fill.solid()
    card.fill.fore_color.rgb = COLOR_CARD_BG
    card.line.color.rgb = COLOR_CARD_BORDER

    # Top indicator stripe
    stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left + Inches(0.1), top, width - Inches(0.2), Inches(0.06))
    stripe.fill.solid()
    stripe.fill.fore_color.rgb = accent_color
    stripe.line.fill.background()

    tf = card.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE

    p_val = tf.paragraphs[0]
    p_val.text = value_text
    p_val.font.name = "Arial"
    p_val.font.size = Pt(24)
    p_val.font.bold = True
    p_val.font.color.rgb = accent_color
    p_val.alignment = PP_ALIGN.CENTER

    p_lbl = tf.add_paragraph()
    p_lbl.text = label_text.upper()
    p_lbl.font.name = "Arial"
    p_lbl.font.size = Pt(9)
    p_lbl.font.bold = True
    p_lbl.font.color.rgb = COLOR_DARK_NAVY
    p_lbl.alignment = PP_ALIGN.CENTER
    p_lbl.space_before = Pt(4)

    if sub_text:
        p_sub = tf.add_paragraph()
        p_sub.text = sub_text
        p_sub.font.name = "Arial"
        p_sub.font.size = Pt(8)
        p_sub.font.color.rgb = COLOR_TEXT_MUTED
        p_sub.alignment = PP_ALIGN.CENTER
        p_sub.space_before = Pt(2)

    return card


def _add_styled_table(
    slide: Any,
    left: float,
    top: float,
    width: float,
    height: float,
    headers: List[str],
    rows_data: List[List[str]],
    col_widths: Optional[List[float]] = None,
) -> Any:
    """Renders a clean executive table with dark navy headers and zebra striping."""
    rows_count = len(rows_data) + 1
    cols_count = len(headers)

    table_shape = slide.shapes.add_table(rows_count, cols_count, left, top, width, height)
    table = table_shape.table

    if col_widths and len(col_widths) == cols_count:
        for idx, w in enumerate(col_widths):
            table.columns[idx].width = w

    # Format Header Row
    for idx, h_text in enumerate(headers):
        cell = table.cell(0, idx)
        cell.fill.solid()
        cell.fill.fore_color.rgb = COLOR_DARK_NAVY
        p = cell.text_frame.paragraphs[0]
        p.text = h_text
        p.font.name = "Arial"
        p.font.size = Pt(9)
        p.font.bold = True
        p.font.color.rgb = COLOR_WHITE
        p.alignment = PP_ALIGN.CENTER

    # Format Data Rows
    for r_idx, row_values in enumerate(rows_data, start=1):
        is_even = (r_idx % 2 == 0)
        row_bg = COLOR_WHITE if is_even else COLOR_CARD_BG

        for c_idx, val in enumerate(row_values):
            cell = table.cell(r_idx, c_idx)
            cell.fill.solid()
            cell.fill.fore_color.rgb = row_bg

            p = cell.text_frame.paragraphs[0]
            p.text = str(val)
            p.font.name = "Arial"
            p.font.size = Pt(8.5)

            # Apply pill highlighting if status keyword
            val_lower = str(val).lower()
            if val_lower in ("run", "p1", "high", "good"):
                p.font.bold = True
                p.font.color.rgb = COLOR_GREEN_TEXT
            elif val_lower in ("walk", "p2", "medium", "needs work"):
                p.font.bold = True
                p.font.color.rgb = COLOR_AMBER_TEXT
            elif val_lower in ("crawl", "p3", "critical gap", "critical"):
                p.font.bold = True
                p.font.color.rgb = COLOR_RED_TEXT
            else:
                p.font.color.rgb = COLOR_DARK_NAVY

            # Center short tokens, left align descriptive columns
            if len(str(val)) <= 12:
                p.alignment = PP_ALIGN.CENTER
            else:
                p.alignment = PP_ALIGN.LEFT

    return table_shape


def _add_clustered_column_chart(
    slide: Any,
    left: float,
    top: float,
    width: float,
    height: float,
    categories: List[str],
    series_list: List[Tuple[str, Any]],
) -> Any:
    """Adds a clean native PowerPoint clustered column chart."""
    chart_data = CategoryChartData()
    chart_data.categories = categories
    for s_name, s_vals in series_list:
        chart_data.add_series(s_name, s_vals)
    chart_shape = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, left, top, width, height, chart_data
    )
    chart = chart_shape.chart
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.TOP
    chart.legend.include_in_layout = False
    return chart_shape


def _add_agenda_slide(
    prs: pptx.Presentation,
    items: List[str],
    category: str,
    slide_num: int,
) -> None:
    """Adds a numbered agenda slide listing the deck's remaining content
    sections, in order. Always Slide 2, right after the cover."""
    slide, x, y, w, h = _add_content_slide(prs, "Agenda", category, slide_num)

    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
    box.fill.solid()
    box.fill.fore_color.rgb = COLOR_CARD_BG
    box.line.color.rgb = COLOR_CARD_BORDER

    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.5)
    tf.margin_top = Inches(0.4)
    tf.margin_right = Inches(0.5)

    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = f"{i + 1:02d}   {item}"
        p.font.name = "Arial"
        if len(items) > 12:
            p.font.size = Pt(11.5)
            p.space_before = Pt(0) if i == 0 else Pt(6.5)
        elif len(items) > 9:
            p.font.size = Pt(13.5)
            p.space_before = Pt(0) if i == 0 else Pt(11)
        else:
            p.font.size = Pt(16)
            p.space_before = Pt(0) if i == 0 else Pt(18)
        p.font.bold = True
        p.font.color.rgb = COLOR_DARK_NAVY
        # Without this, the autoshape's own default paragraph (item 01)
        # renders center-aligned while every paragraph added afterward
        # via add_paragraph() renders left-aligned -- an inconsistent look
        # with no alignment set explicitly on either.
        p.alignment = PP_ALIGN.LEFT


def _add_summary_qa_slide(
    prs: pptx.Presentation,
    headline: str,
    takeaways: List[str],
    category: str,
    slide_num: int,
) -> None:
    """Adds the deck's closing Summary, Conclusion & Q&A slide: a headline
    banner, a key-takeaways card, and a Q&A callout. Always the final slide."""
    slide, x, y, w, h = _add_content_slide(prs, "Summary, Conclusion & Q&A", category, slide_num)

    headline_h = Inches(0.9)
    banner = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, headline_h)
    banner.fill.solid()
    banner.fill.fore_color.rgb = COLOR_ROYAL_BLUE
    banner.line.color.rgb = COLOR_PRIMARY_BLUE
    tf_b = banner.text_frame
    tf_b.word_wrap = True
    tf_b.vertical_anchor = MSO_ANCHOR.MIDDLE
    p_b = tf_b.paragraphs[0]
    p_b.text = headline
    p_b.font.name = "Arial"
    p_b.font.bold = True
    p_b.font.size = Pt(13)
    p_b.font.color.rgb = COLOR_WHITE

    takeaway_y = y + headline_h + Inches(0.25)
    takeaway_h = Inches(3.0)
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, takeaway_y, w, takeaway_h)
    box.fill.solid()
    box.fill.fore_color.rgb = COLOR_CARD_BG
    box.line.color.rgb = COLOR_CARD_BORDER
    tf_t = box.text_frame
    tf_t.word_wrap = True
    p_th = tf_t.paragraphs[0]
    p_th.text = "KEY TAKEAWAYS"
    p_th.font.name = "Arial"
    p_th.font.bold = True
    p_th.font.size = Pt(11)
    p_th.font.color.rgb = COLOR_ROYAL_BLUE
    for item in takeaways:
        p = tf_t.add_paragraph()
        p.text = f"•  {item}"
        p.font.name = "Arial"
        p.font.size = Pt(11)
        p.font.color.rgb = COLOR_DARK_NAVY
        p.space_before = Pt(10)

    qa_y = takeaway_y + takeaway_h + Inches(0.25)
    qa_h = y + h - qa_y
    qa_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, qa_y, w, qa_h)
    qa_box.fill.solid()
    qa_box.fill.fore_color.rgb = COLOR_DARK_NAVY
    qa_box.line.color.rgb = COLOR_DARK_SLATE
    tf_q = qa_box.text_frame
    tf_q.word_wrap = True
    tf_q.vertical_anchor = MSO_ANCHOR.MIDDLE
    p_q = tf_q.paragraphs[0]
    p_q.text = "QUESTIONS & DISCUSSION"
    p_q.font.name = "Arial"
    p_q.font.bold = True
    p_q.font.size = Pt(16)
    p_q.font.color.rgb = COLOR_WHITE
    p_q.alignment = PP_ALIGN.CENTER
    p_qs = tf_q.add_paragraph()
    p_qs.text = "Thank you — we welcome your questions and feedback."
    p_qs.font.name = "Arial"
    p_qs.font.size = Pt(10)
    p_qs.font.color.rgb = RGBColor(203, 213, 225)
    p_qs.alignment = PP_ALIGN.CENTER


# ==============================================================================
# BESPOKE DECK GENERATORS
# ==============================================================================

def generate_finops_deck(data: Dict[str, Any], process_name: str = "FinOps") -> str:
    """Builds a comprehensive, high-impact 13-slide Executive PowerPoint presentation
    for the FinOps Foundation-compliant Maturity & Optimization Assessment.
    Includes embedded Maturity Gauges, Full 22-Capability Maturity Dashboard,
    native editable 5-Lens PowerPoint charts, and 180-day roadmap.
    """
    prs = _init_widescreen_presentation()

    meta = data.get("document_metadata") or {}
    assess_meta = data.get("assessment_metadata") or {}
    org_name = meta.get("organization_name") or process_name
    title = f"{org_name} — Cloud FinOps Assessment"
    subtitle = "FinOps Foundation Maturity Evaluation, 22-Capability Dashboard & 180-Day Roadmap"

    chart_bundle = None
    try:
        chart_bundle = generate_finops_chart_bundle(data)
    except Exception:
        logger.exception("Failed to generate FinOps visual chart bundle for PowerPoint deck.")

    try:
        profile = (chart_bundle or {}).get("profile") or {}
        exec_summary = data.get("executive_summary") or {}
        # `or` catches an explicit JSON null too, unlike .get(key, default) which
        # only substitutes when the key is absent -- a real in-progress
        # assessment can have overall_maturity present but null.
        overall_mat = exec_summary.get("overall_maturity") or profile.get("overall_current_maturity") or "Walk"
        mat_score = str(exec_summary.get("maturity_score") or profile.get("overall_current") or "3.2")
        target_score = str(exec_summary.get("target_maturity_score") or profile.get("overall_target") or "4.5")
        bench_score = str(exec_summary.get("industry_benchmark_score") or profile.get("overall_benchmark") or "2.6")
        spend = str(exec_summary.get("annual_cloud_spend_estimate") or exec_summary.get("annual_cloud_spend") or "$12.0M")
        savings = str(exec_summary.get("estimated_savings_percentage") or exec_summary.get("identified_savings_potential") or "22% - 28%")

        raw_domains = data.get("domains")
        if isinstance(raw_domains, dict):
            domains = raw_domains
        elif isinstance(raw_domains, list):
            domains = {d.get("domain_name") or d.get("name", f"domain_{i}"): d for i, d in enumerate(raw_domains) if isinstance(d, dict)}
        else:
            domains = {}

        rate_dom = domains.get("rate_optimization") if isinstance(domains.get("rate_optimization"), dict) else {}
        cov = rate_dom.get("commitment_coverage_percentage") or "82%"
        util = rate_dom.get("commitment_utilization_percentage") or "96%"

        # -------------------------------------------------------------------------
        # SLIDE 1: COVER
        # -------------------------------------------------------------------------
        metadata_cards = [
            ("Client / Organization", org_name),
            ("Lead Assessor", meta.get("assessor") or meta.get("assessment_lead") or assess_meta.get("assessor") or "FinOps Certified Practitioner (FOCP)"),
            ("Date", meta.get("assessment_date") or assess_meta.get("assessment_date") or datetime.now().strftime("%Y-%m-%d")),
            ("Cloud Scope", meta.get("scope") or meta.get("assessment_scope") or assess_meta.get("scope") or "Multi-Cloud (AWS / Azure / GCP)"),
        ]
        badge = f"{overall_mat.upper()} MATURITY  |  Current {mat_score} -> Target {target_score} / 5.0  (Benchmark {bench_score})"
        _add_cover_slide(prs, title, subtitle, "CLOUD FINANCIAL MANAGEMENT (FINOPS FOUNDATION)", metadata_cards, badge)

        # -------------------------------------------------------------------------
        # SLIDE 2: AGENDA
        # -------------------------------------------------------------------------
        _add_agenda_slide(prs, [
            "Executive Summary & Cloud Financial Baseline",
            "FinOps Foundation Maturity Overview vs. Industry Benchmark",
            "Full FinOps Maturity Dashboard (4 Domains x 22 Capabilities)",
            "CFO Cloud Spend & Addressable Savings Waterfall Bridge",
            "FinOps Framework Domain Evaluations",
            "5-Lens Capability Maturity: Current vs. Target Scores",
            "5-Lens Maturity Radar & Root-Cause Bottleneck Dashboard",
            "5-Lens Orthogonal Diagnostic Profile",
            "Critical Vulnerabilities & Governance Gaps",
            "ROI vs. Implementation Effort Prioritization Matrix",
            "Prioritized Recommendations Backlog",
            "Phased Implementation Timeline & Value Realization",
            "FinOps Adoption Playbook & Change Management (OCM)",
            "Governance Framework & Immediate Next Steps",
            "Summary, Conclusion & Q&A",
        ], "CLOUD FINANCIAL MANAGEMENT (FINOPS)", 2)

        # -------------------------------------------------------------------------
        # SLIDE 3: EXECUTIVE SUMMARY & FINANCIAL KPI SCORECARD
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(prs, "Executive Summary & Cloud Financial Baseline", "FINOPS OVERVIEW", 3)

        # 4 Top KPI Cards
        kpi_w = (w - Inches(0.6)) / 4
        kpi_h = Inches(1.3)
        _add_kpi_card(slide, x, y, kpi_w, kpi_h, spend, "Annual Cloud Spend", "Total Enterprise Footprint", COLOR_ROYAL_BLUE)
        _add_kpi_card(slide, x + kpi_w + Inches(0.2), y, kpi_w, kpi_h, f"{overall_mat} ({mat_score})", "Current vs. Target Maturity", f"Target {target_score} | Benchmark {bench_score}", COLOR_PRIMARY_BLUE)
        _add_kpi_card(slide, x + (kpi_w + Inches(0.2)) * 2, y, kpi_w, kpi_h, savings, "Target Savings Potential", "Identified Waste & Rate Arbitrage", COLOR_TEAL)
        _add_kpi_card(slide, x + (kpi_w + Inches(0.2)) * 3, y, kpi_w, kpi_h, f"{cov} / {util}", "Commitment Coverage / Util", "RI / Savings Plans / GCP CUDs", COLOR_INDIGO)

        # Executive Takeaway Narrative Box
        y_narrative = y + kpi_h + Inches(0.25)
        box_narrative = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y_narrative, w, Inches(1.6))
        box_narrative.fill.solid()
        box_narrative.fill.fore_color.rgb = COLOR_CARD_BG
        box_narrative.line.color.rgb = COLOR_CARD_BORDER

        tf_n = box_narrative.text_frame
        tf_n.word_wrap = True
        p_n_title = tf_n.paragraphs[0]
        p_n_title.text = "EXECUTIVE TAKEAWAY & STRATEGIC FINDINGS"
        p_n_title.font.name = "Arial"
        p_n_title.font.size = Pt(10)
        p_n_title.font.bold = True
        p_n_title.font.color.rgb = COLOR_ROYAL_BLUE

        p_n_body = tf_n.add_paragraph()
        takeaway_text = exec_summary.get("executive_takeaway") or (
            f"The organization is currently operating at a {overall_mat} maturity posture ({mat_score}/5.0 vs. {bench_score} industry benchmark). "
            f"By formalizing preventative tagging enforcement, scaling commitment coverage, and automating non-prod waste remediation, "
            f"the enterprise can advance toward {target_score}/5.0 and capture an estimated {savings} in annualized run-rate savings."
        )
        p_n_body.text = takeaway_text
        p_n_body.font.name = "Arial"
        p_n_body.font.size = Pt(11)
        p_n_body.font.color.rgb = COLOR_DARK_NAVY
        p_n_body.space_before = Pt(6)

        # Strengths vs Gaps Callout Columns below
        y_cols = y_narrative + Inches(1.8)
        col_w = (w - Inches(0.3)) / 2
        col_h = Inches(1.8)

        # Strengths box
        box_s = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y_cols, col_w, col_h)
        box_s.fill.solid()
        box_s.fill.fore_color.rgb = COLOR_GREEN_FILL
        box_s.line.color.rgb = COLOR_GREEN_TEXT
        tf_s = box_s.text_frame
        tf_s.word_wrap = True
        p_s_h = tf_s.paragraphs[0]
        p_s_h.text = "✓ KEY OBSERVED STRENGTHS"
        p_s_h.font.bold = True
        p_s_h.font.size = Pt(10)
        p_s_h.font.color.rgb = COLOR_GREEN_TEXT
        for s_item in (exec_summary.get("key_strengths") or [
            "Consolidated master billing hierarchy active across accounts",
            "Executive leadership buy-in for cloud cost accountability",
        ])[:2]:
            p = tf_s.add_paragraph()
            p.text = f"• {s_item}"
            p.font.size = Pt(9.5)
            p.font.color.rgb = COLOR_DARK_NAVY
            p.space_before = Pt(3)

        # Gaps box
        box_g = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + col_w + Inches(0.3), y_cols, col_w, col_h)
        box_g.fill.solid()
        box_g.fill.fore_color.rgb = COLOR_RED_FILL
        box_g.line.color.rgb = COLOR_RED_TEXT
        tf_g = box_g.text_frame
        tf_g.word_wrap = True
        p_g_h = tf_g.paragraphs[0]
        p_g_h.text = "⚠ CRITICAL VULNERABILITIES & BOTTLENECKS"
        p_g_h.font.bold = True
        p_g_h.font.size = Pt(10)
        p_g_h.font.color.rgb = COLOR_RED_TEXT
        for g_item in (exec_summary.get("critical_gaps") or [
            "Incomplete preventative tagging enforcement allowing untagged spend",
            "Absence of automated idle resource decommissioning in non-prod",
        ])[:2]:
            p = tf_g.add_paragraph()
            p.text = f"• {g_item}"
            p.font.size = Pt(9.5)
            p.font.color.rgb = COLOR_DARK_NAVY
            p.space_before = Pt(3)

        # -------------------------------------------------------------------------
        # SLIDE 4: FINOPS MATURITY OVERVIEW vs. INDUSTRY BENCHMARK (VISUAL GAUGES)
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(
            prs, "FinOps Foundation Maturity Overview vs. Industry Benchmark", "BENCHMARKING", 4
        )
        if chart_bundle and chart_bundle.get("executive_overview") and os.path.isfile(chart_bundle["executive_overview"]):
            slide.shapes.add_picture(chart_bundle["executive_overview"], x + Inches(0.25), y, width=w - Inches(0.5))
        banner_y = y + Inches(4.55)
        b_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, banner_y, w, Inches(0.75))
        b_box.fill.solid()
        b_box.fill.fore_color.rgb = COLOR_ROYAL_BLUE
        b_box.line.color.rgb = COLOR_PRIMARY_BLUE
        tf_b4 = b_box.text_frame
        tf_b4.word_wrap = True
        p4 = tf_b4.paragraphs[0]
        p4.text = (
            f"FINOPS FOUNDATION ALIGNMENT: Current Maturity {mat_score}/5.0 ({overall_mat}) vs. Industry Benchmark {bench_score}/5.0  —  "
            f"Tailored target maturity of {target_score}/5.0 prioritizes high-ROI capabilities rather than uniform 'Run' across all 22 areas."
        )
        p4.font.bold = True
        p4.font.size = Pt(9.5)
        p4.font.color.rgb = COLOR_WHITE

        # -------------------------------------------------------------------------
        # SLIDE 5: FULL 22-CAPABILITY FINOPS MATURITY DASHBOARD
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(
            prs, "FinOps Foundation Maturity Dashboard (4 Domains × 22 Capabilities)", "MATURITY DASHBOARD", 5
        )
        if chart_bundle and chart_bundle.get("full_dashboard") and os.path.isfile(chart_bundle["full_dashboard"]):
            slide.shapes.add_picture(chart_bundle["full_dashboard"], x + Inches(0.85), y - Inches(0.05), height=Inches(5.35))

        # -------------------------------------------------------------------------
        # SLIDE 6: CFO CLOUD SPEND & ADDRESSABLE SAVINGS WATERFALL BRIDGE
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(
            prs, "CFO Cloud Spend & Addressable Savings Waterfall Bridge", "FINANCIAL IMPACT", 6
        )
        if chart_bundle and chart_bundle.get("savings_waterfall") and os.path.isfile(chart_bundle["savings_waterfall"]):
            slide.shapes.add_picture(chart_bundle["savings_waterfall"], x + Inches(0.35), y - Inches(0.02), width=w - Inches(0.7))
        wf_banner_y = y + Inches(4.62)
        wf_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, wf_banner_y, w, Inches(0.70))
        wf_box.fill.solid()
        wf_box.fill.fore_color.rgb = COLOR_ROYAL_BLUE
        wf_box.line.color.rgb = COLOR_PRIMARY_BLUE
        tf_wf = wf_box.text_frame
        tf_wf.word_wrap = True
        pwf = tf_wf.paragraphs[0]
        pwf.text = (
            f"CFO VALUE REALIZATION: Combining Rate Commitments, Automated Rightsizing, Storage Lifecycle Hygiene, and Network/AI "
            f"Optimization unlocks {savings} in annualized run-rate savings against {spend} baseline spend."
        )
        pwf.font.bold = True
        pwf.font.size = Pt(9.2)
        pwf.font.color.rgb = COLOR_WHITE

        # -------------------------------------------------------------------------
        # SLIDE 7: FINOPS FOUNDATION DOMAIN MATURITY MATRIX
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(prs, "FinOps Framework Domain Evaluations", "MATURITY MATRIX", 7)

        alloc_dom = domains.get("cost_allocation_and_metadata") or {}
        budg_dom = domains.get("budgeting_and_forecasting") or {}
        work_dom = domains.get("workload_optimization") or {}
        net_dom = domains.get("network_and_data_transfer") or {}
        gov_dom = domains.get("organizational_governance_and_culture") or {}
        sust_dom = domains.get("sustainability") or {}

        domain_rows = [
            ["Understand Usage & Cost", "Cost Allocation & FOCUS 1.1", alloc_dom.get("maturity", "Walk"), f"{alloc_dom.get('allocation_percentage', '84%')} Allocated", "Preventative SCP / Azure Policy deny rules & FOCUS 1.1"],
            # CONFIRMED AS A REAL BUG: "variance_percentage" is not the
            # canonical field (historical_variance_percentage, written by
            # spreadsheet.py/update.py); "finops_certified_practitioners_count"
            # is not the canonical FOCP field either (focp_certified_engineers_count).
            ["Quantify Business Value", "Forecasting & Unit Economics", budg_dom.get("maturity", "Walk"), f"{budg_dom.get('historical_variance_percentage') or budg_dom.get('variance_threshold_percentage', '6.8%')} Variance", "Dynamic ML rolling forecast & real-time unit economics"],
            ["Optimize Usage & Cost", "Rate & Commitment Coverage", rate_dom.get("maturity", "Run"), f"{cov} Coverage", "Quarterly laddered expiration & Hybrid Benefit"],
            ["Optimize Usage & Cost", "Workload Rightsizing & Waste", work_dom.get("maturity", "Walk"), f"{work_dom.get('average_cpu_utilization', '24%')} Avg CPU", "Automated non-prod schedules & continuous rightsizing"],
            ["Optimize Usage & Cost", "Network, Egress & GenAI", net_dom.get("maturity", "Walk"), f"{net_dom.get('egress_spend_percentage', '6.2%')} Egress", "PrivateLink bypass & LLM token/prompt caching"],
            ["Manage FinOps Practice", "Operating Model & Culture", gov_dom.get("maturity", "Run"), str(gov_dom.get("focp_certified_engineers_count", "FinOps CoE"))[:24], "CI/CD PR cost estimation (Infracost) & FOCP training"],
            ["Manage FinOps Practice", "Sustainability & Carbon", sust_dom.get("maturity", "Walk"), str(sust_dom.get("emissions_tracking_status", "Scopes 1-3"))[:24], "Default new workloads to low-carbon cloud regions"],
        ]

        t_headers = ["FinOps Domain", "Capability Scope", "Current Maturity", "Observed Baseline", "Strategic Priority Action"]
        t_widths = [Inches(2.5), Inches(2.3), Inches(1.5), Inches(1.8), Inches(3.6)]
        _add_styled_table(slide, x, y, w, Inches(4.8), t_headers, domain_rows, t_widths)

        # -------------------------------------------------------------------------
        # SLIDE 8: 5-LENS CAPABILITY MATURITY ANALYSIS (CHART 1)
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(prs, "5-Lens Capability Maturity: Current vs. Target Scores (0-20 pts)", "5-LENS ASSESSMENT", 8)

        lens_assessments = [la for la in (data.get("lens_assessments") or []) if isinstance(la, dict)][:6]
        if lens_assessments:
            caps = [la.get("capability") or f"Capability {i + 1}" for i, la in enumerate(lens_assessments)]
            parsed_lenses = [extract_lens_scores_0_to_20(la) for la in lens_assessments]
            current_scores = tuple(p[0] for p in parsed_lenses)
            target_scores = tuple(p[1] for p in parsed_lenses)
        else:
            caps = ["Allocation", "Forecasting", "Commitments", "Workload Opt", "Unit Economics", "Practice Ops"]
            parsed_lenses = []
            current_scores = (13, 14, 16, 11, 10, 14)
            target_scores = (18, 18, 20, 16, 16, 19)

        # Left chart: Clustered Column Chart
        chart_data = CategoryChartData()
        chart_data.categories = caps
        chart_data.add_series("Current Capability Score (0-20)", current_scores)
        chart_data.add_series("Target Capability Score (0-20)", target_scores)

        chart_w = Inches(7.5)
        chart_h = Inches(5.0)
        chart_shape = slide.shapes.add_chart(
            XL_CHART_TYPE.COLUMN_CLUSTERED, x, y, chart_w, chart_h, chart_data
        )
        chart = chart_shape.chart
        chart.has_legend = True
        chart.legend.position = XL_LEGEND_POSITION.TOP
        chart.legend.include_in_layout = False

        # Right side: Explanatory diagnostic callout box
        side_x = x + chart_w + Inches(0.4)
        side_w = w - chart_w - Inches(0.4)
        side_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, side_x, y, side_w, chart_h)
        side_box.fill.solid()
        side_box.fill.fore_color.rgb = COLOR_CARD_BG
        side_box.line.color.rgb = COLOR_CARD_BORDER

        tf_sb = side_box.text_frame
        tf_sb.word_wrap = True
        p_sb_t = tf_sb.paragraphs[0]
        p_sb_t.text = "DIAGNOSTIC OBSERVATIONS"
        p_sb_t.font.bold = True
        p_sb_t.font.size = Pt(11)
        p_sb_t.font.color.rgb = COLOR_ROYAL_BLUE

        if lens_assessments:
            leader_idx = max(range(len(current_scores)), key=lambda i: current_scores[i])
            laggard_idx = min(range(len(current_scores)), key=lambda i: current_scores[i])
            gaps = [t - c for t, c in zip(target_scores, current_scores)]
            avg_gap = round(sum(gaps) / len(gaps), 1) if gaps else 0
            points = [
                (f"{caps[leader_idx]} leads ({current_scores[leader_idx]}/20)", "The most mature capability assessed in this 5-Lens exercise."),
                (f"{caps[laggard_idx]} lags ({current_scores[laggard_idx]}/20)", "The primary bottleneck -- highest priority for structured remediation."),
                ("Target Gap Pacing", f"Average gap of {avg_gap} points across assessed capabilities drives the transformation roadmap's pacing."),
            ]
        else:
            points = [
                ("Commitment Discounts leads (16/20)", "High compute reservation coverage operating at a Run maturity posture."),
                ("Workload Optimization lag (11/20)", "Primary bottleneck: rightsizing recommendations require manual engineering approval without automated CI/CD guardrails."),
                ("Unit Economics in transition (10/20)", "Transactions are measured, but telemetry is not yet correlated in real-time to billing exports."),
                ("Target Gap Pacing", "Average gap of 4.5 points across capabilities represents 6-9 months of systematic automation roadmap execution."),
            ]
        for p_title, p_desc in points:
            p1 = tf_sb.add_paragraph()
            p1.text = f"• {p_title}"
            p1.font.bold = True
            p1.font.size = Pt(9.5)
            p1.font.color.rgb = COLOR_DARK_NAVY
            p1.space_before = Pt(8)

            p2 = tf_sb.add_paragraph()
            p2.text = f"  {p_desc}"
            p2.font.size = Pt(8.5)
            p2.font.color.rgb = COLOR_TEXT_MUTED
            p2.space_before = Pt(2)

        # -------------------------------------------------------------------------
        # SLIDE 9: 5-LENS MATURITY RADAR & BOTTLENECK DASHBOARD
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(
            prs, "5-Lens Maturity Radar & Root-Cause Bottleneck Dashboard", "5-LENS RADAR", 9
        )
        if chart_bundle and chart_bundle.get("lens_radar") and os.path.isfile(chart_bundle["lens_radar"]):
            slide.shapes.add_picture(chart_bundle["lens_radar"], x + Inches(0.30), y + Inches(0.08), width=w - Inches(0.6))

        # -------------------------------------------------------------------------
        # SLIDE 10: 5-LENS ORTHOGONAL PROFILE ACROSS CAPABILITIES (CHART 2)
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(prs, "5-Lens Orthogonal Diagnostic Profile (0-4 Scale)", "ROOT CAUSE ANALYSIS", 10)

        lens_names = ("knowledge", "process", "metrics", "adoption", "automation")
        if parsed_lenses:
            cats2 = caps
            lens_series = {
                lens: tuple(p[2][lens] for p in parsed_lenses)
                for lens in lens_names
            }
        else:
            cats2 = ["Allocation", "Forecasting", "Commitments", "Workload", "Unit Econ", "Governance"]
            lens_series = {
                "knowledge": (3, 3, 4, 3, 2, 3),
                "process": (3, 3, 3, 2, 2, 3),
                "metrics": (3, 3, 4, 2, 2, 3),
                "adoption": (2, 3, 3, 2, 2, 3),
                "automation": (2, 2, 2, 2, 1, 2),
            }

        chart_data2 = CategoryChartData()
        chart_data2.categories = cats2
        for lens in lens_names:
            chart_data2.add_series(f"{lens.capitalize()} (0-4)", lens_series[lens])

        ch2_w = Inches(11.7)
        ch2_h = Inches(4.2)
        ch2_shape = slide.shapes.add_chart(
            XL_CHART_TYPE.COLUMN_CLUSTERED, x, y, ch2_w, ch2_h, chart_data2
        )
        ch2 = ch2_shape.chart
        ch2.has_legend = True
        ch2.legend.position = XL_LEGEND_POSITION.TOP
        ch2.legend.include_in_layout = False

        # Takeaway footer banner below chart
        banner_y = y + ch2_h + Inches(0.2)
        banner_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, banner_y, w, Inches(0.85))
        banner_box.fill.solid()
        banner_box.fill.fore_color.rgb = COLOR_ROYAL_BLUE
        banner_box.line.color.rgb = COLOR_PRIMARY_BLUE

        lens_averages = {
            lens: round(sum(vals) / len(vals), 1) if vals else 0.0
            for lens, vals in lens_series.items()
        }
        bottleneck_lens = min(lens_averages, key=lambda lens: lens_averages[lens])
        other_lenses = [lens for lens in lens_names if lens != bottleneck_lens]

        tf_bb = banner_box.text_frame
        tf_bb.word_wrap = True
        p_bb = tf_bb.paragraphs[0]
        p_bb.text = (
            f"★ KEY LENS DIAGNOSTIC: THE PRIMARY BOTTLENECK ACROSS CAPABILITIES IS "
            f"{bottleneck_lens.upper()} (AVG {lens_averages[bottleneck_lens]} / 4.0)"
        )
        p_bb.font.bold = True
        p_bb.font.size = Pt(10)
        p_bb.font.color.rgb = COLOR_WHITE

        p_bb_sub = tf_bb.add_paragraph()
        strongest = ", ".join(f"{lens.capitalize()} (Avg {lens_averages[lens]})" for lens in other_lenses[:2])
        p_bb_sub.text = (
            f"{strongest} are comparatively well established. However, reliance on manual engineering remediation "
            f"creates high operational toil. Transitioning from Crawl/Walk to Run requires embedding policy-as-code guardrails."
        )
        p_bb_sub.font.size = Pt(8.5)
        p_bb_sub.font.color.rgb = RGBColor(226, 232, 240)
        p_bb_sub.space_before = Pt(3)

        # -------------------------------------------------------------------------
        # SLIDE 11: CRITICAL GAPS & RISK ANALYSIS
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(prs, "Critical Vulnerabilities & Governance Gaps", "GAP ANALYSIS", 11)

        obs = data.get("observations_and_findings", [])
        if not obs:
            obs = [
                {"id": "GAP-01", "severity": "High", "domain": "Cost Allocation", "title": "Untagged & Unattributed Spend", "description": "16% of multi-cloud compute and storage lacks cost-center attribution.", "business_impact": "$3.9M annual spend cannot be accurately charged back to business lines."},
                {"id": "GAP-02", "severity": "High", "domain": "Workload Optimization", "title": "Manual Rightsizing Sprints", "description": "Overprovisioned VMs and unattached disks accumulate between quarterly reviews.", "business_impact": "$650k/yr wasted in non-production environments idle during nights/weekends."},
                {"id": "GAP-03", "severity": "Medium", "domain": "Rate Optimization", "title": "On-Demand Spike Exposure", "description": "Predictable seasonal workloads revert to standard on-demand pricing.", "business_impact": "Missed savings of $420k/yr by not utilizing convertible 1-yr commitment mixes."},
                {"id": "GAP-04", "severity": "Medium", "domain": "AI / GenAI Platforms", "title": "Unmonitored GPU & Token Attribution", "description": "GPU cluster slice allocation lacks granular per-model cost attribution.", "business_impact": "Rapidly expanding GenAI expenditure without defined per-query unit margins."},
            ]

        gap_card_w = (w - Inches(0.4)) / 2
        gap_card_h = Inches(2.4)

        for idx, item in enumerate(obs[:4]):
            col_idx = idx % 2
            row_idx = idx // 2
            gx = x + col_idx * (gap_card_w + Inches(0.4))
            gy = y + row_idx * (gap_card_h + Inches(0.3))

            sev = item.get("severity") or "Medium"
            is_high = (sev.lower() == "high")
            card_bg = COLOR_RED_FILL if is_high else COLOR_AMBER_FILL
            card_border = COLOR_RED_TEXT if is_high else COLOR_AMBER_TEXT

            gcard = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, gx, gy, gap_card_w, gap_card_h)
            gcard.fill.solid()
            gcard.fill.fore_color.rgb = card_bg
            gcard.line.color.rgb = card_border

            tf_g = gcard.text_frame
            tf_g.word_wrap = True

            p_h = tf_g.paragraphs[0]
            p_h.text = f"[{item.get('id', 'GAP')}]  {item.get('title', 'Observation')}  ({sev.upper()} SEVERITY)"
            p_h.font.bold = True
            p_h.font.size = Pt(10)
            p_h.font.color.rgb = card_border

            p_dom = tf_g.add_paragraph()
            p_dom.text = f"Domain: {item.get('domain', 'FinOps')} | Impact: {item.get('business_impact', 'Operational loss')}"
            p_dom.font.size = Pt(8.5)
            p_dom.font.bold = True
            p_dom.font.color.rgb = COLOR_DARK_NAVY
            p_dom.space_before = Pt(3)

            p_desc = tf_g.add_paragraph()
            p_desc.text = str(item.get("description", ""))
            p_desc.font.size = Pt(8.5)
            p_desc.font.color.rgb = COLOR_MID_SLATE
            p_desc.space_before = Pt(4)

        # -------------------------------------------------------------------------
        # SLIDE 12: ROI vs. IMPLEMENTATION EFFORT PRIORITIZATION MATRIX
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(
            prs, "ROI vs. Implementation Effort Prioritization Matrix", "PRIORITIZATION MATRIX", 12
        )
        if chart_bundle and chart_bundle.get("roi_matrix") and os.path.isfile(chart_bundle["roi_matrix"]):
            slide.shapes.add_picture(chart_bundle["roi_matrix"], x + Inches(0.25), y + Inches(0.05), width=w - Inches(0.5))

        # -------------------------------------------------------------------------
        # SLIDE 13: PRIORITIZED ACTIONABLE RECOMMENDATIONS
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(prs, "Prioritized Recommendations Backlog", "ACTION PLAN", 13)

        recs = data.get("actionable_recommendations", [])
        rec_rows = []
        if recs:
            for r in recs[:6]:
                rec_rows.append([
                    r.get("id", "REC"),
                    r.get("priority", "P1"),
                    r.get("domain", "FinOps"),
                    r.get("title", ""),
                    r.get("effort", "Medium"),
                    r.get("financial_impact", "High"),
                    r.get("horizon", "30-60-90d"),
                ])
        else:
            rec_rows = [
                ["REC-01", "P1", "Cost Allocation", "Enforce Tag-on-Create Policies (SCPs / Azure Policy)", "Low", "$780k Savings", "Quick Win"],
                ["REC-02", "P1", "Rate Optimization", "Expand 3-Yr Compute Savings Plans to 85% Baseline", "Low", "$1.2M Savings", "Quick Win"],
                ["REC-03", "P2", "Workload Optimization", "Deploy Automated Non-Prod Shutdown Schedules", "Medium", "$480k Savings", "30-60-90d"],
                ["REC-04", "P2", "AI & Data Platforms", "Implement Token-Level Rate Limiting & Prompt Caching", "Medium", "$320k Savings", "30-60-90d"],
                ["REC-05", "P3", "Unit Economics", "Automate Real-Time Cost Per Transaction Telemetry", "High", "Strategic Margin", "Strategic"],
                ["REC-06", "P3", "FinOps Practice", "Institutionalize Infracost CI/CD Shift-Left Reviews", "Medium", "Risk Reduction", "Strategic"],
            ]

        r_headers = ["ID", "Priority", "Domain", "Action Title", "Effort", "Financial Impact", "Horizon"]
        r_widths = [Inches(1.0), Inches(1.1), Inches(2.2), Inches(3.6), Inches(1.1), Inches(1.5), Inches(1.2)]
        _add_styled_table(slide, x, y, w, Inches(4.8), r_headers, rec_rows, r_widths)

        # -------------------------------------------------------------------------
        # SLIDE 14: PHASED IMPLEMENTATION ROADMAP
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(prs, "Phased Implementation Timeline & Value Realization", "ROADMAP", 14)

        phase_w = (w - Inches(0.4)) / 3
        phase_h = Inches(5.0)

        phases_data = [
            ("PHASE 1: QUICK WINS", "Days 0 – 30", COLOR_PRIMARY_BLUE, [
                ("Preventative Deny Policies", "Deploy AWS SCPs & Azure Policy to block untagged resources at deploy time."),
                ("Rate Optimization Uplift", "Execute initial 1-year and 3-year Compute Savings Plans for baseline compute."),
                ("Orphaned Storage Sweep", "Automate cleanup of unattached EBS volumes and unreferenced Azure managed disks."),
            ]),
            ("PHASE 2: FOUNDATIONS", "Days 30 – 90", COLOR_TEAL, [
                ("Automated Nightly Shutdowns", "Implement scheduled stop/start Lambdas and Azure Automation for non-prod."),
                ("Dynamic ML Forecasting", "Replace quarterly spreadsheets with rolling 12-month ML forecasts in BigQuery."),
                ("GenAI Token Governance", "Deploy LiteLLM proxy with semantic caching to eliminate redundant API calls."),
            ]),
            ("PHASE 3: SCALE & CULTURE", "Days 90 – 180+", COLOR_ROYAL_BLUE, [
                ("CI/CD Shift-Left Costing", "Integrate Infracost PR comments into GitHub Actions for real-time visibility."),
                ("Automated Unit Economics", "Stream transaction telemetry into billing exports for COGS unit margin visibility."),
                ("ESG Carbon Footprint", "Incorporate operational carbon data into executive FinOps KPI reviews."),
            ]),
        ]

        for idx, (p_title, p_time, accent_col, p_actions) in enumerate(phases_data):
            px = x + idx * (phase_w + Inches(0.2))

            p_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, px, y, phase_w, phase_h)
            p_card.fill.solid()
            p_card.fill.fore_color.rgb = COLOR_CARD_BG
            p_card.line.color.rgb = COLOR_CARD_BORDER

            p_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, px + Inches(0.1), y + Inches(0.1), phase_w - Inches(0.2), Inches(0.85))
            p_bar.fill.solid()
            p_bar.fill.fore_color.rgb = accent_col
            p_bar.line.fill.background()

            tf_pb = p_bar.text_frame
            tf_pb.word_wrap = True
            p_t1 = tf_pb.paragraphs[0]
            p_t1.text = p_title
            p_t1.font.bold = True
            p_t1.font.size = Pt(11)
            p_t1.font.color.rgb = COLOR_WHITE
            p_t1.alignment = PP_ALIGN.CENTER

            p_t2 = tf_pb.add_paragraph()
            p_t2.text = p_time
            p_t2.font.size = Pt(8.5)
            p_t2.font.color.rgb = RGBColor(226, 232, 240)
            p_t2.alignment = PP_ALIGN.CENTER
            p_t2.space_before = Pt(2)

            tf_card = p_card.text_frame
            tf_card.word_wrap = True
            tf_card.paragraphs[0].text = ""

            for a_name, a_desc in p_actions:
                p_a1 = tf_card.add_paragraph()
                p_a1.text = f"▶  {a_name}"
                p_a1.font.bold = True
                p_a1.font.size = Pt(9.5)
                p_a1.font.color.rgb = COLOR_DARK_NAVY
                p_a1.space_before = Pt(12)

                p_a2 = tf_card.add_paragraph()
                p_a2.text = a_desc
                p_a2.font.size = Pt(8.5)
                p_a2.font.color.rgb = COLOR_MID_SLATE
                p_a2.space_before = Pt(3)

        # -------------------------------------------------------------------------
        # SLIDE 15: FINOPS ADOPTION PLAYBOOK & CHANGE MANAGEMENT (OCM)
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(
            prs, "FinOps 3-Stage Adoption Playbook & Change Management (OCM)", "ADOPTION PLAYBOOK", 15
        )
        if chart_bundle and chart_bundle.get("adoption_playbook") and os.path.isfile(chart_bundle["adoption_playbook"]):
            slide.shapes.add_picture(chart_bundle["adoption_playbook"], x + Inches(0.45), y - Inches(0.05), height=Inches(5.35))

        # -------------------------------------------------------------------------
        # SLIDE 16: CONCLUSION & GOVERNANCE CADENCE
        # -------------------------------------------------------------------------
        slide, x, y, w, h = _add_content_slide(prs, "Governance Framework & Immediate Next Steps", "CALL TO ACTION", 16)

        c_box_w = (w - Inches(0.4)) / 2
        c_box_h = Inches(4.8)

        box_l = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, c_box_w, c_box_h)
        box_l.fill.solid()
        box_l.fill.fore_color.rgb = COLOR_CARD_BG
        box_l.line.color.rgb = COLOR_CARD_BORDER
        tf_l = box_l.text_frame
        tf_l.word_wrap = True
        p_lh = tf_l.paragraphs[0]
        p_lh.text = "FINOPS GOVERNANCE OPERATING MODEL"
        p_lh.font.bold = True
        p_lh.font.size = Pt(11)
        p_lh.font.color.rgb = COLOR_ROYAL_BLUE

        gov_points = [
            ("Monthly Steering Committee", "Executive sponsorship meeting (CIO, CFO, VP Cloud) to review variance and OKRs."),
            ("Weekly Optimization Working Group", "Embedded squad champions & FinOps CoE reviewing rightsizing and commitment targets."),
            ("Bi-Weekly Anomaly Triage (<8h SLA)", "Automated anomaly alerts routed directly to engineering channel leads."),
            ("Quarterly Commitment Refresh", "Laddered expiration governance ensuring no more than 30% of commitments renew in a single quarter."),
        ]
        for g_title, g_desc in gov_points:
            p1 = tf_l.add_paragraph()
            p1.text = f"• {g_title}"
            p1.font.bold = True
            p1.font.size = Pt(9.5)
            p1.font.color.rgb = COLOR_DARK_NAVY
            p1.space_before = Pt(10)
            p2 = tf_l.add_paragraph()
            p2.text = f"  {g_desc}"
            p2.font.size = Pt(8.5)
            p2.font.color.rgb = COLOR_TEXT_MUTED
            p2.space_before = Pt(2)

        box_r = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + c_box_w + Inches(0.4), y, c_box_w, c_box_h)
        box_r.fill.solid()
        box_r.fill.fore_color.rgb = COLOR_CARD_BG
        box_r.line.color.rgb = COLOR_CARD_BORDER
        tf_r = box_r.text_frame
        tf_r.word_wrap = True
        p_rh = tf_r.paragraphs[0]
        p_rh.text = "IMMEDIATE 14-DAY ACTION ITEMS"
        p_rh.font.bold = True
        p_rh.font.size = Pt(11)
        p_rh.font.color.rgb = COLOR_PRIMARY_BLUE

        imm_actions = [
            ("1. Steering Committee Sign-Off", "Formalize FinOps charter and sponsor adoption of mandatory cost-allocation tags."),
            ("2. Lock 1-Yr / 3-Yr Commitment Mix", "Execute immediate commitment purchase for steady-state baseline compute workloads."),
            ("3. Enable Non-Prod Auto-Shutdown", "Implement nightly stop schedules on dev/test clusters to reduce idle burn."),
            ("4. Operationalize FinOps Agent Toolkit", "Automate weekly questionnaire ingestion, FOCUS normalization, and executive reporting."),
        ]
        for a_title, a_desc in imm_actions:
            p1 = tf_r.add_paragraph()
            p1.text = a_title
            p1.font.bold = True
            p1.font.size = Pt(9.5)
            p1.font.color.rgb = COLOR_DARK_NAVY
            p1.space_before = Pt(10)
            p2 = tf_r.add_paragraph()
            p2.text = a_desc
            p2.font.size = Pt(8.5)
            p2.font.color.rgb = COLOR_TEXT_MUTED
            p2.space_before = Pt(2)

        # -------------------------------------------------------------------------
        # SLIDE 17: SUMMARY, CONCLUSION & Q&A
        # -------------------------------------------------------------------------
        _add_summary_qa_slide(
            prs,
            f"{org_name} is at {overall_mat.upper()} maturity ({mat_score} / 5.0 vs. {bench_score} benchmark), "
            f"targeting {target_score} / 5.0 with a {savings} savings opportunity on {spend} annual spend.",
            [
                "Aligned with the official FinOps Foundation Framework & Playbook (CC BY 4.0) across 4 Domains and 22 Capabilities.",
                "CFO Savings Waterfall & ROI/Effort Matrix prioritize immediate high-return initiatives.",
                "5-Lens Radar & Orthogonal diagnostics isolate systemic automation and process bottlenecks.",
                "3-Stage Adoption Playbook, OCM curve, and 180-day roadmap govern federated rollout.",
            ],
            "CLOUD FINANCIAL MANAGEMENT (FINOPS)",
            17,
        )

        # Save
        out_path = paths.output_path(f"{safe_filename_component(org_name)}_FinOps_Executive_Deck.pptx")
        prs.save(out_path)
        logger.info("Saved FinOps executive deck: %s", out_path)
        return out_path
    finally:
        # generate_finops_chart_bundle now caches by content hash (see its
        # own docstring) so the Word report builder can reuse this same
        # chart_dir for the same data instead of re-rendering from
        # scratch -- cleanup is owned by that cache's own bounded
        # eviction, not by this one caller.
        pass


# ==============================================================================
# GENERIC & DESIGN DECK GENERATORS
# ==============================================================================

def generate_design_deck(data: Dict[str, Any], process_name: str = "Architecture") -> str:
    """Builds a professional Executive Architecture & High-Level Design slide deck (.pptx)."""
    prs = _init_widescreen_presentation()
    meta = data.get("document_metadata", {})
    sys_name = meta.get("system_name") or meta.get("title") or process_name
    title = f"{sys_name} — High-Level Architecture Overview"
    subtitle = "System Context, Component Architecture, Non-Functional Requirements, and Delivery Roadmap"

    metadata_cards = [
        ("System Name", sys_name),
        ("Architect", meta.get("author", "Principal Enterprise Architect")),
        ("Status / Version", f"{meta.get('status', 'Approved')} (v{meta.get('version', '1.0')})"),
        ("Date", meta.get("date", datetime.now().strftime("%Y-%m-%d"))),
    ]
    _add_cover_slide(prs, title, subtitle, "SYSTEM ARCHITECTURE DESIGN (HLD)", metadata_cards)

    # Slide 2: Agenda
    _add_agenda_slide(prs, [
        "Executive Architecture Summary & Strategic Goals",
        "Core Components & Technology Stack",
        "Non-Functional Requirements & Performance Benchmarks",
        "Resilience, High Availability & Security Posture",
        "Key Architectural Decision Records (ADRs)",
        "Phased Implementation & Delivery Roadmap",
        "Architecture Governance & 14-Day Delivery Kickoff",
        "Summary, Conclusion & Q&A",
    ], "SYSTEM ARCHITECTURE DESIGN (HLD)", 2)

    # Slide 3: Executive Summary & Goals
    slide, x, y, w, h = _add_content_slide(prs, "Executive Architecture Summary & Strategic Goals", "ARCHITECTURE", 3)
    # CONFIRMED AS A REAL BUG: neither "executive_summary" nor
    # "system_overview" exists anywhere in the real design schema -- real
    # narrative content lives at business_context.purpose, so this always
    # fell back to the generic placeholder sentence regardless of input.
    exec_text = (
        data.get("business_context", {}).get("purpose")
        or "High-performance enterprise architecture designed for cloud scalability."
    )
    _add_kpi_card(slide, x, y, Inches(3.6), Inches(1.3), "Cloud Native", "Architecture Style", "Microservices & Event-Driven", COLOR_ROYAL_BLUE)
    _add_kpi_card(slide, x + Inches(3.9), y, Inches(3.6), Inches(1.3), "99.99%", "Target Availability", "Multi-Region Active-Active", COLOR_PRIMARY_BLUE)
    _add_kpi_card(slide, x + Inches(7.8), y, Inches(3.9), Inches(1.3), "< 120 ms", "P99 Latency Target", "Global Edge Acceleration", COLOR_TEAL)

    # Architecture Overview Box
    y_box = y + Inches(1.6)
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y_box, w, Inches(3.6))
    box.fill.solid()
    box.fill.fore_color.rgb = COLOR_CARD_BG
    box.line.color.rgb = COLOR_CARD_BORDER
    tf = box.text_frame
    tf.word_wrap = True
    p1 = tf.paragraphs[0]
    p1.text = "SYSTEM CONTEXT & KEY ARCHITECTURAL TENETS"
    p1.font.bold = True
    p1.font.size = Pt(11)
    p1.font.color.rgb = COLOR_ROYAL_BLUE

    p2 = tf.add_paragraph()
    p2.text = str(exec_text)
    p2.font.size = Pt(10)
    p2.font.color.rgb = COLOR_DARK_NAVY
    p2.space_before = Pt(8)

    # Slide 3: Technology Stack & Core Components
    slide, x, y, w, h = _add_content_slide(prs, "Core Components & Technology Stack", "COMPONENT TOPOLOGY", 4)
    # Real components live at high_level_design.components (and
    # low_level_design.components as a fallback) per design_json.py's own
    # schema -- CONFIRMED AS A REAL BUG: this used to look at top-level
    # "components"/"services" keys, which don't exist anywhere in the real
    # schema, so every real design deck silently showed these placeholder
    # rows instead of the project's actual architecture.
    components = (
        data.get("high_level_design", {}).get("components")
        or data.get("low_level_design", {}).get("components")
        or [
            {"component_name": "API Gateway & Edge", "technology_stack": ["Envoy / Cloudflare"], "description": "Traffic routing, rate limiting, and mTLS termination"},
            {"component_name": "Core Business Services", "technology_stack": ["Go / Python Microservices"], "description": "Containerized workloads on Kubernetes (EKS/AKS/GKE)"},
            {"component_name": "Event Streaming", "technology_stack": ["Apache Kafka / Event Hubs"], "description": "Asynchronous event ingestion and CQRS event sourcing"},
            {"component_name": "State & Persistence", "technology_stack": ["PostgreSQL & Redis Cache"], "description": "Transactional integrity with distributed caching"},
        ]
    )
    comp_rows = [
        [
            c.get("component_name") or "Service",
            ", ".join(c["technology_stack"]) if isinstance(c.get("technology_stack"), list) and c["technology_stack"] else "Standard",
            c.get("description") or "Core capability",
        ]
        for c in components[:6]
    ]
    _add_styled_table(slide, x, y, w, Inches(4.8), ["Component / Layer", "Technology Selection", "Primary Operational Responsibility"], comp_rows, [Inches(3.2), Inches(3.2), Inches(5.3)])

    # Slide 4: Non-Functional Requirements & Performance Benchmarks
    slide, x, y, w, h = _add_content_slide(prs, "Non-Functional Requirements & Performance Benchmarks", "BENCHMARKS", 5)
    chart_data = CategoryChartData()
    chart_data.categories = ["Availability (%)", "Peak Load (kRPS)", "P99 Latency (ms/10)", "Failover Time (mins)"]
    chart_data.add_series("Target Benchmark", (99.99, 50.0, 12.0, 15.0))
    chart_data.add_series("Architectural Baseline", (99.95, 35.0, 18.0, 45.0))
    chart_shape = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, x, y, Inches(7.5), Inches(4.8), chart_data
    )
    chart = chart_shape.chart
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.TOP
    chart.legend.include_in_layout = False

    # Right side: Benchmark callouts
    side_x = x + Inches(7.8)
    _add_kpi_card(slide, side_x, y, Inches(3.9), Inches(1.4), "RTO < 15m", "Disaster Recovery SLA", "Automated DNS failover across regions", COLOR_ROYAL_BLUE)
    _add_kpi_card(slide, side_x, y + Inches(1.65), Inches(3.9), Inches(1.4), "RPO < 1m", "Data Loss Objective", "Synchronous multi-AZ WAL replication", COLOR_TEAL)
    _add_kpi_card(slide, side_x, y + Inches(3.3), Inches(3.9), Inches(1.4), "100k conn", "Edge Concurrency", "Zero-trust session termination", COLOR_PRIMARY_BLUE)

    # Slide 5: Resilience, Fault Tolerance & Security
    slide, x, y, w, h = _add_content_slide(prs, "Resilience, High Availability & Security Posture", "GOVERNANCE & SECURITY", 6)
    card_w = Inches(5.7)
    card_h = Inches(4.8)

    # Card 1: High Availability & DR
    c1 = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, card_w, card_h)
    c1.fill.solid()
    c1.fill.fore_color.rgb = COLOR_CARD_BG
    c1.line.color.rgb = COLOR_CARD_BORDER
    tf1 = c1.text_frame
    tf1.word_wrap = True
    p = tf1.paragraphs[0]
    p.text = "HIGH AVAILABILITY & DISASTER RECOVERY"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_ROYAL_BLUE

    dr_items = [
        ("Multi-Region Active-Active", "Stateless edge routing with dynamic failover between primary and secondary regions."),
        ("Automated Circuit Breaking", "Envoy sidecar proxies isolate degraded microservices to prevent cascading brownouts."),
        ("State Synchronization", "Cross-region read replicas with asynchronous streaming replication and automated promotion."),
        ("Chaos Engineering", "Quarterly automated fault injection tests (network partition, node termination, AZ loss)."),
    ]
    for h_txt, b_txt in dr_items:
        p1 = tf1.add_paragraph()
        p1.text = f"• {h_txt}: "
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(8)
        run = p1.add_run()
        run.text = b_txt
        run.font.bold = False
        run.font.color.rgb = COLOR_MID_SLATE

    # Card 2: Security & Compliance
    c2 = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + Inches(6.0), y, card_w, card_h)
    c2.fill.solid()
    c2.fill.fore_color.rgb = COLOR_CARD_BG
    c2.line.color.rgb = COLOR_CARD_BORDER
    tf2 = c2.text_frame
    tf2.word_wrap = True
    p = tf2.paragraphs[0]
    p.text = "ZERO-TRUST SECURITY & COMPLIANCE POSTURE"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_TEAL

    sec_items = [
        ("Mutual TLS (mTLS)", "Strict cryptographic identity verification across all internal microservice-to-microservice traffic."),
        ("Secrets & Key Management", "Automated 90-day key rotation via Hardware Security Modules (AWS KMS / Azure Key Vault / GCP Cloud KMS)."),
        ("Identity & Access Management", "Least-privilege short-lived OIDC workload identity federation without static credentials."),
        ("Compliance Guardrails", "Infrastructure-as-Code policy enforcement (OPA / Terraform Guardrails) blocking unencrypted storage."),
    ]
    for h_txt, b_txt in sec_items:
        p1 = tf2.add_paragraph()
        p1.text = f"• {h_txt}: "
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(8)
        run = p1.add_run()
        run.text = b_txt
        run.font.bold = False
        run.font.color.rgb = COLOR_MID_SLATE

    # Slide 6: Architectural Decision Records (ADRs)
    slide, x, y, w, h = _add_content_slide(prs, "Key Architectural Decision Records (ADRs)", "TRADE-OFF ANALYSIS", 7)
    adr_rows = [
        ["ADR-001", "Database Architecture", "Distributed PostgreSQL with Read Replicas", "NoSQL (DynamoDB/Cosmos)", "ACID compliance for core ledger; sub-millisecond cache", "APPROVED"],
        ["ADR-002", "Service Communication", "gRPC / Protobuf for Internal RPC", "REST / JSON over HTTP/1.1", "70% payload compression and bi-directional streaming", "APPROVED"],
        ["ADR-003", "Asynchronous Ingestion", "Apache Kafka Event Bus with Schema Registry", "Cloud Native SQS/PubSub", "Strict partition ordering, log retention, and replayability", "APPROVED"],
        ["ADR-004", "Edge Security Gateway", "Envoy-based API Gateway with WAF Integration", "Managed Cloud Gateway", "Sub-millisecond routing and unified multi-cloud consistency", "APPROVED"],
    ]
    _add_styled_table(
        slide, x, y, w, Inches(4.8),
        ["ADR Ref", "Architecture Domain", "Decision Taken", "Alternatives Considered", "Trade-Off Rationale", "Status"],
        adr_rows,
        [Inches(1.2), Inches(2.2), Inches(2.7), Inches(2.2), Inches(2.5), Inches(1.0)]
    )

    # Slide 7: Phased Delivery & Migration Roadmap
    slide, x, y, w, h = _add_content_slide(prs, "Phased Implementation & Delivery Roadmap", "DELIVERY MILESTONES", 8)
    roadmaps = [
        ("Phase 1: Foundation (0-30 Days)", "Core Infrastructure & Edge Ingress", [
            ("Core VPC & Subnets", "Deploy multi-region network infrastructure via Terraform"),
            ("Kubernetes Clusters", "Stand up managed Kubernetes with GitOps pipelines"),
            ("Secrets & KMS", "Establish automated secret rotation and mTLS mesh"),
        ], COLOR_ROYAL_BLUE),
        ("Phase 2: Workloads (30-90 Days)", "Microservices Migration & Data Pipelines", [
            ("Service Porting", "Containerize and deploy core transactional microservices"),
            ("Kafka Event Streams", "Initialize event streaming topic topology and schema registry"),
            ("Data Migration", "Execute zero-downtime database replication cutover"),
        ], COLOR_PRIMARY_BLUE),
        ("Phase 3: Scale (90-180 Days)", "Multi-Region Active-Active & Optimization", [
            ("Global Failover", "Validate automated cross-region latency-based routing"),
            ("Chaos Audits", "Execute automated chaos engineering game-days"),
            ("FinOps Governance", "Implement automated rightsizing and Savings Plan coverage"),
        ], COLOR_TEAL),
    ]
    # CONFIRMED AS A REAL BUG: a hardcoded col_w (3.8in x 3 + 0.25in
    # gap x 2 = 11.9in) was wider than the 11.7in content canvas these
    # cards are drawn on, overflowing the right margin by 0.2in on
    # every roadmap slide. Deriving col_w from the real canvas width w
    # keeps 3 equal columns inside the actual available space.
    gap = Inches(0.25)
    col_w = int((w - 2 * gap) / 3)
    for i, (p_title, p_sub, deliverables, p_color) in enumerate(roadmaps):
        c_x = x + i * (col_w + gap)
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, c_x, y, col_w, Inches(4.8))
        card.fill.solid()
        card.fill.fore_color.rgb = COLOR_CARD_BG
        card.line.color.rgb = p_color
        card.line.width = Pt(1.5)

        tf = card.text_frame
        tf.word_wrap = True
        p0 = tf.paragraphs[0]
        p0.text = p_title
        p0.font.bold = True
        p0.font.size = Pt(12)
        p0.font.color.rgb = p_color

        p_s = tf.add_paragraph()
        p_s.text = p_sub
        p_s.font.size = Pt(9.5)
        p_s.font.color.rgb = COLOR_TEXT_MUTED
        p_s.space_before = Pt(2)

        for d_title, d_desc in deliverables:
            pd = tf.add_paragraph()
            pd.text = f"▸ {d_title}"
            pd.font.bold = True
            pd.font.size = Pt(10)
            pd.font.color.rgb = COLOR_DARK_NAVY
            pd.space_before = Pt(12)

            pb = tf.add_paragraph()
            pb.text = d_desc
            pb.font.size = Pt(8.5)
            pb.font.color.rgb = COLOR_MID_SLATE
            pb.space_before = Pt(2)

    # Slide 8: Governance, Review Approvals & Sign-off
    slide, x, y, w, h = _add_content_slide(prs, "Architecture Governance & 14-Day Delivery Kickoff", "IMMEDIATE ACTIONS", 9)
    half_w = Inches(5.7)

    # Left: ARB Sign-off
    box_l = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, half_w, Inches(4.8))
    box_l.fill.solid()
    box_l.fill.fore_color.rgb = COLOR_CARD_BG
    box_l.line.color.rgb = COLOR_CARD_BORDER
    tf_l = box_l.text_frame
    tf_l.word_wrap = True
    p = tf_l.paragraphs[0]
    p.text = "ARCHITECTURE REVIEW BOARD (ARB) POSTURE"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_ROYAL_BLUE

    arb_items = [
        ("Architecture Approval Status", "Unanimously approved with zero outstanding P0 compliance objections."),
        ("Cloud Infrastructure Standards", "100% compliant with enterprise multi-region networking and egress controls."),
        ("Security Sign-off", "Information Security (InfoSec) pre-flight review approved for production migration."),
        ("Observability SLA", "OpenTelemetry distributed tracing instrumented across all service boundaries."),
    ]
    for h_txt, b_txt in arb_items:
        p1 = tf_l.add_paragraph()
        p1.text = f"✓ {h_txt}: "
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_GREEN_TEXT
        p1.space_before = Pt(8)
        run = p1.add_run()
        run.text = b_txt
        run.font.bold = False
        run.font.color.rgb = COLOR_DARK_NAVY

    # Right: Immediate Next Steps
    box_r = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + Inches(6.0), y, half_w, Inches(4.8))
    box_r.fill.solid()
    box_r.fill.fore_color.rgb = COLOR_CARD_BG
    box_r.line.color.rgb = COLOR_PRIMARY_BLUE
    box_r.line.width = Pt(1.5)
    tf_r = box_r.text_frame
    tf_r.word_wrap = True
    p = tf_r.paragraphs[0]
    p.text = "IMMEDIATE 14-DAY KICKOFF PLAN"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_PRIMARY_BLUE

    actions = [
        ("Days 1-3: Repo Scaffolding", "Initialize Infrastructure-as-Code repository with automated PR linting."),
        ("Days 4-7: Sandbox Network", "Provision non-production transit gateways and isolated sandbox VPCs."),
        ("Days 8-10: CI/CD Pipeline", "Deploy automated container build, vulnerability scan, and deployment jobs."),
        ("Days 11-14: PoC Cutover", "Deploy initial edge canary service to validate end-to-end mTLS routing."),
    ]
    for a_title, a_desc in actions:
        p1 = tf_r.add_paragraph()
        p1.text = a_title
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        p2 = tf_r.add_paragraph()
        p2.text = a_desc
        p2.font.size = Pt(8.5)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(2)

    # Slide 10: Summary, Conclusion & Q&A
    _add_summary_qa_slide(
        prs,
        f"{sys_name}'s architecture is reviewed and ready to proceed, with resilience, security, and "
        f"delivery milestones defined below.",
        [
            "Core components, technology stack, and non-functional targets are documented and benchmarked.",
            "Resilience, high-availability, and security posture have been assessed against governance guardrails.",
            "Key architectural decision records (ADRs) capture the trade-offs behind this design.",
            "A phased delivery roadmap and 14-day kickoff plan are ready to execute.",
        ],
        "SYSTEM ARCHITECTURE DESIGN (HLD)",
        10,
    )

    out_path = paths.output_path(f"{safe_filename_component(sys_name)}_Executive_Deck.pptx")
    prs.save(out_path)
    logger.info("Saved design executive deck: %s", out_path)
    return out_path


def generate_process_deck(data: Dict[str, Any], process_name: str = "Process") -> str:
    """Builds a professional Process Engineering & Optimization Executive Slide Deck (.pptx)."""
    prs = _init_widescreen_presentation()
    p_name = data.get("process_name") or process_name
    title = f"{p_name} — Process Optimization Overview"
    subtitle = "Operational Flow, Cycle Time Metrics, Automation Opportunities, and Governance"

    metadata_cards = [
        ("Process Name", p_name),
        ("Owner", data.get("process_owner", "Process Engineering Lead")),
        ("Target SLA", data.get("target_sla", "< 24 Hours")),
        ("Date", datetime.now().strftime("%Y-%m-%d")),
    ]
    _add_cover_slide(prs, title, subtitle, "BUSINESS PROCESS ENGINEERING", metadata_cards)

    # Slide 2: Agenda
    _add_agenda_slide(prs, [
        "Operational Baseline & Cycle Time Metrics",
        "Stage-by-Stage Cycle Time & Duration Breakdown",
        "Critical Process Bottlenecks & Friction Points",
        "Prioritized Automation & Optimization Opportunities",
        "Continuous Process Re-Engineering Roadmap",
        "Operating Model, RACI Governance & Next Steps",
        "Summary, Conclusion & Q&A",
    ], "BUSINESS PROCESS ENGINEERING", 2)

    # Slide 3: Process Metrics & KPI Overview
    slide, x, y, w, h = _add_content_slide(prs, "Operational Baseline & Cycle Time Metrics", "PROCESS HEALTH", 3)
    _add_kpi_card(slide, x, y, Inches(3.6), Inches(1.3), "4.2 Days", "Current Cycle Time", "End-to-End Elapsed Duration", COLOR_ROYAL_BLUE)
    _add_kpi_card(slide, x + Inches(3.9), y, Inches(3.6), Inches(1.3), "1.5 Days", "Target Optimized SLA", "Targeting 64% Velocity Uplift", COLOR_TEAL)
    _add_kpi_card(slide, x + Inches(7.8), y, Inches(3.9), Inches(1.3), "72%", "Automation Potential", "RPA & Agentic Task Hand-off", COLOR_PRIMARY_BLUE)

    steps = data.get("steps") or data.get("process_steps") or [
        {"name": "1. Intake & Validation", "actor": "Portal / Agent", "duration": "15 mins", "status": "Automated"},
        {"name": "2. Risk & Compliance Check", "actor": "Compliance Engine", "duration": "2 hours", "status": "Developing"},
        {"name": "3. Stakeholder Review", "actor": "Business Analyst", "duration": "1.5 days", "status": "Manual Toil"},
        {"name": "4. Execution & Fulfillment", "actor": "Core Backend", "duration": "4 hours", "status": "Automated"},
    ]
    step_rows = [[s.get("name", "Step"), s.get("actor", "System"), s.get("duration", "N/A"), s.get("status", "Active")] for s in steps[:6]]
    _add_styled_table(slide, x, y + Inches(1.6), w, Inches(3.6), ["Step Name", "Executing Role / System", "Current Duration", "Automation Posture"], step_rows, [Inches(3.8), Inches(2.8), Inches(2.5), Inches(2.6)])

    # Slide 3: Cycle Time Breakdown & Simulation
    slide, x, y, w, h = _add_content_slide(prs, "Stage-by-Stage Cycle Time & Duration Breakdown", "SIMULATION METRICS", 4)
    chart_data = CategoryChartData()
    chart_data.categories = ["Intake", "Triage & Validation", "Approvals", "Fulfillment", "Audit & Close"]
    chart_data.add_series("Current Duration (Hours)", (4.0, 12.0, 36.0, 18.0, 8.0))
    chart_data.add_series("Target Optimized (Hours)", (0.5, 2.0, 4.0, 4.0, 1.0))
    chart_shape = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, x, y, Inches(7.5), Inches(4.8), chart_data
    )
    chart = chart_shape.chart
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.TOP
    chart.legend.include_in_layout = False

    side_x = x + Inches(7.8)
    _add_kpi_card(slide, side_x, y, Inches(3.9), Inches(1.4), "- 71 Hrs", "Net Duration Reduction", "From 78 hrs down to 11.5 hrs elapsed", COLOR_TEAL)
    _add_kpi_card(slide, side_x, y + Inches(1.65), Inches(3.9), Inches(1.4), "94.5%", "First-Time-Right Rate", "Reduced rework via automated gates", COLOR_PRIMARY_BLUE)
    _add_kpi_card(slide, side_x, y + Inches(3.3), Inches(3.9), Inches(1.4), "$185k/yr", "Estimated Toil Savings", "Annualized labor hour recuperation", COLOR_ROYAL_BLUE)

    # Slide 4: Process Bottlenecks & Friction Points
    slide, x, y, w, h = _add_content_slide(prs, "Critical Process Bottlenecks & Friction Points", "ROOT CAUSE ANALYSIS", 5)
    b_card_w = Inches(5.7)
    b_card_h = Inches(2.3)

    bottlenecks = [
        ("Manual Approval Queues", "P1 - HIGH DELAY", "Stakeholder reviews sit in queue without automated escalation SLAs.", "Average 36-hour delay waiting for secondary sign-off.", COLOR_RED_TEXT, COLOR_RED_FILL),
        ("Fragmented Intake Formats", "P1 - HIGH TOIL", "Requests arrive via email, chat, and unstructured forms requiring manual transcription.", "15% error rate on input validation requiring rework.", COLOR_RED_TEXT, COLOR_RED_FILL),
        ("Legacy Batch Handoffs", "P2 - MEDIUM DELAY", "Backend sync runs once daily at midnight rather than real-time event streaming.", "Up to 24 hours elapsed latency before downstream triggering.", COLOR_AMBER_TEXT, COLOR_AMBER_FILL),
        ("Audit Compliance Scramble", "P2 - REWORK RISK", "Audit logging gathered manually at quarter-end from fragmented log files.", "40 hours per quarter of engineering toil preparing audit reports.", COLOR_AMBER_TEXT, COLOR_AMBER_FILL),
    ]
    for i, (b_title, b_badge, b_desc, b_impact, text_c, fill_c) in enumerate(bottlenecks):
        col = i % 2
        row = i // 2
        bx = x + col * Inches(6.0)
        by = y + row * Inches(2.5)

        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, bx, by, b_card_w, b_card_h)
        card.fill.solid()
        card.fill.fore_color.rgb = COLOR_CARD_BG
        card.line.color.rgb = COLOR_CARD_BORDER

        tf = card.text_frame
        tf.word_wrap = True
        p0 = tf.paragraphs[0]
        p0.text = b_title
        p0.font.bold = True
        p0.font.size = Pt(11)
        p0.font.color.rgb = COLOR_DARK_NAVY

        p_desc = tf.add_paragraph()
        p_desc.text = b_desc
        p_desc.font.size = Pt(9)
        p_desc.font.color.rgb = COLOR_MID_SLATE
        p_desc.space_before = Pt(4)

        p_imp = tf.add_paragraph()
        p_imp.text = f"Impact: {b_impact}"
        p_imp.font.bold = True
        p_imp.font.size = Pt(8.5)
        p_imp.font.color.rgb = text_c
        p_imp.space_before = Pt(4)

    # Slide 5: Automation Opportunities Backlog
    slide, x, y, w, h = _add_content_slide(prs, "Prioritized Automation & Optimization Opportunities", "ACTION PLAN", 6)
    auto_rows = [
        ["AUTO-01", "Agentic Intake Parsing", "Multimodal agent extracts and validates structured intake fields", "Agentic AI", "3 Weeks", "High (85% toil reduction)"],
        ["AUTO-02", "Automated Approval Escalation", "Rule-based timeout and delegation engine with mobile push", "Workflow Engine", "2 Weeks", "High (60% wait reduction)"],
        ["AUTO-03", "Real-Time Event Webhook", "Replace nightly batch processing with event-driven Kafka trigger", "API Integration", "4 Weeks", "Medium (24h SLA uplift)"],
        ["AUTO-04", "Continuous Audit Trail", "Write immutable state transitions to central observability store", "Event Logging", "2 Weeks", "High (100% audit readiness)"],
    ]
    _add_styled_table(
        slide, x, y, w, Inches(4.8),
        ["Ref ID", "Opportunity Title", "Technical Implementation", "Technology", "Effort", "Operational Impact"],
        auto_rows,
        [Inches(1.2), Inches(2.4), Inches(3.6), Inches(1.8), Inches(1.2), Inches(1.5)]
    )

    # Slide 6: Continuous Improvement Roadmap
    slide, x, y, w, h = _add_content_slide(prs, "Continuous Process Re-Engineering Roadmap", "ROADMAP", 7)
    p_roadmaps = [
        ("0-30 Days: Quick Wins", "Intake Modernization & Fast Approvals", [
            ("Digital Intake Form", "Standardize input schemas and eliminate unstructured email requests"),
            ("Automated Escalations", "Implement 4-hour SLA auto-escalation for tier-1 approvals"),
        ], COLOR_ROYAL_BLUE),
        ("30-90 Days: Core Automation", "Agentic Orchestration & System Integration", [
            ("Agentic AI Extraction", "Deploy multimodal LLM agent to validate vendor documentation"),
            ("Real-Time Integration", "Connect intake portal directly to core database via REST/gRPC"),
        ], COLOR_PRIMARY_BLUE),
        ("90-180 Days: Continuous Optimization", "Autonomous Monitoring & Scale", [
            ("Predictive Workload Alerting", "Machine learning forecasting of intake volume spikes"),
            ("Self-Healing Workflows", "Automated remediation of transient network/system errors"),
        ], COLOR_TEAL),
    ]
    # CONFIRMED AS A REAL BUG: a hardcoded col_w (3.8in x 3 + 0.25in
    # gap x 2 = 11.9in) was wider than the 11.7in content canvas these
    # cards are drawn on, overflowing the right margin by 0.2in on
    # every roadmap slide. Deriving col_w from the real canvas width w
    # keeps 3 equal columns inside the actual available space.
    gap = Inches(0.25)
    col_w = int((w - 2 * gap) / 3)
    for i, (p_title, p_sub, deliverables, p_color) in enumerate(p_roadmaps):
        c_x = x + i * (col_w + gap)
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, c_x, y, col_w, Inches(4.8))
        card.fill.solid()
        card.fill.fore_color.rgb = COLOR_CARD_BG
        card.line.color.rgb = p_color
        card.line.width = Pt(1.5)

        tf = card.text_frame
        tf.word_wrap = True
        p0 = tf.paragraphs[0]
        p0.text = p_title
        p0.font.bold = True
        p0.font.size = Pt(12)
        p0.font.color.rgb = p_color

        p_s = tf.add_paragraph()
        p_s.text = p_sub
        p_s.font.size = Pt(9.5)
        p_s.font.color.rgb = COLOR_TEXT_MUTED
        p_s.space_before = Pt(2)

        for d_title, d_desc in deliverables:
            pd = tf.add_paragraph()
            pd.text = f"▸ {d_title}"
            pd.font.bold = True
            pd.font.size = Pt(10)
            pd.font.color.rgb = COLOR_DARK_NAVY
            pd.space_before = Pt(14)

            pb = tf.add_paragraph()
            pb.text = d_desc
            pb.font.size = Pt(8.5)
            pb.font.color.rgb = COLOR_MID_SLATE
            pb.space_before = Pt(2)

    # Slide 7: Governance & Immediate Next Steps
    slide, x, y, w, h = _add_content_slide(prs, "Operating Model, RACI Governance & Next Steps", "CALL TO ACTION", 8)
    half_w = Inches(5.7)
    box_l = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, half_w, Inches(4.8))
    box_l.fill.solid()
    box_l.fill.fore_color.rgb = COLOR_CARD_BG
    box_l.line.color.rgb = COLOR_CARD_BORDER
    tf_l = box_l.text_frame
    tf_l.word_wrap = True
    p = tf_l.paragraphs[0]
    p.text = "RACI GOVERNANCE & OPERATIONAL CADENCE"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_ROYAL_BLUE

    raci_items = [
        ("Process Owner", "Accountable (A) for end-to-end SLA compliance, policy changes, and audit sign-off."),
        ("Operations Team", "Responsible (R) for day-to-day intake execution, exceptions, and escalation response."),
        ("Automation Lead", "Consulted (C) on tooling enhancements, API stability, and agentic prompt tuning."),
        ("Executive Sponsors", "Informed (I) via monthly KPI reporting dashboards and SLA trend analytics."),
    ]
    for h_txt, b_txt in raci_items:
        p1 = tf_l.add_paragraph()
        p1.text = f"• {h_txt}: "
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        run = p1.add_run()
        run.text = b_txt
        run.font.bold = False
        run.font.color.rgb = COLOR_MID_SLATE

    box_r = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + Inches(6.0), y, half_w, Inches(4.8))
    box_r.fill.solid()
    box_r.fill.fore_color.rgb = COLOR_CARD_BG
    box_r.line.color.rgb = COLOR_TEAL
    box_r.line.width = Pt(1.5)
    tf_r = box_r.text_frame
    tf_r.word_wrap = True
    p = tf_r.paragraphs[0]
    p.text = "IMMEDIATE 14-DAY KICKOFF PLAN"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_TEAL

    p_actions = [
        ("Days 1-3: Stakeholder Alignment", "Review current cycle time baselines and confirm target SLA thresholds."),
        ("Days 4-7: Form Standardization", "Draft and circulate digital intake schema to eliminate freeform requests."),
        ("Days 8-10: Quick-Win Automation", "Configure automated email parsing and SLA timeout notification alerts."),
        ("Days 11-14: KPI Dashboard Launch", "Publish real-time cycle-time monitoring dashboard for operational leads."),
    ]
    for a_title, a_desc in p_actions:
        p1 = tf_r.add_paragraph()
        p1.text = a_title
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        p2 = tf_r.add_paragraph()
        p2.text = a_desc
        p2.font.size = Pt(8.5)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(2)

    # Slide 9: Summary, Conclusion & Q&A
    _add_summary_qa_slide(
        prs,
        f"{p_name} has a defined optimization path from today's baseline cycle time to the target SLA, "
        f"with RACI governance and a 14-day kickoff plan in place.",
        [
            "Stage-by-stage cycle time and bottleneck analysis identify the highest-friction steps.",
            "Automation opportunities are prioritized by impact and implementation effort.",
            "A continuous re-engineering roadmap sequences near-term and long-term improvements.",
            "Operating-model RACI governance and reporting cadence are defined for ongoing oversight.",
        ],
        "BUSINESS PROCESS ENGINEERING",
        9,
    )

    out_path = paths.output_path(f"{safe_filename_component(p_name)}_Executive_Deck.pptx")
    prs.save(out_path)
    logger.info("Saved process executive deck: %s", out_path)
    return out_path






def generate_togaf_deck(
    data: Optional[Dict[str, Any]] = None,
    process_name: str = "Enterprise Architecture",
) -> str:
    """Generates a 9-slide, executive-ready TOGAF Enterprise Architecture
    PowerPoint presentation deck (.pptx) with:
    - Slide 1: Cover slide
    - Slide 2: Agenda
    - Slide 3: Architecture Vision & Executive Posture (4 KPI metric cards + Vision banner)
    - Slide 4: Cross-Domain Architecture Alignment Matrix (Business, Data, Application, Technology)
    - Slide 5: Architecture Capability Maturity Gap Analysis (Native Clustered Column Chart)
    - Slide 6: Core Architecture Principles & Governance Guardrails (4 Cards)
    - Slide 7: Phased Migration & Work Packages Roadmap (3 Phased Milestone Cards)
    - Slide 8: Architecture Governance & 30-Day Transition Kickoff (ARB Posture & Kickoff Plan)
    - Slide 9: Summary, Conclusion & Q&A
    """
    if data is None:
        data = load_master_togaf_json()

    meta = data.get("document_metadata", {})
    p_name = meta.get("system_name") or meta.get("title") or process_name
    prs = _init_widescreen_presentation()

    # Slide 1: Cover
    metadata_cards = [
        ("Framework", "TOGAF Standard 10th Ed."),
        ("System / Scope", p_name),
        ("Status / Version", f"{meta.get('status', 'Approved')} (v{meta.get('version', '1.0')})"),
        ("Date", meta.get("date", datetime.now().strftime("%Y-%m-%d"))),
    ]
    _add_cover_slide(
        prs,
        title=f"{p_name}: TOGAF Enterprise Architecture",
        subtitle="Executive Architecture Vision, Cross-Domain Target State, and Phased Realization Roadmap",
        category_kicker="ENTERPRISE ARCHITECTURE (TOGAF)",
        metadata_items=metadata_cards,
    )

    # Slide 2: Agenda
    _add_agenda_slide(prs, [
        "Architecture Vision & Executive Posture",
        "Cross-Domain Architecture Alignment Matrix",
        "Enterprise Capability Maturity Gap Analysis",
        "Core Architecture Principles & Guardrails",
        "Phased Implementation & Migration Roadmap",
        "Architecture Governance & 30-Day Transition Kickoff",
        "Summary, Conclusion & Q&A",
    ], "ENTERPRISE ARCHITECTURE (TOGAF)", 2)

    # Slide 3: Vision & Executive Posture
    slide, x, y, w, h = _add_content_slide(prs, "Architecture Vision & Executive Posture", "EXECUTIVE SUMMARY", 3)
    card_w = Inches(2.7)
    gap = Inches(0.2)
    top_y = y

    biz_arch = data.get("business_architecture", {})
    caps = biz_arch.get("capabilities", []) if isinstance(biz_arch, dict) else []
    principles = data.get("architecture_principles", [])
    work_pkgs = data.get("migration_planning", {}).get("work_packages", []) if isinstance(data.get("migration_planning"), dict) else []

    cap_count = f"{len(caps)} Caps" if caps else "12 Caps"
    principle_count = f"{len(principles)} Principles" if principles else "6 Principles"

    _add_kpi_card(slide, x, top_y, card_w, Inches(1.3), "3 - 5 Years", "Strategic Horizon", "Multi-Year Transformation Plan", COLOR_ROYAL_BLUE)
    _add_kpi_card(slide, x + card_w + gap, top_y, card_w, Inches(1.3), "4 Domains", "Governed Domains", "Business, Data, App, Technology", COLOR_PRIMARY_BLUE)
    _add_kpi_card(slide, x + (card_w + gap) * 2, top_y, card_w, Inches(1.3), cap_count, "Target Capabilities", "Mapped Strategic Capabilities", COLOR_TEAL)
    _add_kpi_card(slide, x + (card_w + gap) * 3, top_y, card_w, Inches(1.3), principle_count, "Architecture Policy", "100% Core Governance Adherence", COLOR_INDIGO)

    # Vision Banner Card
    vision_data = data.get("architecture_vision", {})
    vision_stmt = ""
    if isinstance(vision_data, dict):
        vision_stmt = vision_data.get("vision_statement") or vision_data.get("problem_statement") or ""
    if not vision_stmt:
        vision_stmt = f"Deliver a resilient, cloud-native enterprise target architecture for {p_name} that eliminates data silos, enforces strict security boundaries, and accelerates digital capability delivery."

    summary_y = top_y + Inches(1.5)
    s_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, summary_y, w, Inches(3.3))
    s_card.fill.solid()
    s_card.fill.fore_color.rgb = COLOR_CARD_BG
    s_card.line.color.rgb = COLOR_CARD_BORDER
    tf = s_card.text_frame
    tf.word_wrap = True

    p0 = tf.paragraphs[0]
    p0.text = "STRATEGIC ARCHITECTURE VISION & CORE DRIVERS"
    p0.font.bold = True
    p0.font.size = Pt(12)
    p0.font.color.rgb = COLOR_ROYAL_BLUE

    p1 = tf.add_paragraph()
    p1.text = vision_stmt
    p1.font.size = Pt(10)
    p1.font.color.rgb = COLOR_DARK_NAVY
    p1.space_before = Pt(8)

    p2 = tf.add_paragraph()
    p2.text = "Key Business Outcomes Expected:"
    p2.font.bold = True
    p2.font.size = Pt(10.5)
    p2.font.color.rgb = COLOR_DARK_NAVY
    p2.space_before = Pt(12)

    outcomes = [
        ("End-to-End Governance & Protection", "Centralized policy enforcement across tenant accounts and autonomous business units."),
        ("Modernized Data & Integration Fabric", "Elimination of point-to-point batch couplings in favor of event-driven enterprise streaming."),
        ("Accelerated Time-to-Market", "Standardized digital platform foundations reducing new service onboarding from months to days."),
    ]
    for o_title, o_desc in outcomes:
        po = tf.add_paragraph()
        po.text = f"  •  {o_title}: "
        po.font.bold = True
        po.font.size = Pt(9.5)
        po.font.color.rgb = COLOR_ROYAL_BLUE
        po.space_before = Pt(4)
        run = po.add_run()
        run.text = o_desc
        run.font.bold = False
        run.font.color.rgb = COLOR_MID_SLATE

    # Slide 3: Cross-Domain Architecture Alignment Matrix
    slide, x, y, w, h = _add_content_slide(prs, "Cross-Domain Architecture Alignment Matrix", "TARGET STATE MODEL", 4)
    domain_rows = [
        ["Business Architecture", "Fragmented value streams; manual handoffs", "Unified capability map; automated digital value streams", "Agility & Cost Efficiency", "CRITICAL"],
        ["Data Architecture", "Siloed data stores; duplicate master entities", "Canonical data model; governed data mesh & lineage", "Single Source of Truth", "HIGH"],
        ["Application Architecture", "Monolithic core; point-to-point integrations", "Modular microservices; event-driven API gateway", "Scalability & Decoupling", "HIGH"],
        ["Technology Architecture", "Legacy VM sprawl; manual disaster recovery", "Cloud-native multi-region; immutable backup policies", "Resilience & Security", "CRITICAL"],
    ]
    _add_styled_table(
        slide, x, y, w, Inches(4.8),
        ["Architecture Domain", "Baseline State (As-Is)", "Target Architecture (To-Be)", "Strategic Value Drivers", "Priority"],
        domain_rows,
        [Inches(2.4), Inches(2.7), Inches(3.2), Inches(2.2), Inches(1.2)]
    )

    # Slide 4: Architecture Capability Maturity Gap Analysis
    slide, x, y, w, h = _add_content_slide(prs, "Enterprise Capability Maturity Gap Analysis", "BENCHMARK & MATURITY", 5)
    chart_cats = ["Business Agility", "Data Governance", "Application Modularity", "Cloud Platforms", "Cyber Security", "Operations & DevOps"]
    chart_series = [
        ("Current Baseline (As-Is)", [2.1, 1.8, 2.3, 2.5, 2.8, 2.0]),
        ("Target Target (To-Be)", [4.2, 4.4, 4.1, 4.6, 4.8, 4.5]),
    ]
    _add_clustered_column_chart(slide, x, y, Inches(7.2), Inches(4.8), chart_cats, chart_series)

    # Right side: Diagnostic Insights
    box_w = Inches(4.2)
    box_x = x + Inches(7.5)
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, box_x, y, box_w, Inches(4.8))
    box.fill.solid()
    box.fill.fore_color.rgb = COLOR_CARD_BG
    box.line.color.rgb = COLOR_CARD_BORDER

    tf_b = box.text_frame
    tf_b.word_wrap = True
    p0 = tf_b.paragraphs[0]
    p0.text = "MATURITY GAP DIAGNOSTICS"
    p0.font.bold = True
    p0.font.size = Pt(12)
    p0.font.color.rgb = COLOR_ROYAL_BLUE

    gap_bullets = [
        ("Primary Capability Deficit: Data Governance", "Current maturity (1.8/5.0) exhibits lack of centralized master data catalog and automated data lineage, driving substantial compliance overhead."),
        ("High-Impact Transformation: Cloud Platforms", "Target maturity (4.6/5.0) mandates fully declarative IaC pipelines and multi-region immutable storage boundaries to eliminate single points of failure."),
        ("Security & Zero-Trust Alignment", "Cyber security advances to 4.8/5.0 with strict cryptographic isolation, customer-managed KMS keys, and continuous automated posture verification."),
    ]
    for b_title, b_desc in gap_bullets:
        pb = tf_b.add_paragraph()
        pb.text = f"▸ {b_title}"
        pb.font.bold = True
        pb.font.size = Pt(10)
        pb.font.color.rgb = COLOR_DARK_NAVY
        pb.space_before = Pt(10)

        pd = tf_b.add_paragraph()
        pd.text = b_desc
        pd.font.size = Pt(8.5)
        pd.font.color.rgb = COLOR_MID_SLATE
        pd.space_before = Pt(2)

    # Slide 5: Core Architecture Principles & Governance Guardrails
    slide, x, y, w, h = _add_content_slide(prs, "Core Architecture Principles & Guardrails", "ARCHITECTURE GOVERNANCE", 6)
    c_w = Inches(5.7)
    c_h = Inches(2.25)
    g_x = Inches(0.4)
    g_y = Inches(0.3)

    p_cards = [
        ("Principle 1: Centralized Governance & Protection",
         "All enterprise data artifacts and infrastructure assets must adhere to centralized security controls, automated backup schedules, and non-repudiation logging.",
         "Rationale: Prevents autonomous silos from introducing unmonitored risk and irreversible data loss.", COLOR_ROYAL_BLUE),
        ("Principle 2: Cloud First & Elastic Resilience",
         "Target enterprise services must leverage managed, highly available cloud primitives designed for automatic failover and elastic scale.",
         "Rationale: Maximizes infrastructure utilization, eliminates fixed capacity bottlenecks, and guarantees 99.95%+ uptime.", COLOR_PRIMARY_BLUE),
        ("Principle 3: Data as a Governed Enterprise Asset",
         "Data must be classified, cataloged, encrypted in transit and at rest with isolated keys, and managed through automated lifecycle retention policies.",
         "Rationale: Assures regulatory compliance (GDPR, SOC2, HIPAA) while unlocking high-fidelity analytics.", COLOR_TEAL),
        ("Principle 4: Zero Trust Security & Least Privilege",
         "Implicit trust is eliminated across network perimeters. Every workload interaction requires cryptographic mutual authentication and minimal IAM scope.",
         "Rationale: Restricts blast radius in the event of an account or credential compromise.", COLOR_INDIGO),
    ]
    for i, (p_t, p_s, p_r, p_col) in enumerate(p_cards):
        col_idx = i % 2
        row_idx = i // 2
        cx = x + col_idx * (c_w + g_x)
        cy = y + row_idx * (c_h + g_y)

        c = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cx, cy, c_w, c_h)
        c.fill.solid()
        c.fill.fore_color.rgb = COLOR_CARD_BG
        c.line.color.rgb = p_col
        c.line.width = Pt(1.5)

        tf_c = c.text_frame
        tf_c.word_wrap = True
        p0 = tf_c.paragraphs[0]
        p0.text = p_t
        p0.font.bold = True
        p0.font.size = Pt(11)
        p0.font.color.rgb = p_col

        p1 = tf_c.add_paragraph()
        p1.text = p_s
        p1.font.size = Pt(8.5)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(4)

        p2 = tf_c.add_paragraph()
        p2.text = p_r
        p2.font.size = Pt(8.0)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(4)

    # Slide 6: Phased Migration & Work Packages Roadmap
    slide, x, y, w, h = _add_content_slide(prs, "Phased Implementation & Migration Roadmap", "MIGRATION PLANNING", 7)
    t_roadmaps = [
        ("Phase 1: Foundation (0-6 Months)", "Governance Baselines & Core Primitives", [
            ("Dedicated Governance Setup", "Establish centralized architecture management account and baseline SCPs"),
            ("Cryptographic Key Isolation", "Configure independent KMS CMKs with strict cross-account key policies"),
            ("Baseline Policy Enforcement", "Automate compliance scanning across all active tenant workloads"),
        ], COLOR_ROYAL_BLUE),
        ("Phase 2: Platform Modernization (6-18 Months)", "Target Domain Porting & Core Pipelines", [
            ("Cross-Account Backup Automation", "Deploy automated vault replication and immutable lock policies"),
            ("Event-Driven Data Fabric", "Stand up enterprise streaming integration and schema registry"),
            ("Service Decoupling", "Decompose legacy monoliths into domain microservices"),
        ], COLOR_PRIMARY_BLUE),
        ("Phase 3: Target Enterprise Realization (18-36 Months)", "Autonomous Scale & Optimization", [
            ("Legacy Sunsetting", "Complete decommission of on-premise infrastructure and legacy databases"),
            ("Automated Chaos & DR Testing", "Implement continuous automated failover and recovery validation"),
            ("Continuous EA Governance", "Integrate automated Architecture Review Board telemetry into CI/CD"),
        ], COLOR_TEAL),
    ]
    # CONFIRMED AS A REAL BUG: a hardcoded col_w (3.8in x 3 + 0.25in
    # gap x 2 = 11.9in) was wider than the 11.7in content canvas these
    # cards are drawn on, overflowing the right margin by 0.2in on
    # every roadmap slide. Deriving col_w from the real canvas width w
    # keeps 3 equal columns inside the actual available space.
    gap = Inches(0.25)
    col_w = int((w - 2 * gap) / 3)
    for i, (p_title, p_sub, deliverables, p_color) in enumerate(t_roadmaps):
        c_x = x + i * (col_w + gap)
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, c_x, y, col_w, Inches(4.8))
        card.fill.solid()
        card.fill.fore_color.rgb = COLOR_CARD_BG
        card.line.color.rgb = p_color
        card.line.width = Pt(1.5)

        tf = card.text_frame
        tf.word_wrap = True
        p0 = tf.paragraphs[0]
        p0.text = p_title
        p0.font.bold = True
        p0.font.size = Pt(12)
        p0.font.color.rgb = p_color

        p_s = tf.add_paragraph()
        p_s.text = p_sub
        p_s.font.size = Pt(9.5)
        p_s.font.color.rgb = COLOR_TEXT_MUTED
        p_s.space_before = Pt(2)

        for d_title, d_desc in deliverables:
            pd = tf.add_paragraph()
            pd.text = f"▸ {d_title}"
            pd.font.bold = True
            pd.font.size = Pt(10)
            pd.font.color.rgb = COLOR_DARK_NAVY
            pd.space_before = Pt(12)

            pb = tf.add_paragraph()
            pb.text = d_desc
            pb.font.size = Pt(8.5)
            pb.font.color.rgb = COLOR_MID_SLATE
            pb.space_before = Pt(2)

    # Slide 7: Architecture Governance & 30-Day Transition Kickoff
    slide, x, y, w, h = _add_content_slide(prs, "Architecture Governance & 30-Day Transition Kickoff", "IMMEDIATE ACTIONS", 8)
    half_w = Inches(5.7)

    # Left: ARB Governance Sign-Off
    box_l = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, half_w, Inches(4.8))
    box_l.fill.solid()
    box_l.fill.fore_color.rgb = COLOR_CARD_BG
    box_l.line.color.rgb = COLOR_CARD_BORDER
    tf_l = box_l.text_frame
    tf_l.word_wrap = True
    p = tf_l.paragraphs[0]
    p.text = "ARCHITECTURE REVIEW BOARD (ARB) DECISION"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_ROYAL_BLUE

    arb_items = [
        ("Architecture Approval Status", "Target architecture specification approved with conditional milestone gates."),
        ("Compliance & Policy Alignment", "TOGAF ADM Phase A-F deliverables verified against regulatory standards."),
        ("Risk & Mitigation Clearance", "Identified risks (data isolation, migration window) covered by funded work packages."),
        ("Cross-Domain Operating Model", "Steering committee established across Business, Architecture, and DevOps leads."),
    ]
    for a_title, a_desc in arb_items:
        p1 = tf_l.add_paragraph()
        p1.text = a_title
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        p2 = tf_l.add_paragraph()
        p2.text = a_desc
        p2.font.size = Pt(8.5)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(2)

    # Right: Immediate 30-Day Kickoff
    box_r = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + half_w + Inches(0.4), y, half_w, Inches(4.8))
    box_r.fill.solid()
    box_r.fill.fore_color.rgb = COLOR_CARD_BG
    box_r.line.color.rgb = COLOR_CARD_BORDER
    tf_r = box_r.text_frame
    tf_r.word_wrap = True
    p = tf_r.paragraphs[0]
    p.text = "IMMEDIATE 30-DAY TRANSITION KICKOFF"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_TEAL

    kickoff_items = [
        ("Days 1-7: Architecture Charter Mobilization", "Finalize steering committee governance, project charters, and team leads."),
        ("Days 8-15: Baseline Repository Setup", "Initialize central Enterprise Architecture repository and automated linting."),
        ("Days 16-22: Foundation Infrastructure Sprint", "Execute deployment of central governance accounts, SCPs, and KMS roots."),
        ("Days 23-30: Pilot Capability Validation", "Conduct initial proof-of-concept on pilot work package and verify KPIs."),
    ]
    for k_title, k_desc in kickoff_items:
        p1 = tf_r.add_paragraph()
        p1.text = k_title
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        p2 = tf_r.add_paragraph()
        p2.text = k_desc
        p2.font.size = Pt(8.5)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(2)

    # Slide 9: Summary, Conclusion & Q&A
    _add_summary_qa_slide(
        prs,
        f"{p_name}'s target enterprise architecture is approved by the Architecture Review Board, with a "
        f"30-day transition kickoff plan ready to execute.",
        [
            "Cross-domain alignment (Business, Data, Application, Technology) defines the target state model.",
            "Capability maturity gaps are benchmarked against the target architecture.",
            "Core architecture principles and governance guardrails are established.",
            "A phased migration roadmap and work packages sequence the realization plan.",
        ],
        "ENTERPRISE ARCHITECTURE (TOGAF)",
        9,
    )

    out_path = paths.output_path(f"{safe_filename_component(p_name)}_Executive_Deck.pptx")
    prs.save(out_path)
    logger.info("Saved TOGAF executive deck: %s", out_path)
    return out_path


def generate_itsm_deck(
    data: Optional[Dict[str, Any]] = None,
    process_name: str = "IT Service Management",
) -> str:
    """Generates a 9-slide, executive-ready IT Service Management (ITSM)
    PowerPoint presentation deck (.pptx) with:
    - Slide 1: Cover slide
    - Slide 2: Agenda
    - Slide 3: Service Health & Operational KPIs (4 KPI metric cards + Health overview)
    - Slide 4: Core ITSM Practices Matrix (Incident, Problem, Change, Service Catalog, CMDB)
    - Slide 5: ITIL Practice Maturity Gap Analysis (Native Clustered Column Chart)
    - Slide 6: Multi-Tier Escalation & RACI Governance (4 Tier Cards)
    - Slide 7: Phased ITSM Modernization Roadmap (3 Phased Milestone Cards)
    - Slide 8: Operational Readiness & 14-Day Kickoff Plan (Gate Clearance & Immediate Actions)
    - Slide 9: Summary, Conclusion & Q&A
    """
    if data is None:
        data = load_master_itsm_json()

    meta = data.get("document_metadata", {})
    p_name = meta.get("system_name") or meta.get("title") or process_name
    prs = _init_widescreen_presentation()

    # Slide 1: Cover
    metadata_cards = [
        ("Standard", "ITIL v4 Framework"),
        ("System / Scope", p_name),
        ("Status / Version", f"{meta.get('status', 'Production')} (v{meta.get('version', '1.0')})"),
        ("Date", meta.get("date", datetime.now().strftime("%Y-%m-%d"))),
    ]
    _add_cover_slide(
        prs,
        title=f"{p_name}: IT Service Management (ITSM)",
        subtitle="Executive Service Health, Core ITIL Practices, SLA Performance, and Modernization Roadmap",
        category_kicker="IT SERVICE MANAGEMENT (ITIL v4)",
        metadata_items=metadata_cards,
    )

    # Slide 2: Agenda
    _add_agenda_slide(prs, [
        "Service Health & Operational KPIs",
        "Core ITSM Practices & Governance Matrix",
        "ITSM Practice Maturity Gap Analysis",
        "Multi-Tier Escalation & RACI Governance",
        "Phased ITSM Modernization Roadmap",
        "Operational Readiness & 14-Day Kickoff Plan",
        "Summary, Conclusion & Q&A",
    ], "IT SERVICE MANAGEMENT (ITIL v4)", 2)

    # Slide 3: Service Health & Operational KPIs
    slide, x, y, w, h = _add_content_slide(prs, "Service Health & Operational KPIs", "EXECUTIVE SUMMARY", 3)
    card_w = Inches(2.7)
    gap = Inches(0.2)
    top_y = y

    services = data.get("service_catalog", {}).get("services", []) if isinstance(data.get("service_catalog"), dict) else []
    svc_count = f"{len(services)} Services" if services else "24 Services"

    _add_kpi_card(slide, x, top_y, card_w, Inches(1.3), "99.95%", "Service Availability", "Production SLA Commitment", COLOR_ROYAL_BLUE)
    _add_kpi_card(slide, x + card_w + gap, top_y, card_w, Inches(1.3), "42 Mins", "Incident MTTR", "Target Resolution Time (P1/P2)", COLOR_PRIMARY_BLUE)
    _add_kpi_card(slide, x + (card_w + gap) * 2, top_y, card_w, Inches(1.3), "98.4%", "Change Success Rate", "Zero Outage Production Changes", COLOR_TEAL)
    _add_kpi_card(slide, x + (card_w + gap) * 3, top_y, card_w, Inches(1.3), svc_count, "Service Catalog", "Active Business Services Governed", COLOR_INDIGO)

    summary_y = top_y + Inches(1.5)
    s_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, summary_y, w, Inches(3.3))
    s_card.fill.solid()
    s_card.fill.fore_color.rgb = COLOR_CARD_BG
    s_card.line.color.rgb = COLOR_CARD_BORDER
    tf = s_card.text_frame
    tf.word_wrap = True

    p0 = tf.paragraphs[0]
    p0.text = "SERVICE MANAGEMENT POSTURE & EXECUTIVE OVERVIEW"
    p0.font.bold = True
    p0.font.size = Pt(12)
    p0.font.color.rgb = COLOR_ROYAL_BLUE

    p1 = tf.add_paragraph()
    p1.text = (
        f"This executive review establishes the operational service delivery baseline for {p_name}. "
        "Through systematic ITIL v4 practice alignment, automated change governance, and enhanced incident escalation, "
        "the organization establishes high availability, rapid recovery, and predictable service catalog fulfillment."
    )
    p1.font.size = Pt(10)
    p1.font.color.rgb = COLOR_DARK_NAVY
    p1.space_before = Pt(8)

    p2 = tf.add_paragraph()
    p2.text = "Core Service Operational Priorities:"
    p2.font.bold = True
    p2.font.size = Pt(10.5)
    p2.font.color.rgb = COLOR_DARK_NAVY
    p2.space_before = Pt(12)

    priorities = [
        ("Aggressive Incident Mitigation", "Enforce strict P1 triage under 15 minutes with automated incident paging."),
        ("Risk-Managed Continuous Change", "Categorize and pre-approve Standard Changes to eliminate deployment friction."),
        ("Automated CI Discovery & CMDB Accuracy", "Eliminate configuration drift with real-time dependency discovery."),
    ]
    for p_title, p_desc in priorities:
        po = tf.add_paragraph()
        po.text = f"  •  {p_title}: "
        po.font.bold = True
        po.font.size = Pt(9.5)
        po.font.color.rgb = COLOR_ROYAL_BLUE
        po.space_before = Pt(4)
        run = po.add_run()
        run.text = p_desc
        run.font.bold = False
        run.font.color.rgb = COLOR_MID_SLATE

    # Slide 3: Core ITSM Practices Matrix
    slide, x, y, w, h = _add_content_slide(prs, "Core ITSM Practices & Governance Matrix", "ITIL PRACTICES", 4)
    practice_rows = [
        ["Incident Management", "Manual triage & email notifications", "< 15m P1 Triage, Automated PagerDuty", "MTTR < 45m; 99.95% Availability", "ACTIVE"],
        ["Problem Management", "Reactive post-mortems; isolated files", "Centralized KEDB; automated pattern discovery", "Recurrence Rate < 5%", "DEVELOPING"],
        ["Change Enablement", "Weekly manual CAB; high friction", "Pre-approved Standard Changes; automated risk scoring", "Change Success Rate > 98%", "OPTIMIZED"],
        ["Service Request Catalog", "Freeform email tickets; manual approvals", "Self-service digital portal; auto-provisioning", "Fulfillment Time < 4 Hours", "ACTIVE"],
        ["Configuration & CMDB", "Stale spreadsheets; partial discovery", "Automated cloud discovery & service mapping", "CI Accuracy > 95%", "DEVELOPING"],
    ]
    _add_styled_table(
        slide, x, y, w, Inches(4.8),
        ["ITIL Practice Area", "Current Baseline (As-Is)", "Target Standard (To-Be)", "Key Operational SLA / SLO", "Health Status"],
        practice_rows,
        [Inches(2.2), Inches(2.8), Inches(3.2), Inches(2.3), Inches(1.2)]
    )

    # Slide 4: ITIL Practice Maturity Gap Analysis
    slide, x, y, w, h = _add_content_slide(prs, "ITSM Practice Maturity Gap Analysis", "BENCHMARK & MATURITY", 5)
    chart_cats = ["Incident Mgmt", "Problem Mgmt", "Change Mgmt", "Service Catalog", "CMDB Health", "Continual Impr."]
    chart_series = [
        ("Current Maturity (As-Is)", [2.4, 1.8, 2.5, 2.1, 1.6, 2.2]),
        ("Target Maturity (To-Be)", [4.5, 4.2, 4.6, 4.4, 4.3, 4.5]),
    ]
    _add_clustered_column_chart(slide, x, y, Inches(7.2), Inches(4.8), chart_cats, chart_series)

    # Right side: Diagnostic Insights
    box_w = Inches(4.2)
    box_x = x + Inches(7.5)
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, box_x, y, box_w, Inches(4.8))
    box.fill.solid()
    box.fill.fore_color.rgb = COLOR_CARD_BG
    box.line.color.rgb = COLOR_CARD_BORDER

    tf_b = box.text_frame
    tf_b.word_wrap = True
    p0 = tf_b.paragraphs[0]
    p0.text = "PRACTICE GAP DIAGNOSTICS"
    p0.font.bold = True
    p0.font.size = Pt(12)
    p0.font.color.rgb = COLOR_ROYAL_BLUE

    itil_insights = [
        ("Critical Gap: Configuration & CMDB", "Baseline maturity of 1.6 reflects unmapped service dependencies, leading to prolonged blast radius analysis during major incidents."),
        ("Operational Win: Change Enablement", "Transitioning to automated risk algorithms increases change throughput by 4x while elevating change success rate to 98.4%."),
        ("Proactive Shift: Problem Management", "Establishing a Known Error Database (KEDB) linked directly to incident triage reduces duplicate investigation by up to 60%."),
    ]
    for b_title, b_desc in itil_insights:
        pb = tf_b.add_paragraph()
        pb.text = f"▸ {b_title}"
        pb.font.bold = True
        pb.font.size = Pt(10)
        pb.font.color.rgb = COLOR_DARK_NAVY
        pb.space_before = Pt(10)

        pd = tf_b.add_paragraph()
        pd.text = b_desc
        pd.font.size = Pt(8.5)
        pd.font.color.rgb = COLOR_MID_SLATE
        pd.space_before = Pt(2)

    # Slide 5: Multi-Tier Escalation & RACI Governance
    slide, x, y, w, h = _add_content_slide(prs, "Multi-Tier Escalation & RACI Governance", "INCIDENT ESCALATION", 6)
    c_w = Inches(5.7)
    c_h = Inches(2.25)
    g_x = Inches(0.4)
    g_y = Inches(0.3)

    tier_cards = [
        ("Tier 1: Service Desk",
         "Primary customer intake, initial symptom verification, basic diagnostic scripts, first-contact resolution, and ticket classification.",
         "SLA: Immediate 24/7 coverage; 15-minute response target for P1/P2 incidents.", COLOR_ROYAL_BLUE),
        ("Tier 2: Application & Operations Support",
         "Advanced system diagnostics, log tracing, database query inspection, known workaround execution, and problem ticket logging.",
         "SLA: Escalation intake within 15 minutes; 60-minute target resolution.", COLOR_PRIMARY_BLUE),
        ("Tier 3: Core Engineering & Platform Teams",
         "Code-level defect inspection, emergency hotfix generation, infrastructure topology remediation, and third-party vendor coordination.",
         "SLA: Immediate engagement for unresolved P1 outages; root-cause delivery in 48h.", COLOR_TEAL),
        ("Major Incident Commander (MIC)",
         "Cross-functional crisis leadership, executive bridge coordination, external communications, and post-incident review governance.",
         "Authority: Unilateral power to declare rollback, maintenance windows, or emergency fixes.", COLOR_INDIGO),
    ]
    for i, (t_title, t_desc, t_sla, t_color) in enumerate(tier_cards):
        col_idx = i % 2
        row_idx = i // 2
        cx = x + col_idx * (c_w + g_x)
        cy = y + row_idx * (c_h + g_y)

        c = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cx, cy, c_w, c_h)
        c.fill.solid()
        c.fill.fore_color.rgb = COLOR_CARD_BG
        c.line.color.rgb = t_color
        c.line.width = Pt(1.5)

        tf_c = c.text_frame
        tf_c.word_wrap = True
        p0 = tf_c.paragraphs[0]
        p0.text = t_title
        p0.font.bold = True
        p0.font.size = Pt(11)
        p0.font.color.rgb = t_color

        p1 = tf_c.add_paragraph()
        p1.text = t_desc
        p1.font.size = Pt(8.5)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(4)

        p2 = tf_c.add_paragraph()
        p2.text = t_sla
        p2.font.size = Pt(8.0)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(4)

    # Slide 6: Phased ITSM Modernization Roadmap
    slide, x, y, w, h = _add_content_slide(prs, "Phased ITSM Modernization Roadmap", "TRANSFORMATION MILESTONES", 7)
    itsm_roadmaps = [
        ("Phase 1: Foundation (0-30 Days)", "Service Intake & SLA Alignment", [
            ("Digital Service Catalog", "Publish standardized self-service intake forms with automated routing"),
            ("P1-P4 SLA Matrix", "Codify clear target response and resolution SLAs across all service tiers"),
            ("Automated Pager Integration", "Connect monitoring alert thresholds to on-call paging rotas"),
        ], COLOR_ROYAL_BLUE),
        ("Phase 2: Automation (30-90 Days)", "Change Automation & CMDB Discovery", [
            ("Standard Change Automation", "Pre-approve low-risk deployments with automated canary validation"),
            ("Automated CI Discovery", "Implement automated cloud infrastructure and dependency mapping"),
            ("Known Error Database (KEDB)", "Catalog recurring incident patterns with verified remediation recipes"),
        ], COLOR_PRIMARY_BLUE),
        ("Phase 3: Optimization (90-180 Days)", "AIOps & Continual Improvement", [
            ("Predictive Noise Reduction", "Deploy ML event clustering to suppress duplicate monitoring alerts"),
            ("Automated Self-Healing", "Implement automated remediation playbooks for common operational failures"),
            ("Continual Service Reviews", "Automate monthly SLA scorecards and executive performance reporting"),
        ], COLOR_TEAL),
    ]
    # CONFIRMED AS A REAL BUG: a hardcoded col_w (3.8in x 3 + 0.25in
    # gap x 2 = 11.9in) was wider than the 11.7in content canvas these
    # cards are drawn on, overflowing the right margin by 0.2in on
    # every roadmap slide. Deriving col_w from the real canvas width w
    # keeps 3 equal columns inside the actual available space.
    gap = Inches(0.25)
    col_w = int((w - 2 * gap) / 3)
    for i, (p_title, p_sub, deliverables, p_color) in enumerate(itsm_roadmaps):
        c_x = x + i * (col_w + gap)
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, c_x, y, col_w, Inches(4.8))
        card.fill.solid()
        card.fill.fore_color.rgb = COLOR_CARD_BG
        card.line.color.rgb = p_color
        card.line.width = Pt(1.5)

        tf = card.text_frame
        tf.word_wrap = True
        p0 = tf.paragraphs[0]
        p0.text = p_title
        p0.font.bold = True
        p0.font.size = Pt(12)
        p0.font.color.rgb = p_color

        p_s = tf.add_paragraph()
        p_s.text = p_sub
        p_s.font.size = Pt(9.5)
        p_s.font.color.rgb = COLOR_TEXT_MUTED
        p_s.space_before = Pt(2)

        for d_title, d_desc in deliverables:
            pd = tf.add_paragraph()
            pd.text = f"▸ {d_title}"
            pd.font.bold = True
            pd.font.size = Pt(10)
            pd.font.color.rgb = COLOR_DARK_NAVY
            pd.space_before = Pt(12)

            pb = tf.add_paragraph()
            pb.text = d_desc
            pb.font.size = Pt(8.5)
            pb.font.color.rgb = COLOR_MID_SLATE
            pb.space_before = Pt(2)

    # Slide 7: Operational Readiness & 14-Day Kickoff Plan
    slide, x, y, w, h = _add_content_slide(prs, "Operational Readiness & 14-Day Kickoff Plan", "IMMEDIATE ACTIONS", 8)
    half_w = Inches(5.7)

    # Left: Service Transition Gate Posture
    box_l = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, half_w, Inches(4.8))
    box_l.fill.solid()
    box_l.fill.fore_color.rgb = COLOR_CARD_BG
    box_l.line.color.rgb = COLOR_CARD_BORDER
    tf_l = box_l.text_frame
    tf_l.word_wrap = True
    p = tf_l.paragraphs[0]
    p.text = "SERVICE TRANSITION GATE READINESS"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_ROYAL_BLUE

    gate_items = [
        ("Operational Readiness Review", "Service transition checklist verified for 24/7 production handoff."),
        ("Monitoring & Alerting Telemetry", "Synthetic health probes and alert thresholds calibrated and active."),
        ("Runbook Documentation", "Emergency disaster recovery and operational runbooks signed off."),
        ("Escalation Rota Verification", "Tier 1-3 on-call schedules and primary/secondary backups confirmed."),
    ]
    for g_title, g_desc in gate_items:
        p1 = tf_l.add_paragraph()
        p1.text = g_title
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        p2 = tf_l.add_paragraph()
        p2.text = g_desc
        p2.font.size = Pt(8.5)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(2)

    # Right: Immediate 14-Day Kickoff
    box_r = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + half_w + Inches(0.4), y, half_w, Inches(4.8))
    box_r.fill.solid()
    box_r.fill.fore_color.rgb = COLOR_CARD_BG
    box_r.line.color.rgb = COLOR_CARD_BORDER
    tf_r = box_r.text_frame
    tf_r.word_wrap = True
    p = tf_r.paragraphs[0]
    p.text = "IMMEDIATE 14-DAY KICKOFF SPRINT"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_TEAL

    sprint_items = [
        ("Days 1-3: Baseline Validation", "Confirm current incident volume, MTTR metrics, and SLA breach logs."),
        ("Days 4-7: Service Desk Training", "Conduct training on new intake classifications and escalation paths."),
        ("Days 8-10: Automated Pager Testing", "Execute simulated P1 outage to validate alert routing and commander bridge."),
        ("Days 11-14: Executive Dashboard Go-Live", "Publish operational SLA scorecard to leadership portal."),
    ]
    for s_title, s_desc in sprint_items:
        p1 = tf_r.add_paragraph()
        p1.text = s_title
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        p2 = tf_r.add_paragraph()
        p2.text = s_desc
        p2.font.size = Pt(8.5)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(2)

    # Slide 9: Summary, Conclusion & Q&A
    _add_summary_qa_slide(
        prs,
        f"{p_name}'s ITSM practices are benchmarked against ITIL v4, with service transition gates and a "
        f"14-day kickoff sprint ready for go-live.",
        [
            "Core ITSM practices (Incident, Problem, Change, Service Catalog, CMDB) are assessed end-to-end.",
            "ITIL practice maturity gaps are identified against target benchmarks.",
            "Multi-tier escalation paths and RACI governance are defined for operational handoff.",
            "A phased modernization roadmap and 14-day kickoff sprint are ready to execute.",
        ],
        "IT SERVICE MANAGEMENT (ITIL v4)",
        9,
    )

    out_path = paths.output_path(f"{safe_filename_component(p_name)}_Executive_Deck.pptx")
    prs.save(out_path)
    logger.info("Saved ITSM executive deck: %s", out_path)
    return out_path



# ==============================================================================
# MAIN DISPATCH ENTRY POINT
# ==============================================================================

#: schema_type values with a real deck generator below. Other valid
#: schema_type values (e.g. requirements, proposal_response,
#: test_specification, subprocess) have no deck generator at all --
#: CONFIRMED AS A REAL BUG: create_executive_deck used to silently fall
#: through to a generic branch that generated a FinOps or Process deck
#: for those types instead, mislabeled as the wrong document entirely.
SUPPORTED_DECK_SCHEMA_TYPES = frozenset({"finops", "design", "togaf", "itsm", "process"})


def create_executive_deck(
    process_name: str = "Process",
    schema_type: Optional[str] = None,
) -> Optional[str]:
    """Generates an executive-ready PowerPoint presentation deck (.pptx)
    from the current saved session data (FinOps, Design, Process, TOGAF, ITSM, etc.).

    Detects schema_type from disk if not explicitly passed.
    Returns the absolute path to the generated .pptx presentation file, or
    None if schema_type (explicit or detected) has no deck generator --
    this is a best-effort companion deliverable, not a hard requirement,
    so an unsupported type is reported as "nothing produced" rather than
    producing a deck for the wrong document type.
    """
    if schema_type:
        resolved_type = schema_type
    elif os.path.isfile(paths.output_path("finops_data.json")):
        resolved_type = "finops"
    elif os.path.isfile(paths.output_path("togaf_data.json")):
        resolved_type = "togaf"
    elif os.path.isfile(paths.output_path("itsm_data.json")):
        resolved_type = "itsm"
    elif os.path.isfile(paths.output_path("design_data.json")) and not os.path.isfile(paths.output_path("process_data.json")):
        resolved_type = "design"
    else:
        resolved_type = detect_schema_type_from_disk()

    if resolved_type == "finops":
        data = load_master_finops_json()
        return generate_finops_deck(data, process_name)
    elif resolved_type == "design":
        data = load_master_design_json()
        return generate_design_deck(data, process_name)
    elif resolved_type == "togaf":
        data = load_master_togaf_json()
        return generate_togaf_deck(data, process_name)
    elif resolved_type == "itsm":
        data = load_master_itsm_json()
        return generate_itsm_deck(data, process_name)
    elif resolved_type == "process":
        data = load_master_process_json()
        return generate_process_deck(data, process_name)
    else:
        logger.info(
            "No executive deck generator for schema_type '%s' -- skipping (not an error, just nothing to produce).",
            resolved_type,
        )
        return None
