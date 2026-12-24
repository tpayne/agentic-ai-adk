"""16:9 Widescreen Executive PowerPoint (.pptx) Deck Generator for Cybersecurity Maturity
Assessments (C2M2 v2.1 & NIST CSF 2.0).
"""

from __future__ import annotations

import os
import textwrap
from typing import Any, Dict, List, Optional

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from process_toolkit import paths

from .charts import generate_chart_bundle, has_inherited_ratings
from .spec import CyberFrameworkSpec
from .validation import (
    correlate_capability_vs_performance,
    enforce_consistency_gate,
    extract_top_risks,
    get_captured_organization_name,
    get_captured_roadmap_phases,
    has_captured_value,
    rank_recommendations_by_profile,
    summarize_dimension_bottlenecks,
    validate_critical_data,
)


def _rgb(hex_str: str) -> RGBColor:
    h = hex_str.lstrip("#")
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _add_picture_fit(slide: Any, path: str, left: float, top: float, width: float, height: float) -> None:
    """Places a picture as large as fits inside the box, centred, whatever its proportions."""
    pic = slide.shapes.add_picture(path, Inches(left), Inches(top))
    scale = min(Inches(width) / pic.width, Inches(height) / pic.height)
    pic.width, pic.height = int(pic.width * scale), int(pic.height * scale)
    pic.left = Inches(left) + (Inches(width) - pic.width) // 2
    pic.top = Inches(top) + (Inches(height) - pic.height) // 2


def _short(value: Any, limit: int) -> str:
    """Cuts at a word boundary, with an ellipsis so the reader can see text is missing."""
    return textwrap.shorten(str(value or ""), limit, placeholder="…")


def _add_slide_chrome(
    prs: Presentation,
    spec: CyberFrameworkSpec,
    title: str,
    subtitle: str,
    org_name: str,
    slide_num: int,
) -> Any:
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # Blank 16:9
    navy = _rgb(spec.primary_color_hex)
    accent = _rgb(spec.accent_color_hex)
    muted = RGBColor(100, 116, 139)

    # Top header bar
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.85))
    bar.fill.solid()
    bar.fill.fore_color.rgb = navy
    bar.line.fill.background()

    tb = slide.shapes.add_textbox(Inches(0.5), Inches(0.12), Inches(10.5), Inches(0.42))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = title
    p.font.name = "Arial"
    p.font.size = Pt(20)
    p.font.bold = True
    p.font.color.rgb = RGBColor(255, 255, 255)

    if subtitle:
        stb = slide.shapes.add_textbox(Inches(0.5), Inches(0.50), Inches(11.5), Inches(0.28))
        sp = stb.text_frame.paragraphs[0]
        sp.text = subtitle
        sp.font.name = "Arial"
        sp.font.size = Pt(10.5)
        sp.font.color.rgb = RGBColor(203, 213, 225)

    # Accent underline
    line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0.85), Inches(13.333), Inches(0.05))
    line.fill.solid()
    line.fill.fore_color.rgb = accent
    line.line.fill.background()

    # Footer
    ft = slide.shapes.add_textbox(Inches(0.5), Inches(7.12), Inches(11.2), Inches(0.3))
    fp = ft.text_frame.paragraphs[0]
    fp.text = f"{org_name}  |  {spec.trademark_notice_short}"
    fp.font.name = "Arial"
    fp.font.size = Pt(7.5)
    fp.font.color.rgb = muted

    pg = slide.shapes.add_textbox(Inches(12.1), Inches(7.12), Inches(0.8), Inches(0.3))
    pgp = pg.text_frame.paragraphs[0]
    pgp.text = str(slide_num)
    pgp.alignment = PP_ALIGN.RIGHT
    pgp.font.name = "Arial"
    pgp.font.size = Pt(8.5)
    pgp.font.bold = True
    pgp.font.color.rgb = muted
    return slide


def _add_kpi_tile(slide: Any, left: float, top: float, width: float, height: float, label: str, value: str, sub: str, accent_hex: str) -> None:
    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    card.fill.solid()
    card.fill.fore_color.rgb = RGBColor(248, 250, 252)
    card.line.color.rgb = RGBColor(203, 213, 225)

    stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(0.08))
    stripe.fill.solid()
    stripe.fill.fore_color.rgb = _rgb(accent_hex)
    stripe.line.fill.background()

    tb = slide.shapes.add_textbox(Inches(left + 0.14), Inches(top + 0.15), Inches(width - 0.28), Inches(height - 0.22))
    tf = tb.text_frame
    tf.word_wrap = True
    p1 = tf.paragraphs[0]
    p1.text = label.upper()
    p1.font.name = "Arial"
    p1.font.size = Pt(8.5)
    p1.font.bold = True
    p1.font.color.rgb = RGBColor(100, 116, 139)

    p2 = tf.add_paragraph()
    p2.text = value
    p2.font.name = "Arial"
    p2.font.size = Pt(20)
    p2.font.bold = True
    p2.font.color.rgb = RGBColor(15, 23, 42)
    p2.space_before = Pt(4)

    if sub:
        p3 = tf.add_paragraph()
        p3.text = sub
        p3.font.name = "Arial"
        p3.font.size = Pt(8.5)
        p3.font.color.rgb = RGBColor(71, 85, 105)
        p3.space_before = Pt(2)


def _add_styled_table(slide: Any, left: float, top: float, width: float, height: float, headers: List[str], rows: List[List[str]], header_hex: str, col_widths: Optional[List[float]] = None) -> None:
    tbl_shape = slide.shapes.add_table(len(rows) + 1, len(headers), Inches(left), Inches(top), Inches(width), Inches(height))
    tbl = tbl_shape.table
    for ci, share in enumerate(col_widths or []):
        tbl.columns[ci].width = int(Inches(width) * share / sum(col_widths))
    for ci, h in enumerate(headers):
        cell = tbl.cell(0, ci)
        cell.fill.solid()
        cell.fill.fore_color.rgb = _rgb(header_hex)
        p = cell.text_frame.paragraphs[0]
        p.text = h
        p.font.name = "Arial"
        p.font.size = Pt(9.5)
        p.font.bold = True
        p.font.color.rgb = RGBColor(255, 255, 255)
    for ri, row in enumerate(rows, start=1):
        bg = RGBColor(248, 250, 252) if ri % 2 == 0 else RGBColor(255, 255, 255)
        for ci, val in enumerate(row):
            cell = tbl.cell(ri, ci)
            cell.fill.solid()
            cell.fill.fore_color.rgb = bg
            p = cell.text_frame.paragraphs[0]
            p.text = str(val)
            p.font.name = "Arial"
            p.font.size = Pt(8.8)
            p.font.color.rgb = RGBColor(15, 23, 42)


def generate_cyber_deck(
    spec: CyberFrameworkSpec,
    data: Dict[str, Any],
    process_name: Optional[str] = None,
    output_path: Optional[str] = None,
) -> str:
    """Generates a 16:9 executive PowerPoint slide deck (.pptx) from a C2M2 or NIST CSF 2.0 assessment."""
    validate_critical_data(spec, data, artifact_label=f"{spec.display_name} executive deck")
    gate = enforce_consistency_gate(spec, data, artifact_label=f"{spec.display_name} executive deck", strict=True, auto_sync=True)
    data = gate["data"]

    org_name = get_captured_organization_name(data) or process_name or spec.short_name
    safe_org = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in org_name).strip("_") or spec.schema_type
    out_file = output_path or paths.output_path(f"{safe_org}_{spec.short_name.replace(' ', '_')}_Executive_Deck.pptx")
    os.makedirs(os.path.dirname(os.path.abspath(out_file)), exist_ok=True)

    bundle = generate_chart_bundle(spec, data)
    profile = bundle["profile"]
    conf_info = bundle["confidence"]
    es = data.get("executive_summary") or {}
    meta = data.get("document_metadata") or {}
    assessed_doms = [d for d in profile["domains"] if d["assessed"] and d.get("current_score") is not None]
    assessed_items = [p for d in assessed_doms for p in d["practices"] if p["assessed"]]
    inherited = has_inherited_ratings(profile)

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    slide_num = 0

    # Slide 1: Executive Cover
    slide_num += 1
    cov = prs.slides.add_slide(prs.slide_layouts[6])
    bg = cov.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(7.5))
    bg.fill.solid()
    bg.fill.fore_color.rgb = _rgb(spec.primary_color_hex)
    bg.line.fill.background()

    stripe = cov.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(0.32), Inches(7.5))
    stripe.fill.solid()
    stripe.fill.fore_color.rgb = _rgb(spec.accent_color_hex)
    stripe.line.fill.background()

    tb = cov.shapes.add_textbox(Inches(1.0), Inches(1.4), Inches(11.4), Inches(4.5))
    tf = tb.text_frame
    tf.word_wrap = True
    p0 = tf.paragraphs[0]
    p0.text = spec.display_name.upper()
    p0.font.name = "Arial"
    p0.font.size = Pt(13)
    p0.font.bold = True
    p0.font.color.rgb = RGBColor(147, 197, 253)

    p1 = tf.add_paragraph()
    p1.text = f"{org_name}\nCybersecurity Maturity Executive Briefing"
    p1.font.name = "Arial"
    p1.font.size = Pt(34)
    p1.font.bold = True
    p1.font.color.rgb = RGBColor(255, 255, 255)
    p1.space_before = Pt(14)

    p2 = tf.add_paragraph()
    meta_bits = [spec.framework_version, f"Scale: {spec.scale_label}"]
    if has_captured_value(meta.get("scope")):
        meta_bits.append(f"Scope: {meta['scope']}")
    if has_captured_value(meta.get("assessment_date")):
        meta_bits.append(f"Date: {meta['assessment_date']}")
    p2.text = "  |  ".join(meta_bits)
    p2.font.name = "Arial"
    p2.font.size = Pt(13)
    p2.font.color.rgb = RGBColor(203, 213, 225)
    p2.space_before = Pt(20)

    disc = cov.shapes.add_textbox(Inches(1.0), Inches(6.55), Inches(11.4), Inches(0.7))
    dp = disc.text_frame.paragraphs[0]
    disc.text_frame.word_wrap = True
    dp.text = spec.trademark_notice_short
    dp.font.name = "Arial"
    dp.font.size = Pt(8.5)
    dp.font.italic = True
    dp.font.color.rgb = RGBColor(148, 163, 184)

    # Slide 2: Executive Summary & KPI Tiles
    slide_num += 1
    s2 = _add_slide_chrome(prs, spec, "Executive Summary & Maturity Posture", f"Headline {spec.short_name} indicators and key takeaways", org_name, slide_num)
    cur = profile.get("overall_current")
    tgt = profile.get("overall_target")
    bmk = profile.get("overall_benchmark")
    _add_kpi_tile(
        s2, 0.5, 1.15, 2.9, 1.45,
        f"Composite Maturity ({spec.scale_range_hint})",
        f"{cur:.2f}" if cur is not None else "—",
        f"{profile.get('overall_current_maturity') or ''}" + (" (provisional)" if inherited else ""),
        spec.accent_color_hex,
    )
    _add_kpi_tile(
        s2, 3.6, 1.15, 2.9, 1.45,
        "12-Month Target",
        f"{tgt:.2f}" if tgt is not None else "—",
        f"Illustrative Ref. Benchmark: {bmk:.2f}" if bmk is not None else "Target aspiration",
        spec.secondary_color_hex,
    )
    _add_kpi_tile(
        s2, 6.7, 1.15, 2.9, 1.45,
        "Assessment Coverage",
        f"{len(assessed_items)} / {len(spec.practices)}",
        f"Across {len(assessed_doms)} of {len(spec.domains)} {spec.group_label_plural.lower()}",
        spec.primary_color_hex,
    )
    _add_kpi_tile(
        s2, 9.8, 1.15, 3.0, 1.45,
        "Evidence Confidence",
        f"{conf_info['overall_confidence_pct']:.0f}%" if conf_info.get("has_data") else "Reported",
        conf_info.get("overall_confidence_label") or "Stakeholder-reported",
        "#D97706",
    )

    body_tb = s2.shapes.add_textbox(Inches(0.5), Inches(2.85), Inches(12.3), Inches(4.0))
    btf = body_tb.text_frame
    btf.word_wrap = True
    if has_captured_value(es.get("executive_takeaway")):
        p = btf.paragraphs[0]
        p.text = f"Executive Takeaway: {es['executive_takeaway']}"
        p.font.name = "Arial"
        p.font.size = Pt(12)
        p.font.bold = True
        p.font.color.rgb = RGBColor(15, 23, 42)
    strengths = [str(x) for x in (es.get("key_strengths") or []) if has_captured_value(x)][:3]
    gaps = [str(x) for x in (es.get("critical_gaps") or []) if has_captured_value(x)][:3]
    if strengths:
        ph = btf.add_paragraph()
        ph.text = "Key Strengths:"
        ph.font.name = "Arial"
        ph.font.size = Pt(11)
        ph.font.bold = True
        ph.font.color.rgb = RGBColor(22, 163, 74)
        ph.space_before = Pt(12)
        for st in strengths:
            ps = btf.add_paragraph()
            ps.text = f"• {st}"
            ps.font.name = "Arial"
            ps.font.size = Pt(10)
            ps.font.color.rgb = RGBColor(30, 41, 59)
    if gaps:
        ph = btf.add_paragraph()
        ph.text = "Critical Gaps:"
        ph.font.name = "Arial"
        ph.font.size = Pt(11)
        ph.font.bold = True
        ph.font.color.rgb = RGBColor(220, 38, 38)
        ph.space_before = Pt(10)
        for gp in gaps:
            pg_p = btf.add_paragraph()
            pg_p.text = f"• {gp}"
            pg_p.font.name = "Arial"
            pg_p.font.size = Pt(10)
            pg_p.font.color.rgb = RGBColor(30, 41, 59)

    # Slide 3: Executive Overview Chart
    if bundle.get("executive_overview") and os.path.isfile(bundle["executive_overview"]):
        slide_num += 1
        s3 = _add_slide_chrome(prs, spec, f"{spec.short_name} Maturity Dashboard", f"Composite & {spec.group_label_singular.lower()}-level posture vs. target and illustrative benchmark", org_name, slide_num)
        _add_picture_fit(s3, bundle["executive_overview"], 0.6, 1.05, 12.1, 5.95)

    # Slide 4: Practice / Category Heatmap
    if bundle.get("practice_heatmap") and os.path.isfile(bundle["practice_heatmap"]):
        slide_num += 1
        s4 = _add_slide_chrome(prs, spec, f"{spec.item_label_plural} RAG Priority Heatmap", "Ordered from weakest maturity gap to strongest capability", org_name, slide_num)
        _add_picture_fit(s4, bundle.get("practice_heatmap_wide") or bundle["practice_heatmap"], 0.6, 1.05, 12.1, 5.95)

    # Practice self-evaluation (only when practices were answered)
    evaluated = [d for d in bundle["profile"]["domains"] if d.get("practice_evaluation")]
    if evaluated:
        slide_num += 1
        sp = _add_slide_chrome(prs, spec, "Practice Self-Evaluation", "A level is reached only when every practice up to it is Fully or Largely Implemented", org_name, slide_num)
        rows = [
            [f"{d['code']} — {d['display_name']}", f"{e['answered']} of {e['total']}", *(str(n) for n in e["counts"].values()), e["level_label"] or "—", str(len(e["gaps"])) if e["level"] is not None else "—"]
            for d in evaluated for e in [d["practice_evaluation"]]
        ]
        _add_styled_table(
            sp, 0.6, 1.25, 12.1, 0.42 * (len(rows) + 1),
            [spec.group_label_singular, "Answered", "Fully", "Largely", "Partially", "Not", "Level reached", "Gaps to next level"],
            rows, spec.primary_color_hex, [4.2, 1.3, 0.9, 0.9, 0.9, 0.9, 1.3, 1.7],
        )

    # Maturity trend (only when earlier assessment periods were captured)
    if bundle.get("maturity_trend") and os.path.isfile(bundle["maturity_trend"]):
        slide_num += 1
        st = _add_slide_chrome(prs, spec, "Maturity Trend", "Overall score by assessment period — planned periods are dashed", org_name, slide_num)
        _add_picture_fit(st, bundle["maturity_trend"], 0.6, 1.05, 12.1, 5.95)

    # Slide 5: 5-Dimension Diagnostics (if captured)
    dim_sum = summarize_dimension_bottlenecks(spec, data)
    if dim_sum.get("has_data"):
        slide_num += 1
        s5 = _add_slide_chrome(prs, spec, "5-Dimension Systemic Diagnostics", f"Weakest: {dim_sum['weakest_dimension']} ({dim_sum['weakest_avg']:.2f}/4.0)  |  Strongest: {dim_sum['strongest_dimension']} ({dim_sum['strongest_avg']:.2f}/4.0)", org_name, slide_num)
        if bundle.get("dimension_radar") and os.path.isfile(bundle["dimension_radar"]):
            _add_picture_fit(s5, bundle["dimension_radar"], 0.4, 1.1, 6.2, 5.85)
        dim_rows = [
            [d["dimension"], f"{d['current_avg']:.2f}", f"{d['target_avg']:.2f}" if d.get("target_avg") is not None else "—", f"{d['gap']:+.2f}" if d.get("gap") is not None else "—"]
            for d in dim_sum["dimensions"]
        ]
        _add_styled_table(s5, 6.8, 1.5, 6.0, 3.6, ["Dimension", "Current", "Target", "Gap"], dim_rows, spec.primary_color_hex)

    # Slide 6: Operational KPIs & Top Risks
    corr = correlate_capability_vs_performance(spec, data, profile)
    risks = extract_top_risks(spec, data, limit=5)
    if corr or risks:
        slide_num += 1
        s6 = _add_slide_chrome(prs, spec, "Operational Security Telemetry & Top Risks", "Separated KPI performance, Fragile Heroics / Paper Compliance signals, and top risks", org_name, slide_num)
        if corr:
            k_rows = [[_short(c["kpi_label"], 60), c["kpi_value"], c["kpi_status"], c["classification"]] for c in corr[:7]]
            _add_styled_table(s6, 0.5, 1.15, 12.3, 2.75, ["Security KPI", "Observed", "KPI Status", "Capability Correlation"], k_rows, spec.accent_color_hex, [4.6, 1.6, 2.2, 3.9])
        if risks:
            r_rows = [[r.get("id", ""), r.get("severity", ""), _short(r.get("title"), 85), _short(r.get("impact"), 58)] for r in risks[:4]]
            top_r = 4.2 if corr else 1.25
            _add_styled_table(s6, 0.5, top_r, 12.3, 2.55, ["Risk ID", "Severity", "Top Risk", "Impact"], r_rows, "#991B1B", [1.0, 1.2, 6.6, 3.5])

    # Slide 7: Priority Recommendations
    recs = rank_recommendations_by_profile(spec, data)
    if recs:
        slide_num += 1
        s7 = _add_slide_chrome(prs, spec, "Prioritized Remediation Recommendations", "Gross unvalidated indicative benefits — ordered by priority & impact", org_name, slide_num)
        r_rows = [
            [
                str(r.get("id") or r.get("recommendation_id") or ""),
                str(r.get("priority") or ""),
                _short(r.get("title"), 110),
                str(r.get("effort") or "—"),
                str(r.get("horizon") or "—"),
                _short(r.get("financial_impact") or r.get("operational_impact") or "—", 130),
            ]
            for r in recs[:8]
        ]
        _add_styled_table(s7, 0.5, 1.15, 12.3, 5.5, ["ID", "Priority", "Recommendation", "Effort", "Horizon", "Indicative Value (Gross)"], r_rows, spec.primary_color_hex, [0.9, 0.8, 4.2, 0.9, 1.2, 4.3])

    # Slide 8: Phased Roadmap
    roadmap = get_captured_roadmap_phases(data)
    if roadmap:
        slide_num += 1
        s8 = _add_slide_chrome(prs, spec, "12-Month Cybersecurity Remediation Roadmap", "Phased execution from immediate risk reduction to resilient operations", org_name, slide_num)
        phases = [
            ("Phase 1: Days 0–90\nQuick Wins", roadmap.get("phase_1_quick_wins") or [], spec.accent_color_hex),
            ("Phase 2: Months 3–6\nCore Foundations", roadmap.get("phase_2_foundations") or [], spec.secondary_color_hex),
            ("Phase 3: Months 6–12\nResilient Scale", roadmap.get("phase_3_scale_and_culture") or [], spec.primary_color_hex),
        ]
        for idx, (ptitle, pitems, col_hex) in enumerate(phases):
            left = 0.5 + idx * 4.2
            hdr = s8.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(1.2), Inches(3.95), Inches(0.75))
            hdr.fill.solid()
            hdr.fill.fore_color.rgb = _rgb(col_hex)
            hdr.line.fill.background()
            hp = hdr.text_frame.paragraphs[0]
            hp.text = ptitle
            hp.alignment = PP_ALIGN.CENTER
            hp.font.name = "Arial"
            hp.font.size = Pt(11)
            hp.font.bold = True
            hp.font.color.rgb = RGBColor(255, 255, 255)

            box = s8.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(2.05), Inches(3.95), Inches(4.7))
            box.fill.solid()
            box.fill.fore_color.rgb = RGBColor(248, 250, 252)
            box.line.color.rgb = RGBColor(203, 213, 225)
            bt = s8.shapes.add_textbox(Inches(left + 0.14), Inches(2.15), Inches(3.68), Inches(4.5))
            btf = bt.text_frame
            btf.word_wrap = True
            for i_idx, item in enumerate(pitems[:6]):
                pp = btf.paragraphs[0] if i_idx == 0 else btf.add_paragraph()
                pp.text = f"• {item}"
                pp.font.name = "Arial"
                pp.font.size = Pt(9.5)
                pp.font.color.rgb = RGBColor(30, 41, 59)
                pp.space_after = Pt(6)

    prs.save(out_file)
    return os.path.abspath(out_file)
