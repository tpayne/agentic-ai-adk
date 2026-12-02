"""Bespoke, professional Word document renderers for FinOps Foundation-compliant
maturity assessment reports.

Aligned with the official FinOps Foundation Framework (4 Domains, 22 Capabilities,
Crawl/Walk/Run maturity continuum, 5-Lens Assessment Model, and FOCUS 1.1) under
CC BY 4.0 attribution.

Renders:
1. Executive Summary, Financial KPI Scorecard, Domains & Capabilities Map,
   Maturity Gauges & Domain Overview, Strengths/Gaps, and Curated Top 10 ROI Actions
2. FinOps Foundation Attribution & Notice (CC BY 4.0)
3. Full 6-Panel FinOps Maturity Dashboard (Overall + 4 Domains x 22 Capabilities)
4. FinOps Recommendation Details across all 4 Domains & 22 Capabilities
   (Per-Domain Bar Charts + Capability Definition, Maturity Strip, Current Situation,
    Recommendation, Numbered Action Items, and Bulleted Benefits)
5. Detailed Cloud Domain Technical Metrics (AWS / Azure / GCP / AI / Network)
6. Capability Maturity Matrix & 5-Lens Diagnostic Assessment
7. Observations & Gap Analysis
8. Prioritized Actionable Recommendations Backlog
9. 30-60-90-180 Day Implementation Roadmap
10. FinOps Glossary & Framework References
"""

import re
from typing import Any, Dict, List, Optional

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

from process_toolkit.docgen.structure import (
    apply_iso_table_formatting,
    lint_standard_docx,
    _set_cell_bullets,
)
from process_toolkit.docgen.design_sections import _natural_sort_key
from process_toolkit.docgen.finops_charts import (
    FINOPS_ADOPTION_READINESS_CHECKLIST,
    FINOPS_CLOUD_NATIVE_TOOLS,
    FINOPS_ENTERPRISE_PERSONAS,
    extract_lens_scores_0_to_20,
    resolve_finops_framework_profile,
    score_to_maturity,
)

# Accent colors for structured sub-headings inside capability blocks
_HEX_ACCENT_BLUE = RGBColor(30, 91, 136)   # #1E5B88
_HEX_DARK_SLATE = RGBColor(15, 23, 42)     # #0F172A
_HEX_MUTED_TEXT = RGBColor(71, 85, 105)    # #475569


def _set_header_row(table, headers: List[str]) -> None:
    for idx, label in enumerate(headers):
        table.rows[0].cells[idx].text = label


def _add_centered_picture(doc: docx.Document, img_path: Optional[str], width_inches: float = 6.3, caption: Optional[str] = None) -> None:
    if not img_path:
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(4)
    p.add_run().add_picture(img_path, width=Inches(width_inches))
    if caption:
        # Auto-number every figure strictly sequentially across the document so
        # duplicate Figure numbers can never occur even when optional sections toggle.
        next_num = getattr(doc, "_finops_fig_num", 0) + 1
        setattr(doc, "_finops_fig_num", next_num)
        clean_cap = re.sub(r"^\s*Figure\s+\d+\s*:\s*", "", str(caption).strip())
        pc = doc.add_paragraph()
        pc.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pc.paragraph_format.space_before = Pt(0)
        pc.paragraph_format.space_after = Pt(8)
        rc = pc.add_run(f"Figure {next_num}: {clean_cap}")
        rc.italic = True
        rc.font.size = Pt(9)
        rc.font.color.rgb = _HEX_MUTED_TEXT


def _add_finops_attribution_notice_section(
    doc: docx.Document,
    org_name: str = "the Organization",
    heading: str = "Framework Attribution & Confidentiality Notice",
) -> bool:
    """Renders the FinOps Foundation CC BY 4.0 attribution and confidentiality notice."""
    doc.add_heading(heading, level=1)

    p1 = doc.add_paragraph()
    r1 = p1.add_run("Confidentiality Notice: ")
    r1.bold = True
    p1.add_run(
        f"This assessment report and its contents are private and confidential, prepared exclusively for "
        f"{org_name}. No part of this document may be disclosed, reproduced, or distributed to external "
        f"third parties without prior written authorization."
    )

    p2 = doc.add_paragraph()
    r2 = p2.add_run("FinOps Foundation Attribution (CC BY 4.0): ")
    r2.bold = True
    p2.add_run(
        "In preparing this assessment report, structure, domain taxonomy, adoption playbook concepts, and "
        "capability definitions have been adapted from the FinOps Foundation under a Creative Commons "
        "Attribution 4.0 International License (CC BY 4.0). Referenced open standards include FinOps "
        "Principles, the FinOps Framework (4 Domains and 22 Capabilities), the FinOps Maturity Model "
        "(Crawl, Walk, Run), the FinOps Assessment 5-Lens Model (Knowledge, Process, Metrics, Adoption, "
        "Automation), the FinOps Foundation Public Sector FinOps Playbook, and the FinOps Open Cost & "
        "Usage Specification (FOCUS) by the FinOps Foundation (https://www.finops.org/). "
        "This independent assessment report is not affiliated with, endorsed by, or certified by the "
        "FinOps Foundation."
    )

    p3 = doc.add_paragraph()
    r3 = p3.add_run("Assessment Scope & Disclaimer: ")
    r3.bold = True
    p3.add_run(
        "Maturity ratings (0.0–5.0), industry peer benchmarks, and estimated savings ranges represent "
        "point-in-time evaluations derived from stakeholder interviews, billing telemetry, and cloud "
        "governance reviews. Not all organizations target a full 'Run' maturity state across every "
        "capability; target states are calibrated to organizational risk profile, regulatory obligations, "
        "and business return on investment."
    )
    return True


def _add_finops_executive_summary_section(
    doc: docx.Document,
    exec_sum: Optional[Dict[str, Any]],
    heading: str = "1.0 Executive Summary",
    chart_bundle: Optional[Dict[str, Any]] = None,
    data: Optional[Dict[str, Any]] = None,
) -> bool:
    if not isinstance(exec_sum, dict) or not exec_sum:
        return False

    doc.add_heading(heading, level=1)

    profile = (chart_bundle or {}).get("profile")
    if profile is None and isinstance(data, dict):
        profile = resolve_finops_framework_profile(data)

    # Opening framework methodology paragraph (FinOps Foundation compliant)
    doc.add_paragraph(
        "This FinOps Maturity Assessment follows the framework and maturity model established by the "
        "FinOps Foundation. The objective is to quantify current cloud financial management maturity on "
        "a 1.0 to 5.0 scale across the Crawl, Walk, and Run continuum, compare it against a tailored "
        "target state and industry peer benchmark across the four FinOps Foundation Domains and 22 "
        "Capabilities, and provide immediately actionable recommendations to close priority gaps."
    )

    takeaway = exec_sum.get("executive_takeaway")
    if takeaway:
        p_t = doc.add_paragraph()
        rt = p_t.add_run("Executive Takeaway: ")
        rt.bold = True
        rt.font.color.rgb = _HEX_ACCENT_BLUE
        p_t.add_run(str(takeaway))

    # Metric summary table (enhanced with Weighted Current, Target & Benchmark from profile)
    cur_score = profile.get("overall_current") if profile else exec_sum.get("maturity_score")
    if cur_score is None:
        cur_score = exec_sum.get("maturity_score")
    tgt_score = profile.get("overall_target") if profile else exec_sum.get("target_maturity_score")
    if tgt_score is None:
        tgt_score = exec_sum.get("target_maturity_score")
    bench_score = profile.get("overall_benchmark") if profile else exec_sum.get("industry_benchmark_score")
    if bench_score is None:
        bench_score = exec_sum.get("industry_benchmark_score")

    headers = [
        "Overall Maturity",
        "Weighted Score (1-5)",
        "Target Score (1-5)",
        "Industry Benchmark",
        "Annual Cloud Spend",
        "Target Savings",
    ]
    table = doc.add_table(rows=1, cols=len(headers))
    _set_header_row(table, headers)
    row = table.add_row().cells
    row[0].text = str((profile.get("overall_current_maturity") if profile else None) or exec_sum.get("overall_maturity") or "Crawl")
    row[1].text = str(cur_score if cur_score is not None else "N/A")
    row[2].text = str(tgt_score if tgt_score is not None else "N/A")
    row[3].text = str(bench_score if bench_score is not None else "N/A")
    row[4].text = str(exec_sum.get("annual_cloud_spend_estimate") or exec_sum.get("annual_cloud_spend") or "N/A")
    row[5].text = str(exec_sum.get("estimated_savings_percentage") or exec_sum.get("identified_savings_potential") or "N/A")
    apply_iso_table_formatting(table, doc)
    doc.add_paragraph()

    # Scoring & Capability Weighting Disclosure Note
    weights_info = (profile or {}).get("weights") or {}
    weights_note = (profile or {}).get("weights_note") or ""
    if weights_note or weights_info:
        p_w = doc.add_paragraph()
        rw_hdr = p_w.add_run("Scoring & Capability Weighting Note: ")
        rw_hdr.bold = True
        rw_hdr.font.color.rgb = _HEX_ACCENT_BLUE
        preset_label = str(weights_info.get("preset") or "enterprise_default").replace("_", " ").title()
        rationale = str(weights_info.get("rationale") or "").strip()
        note_body = (
            f"{weights_note} (Profile: {preset_label}). "
            f"{rationale + ' ' if rationale else ''}"
            "All domain and overall maturity scores are computed as percentage-weighted averages normalized to 100% "
            "and may be customized per client priority via the FinOps Consulting Agent or the Excel Assessment Workbook "
            "('Capability Weights & Config' and 'Maturity Scorecard & Grading' tabs)."
        )
        p_w.add_run(note_body)

    # Visual 1: FinOps Foundation Domains & Capabilities Map
    if chart_bundle and chart_bundle.get("framework_map"):
        _add_centered_picture(
            doc,
            chart_bundle["framework_map"],
            width_inches=6.3,
            caption="Figure 1: FinOps Foundation Framework — 4 Domains and 22 Core Capabilities (CC BY 4.0).",
        )

    # Visual 2: Executive Maturity Gauges & 4-Domain Overview
    if chart_bundle and chart_bundle.get("executive_overview"):
        doc.add_paragraph(
            "The visual overview below quantifies where the organization currently sits on the Crawl, Walk, "
            "and Run maturity scale versus its target state and industry peer benchmark, followed by "
            "domain-level ratings across all four pillars."
        )
        _add_centered_picture(
            doc,
            chart_bundle["executive_overview"],
            width_inches=6.3,
            caption="Figure 2: Overall Current vs. Target Maturity Ratings (with Industry Benchmark) and 4-Domain Overview.",
        )

    # Visual 3: CFO Cloud Spend & Addressable Savings Waterfall Bridge
    if chart_bundle and chart_bundle.get("savings_waterfall"):
        _add_centered_picture(
            doc,
            chart_bundle["savings_waterfall"],
            width_inches=6.3,
            caption="Figure 3: CFO Cloud Spend & Addressable Savings Bridge (Annualized Run-Rate Reduction).",
        )

    # Strengths and Gaps
    strengths = exec_sum.get("key_strengths") or []
    if strengths:
        doc.add_heading("1.1 Key Strengths Observed", level=2)
        for s in strengths:
            doc.add_paragraph(f"• {s}")

    gaps = exec_sum.get("critical_gaps") or []
    if gaps:
        doc.add_heading("1.2 Critical Gaps & Vulnerabilities", level=2)
        for g in gaps:
            doc.add_paragraph(f"• {g}")

    # Curated Top 10 Highest-ROI Priority Actions (as highlighted in full FinOps reports)
    top_10 = _build_top_10_priority_actions(exec_sum, data, profile)
    if top_10:
        doc.add_heading("1.3 Curated Top 10 Highest-ROI Priority Actions", level=2)
        doc.add_paragraph(
            "Out of the full set of capability recommendations in this report, the ten actions below "
            "deliver the highest return on investment by targeting the largest maturity gaps and immediate "
            "cost-recapture opportunities with pragmatic implementation effort."
        )
        t10_headers = ["Rank", "Capability / Domain", "Priority Action", "Effort", "ROI / Impact", "Timeframe"]
        t10_table = doc.add_table(rows=1, cols=len(t10_headers))
        _set_header_row(t10_table, t10_headers)
        for idx, act in enumerate(top_10[:10], start=1):
            r = t10_table.add_row().cells
            r[0].text = f"#{act.get('rank', idx)}"
            cap_dom = act.get("capability") or act.get("domain") or "FinOps"
            r[1].text = str(cap_dom)
            r[2].text = str(act.get("action") or act.get("title") or "")
            r[3].text = str(act.get("effort") or "Medium")
            r[4].text = str(act.get("roi_impact") or act.get("financial_impact") or "High")
            r[5].text = str(act.get("timeframe") or ("0-30 Days" if idx <= 3 else ("30-90 Days" if idx <= 7 else "90-180 Days")))
        apply_iso_table_formatting(t10_table, doc)
        doc.add_paragraph()

    # Dedicated Subsection 1.4: Scoring Methodology & Capability Weighting Model
    if profile and profile.get("domains"):
        doc.add_heading("1.4 Scoring Methodology & Capability Weighting Model", level=2)
        w_info = profile.get("weights") or {}
        preset_disp = str(w_info.get("preset") or "enterprise_default").replace("_", " ").title()
        rationale_txt = str(w_info.get("rationale") or "").strip()
        w_cur_disp = profile.get("overall_current", 0.0)
        u_cur_disp = profile.get("unweighted_current", w_cur_disp)
        doc.add_paragraph(
            f"Overall and domain maturity scores are calculated using percentage-normalized capability weighting "
            f"(summing to 100.0%). Active Profile: {preset_disp} ({'Custom' if w_info.get('is_custom') else 'Default'}). "
            f"Weighted Composite Score: {w_cur_disp:.1f} / 5.0 (Unweighted Baseline: {u_cur_disp:.1f} / 5.0). "
            f"{rationale_txt}"
        )
        doc.add_paragraph(
            "Built-in Presets & Customization: Weights may be tailored to any organization's priorities via the "
            "FinOps Consulting Agent (using natural language or presets: Enterprise Default, Regulated Banking, "
            "Cost-Reduction Sprint, or Equal) or edited directly in the Excel Assessment Workbook "
            "('Capability Weights & Config' tab for all 22 capabilities and 'Maturity Scorecard & Grading' Col I). "
            "Any capability set to 0% is excluded and remaining weights automatically normalize to 100%."
        )
        if chart_bundle and chart_bundle.get("weighting_model"):
            _add_centered_picture(
                doc,
                chart_bundle["weighting_model"],
                width_inches=6.35,
                caption="Figure 4: FinOps Scoring Methodology — 4-Domain Percentage Weight Distribution & Top 10 Weighted Capabilities.",
            )

        # Full 4-Domain & 22-Capability Weighting Breakdown Table
        wt_headers = ["Domain", "Domain Weight (%)", "Capability", "Capability Weight (%)", "Current Rating", "Weighted Contribution"]
        wt_table = doc.add_table(rows=1, cols=len(wt_headers))
        _set_header_row(wt_table, wt_headers)
        total_wt = 0.0
        total_contrib = 0.0
        for dom in profile["domains"]:
            dom_w = float(dom.get("weight_pct", 25.0))
            for idx_c, cap in enumerate(dom.get("capabilities", [])):
                cw = float(cap.get("weight_pct", 0.0))
                contrib = round(float(cap["current_score"]) * (cw / 100.0), 3)
                total_wt += cw
                total_contrib += contrib
                wr = wt_table.add_row().cells
                wr[0].text = f"{dom['number']} {dom['title']}" if idx_c == 0 else ""
                wr[1].text = f"{dom_w:.1f}%" if idx_c == 0 else ""
                wr[2].text = f"{cap['id']} {cap['name']}"
                wr[3].text = f"{cw:.1f}%"
                wr[4].text = f"{cap['current_score']:.1f} / 5.0"
                wr[5].text = f"{contrib:.2f}"
        tot_r = wt_table.add_row().cells
        tot_r[0].text = "TOTAL (NORMALIZED)"
        tot_r[1].text = "100.0%"
        tot_r[2].text = "22 Official Capabilities"
        tot_r[3].text = f"{round(total_wt, 1):.1f}%"
        tot_r[4].text = f"{w_cur_disp:.1f} / 5.0"
        tot_r[5].text = f"{total_contrib:.2f}"
        apply_iso_table_formatting(wt_table, doc)
        doc.add_paragraph()

    return True


def _build_top_10_priority_actions(
    exec_sum: Dict[str, Any],
    data: Optional[Dict[str, Any]],
    profile: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Returns up to 10 curated highest-ROI priority actions from explicit JSON,
    actionable_recommendations, and largest capability maturity gaps."""
    explicit = exec_sum.get("top_10_priority_actions")
    if isinstance(explicit, list) and explicit:
        out = []
        for idx, item in enumerate(explicit[:10], start=1):
            if isinstance(item, dict):
                out.append(item)
            else:
                out.append({"rank": idx, "capability": "FinOps", "action": str(item), "effort": "Medium", "roi_impact": "High"})
        return out

    actions: List[Dict[str, Any]] = []
    seen_titles = set()

    if isinstance(data, dict):
        for rec in (data.get("actionable_recommendations") or []):
            if not isinstance(rec, dict):
                continue
            title = str(rec.get("title") or "").strip()
            if title and title.lower() not in seen_titles:
                seen_titles.add(title.lower())
                pri = str(rec.get("priority", "P1")).upper()
                actions.append({
                    "capability": rec.get("domain", "FinOps"),
                    "action": title,
                    "effort": rec.get("effort", "Medium"),
                    "roi_impact": rec.get("estimated_annual_savings") or rec.get("financial_impact") or "High",
                    "timeframe": "0-30 Days" if pri == "P1" else ("30-90 Days" if pri == "P2" else "90-180 Days"),
                })

    if profile and len(actions) < 10:
        all_caps = [
            cap
            for dom in profile.get("domains", [])
            for cap in dom.get("capabilities", [])
            if cap.get("assessed", True)
        ]
        # Sort by largest maturity gap descending
        all_caps.sort(key=lambda c: (-float(c.get("gap", 0.0)), float(c.get("current_score", 5.0))))
        for cap in all_caps:
            if len(actions) >= 10:
                break
            cap_actions = cap.get("action_items") or []
            if not cap_actions:
                continue
            a_title, a_detail = cap_actions[0]
            label = f"{a_title}: {a_detail}" if a_title and a_detail else (a_title or a_detail)
            key = f"{cap['name']}:{a_title}".lower()
            if key in seen_titles or label.lower() in seen_titles:
                continue
            seen_titles.add(key)
            gap = float(cap.get("gap", 1.0))
            actions.append({
                "capability": f"{cap['id']} {cap['name']}",
                "action": label,
                "effort": "Low" if gap <= 1.2 else ("Medium" if gap <= 2.0 else "High"),
                "roi_impact": f"Closes {gap:.1f}-pt gap ({cap['current_score']:.1f} -> {cap['target_score']:.1f})",
                "timeframe": "0-30 Days" if len(actions) < 3 else ("30-90 Days" if len(actions) < 7 else "90-180 Days"),
            })

    for idx, item in enumerate(actions[:10], start=1):
        item["rank"] = idx
    return actions[:10]


def _add_finops_maturity_dashboard_section(
    doc: docx.Document,
    chart_bundle: Optional[Dict[str, Any]],
    heading: str = "2.0 FinOps Maturity Dashboard",
) -> bool:
    """Renders the dedicated full-width 6-Panel FinOps Maturity Dashboard page."""
    if not chart_bundle or not chart_bundle.get("full_dashboard"):
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        "The FinOps Maturity Dashboard below consolidates overall organizational ratings against industry "
        "peer benchmarks alongside individual Current (blue) vs. Target (green) capability scores on a "
        "0.0–5.0 scale across all four FinOps Foundation Domains and 22 Capabilities."
    )
    _add_centered_picture(
        doc,
        chart_bundle["full_dashboard"],
        width_inches=6.45,
        caption="Figure 3: Complete FinOps Foundation Maturity Dashboard — Overall, 4 Domains, and 22 Capabilities.",
    )

    # Compact 4-Domain numerical summary table beneath the dashboard (including Domain Weight %)
    profile = chart_bundle.get("profile") or {}
    domains = profile.get("domains") or []
    if domains:
        headers = [
            "FinOps Foundation Domain",
            "Weight (%)",
            "Current Rating",
            "Current Maturity",
            "Target Rating",
            "Target Maturity",
            "Gap",
            "Benchmark",
        ]
        table = doc.add_table(rows=1, cols=len(headers))
        _set_header_row(table, headers)
        for dom in domains:
            r = table.add_row().cells
            r[0].text = f"{dom['number']} {dom['title']}"
            r[1].text = f"{float(dom.get('weight_pct', 25.0)):.1f}%"
            r[2].text = f"{dom['current_score']:.1f} / 5.0"
            r[3].text = str(dom["current_maturity"])
            r[4].text = f"{dom['target_score']:.1f} / 5.0"
            r[5].text = str(dom["target_maturity"])
            r[6].text = f"+{round(dom['target_score'] - dom['current_score'], 1):.1f}"
            r[7].text = f"{dom['industry_benchmark']:.1f}"
        apply_iso_table_formatting(table, doc)
        w_note = profile.get("weights_note")
        scale_note = "Maturity Scale Thresholds: Crawl = 1.0–2.1 | Walk = 2.2–3.5 | Run = 3.6–5.0."
        note_text = (
            f"Note: {w_note}. Domain and overall ratings reflect percentage-weighted capability scores. {scale_note}"
            if w_note
            else f"Note: {scale_note}"
        )
        p_wn = doc.add_paragraph()
        r_wn = p_wn.add_run(note_text)
        r_wn.italic = True
        r_wn.font.size = Pt(8.5)
        r_wn.font.color.rgb = _HEX_MUTED_TEXT
        doc.add_paragraph()

    return True


def _add_finops_capability_details_section(
    doc: docx.Document,
    profile: Dict[str, Any],
    domain_charts: Optional[Dict[str, str]] = None,
    heading: str = "3.0 FinOps Foundation Domain & Capability Recommendation Details",
) -> bool:
    """Renders the full 4-Domain / 22-Capability deep-dive report matching the official
    FinOps Foundation assessment format:
    - Domain outcome description + embedded Per-Domain Bar Chart Card
    - For each Capability: Definition, Score Strip, Current Situation, Recommendation,
      Numbered Action Items, and Bulleted Benefits."""
    domains = profile.get("domains") or []
    if not domains:
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        "This section provides detailed current-state findings, customized target-state recommendations, "
        "prioritized action items, and expected business benefits for each of the four FinOps Foundation "
        "Domains and their 22 underlying Capabilities."
    )

    charts = domain_charts or {}

    for dom_idx, dom in enumerate(domains, start=1):
        doc.add_heading(f"3.{dom_idx} Domain {dom_idx}: {dom['title']}", level=2)
        doc.add_paragraph(dom["description"])

        # Per-domain capability bar chart card
        dom_chart_path = charts.get(dom["key"])
        if dom_chart_path:
            _add_centered_picture(
                doc,
                dom_chart_path,
                width_inches=5.8,
                caption=f"{dom['title']} — Current ({dom['current_score']:.1f}) vs. Target ({dom['target_score']:.1f}) Maturity Scores.",
            )

        for cap_idx, cap in enumerate(dom.get("capabilities", []), start=1):
            doc.add_heading(f"3.{dom_idx}.{cap_idx} {cap['name']} (Capability {cap['id']})", level=3)
            doc.add_paragraph(cap["definition"])

            if not cap.get("assessed", True):
                p_na = doc.add_paragraph()
                r_na = p_na.add_run("Scope Note: ")
                r_na.bold = True
                p_na.add_run(
                    "This capability was excluded from the current assessment scope and can be evaluated "
                    "in a subsequent FinOps maturity review cycle."
                )
                continue

            # Compact capability score strip (with Capability Weight %)
            s_headers = ["Current Rating", "Target Rating", "Maturity Gap", "Industry Benchmark", "Capability Weight"]
            s_tbl = doc.add_table(rows=1, cols=5)
            _set_header_row(s_tbl, s_headers)
            sr = s_tbl.add_row().cells
            sr[0].text = f"{cap['current_score']:.1f} / 5.0 ({cap['current_maturity']})"
            sr[1].text = f"{cap['target_score']:.1f} / 5.0 ({cap['target_maturity']})"
            sr[2].text = f"+{cap['gap']:.1f} pts" if cap["gap"] >= 0 else f"{cap['gap']:.1f} pts"
            sr[3].text = f"{cap['industry_benchmark']:.1f} / 5.0"
            sr[4].text = f"{float(cap.get('weight_pct', 0.0)):.1f}%"
            apply_iso_table_formatting(s_tbl, doc)

            # Current Situation
            p_cs_h = doc.add_paragraph()
            p_cs_h.paragraph_format.space_before = Pt(6)
            p_cs_h.paragraph_format.space_after = Pt(2)
            r = p_cs_h.add_run("Current Situation")
            r.bold = True
            r.font.size = Pt(10.5)
            r.font.color.rgb = _HEX_DARK_SLATE
            doc.add_paragraph(cap["current_situation"])

            # Recommendation
            p_rec_h = doc.add_paragraph()
            p_rec_h.paragraph_format.space_before = Pt(4)
            p_rec_h.paragraph_format.space_after = Pt(2)
            r = p_rec_h.add_run("Recommendation")
            r.bold = True
            r.font.size = Pt(10.5)
            r.font.color.rgb = _HEX_ACCENT_BLUE
            doc.add_paragraph(cap["recommendation"])

            # Action Items (numbered with bold lead-ins)
            actions = cap.get("action_items") or []
            if actions:
                p_ai_h = doc.add_paragraph()
                p_ai_h.paragraph_format.space_before = Pt(4)
                p_ai_h.paragraph_format.space_after = Pt(2)
                r = p_ai_h.add_run("Action Items")
                r.bold = True
                r.font.size = Pt(10.5)
                r.font.color.rgb = _HEX_DARK_SLATE
                for idx, (a_title, a_detail) in enumerate(actions, start=1):
                    pa = doc.add_paragraph()
                    pa.paragraph_format.left_indent = Inches(0.25)
                    pa.paragraph_format.space_before = Pt(1)
                    pa.paragraph_format.space_after = Pt(2)
                    rn = pa.add_run(f"{idx}. ")
                    rn.bold = True
                    if a_title:
                        rt = pa.add_run(f"{a_title}: ")
                        rt.bold = True
                    pa.add_run(a_detail)

            # Benefits (bulleted with bold lead-ins)
            benefits = cap.get("benefits") or []
            if benefits:
                p_bn_h = doc.add_paragraph()
                p_bn_h.paragraph_format.space_before = Pt(4)
                p_bn_h.paragraph_format.space_after = Pt(2)
                r = p_bn_h.add_run("Benefits")
                r.bold = True
                r.font.size = Pt(10.5)
                r.font.color.rgb = _HEX_DARK_SLATE
                p_intro = doc.add_paragraph("By implementing these recommendations, the organization can achieve several benefits:")
                p_intro.paragraph_format.space_after = Pt(2)
                for b_title, b_detail in benefits:
                    pb = doc.add_paragraph()
                    pb.paragraph_format.left_indent = Inches(0.25)
                    pb.paragraph_format.space_before = Pt(1)
                    pb.paragraph_format.space_after = Pt(2)
                    pb.add_run("• ")
                    if b_title:
                        rt = pb.add_run(f"{b_title}: ")
                        rt.bold = True
                    pb.add_run(b_detail)

    return True


def _add_finops_domains_section(
    doc: docx.Document, domains: Optional[Dict[str, Any]], heading: str = "4.0 Technical Cloud Domain Evidence & Telemetry"
) -> bool:
    if not isinstance(domains, dict) or not domains:
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        "Granular cloud financial management metrics and provider-specific practices observed across "
        "AWS, Azure, GCP, Network, AI/GenAI, and Sustainability workloads."
    )

    domain_configs = [
        ("cost_allocation_and_metadata", "Cost Allocation & Metadata", [
            ("Tagging Status", "tagging_policy_status", "tagging_strategy_coverage"),
            ("Allocated Spend", "allocation_percentage", "allocated_spend_percentage"),
            ("Unallocated Treatment", "unallocated_spend_treatment", None),
            ("Account Structure", "account_subscription_structure", None),
            ("FOCUS Alignment", "focus_specification_alignment", None),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("budgeting_and_forecasting", "Budgeting & Forecasting", [
            ("Forecasting Cadence", "forecasting_cadence", None),
            ("Budget Alerting", "budget_alerting_mechanisms", "budget_alert_thresholds"),
            ("Variance Threshold", "historical_variance_percentage", ("variance_percentage", "variance_threshold_percentage")),
            ("Anomaly Detection", "anomaly_detection_status", "anomaly_detection_mechanism"),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("rate_optimization", "Rate Optimization & Commitments", [
            ("Commitment Coverage", "commitment_coverage_percentage", None),
            ("Commitment Utilization", "commitment_utilization_percentage", None),
            ("Licensing Optimization", "licensing_optimization", "license_cost_optimization"),
            ("Preemptible / Spot Adoption", "spot_preemptible_adoption", None),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("workload_optimization", "Workload Optimization & Waste Elimination", [
            ("Rightsizing Cadence", "compute_rightsizing_cadence", None),
            ("Idle & Orphaned Cleanup", "idle_and_orphaned_resource_cleanup", "idle_resource_automation"),
            ("Storage Lifecycle Policies", "storage_lifecycle_policies", "storage_lifecycle_management"),
            ("Modernization Strategy", "architecture_modernization", "modern_architecture_adoption"),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("unit_economics_and_kpis", "Unit Economics & Business Value", [
            ("Primary Unit Metrics", "primary_unit_metrics", None),
            ("Tracking Maturity", "unit_economic_tracking_maturity", "business_driver_correlation_frequency"),
            ("Business Value Ratio", "business_value_metrics", "cogs_vs_opex_classification"),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("organizational_governance_and_culture", "Organizational Governance & Culture", [
            ("Operating Model", "finops_operating_model", None),
            ("Cross-Functional Alignment", "cross_functional_alignment", None),
            ("Policy Guardrails", "cloud_policy_guardrails", "engineering_cost_visibility"),
            ("Enablement & Training", "enablement_and_training", ("finops_certified_practitioners_count", "focp_certified_engineers_count")),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("network_and_data_transfer", "Network & Data Transfer", [
            ("Egress Spend %", "egress_spend_percentage", None),
            ("Private Connectivity Architecture", "private_connectivity_status", "nat_gateway_spend_optimization"),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("ai_and_data_platforms", "AI & Data Platforms", [
            ("AI Spend Tracking Granularity", "ai_spend_tracking_granularity", None),
            ("AI Unit Cost Metric", "ai_unit_cost_metric", "genai_unit_economics"),
            ("Lakehouse Cost Governance", "lakehouse_cost_governance", "data_warehouse_lakehouse_governance"),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("sustainability", "Cloud Sustainability & Carbon Tracking", [
            ("Carbon Emissions Tracking", "emissions_tracking_status", None),
            ("Green Region Policy", "green_region_policy", None),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
    ]

    for key, title, fields in domain_configs:
        dom_data = domains.get(key)
        if isinstance(dom_data, dict):
            doc.add_heading(title, level=2)
            headers = ["Dimension", "Assessment Finding / Metric"]
            table = doc.add_table(rows=1, cols=len(headers))
            _set_header_row(table, headers)
            for label, primary_key, fallback_key in fields:
                val = dom_data.get(primary_key)
                if val is None and fallback_key:
                    if isinstance(fallback_key, (tuple, list)):
                        for fk in fallback_key:
                            val = dom_data.get(fk)
                            if val is not None:
                                break
                    else:
                        val = dom_data.get(fallback_key)
                row = table.add_row().cells
                row[0].text = label
                row[1].text = str(val if val is not None else "Not Evaluated")
            apply_iso_table_formatting(table, doc)
            doc.add_paragraph()

            if dom_data.get("findings"):
                p = doc.add_paragraph()
                r = p.add_run("Detailed Findings: ")
                r.bold = True
                p.add_run(str(dom_data["findings"]))

            if dom_data.get("recommendations"):
                p = doc.add_paragraph()
                r = p.add_run("Strategic Recommendation: ")
                r.bold = True
                p.add_run(str(dom_data["recommendations"]))

    return True


def _add_finops_maturity_matrix_section(
    doc: docx.Document, matrix: Optional[List[Dict[str, Any]]], heading: str = "5.0 Capability Maturity Matrix"
) -> bool:
    items = [m for m in (matrix or []) if isinstance(m, dict)]
    if not items:
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        "Maturity rating per FinOps capability benchmarked across the Crawl (basic visibility), "
        "Walk (proactive control), and Run (automated, value-driven) development continuum."
    )

    headers = ["Capability ID", "Capability Name", "Domain", "Phase", "Current", "Target", "Score", "Observations"]
    table = doc.add_table(rows=1, cols=len(headers))
    _set_header_row(table, headers)

    for item in sorted(items, key=lambda x: _natural_sort_key(x.get("capability_id"))):
        row = table.add_row().cells
        row[0].text = str(item.get("capability_id", ""))
        row[1].text = str(item.get("name", ""))
        row[2].text = str(item.get("domain", ""))
        row[3].text = str(item.get("phase", ""))
        row[4].text = str(item.get("current_level", ""))
        row[5].text = str(item.get("target_level", ""))
        row[6].text = str(item.get("score", ""))
        row[7].text = str(item.get("observations", ""))

    apply_iso_table_formatting(table, doc)
    doc.add_paragraph()
    return True



def _add_finops_lens_assessments_section(
    doc: docx.Document,
    lens_assessments: Optional[List[Dict[str, Any]]],
    heading: str = "5.1 FinOps Foundation 5-Lens Capability Assessment",
    chart_bundle: Optional[Dict[str, Any]] = None,
    heading_level: int = 2,
) -> bool:
    items = [x for x in (lens_assessments or []) if isinstance(x, dict)]
    if not items:
        return False

    doc.add_heading(heading, level=heading_level)
    doc.add_paragraph(
        "Orthogonal capability maturity evaluation adapted from the FinOps Foundation 5-Lens Assessment Model (CC BY 4.0) "
        "(Knowledge, Process, Metrics, Adoption, Automation - scored 0 to 4 each, 0 to 20 total)."
    )

    if chart_bundle and chart_bundle.get("lens_radar"):
        _add_centered_picture(
            doc,
            chart_bundle["lens_radar"],
            width_inches=6.3,
            caption="5-Lens Maturity Radar & Root-Cause Bottleneck Diagnostics (Current vs. Target, 0-4 Scale).",
        )

    headers = [
        "Stakeholder Cohort",
        "Capability",
        "Current (0-20)",
        "Target (0-20)",
        "Relative Gap",
        "% Progress",
        "Current Maturity",
        "Target Maturity",
        "Comments",
    ]
    table = doc.add_table(rows=1, cols=len(headers))
    _set_header_row(table, headers)

    for item in items:
        row = table.add_row().cells
        row[0].text = str(item.get("target_group", ""))
        row[1].text = str(item.get("capability", ""))

        # extract_lens_scores_0_to_20 already includes the aggregate
        # current_score/target_score fallback (see its own docstring) --
        # no need to duplicate that logic here too.
        c_tot, t_tot, _ = extract_lens_scores_0_to_20(item)

        row[2].text = str(c_tot if c_tot is not None else "N/A")
        row[3].text = str(t_tot if t_tot is not None else "N/A")

        rel_gap = item.get("relative_gap")
        if rel_gap is None and isinstance(c_tot, (int, float)) and isinstance(t_tot, (int, float)):
            # CONFIRMED AS A REAL BUG: this computed current - target
            # (inverted), while every other gap figure in this report
            # (domain cards, capability table) uses target - current, so
            # the same underlying situation showed opposite-signed gaps
            # across different tables in the same document.
            rel_gap = t_tot - c_tot
        row[4].text = str(rel_gap if rel_gap is not None else "N/A")

        prog = item.get("progress_percentage")
        if prog is None and isinstance(c_tot, (int, float)) and isinstance(t_tot, (int, float)) and t_tot > 0:
            prog = f"{int(round((c_tot / t_tot) * 100))}%"
        elif isinstance(prog, (int, float)):
            prog = f"{int(round(prog * 100))}%"
        row[5].text = str(prog if prog is not None else "N/A")

        # CONFIRMED AS A REAL BUG: this used to hardcode its own 0-20-scale
        # thresholds (>=16 Run, >=8 Walk) instead of score_to_maturity's
        # canonical 0-5-scale ones (already imported above) -- a lens
        # total could render a different Crawl/Walk/Run label here than
        # the rest of the report gave the same underlying score. Lens
        # totals are on a 0-20 scale (5 lenses x 0-4 each); divide by 4
        # to compare against the canonical 0-5 thresholds.
        c_num = c_tot if isinstance(c_tot, (int, float)) else 0
        t_num = t_tot if isinstance(t_tot, (int, float)) else 0
        row[6].text = str(item.get("current_maturity") or score_to_maturity(c_num / 4))
        row[7].text = str(item.get("target_maturity") or score_to_maturity(t_num / 4))
        row[8].text = str(item.get("comments") or item.get("notes") or "")

    apply_iso_table_formatting(table, doc)
    doc.add_paragraph()
    return True



def _add_finops_findings_section(
    doc: docx.Document, findings: Optional[List[Dict[str, Any]]], heading: str = "6.0 Observations & Gap Analysis"
) -> bool:
    items = [f for f in (findings or []) if isinstance(f, dict)]
    if not items:
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph("Comprehensive inventory of observed financial, operational, and architectural gaps.")

    headers = ["Finding ID", "Domain", "Severity", "Finding Title", "Description", "Business Impact"]
    table = doc.add_table(rows=1, cols=len(headers))
    _set_header_row(table, headers)

    for item in sorted(items, key=lambda x: _natural_sort_key(x.get("id"))):
        row = table.add_row().cells
        row[0].text = str(item.get("id", ""))
        row[1].text = str(item.get("domain", ""))
        row[2].text = str(item.get("severity", ""))
        row[3].text = str(item.get("title", ""))
        row[4].text = str(item.get("description", ""))
        row[5].text = str(item.get("business_impact", ""))

    apply_iso_table_formatting(table, doc)
    doc.add_paragraph()
    return True



def _add_finops_recommendations_section(
    doc: docx.Document,
    recommendations: Optional[List[Dict[str, Any]]],
    heading: str = "7.0 Prioritized Recommendations",
    chart_bundle: Optional[Dict[str, Any]] = None,
) -> bool:
    items = [r for r in (recommendations or []) if isinstance(r, dict)]
    if not items:
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        "Actionable recommendations prioritized by cost-saving potential, implementation effort "
        "(Cost-to-Optimize ROI lens), and execution velocity."
    )

    if chart_bundle and chart_bundle.get("roi_matrix"):
        _add_centered_picture(
            doc,
            chart_bundle["roi_matrix"],
            width_inches=6.35,
            caption="ROI vs. Implementation Effort Prioritization Matrix (Quick Wins, Strategic Bets & Cost-to-Optimize Guardrails).",
        )

    headers = ["Rec ID", "Priority", "Domain", "Title", "Effort", "Financial Impact", "Action Plan"]
    table = doc.add_table(rows=1, cols=len(headers))
    _set_header_row(table, headers)

    for item in sorted(items, key=lambda x: _natural_sort_key(x.get("id"))):
        row = table.add_row().cells
        row[0].text = str(item.get("id", ""))
        row[1].text = str(item.get("priority", ""))
        row[2].text = str(item.get("domain", ""))
        row[3].text = str(item.get("title", ""))
        row[4].text = str(item.get("effort", ""))
        row[5].text = str(item.get("financial_impact", ""))
        _set_cell_bullets(row[6], item.get("action_plan"))

    apply_iso_table_formatting(table, doc)
    doc.add_paragraph()
    return True



def _add_finops_roadmap_section(
    doc: docx.Document, roadmap: Optional[Dict[str, Any]], heading: str = "8.0 Implementation Roadmap"
) -> bool:
    if not isinstance(roadmap, dict) or not roadmap:
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        "Phased implementation timeline designed to capture fast cost recaptures while institutionalizing "
        "sustainable cultural and architectural governance."
    )

    phases = [
        ("Phase 1: Quick Wins (0-30 Days)", ["phase_1_quick_wins", "phase_1_quick_wins_30d"]),
        ("Phase 2: Operational Foundations (30-90 Days)", ["phase_2_foundations", "phase_2_foundational_capabilities_90d"]),
        ("Phase 3: Scale, Automation & Culture (90-180 Days)", ["phase_3_scale_and_culture", "phase_3_scale_and_culture_180d"]),
    ]

    for title, keys in phases:
        actions = []
        for k in keys:
            val = roadmap.get(k)
            if val and isinstance(val, list):
                actions = val
                break
        if actions:
            doc.add_heading(title, level=2)
            for a in actions:
                if isinstance(a, dict):
                    act_text = a.get("action") or a.get("title") or str(a)
                    owner = a.get("owner")
                    impact = a.get("impact") or a.get("deliverable")
                    meta = []
                    if owner:
                        meta.append(f"Owner: {owner}")
                    if impact:
                        meta.append(f"Target: {impact}")
                    suffix = f" [{', '.join(meta)}]" if meta else ""
                    doc.add_paragraph(f"• {act_text}{suffix}")
                else:
                    doc.add_paragraph(f"• {a}")

    return True


def _add_finops_adoption_playbook_section(
    doc: docx.Document,
    data: Optional[Dict[str, Any]] = None,
    chart_bundle: Optional[Dict[str, Any]] = None,
    heading: str = "8.5 FinOps Adoption Playbook, OCM & Cloud-Native Tooling",
) -> bool:
    """Renders the FinOps Foundation 3-Stage Adoption Playbook & Regulated Enterprise OCM
    section (CC BY 4.0):
    - Embedded 3-Stage Adoption & OCM Commitment Curve visual graphic
    - Organization Playbook Posture (if provided)
    - Enterprise & Regulated Stakeholder Personas Matrix (11 Personas)
    - Stage 3 FinOps Launch Readiness Checklist
    - Cloud-Native FinOps Tooling & Security/Accreditation Reference Matrix (AWS/Azure/GCP)
    """
    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        "Implementing FinOps in an enterprise or regulated organization requires more than technical "
        "optimization—it requires structured Organizational Change Management (OCM), InfoSec and "
        "procurement alignment, and phased adoption across federated business units. Adapted from the "
        "FinOps Foundation Playbook (CC BY 4.0), this section provides the adoption stages, stakeholder "
        "personas, launch readiness checklist, and compliant cloud-native tooling reference."
    )

    if chart_bundle and chart_bundle.get("adoption_playbook"):
        _add_centered_picture(
            doc,
            chart_bundle["adoption_playbook"],
            width_inches=6.4,
            caption="Figure 4: FinOps 3-Stage Adoption Playbook, OCM Commitment Curve (Awareness -> Advocacy), and Regulated Rollout Guardrails.",
        )

    # Organization-specific adoption playbook context (if populated)
    raw = data if isinstance(data, dict) else {}
    pb = raw.get("adoption_playbook") if isinstance(raw.get("adoption_playbook"), dict) else {}
    domains = raw.get("domains") if isinstance(raw.get("domains"), dict) else {}
    gov_dom = domains.get("organizational_governance_and_culture") or {}
    alloc_dom = domains.get("cost_allocation_and_metadata") or {}
    rate_dom = domains.get("rate_optimization") or {}
    work_dom = domains.get("workload_optimization") or {}

    posture_rows = [
        ("FinOps Organizational Home", pb.get("organizational_home") or gov_dom.get("finops_operating_model")),
        ("Current OCM Commitment Stage", pb.get("ocm_stage") or gov_dom.get("ocm_and_federated_pacing")),
        ("Data Classification & InfoSec Tool Vetting", pb.get("data_classification") or gov_dom.get("infosec_tool_vetting_status")),
        ("Reseller & CMSP Billing Access / RACI", pb.get("reseller_or_cmsp_model") or alloc_dom.get("reseller_billing_access")),
        ("Contractual Commitment Guardrails", pb.get("contractual_commitment_constraints") or rate_dom.get("contractual_commitment_guardrails")),
        ("TBM & Pragmatic Tagging Alignment", alloc_dom.get("tbm_and_tagging_alignment")),
        ("Cost-to-Optimize vs. Savings ROI Governance", work_dom.get("cost_to_optimize_roi_governance")),
    ]
    populated_posture = [(k, str(v)) for k, v in posture_rows if v]
    if populated_posture:
        doc.add_heading("Organizational Adoption & Governance Posture", level=2)
        p_tbl = doc.add_table(rows=1, cols=2)
        _set_header_row(p_tbl, ["Playbook Governance Dimension", "Current Posture / Assessment Input"])
        for k, v in populated_posture:
            r = p_tbl.add_row().cells
            r[0].text = k
            r[1].text = v
        apply_iso_table_formatting(p_tbl, doc)
        doc.add_paragraph()

    # 1. Stakeholder Personas Matrix
    doc.add_heading("Enterprise & Regulated FinOps Stakeholder Personas", level=2)
    doc.add_paragraph(
        "Regulated enterprises and public-sector agencies involve critical personas beyond standard "
        "commercial teams—including Capital Planning/EA, Contracting/Procurement, Cyber Security/InfoSec, "
        "CMSPs, and Cloud Resellers. Every persona must have clear RACI boundaries before scaling FinOps."
    )
    per_headers = ["Stakeholder Persona", "Commercial", "Regulated / Public Sector", "Primary Focus & FinOps Responsibilities"]
    per_tbl = doc.add_table(rows=1, cols=4)
    _set_header_row(per_tbl, per_headers)
    for p_item in FINOPS_ENTERPRISE_PERSONAS:
        r = per_tbl.add_row().cells
        r[0].text = p_item["persona"]
        r[1].text = p_item["commercial"]
        r[2].text = p_item["regulated"]
        r[3].text = p_item["focus"]
    apply_iso_table_formatting(per_tbl, doc)
    doc.add_paragraph()

    # 2. Stage 3 FinOps Launch Readiness Checklist
    doc.add_heading("FinOps Launch Readiness Checklist (Stages 1–3)", level=2)
    doc.add_paragraph(
        "Use this gate checklist with stakeholders prior to launching operational FinOps cadences to "
        "ensure foundational taxonomy, InfoSec approvals, phased KPI waves, and early-adopter wins are in place."
    )
    chk_headers = ["Playbook Stage", "Readiness Gate", "Verification Criteria"]
    chk_tbl = doc.add_table(rows=1, cols=3)
    _set_header_row(chk_tbl, chk_headers)
    for c_item in FINOPS_ADOPTION_READINESS_CHECKLIST:
        r = chk_tbl.add_row().cells
        r[0].text = c_item["stage"]
        r[1].text = c_item["item"]
        r[2].text = c_item["criteria"]
    apply_iso_table_formatting(chk_tbl, doc)
    doc.add_paragraph()

    # 3. Cloud-Native Tooling & Security/Accreditation Matrix
    doc.add_heading("Cloud-Native FinOps Tooling & Security Compliance Reference", level=2)
    doc.add_paragraph(
        "When data classification or information-sharing controls restrict third-party SaaS FinOps "
        "platforms or external AI tooling, organizations can achieve strong Crawl-to-Walk execution using "
        "the vetted cloud-native FinOps services below (subject to InfoSec / Authorizing Official approval)."
    )
    tl_headers = ["Provider", "Native Service", "FinOps Capabilities", "Security & Accreditation Considerations"]
    tl_tbl = doc.add_table(rows=1, cols=4)
    _set_header_row(tl_tbl, tl_headers)
    for t_item in FINOPS_CLOUD_NATIVE_TOOLS:
        r = tl_tbl.add_row().cells
        r[0].text = t_item["provider"]
        r[1].text = t_item["service"]
        r[2].text = t_item["capabilities"]
        r[3].text = t_item["compliance_note"]
    apply_iso_table_formatting(tl_tbl, doc)
    doc.add_paragraph()

    return True


def _add_finops_glossary_section(
    doc: docx.Document, glossary: Optional[List[Dict[str, Any]]], heading: str = "9.0 FinOps Glossary & References"
) -> bool:
    items = [g for g in (glossary or []) if isinstance(g, dict)]
    if not items:
        return False

    doc.add_heading(heading, level=1)
    headers = ["Term", "FinOps Definition & Standard"]
    table = doc.add_table(rows=1, cols=len(headers))
    _set_header_row(table, headers)

    for item in sorted(items, key=lambda x: str(x.get("term", "")).lower()):
        row = table.add_row().cells
        row[0].text = str(item.get("term", ""))
        row[1].text = str(item.get("definition", ""))

    apply_iso_table_formatting(table, doc)
    doc.add_paragraph()
    return True


def lint_finops_docx(docx_path: str, *, allow_not_evaluated: bool = False) -> List[str]:
    """Post-generation quality gate for FinOps Word reports (.docx).

    Delegates common structural checks (Figure numbering, TOC placeholder, Heading 1/2/3
    sequential hierarchy) to the shared `lint_standard_docx()`, and adds FinOps-specific
    checks for capability narrative boilerplate/recycling and unexpected `Not Evaluated` cells.
    """
    issues: List[str] = lint_standard_docx(docx_path, require_numbered_h2=True)
    doc = docx.Document(docx_path)

    # FinOps-specific check 1: capability Current Situation & Recommendation narratives
    boilerplate_markers = (
        "standardize cross-functional processes, instrument automated telemetry",
        "with opportunities to formalize standards, improve metric coverage, and increase automation",
    )
    situations: Dict[str, str] = {}
    recommendations: Dict[str, str] = {}
    current_cap = ""
    paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for idx, txt in enumerate(paras):
        if re.match(r"^\d+\.\d+(?:\.\d+)?\s+[A-Z]", txt) and len(txt) < 90:
            current_cap = txt
        elif txt == "Current Situation" and idx + 1 < len(paras):
            body = paras[idx + 1]
            for marker in boilerplate_markers:
                if marker in body.lower():
                    issues.append(f"Boilerplate Current Situation in '{current_cap}'.")
            if body in situations:
                issues.append(f"Recycled Current Situation shared by '{situations[body]}' and '{current_cap}'.")
            else:
                situations[body] = current_cap
        elif txt == "Recommendation" and idx + 1 < len(paras):
            body = paras[idx + 1]
            for marker in boilerplate_markers:
                if marker in body.lower():
                    issues.append(f"Boilerplate Recommendation in '{current_cap}'.")
            if body in recommendations:
                issues.append(f"Recycled Recommendation shared by '{recommendations[body]}' and '{current_cap}'.")
            else:
                recommendations[body] = current_cap

    # FinOps-specific check 2: Section 4.0 tables for unexpected 'Not Evaluated' cells
    if not allow_not_evaluated:
        for t_idx, tbl in enumerate(doc.tables):
            if tbl.rows and len(tbl.rows[0].cells) == 2 and tbl.rows[0].cells[0].text.strip() == "Dimension":
                for row in tbl.rows[1:]:
                    dim = row.cells[0].text.strip()
                    val = row.cells[1].text.strip()
                    if val == "Not Evaluated":
                        issues.append(f"Table {t_idx + 1} dimension '{dim}' rendered as 'Not Evaluated'.")

    return issues

