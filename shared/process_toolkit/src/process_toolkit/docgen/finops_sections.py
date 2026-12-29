"""Bespoke, professional Word document renderers for FinOps Foundation-compliant
maturity assessment reports.

Aligned with the official FinOps Foundation Framework (4 Domains, 22 Capabilities,
Crawl/Walk/Run maturity continuum, 5-Lens Assessment Model, and FOCUS 1.1) under
CC BY 4.0 attribution.

Renders:
1. Executive Summary, Financial KPI Scorecard, savings position, Domains & Capabilities Map,
   Maturity Gauges & Domain Overview, Strengths/Gaps, and Curated Top 10 ROI Actions
2. FinOps Foundation Attribution & Notice (CC BY 4.0)
3. Full 6-Panel FinOps Maturity Dashboard (Overall + 4 Domains x 22 Capabilities)
4. FinOps Recommendation Details across all 4 Domains & 22 Capabilities
   (Per-Domain Dashboard Card, Capability Definition, Maturity Strip, Current Situation,
    Recommendation, Numbered Action Items, and any captured Benefits)
5. Detailed Cloud Domain Technical Metrics (AWS / Azure / GCP / AI / Network)
6. Capability Maturity Matrix & 5-Lens Diagnostic Assessment
7. Observations & Gap Analysis
8. Prioritized Actionable Recommendations Backlog and finding-to-outcome traceability
9. 30-60-90-180 Day Implementation Roadmap
10. FinOps Glossary & Framework References
"""

import math
import re
from typing import Any, Dict, List, Optional

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from docx.text.paragraph import Paragraph

from process_toolkit.docgen.structure import (
    apply_iso_table_formatting,
    _set_table_cell_margins,
    fit_table_columns,
    lint_standard_docx,
    _set_cell_bullets,
)
from process_toolkit.docgen.design_sections import _natural_sort_key
from process_toolkit.docgen.finops_charts import (
    FINOPS_ADOPTION_READINESS_CHECKLIST,
    FINOPS_CLOUD_NATIVE_TOOLS,
    FINOPS_ENTERPRISE_PERSONAS,
    MATURITY_BANDS_TEXT,
    extract_lens_scores_0_to_20,
    resolve_finops_framework_profile,
    score_to_maturity,
)
from process_toolkit.finops.validation import (
    build_finops_traceability,
    compute_savings_position,
    format_savings_usd,
    get_captured_roadmap_phases,
    has_captured_adoption_playbook,
    has_captured_value,
    has_public_sector_scope,
    normalize_captured_domains,
)

# Accent colors for structured sub-headings inside capability blocks
_HEX_ACCENT_BLUE = RGBColor(30, 91, 136)   # #1E5B88
_HEX_DARK_SLATE = RGBColor(15, 23, 42)     # #0F172A
_HEX_MUTED_TEXT = RGBColor(71, 85, 105)    # #475569


def _set_header_row(table, headers: List[str]) -> None:
    for idx, label in enumerate(headers):
        table.rows[0].cells[idx].text = label


def _format_table(table, doc: docx.Document) -> None:
    """Standard table styling, with columns sized to their text."""
    apply_iso_table_formatting(table, doc)
    fit_table_columns(table, doc)
    _set_table_cell_margins(table, top=60, bottom=60)


def _add_centered_picture(doc: docx.Document, img_path: Optional[str], width_inches: float = 6.3, caption: Optional[str] = None) -> None:
    if not img_path:
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(4)
    p.add_run().add_picture(img_path, width=Inches(width_inches))
    if caption:
        p.paragraph_format.keep_with_next = True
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


def _inherited_capabilities(profile: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Capabilities that carry their wider cloud domain's rating instead of one of their own."""
    return [
        c for d in (profile or {}).get("domains") or [] for c in d.get("capabilities") or []
        if c.get("assessed") and c.get("rating_inherited")
    ]


def _individually_assessed_score(profile: Optional[Dict[str, Any]]) -> Optional[float]:
    """Weighted score of only the capabilities that have a rating of their own."""
    own = [
        (float(c["current_score"]), float(c.get("weight_pct") or 0.0))
        for d in (profile or {}).get("domains") or [] for c in d.get("capabilities") or []
        if c.get("assessed") and not c.get("rating_inherited") and c.get("current_score") is not None
    ]
    weight = sum(w for _, w in own)
    return sum(s * w for s, w in own) / weight if weight > 0 else None


def _rating_basis(cap: Dict[str, Any]) -> str:
    return "Wider domain" if cap.get("rating_inherited") else "Individual"


def _usd_per_year(low: float, high: float) -> str:
    if abs(high - low) < 1:
        return f"{format_savings_usd(high)}/yr"
    return f"{format_savings_usd(low)} - {format_savings_usd(high)}/yr"


def _add_savings_position(doc: docx.Document, position: Optional[Dict[str, Any]]) -> None:
    """Splits the headline opportunity into what recommendations quantify and what is unscoped."""
    if not position or position["range_high_usd"] <= 0:
        return

    quantified = position["quantified_usd"]
    low, high = position["range_low_usd"], position["range_high_usd"]
    rows = [("Total estimated opportunity", _usd_per_year(low, high), "Estimate from the overall savings percentage. Not validated.")]
    if quantified > 0:
        rows.append((
            "Quantified in recommendations (gross)", _usd_per_year(quantified, quantified),
            "Sum of the recommendations' own estimates.",
        ))
        overlapping = position.get("overlapping_recommendation_ids") or []
        if overlapping:
            rows.append((
                "Net of overlap", "Not yet calculated",
                f"Lower than gross: {', '.join(overlapping)} act on the same compute spend. Net it once rightsizing is measured.",
            ))
    if position["unscoped_high_usd"] > 0:
        rows.append((
            "Not yet scoped", _usd_per_year(position["unscoped_low_usd"], position["unscoped_high_usd"]),
            "Unvalidated. No recommendation supports this amount yet, so leave it out of budgets and commitments.",
        ))
    p = doc.add_paragraph()
    p.paragraph_format.keep_with_next = True
    r = p.add_run("What the savings estimate rests on")
    r.bold = True
    r.font.color.rgb = _HEX_ACCENT_BLUE
    table = doc.add_table(rows=1, cols=3)
    _set_header_row(table, ["Savings", "Amount", "Basis"])
    for values in rows:
        for cell, value in zip(table.add_row().cells, values):
            cell.text = value
    _format_table(table, doc)
    doc.add_paragraph()


def _add_finops_traceability_table(doc: docx.Document, data: Optional[Dict[str, Any]]) -> bool:
    """Finding -> recommendation -> roadmap phase -> owner -> measure, with gaps shown as gaps."""
    rows = build_finops_traceability(data) if isinstance(data, dict) else []
    if not rows:
        return False
    doc.add_heading("Traceability", level=2)
    doc.add_paragraph("What each finding leads to, who is accountable, and how success is measured.")
    table = doc.add_table(rows=1, cols=5)
    _set_header_row(table, ["Finding", "Recommendation", "Roadmap", "Owner", "Success Measure"])
    for item in rows:
        rec = f"{item['recommendation_id']} {item['title']}".strip() if item["recommendation_id"] else "None yet"
        cells = table.add_row().cells
        cells[0].text = item["finding_id"] or "None linked"
        cells[1].text = rec
        cells[2].text = item["phase"] or "Not scheduled"
        cells[3].text = item["owner"] or "To be assigned"
        cells[4].text = item["success_measure"] or "To be agreed"
    _format_table(table, doc)
    doc.add_paragraph()
    return True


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
    r3 = p3.add_run("Assessment Scope, Methodology & Disclaimer: ")
    r3.bold = True
    p3.add_run(
        "The FinOps Foundation Framework taxonomy (4 Domains, 22 Capabilities, Crawl/Walk/Run terminology, and "
        "5-Lens diagnostic concepts) is adapted under CC BY 4.0. The 1.0–5.0 weighted composite scale "
        f"({MATURITY_BANDS_TEXT}), configurable percentage weighting, illustrative framework "
        "reference benchmarks, and financial scenarios are custom toolkit conventions — not an official FinOps "
        "Foundation certification or scoring standard. Target states are calibrated to organizational risk "
        "profile, governance needs, and return on investment; savings figures are indicative estimates rather "
        "than guaranteed financial outcomes."
    )
    return True


def _add_finops_executive_summary_section(
    doc: docx.Document,
    exec_sum: Optional[Dict[str, Any]],
    heading: str = "1.0 Executive Summary",
    chart_bundle: Optional[Dict[str, Any]] = None,
    data: Optional[Dict[str, Any]] = None,
) -> bool:
    if not isinstance(exec_sum, dict) or not has_captured_value(exec_sum):
        return False

    doc.add_heading(heading, level=1)

    profile = (chart_bundle or {}).get("profile")
    if profile is None and isinstance(data, dict):
        profile = resolve_finops_framework_profile(data)

    # Opening framework methodology paragraph (clear separation of CC BY 4.0 taxonomy vs custom toolkit model)
    doc.add_paragraph(
        "This FinOps Maturity Assessment adapts the FinOps Foundation Framework (CC BY 4.0) into a structured "
        f"1.0 to 5.0 weighted composite scale across the maturity continuum ({MATURITY_BANDS_TEXT}). "
        "Assessed capabilities are compared against target states and illustrative framework "
        "reference benchmarks to deliver prioritized, evidence-grounded recommendations for the scope captured."
    )

    takeaway = exec_sum.get("executive_takeaway")
    if has_captured_value(takeaway):
        p_t = doc.add_paragraph()
        rt = p_t.add_run("Executive Takeaway: ")
        rt.bold = True
        rt.font.color.rgb = _HEX_ACCENT_BLUE
        p_t.add_run(str(takeaway))

    # Metric summary table — ONLY include columns for metrics actually captured
    cur_score = profile.get("overall_current") if profile else None
    if cur_score is None and isinstance(exec_sum.get("maturity_score"), (int, float)):
        cur_score = exec_sum.get("maturity_score")
    tgt_score = profile.get("overall_target") if profile else None
    if tgt_score is None and isinstance(exec_sum.get("target_maturity_score"), (int, float)):
        tgt_score = exec_sum.get("target_maturity_score")
    bench_score = profile.get("overall_benchmark") if profile else None
    if bench_score is None and isinstance(exec_sum.get("industry_benchmark_score"), (int, float)):
        bench_score = exec_sum.get("industry_benchmark_score")
    overall_mat = (profile.get("overall_current_maturity") if profile else None) or (
        exec_sum.get("overall_maturity") if has_captured_value(exec_sum.get("overall_maturity")) else None
    )
    raw_spend = exec_sum.get("annual_cloud_spend_estimate") or exec_sum.get("annual_cloud_spend")
    if not has_captured_value(raw_spend):
        typed_spend = exec_sum.get("annual_cloud_spend_usd")
        if isinstance(typed_spend, (int, float)) and not isinstance(typed_spend, bool) and math.isfinite(typed_spend) and typed_spend >= 0:
            raw_spend = f"${typed_spend:,.0f}"
    raw_savings = exec_sum.get("estimated_savings_percentage") or exec_sum.get("identified_savings_potential")
    if not has_captured_value(raw_savings):
        p_min = exec_sum.get("estimated_savings_pct_min")
        p_max = exec_sum.get("estimated_savings_pct_max")
        valid_min = isinstance(p_min, (int, float)) and not isinstance(p_min, bool) and math.isfinite(p_min) and 0.0 <= p_min <= 100.0
        valid_max = isinstance(p_max, (int, float)) and not isinstance(p_max, bool) and math.isfinite(p_max) and 0.0 <= p_max <= 100.0
        if valid_min and valid_max:
            lo, hi = min(float(p_min), float(p_max)), max(float(p_min), float(p_max))
            raw_savings = f"{lo:g}%" if lo == hi else f"{lo:g}% - {hi:g}%"
        elif valid_min:
            raw_savings = f"{float(p_min):g}%"
        elif valid_max:
            raw_savings = f"{float(p_max):g}%"

    from ..finops.validation import (
        FINOPS_BENCHMARK_METADATA,
        validate_finops_consistency,
    )
    consistency = validate_finops_consistency(data) if isinstance(data, dict) else None
    cov_info = consistency.get("coverage") if consistency else None
    conf_info = consistency.get("confidence") if consistency else None

    kpi_pairs: List[tuple] = []
    if has_captured_value(overall_mat):
        kpi_pairs.append(("Overall Maturity", str(overall_mat)))
    inherited_count = len(_inherited_capabilities(profile))
    if cur_score is not None:
        kpi_pairs.append(("Weighted Score (1-5)", f"{cur_score} provisional" if inherited_count else str(cur_score)))
    if tgt_score is not None:
        kpi_pairs.append(("Target Score (1-5)", str(tgt_score)))
    if bench_score is not None:
        kpi_pairs.append(("Ref. Benchmark", str(bench_score)))
    if cov_info and cov_info.get("assessed_count", 0) > 0:
        kpi_pairs.append(("Coverage", f"{cov_info['weighted_coverage_pct']:.0f}% ({cov_info['assessed_count']}/{cov_info['applicable_count']})"))
    if inherited_count:
        individual = profile["assessed_capability_count"] - inherited_count
        kpi_pairs.append(("Individually Assessed", f"{individual} of {profile['assessed_capability_count']}"))
    if conf_info and conf_info.get("has_data") and conf_info.get("overall_confidence_pct") is not None:
        kpi_pairs.append(("Evidence Confidence", f"{conf_info['overall_confidence_label']} ({conf_info['overall_confidence_pct']:.0f}%)"))
    if has_captured_value(raw_spend):
        kpi_pairs.append(("Annual Cloud Spend", str(raw_spend)))
    if has_captured_value(raw_savings):
        kpi_pairs.append(("Est. Opportunity (Unvalidated)", str(raw_savings)))

    if kpi_pairs:
        headers = [k for k, _ in kpi_pairs]
        table = doc.add_table(rows=1, cols=len(headers))
        _set_header_row(table, headers)
        row = table.add_row().cells
        for idx_k, (_, val_k) in enumerate(kpi_pairs):
            row[idx_k].text = val_k
        _format_table(table, doc)
        doc.add_paragraph()

    # Assessment Coverage, Evidence Confidence & Benchmark Attribution Disclosure
    p_gov = doc.add_paragraph()
    rg_hdr = p_gov.add_run("Coverage, Confidence & Benchmark Transparency: ")
    rg_hdr.bold = True
    rg_hdr.font.color.rgb = _HEX_ACCENT_BLUE
    cov_str = cov_info["summary_label"] if cov_info else "Assessment coverage reflects captured domains."
    conf_str = (
        f"Evidence Confidence: {conf_info['overall_confidence_label']} ({conf_info['overall_confidence_pct']:.0f}% across {conf_info['evidence_records']} evidence-tracked items). "
        "This rates the evidence collected. It does not mean the capability ratings were independently validated."
        if (conf_info and conf_info.get("has_data") and conf_info.get("overall_confidence_pct") is not None)
        else "Evidence Confidence: Unverified / Stakeholder-Reported (no per-item empirical verification artifacts attached yet)."
    )
    basis_str = ""
    if inherited_count:
        basis_str = (
            f"Of these, {individual} were assessed individually and {inherited_count} carry the rating of their wider "
            "cloud domain, which is not an independent finding about each one. "
        )
        if cur_score is not None:
            own = _individually_assessed_score(profile)
            basis_str += (
                f"The overall {cur_score}/5.0 is therefore provisional until every capability has been assessed individually. "
                + (f"The {individual} assessed individually average {own:.1f} on the same weights. " if own is not None else "")
            )
    p_gov.add_run(f"{cov_str}. {basis_str}{conf_str} Benchmark Basis: {FINOPS_BENCHMARK_METADATA['disclaimer']}")

    _add_savings_position(doc, (consistency or {}).get("savings_position"))

    if consistency and (consistency["errors"] or consistency["warnings"]):
        p_review = doc.add_paragraph()
        r_review = p_review.add_run("Consistency Review")
        r_review.bold = True
        for severity, messages in (("Error", consistency["errors"]), ("Warning", consistency["warnings"])):
            for message in messages:
                p_check = doc.add_paragraph(style="List Bullet")
                r_check = p_check.add_run(f"{severity}: ")
                r_check.bold = True
                p_check.add_run(message)

    # Scoring & Capability Weighting Disclosure Note (only when capabilities/domains or custom weights captured)
    has_assessed_caps = bool(profile and profile.get("assessed_capability_count", 0) > 0)
    has_custom_weights = bool(isinstance(data, dict) and isinstance(data.get("capability_weights"), dict) and has_captured_value(data.get("capability_weights")))
    weights_info = (profile or {}).get("weights") or {}
    weights_note = (profile or {}).get("weights_note") or ""
    if (has_assessed_caps or has_custom_weights) and (weights_note or weights_info):
        p_w = doc.add_paragraph()
        rw_hdr = p_w.add_run("Scoring & Capability Weighting Note: ")
        rw_hdr.bold = True
        rw_hdr.font.color.rgb = _HEX_ACCENT_BLUE
        preset_label = str(weights_info.get("preset") or "enterprise_default").replace("_", " ").title()
        note_body = f"{weights_note} (Profile: {preset_label}). The scoring methodology below explains the weights."
        p_w.add_run(note_body)

    # Visual 1: FinOps Foundation Domains & Capabilities Map
    if chart_bundle and chart_bundle.get("framework_map"):
        _add_centered_picture(
            doc,
            chart_bundle["framework_map"],
            width_inches=6.3,
            caption="Figure 1: FinOps Foundation Framework — 4 Domains and 22 Core Capabilities (CC BY 4.0).",
        )

    # Visual 2: Executive Maturity Gauges & Domain Overview
    if chart_bundle and chart_bundle.get("executive_overview"):
        doc.add_paragraph(
            "The visual overview below quantifies where the organization currently sits on the Crawl, Walk, "
            "and Run maturity scale, against its target state and an illustrative reference benchmark."
        )
        _add_centered_picture(
            doc,
            chart_bundle["executive_overview"],
            width_inches=6.3,
            caption="Figure 2: Overall Current vs. Target Maturity Ratings (with Illustrative Reference Benchmark) and Assessed Domain Overview."
            + (" The overall score is provisional." if inherited_count else ""),
        )

    # Visual 3: quantified savings apart from the unscoped remainder
    if chart_bundle and chart_bundle.get("savings_waterfall"):
        _add_centered_picture(
            doc,
            chart_bundle["savings_waterfall"],
            width_inches=6.3,
            caption="Figure 3: Savings Opportunity — Quantified in Recommendations (Gross) and Not Yet Scoped.",
        )
        bridge_note = _savings_bridge_note(data)
        if bridge_note:
            p_bn = doc.add_paragraph()
            r_bn = p_bn.add_run(bridge_note)
            r_bn.italic = True
            r_bn.font.size = Pt(9)
            r_bn.font.color.rgb = _HEX_MUTED_TEXT

    # Strengths and Gaps
    strengths = [s for s in (exec_sum.get("key_strengths") or []) if has_captured_value(s)]
    if strengths:
        doc.add_heading("1.1 Key Strengths Observed", level=2)
        for s in strengths:
            doc.add_paragraph(f"• {s}").paragraph_format.space_after = Pt(3)

    gaps = [g for g in (exec_sum.get("critical_gaps") or []) if has_captured_value(g)]
    if gaps:
        doc.add_heading("1.2 Critical Gaps & Vulnerabilities", level=2)
        for g in gaps:
            doc.add_paragraph(f"• {g}").paragraph_format.space_after = Pt(3)

    # Curated Highest-ROI Priority Actions (strictly from captured data — never backfilled from defaults)
    top_10 = _build_top_10_priority_actions(exec_sum, data, profile)
    if top_10:
        actions_heading = (
            "1.3 Curated Top 10 Highest-ROI Priority Actions"
            if len(top_10) >= 10
            else "1.3 Curated Priority Actions"
        )
        doc.add_heading(actions_heading, level=2)
        doc.add_paragraph(
            "The highest-impact actions captured in this assessment. The recommendations section gives the plan for each."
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
            r[3].text = str(act.get("effort") or "—")
            r[4].text = str(act.get("roi_impact") or act.get("financial_impact") or "—")
            r[5].text = str(act.get("timeframe") or "—")
        _format_table(t10_table, doc)
        doc.add_paragraph()

    # Dedicated Subsection 1.4: Scoring Methodology & Capability Weighting Model (only for assessed capabilities)
    assessed_domains = [d for d in (profile.get("domains") or []) if d.get("assessed")] if profile else []
    if profile and (assessed_domains or has_custom_weights):
        doc.add_heading("1.4 Scoring Methodology & Capability Weighting Model", level=2)
        w_info = profile.get("weights") or {}
        preset_disp = str(w_info.get("preset") or "enterprise_default").replace("_", " ").title()
        rationale_txt = str(w_info.get("rationale") or "").strip()
        w_cur_disp = profile.get("overall_current")
        u_cur_disp = profile.get("unweighted_current") if profile.get("unweighted_current") is not None else w_cur_disp
        score_text = (
            f"Weighted Composite Score: {w_cur_disp:.1f} / 5.0 (Unweighted Baseline: {u_cur_disp:.1f} / 5.0). "
            if w_cur_disp is not None and u_cur_disp is not None
            else ""
        )
        doc.add_paragraph(
            f"Overall and domain maturity scores are calculated using percentage-normalized capability weighting "
            f"(summing to 100.0%). Active Profile: {preset_disp} ({'Custom' if w_info.get('is_custom') else 'Default'}). "
            f"{score_text}{rationale_txt}"
        )
        if chart_bundle and chart_bundle.get("weighting_model"):
            _add_centered_picture(
                doc,
                chart_bundle["weighting_model"],
                width_inches=6.35,
                caption="Figure 4: FinOps Scoring Methodology — Domain Percentage Weight Distribution & Top Weighted Capabilities.",
            )

        # Weighting Breakdown Table for assessed capabilities only
        assessed_rows = []
        raw_wt_sum = 0.0
        for dom in assessed_domains:
            dom_assessed_caps = [c for c in dom.get("capabilities", []) if c.get("assessed") and c.get("current_score") is not None]
            if not dom_assessed_caps:
                continue
            for c in dom_assessed_caps:
                raw_wt_sum += float(c.get("weight_pct", 0.0))
            assessed_rows.append((dom, dom_assessed_caps))

        if assessed_rows and raw_wt_sum > 0:
            wt_headers = ["Domain", "Domain Weight (%)", "Capability", "Capability Weight (%)", "Current Rating", "Weighted Contribution"]
            wt_table = doc.add_table(rows=1, cols=len(wt_headers))
            _set_header_row(wt_table, wt_headers)
            total_wt = 0.0
            total_contrib = 0.0
            cap_count = 0
            for dom, dom_caps in assessed_rows:
                dom_eff_w = sum(float(c.get("weight_pct", 0.0)) for c in dom_caps) / raw_wt_sum * 100.0
                for idx_c, cap in enumerate(dom_caps):
                    cw = float(cap.get("weight_pct", 0.0)) / raw_wt_sum * 100.0
                    contrib = round(float(cap["current_score"]) * (cw / 100.0), 3)
                    total_wt += cw
                    total_contrib += contrib
                    cap_count += 1
                    wr = wt_table.add_row().cells
                    wr[0].text = f"{dom['number']} {dom['title']}" if idx_c == 0 else ""
                    wr[1].text = f"{dom_eff_w:.1f}%" if idx_c == 0 else ""
                    wr[2].text = f"{cap['id']} {cap['name']}"
                    wr[3].text = f"{cw:.1f}%"
                    wr[4].text = f"{cap['current_score']:.1f} / 5.0" + ("*" if cap.get("rating_inherited") else "")
                    wr[5].text = f"{contrib:.2f}"
            tot_r = wt_table.add_row().cells
            tot_r[0].text = "TOTAL (NORMALIZED)"
            tot_r[1].text = "100.0%"
            inherited = len(_inherited_capabilities(profile))
            tot_r[2].text = f"{cap_count} Rated Capabilities" + (
                f" ({cap_count - inherited} individually assessed, {inherited} inherited)" if inherited else ""
            )
            tot_r[3].text = f"{round(total_wt, 1):.1f}%"
            tot_r[4].text = f"{w_cur_disp:.1f} / 5.0" if w_cur_disp is not None else "—"
            tot_r[5].text = f"{total_contrib:.2f}"
            _format_table(wt_table, doc)
            if _inherited_capabilities(profile):
                r_star = doc.add_paragraph().add_run("* Carries the rating of its wider cloud domain. Not assessed individually.")
                r_star.italic = True
                r_star.font.size = Pt(9)
                r_star.font.color.rgb = _HEX_MUTED_TEXT
            else:
                doc.add_paragraph()

    return True


def _savings_bridge_note(data: Optional[Dict[str, Any]]) -> str:
    """Says how to read the savings figure."""
    position = compute_savings_position(data) if isinstance(data, dict) else None
    if not position or position["range_high_usd"] <= 0:
        return ""
    note = "Note: "
    if position["quantified_usd"] > 0:
        note += "Solid bars are the recommendations' own estimates, added up before overlap is removed. "
    if position["unscoped_high_usd"] > 0:
        note += "The hatched bar is the rest of the estimated range. No recommendation supports it yet. "
    return note + "The figure is not a forecast of future spend."


def _build_top_10_priority_actions(
    exec_sum: Dict[str, Any],
    data: Optional[Dict[str, Any]],
    profile: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Returns up to 10 curated priority actions strictly from captured JSON data
    (``top_10_priority_actions`` or ``actionable_recommendations``) — never backfills
    uncaptured items from static framework defaults."""
    explicit = exec_sum.get("top_10_priority_actions")
    if isinstance(explicit, list) and explicit:
        out = []
        for idx, item in enumerate(explicit[:10], start=1):
            if isinstance(item, dict) and has_captured_value(item):
                out.append(item)
            elif has_captured_value(item):
                out.append({"rank": idx, "capability": "FinOps", "action": str(item)})
        if out:
            return out

    actions: List[Dict[str, Any]] = []
    seen_titles = set()

    if isinstance(data, dict):
        for rec in (data.get("actionable_recommendations") or []):
            if not isinstance(rec, dict) or not has_captured_value(rec):
                continue
            title = str(rec.get("title") or "").strip()
            if title and title.lower() not in seen_titles:
                seen_titles.add(title.lower())
                pri = str(rec.get("priority") or "").upper()
                actions.append({
                    "capability": rec.get("capability") or rec.get("domain") or "FinOps",
                    "action": title,
                    "effort": rec.get("effort") or "—",
                    "roi_impact": rec.get("estimated_annual_savings") or rec.get("financial_impact") or "—",
                    "timeframe": rec.get("horizon") or ("0-30 Days" if pri == "P1" else ("30-90 Days" if pri == "P2" else ("90-180 Days" if pri else "—"))),
                })

    for idx, item in enumerate(actions[:10], start=1):
        item["rank"] = idx
    return actions[:10]


def _add_finops_maturity_dashboard_section(
    doc: docx.Document,
    chart_bundle: Optional[Dict[str, Any]],
    heading: str = "2.0 FinOps Maturity Dashboard",
) -> bool:
    """Renders the 6-panel FinOps Maturity Dashboard and the domain table."""
    if not chart_bundle or not chart_bundle.get("full_dashboard"):
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        "The dashboard shows the overall rating against an illustrative reference benchmark, then the current (blue) "
        "and target (green) rating of every capability in scope, on the 0.0–5.0 scale."
        + (
            " An asterisk marks a capability that was not assessed on its own: it carries the rating of its wider cloud domain."
            if _inherited_capabilities(chart_bundle.get("profile")) else ""
        )
    )
    _add_centered_picture(
        doc,
        chart_bundle["full_dashboard"],
        width_inches=6.3,
        caption="Figure 3: FinOps Maturity Dashboard — Overall, by Domain, and by Capability.",
    )

    # Compact numerical summary table beneath the dashboard (assessed domains only)
    profile = chart_bundle.get("profile") or {}
    domains = [d for d in (profile.get("domains") or []) if d.get("assessed") and d.get("current_score") is not None]
    if domains:
        headers = [
            "FinOps Foundation Domain",
            "Weight (%)",
            "Current Rating",
            "Current Maturity",
            "Target Rating",
            "Target Maturity",
            "Gap",
            "Illustrative Benchmark",
        ]
        table = doc.add_table(rows=1, cols=len(headers))
        _set_header_row(table, headers)
        total_dom_w = sum(float(d.get("weight_pct", 0.0)) for d in domains) or 100.0
        for dom in domains:
            r = table.add_row().cells
            r[0].text = f"{dom['number']} {dom['title']}"
            eff_w = (float(dom.get("weight_pct", 25.0)) / total_dom_w) * 100.0
            r[1].text = f"{eff_w:.1f}%"
            r[2].text = f"{dom['current_score']:.1f} / 5.0"
            r[3].text = str(dom.get("current_maturity") or "—")
            r[4].text = f"{dom['target_score']:.1f} / 5.0" if dom.get("target_score") is not None else "—"
            r[5].text = str(dom.get("target_maturity") or "—")
            r[6].text = (
                f"+{round(dom['target_score'] - dom['current_score'], 1):.1f}"
                if dom.get("target_score") is not None
                else "—"
            )
            r[7].text = f"{dom['industry_benchmark']:.1f}" if dom.get("industry_benchmark") is not None else "—"
        _format_table(table, doc)
        scale_note = (
            f"Maturity scale: {MATURITY_BANDS_TEXT} (illustrative framework reference). Domain targets are weighted "
            "averages of their capability targets, so a single capability's target can be higher or lower."
        )
        note_text = f"Note: {scale_note}"
        p_wn = doc.add_paragraph()
        p_wn.paragraph_format.space_before = Pt(6)
        r_wn = p_wn.add_run(note_text)
        r_wn.italic = True
        r_wn.font.size = Pt(8.5)
        r_wn.font.color.rgb = _HEX_MUTED_TEXT

    return True


def _add_finops_capability_details_section(
    doc: docx.Document,
    profile: Dict[str, Any],
    domain_charts: Optional[Dict[str, str]] = None,
    heading: str = "3.0 FinOps Foundation Domain & Capability Recommendation Details",
) -> bool:
    """Renders the full 4-Domain / 22-Capability deep-dive report matching the official
    FinOps Foundation assessment format:
    - Domain outcome description + dashboard card for the domain
    - For each Capability: Definition, Score Strip, Current Situation, Recommendation,
      Numbered Action Items, and any captured Benefits."""
    domains = [
        d for d in (profile.get("domains") or [])
        if d.get("assessed") and any(c.get("assessed") and c.get("current_score") is not None for c in d.get("capabilities", []))
    ]
    if not domains:
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        "Each capability below has its rating, the evidence captured, a recommendation, and the actions to carry "
        "it out. Savings and percentages listed as benefits are estimates, not validated results."
    )
    inherited = _inherited_capabilities(profile)
    if inherited:
        doc.add_paragraph(
            f"Rating basis: {len(inherited)} capabilities were not scored individually and carry the "
            f"Crawl, Walk, or Run level of their wider cloud domain ({', '.join(c['id'] for c in inherited)}). "
            "Matching scores among them reflect that shared source, not separate measurements. Assess them "
            "individually before relying on their ratings."
        )

    for dom_idx, dom in enumerate(domains, start=1):
        assessed_caps = [c for c in dom.get("capabilities", []) if c.get("assessed") and c.get("current_score") is not None]
        if not assessed_caps:
            continue
        doc.add_heading(f"3.{dom_idx} Domain {dom_idx}: {dom['title']}", level=2)
        doc.add_paragraph(dom["description"])

        dom_chart_path = (domain_charts or {}).get(dom["key"])
        if dom_chart_path:
            starred = any(c.get("rating_inherited") for c in assessed_caps)
            _add_centered_picture(
                doc,
                dom_chart_path,
                width_inches=5.8,
                caption=f"Figure 3: {dom['title']} — Current ({dom['current_score']:.1f}) and Target ({dom['target_score']:.1f}) Ratings."
                + (" * Carries its wider cloud domain's rating." if starred else ""),
            )

        run_state_caps = [c for c in assessed_caps if c.get("run_state_summary")]
        detailed_caps = [c for c in dom.get("capabilities", []) if not c.get("run_state_summary")]
        for cap_idx, cap in enumerate(detailed_caps, start=1):
            doc.add_heading(f"3.{dom_idx}.{cap_idx} {cap['name']} (Capability {cap['id']})", level=3)
            doc.add_paragraph(cap["definition"]).paragraph_format.keep_with_next = True

            if not (cap.get("assessed") and cap.get("current_score") is not None):
                p_na = doc.add_paragraph()
                r_na = p_na.add_run("Scope Note: ")
                r_na.bold = True
                p_na.add_run(
                    "This capability was excluded from the current assessment scope and can be evaluated "
                    "in a subsequent FinOps maturity review cycle."
                )
                continue

            # Compact capability score strip (with Capability Weight %)
            s_headers = ["Current Rating", "Target Rating", "Maturity Gap", "Illustrative Benchmark", "Capability Weight", "Rating Basis"]
            s_tbl = doc.add_table(rows=1, cols=len(s_headers))
            _set_header_row(s_tbl, s_headers)
            sr = s_tbl.add_row().cells
            sr[0].text = f"{cap['current_score']:.1f} / 5.0 ({cap['current_maturity']})"
            sr[1].text = f"{cap['target_score']:.1f} / 5.0 ({cap['target_maturity']})"
            sr[2].text = f"+{cap['gap']:.1f} pts" if cap["gap"] >= 0 else f"{cap['gap']:.1f} pts"
            sr[3].text = f"{cap['industry_benchmark']:.1f} / 5.0"
            sr[4].text = f"{float(cap.get('weight_pct', 0.0)):.1f}%"
            sr[5].text = _rating_basis(cap)
            _format_table(s_tbl, doc)
            for strip_row in s_tbl.rows:
                for strip_cell in strip_row.cells:
                    strip_cell.paragraphs[0].paragraph_format.keep_with_next = True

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

            # Benefits the assessment captured. The framework's generic ones say nothing about this client.
            benefits = (cap.get("benefits") or []) if cap.get("benefits_captured") else []
            if benefits:
                p_bn_h = doc.add_paragraph()
                p_bn_h.paragraph_format.space_before = Pt(4)
                p_bn_h.paragraph_format.space_after = Pt(2)
                r = p_bn_h.add_run("Benefits")
                r.bold = True
                r.font.size = Pt(10.5)
                r.font.color.rgb = _HEX_DARK_SLATE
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

        if run_state_caps:
            _add_run_state_table(doc, run_state_caps, f"3.{dom_idx}.{len(detailed_caps) + 1}")

    return True


def _add_run_state_table(doc: docx.Document, caps: List[Dict[str, Any]], number: str) -> None:
    """Capabilities already at Run with no narrative of their own, one row each."""
    doc.add_heading(f"{number} Sustained Run-State Controls", level=3)
    doc.add_paragraph(
        "These capabilities are rated Run. The table shows the evidence captured for each and the next step."
    )
    if any(cap.get("provisional_reason") for cap in caps):
        doc.add_paragraph(
            "A provisional rating comes from the wider cloud domain, and the evidence for the capability itself is "
            "missing or shows a partial or manual control. Treat it as Run only after assessing the capability individually."
        )
    headers = ["Capability", "Rating", "Target", "Evidence Captured", "Next Step"]
    table = doc.add_table(rows=1, cols=len(headers))
    _set_header_row(table, headers)
    for cap in caps:
        row = table.add_row().cells
        row[0].text = f"{cap['id']} {cap['name']}"
        row[1].text = f"{cap['current_score']:.1f}" + (" provisional" if cap.get("provisional_reason") else "")
        row[2].text = f"{cap['target_score']:.1f}"
        evidence = list(cap.get("evidence") or ["None captured for this capability specifically."])
        if cap.get("override_applied"):
            evidence.append("Rating set by the assessor" + (
                f": {cap['override_rationale']}" if cap.get("override_rationale") else "."
            ))
        if cap.get("provisional_reason"):
            evidence.append(f"Provisional: {cap['provisional_reason']}.")
        _set_cell_bullets(row[3], evidence)
        row[4].text = cap["recommendation"]
    _format_table(table, doc)
    doc.add_paragraph()


def _add_finops_domains_section(
    doc: docx.Document, domains: Optional[Any], heading: str = "4.0 Technical Cloud Domain Evidence & Telemetry"
) -> bool:
    norm_domains = normalize_captured_domains({"domains": domains})
    if not norm_domains:
        return False

    domain_configs = [
        ("cost_allocation_and_metadata", "Cost Allocation & Metadata", [
            ("Tagging Status", "tagging_policy_status", "tagging_strategy_coverage"),
            ("Allocated Spend", "allocation_percentage", "allocated_spend_percentage"),
            ("Unallocated Treatment", "unallocated_spend_treatment", None),
            ("Non-Taggable Services", "non_taggable_cost_handling", None),
            ("Account Structure", "account_subscription_structure", None),
            ("FOCUS Alignment", "focus_specification_alignment", None),
            ("Billing Data Access & Granularity", "billing_data_granularity", "reseller_billing_access"),
            ("Reseller / CMSP Billing Control", "reseller_cmsp_control", None),
            ("Billing Data Latency", "billing_data_latency", None),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("budgeting_and_forecasting", "Budgeting & Forecasting", [
            ("Forecasting Cadence", "forecasting_cadence", None),
            ("Forecast Driver Inputs", "forecast_driver_inputs", None),
            ("Budget Governance Controls", "budget_governance_controls", None),
            ("Budget Alerting", "budget_alerting_mechanisms", "budget_alert_thresholds"),
            ("Variance Threshold", "historical_variance_percentage", ("variance_percentage", "variance_threshold_percentage")),
            ("Anomaly Detection", "anomaly_detection_status", "anomaly_detection_mechanism"),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("rate_optimization", "Rate Optimization & Commitments", [
            ("Commitment Coverage", "commitment_coverage_percentage", None),
            ("Commitment Utilization", "commitment_utilization_percentage", None),
            ("Licensing & BYOL Optimization", "licensing_optimization", "license_cost_optimization"),
            ("Preemptible / Spot Adoption", "spot_preemptible_adoption", None),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("workload_optimization", "Workload Optimization & Waste Elimination", [
            ("Rightsizing Cadence", "compute_rightsizing_cadence", None),
            ("Auto Scaling Adoption", "autoscaling_adoption", None),
            ("Idle & Orphaned Cleanup", "idle_and_orphaned_resource_cleanup", "idle_resource_automation"),
            ("Storage Lifecycle Policies", "storage_lifecycle_policies", "storage_lifecycle_management"),
            ("Modernization Strategy", "architecture_modernization", "modern_architecture_adoption"),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("unit_economics_and_kpis", "Unit Economics & Business Value", [
            ("Primary Unit Metrics", "primary_unit_metrics", None),
            ("Additional Unit & Cost Metrics", "additional_unit_metrics", None),
            ("Tracking Maturity", "unit_economic_tracking_maturity", "business_driver_correlation_frequency"),
            ("Metrics Governance & Decision Usage", "cost_metrics_governance_and_usage", None),
            ("Business Value Ratio", "business_value_metrics", "cogs_vs_opex_classification"),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("organizational_governance_and_culture", "Organizational Governance & Culture", [
            ("Operating Model", "finops_operating_model", None),
            ("Dedicated FinOps Function", "dedicated_finops_function_status", None),
            ("Cross-Functional Alignment", "cross_functional_alignment", None),
            ("Deployment Cost Approval", "deployment_cost_approval_model", None),
            ("Control Plane Guardrails", "service_allowlist_denylist_guardrails", ("cloud_policy_guardrails", "engineering_cost_visibility")),
            ("Enablement & Training", "enablement_and_training", ("finops_certified_practitioners_count", "focp_certified_engineers_count")),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("network_and_data_transfer", "Network & Data Transfer", [
            ("Egress Spend %", "egress_spend_percentage", None),
            ("Private Connectivity Architecture", "private_connectivity_status", "nat_gateway_spend_optimization"),
            ("Maturity Level", "maturity", "maturity_level"),
        ]),
        ("ai_and_data_platforms", "AI & Data Platforms", [
            ("Managed vs. Self-Hosted Data Services", "managed_vs_self_hosted_data_services", None),
            ("Managed vs. Hosted Cost Governance", "managed_vs_hosted_cost_governance", None),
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

    # Collect only domains that have at least one captured metric, finding, or recommendation
    populated_domains = []
    for key, title, fields in domain_configs:
        dom_data = norm_domains.get(key)
        if not isinstance(dom_data, dict):
            continue
        captured_rows = []
        for label, primary_key, fallback_key in fields:
            val = dom_data.get(primary_key)
            if not has_captured_value(val) and fallback_key:
                if isinstance(fallback_key, (tuple, list)):
                    for fk in fallback_key:
                        cand = dom_data.get(fk)
                        if has_captured_value(cand):
                            val = cand
                            break
                else:
                    val = dom_data.get(fallback_key)
            if label == "Enablement & Training" and re.fullmatch(r"\d+", str(val or "").strip()):
                count = int(str(val).strip())
                val = f"{count} FOCP-certified practitioner{'' if count == 1 else 's'}"
            if has_captured_value(val):
                captured_rows.append((label, str(val)))
        findings_val = dom_data.get("findings") if has_captured_value(dom_data.get("findings")) else None
        recs_val = dom_data.get("recommendations") if has_captured_value(dom_data.get("recommendations")) else None
        if captured_rows or findings_val or recs_val:
            populated_domains.append((title, captured_rows, findings_val, recs_val))

    if not populated_domains:
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        "Granular cloud financial management metrics and provider-specific practices captured across "
        "the assessed cloud domains."
    )

    for title, captured_rows, findings_val, recs_val in populated_domains:
        doc.add_heading(title, level=2)
        if captured_rows:
            headers = ["Dimension", "Assessment Finding / Metric"]
            table = doc.add_table(rows=1, cols=len(headers))
            _set_header_row(table, headers)
            for label, val_str in captured_rows:
                row = table.add_row().cells
                row[0].text = label
                row[1].text = val_str
            _format_table(table, doc)
            doc.add_paragraph()

        if findings_val:
            p = doc.add_paragraph()
            r = p.add_run("Detailed Findings: ")
            r.bold = True
            p.add_run(str(findings_val))

        if recs_val:
            p = doc.add_paragraph()
            r = p.add_run("Strategic Recommendation: ")
            r.bold = True
            p.add_run(str(recs_val))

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

    _format_table(table, doc)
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
        "(Knowledge, Process, Metrics, Adoption, Automation — scored 0 to 4 each, 0 to 20 total). Scores and maturity levels are shown as current → target. "
        "Percent of Target is the current score divided by the target score, so 13 of a target 18 is 72%. "
        "It is not the share of full maturity (20 points) reached, nor of the gap closed since an earlier assessment."
    )

    if chart_bundle and chart_bundle.get("lens_radar"):
        _add_centered_picture(
            doc,
            chart_bundle["lens_radar"],
            width_inches=6.3,
            caption="5-Lens Maturity Radar & Root-Cause Bottleneck Diagnostics (Current vs. Target, 0-4 Scale).",
        )

    # Current and target share a column, which leaves the comments room to be read.
    headers = ["Stakeholder Cohort", "Capability", "Score of 20", "Gap", "Percent of Target", "Maturity", "Comments"]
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

        row[2].text = f"{c_tot if c_tot is not None else 'N/A'}\u00a0→\u00a0{t_tot if t_tot is not None else 'N/A'}"

        rel_gap = item.get("relative_gap")
        if rel_gap is None and isinstance(c_tot, (int, float)) and isinstance(t_tot, (int, float)):
            # CONFIRMED AS A REAL BUG: this computed current - target
            # (inverted), while every other gap figure in this report
            # (domain cards, capability table) uses target - current, so
            # the same underlying situation showed opposite-signed gaps
            # across different tables in the same document.
            rel_gap = t_tot - c_tot
        row[3].text = str(rel_gap if rel_gap is not None else "N/A")

        # Computed whenever both totals exist, so every row matches the definition above the table.
        prog = item.get("progress_percentage")
        if isinstance(c_tot, (int, float)) and isinstance(t_tot, (int, float)) and t_tot > 0:
            prog = f"{int(round((c_tot / t_tot) * 100))}%"
        elif isinstance(prog, (int, float)):
            prog = f"{int(round(prog * 100))}%"
        row[4].text = str(prog if prog is not None else "N/A")

        # CONFIRMED AS A REAL BUG: this used to hardcode its own 0-20-scale
        # thresholds (>=16 Run, >=8 Walk) instead of score_to_maturity's
        # canonical 0-5-scale ones (already imported above) -- a lens
        # total could render a different Crawl/Walk/Run label here than
        # the rest of the report gave the same underlying score. Lens
        # totals are on a 0-20 scale (5 lenses x 0-4 each); divide by 4
        # to compare against the canonical 0-5 thresholds.
        # Do not coerce missing (None) lens totals to 0 -> "Crawl"
        if isinstance(c_tot, (int, float)):
            cur_mat = str(item.get("current_maturity") or score_to_maturity(c_tot / 4.0))
        else:
            cur_mat = str(item.get("current_maturity") or "N/A")
        if isinstance(t_tot, (int, float)):
            tgt_mat = str(item.get("target_maturity") or score_to_maturity(t_tot / 4.0))
        else:
            tgt_mat = str(item.get("target_maturity") or "N/A")
        row[5].text = f"{cur_mat}\u00a0→ {tgt_mat}"
        row[6].text = str(item.get("comments") or item.get("notes") or "")

    _format_table(table, doc)
    doc.add_paragraph()
    return True



def _add_finops_confidence_and_assumptions_section(
    doc: docx.Document,
    data: Optional[Dict[str, Any]],
    heading: str = "6.0 Assessment Confidence, Assumptions & Evidence Gaps",
) -> bool:
    """Renders the FinOps Assessment Confidence, Assumptions & Evidence Gaps section."""
    if not isinstance(data, dict):
        return False

    from process_toolkit.assessment.confidence_report import build_assessment_confidence_profile

    report = build_assessment_confidence_profile("finops", data)
    cur = report["current_confidence"]
    proj = report["projected_confidence"]
    assumptions = report.get("assumptions") or []
    gaps = report.get("confidence_gaps") or []

    # Preserve sequential numbered H2 prefix so lint_finops_docx(require_numbered_h2=True) passes cleanly.
    m = re.match(r"^(\d+)\.", str(heading).strip())
    major = m.group(1) if m else "6"

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        f"Overall assessment confidence is {cur['pct']:.0f}% ({cur['label']}) across "
        f"{cur['assessed_items_count']} of {cur['total_items_count']} FinOps capabilities "
        f"({cur['evidence_count']} evidenced record(s)). {proj['summary']}"
    )

    doc.add_heading(f"{major}.1 Confidence Level & Rationale", level=2)
    summary_tbl = doc.add_table(rows=1, cols=2)
    _set_header_row(summary_tbl, ["Confidence Metric", "Assessment Value"])
    for k, v in (
        ("Current Confidence Level", f"{cur['pct']:.0f}% ({cur['label']})"),
        ("Projected Confidence (If Gaps Closed)", f"{proj['pct']:.0f}% ({proj['label']})" + (f" (+{proj['delta_pct']:.0f} pts)" if proj["delta_pct"] > 0 else "")),
        ("Assessed Scope", f"{cur['assessed_items_count']} of {cur['total_items_count']} FinOps capabilities"),
        ("Evidenced Records", str(cur["evidence_count"])),
    ):
        r = summary_tbl.add_row().cells
        r[0].text = k
        r[1].text = v
    _format_table(summary_tbl, doc)
    doc.add_paragraph()

    for reason in cur.get("rationale") or []:
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(str(reason))

    if assumptions:
        doc.add_heading(f"{major}.2 Key Assumptions Made During This Assessment", level=2)
        doc.add_paragraph(
            "The following assumptions were relied upon while scoring capabilities and sizing indicative opportunities. "
            "Validate each assumption against actual billing and governance records before committing budget."
        )
        a_tbl = doc.add_table(rows=1, cols=3)
        _set_header_row(a_tbl, ["Category", "Assumption Made", "Impact on Assessment"])
        for a in assumptions:
            r = a_tbl.add_row().cells
            r[0].text = str(a.get("category") or "")
            r[1].text = str(a.get("assumption") or "")
            r[2].text = str(a.get("impact") or "")
        _format_table(a_tbl, doc)
        doc.add_paragraph()

    doc.add_heading(f"{major}.3 Evidence Gaps & Path to Higher Confidence", level=2)
    if gaps:
        doc.add_paragraph(proj["summary"])
        g_tbl = doc.add_table(rows=1, cols=6)
        _set_header_row(g_tbl, ["ID", "Area", "Evidence Gap", "Action to Close Gap", "Uplift", "Resulting Confidence"])
        for g in gaps:
            r = g_tbl.add_row().cells
            r[0].text = str(g["id"])
            r[1].text = str(g["area"])
            r[2].text = str(g["gap"])
            r[3].text = str(g["action_to_close"])
            r[4].text = f"+{g['confidence_gain_pct']:.0f} pts"
            r[5].text = f"{g['resulting_confidence_pct']:.0f}% ({g['resulting_confidence_label']})"
        _format_table(g_tbl, doc)
        doc.add_paragraph()
    else:
        doc.add_paragraph(
            f"All assessed FinOps capabilities are backed by verified telemetry and documentary evidence. "
            f"Periodic quarterly refresh against FOCUS billing exports will sustain this {cur['label']} confidence level."
        )

    return True


def _add_finops_findings_section(
    doc: docx.Document, findings: Optional[List[Dict[str, Any]]], heading: str = "6.0 Observations & Gap Analysis"
) -> bool:
    items = [f for f in (findings or []) if isinstance(f, dict)]
    if not items:
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph("Gaps that need action. The traceability table after the recommendations links each one to its remedy.")

    # Short facts sit under the title, which leaves the narrative columns room to be read.
    headers = ["Finding ID", "Finding", "Description", "Business Impact"]
    table = doc.add_table(rows=1, cols=len(headers))
    _set_header_row(table, headers)

    for item in sorted(items, key=lambda x: _natural_sort_key(x.get("id") or x.get("finding_id"))):
        row = table.add_row().cells
        row[0].text = str(item.get("id") or item.get("finding_id") or "")
        row[0].add_paragraph(str(item.get("severity") or ""))
        row[1].text = str(item.get("title") or "")
        if has_captured_value(item.get("domain")):
            r_dom = row[1].add_paragraph().add_run(str(item["domain"]))
            r_dom.italic = True
            r_dom.font.color.rgb = _HEX_MUTED_TEXT
        row[2].text = str(item.get("description") or "")
        row[3].text = str(item.get("business_impact") or "")

    _format_table(table, doc)
    doc.add_paragraph()
    return True



def _add_finops_recommendations_section(
    doc: docx.Document,
    recommendations: Optional[List[Dict[str, Any]]],
    heading: str = "7.0 Prioritized Recommendations",
    chart_bundle: Optional[Dict[str, Any]] = None,
    data: Optional[Dict[str, Any]] = None,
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

    from ..finops.validation import classify_recommendation_benefit_type
    # Four short columns, so the action plan has room to be read.
    headers = ["Rec ID", "Recommendation", "Impact", "Action Plan"]
    table = doc.add_table(rows=1, cols=len(headers))
    _set_header_row(table, headers)

    for item in sorted(items, key=lambda x: _natural_sort_key(x.get("id") or x.get("recommendation_id"))):
        row = table.add_row().cells
        row[0].text = str(item.get("id") or item.get("recommendation_id") or "")
        row[0].add_paragraph(str(item.get("priority") or ""))
        row[1].text = str(item.get("title") or "")
        if has_captured_value(item.get("domain")):
            row[1].add_paragraph().add_run(str(item["domain"])).italic = True
        for label, key in (("Effort", "effort"), ("Timeframe", "horizon"), ("Owner", "owner")):
            if has_captured_value(item.get(key)):
                row[1].add_paragraph(f"{label}: {item[key]}")
        btype = classify_recommendation_benefit_type(item)
        sclass = str(item.get("savings_classification") or "").strip()
        raw_imp = str(item.get("financial_impact", "") or "").strip()
        # "(Non-Cash)" reads as a second bracket next to the classification below it.
        row[2].text = re.sub(r"\s*\(non-cash\)\s*$", ", non-cash", raw_imp, flags=re.IGNORECASE)
        kind = f"{btype}, {sclass.lower()}" if sclass else btype
        p_kind = row[2].add_paragraph() if raw_imp else row[2].paragraphs[0]
        # Bracketed, so it stays separate from the amount when text is copied or exported.
        r_kind = p_kind.add_run(f"({kind})" if raw_imp else kind)
        r_kind.italic = True
        r_kind.font.color.rgb = _HEX_MUTED_TEXT
        raw_plan = item.get("action_plan")
        if isinstance(raw_plan, str) and "\n" in raw_plan:
            plan_steps = [
                re.sub(r"^\s*\d+\.\s*", "", line).strip()
                for line in raw_plan.splitlines()
                if line.strip()
            ]
            _set_cell_bullets(row[3], plan_steps)
        else:
            _set_cell_bullets(row[3], raw_plan)

    _format_table(table, doc)
    doc.add_paragraph()
    _add_finops_traceability_table(doc, data)
    return True



def _add_finops_roadmap_section(
    doc: docx.Document, roadmap: Optional[Dict[str, Any]], heading: str = "8.0 Implementation Roadmap"
) -> bool:
    captured_phases = get_captured_roadmap_phases({"roadmap": roadmap})
    if not captured_phases:
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        "Phase timings are planning assumptions. Confirm each against change approval, procurement lead times, "
        "engineering capacity, and dependencies on other teams before committing to dates."
    )

    phase_titles = [
        ("phase_1", "Phase 1: Quick Wins (0-30 Days)"),
        ("phase_2", "Phase 2: Operational Foundations (30-90 Days)"),
        ("phase_3", "Phase 3: Scale, Automation & Culture (90-180 Days)"),
    ]

    def _rec_ref(item: Any) -> Any:
        return (item.get("recommendation_id") or item.get("recommendation_ids")) if isinstance(item, dict) else None

    # Once some items name their recommendation, one that does not looks like an oversight.
    any_linked = any(_rec_ref(a) for actions in captured_phases.values() for a in actions or [])

    for key, title in phase_titles:
        actions = captured_phases.get(key)
        if actions:
            doc.add_heading(title, level=2)
            for a in actions:
                if isinstance(a, dict):
                    act_text = a.get("action") or a.get("title") or str(a)
                    owner = a.get("owner")
                    impact = a.get("impact") or a.get("deliverable")
                    meta = []
                    rec_ref = _rec_ref(a)
                    if rec_ref:
                        meta.append(", ".join(map(str, rec_ref)) if isinstance(rec_ref, list) else str(rec_ref))
                    elif has_captured_value(a.get("capability_id")):
                        meta.append(f"Capability {a['capability_id']}")
                    elif any_linked:
                        meta.append("No linked recommendation")
                    if owner:
                        meta.append(f"Owner: {owner}")
                    if impact:
                        meta.append(f"Target: {impact}")
                    suffix = f" [{', '.join(meta)}]" if meta else ""
                    doc.add_paragraph(f"• {act_text}{suffix}").paragraph_format.space_after = Pt(4)
                else:
                    doc.add_paragraph(f"• {a}{' [No linked recommendation]' if any_linked else ''}").paragraph_format.space_after = Pt(4)

    return True


def _add_finops_adoption_playbook_section(
    doc: docx.Document,
    data: Optional[Dict[str, Any]] = None,
    chart_bundle: Optional[Dict[str, Any]] = None,
    heading: str = "8.5 FinOps Adoption Playbook, OCM & Cloud-Native Tooling",
) -> bool:
    """Renders the FinOps Foundation 3-Stage Adoption Playbook & Regulated Enterprise OCM
    section (CC BY 4.0) ONLY when ``adoption_playbook`` data was captured."""
    if not isinstance(data, dict) or not has_captured_adoption_playbook(data):
        return False

    public_sector = has_public_sector_scope(data)

    def _text(item: Dict[str, str], key: str) -> str:
        """Reference wording for this client: public-sector terms (CLIN, CPIC, FedRAMP,
        Authorizing Official) only appear for a public-sector assessment."""
        return item[key] if public_sector else item.get(f"commercial_{key}", item[key])

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        f"Implementing FinOps in {'a regulated or public-sector organization' if public_sector else 'an enterprise'} "
        "requires more than technical "
        "optimization—it requires structured Organizational Change Management (OCM), InfoSec and "
        "procurement alignment, and phased adoption across federated business units. Adapted from the "
        "FinOps Foundation Playbook (CC BY 4.0), this section provides the adoption stages, stakeholder "
        "personas, launch readiness checklist, and cloud-native tooling reference."
    )

    if chart_bundle and chart_bundle.get("adoption_playbook"):
        _add_centered_picture(
            doc,
            chart_bundle["adoption_playbook"],
            width_inches=6.4,
            caption="Figure 4: FinOps 3-Stage Adoption Playbook, OCM Commitment Curve (Awareness → Advocacy), and Rollout Guardrails.",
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
        _format_table(p_tbl, doc)
        doc.add_paragraph()

    # 1. Stakeholder Personas Matrix
    if public_sector:
        doc.add_heading("Enterprise & Regulated FinOps Stakeholder Personas", level=2)
        doc.add_paragraph(
            "Regulated enterprises and public-sector agencies involve critical personas beyond standard "
            "commercial teams—including Capital Planning/EA, Contracting/Procurement, Cyber Security/InfoSec, "
            "CMSPs, and Cloud Resellers. Every persona must have clear RACI boundaries before scaling FinOps."
        )
        per_headers = ["Stakeholder Persona", "Commercial", "Regulated / Public Sector", "Primary Focus & FinOps Responsibilities"]
    else:
        doc.add_heading("FinOps Stakeholder Personas", level=2)
        doc.add_paragraph(
            "Every persona needs clear RACI boundaries before FinOps scales. Core personas take part from the "
            "start; the others join where the organization has that role."
        )
        per_headers = ["Stakeholder Persona", "Involvement", "Primary Focus & FinOps Responsibilities"]
    per_tbl = doc.add_table(rows=1, cols=len(per_headers))
    _set_header_row(per_tbl, per_headers)
    for p_item in FINOPS_ENTERPRISE_PERSONAS:
        involvement = (
            [p_item["commercial"], p_item["regulated"]]
            if public_sector
            else ["Core" if p_item["commercial"] == "Yes" else "As needed"]
        )
        r = per_tbl.add_row().cells
        for cell, value in zip(r, [_text(p_item, "persona"), *involvement, _text(p_item, "focus")]):
            cell.text = value
    _format_table(per_tbl, doc)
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
        r[2].text = _text(c_item, "criteria")
    _format_table(chk_tbl, doc)
    doc.add_paragraph()

    # 3. Cloud-Native Tooling & Security/Accreditation Matrix
    doc.add_heading("Cloud-Native FinOps Tooling & Security Compliance Reference", level=2)
    doc.add_paragraph(
        "When data classification or information-sharing controls restrict third-party SaaS FinOps "
        "platforms or external AI tooling, organizations can achieve strong Crawl-to-Walk execution using "
        "the cloud-native FinOps services below (subject to InfoSec"
        f"{' / Authorizing Official' if public_sector else ''} approval)."
    )
    tl_headers = ["Provider", "Native Service", "FinOps Capabilities", "Security & Accreditation Considerations" if public_sector else "Security Considerations"]
    tl_tbl = doc.add_table(rows=1, cols=4)
    _set_header_row(tl_tbl, tl_headers)
    for t_item in FINOPS_CLOUD_NATIVE_TOOLS:
        r = tl_tbl.add_row().cells
        r[0].text = t_item["provider"]
        r[1].text = t_item["service"]
        r[2].text = t_item["capabilities"]
        r[3].text = _text(t_item, "compliance_note")
    _format_table(tl_tbl, doc)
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

    _format_table(table, doc)
    doc.add_paragraph()
    return True


def tidy_finops_punctuation(doc: docx.Document) -> None:
    """Replaces typed-out punctuation (" -- ", "->", ">=") that reaches the report from
    captured answers or reference text with the proper character."""
    def paragraphs():
        yield from doc.paragraphs
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    yield from cell.paragraphs

    # A page break in its own paragraph after a table that exactly fills its page spills
    # over and leaves a blank page, so the heading that follows carries the break instead.
    for paragraph in list(doc.paragraphs):
        following = paragraph._p.getnext()
        if (
            following is None or following.tag != qn("w:p") or paragraph.text.strip()
            or not paragraph._p.findall(".//" + qn("w:br") + "[@" + qn("w:type") + "='page']")
        ):
            continue
        heading = Paragraph(following, paragraph._parent)
        if heading.style.name.startswith("Heading"):
            heading.paragraph_format.page_break_before = True
            heading.paragraph_format.space_before = Pt(0)
            # The empty spacer lines above the break would spill over in the same way.
            previous = paragraph._p.getprevious()
            while previous is not None and previous.tag == qn("w:p") and not len(
                [el for el in previous if el.tag != qn("w:pPr")]
            ) and previous.find(".//" + qn("w:sectPr")) is None:
                spacer, previous = previous, previous.getprevious()
                spacer.getparent().remove(spacer)
            paragraph._p.getparent().remove(paragraph._p)

    for paragraph in paragraphs():
        for run in paragraph.runs:
            text = run.text
            if not any(mark in text for mark in (" -- ", "->", ">=", "<=")):
                continue
            for typed, proper in ((" -- ", " — "), ("-->", "→"), ("->", "→"), (">=", "≥"), ("<=", "≤")):
                text = text.replace(typed, proper)
            run.text = text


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

