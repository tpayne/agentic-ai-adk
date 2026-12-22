"""Bespoke Word (.docx) document renderer for Vendor-Neutral IT Service Management
(ITSM) Maturity Assessment Reports.

Framework & Trademark Notice:
    Independent, MIT-licensed open-source utility structured around vendor-neutral
    IT Service Management (ITSM) best practices (informed by general service-management
    principles and ISO/IEC 20000-1 concepts). ITIL(R) is a registered trademark of
    PeopleCert / AXELOS Limited; ISO(R) is a registered trademark of ISO. Not affiliated
    with, endorsed by, sponsored by, or certified by PeopleCert, AXELOS Limited, or ISO.
"""

from __future__ import annotations

import math
import os
import re
import tempfile
from typing import Any, Dict, List, Optional

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

from process_toolkit.docgen.itsm_maturity_charts import (
    extract_dimension_scores_0_to_20,
    generate_itsm_maturity_chart_bundle,
)
from process_toolkit.docgen.design_sections import _natural_sort_key, _set_header_row
from process_toolkit.docgen.structure import (
    _add_page_number,
    _add_table_of_contents,
    _populate_toc_fallback,
    _set_cell_bullets,
    apply_iso_table_formatting,
)
from process_toolkit.itsm_maturity.taxonomy import (
    ASSESSMENT_EFFORT_TIERS,
    FRAGILE_HEROICS_RULES,
    HEATMAP_LEGEND_BANDS,
    ITSM_MATURITY_FRAMEWORK_VERSION,
    ITSM_MATURITY_STANDARD_REF,
    ITSM_PRACTICES,
    LIFECYCLE_STAGE_RATIONALE,
    MATURITY_OBSERVABLE_EVIDENCE,
    NA_HANDLING_GUIDANCE,
    TRADEMARK_NOTICE_FOOTER,
    TRADEMARK_NOTICE_FULL,
)
from process_toolkit.itsm_maturity.validation import (
    apply_platform_terminology,
    build_executive_top_10_qa,
    compute_assessment_confidence,
    correlate_capability_vs_performance,
    detect_fragile_heroics,
    enforce_itsm_maturity_consistency_gate,
    extract_low_confidence_practices,
    extract_top_risks,
    get_captured_organization_name,
    get_captured_roadmap_phases,
    has_captured_adoption_playbook,
    has_captured_dimension_assessments,
    has_captured_executive_summary,
    has_captured_findings,
    has_captured_recommendations,
    has_captured_stakeholder_interviews,
    has_captured_value,
    normalize_captured_domains,
    rank_recommendations_by_profile,
    resolve_assumptions_and_limitations,
    resolve_benchmark_metadata,
    resolve_scoring_methodology,
    summarize_itsm_dimension_bottlenecks,
    validate_itsm_maturity_critical_data,
)

_HEX_NAVY = RGBColor(15, 23, 42)
_HEX_BLUE = RGBColor(30, 58, 138)
_HEX_SLATE = RGBColor(71, 85, 105)

_ACRONYM_MAP = {
    "cmdb": "CMDB",
    "grc": "GRC",
    "kcs": "KCS",
    "csat": "CSAT",
    "p1": "P1",
    "mttr": "MTTR",
    "ai": "AI",
    "aiops": "AIOps",
    "orr": "ORR",
    "dex": "DEX",
    "sre": "SRE",
    "rto": "RTO",
    "rpo": "RPO",
    "kedb": "KEDB",
    "ocm": "OCM",
    "cab": "CAB",
    "cicd": "CI/CD",
    "itam": "ITAM",
    "ham": "HAM",
    "sam": "SAM",
    "sla": "SLA",
    "xla": "XLA",
    "slo": "SLO",
    "dr": "DR",
    "siam": "SIAM",
    "ola": "OLA",
    "uc": "UC",
    "soc": "SOC",
    "itsm": "ITSM",
    "jml": "JML",
    "fcr": "FCR",
    "cfr": "CFR",
    "kpi": "KPI",
    "kpis": "KPIs",
    "tco": "TCO",
    "roi": "ROI",
    "fte": "FTE",
    "msp": "MSP",
    "coe": "CoE",
    "mim": "MIM",
    "pir": "PIR",
    "mgmt": "Management",
    "ops": "Operations",
    "and": "&",
}


def _format_itsm_label(raw_key: str) -> str:
    """Formats snake_case ITSM schema keys into clean executive labels preserving acronyms."""
    parts = [p for p in str(raw_key or "").strip().split("_") if p]
    if not parts:
        return ""
    formatted = [_ACRONYM_MAP.get(p.lower(), p.capitalize()) for p in parts]
    return " ".join(formatted)


def _add_centered_picture(doc: docx.Document, img_path: Optional[str], width_inches: float = 6.3, caption: str = "") -> None:
    if not img_path or not os.path.isfile(img_path):
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(img_path, width=Inches(width_inches))
    if caption:
        cp = doc.add_paragraph()
        cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = cp.add_run(caption)
        r.italic = True
        r.font.size = Pt(8.5)
        r.font.color.rgb = _HEX_SLATE


def _resolve_display_spend(es: Dict[str, Any]) -> Optional[str]:
    raw = es.get("annual_it_ops_spend_estimate")
    if has_captured_value(raw):
        return str(raw).strip()
    typed = es.get("annual_it_ops_spend_usd")
    if isinstance(typed, (int, float)) and not isinstance(typed, bool) and math.isfinite(typed) and typed >= 0:
        return f"${typed:,.0f}"
    return None


def _resolve_display_efficiency(es: Dict[str, Any]) -> Optional[str]:
    raw = es.get("estimated_efficiency_gain_percentage")
    if has_captured_value(raw):
        return str(raw).strip()
    p_min = es.get("estimated_efficiency_pct_min")
    p_max = es.get("estimated_efficiency_pct_max")
    v_min = isinstance(p_min, (int, float)) and not isinstance(p_min, bool) and math.isfinite(p_min) and 0.0 <= p_min <= 100.0
    v_max = isinstance(p_max, (int, float)) and not isinstance(p_max, bool) and math.isfinite(p_max) and 0.0 <= p_max <= 100.0
    if v_min and v_max:
        lo, hi = min(float(p_min), float(p_max)), max(float(p_min), float(p_max))
        return f"{lo:g}%" if lo == hi else f"{lo:g}% - {hi:g}%"
    if v_min:
        return f"{float(p_min):g}%"
    if v_max:
        return f"{float(p_max):g}%"
    return None


def _resolve_display_tickets(es: Dict[str, Any]) -> Optional[str]:
    raw = es.get("annual_ticket_volume")
    if has_captured_value(raw):
        return str(raw).strip()
    typed = es.get("annual_ticket_volume_count")
    if isinstance(typed, (int, float)) and not isinstance(typed, bool) and math.isfinite(typed) and typed >= 0:
        return f"{int(round(typed)):,} tickets/yr"
    return None


def build_itsm_maturity_document(
    doc: docx.Document,
    data: Dict[str, Any],
    process_name: str,
    output_path: str,
) -> str:
    """Populates a styled Word (.docx) Vendor-Neutral ITSM Maturity Assessment Report."""
    validate_itsm_maturity_critical_data(data, artifact_label="ITSM maturity Word report")
    gate = enforce_itsm_maturity_consistency_gate(
        data,
        artifact_label="ITSM maturity Word report",
        strict=True,
        auto_sync=True,
    )
    data = gate["data"]

    org_name = get_captured_organization_name(data) or process_name
    meta = data.get("document_metadata") if isinstance(data.get("document_metadata"), dict) else {}
    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}

    # Set running header and footer across sections with Independence & Trademark Notice
    for sec in doc.sections:
        hp = sec.header.paragraphs[0]
        hp.text = f"{org_name} — Vendor-Neutral Enterprise ITSM Maturity Assessment (Independent / Non-Official)"
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        for run in hp.runs:
            run.font.size = Pt(7.5)
            run.font.color.rgb = _HEX_SLATE

        fp = sec.footer.paragraphs[0]
        fp.text = f"Confidential — {org_name} | {TRADEMARK_NOTICE_FOOTER} | Page "
        _add_page_number(fp)
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in fp.runs:
            run.font.size = Pt(7.5)
            run.font.color.rgb = _HEX_SLATE

    # Cover Page
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    r_kicker = title_p.add_run("ENTERPRISE IT SERVICE MANAGEMENT MATURITY ASSESSMENT\n")
    r_kicker.bold = True
    r_kicker.font.size = Pt(11)
    r_kicker.font.color.rgb = _HEX_BLUE
    r_title = title_p.add_run(str(meta.get("title") or f"{org_name} — ITSM Maturity Assessment Report"))
    r_title.bold = True
    r_title.font.size = Pt(22)
    r_title.font.color.rgb = _HEX_NAVY

    doc.add_paragraph(f"Framework: {data.get('framework_version') or ITSM_MATURITY_FRAMEWORK_VERSION} ({data.get('standard_reference') or ITSM_MATURITY_STANDARD_REF})")

    meta_rows = [
        ("Organization", org_name),
        ("Lead Assessor", str(meta.get("assessor") or "—")),
        ("Assessment Date", str(meta.get("assessment_date") or "—")),
        ("Scope", str(meta.get("scope") or "—")),
        ("ITSM Platform(s)", str(es.get("primary_itsm_platform") or ", ".join(meta.get("itsm_platforms") or []) or "—")),
        ("Document Version / Status", f"{meta.get('version') or '1.0'} ({meta.get('status') or 'draft'})"),
    ]
    tbl_meta = doc.add_table(rows=1, cols=2)
    _set_header_row(tbl_meta, ["Document Control Field", "Value"])
    for k, v in meta_rows:
        rc = tbl_meta.add_row().cells
        rc[0].text = k
        rc[1].text = v
    apply_iso_table_formatting(tbl_meta, doc)

    p_notice = doc.add_paragraph()
    rn_lbl = p_notice.add_run("Framework & Trademark Notice: ")
    rn_lbl.bold = True
    rn_lbl.font.size = Pt(8.5)
    rn_body = p_notice.add_run(TRADEMARK_NOTICE_FULL.replace("Framework & Trademark Notice: ", ""))
    rn_body.italic = True
    rn_body.font.size = Pt(8.5)
    rn_body.font.color.rgb = _HEX_SLATE
    doc.add_page_break()

    doc.add_heading("Table of Contents", level=1)
    _add_table_of_contents(doc)
    doc.add_page_break()

    with tempfile.TemporaryDirectory(prefix="itsm_mat_doc_charts_") as chart_dir:
        bundle = generate_itsm_maturity_chart_bundle(data, out_dir=chart_dir)
        profile = bundle["profile"]
        bridge = bundle["efficiency_bridge"]

        sec_num = 1

        # 1. Notice, Methodology, Observable Evidence & Benchmark Attribution (Items 3 & 10)
        bmeta = resolve_benchmark_metadata(data)
        conf_info = bundle.get("confidence_info") or compute_assessment_confidence(data)
        assessed_doms_all = [d for d in profile["domains"] if d["assessed"]]
        assessed_p_n = int(profile.get("assessed_practice_count") or 0)
        is_partial_scope = 0 < assessed_p_n < len(ITSM_PRACTICES)

        doc.add_heading(f"{sec_num}.0 Assessment Notice, Methodology & Trademark Disclosure", level=1)
        sec_num += 1
        doc.add_paragraph(TRADEMARK_NOTICE_FULL)
        if is_partial_scope:
            doc.add_paragraph(
                f"This targeted assessment evaluates {len(assessed_doms_all)} assessed service management domain(s) "
                f"and {assessed_p_n} assessed practice(s) on a 1.0–5.0 capability maturity continuum "
                "(Initial, Developing, Defined, Managed, Optimizing). Unassessed domains and practices are "
                "omitted from this report and weights auto-normalize to 100% across covered scope. "
                "Capability Maturity is assessed independently from Operational Performance KPIs."
            )
        else:
            doc.add_paragraph(
                f"This assessment evaluates service management capability across 4 Domains, {len(ITSM_PRACTICES)} vendor-neutral Practices, "
                "and 5 Orthogonal Dimensions (Governance & Policy, Process & Workflow, People & Culture, "
                "Technology & Automation, Metrics & Continual Improvement) on a 1.0–5.0 maturity continuum "
                "(Initial, Developing, Defined, Managed, Optimizing). Capability Maturity is assessed independently "
                "from Operational Performance KPIs (FCR, MTTR, SLA, CFR, CSAT, Deflection, CMDB Accuracy) so both "
                "can be correlated objectively."
            )
        p_bm = doc.add_paragraph()
        rbm = p_bm.add_run("Benchmark Attribution & Derivation Methodology: ")
        rbm.bold = True
        p_bm.add_run(
            f"{bmeta['source']} | Date: {bmeta['date']} | Population: {bmeta['population']}. "
            f"{bmeta.get('derivation_methodology', '')} "
            f"Sample Assumptions: {bmeta.get('sample_assumptions', '')} "
            f"Calibration Rationale: {bmeta.get('calibration_rationale', '')} "
            f"Target Calibration: {bmeta.get('target_calibration_rationale', '')} "
            f"{bmeta.get('disclaimer', '')}"
        )

        # Item 6: Formal Maturity Assessment Methodology & Score Sources (40/30/20/10)
        meth = resolve_scoring_methodology(data)
        doc.add_heading("Formal Maturity Assessment Methodology, N/A Rules & Engagement Effort", level=2)
        doc.add_paragraph(
            f"5-Dimension Practice Derivation: {meth['five_dimension_formula']} {meth['single_question_policy']} "
            f"Not Applicable (N/A) Handling: {NA_HANDLING_GUIDANCE['scoring_rule']} "
            f"(Common N/A examples for smaller organizations: {', '.join(NA_HANDLING_GUIDANCE['applicable_examples'])}.)"
        )
        t_meth = doc.add_table(rows=1, cols=3)
        _set_header_row(t_meth, ["Score Source", "Weight", "Evidence & Calibration Role"])
        for src in meth["score_sources"]:
            row = t_meth.add_row().cells
            row[0].text = str(src["source"])
            row[1].text = f"{src['weight_pct']}%"
            row[2].text = str(src["description"])
        apply_iso_table_formatting(t_meth, doc)
        doc.add_paragraph()

        t_eff = doc.add_table(rows=1, cols=3)
        _set_header_row(t_eff, ["Assessment Tier", "Typical Effort", "Scope & Expected Confidence"])
        for et in ASSESSMENT_EFFORT_TIERS:
            row = t_eff.add_row().cells
            row[0].text = et["tier"]
            row[1].text = et["duration"]
            row[2].text = et["scope_and_confidence"]
        apply_iso_table_formatting(t_eff, doc)
        doc.add_paragraph()

        # Item 2: Anti-Double-Counting Governance Boundaries
        doc.add_heading("Scoring Governance & Anti-Double-Counting Boundaries", level=2)
        t_dc = doc.add_table(rows=1, cols=3)
        _set_header_row(t_dc, ["Input Category", "Included Elements", "Maturity Score Contribution & Rule"])
        for role in meth["scoring_input_roles"]:
            row = t_dc.add_row().cells
            row[0].text = role["category"]
            row[1].text = role["elements"]
            row[2].text = role["governance_rule"]
        apply_iso_table_formatting(t_dc, doc)
        doc.add_paragraph()

        # Item 3: Assessment Assumptions & Limitations
        assumptions = resolve_assumptions_and_limitations(data)
        doc.add_heading("Assessment Assumptions & Limitations", level=2)
        t_al = doc.add_table(rows=1, cols=2)
        _set_header_row(t_al, ["Category", "Assumptions, Scope Boundaries & Limitations"])
        for cat, bullets in assumptions.items():
            row = t_al.add_row().cells
            row[0].text = cat
            _set_cell_bullets(row[1], bullets)
        apply_iso_table_formatting(t_al, doc)
        doc.add_paragraph()

        doc.add_heading("Observable Evidence Maturity Anchors", level=2)
        t_oe = doc.add_table(rows=1, cols=3)
        _set_header_row(t_oe, ["Maturity Level (Score)", "Characterization", "Observable Evidence Required"])
        for lvl_name, lvl_spec in MATURITY_OBSERVABLE_EVIDENCE.items():
            row = t_oe.add_row().cells
            row[0].text = f"{lvl_name} ({lvl_spec['score']:.1f})"
            row[1].text = lvl_spec["summary"]
            _set_cell_bullets(row[2], list(lvl_spec["observable_criteria"]))
        apply_iso_table_formatting(t_oe, doc)
        doc.add_paragraph()

        map_caption = (
            f"Assessed ITSM Scope ({len(assessed_doms_all)} Domain(s) × {assessed_p_n} Assessed Practice(s))."
            if is_partial_scope
            else f"Vendor-Neutral 4-Domain × {len(ITSM_PRACTICES)}-Practice Service Management Taxonomy."
        )
        _add_centered_picture(doc, bundle.get("domains_map"), width_inches=6.35, caption=map_caption)

        # 2. Executive Summary (strict zero-fabrication: mirrors FinOps — only emit when executive_summary was captured)
        if has_captured_executive_summary(data):
            doc.add_heading(f"{sec_num}.0 Executive Summary", level=1)
            sec_num += 1

            kpis: List[tuple] = []
            if profile.get("overall_current_maturity") or has_captured_value(es.get("overall_maturity")):
                kpis.append(("Overall Maturity", str(profile.get("overall_current_maturity") or es.get("overall_maturity"))))
            if profile.get("overall_current") is not None:
                unc_s = f" (±{profile['overall_uncertainty_band']:.2f})" if profile.get("overall_uncertainty_band") else ""
                kpis.append(("Weighted Score (1-5)", f"{profile['overall_current']:.2f}{unc_s}"))
            if profile.get("confidence_weighted_current") is not None and profile.get("overall_current") is not None:
                kpis.append(("Confidence-Weighted", f"{profile['confidence_weighted_current']:.2f}"))
            if profile.get("overall_target") is not None:
                # CONFIRMED AS A REAL BUG: `profile.get("overall_future") or 4.5`
                # fabricated a "Strategic Vision" figure whenever overall_future
                # was genuinely None (reachable even when overall_target is set).
                # Only append the "/ Future" half when it's a real computed value.
                future_val = profile.get("overall_future")
                label = "12m Target / Strategic Vision" if future_val is not None else "12m Target"
                value = f"{profile['overall_target']:.2f} / {future_val:.2f}" if future_val is not None else f"{profile['overall_target']:.2f}"
                kpis.append((label, value))
            if profile.get("overall_benchmark") is not None:
                kpis.append(("Reference Benchmark", f"{profile['overall_benchmark']:.2f}"))
            if conf_info.get("has_data"):
                kpis.append(("Assessment Confidence", f"{conf_info['overall_confidence_pct']:.0f}% ({conf_info['overall_confidence_label']})"))
            disp_spend = _resolve_display_spend(es)
            if disp_spend:
                kpis.append(("Annual IT Ops Spend", disp_spend))
            disp_eff = _resolve_display_efficiency(es)
            if disp_eff:
                kpis.append(("Efficiency Benefit Range", disp_eff))

            if kpis:
                t_kpi = doc.add_table(rows=1, cols=len(kpis))
                _set_header_row(t_kpi, [k for k, _ in kpis])
                r_kpi = t_kpi.add_row().cells
                for i_k, (_, v_k) in enumerate(kpis):
                    r_kpi[i_k].text = v_k
                apply_iso_table_formatting(t_kpi, doc)
                doc.add_paragraph()

            if has_captured_value(es.get("executive_takeaway")):
                doc.add_paragraph(str(es["executive_takeaway"]).strip())

            p_w = doc.add_paragraph()
            rw = p_w.add_run("Scoring & Practice Weighting Model: ")
            rw.bold = True
            p_w.add_run(profile.get("weights_note", ""))

            _add_centered_picture(doc, bundle.get("executive_overview"), width_inches=6.35, caption="Current vs. Target Service Management Maturity against Industry Benchmark.")
            _add_centered_picture(doc, bundle.get("efficiency_waterfall"), width_inches=6.35, caption="Annualized Operational Efficiency & Cost-Avoidance Bridge.")

            strengths = [str(s).strip() for s in (es.get("key_strengths") or []) if has_captured_value(s)]
            gaps = [str(g).strip() for g in (es.get("critical_gaps") or []) if has_captured_value(g)]
            if strengths or gaps:
                t_sg = doc.add_table(rows=1, cols=2)
                _set_header_row(t_sg, ["Observed Operational Strengths", "Priority Gaps & Bottlenecks"])
                r_sg = t_sg.add_row().cells
                _set_cell_bullets(r_sg[0], strengths)
                _set_cell_bullets(r_sg[1], gaps)
                apply_iso_table_formatting(t_sg, doc)
                doc.add_paragraph()

            # Release Hardening #15: CIO Executive Top-10 Questions & Answers Briefing
            qa_items = build_executive_top_10_qa(data, profile, bridge=bridge, conf_info=conf_info)
            if qa_items:
                doc.add_heading("Executive CIO Briefing — Top 10 Questions Answered", level=2)
                t_qa = doc.add_table(rows=1, cols=3)
                _set_header_row(t_qa, ["#", "Executive Question", "Evidence-Backed Answer"])
                for qa in qa_items:
                    row = t_qa.add_row().cells
                    row[0].text = qa["num"]
                    row[1].text = qa["question"]
                    row[2].text = qa["answer"]
                apply_iso_table_formatting(t_qa, doc)
                doc.add_paragraph()

            # Top Priority Actions Summary
            recs = rank_recommendations_by_profile(data)
            if recs:
                doc.add_heading("Priority Modernization Actions (Top ROI & Confidence)", level=2)
                t_top = doc.add_table(rows=1, cols=6)
                _set_header_row(t_top, ["Rank", "Practice / Domain", "Priority Action", "Confidence", "Effort", "Impact / Horizon"])
                for idx_a, rec in enumerate(recs[:10], start=1):
                    row = t_top.add_row().cells
                    row[0].text = str(idx_a)
                    row[1].text = str(rec.get("practice") or rec.get("domain") or "ITSM")
                    row[2].text = str(rec.get("title") or "")
                    row[3].text = str(rec.get("assessment_confidence") or "Medium")
                    row[4].text = str(rec.get("effort") or "—")
                    imp = str(rec.get("financial_impact") or rec.get("operational_impact") or "—")
                    hor = str(rec.get("horizon") or "")
                    row[5].text = f"{imp} ({hor})" if hor else imp
                apply_iso_table_formatting(t_top, doc)
                doc.add_paragraph()

        # 3. Full Practice Heatmap, Lifecycle Coverage, Journey & Weighting Model (Items 4, 7, 10, 12, 14)
        if bundle.get("full_dashboard") or bundle.get("weighting_model") or bundle.get("maturity_heatmap"):
            doc.add_heading(f"{sec_num}.0 Practice Maturity Heatmap, Lifecycle Coverage & Industry Profile", level=1)
            sec_num += 1
            ind_prof = profile.get("industry_profile") or {}
            if ind_prof.get("profile_guidance"):
                p_ip = doc.add_paragraph()
                rip = p_ip.add_run(f"Active Industry Profile ({ind_prof.get('display_name', 'Enterprise Default')}): ")
                rip.bold = True
                p_ip.add_run(str(ind_prof["profile_guidance"]))
            reg_recs = ind_prof.get("regulatory_recommendations") or ()
            if reg_recs:
                doc.add_heading(f"{ind_prof.get('display_name', 'Sector')} Profile — Advisory Control & Target Focus", level=2)
                p_adv = doc.add_paragraph()
                r_adv = p_adv.add_run("Advisory IT-control guidance only — does not constitute legal, regulatory, or compliance advice or attestation.")
                r_adv.italic = True
                r_adv.font.size = Pt(8.5)
                r_adv.font.color.rgb = _HEX_SLATE
                for rr in reg_recs:
                    doc.add_paragraph(f"• {rr}")
            hm_cap = (
                f"ITSM Practice Maturity Heatmap ({assessed_p_n} Assessed Practices) — Red <2.3 | Amber 2.3–2.9 | Green >=3.0."
                if is_partial_scope
                else f"Enterprise ITSM Practice Maturity Heatmap ({len(ITSM_PRACTICES)} Practices) — Red <2.3 | Amber 2.3–2.9 | Green >=3.0."
            )
            dash_cap = (
                f"Assessed ITSM Capability Maturity Dashboard ({len(assessed_doms_all)} Domain(s) × {assessed_p_n} Practice(s))."
                if is_partial_scope
                else f"4-Domain × {len(ITSM_PRACTICES)}-Practice Capability Maturity Dashboard."
            )
            _add_centered_picture(doc, bundle.get("maturity_heatmap"), width_inches=6.4, caption=hm_cap)
            _add_centered_picture(doc, bundle.get("lifecycle_coverage"), width_inches=6.35, caption="Service Lifecycle Coverage Map: Strategize → Design → Transition → Operate → Assure → Improve.")
            # Release Hardening #12: Explicit Lifecycle Placement Rationale Table
            doc.add_heading("Service Lifecycle Stage Placement Rationale", level=2)
            t_lc = doc.add_table(rows=1, cols=3)
            _set_header_row(t_lc, ["Lifecycle Stage", "Mapped Practices", "Classification Rationale"])
            for lc in LIFECYCLE_STAGE_RATIONALE:
                row = t_lc.add_row().cells
                row[0].text = lc["stage"]
                row[1].text = lc["practices"]
                row[2].text = lc["rationale"]
            apply_iso_table_formatting(t_lc, doc)
            doc.add_paragraph()
            _add_centered_picture(doc, bundle.get("maturity_journey"), width_inches=6.35, caption="3-Horizon Service Management Maturity Journey: Current Baseline -> 12-Month Target -> Strategic Vision (24m+ / Aspirational).")
            _add_centered_picture(doc, bundle.get("maturity_trend"), width_inches=6.35, caption="Multi-Year Capability Maturity Trend Trajectory (Observed History -> Current Baseline -> Target Horizon).")
            _add_centered_picture(doc, bundle.get("full_dashboard"), width_inches=6.4, caption=dash_cap)
            _add_centered_picture(doc, bundle.get("weighting_model"), width_inches=6.35, caption="Configurable Industry Profile & Practice Weighting Distribution.")

        # 3b. Top 5 Operational Risks (Item 13)
        top_risks = extract_top_risks(data, limit=5)
        if top_risks:
            doc.add_heading(f"{sec_num}.0 Top 5 Enterprise ITSM Operational Risks", level=1)
            sec_num += 1
            t_rk = doc.add_table(rows=1, cols=5)
            _set_header_row(t_rk, ["Rank", "Operational Risk", "Domain", "Severity", "Exposure & Mitigation"])
            for rk in top_risks:
                row = t_rk.add_row().cells
                row[0].text = str(rk["rank"])
                row[1].text = rk["risk"]
                row[2].text = rk["domain"]
                row[3].text = rk["severity"]
                exp_txt = rk["exposure"]
                if rk.get("mitigation"):
                    exp_txt = f"{exp_txt}\nMitigation: {rk['mitigation']}" if exp_txt else rk["mitigation"]
                row[4].text = exp_txt or "—"
            apply_iso_table_formatting(t_rk, doc)
            doc.add_paragraph()

        # 4. Per-Domain Practice Deep-Dives
        assessed_doms = [d for d in profile["domains"] if d["assessed"]]
        if assessed_doms:
            doc.add_heading(f"{sec_num}.0 Domain & Practice Assessment Details", level=1)
            sec_num += 1
            for dom in assessed_doms:
                doc.add_heading(f"Domain {dom['number']}: {dom['title']} ({dom['current_score']:.2f}/5.0 — {dom['current_maturity']})", level=2)
                _add_centered_picture(doc, bundle["domain_charts"].get(dom["key"]), width_inches=6.2)
                t_p = doc.add_table(rows=1, cols=7)
                _set_header_row(t_p, ["ID", "Practice (Lifecycle)", "Weight", "Current", "Target", "Confidence / Basis", "Assessment & Recommendation"])
                for p in dom["practices"]:
                    if not p["assessed"]:
                        continue
                    row = t_p.add_row().cells
                    row[0].text = p["id"]
                    row[1].text = f"{p['name']} [{p.get('lifecycle_stage', 'Operate')}]"
                    row[2].text = f"{p['weight_pct']:.1f}%"
                    row[3].text = f"{p.get('score_display') or p['current_score']} ({p['current_maturity']})"
                    row[4].text = f"{p['target_score']:.1f} ({p['target_maturity']})"
                    conf_parts = []
                    if p.get("confidence"):
                        conf_parts.append(f"{p['confidence']} — Low-confidence assessment" if p.get("low_confidence_flag") else str(p["confidence"]))
                    if p.get("scoring_basis"):
                        conf_parts.append(str(p["scoring_basis"]))
                    row[5].text = "\n".join(conf_parts) or "—"
                    notes_parts = []
                    if p.get("current_situation"):
                        notes_parts.append(f"Current: {p['current_situation']}")
                    if p.get("recommendation"):
                        notes_parts.append(f"Action: {p['recommendation']}")
                    row[6].text = "\n".join(notes_parts) or p["description"]
                apply_iso_table_formatting(t_p, doc)
                doc.add_paragraph()

        # 5. Captured Operational Domain Metrics
        norm_doms = normalize_captured_domains(data)
        if norm_doms:
            doc.add_heading(f"{sec_num}.0 Operational Service Management Metrics Baseline", level=1)
            sec_num += 1
            t_m = doc.add_table(rows=1, cols=3)
            _set_header_row(t_m, ["Operational Domain", "Captured Maturity", "Key Observed Telemetry & Practice Indicators"])
            for dk, dval in norm_doms.items():
                row = t_m.add_row().cells
                row[0].text = _format_itsm_label(dk)
                row[1].text = str(dval.get("maturity") or "—")
                metrics_lines = [
                    f"{_format_itsm_label(k)}: {v}"
                    for k, v in dval.items()
                    if k not in ("maturity", "findings", "recommendations") and has_captured_value(v)
                ]
                _set_cell_bullets(row[2], metrics_lines)
            apply_iso_table_formatting(t_m, doc)
            doc.add_paragraph()

        # 5b. Separated Capability Maturity vs. Operational Performance KPI Correlation (Item 1)
        corrs = correlate_capability_vs_performance(data)
        if corrs:
            doc.add_heading(f"{sec_num}.0 Capability Maturity vs. Operational Performance KPI Correlation", level=1)
            sec_num += 1
            doc.add_paragraph(
                "Operational Performance KPIs (FCR, MTTR, SLA, CFR, CSAT, Deflection, CMDB Accuracy) are measured "
                "independently from Capability Maturity so divergences—such as Execution/Tooling Lag or Fragile Heroics—are surfaced explicitly."
            )
            t_corr = doc.add_table(rows=1, cols=6)
            _set_header_row(t_corr, ["Practice", "Capability Maturity", "Operational KPI", "Observed vs. Benchmark", "Performance Tier", "Correlation Insight"])
            for cr in corrs:
                row = t_corr.add_row().cells
                row[0].text = f"{cr['practice_id']} {cr['practice']}"
                row[1].text = f"{cr['capability_maturity']} ({cr['capability_score']:.1f})" if cr["capability_score"] is not None else cr["capability_maturity"]
                row[2].text = cr["kpi_label"]
                row[3].text = f"{cr['kpi_observed']} (Ref: {cr['kpi_benchmark']})"
                row[4].text = cr["performance_tier"]
                row[5].text = f"{cr['correlation_status']} — {cr['diagnostic_insight']}"
            apply_iso_table_formatting(t_corr, doc)
            doc.add_paragraph()

            # Item 9: Dedicated Fragile Heroics Alert Callout & Formal Rules
            doc.add_heading("Formal Capability-vs-KPI Classification Rules", level=2)
            t_fr = doc.add_table(rows=1, cols=3)
            _set_header_row(t_fr, ["Classification", "Formal Rule", "Executive Interpretation"])
            for fr in FRAGILE_HEROICS_RULES:
                row = t_fr.add_row().cells
                row[0].text = fr["classification"]
                row[1].text = fr["rule"]
                row[2].text = fr["interpretation"]
            apply_iso_table_formatting(t_fr, doc)
            doc.add_paragraph()

            heroics = detect_fragile_heroics(data)
            if heroics:
                doc.add_heading("Fragile Heroics Detection Alert (High KPI / Low Maturity)", level=2)
                for h_item in heroics:
                    ph = doc.add_paragraph()
                    rh = ph.add_run(f"⚠ {h_item['practice']} ({h_item['kpi_label']}): ")
                    rh.bold = True
                    ph.add_run(h_item["executive_warning"])

        # 5c. Assessment Confidence & Evidence Quality Summary (Items 2 & 15)
        if conf_info.get("has_data"):
            doc.add_heading(f"{sec_num}.0 Assessment Confidence & Evidence Quality Summary", level=1)
            sec_num += 1
            doc.add_paragraph(
                f"Overall Assessment Confidence: {conf_info['overall_confidence_pct']:.0f}% "
                f"({conf_info['overall_confidence_label']}) across {conf_info['evidence_count']} evaluated evidence item(s)."
            )
            _add_centered_picture(doc, bundle.get("confidence_summary"), width_inches=6.1, caption="Assessment Confidence by Service Management Area (Evidence-Weighted).")
            t_cf = doc.add_table(rows=1, cols=4)
            _set_header_row(t_cf, ["Service Management Area", "Confidence", "Evidence Quality", "Primary Evidence Source"])
            for ca in conf_info.get("by_area") or []:
                row = t_cf.add_row().cells
                row[0].text = ca["area"]
                row[1].text = f"{ca['confidence']} ({ca['confidence_pct']:.0f}%)"
                row[2].text = ca["evidence_quality"]
                row[3].text = ca["evidence_source"]
            apply_iso_table_formatting(t_cf, doc)
            doc.add_paragraph()

            # Release Hardening #3 & #6: Direct Low-Confidence Practice Spotlight
            low_pracs = extract_low_confidence_practices(profile, include_medium_if_none=False)
            if low_pracs:
                doc.add_heading("Low-Confidence Practices Requiring Verification (Score Uncertainty Bands)", level=2)
                doc.add_paragraph(
                    "The practices below carry Low or Assumed evidence confidence and wider score uncertainty bands (±0.4 to ±0.6). "
                    "Validate these ratings with platform telemetry exports before committing Phase 2 capital."
                )
                t_lc_p = doc.add_table(rows=1, cols=5)
                _set_header_row(t_lc_p, ["Practice", "Score (± Band)", "Confidence", "Current Evidence", "Recommended Verification"])
                for lp in low_pracs:
                    row = t_lc_p.add_row().cells
                    row[0].text = f"{lp['id']} {lp['practice']}"
                    row[1].text = lp["score_display"]
                    row[2].text = f"{lp['confidence']} ({lp['confidence_pct']:.0f}%)"
                    row[3].text = f"{lp['evidence_quality']} — {lp['evidence_source']}"
                    row[4].text = lp["verification_action"]
                apply_iso_table_formatting(t_lc_p, doc)
                doc.add_paragraph()

        # 5d. Stakeholder & Cultural Adoption Interviews (Item 11)
        if has_captured_stakeholder_interviews(data):
            doc.add_heading(f"{sec_num}.0 Stakeholder & Cultural Adoption Interviews", level=1)
            sec_num += 1
            si_items = [s for s in (data.get("stakeholder_interviews") or []) if isinstance(s, dict) and has_captured_value(s)]
            t_si = doc.add_table(rows=1, cols=5)
            _set_header_row(t_si, ["Theme", "Stakeholder Role", "Assessed Level", "Confidence", "Key Cultural Observations"])
            for si in si_items:
                row = t_si.add_row().cells
                row[0].text = str(si.get("topic") or si.get("id") or "")
                row[1].text = str(si.get("stakeholder_role") or "—")
                row[2].text = str(si.get("maturity") or "—")
                row[3].text = str(si.get("confidence") or "Medium")
                row[4].text = str(si.get("observations") or si.get("notes") or "—")
            apply_iso_table_formatting(t_si, doc)
            doc.add_paragraph()

        # 6. 5-Dimension Orthogonal Assessment
        if has_captured_dimension_assessments(data):
            doc.add_heading(f"{sec_num}.0 5-Dimension Orthogonal Diagnostic Assessment", level=1)
            sec_num += 1
            _add_centered_picture(doc, bundle.get("dimension_radar"), width_inches=5.6, caption="5-Dimension Current vs. Target Maturity Profile (0-4 Scale).")
            bn = summarize_itsm_dimension_bottlenecks(data)
            if bn.get("bottleneck_dimension"):
                doc.add_paragraph(
                    f"Primary Systemic Bottleneck: {bn['bottleneck_dimension']} | "
                    f"Strongest Dimension: {bn.get('strongest_dimension') or '—'} "
                    f"(across {bn['assessed_records']} assessed practice cohort(s))."
                )
            t_d = doc.add_table(rows=1, cols=6)
            _set_header_row(t_d, ["Practice", "Target Cohort", "Current (0-20)", "Target (0-20)", "Gap", "Notes"])
            for rec in (data.get("dimension_assessments") or []):
                if not isinstance(rec, dict) or not has_captured_value(rec):
                    continue
                p_dim = extract_dimension_scores_0_to_20(rec)
                row = t_d.add_row().cells
                row[0].text = p_dim["practice"]
                row[1].text = p_dim["target_group"] or "—"
                row[2].text = str(p_dim["current_total"] if p_dim["current_total"] is not None else "—")
                row[3].text = str(p_dim["target_total"] if p_dim["target_total"] is not None else "—")
                row[4].text = str(p_dim["gap"] if p_dim["gap"] is not None else "—")
                row[5].text = str(rec.get("notes") or rec.get("comments") or "—")
            apply_iso_table_formatting(t_d, doc)
            doc.add_paragraph()

        # 7. Observations & Gap Analysis
        if has_captured_findings(data):
            doc.add_heading(f"{sec_num}.0 Observations & Operational Gap Analysis", level=1)
            sec_num += 1
            f_items = [f for f in (data.get("observations_and_findings") or []) if isinstance(f, dict) and has_captured_value(f)]
            t_f = doc.add_table(rows=1, cols=6)
            _set_header_row(t_f, ["Finding ID", "Domain", "Severity", "Finding Title", "Description", "Business Impact"])
            for item in sorted(f_items, key=lambda x: _natural_sort_key(x.get("id") or x.get("finding_id"))):
                row = t_f.add_row().cells
                row[0].text = str(item.get("id") or item.get("finding_id") or "")
                row[1].text = str(item.get("domain") or "")
                row[2].text = str(item.get("severity") or "")
                row[3].text = str(item.get("title") or "")
                row[4].text = str(item.get("description") or "")
                row[5].text = str(item.get("business_impact") or "")
            apply_iso_table_formatting(t_f, doc)
            doc.add_paragraph()

        # 8. Prioritized Actionable Recommendations (Item 4 Profile-Ranked + Item 5 Vendor-Neutral)
        if has_captured_recommendations(data):
            doc.add_heading(f"{sec_num}.0 Prioritized Modernization Recommendations", level=1)
            sec_num += 1
            _add_centered_picture(doc, bundle.get("roi_matrix"), width_inches=6.2, caption="ITSM Modernization Prioritization Matrix (Impact vs. Implementation Effort).")
            r_items = rank_recommendations_by_profile(data)
            t_r = doc.add_table(rows=1, cols=8)
            _set_header_row(t_r, ["Rec ID & Trace", "Priority", "Confidence", "Domain", "Title", "Effort", "Impact", "Action Plan"])
            for item in r_items:
                row = t_r.add_row().cells
                rid_txt = str(item.get("id") or item.get("recommendation_id") or "")
                trace_bits = [x for x in (item.get("risk_id"), item.get("finding_id"), item.get("roadmap_phase")) if x]
                row[0].text = f"{rid_txt}\n({' → '.join(trace_bits)})" if trace_bits else rid_txt
                pri_txt = str(item.get("priority") or "")
                if item.get("profile_aligned"):
                    pri_txt = f"{pri_txt} ★"
                row[1].text = pri_txt
                row[2].text = str(item.get("confidence_qualifier") or item.get("assessment_confidence") or "Medium")
                row[3].text = str(item.get("domain") or "")
                row[4].text = apply_platform_terminology(str(item.get("title") or ""), data)
                row[5].text = str(item.get("effort") or "")
                row[6].text = apply_platform_terminology(str(item.get("financial_impact") or item.get("operational_impact") or ""), data)
                raw_plan = item.get("action_plan")
                if isinstance(raw_plan, str) and "\n" in raw_plan:
                    steps = [apply_platform_terminology(re.sub(r"^\s*\d+\.\s*", "", ln).strip(), data) for ln in raw_plan.splitlines() if ln.strip()]
                    _set_cell_bullets(row[7], steps)
                else:
                    _set_cell_bullets(row[7], raw_plan)
            apply_iso_table_formatting(t_r, doc)
            doc.add_paragraph()

        # 9. Phased Implementation Roadmap
        phases = get_captured_roadmap_phases(data)
        if phases:
            doc.add_heading(f"{sec_num}.0 Phased 180-Day Implementation Roadmap", level=1)
            sec_num += 1
            phase_labels = {
                "phase_1_quick_wins": "Phase 1: Quick Wins & Stabilization (0-30 Days)",
                "phase_2_foundations": "Phase 2: Standardization & Automation Foundations (30-90 Days)",
                "phase_3_scale_and_culture": "Phase 3: Scale, AIOps & Experience Culture (90-180 Days)",
            }
            t_rm = doc.add_table(rows=1, cols=2)
            _set_header_row(t_rm, ["Implementation Horizon", "Key Deliverables & Milestones"])
            for pk, items_list in phases.items():
                row = t_rm.add_row().cells
                row[0].text = phase_labels.get(pk, pk)
                _set_cell_bullets(row[1], items_list)
            apply_iso_table_formatting(t_rm, doc)
            doc.add_paragraph()

        # 10. Operating Model & Adoption Playbook
        if has_captured_adoption_playbook(data):
            doc.add_heading(f"{sec_num}.0 Operating Model & Organizational Change Playbook", level=1)
            sec_num += 1
            _add_centered_picture(doc, bundle.get("adoption_playbook"), width_inches=6.2, caption="3-Stage Service Management Adoption & OCM Playbook.")
            pb = data.get("adoption_playbook") or {}
            t_pb = doc.add_table(rows=1, cols=2)
            _set_header_row(t_pb, ["Playbook Element", "Target Design & Guidance"])
            for k, v in pb.items():
                if not has_captured_value(v):
                    continue
                row = t_pb.add_row().cells
                row[0].text = _format_itsm_label(k)
                if isinstance(v, list):
                    _set_cell_bullets(row[1], v)
                else:
                    row[1].text = str(v)
            apply_iso_table_formatting(t_pb, doc)
            doc.add_paragraph()

        # 11. Glossary & References
        gloss = [g for g in (data.get("glossary_and_references") or []) if isinstance(g, dict) and has_captured_value(g)]
        if gloss:
            doc.add_heading(f"{sec_num}.0 Glossary & Industry References", level=1)
            t_g = doc.add_table(rows=1, cols=2)
            _set_header_row(t_g, ["Term / Standard", "Definition & Context"])
            for g in gloss:
                row = t_g.add_row().cells
                row[0].text = str(g.get("term") or "")
                row[1].text = str(g.get("definition") or "")
            apply_iso_table_formatting(t_g, doc)

    _populate_toc_fallback(doc)

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    doc.save(output_path)
    return os.path.abspath(output_path)
