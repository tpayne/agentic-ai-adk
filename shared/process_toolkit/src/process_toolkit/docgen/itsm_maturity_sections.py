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
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.shared import Inches, Pt, RGBColor

from process_toolkit.docgen.itsm_maturity_charts import (
    extract_dimension_scores_0_to_20,
    generate_itsm_maturity_chart_bundle,
    has_inherited_ratings,
)
from process_toolkit.docgen.design_sections import _natural_sort_key, _set_header_row
from process_toolkit.docgen.finops_sections import (
    _HEX_ACCENT_BLUE,
    _HEX_DARK_SLATE,
    _HEX_MUTED_TEXT,
    _add_centered_picture,
    _format_table,
    _usd_per_year,
    tidy_finops_punctuation,
)
from process_toolkit.docgen.governance import _add_additional_data_section
from process_toolkit.docgen.structure import (
    _add_page_number,
    _add_table_of_contents,
    _add_version_history_table,
    _set_cell_bullets,
    add_iso_page_break,
    finalize_standard_document,
)
from process_toolkit.itsm_maturity.taxonomy import (
    ASSESSMENT_EFFORT_TIERS,
    FRAGILE_HEROICS_RULES,
    ITSM_MATURITY_FRAMEWORK_VERSION,
    ITSM_MATURITY_STANDARD_REF,
    ITSM_PRACTICES,
    LIFECYCLE_STAGE_RATIONALE,
    MATURITY_OBSERVABLE_EVIDENCE,
    NA_HANDLING_GUIDANCE,
    TRADEMARK_NOTICE_FOOTER,
    TRADEMARK_NOTICE_FULL,
    score_to_maturity_level,
)
from process_toolkit.itsm_maturity.validation import (
    apply_platform_terminology,
    build_executive_top_10_qa,
    build_itsm_traceability,
    compute_assessment_confidence,
    compute_efficiency_position,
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


def _bold_lead(doc: docx.Document, label: str, text: str) -> None:
    p = doc.add_paragraph()
    r = p.add_run(f"{label}: ")
    r.bold = True
    r.font.color.rgb = _HEX_ACCENT_BLUE
    p.add_run(text)


def _note(doc: docx.Document, text: str) -> None:
    r = doc.add_paragraph().add_run(text)
    r.italic = True
    r.font.size = Pt(8.5)
    r.font.color.rgb = _HEX_MUTED_TEXT


def _table(doc: docx.Document, headers: List[str], rows: Iterable[Iterable[Any]]) -> None:
    """One formatted table. A list value becomes bullets; anything else is text."""
    table = doc.add_table(rows=1, cols=len(headers))
    _set_header_row(table, headers)
    for values in rows:
        for cell, value in zip(table.add_row().cells, values):
            if isinstance(value, list):
                _set_cell_bullets(cell, value)
            else:
                cell.text = str(value)
    _format_table(table, doc)
    doc.add_paragraph()


def _muted_line(cell, text: str) -> None:
    r = cell.add_paragraph().add_run(text)
    r.italic = True
    r.font.color.rgb = _HEX_MUTED_TEXT


def _dict_items(data: Dict[str, Any], key: str) -> List[Dict[str, Any]]:
    return [x for x in (data.get(key) or []) if isinstance(x, dict) and has_captured_value(x)]


def _assessed_domains(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [d for d in profile["domains"] if d["assessed"] and d.get("current_score") is not None]


def _assessed_practices(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [p for d in _assessed_domains(profile) for p in d["practices"] if p["assessed"]]


def _score(value: Optional[float]) -> str:
    return f"{value:.1f} / 5.0" if value is not None else "—"


def _gap(current: Optional[float], target: Optional[float]) -> str:
    return f"{round(target - current, 1):+.1f}" if current is not None and target is not None else "—"


def _rated_count(profile: Dict[str, Any]) -> str:
    practices = _assessed_practices(profile)
    inherited = sum(1 for p in practices if p.get("rating_inherited"))
    return f"{len(practices)} Rated Practices" + (
        f" ({len(practices) - inherited} individually assessed, {inherited} inherited)" if inherited else ""
    )


# ------------------------------------------------------------------ front matter


def _add_header_footer(doc: docx.Document, org_name: str) -> None:
    for sec in doc.sections:
        sec.left_margin = sec.right_margin = Inches(1.0)
        sec.different_first_page_header_footer = True
        # Written out empty: LibreOffice repeats the running ones on the cover when these are missing.
        sec.first_page_header.is_linked_to_previous = False
        sec.first_page_footer.is_linked_to_previous = False
        hp = sec.header.paragraphs[0]
        hp.clear()
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        runs = [hp.add_run(f"{org_name}  |  ITSM Maturity Assessment Report")]
        runs[0].font.size = Pt(8.5)

        fp = sec.footer.paragraphs[0]
        fp.clear()
        fp.alignment = WD_ALIGN_PARAGRAPH.LEFT
        fp.paragraph_format.tab_stops.add_tab_stop(
            sec.page_width - sec.left_margin - sec.right_margin, WD_TAB_ALIGNMENT.RIGHT
        )
        lead = fp.add_run(f"Private and Confidential — Prepared exclusively for {org_name}.")
        lead.italic = True
        page = [lead, fp.add_run("\tPage "), *_add_page_number(fp)]
        for run in page:
            run.font.size = Pt(8.0)
        # The non-affiliation notice stays on every page.
        notice = sec.footer.add_paragraph().add_run(TRADEMARK_NOTICE_FOOTER)
        notice.font.size = Pt(6.5)
        for run in (*runs, *page, notice):
            run.font.color.rgb = RGBColor(100, 116, 139)


def _add_cover(doc: docx.Document, data: Dict[str, Any], org_name: str) -> None:
    meta = data.get("document_metadata") if isinstance(data.get("document_metadata"), dict) else {}
    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}

    def centered(text: str, size: float, color: RGBColor, bold: bool = False, before: float = 0, after: float = 8) -> None:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before, p.paragraph_format.space_after = Pt(before), Pt(after)
        r = p.add_run(text)
        r.bold, r.font.size, r.font.color.rgb = bold, Pt(size), color

    doc.add_paragraph()
    centered("VENDOR-NEUTRAL IT SERVICE MANAGEMENT MATURITY MODEL", 10.5, _HEX_ACCENT_BLUE, bold=True)
    centered(str(meta.get("title") or org_name), 26, _HEX_DARK_SLATE, bold=True, before=18)
    centered("ITSM Maturity & Service Improvement Assessment Report", 18, _HEX_MUTED_TEXT, after=24)
    centered("Prepared for", 11, _HEX_DARK_SLATE)
    centered(org_name, 16, _HEX_ACCENT_BLUE, bold=True, after=24)

    recipient = ", ".join(str(meta[k]) for k in ("recipient_name", "recipient_title") if has_captured_value(meta.get(k)))
    platforms = es.get("primary_itsm_platform") or ", ".join(map(str, meta.get("itsm_platforms") or []))
    for label, value in (
        ("For", recipient),
        ("Assessment Date", meta.get("assessment_date")),
        ("Assessor", meta.get("assessor")),
        ("Assessment Scope", meta.get("scope")),
        ("Industry Sector", meta.get("industry_sector")),
        ("ITSM Platforms", platforms),
        ("Framework Alignment", " / ".join((
            str(data.get("framework_version") or ITSM_MATURITY_FRAMEWORK_VERSION),
            str(data.get("standard_reference") or ITSM_MATURITY_STANDARD_REF),
        ))),
        ("Document Status", str(meta["status"]).replace("_", " ").capitalize() if has_captured_value(meta.get("status")) else None),
        ("Generated On", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    ):
        if has_captured_value(value):
            doc.add_paragraph(f"{label}: {value}")


# ------------------------------------------------------------------ 1.0 executive summary


def _add_efficiency_position(doc: docx.Document, position: Optional[Dict[str, Any]]) -> None:
    if not position:
        return
    rows = [("Total estimated opportunity", _usd_per_year(position["range_low_usd"], position["range_high_usd"]),
             "Modeled estimate from the executive summary. Not validated.")]
    if position["quantified_usd"] > 0:
        rows.append(("Quantified in recommendations (gross)", _usd_per_year(position["quantified_usd"], position["quantified_usd"]),
                     "Sum of the recommendations' own expected values."))
        overlapping = position["overlapping_recommendation_ids"]
        if overlapping:
            rows.append(("Net of overlap", "Not yet calculated",
                         f"Lower than gross if benefits overlap: {', '.join(overlapping)} address the same finding."))
    if position["unscoped_high_usd"] > 0:
        rows.append(("Not yet scoped", _usd_per_year(position["unscoped_low_usd"], position["unscoped_high_usd"]),
                     "Unvalidated. No recommendation supports this amount yet, so leave it out of budgets and commitments."))
    p = doc.add_paragraph()
    p.paragraph_format.keep_with_next = True
    r = p.add_run("What the efficiency estimate rests on")
    r.bold = True
    r.font.color.rgb = _HEX_ACCENT_BLUE
    _table(doc, ["Benefit", "Amount", "Basis"], rows)


def _add_executive_summary(doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any], conf_info: Dict[str, Any],
                           issues: List[str]) -> bool:
    if not has_captured_executive_summary(data):
        return False
    es = data["executive_summary"]
    profile = bundle["profile"]
    practices = _assessed_practices(profile)
    inherited = [p for p in practices if p.get("rating_inherited")]

    doc.add_heading("1.0 Executive Summary", level=1)
    if has_captured_value(es.get("executive_takeaway")):
        _bold_lead(doc, "Executive Takeaway", str(es["executive_takeaway"]).strip())

    current, target, future, benchmark = (
        profile.get(k) for k in ("overall_current", "overall_target", "overall_future", "overall_benchmark")
    )
    kpis: List[tuple] = []
    maturity = profile.get("overall_current_maturity") or es.get("overall_maturity")
    if has_captured_value(maturity):
        kpis.append(("Overall Maturity", maturity))
    if current is not None:
        band = f" (±{profile['overall_uncertainty_band']:.2f})" if profile.get("overall_uncertainty_band") else ""
        kpis.append(("Weighted Score (1-5)", f"{current:.2f}{band}" + (" provisional" if inherited else "")))
    if target is not None:
        kpis.append(("Target Score (1-5)", f"{target:.2f}"))
    if benchmark is not None:
        kpis.append(("Ref. Benchmark", f"{benchmark:.2f}"))
    if practices:
        kpis.append(("Coverage", f"{len(practices)} of {len(ITSM_PRACTICES)}"))
    if inherited:
        kpis.append(("Individually Assessed", f"{len(practices) - len(inherited)} of {len(practices)}"))
    context: List[tuple] = []
    if conf_info.get("has_data"):
        context.append(("Evidence Confidence", f"{conf_info['overall_confidence_label']} ({conf_info['overall_confidence_pct']:.0f}%)"))
    for label, value in (
        ("Annual IT Ops Spend", _resolve_display_spend(es)),
        ("Annual Tickets", _resolve_display_tickets(es)),
        ("Est. Opportunity (Unvalidated)", _resolve_display_efficiency(es)),
    ):
        if value:
            context.append((label, value))
    # Two tables: ten columns would squeeze every value onto several lines.
    if kpis:
        _table(doc, [k for k, _ in kpis], [[v for _, v in kpis]])
    if context:
        lead = "The evidence behind those ratings, and the scale of the operation they cover:" if kpis else "The operation assessed:"
        doc.add_paragraph(lead).paragraph_format.keep_with_next = True
        _table(doc, [k for k, _ in context], [[v for _, v in context]])

    parts = []
    if practices:
        parts.append(f"{len(practices)} of {len(ITSM_PRACTICES)} practices are rated.")
    if inherited:
        parts.append(
            f"Of these, {len(practices) - len(inherited)} were assessed individually and {len(inherited)} carry the rating of "
            "their wider service area, which is not an independent finding about each one."
        )
        if current is not None:
            parts.append(f"The overall {current:.2f}/5.0 is therefore provisional until every practice has been assessed individually.")
    if conf_info.get("has_data"):
        parts.append(
            f"Evidence Confidence: {conf_info['overall_confidence_label']} ({conf_info['overall_confidence_pct']:.0f}% across "
            f"{conf_info['evidence_count']} evidence items). This rates the evidence collected. It does not mean the practice "
            "ratings were independently validated."
        )
        if profile.get("confidence_weighted_current") is not None:
            parts.append(f"Weighted by that confidence, the overall score is {profile['confidence_weighted_current']:.2f}.")
    else:
        parts.append("Evidence Confidence: no evidence quality was recorded, so treat the ratings as stakeholder-reported.")
    if benchmark is not None:
        bmeta = resolve_benchmark_metadata(data)
        parts.append(f"Benchmark Basis: {bmeta['source']}, {bmeta['date']}. {bmeta.get('disclaimer') or ''}".strip())
    if future is not None and target is not None:
        parts.append(f"The target is a 12-month goal. The longer-term aspiration (24 months or more) is {future:.2f}.")
    _bold_lead(doc, "Coverage, Confidence & Benchmark Transparency", " ".join(parts))

    _add_efficiency_position(doc, compute_efficiency_position(data))
    if issues:
        p = doc.add_paragraph()
        p.add_run("Consistency Review").bold = True
        for issue in issues:
            doc.add_paragraph(issue, style="List Bullet")

    _add_centered_picture(doc, bundle.get("domains_map"), 6.3, _map_caption(profile))
    if bundle.get("executive_overview"):
        doc.add_paragraph(
            "The overview below shows where the organization sits on the five-level maturity scale, against its target "
            "and an illustrative reference benchmark."
        )
        _add_centered_picture(
            doc, bundle["executive_overview"], 6.3,
            "Overall Current vs. Target Maturity (with Illustrative Reference Benchmark) and Assessed Domain Overview."
            + (" The overall score is provisional." if inherited else ""),
        )
    if bundle.get("savings_by_recommendation"):
        _add_centered_picture(
            doc, bundle["savings_by_recommendation"], 6.3,
            "Efficiency Opportunity — Quantified in Recommendations (Gross).",
        )
        _note(doc, "Benefits are modeled estimates, largely released staff capacity. They are not a forecast of reduced spend.")

    for heading, key in (("Key Strengths Observed", "key_strengths"), ("Critical Gaps & Vulnerabilities", "critical_gaps")):
        items = [str(s).strip() for s in (es.get(key) or []) if has_captured_value(s)]
        if items:
            doc.add_heading(heading, level=2)
            for item in items:
                doc.add_paragraph(f"• {item}").paragraph_format.space_after = Pt(3)

    recs = rank_recommendations_by_profile(data)
    if recs:
        doc.add_heading("Curated Priority Actions", level=2)
        doc.add_paragraph(
            "The highest-impact actions captured in this assessment. The recommendations section gives the plan for each."
        )
        _table(doc, ["Rank", "Practice / Domain", "Priority Action", "Effort", "ROI / Impact", "Timeframe"], (
            (f"#{i}", rec.get("practice") or rec.get("domain") or "ITSM", rec.get("title") or "", rec.get("effort") or "—",
             rec.get("financial_impact") or rec.get("operational_impact") or "—", rec.get("horizon") or "—")
            for i, rec in enumerate(recs[:10], start=1)
        ))

    qa = build_executive_top_10_qa(data, profile, bridge=bundle["efficiency_bridge"], conf_info=conf_info)
    if qa:
        doc.add_heading("Executive Briefing: Top 10 Questions", level=2)
        _table(doc, ["#", "Question", "Answer"], ((q["num"], q["question"], q["answer"]) for q in qa))

    _add_weighting(doc, bundle)
    return True


def _map_caption(profile: Dict[str, Any]) -> str:
    domains, practices = len(_assessed_domains(profile)), len(_assessed_practices(profile))
    if practices < len(ITSM_PRACTICES):
        return f"Assessed ITSM Scope — {domains} Domain(s) and {practices} Practice(s)."
    return f"Vendor-Neutral ITSM Maturity Model — {domains} Domains and {practices} Practices."


def _add_weighting(doc: docx.Document, bundle: Dict[str, Any]) -> None:
    profile = bundle["profile"]
    domains = _assessed_domains(profile)
    if not domains:
        return
    weights = profile.get("weights") or {}
    doc.add_heading("Scoring Methodology & Practice Weighting Model", level=2)
    current, unweighted = profile.get("overall_current"), profile.get("unweighted_current")
    scores = (
        f"Weighted Composite Score: {current:.2f} / 5.0 (Unweighted Baseline: {unweighted:.2f} / 5.0). "
        if current is not None and unweighted is not None else ""
    )
    doc.add_paragraph(
        "Overall and domain scores are weighted averages of the practice ratings, with weights normalized to 100% across "
        f"the assessed scope. Active Profile: {str(weights.get('preset') or 'enterprise_default').replace('_', ' ').title()} "
        f"({'Custom' if weights.get('is_custom') else 'Default'}). {scores}{str(weights.get('rationale') or '').strip()}"
    )
    _add_centered_picture(doc, bundle.get("weighting_model"), 6.35, "ITSM Scoring Methodology — Domain Weights & Top Weighted Practices.")

    total = sum(p["weight_pct"] for p in _assessed_practices(profile))
    if total <= 0:
        return
    rows, contribution = [], 0.0
    for dom in domains:
        practices = [p for p in dom["practices"] if p["assessed"]]
        for i, p in enumerate(practices):
            weight = p["weight_pct"] / total * 100.0
            contribution += p["score_exact"] * weight / 100.0
            rows.append((
                f"{dom['number']}.0 {dom['title']}" if i == 0 else "",
                f"{sum(x['weight_pct'] for x in practices) / total * 100.0:.1f}%" if i == 0 else "",
                f"{p['id']} {p['name']}", f"{weight:.1f}%",
                _score(p["current_score"]) + ("*" if p.get("rating_inherited") else ""),
                f"{p['score_exact'] * weight / 100.0:.2f}",
            ))
    rows.append(("TOTAL (NORMALIZED)", "100.0%", _rated_count(profile), "100.0%",
                 f"{current:.2f} / 5.0" if current is not None else "—", f"{contribution:.2f}"))
    _table(doc, ["Domain", "Domain Weight (%)", "Practice", "Practice Weight (%)", "Current Rating", "Weighted Contribution"], rows)
    _note(doc, "Contributions use unrounded practice ratings."
          + (" * Carries the rating of its wider service area. Not assessed individually." if has_inherited_ratings(profile) else ""))


# ------------------------------------------------------------------ 2.0 dashboard


def _add_dashboard(doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any]) -> bool:
    profile = bundle["profile"]
    domains = _assessed_domains(profile)
    if not domains:
        return False
    inherited = has_inherited_ratings(profile)
    doc.add_heading("2.0 ITSM Maturity Dashboard", level=1)
    doc.add_paragraph(
        "The dashboard shows the current and target rating of every practice in scope against an illustrative reference "
        "benchmark, on the 1.0–5.0 scale."
        + (" An asterisk marks a practice that was not assessed on its own: it carries the rating of its wider service area." if inherited else "")
    )
    _add_centered_picture(
        doc, bundle.get("report_dashboard") or bundle.get("full_dashboard"), 6.3,
        "ITSM Maturity Dashboard — Overall, by Domain, and by Practice.",
    )
    total = sum(d["weight_pct"] for d in domains) or 100.0
    _table(doc, ["Service Management Domain", "Weight (%)", "Current Rating", "Current Maturity", "Target Rating",
                 "Target Maturity", "Gap", "Illustrative Benchmark"], (
        (f"{d['number']}.0 {d['title']}", f"{d['weight_pct'] / total * 100.0:.1f}%", _score(d["current_score"]), d["current_maturity"],
         _score(d["target_score"]), score_to_maturity_level(d["target_score"]) or "—", _gap(d["current_score"], d["target_score"]),
         f"{d['benchmark_score']:.1f}" if d.get("benchmark_score") is not None else "—")
        for d in domains
    ))
    _note(doc, "Note: Initial below 1.6, Developing 1.6–2.5, Defined 2.6–3.5, Managed 3.6–4.3, Optimizing 4.4 and above "
               "(illustrative framework reference). The five-dimension formula tops out at 4.8. Domain ratings are weighted averages, so a single practice can be higher or lower.")

    if bundle.get("maturity_heatmap"):
        doc.add_heading("Practice Maturity Heatmap", level=2)
        _add_centered_picture(doc, bundle["maturity_heatmap"], 6.4,
                              f"ITSM Practice Maturity Heatmap ({_rated_count(profile)}) — Red <2.3 | Amber 2.3–2.9 | Green ≥3.0.")
    matrix = _dict_items(data, "maturity_matrix")
    if matrix:
        doc.add_heading("Maturity Gap Summary", level=2)
        _table(doc, ["Domain", "Current", "Target", "What Closes the Gap"], (
            (m.get("domain") or m.get("name") or "—", m.get("current_level") or "—", m.get("target_level") or "—", m.get("gap_summary") or "—")
            for m in matrix
        ))
    if bundle.get("lifecycle_coverage"):
        doc.add_heading("Service Lifecycle Coverage", level=2)
        _add_centered_picture(doc, bundle["lifecycle_coverage"], 6.3,
                              "Service Lifecycle Coverage Map: Strategize → Design → Transition → Operate → Assure → Improve.")
        _table(doc, ["Lifecycle Stage", "Mapped Practices", "Classification Rationale"],
               ((x["stage"], x["practices"], x["rationale"]) for x in LIFECYCLE_STAGE_RATIONALE))
    if bundle.get("maturity_journey") or bundle.get("maturity_trend"):
        doc.add_heading("Maturity Journey & Trend", level=2)
        _add_centered_picture(doc, bundle.get("maturity_journey"), 6.3,
                              "Maturity Journey: Current Baseline → 12-Month Target → Longer-Term Aspiration (24 Months or More).")
        _add_centered_picture(doc, bundle.get("maturity_trend"), 6.3,
                              "Maturity Trend: Observed History, Current Baseline, and Planned Targets.")
    industry = profile.get("industry_profile") or {}
    if industry.get("regulatory_recommendations"):
        doc.add_heading(f"{industry.get('display_name', 'Sector')} Profile: Advisory Control Focus", level=2)
        if industry.get("profile_guidance"):
            doc.add_paragraph(str(industry["profile_guidance"]))
        for item in industry["regulatory_recommendations"]:
            doc.add_paragraph(f"• {item}").paragraph_format.space_after = Pt(3)
        _note(doc, "Advisory IT-control guidance only — does not constitute legal, regulatory, or compliance advice or attestation.")
    elif industry.get("profile_guidance"):
        _bold_lead(doc, f"Active Industry Profile ({industry.get('display_name', 'Enterprise Default')})", str(industry["profile_guidance"]))
    return True


# ------------------------------------------------------------------ 3.0 practice detail


def _sub_label(doc: docx.Document, text: str, color: RGBColor) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before, p.paragraph_format.space_after = Pt(4), Pt(1)
    r = p.add_run(text)
    r.bold, r.font.size, r.font.color.rgb = True, Pt(10.5), color


def _add_practice_details(doc: docx.Document, bundle: Dict[str, Any]) -> bool:
    profile = bundle["profile"]
    domains = _assessed_domains(profile)
    if not domains:
        return False
    doc.add_heading("3.0 ITSM Practices Assessment Detail", level=1)
    doc.add_paragraph("Each practice below has its rating, the situation captured, and a recommendation.")
    inherited = [p for p in _assessed_practices(profile) if p.get("rating_inherited")]
    if inherited:
        doc.add_paragraph(
            f"Rating basis: {len(inherited)} practices were not scored individually and carry the level of their wider "
            f"service area ({', '.join(p['id'] for p in inherited)}). Matching scores among them reflect that shared source, "
            "not separate measurements. Assess them individually before relying on their ratings."
        )
    for dom_no, dom in enumerate(domains, start=1):
        practices = [p for p in dom["practices"] if p["assessed"]]
        doc.add_heading(f"3.{dom_no} Domain {dom['number']}: {dom['title']}", level=2)
        chart = (bundle.get("report_domain_charts") or {}).get(dom["key"]) or bundle["domain_charts"].get(dom["key"])
        starred = any(p.get("rating_inherited") for p in practices)
        _add_centered_picture(
            doc, chart, 5.8,
            f"{dom['title']} — Current ({dom['current_score']:.1f}) and Target ({dom['target_score']:.1f}) Ratings."
            + (" * Carries its wider service area's rating." if starred else ""),
        )
        own = [p for p in practices if not p.get("rating_inherited")]
        for i, p in enumerate(own, start=1):
            doc.add_heading(f"3.{dom_no}.{i} {p['name']} (Practice {p['id']})", level=3)
            intro = doc.add_paragraph(p["description"]).paragraph_format
            intro.keep_with_next, intro.space_after = True, Pt(3)
            confidence = p.get("confidence") or "Not recorded"
            if p.get("low_confidence_flag"):
                confidence += " (verify first)"
            strip = doc.add_table(rows=1, cols=7)
            _set_header_row(strip, ["Current Rating", "Target Rating", "Maturity Gap", "Illustrative Benchmark",
                                    "Practice Weight", "Evidence Confidence", "Rating Basis"])
            for cell, value in zip(strip.add_row().cells, (
                f"{p.get('score_display') or p['current_score']} / 5.0 ({p['current_maturity']})",
                f"{_score(p['target_score'])} ({p['target_maturity']})", f"{_gap(p['current_score'], p['target_score'])} pts",
                _score(p["industry_benchmark"]), f"{p['weight_pct']:.1f}%", confidence, p.get("scoring_basis") or "—",
            )):
                cell.text = value
            _format_table(strip, doc)
            for row in strip.rows:
                for cell in row.cells:
                    cell.paragraphs[0].paragraph_format.keep_with_next = True
            for label, key, color in (("Current Situation", "current_situation", _HEX_DARK_SLATE),
                                      ("Recommendation", "recommendation", _HEX_ACCENT_BLUE)):
                if p.get(key):
                    _sub_label(doc, label, color)
                    doc.add_paragraph(p[key]).paragraph_format.space_after = Pt(3)
            if p.get("action_items"):
                _sub_label(doc, "Action Items", _HEX_DARK_SLATE)
                for n, item in enumerate(p["action_items"], start=1):
                    para = doc.add_paragraph(f"{n}. {item}")
                    para.paragraph_format.left_indent, para.paragraph_format.space_after = Inches(0.25), Pt(2)
            if p.get("benefits"):
                _sub_label(doc, "Benefits", _HEX_DARK_SLATE)
                for item in p["benefits"]:
                    para = doc.add_paragraph(f"• {item}")
                    para.paragraph_format.left_indent, para.paragraph_format.space_after = Inches(0.25), Pt(2)
        shared = [p for p in practices if p.get("rating_inherited")]
        if shared:
            doc.add_heading(f"3.{dom_no}.{len(own) + 1} Practices Rated from Their Wider Service Area", level=3)
            doc.add_paragraph("These practices have no rating of their own. The evidence is what was captured for the wider service area.")
            _table(doc, ["Practice", "Rating", "Target", "Evidence Captured for the Service Area", "Next Step"], (
                (f"{p['id']} {p['name']}", f"{p['current_score']:.1f} provisional", f"{p['target_score']:.1f}",
                 p.get("current_situation") or "None captured.", p.get("recommendation") or "Assess this practice individually.")
                for p in shared
            ))
    return True


# ------------------------------------------------------------------ 4.0 onwards: evidence


def _add_metrics(doc: docx.Document, data: Dict[str, Any]) -> bool:
    domains = {k: v for k, v in normalize_captured_domains(data).items() if any(has_captured_value(x) for x in v.values())}
    if not domains:
        return False
    doc.add_heading("4.0 Operational Service Area Evaluations", level=1)
    doc.add_paragraph("What was captured for each service area: how it works today, and the metrics recorded.")
    for key, values in domains.items():
        doc.add_heading(_format_itsm_label(key), level=2)
        fields = [k for k in values if k not in ("maturity", "maturity_level", "findings", "recommendations")]
        rows = [(_format_itsm_label(k), values[k]) for k in (*fields, "maturity", "maturity_level", "findings", "recommendations")
                if has_captured_value(values.get(k))]
        _table(doc, ["Dimension", "Assessment Finding / Metric"],
               ((label, [str(x) for x in value] if isinstance(value, list) else value) for label, value in rows))
    return True


def _add_kpi_correlation(doc: docx.Document, data: Dict[str, Any]) -> bool:
    correlations = correlate_capability_vs_performance(data)
    if not correlations:
        return False
    doc.add_heading("5.0 Capability Maturity vs. Operational Performance", level=1)
    doc.add_paragraph(
        "Operational KPIs are measured separately from capability maturity, so a good result that rests on individual effort, "
        "or a mature process that is not yet delivering, shows up here."
    )
    table = doc.add_table(rows=1, cols=4)
    _set_header_row(table, ["Practice", "Capability", "Observed KPI", "What It Suggests"])
    for c in correlations:
        row = table.add_row().cells
        row[0].text = f"{c['practice_id']} {c['practice']}"
        row[1].text = str(c["capability_maturity"]) + (f" ({c['capability_score']:.1f})" if c["capability_score"] is not None else "")
        row[2].text = f"{c['kpi_label']}: {c['kpi_observed']}"
        _muted_line(row[2], f"Reference {c['kpi_benchmark']}, {str(c['performance_tier']).lower()}")
        row[3].text = f"{c['correlation_status']} — {c['diagnostic_insight']}"
    _format_table(table, doc)
    doc.add_paragraph()
    doc.add_heading("Classification Rules", level=2)
    _table(doc, ["Classification", "Formal Rule", "Interpretation"],
           ((r["classification"], r["rule"], r["interpretation"]) for r in FRAGILE_HEROICS_RULES))
    heroics = detect_fragile_heroics(data)
    if heroics:
        doc.add_heading("Fragile Heroics Alerts (High KPI, Low Maturity)", level=2)
        for h in heroics:
            _bold_lead(doc, f"{h['practice']} ({h['kpi_label']})", h["executive_warning"])
    return True


def _add_dimensions(doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any]) -> bool:
    if not has_captured_dimension_assessments(data):
        return False
    doc.add_heading("6.0 5-Dimension Capability Assessment", level=1)
    doc.add_paragraph(
        "Each practice cohort is scored 0–4 on five dimensions: governance, process, people, automation, and metrics. "
        "Totals are out of 20. Percent of Target is the current total divided by the target total. It is not a percentage "
        "of full maturity."
    )
    _add_centered_picture(doc, bundle.get("dimension_radar"), 3.2, "5-Dimension Current vs. Target Profile (0–4 Scale).")
    summary = summarize_itsm_dimension_bottlenecks(data)
    if summary.get("bottleneck_dimension"):
        _bold_lead(doc, "Weakest Dimension",
                   f"{summary['bottleneck_dimension']}. Strongest: {summary.get('strongest_dimension') or '—'} "
                   f"(across {summary['assessed_records']} cohorts).")
    rows = []
    for rec in _dict_items(data, "dimension_assessments"):
        d = extract_dimension_scores_0_to_20(rec)
        current, target = d["current_total"], d["target_total"]
        rows.append((
            d["practice"], d["target_group"] or "—", "—" if current is None else f"{current:g}", "—" if target is None else f"{target:g}",
            f"{current / target * 100:.0f}%" if current is not None and target else "—", rec.get("notes") or rec.get("comments") or "—",
        ))
    _table(doc, ["Practice", "Cohort", "Current (0-20)", "Target (0-20)", "Percent of Target", "Assessor Notes"], rows)
    return True


def _add_confidence(doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any], conf_info: Dict[str, Any]) -> bool:
    from process_toolkit.assessment.confidence_report import build_assessment_confidence_profile

    report = build_assessment_confidence_profile("itsm_maturity", data)
    cur = report["current_confidence"]
    proj = report["projected_confidence"]
    assumptions = report.get("assumptions") or []
    gaps = report.get("confidence_gaps") or []

    doc.add_heading("7.0 Assessment Confidence, Assumptions & Evidence Gaps", level=1)
    doc.add_paragraph(
        f"Overall evidence confidence is {cur['pct']:.0f}% ({cur['label']}) across "
        f"{cur['assessed_items_count']} of {cur['total_items_count']} ITSM practices "
        f"({cur['evidence_count']} evidence item(s)). It rates how well each area is evidenced, not how mature the area is. "
        f"{proj['summary']}"
    )

    doc.add_heading("Confidence Level & Rationale", level=2)
    _table(doc, ["Confidence Metric", "Assessment Value"], (
        ("Current Confidence Level", f"{cur['pct']:.0f}% ({cur['label']})"),
        ("Projected Confidence (If Gaps Closed)", f"{proj['pct']:.0f}% ({proj['label']})" + (f" (+{proj['delta_pct']:.0f} pts)" if proj["delta_pct"] > 0 else "")),
        ("Assessed Scope", f"{cur['assessed_items_count']} of {cur['total_items_count']} ITSM practices"),
        ("Evidence Items Reviewed", str(cur["evidence_count"])),
    ))
    for reason in cur.get("rationale") or []:
        doc.add_paragraph(str(reason), style="List Bullet")

    if conf_info.get("has_data"):
        _add_centered_picture(doc, bundle.get("confidence_summary"), 6.1, "Evidence Confidence by Service Area.")
        _table(doc, ["Service Area", "Confidence", "Evidence Quality", "Primary Evidence Source"], (
            (a["area"], f"{a['confidence']} ({a['confidence_pct']:.0f}%)", a["evidence_quality"], a["evidence_source"])
            for a in conf_info.get("by_area") or []
        ))
        low = extract_low_confidence_practices(bundle["profile"], include_medium_if_none=False)
        if low:
            doc.add_heading("Practices to Verify Before Relying on Their Rating", level=2)
            doc.add_paragraph(
                "The evidence for these practices is weak, so their scores carry a wider uncertainty band. Check them against "
                "platform data before committing Phase 2 spend."
            )
            _table(doc, ["Practice", "Score (± Band)", "Confidence", "Current Evidence", "Recommended Verification"], (
                (f"{p['id']} {p['practice']}", p["score_display"], f"{p['confidence']} ({p['confidence_pct']:.0f}%)",
                 f"{p['evidence_quality']} — {p['evidence_source']}", p["verification_action"]) for p in low
            ))

    if assumptions:
        doc.add_heading("Key Assumptions Made During This Assessment", level=2)
        doc.add_paragraph(
            "The following assumptions were relied upon while deriving maturity ratings and efficiency estimates:"
        )
        _table(doc, ["Category", "Assumption Made", "Impact on Assessment"], (
            (a["category"], a["assumption"], a["impact"]) for a in assumptions
        ))

    doc.add_heading("Evidence Gaps & Path to Higher Confidence", level=2)
    if gaps:
        doc.add_paragraph(proj["summary"])
        _table(doc, ["ID", "Area", "Evidence Gap", "Action to Close Gap", "Uplift", "Resulting Confidence"], (
            (g["id"], g["area"], g["gap"], g["action_to_close"],
             f"+{g['confidence_gain_pct']:.0f} pts", f"{g['resulting_confidence_pct']:.0f}% ({g['resulting_confidence_label']})")
            for g in gaps
        ))
    else:
        doc.add_paragraph(
            f"No material evidence gaps remain across assessed service areas; periodic platform telemetry refresh will sustain {cur['label']} confidence."
        )
    return True


def _add_interviews(doc: docx.Document, data: Dict[str, Any]) -> bool:
    if not has_captured_stakeholder_interviews(data):
        return False
    doc.add_heading("8.0 Stakeholder & Cultural Adoption Interviews", level=1)
    table = doc.add_table(rows=1, cols=4)
    _set_header_row(table, ["Theme", "Assessed Level", "Confidence", "Key Observations"])
    for si in _dict_items(data, "stakeholder_interviews"):
        row = table.add_row().cells
        row[0].text = str(si.get("topic") or si.get("id") or "")
        if has_captured_value(si.get("stakeholder_role")):
            _muted_line(row[0], str(si["stakeholder_role"]))
        row[1].text = str(si.get("maturity") or "—")
        row[2].text = str(si.get("confidence") or "Not recorded")
        row[3].text = str(si.get("observations") or si.get("notes") or "—")
    _format_table(table, doc)
    doc.add_paragraph()
    return True


def _add_findings(doc: docx.Document, data: Dict[str, Any]) -> bool:
    if not has_captured_findings(data):
        return False
    doc.add_heading("9.0 Observations & Gap Analysis", level=1)
    doc.add_paragraph("Gaps that need action. The traceability table after the recommendations links each one to its remedy.")
    table = doc.add_table(rows=1, cols=4)
    _set_header_row(table, ["Finding ID", "Finding", "Description", "Business Impact"])
    for item in sorted(_dict_items(data, "observations_and_findings"), key=lambda x: _natural_sort_key(x.get("id") or x.get("finding_id"))):
        row = table.add_row().cells
        row[0].text = str(item.get("id") or item.get("finding_id") or "")
        row[0].add_paragraph(str(item.get("severity") or ""))
        row[1].text = str(item.get("title") or "")
        if has_captured_value(item.get("domain")):
            _muted_line(row[1], str(item["domain"]))
        row[2].text = str(item.get("description") or "")
        row[3].text = str(item.get("business_impact") or "")
    _format_table(table, doc)
    doc.add_paragraph()
    return True


def _add_risks(doc: docx.Document, data: Dict[str, Any]) -> bool:
    risks = extract_top_risks(data, limit=5)
    if not risks:
        return False
    doc.add_heading(f"10.0 Top {len(risks)} Operational Risks" if len(risks) > 1 else "10.0 Top Operational Risk", level=1)
    table = doc.add_table(rows=1, cols=4)
    _set_header_row(table, ["Rank", "Operational Risk", "Exposure", "Mitigation"])
    for risk in risks:
        row = table.add_row().cells
        row[0].text = f"#{risk['rank']}"
        row[0].add_paragraph(risk["severity"])
        row[1].text = risk["risk"]
        _muted_line(row[1], risk["domain"])
        row[2].text = risk["exposure"] or "—"
        row[3].text = risk.get("mitigation") or "None captured"
    _format_table(table, doc)
    doc.add_paragraph()
    return True


# ------------------------------------------------------------------ recommendations & delivery


def _add_recommendations(doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any]) -> bool:
    if not has_captured_recommendations(data):
        return False
    doc.add_heading("11.0 Prioritized Recommendations", level=1)
    doc.add_paragraph("Recommendations ordered by priority, industry profile, and how well the evidence supports them.")
    _add_centered_picture(doc, bundle.get("roi_matrix"), 6.35, "Impact vs. Implementation Effort Prioritization Matrix.")
    items = rank_recommendations_by_profile(data)
    table = doc.add_table(rows=1, cols=4)
    _set_header_row(table, ["Rec ID", "Recommendation", "Impact", "Action Plan"])
    for item in items:
        row = table.add_row().cells
        row[0].text = str(item.get("id") or item.get("recommendation_id") or "")
        row[0].add_paragraph(str(item.get("priority") or "") + (" ★" if item.get("profile_aligned") else ""))
        row[1].text = apply_platform_terminology(str(item.get("title") or ""), data)
        if has_captured_value(item.get("domain")):
            row[1].add_paragraph().add_run(str(item["domain"])).italic = True
        for label, key in (("Effort", "effort"), ("Timeframe", "horizon"), ("Owner", "owner"), ("Evidence confidence", "assessment_confidence")):
            if has_captured_value(item.get(key)):
                row[1].add_paragraph(f"{label}: {item[key]}")
        if item.get("assessment_confidence") in ("Low", "Assumed"):
            row[1].add_paragraph().add_run("Validate Before Scaling").bold = True
        impacts = [apply_platform_terminology(str(item[k]), data) for k in ("financial_impact", "operational_impact") if has_captured_value(item.get(k))]
        row[2].text = impacts[0] if impacts else "—"
        for text in impacts[1:]:
            _muted_line(row[2], text)
        plan = item.get("action_plan")
        if isinstance(plan, str) and "\n" in plan:
            plan = [re.sub(r"^\s*\d+\.\s*", "", line).strip() for line in plan.splitlines() if line.strip()]
        _set_cell_bullets(row[3], [apply_platform_terminology(x, data) if isinstance(x, str) else x for x in plan] if isinstance(plan, list) else plan)
    _format_table(table, doc)
    if any(item.get("profile_aligned") for item in items):
        _note(doc, "★ Matches a focus practice of the active industry profile.")
    doc.add_paragraph()

    doc.add_heading("Traceability", level=2)
    doc.add_paragraph("What each finding leads to, who is accountable, and how success is measured.")
    _table(doc, ["Finding", "Recommendation", "Roadmap", "Owner", "Success Measure"], (
        (t["finding_id"] or "None linked", f"{t['recommendation_id']} {t['title']}" if t["recommendation_id"] else "None yet",
         t["phase"] or "Not scheduled", t["owner"] or "To be assigned", t["success_measure"] or "To be agreed")
        for t in build_itsm_traceability(data)
    ))
    return True


_PHASE_TAG_RE = re.compile(r"^\s*\[([^\]]*)\]\s*")


def _roadmap_line(text: str, owners: Dict[str, str], any_linked: bool) -> str:
    """"[P1 | REC-02 / R3] Do X" -> "Do X [REC-02, R3, Owner: Y]", as the FinOps roadmap reads."""
    match = _PHASE_TAG_RE.match(text)
    tags = [t.strip() for t in re.split(r"[|/,]", match.group(1)) if t.strip()] if match else []
    body = text[match.end():] if match else text
    # The phase is already the heading.
    tags = [t for t in tags if not re.fullmatch(r"P\d", t)]
    ids = [rec_id for rec_id in owners if re.search(rf"\b{re.escape(rec_id)}\b", text)]
    tags = [i for i in ids if i not in tags and i not in body] + tags
    if any_linked and not tags and not ids:
        tags.append("No linked recommendation")
    names = list(dict.fromkeys(owners[i] for i in ids if owners[i]))
    if names:
        tags.append(f"Owner: {', '.join(names)}")
    return f"• {body}" + (f" [{', '.join(tags)}]" if tags else "")


def _add_roadmap(doc: docx.Document, data: Dict[str, Any]) -> bool:
    phases = get_captured_roadmap_phases(data)
    if not phases:
        return False
    doc.add_heading("12.0 Phased Implementation Roadmap", level=1)
    doc.add_paragraph(
        "Phase timings are planning assumptions. Confirm each against change approval, procurement lead times, engineering "
        "capacity, and dependencies on other teams before committing to dates."
    )
    owners = {
        str(r.get("id") or r.get("recommendation_id")): str(r["owner"]) if has_captured_value(r.get("owner")) else ""
        for r in _dict_items(data, "actionable_recommendations") if r.get("id") or r.get("recommendation_id")
    }
    any_linked = any(re.search(rf"\b{re.escape(i)}\b", t) for i in owners for items in phases.values() for t in items)
    titles = {
        "phase_1_quick_wins": "Phase 1: Quick Wins & Stabilization (0-30 Days)",
        "phase_2_foundations": "Phase 2: Standardization & Automation Foundations (30-90 Days)",
        "phase_3_scale_and_culture": "Phase 3: Scale, AIOps & Experience Culture (90-180 Days)",
    }
    for key, items in phases.items():
        doc.add_heading(titles.get(key, key), level=2)
        for text in items:
            doc.add_paragraph(_roadmap_line(text, owners, any_linked)).paragraph_format.space_after = Pt(4)
    return True


def _add_playbook(doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any]) -> bool:
    if not has_captured_adoption_playbook(data):
        return False
    doc.add_heading("13.0 ITSM Adoption Playbook & Operating Model", level=1)
    _add_centered_picture(doc, bundle.get("adoption_playbook"), 6.35, "3-Stage Service Management Adoption & Change Playbook.")
    doc.add_heading("Organizational Adoption & Governance Posture", level=2)
    _table(doc, ["Playbook Governance Dimension", "Current Posture / Assessment Input"], (
        (_format_itsm_label(k), [str(x) for x in v] if isinstance(v, list) else v)
        for k, v in data["adoption_playbook"].items() if has_captured_value(v)
    ))
    return True


# ------------------------------------------------------------------ method & reference


def _add_methodology(doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any], weighting_shown: bool) -> bool:
    profile = bundle["profile"]
    practices = _assessed_practices(profile)
    method = resolve_scoring_methodology(data)
    doc.add_heading("14.0 Assessment Methodology & Limitations", level=1)
    if practices and len(practices) < len(ITSM_PRACTICES):
        doc.add_paragraph(
            f"This targeted assessment covers {len(_assessed_domains(profile))} domain(s) and {len(practices)} practice(s). Domains "
            "and practices outside that scope are left out of this report, and the weights are normalized to 100% across what was covered."
        )
    else:
        doc.add_paragraph(
            f"The assessment covers 4 domains, {len(ITSM_PRACTICES)} vendor-neutral practices, and 5 dimensions on a 1.0–5.0 scale "
            "(Initial, Developing, Defined, Managed, Optimizing). Capability maturity is assessed separately from operational KPIs."
        )
    if not weighting_shown:
        _add_centered_picture(doc, bundle.get("domains_map"), 6.3, _map_caption(profile))
        _add_weighting(doc, bundle)

    doc.add_heading("Score Derivation & Evidence Sources", level=2)
    doc.add_paragraph(f"{method['five_dimension_formula']} {method['single_question_policy']}")
    doc.add_paragraph(
        f"Practices that do not apply: {NA_HANDLING_GUIDANCE['scoring_rule']} "
        f"(Common examples in smaller organizations: {', '.join(NA_HANDLING_GUIDANCE['applicable_examples'])}.)"
    )
    _table(doc, ["Score Source", "Weight", "Evidence & Calibration Role"],
           ((s["source"], f"{s['weight_pct']}%", s["description"]) for s in method["score_sources"]))
    doc.add_paragraph(
        "How much confidence those sources support depends on the depth of the assessment. The typical tiers are:"
    ).paragraph_format.keep_with_next = True
    _table(doc, ["Assessment Tier", "Typical Effort", "Scope & Expected Confidence"],
           ((t["tier"], t["duration"], t["scope_and_confidence"]) for t in ASSESSMENT_EFFORT_TIERS))

    _sub_label(doc, "What counts toward the score", _HEX_ACCENT_BLUE)
    _table(doc, ["Input Category", "Included Elements", "Contribution & Rule"],
           ((r["category"], r["elements"], r["governance_rule"]) for r in method["scoring_input_roles"]))

    doc.add_heading("Observable Evidence for Each Maturity Level", level=2)
    _table(doc, ["Maturity Level (Score)", "Characterization", "Observable Evidence Required"], (
        (f"{name} ({spec['score']:.1f})", spec["summary"], list(spec["observable_criteria"]))
        for name, spec in MATURITY_OBSERVABLE_EVIDENCE.items()
    ))

    bmeta = resolve_benchmark_metadata(data)
    doc.add_heading("Benchmark Basis", level=2)
    _table(doc, ["Item", "Basis"], ((label, bmeta[key]) for label, key in (
        ("Source", "source"), ("Date", "date"), ("Population", "population"), ("Derivation", "derivation_methodology"),
        ("Sample Assumptions", "sample_assumptions"), ("Calibration", "calibration_rationale"),
        ("Target Calibration", "target_calibration_rationale"), ("Limits", "disclaimer"),
    ) if has_captured_value(bmeta.get(key))))

    doc.add_heading("Methodological Scope Boundaries & Limitations", level=2)
    doc.add_paragraph(
        "Run-specific assessment assumptions and prioritized evidence-closure actions are detailed in "
        "the Assessment Confidence, Assumptions & Evidence Gaps section above. Standard methodological "
        "boundaries for this framework are summarized below:"
    )
    _table(doc, ["Category", "Methodological Scope Boundaries & Limitations"],
           ((k, list(v) if isinstance(v, (list, tuple)) else v) for k, v in resolve_assumptions_and_limitations(data).items()))
    return True


def _add_glossary(doc: docx.Document, data: Dict[str, Any]) -> bool:
    terms = _dict_items(data, "glossary_and_references")
    if not terms:
        return False
    doc.add_heading("15.0 Glossary & Industry References", level=1)
    _table(doc, ["Term / Standard", "Definition & Context"], ((g.get("term") or "", g.get("definition") or "") for g in terms))
    return True


# Everything the sections above (or the scoring behind them) use. Anything else the data holds
# goes to an appendix instead of being dropped.
_CONSUMED_KEYS = {
    "assessment_type", "schema_version", "framework_version", "standard_reference", "benchmark_metadata",
    "document_metadata", "executive_summary", "operational_kpis", "assessment_confidence", "assessment_interview_state", "guided_interview_state",
    "questionnaire_responses", "stakeholder_interviews", "top_risks", "service_management_domains", "practice_assessments",
    "practice_weights", "maturity_history", "dimension_assessments", "maturity_matrix", "observations_and_findings",
    "actionable_recommendations", "roadmap", "adoption_playbook", "glossary_and_references", "scoring_methodology",
    "assumptions_and_limitations", "appendix",
}


def build_itsm_maturity_document(
    doc: docx.Document,
    data: Dict[str, Any],
    process_name: str,
    output_path: str,
) -> str:
    """Populates a styled Word (.docx) Vendor-Neutral ITSM Maturity Assessment Report.

    Follows the FinOps assessment report's structure, layout and evidence wording. Sections with
    nothing captured are left out, and the final pass renumbers what remains."""
    validate_itsm_maturity_critical_data(data, artifact_label="ITSM maturity Word report")
    gate = enforce_itsm_maturity_consistency_gate(data, artifact_label="ITSM maturity Word report", strict=True, auto_sync=True)
    data = gate["data"]
    org_name = get_captured_organization_name(data) or process_name
    meta = data.get("document_metadata") if isinstance(data.get("document_metadata"), dict) else {}

    _add_header_footer(doc, org_name)
    _add_cover(doc, data, org_name)
    add_iso_page_break(doc)
    _add_version_history_table(
        doc,
        version=str(meta.get("version") or "1.0"),
        author=str(meta["assessor"]) if has_captured_value(meta.get("assessor")) else org_name,
        description="ITSM maturity assessment report generated from captured assessment data.",
        date_label="Generated On",
    )
    doc.add_heading("Framework & Trademark Notice", level=1)
    doc.add_paragraph(TRADEMARK_NOTICE_FULL.replace("Framework & Trademark Notice: ", ""))
    add_iso_page_break(doc)
    doc.add_heading("Table of Contents", level=1)
    _add_table_of_contents(doc)

    bundle = generate_itsm_maturity_chart_bundle(data)
    conf_info = bundle.get("confidence_info") or compute_assessment_confidence(data)
    summary_shown = has_captured_executive_summary(data)
    for section, args in (
        (_add_executive_summary, (data, bundle, conf_info, gate["issues"])),
        (_add_dashboard, (data, bundle)),
        (_add_practice_details, (bundle,)),
        (_add_metrics, (data,)),
        (_add_kpi_correlation, (data,)),
        (_add_dimensions, (data, bundle)),
        (_add_confidence, (data, bundle, conf_info)),
        (_add_interviews, (data,)),
        (_add_findings, (data,)),
        (_add_risks, (data,)),
        (_add_recommendations, (data, bundle)),
        (_add_roadmap, (data,)),
        (_add_playbook, (data, bundle)),
        (_add_methodology, (data, bundle, summary_shown)),
        (_add_glossary, (data,)),
        (_add_additional_data_section, (data, _CONSUMED_KEYS)),
    ):
        before = len(doc.element.body)
        add_iso_page_break(doc)
        if not section(doc, *args):
            # Nothing captured for this section, so take its page break back out.
            for element in list(doc.element.body)[before - 1:-1]:
                doc.element.body.remove(element)

    tidy_finops_punctuation(doc)
    finalize_standard_document(doc, keep_tables_whole=True)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    doc.save(output_path)
    return os.path.abspath(output_path)
