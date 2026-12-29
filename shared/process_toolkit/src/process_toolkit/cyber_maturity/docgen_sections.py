"""Executive Word (.docx) document renderer for Cybersecurity Maturity Assessment Reports
(C2M2 v2.1 & NIST CSF 2.0), aligned with the FinOps and ITSM Maturity report standard.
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

from process_toolkit import paths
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
from process_toolkit.docgen.itsm_maturity_sections import _dict_items, _muted_line, _roadmap_line, _sub_label
from process_toolkit.docgen.structure import (
    _add_page_number,
    _add_table_of_contents,
    _add_version_history_table,
    _set_cell_bullets,
    add_iso_page_break,
    finalize_standard_document,
)

from .charts import generate_chart_bundle, has_inherited_ratings
from .dashboards import assessed_domains, longer_term_score, rated_items
from .spec import ASSESSMENT_EFFORT_TIERS, CONFIDENCE_UNCERTAINTY_BANDS, CYBER_DIMENSIONS, CyberFrameworkSpec
from .validation import (
    build_executive_top_10_qa,
    build_traceability,
    compute_assessment_confidence,
    compute_benefit_position,
    correlate_capability_vs_performance,
    detect_fragile_heroics,
    enforce_consistency_gate,
    extract_dimension_scores_0_to_20,
    extract_low_confidence_items,
    extract_maturity_history,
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
    summarize_dimension_bottlenecks,
    validate_critical_data,
)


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
    """One formatted table followed by a spacer paragraph (never back-to-back tables)."""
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


def _resolve_display_money(es: Dict[str, Any], str_key: str, num_key: str) -> Optional[str]:
    raw = es.get(str_key)
    if has_captured_value(raw):
        return str(raw).strip()
    typed = es.get(num_key)
    if isinstance(typed, (int, float)) and not isinstance(typed, bool) and math.isfinite(typed) and typed >= 0:
        return f"${typed:,.0f}"
    return None


def _add_header_footer(spec: CyberFrameworkSpec, doc: docx.Document, org_name: str) -> None:
    for sec in doc.sections:
        sec.left_margin = sec.right_margin = Inches(1.0)
        sec.different_first_page_header_footer = True
        sec.first_page_header.is_linked_to_previous = False
        sec.first_page_footer.is_linked_to_previous = False

        hp = sec.header.paragraphs[0]
        hp.clear()
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        hrun = hp.add_run(f"{org_name}  |  {spec.display_name} Report")
        hrun.font.size = Pt(8.5)
        hrun.font.color.rgb = RGBColor(100, 116, 139)

        fp = sec.footer.paragraphs[0]
        fp.clear()
        fp.alignment = WD_ALIGN_PARAGRAPH.LEFT
        fp.paragraph_format.tab_stops.add_tab_stop(
            sec.page_width - sec.left_margin - sec.right_margin, WD_TAB_ALIGNMENT.RIGHT
        )
        lead = fp.add_run(f"Private and Confidential — Prepared exclusively for {org_name}.")
        lead.italic = True
        runs = [lead, fp.add_run("\tPage "), *_add_page_number(fp)]
        for r in runs:
            r.font.size = Pt(8.0)
            r.font.color.rgb = RGBColor(100, 116, 139)

        notice = sec.footer.add_paragraph().add_run(spec.trademark_notice_footer)
        notice.font.size = Pt(6.5)
        notice.font.color.rgb = RGBColor(100, 116, 139)


def _add_cover(spec: CyberFrameworkSpec, doc: docx.Document, data: Dict[str, Any], org_name: str) -> None:
    meta = data.get("document_metadata") if isinstance(data.get("document_metadata"), dict) else {}
    es = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}

    def centered(text: str, size: float, color: RGBColor, bold: bool = False, before: float = 0, after: float = 8) -> None:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before, p.paragraph_format.space_after = Pt(before), Pt(after)
        r = p.add_run(text)
        r.bold, r.font.size, r.font.color.rgb = bold, Pt(size), color

    doc.add_paragraph()
    centered(spec.display_name.upper(), 10.5, _HEX_ACCENT_BLUE, bold=True)
    centered(str(meta.get("title") or org_name), 26, _HEX_DARK_SLATE, bold=True, before=18)
    centered(spec.report_subtitle, 18, _HEX_MUTED_TEXT, after=24)
    centered("Prepared for", 11, _HEX_DARK_SLATE)
    centered(org_name, 16, _HEX_ACCENT_BLUE, bold=True, after=24)

    recipient = ", ".join(str(meta[k]) for k in ("recipient_name", "recipient_title") if has_captured_value(meta.get(k)))
    platforms = es.get("primary_security_platforms") or ", ".join(map(str, meta.get("security_platforms") or []))
    for label, value in (
        ("For", recipient),
        ("Assessment Date", meta.get("assessment_date")),
        ("Assessor", meta.get("assessor")),
        ("Assessment Scope", meta.get("scope")),
        ("Industry Sector", meta.get("industry_sector")),
        ("Security Platforms", platforms),
        ("Framework Alignment", f"{spec.framework_version} / {spec.standard_reference}"),
        ("Maturity Scale", f"{spec.scale_label} ({' -> '.join(spec.maturity_levels)})"),
        ("Document Status", str(meta["status"]).replace("_", " ").capitalize() if has_captured_value(meta.get("status")) else None),
        ("Generated On", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    ):
        if has_captured_value(value):
            doc.add_paragraph(f"{label}: {value}")


# ------------------------------------------------------------------ shared formatting


def _score(value: Optional[float]) -> str:
    return "—" if value is None else f"{value:.2f}"


def _gap(current: Optional[float], target: Optional[float]) -> str:
    return "—" if current is None or target is None else f"{target - current:+.2f}"


def _captured(value: Any) -> str:
    return str(value).strip() if has_captured_value(value) else "—"


def _lines(value: Any) -> Any:
    return [str(x).strip() for x in value if str(x).strip()] if isinstance(value, (list, tuple)) else str(value)


def _bullets(doc: docx.Document, items: Iterable[Any]) -> None:
    for item in items:
        doc.add_paragraph(f"• {item}").paragraph_format.space_after = Pt(3)


def _label(key: str) -> str:
    acronyms = {"sla": "SLA", "mfa": "MFA", "pam": "PAM", "edr": "EDR", "siem": "SIEM", "soc": "SOC", "ot": "OT", "it": "IT", "ocm": "OCM",
                "kpi": "KPI", "mttd": "MTTD", "mttr": "MTTR", "percentage": "(%)", "usd": "(USD)", "grc": "GRC", "sbom": "SBOM", "cmdb": "CMDB"}
    return " ".join(acronyms.get(w, w.capitalize()) for w in str(key).split("_"))


# ------------------------------------------------------------------ 1.0 executive summary


def _add_benefit_position(doc: docx.Document, pos: Optional[Dict[str, Any]]) -> None:
    if not pos:
        return
    doc.add_paragraph("What the modeled risk-reduction and efficiency estimate rests on:").paragraph_format.keep_with_next = True
    rows = [("Total modeled opportunity", _usd_per_year(pos["range_low_usd"], pos["range_high_usd"]), "Indicative modeled estimate. Not validated.")]
    if pos["quantified_usd"] > 0:
        rows.append(("Quantified in recommendations (gross)", _usd_per_year(pos["quantified_usd"], pos["quantified_usd"]),
                     "Sum of per-recommendation expected values (gross, unvalidated)."))
        if pos["overlapping_recommendation_ids"]:
            rows.append(("Net of overlap", "Not yet calculated", f"Lower than gross if benefits overlap: {', '.join(pos['overlapping_recommendation_ids'])}."))
    _table(doc, ["Benefit Category", "Amount", "Basis"], rows)


def _add_executive_summary(spec: CyberFrameworkSpec, doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any], issues: List[str]) -> bool:
    profile, conf_info = bundle["profile"], bundle["confidence"]
    domains = assessed_domains(profile)
    if not (has_captured_executive_summary(data) or domains):
        return False
    es = data.get("executive_summary") or {}
    items = [p for d in domains for p in rated_items(d)]
    inherited = [p for p in items if p.get("rating_inherited")]
    group, plural = spec.group_label_singular.lower(), spec.item_label_plural

    doc.add_heading("1.0 Executive Summary", level=1)
    if has_captured_value(es.get("executive_takeaway")):
        _bold_lead(doc, "Executive Takeaway", str(es["executive_takeaway"]).strip())

    cur, tgt, bmk = profile.get("overall_current"), profile.get("overall_target"), profile.get("overall_benchmark")
    kpis: List[tuple] = []
    maturity = profile.get("overall_current_maturity") or es.get("overall_maturity")
    if has_captured_value(maturity):
        kpis.append(("Overall Maturity", str(maturity)))
    if cur is not None:
        band = f" (±{profile['overall_uncertainty_band']:.2f})" if profile.get("overall_uncertainty_band") else ""
        kpis.append((f"Weighted Score ({spec.scale_range_hint})", f"{cur:.2f}{band}" + (" provisional" if inherited else "")))
    if tgt is not None:
        kpis.append(("12-Month Target", f"{tgt:.2f}"))
    if bmk is not None:
        kpis.append(("Ref. Benchmark", f"{bmk:.2f}"))
    if items:
        kpis.append(("Coverage", f"{len(items)} of {len(spec.practices)}"))
    if inherited:
        kpis.append(("Individually Assessed", f"{len(items) - len(inherited)} of {len(items)}"))
    context: List[tuple] = []
    if conf_info.get("has_data"):
        context.append(("Evidence Confidence", f"{conf_info['overall_confidence_label']} ({conf_info['overall_confidence_pct']:.0f}%)"))
    for label, value in (
        ("Annual Security Spend", _resolve_display_money(es, "annual_security_spend_estimate", "annual_security_spend_usd")),
        ("Est. Cyber Risk Exposure", _resolve_display_money(es, "annual_cyber_risk_exposure_estimate", "annual_cyber_risk_exposure_usd")),
        ("Annual Security Incidents", es.get("annual_security_incidents") if has_captured_value(es.get("annual_security_incidents")) else None),
        ("Est. Risk Reduction (Unvalidated)", es.get("estimated_risk_reduction_percentage") if has_captured_value(es.get("estimated_risk_reduction_percentage")) else None),
    ):
        if value:
            context.append((label, str(value)))
    if kpis:
        _table(doc, [k for k, _ in kpis], [[v for _, v in kpis]])
    if context:
        lead = "The evidence behind those ratings, and the scale of the security operation they cover:" if kpis else "The operation assessed:"
        doc.add_paragraph(lead).paragraph_format.keep_with_next = True
        _table(doc, [k for k, _ in context], [[v for _, v in context]])

    parts = []
    if items:
        parts.append(f"{len(items)} of {len(spec.practices)} {spec.items_text} are rated.")
    if inherited:
        parts.append(
            f"{len(items) - len(inherited)} were assessed individually and {len(inherited)} inherit their parent "
            f"{group} rating; the composite score is therefore provisional."
        )
    if conf_info.get("has_data"):
        parts.append(
            f"Evidence Confidence is {conf_info['overall_confidence_label']} ({conf_info['overall_confidence_pct']:.0f}% across "
            f"{conf_info['evidence_count']} evidence items). This rates the evidence collected. It does not mean the ratings were independently validated."
        )
        if profile.get("confidence_weighted_current") is not None:
            parts.append(f"Weighted by that confidence, the overall score is {profile['confidence_weighted_current']:.2f}.")
    else:
        parts.append("Evidence Confidence: no evidence quality recorded; treat scores as stakeholder-reported.")
    if bmk is not None:
        bmeta = resolve_benchmark_metadata(spec, data)
        parts.append(f"Benchmark Basis: {bmeta['source']}, {bmeta['date']}. {bmeta.get('disclaimer') or ''}".strip())
    if longer_term_score(profile) is not None:
        parts.append(f"The target is a 12-month goal. The longer-term aspiration (24 months or more) is {longer_term_score(profile):.2f}.")
    _bold_lead(doc, "Coverage, Confidence & Benchmark Transparency", " ".join(parts))

    _add_benefit_position(doc, bundle.get("benefit_position"))
    if issues:
        doc.add_paragraph().add_run("Consistency Review").bold = True
        for issue in issues:
            doc.add_paragraph(str(issue), style="List Bullet")

    _add_centered_picture(doc, bundle.get("domains_map"), 6.3, f"{spec.display_name} — {len(domains)} {spec.group_label_plural} and {len(items)} {plural} Assessed.")
    _add_centered_picture(
        doc, bundle.get("executive_overview"), 6.3,
        f"Overall Current vs. Target Maturity ({spec.scale_label}) with Illustrative Reference Benchmark."
        + (" Composite score is provisional." if inherited else ""),
    )
    if bundle.get("benefits_by_recommendation"):
        _add_centered_picture(doc, bundle["benefits_by_recommendation"], 6.3, "Indicative Annual Risk-Reduction / Efficiency Value by Recommendation (Gross, Unvalidated).")
        _note(doc, "Values are modeled estimates of avoided loss and released capacity. They are not a forecast of reduced spend.")

    for heading, key in (("Key Strengths Observed", "key_strengths"), ("Critical Gaps & Exposures", "critical_gaps")):
        captured = [str(x).strip() for x in (es.get(key) or []) if has_captured_value(x)]
        if captured:
            doc.add_heading(heading, level=2)
            _bullets(doc, captured)

    recs = rank_recommendations_by_profile(spec, data)
    if recs:
        doc.add_heading("Curated Priority Actions", level=2)
        doc.add_paragraph("The highest-impact actions captured in this assessment. The recommendations section gives the plan for each.")
        _table(doc, ["Rank", spec.item_label_singular, "Priority Action", "Effort", "Impact", "Timeframe"], (
            (f"#{i}", _captured(r.get(spec.item_name_field) or r.get("practice") or r.get("category") or r.get("domain")), r.get("title") or "",
             _captured(r.get("effort")), _captured(r.get("operational_impact") or r.get("financial_impact")), _captured(r.get("horizon")))
            for i, r in enumerate(recs[:10], start=1)
        ))

    qa = build_executive_top_10_qa(spec, data, profile, conf_info)
    if qa:
        doc.add_heading(f"Executive Briefing: Top {len(qa)} Questions" if len(qa) > 1 else "Executive Briefing", level=2)
        _table(doc, ["#", "Question", "Answer"], ((q["num"], q["question"], q["answer"]) for q in qa))
    _add_weighting(spec, doc, bundle)
    return True


def _add_weighting(spec: CyberFrameworkSpec, doc: docx.Document, bundle: Dict[str, Any]) -> None:
    profile = bundle["profile"]
    domains = assessed_domains(profile)
    total = sum(p["weight"] for d in domains for p in rated_items(d))
    if total <= 0:
        return
    weights, current, unweighted = profile.get("weights") or {}, profile.get("overall_current"), profile.get("unweighted_current")
    doc.add_heading("Scoring Methodology & Weighting Model", level=2)
    scores = f"Weighted composite: {current:.2f} of {spec.score_max:g} (unweighted: {unweighted:.2f}). " if current is not None and unweighted is not None else ""
    doc.add_paragraph(
        f"Overall and {spec.group_label_singular.lower()} scores are weighted averages of the {spec.item_text} ratings, with weights "
        f"normalized to 100% across the assessed scope. Active profile: {str(weights.get('preset') or 'default').replace('_', ' ').title()} "
        f"({'custom' if weights.get('is_custom') else 'default'}). {scores}{str(weights.get('rationale') or '').strip()}"
    )
    _add_centered_picture(doc, bundle.get("weighting_model"), 6.35, f"{spec.short_name} {spec.group_label_singular} Weights and Top Weighted {spec.item_label_plural}.")
    rows, contribution = [], 0.0
    for d in domains:
        for i, p in enumerate(rated_items(d)):
            share = p["weight"] / total * 100.0
            contribution += p["current_score"] * share / 100.0
            rows.append((
                d["display_name"] if i == 0 else "", f"{sum(x['weight'] for x in rated_items(d)) / total * 100.0:.1f}%" if i == 0 else "",
                f"{p['id']} {p['name']}", f"{share:.1f}%", _score(p["current_score"]) + ("*" if p.get("rating_inherited") else ""),
                f"{p['current_score'] * share / 100.0:.3f}",
            ))
    rows.append(("TOTAL (NORMALIZED)", "100.0%", f"{len(rows)} rated", "100.0%", f"{current:.2f} of {spec.score_max:g}" if current is not None else "—", f"{contribution:.2f}"))
    _table(doc, [spec.group_label_singular, f"{spec.group_label_singular} Weight", spec.item_label_singular, "Weight", "Current Rating", "Weighted Contribution"], rows)
    if has_inherited_ratings(profile):
        _note(doc, f"* Carries its {spec.group_label_singular.lower()}'s rating. Not assessed individually.")


# ------------------------------------------------------------------ 2.0 dashboard


def _add_dashboard(spec: CyberFrameworkSpec, doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any]) -> bool:
    profile = bundle["profile"]
    domains = assessed_domains(profile)
    if not domains:
        return False
    group, plural = spec.group_label_singular, spec.item_label_plural
    inherited = has_inherited_ratings(profile)
    doc.add_heading(f"2.0 {spec.short_name} Maturity Dashboard", level=1)
    doc.add_paragraph(
        f"The dashboard shows the current and target rating of every {spec.item_text} in scope, on the {spec.scale_label} scale."
        + (f" An asterisk marks one that carries its {group.lower()}'s rating and was not assessed on its own." if inherited else "")
    )
    pages = bundle.get("dashboard") or []
    for n, page in enumerate(pages, start=1):
        _add_centered_picture(doc, page, 6.3, f"{spec.short_name} Maturity Dashboard" + (f" ({n} of {len(pages)})." if len(pages) > 1 else "."))
    total = sum(d["weight"] for d in domains) or 100.0
    _table(doc, [group, "Weight", "Current Rating", "Current Level", "Target Rating", "Target Level", "Gap", "Illustrative Benchmark"], (
        (f"{d['code']} — {d['display_name']}",
         f"{d['weight'] / total * 100.0:.1f}%", _score(d["current_score"]), d["current_maturity"],
         _score(d.get("target_score")), spec.score_to_level_fn(d["target_score"]) if d.get("target_score") is not None else "—",
         _gap(d["current_score"], d.get("target_score")), _score(d.get("benchmark_score")))
        for d in domains
    ))
    _note(doc, f"{group} ratings are weighted averages, so a single {spec.item_text} can be higher or lower. Levels are assigned to the nearest whole score.")

    if bundle.get("practice_heatmap"):
        doc.add_heading(f"{spec.item_label_singular} Maturity Heatmap", level=2)
        _add_centered_picture(
            doc, bundle["practice_heatmap"], 6.4,
            f"{plural} Heatmap — Red below {spec.heatmap_red_max:g} | Amber {spec.heatmap_red_max:g} to below {spec.heatmap_amber_max:g} | Green {spec.heatmap_amber_max:g} and above.",
        )
    _add_practice_levels(spec, doc, profile)
    matrix = _dict_items(data, "maturity_matrix")
    if matrix:
        doc.add_heading("Maturity Gap Summary", level=2)
        _table(doc, [group, "Current", "Target", "What Closes the Gap"], (
            (_captured(m.get("domain") or m.get("function") or m.get("name")), _captured(m.get("current_level")), _captured(m.get("target_level")), _captured(m.get("gap_summary")))
            for m in matrix
        ))
    history = extract_maturity_history(spec, data, profile)
    if bundle.get("maturity_journey") or history:
        doc.add_heading("Maturity Journey & Trend", level=2)
        _add_centered_picture(doc, bundle.get("maturity_journey"), 6.3, "Maturity Journey: Current Baseline and 12-Month Target"
                              + (", with the Longer-Term Aspiration." if longer_term_score(profile) is not None else "."))
        if history:
            _add_centered_picture(doc, bundle.get("maturity_trend"), 6.0, f"{spec.short_name} Maturity by Period.")
            _table(doc, ["Period", f"Score ({spec.scale_range_hint})", "Level", "Status", "Note"], (
                (h["period"], _score(h["overall_score"]), h["level"], h["status"].capitalize(), h["note"] or "—") for h in history
            ))
    return True


def _add_practice_levels(spec: CyberFrameworkSpec, doc: docx.Document, profile: Dict[str, Any]) -> None:
    evaluated = [d for d in profile["domains"] if d.get("practice_evaluation")]
    if not evaluated:
        return
    doc.add_heading(spec.self_evaluation_title, level=2)
    last = "Level reached" if spec.cumulative_levels else "Fully or Largely"
    doc.add_paragraph(
        "Responses to the individual practices. Levels here are cumulative: one is reached only when every practice up to it is Fully or "
        "Largely Implemented, so they can be lower than the weighted scores above. A dash means that responses are missing."
        if spec.cumulative_levels else
        f"Responses to the individual {spec.sub_practice_label_plural.lower()}. A {spec.item_text} is rated from them once all of its own are answered, as the average of "
        f"Not (1), Partially (2), Largely (3) and Fully (4). This is the utility's own method, because {spec.short_name} sets no rule for it."
    )
    _table(doc, [spec.group_label_singular, "Answered", "Fully", "Largely", "Partially", "Not", last], (
        (f"{d['code']} — {d['display_name']}", f"{e['answered']} of {e['total']}", *e["counts"].values(), (e["level_label"] or "—") if spec.cumulative_levels else f"{e['performed']} of {e['answered']}")
        for d in evaluated for e in [d["practice_evaluation"]]
    ))


# ------------------------------------------------------------------ 3.0 detail, 4.0 evaluations


def _add_item_details(spec: CyberFrameworkSpec, doc: docx.Document, bundle: Dict[str, Any]) -> bool:
    domains = assessed_domains(bundle["profile"])
    if not domains:
        return False
    item, group = spec.item_label_singular, spec.group_label_singular
    doc.add_heading(f"3.0 {spec.item_label_plural} Assessment Detail", level=1)
    doc.add_paragraph(f"Each {spec.item_text} below has its rating, and the situation and recommendation where they were captured.")
    inherited = [p for d in domains for p in rated_items(d) if p.get("rating_inherited")]
    if inherited:
        doc.add_paragraph(
            f"Rating basis: {len(inherited)} were not scored individually and carry their {group.lower()}'s rating "
            f"({', '.join(p['id'] for p in inherited)}). Matching scores among them reflect that shared source, not separate "
            "measurements. Assess them individually before relying on their ratings."
        )
    for dom_no, d in enumerate(domains, start=1):
        practices = rated_items(d)
        doc.add_heading(f"3.{dom_no} {d['code']} — {d['display_name']}" if d["code"] not in d["display_name"] else f"3.{dom_no} {d['display_name']}", level=2)
        _add_centered_picture(
            doc, (bundle.get("domain_cards") or {}).get(d["key"]), 5.6,
            f"{d['display_name']} — Current ({_score(d['current_score'])}) and Target ({_score(d.get('target_score'))}) Ratings."
            + (f" * Carries its {group.lower()}'s rating." if any(p.get("rating_inherited") for p in practices) else ""),
        )
        own = [p for p in practices if not p.get("rating_inherited")]
        for i, p in enumerate(own, start=1):
            doc.add_heading(f"3.{dom_no}.{i} {p['name']} ({p['id']})", level=3)
            if p.get("description"):
                intro = doc.add_paragraph(p["description"]).paragraph_format
                intro.keep_with_next, intro.space_after = True, Pt(3)
            strip = doc.add_table(rows=1, cols=7)
            _set_header_row(strip, ["Current Rating", "Target Rating", "Maturity Gap", "Illustrative Benchmark", "Weight", "Evidence Confidence", "Rating Basis"])
            confidence = p.get("confidence_label") or "Not recorded"
            target = p.get("target_score")
            for cell, value in zip(strip.add_row().cells, (
                f"{_score(p['current_score'])} ({p['current_maturity']})",
                f"{_score(target)} ({spec.score_to_level_fn(target)})" if target is not None else "—",
                _gap(p["current_score"], target), _score(p.get("benchmark_score")), f"{p['weight']:.1f}%",
                confidence + (" (verify first)" if confidence in ("Low", "Assumed") else ""), p.get("rating_basis") or "—",
            )):
                cell.text = value
            _format_table(strip, doc)
            for row in strip.rows:
                for cell in row.cells:
                    cell.paragraphs[0].paragraph_format.keep_with_next = True
            for label, text, color in (
                ("Current Situation", p.get("current_situation") if has_captured_value(p.get("current_situation")) else p.get("notes"), _HEX_DARK_SLATE),
                ("Recommendation", p.get("recommendation"), _HEX_ACCENT_BLUE),
            ):
                if has_captured_value(text):
                    _sub_label(doc, label, color)
                    doc.add_paragraph("; ".join(_lines(text)) if isinstance(text, list) else str(text)).paragraph_format.space_after = Pt(3)
            for label, key in (("Action Items", "action_items"), ("Benefits", "benefits")):
                if has_captured_value(p.get(key)):
                    _sub_label(doc, label, _HEX_DARK_SLATE)
                    values = _lines(p[key])
                    for text in values if isinstance(values, list) else [values]:
                        para = doc.add_paragraph(f"• {text}")
                        para.paragraph_format.left_indent, para.paragraph_format.space_after = Inches(0.25), Pt(2)
        shared = [p for p in practices if p.get("rating_inherited")]
        if shared:
            doc.add_heading(f"3.{dom_no}.{len(own) + 1} Rated from Their {group}", level=3)
            _table(doc, ["ID", item, "Current", "Target", "Next Step"], (
                (p["id"], p["name"], f"{_score(p['current_score'])} provisional", _score(p.get("target_score")), _captured(p.get("recommendation")) if has_captured_value(p.get("recommendation")) else "Assess individually.")
                for p in shared
            ))
        by_practice = d.get("practice_evaluation")
        if by_practice and by_practice["gaps"]:
            if spec.cumulative_levels:
                lead = f"Practices to complete to reach {spec.maturity_levels[by_practice['level'] + 1]} for the whole {group.lower()}:"
            else:
                lead = f"{spec.sub_practice_label_plural} answered as Partially or Not Implemented in this {group.lower()}:"
            doc.add_paragraph(lead).paragraph_format.keep_with_next = True
            _table(doc, ["ID", f"{spec.sub_practice_label} (summary)", "Response"], ((g["id"], g["summary"], g["response"]) for g in by_practice["gaps"]))
    return True


def _add_area_evaluations(spec: CyberFrameworkSpec, doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any]) -> bool:
    captured = {k: v for k, v in normalize_captured_domains(spec, data).items() if isinstance(v, dict) and any(has_captured_value(x) for x in v.values())}
    if not captured:
        return False
    group = spec.group_label_singular
    doc.add_heading(f"4.0 {group} Evaluations", level=1)
    doc.add_paragraph(f"What was captured for each {group.lower()}: how it works today, the metrics recorded, and the actions proposed.")
    # The rating comes from the scoring model, so this table cannot disagree with the dashboard.
    ratings = {d["key"]: f"{_score(d['current_score'])} ({d['current_maturity']})" for d in assessed_domains(bundle["profile"])}
    last = ("rating", "evidence_confidence", "findings", "recommendations")
    for d in spec.domains:
        values = captured.get(d.key)
        if not values:
            continue
        rating = ratings.get(d.key) or values.get("maturity")
        values = {**{k: v for k, v in values.items() if k not in ("maturity", "maturity_level", "maturity_score")}, "rating": rating}
        doc.add_heading(d.display_name, level=2)
        _table(doc, ["Dimension", "Assessment Finding / Metric"], (
            (_label(k), _lines(values[k])) for k in (*(k for k in values if k not in last), *last) if has_captured_value(values.get(k))
        ))
    return True


# ------------------------------------------------------------------ 5.0 to 8.0 evidence


def _add_kpi_correlation(spec: CyberFrameworkSpec, doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any]) -> bool:
    rows = correlate_capability_vs_performance(spec, data, bundle["profile"])
    if not rows:
        return False
    doc.add_heading("5.0 Capability Maturity vs. Security Performance", level=1)
    doc.add_paragraph(
        "Security KPIs are measured separately from capability maturity, so a good result that rests on individual effort "
        "(Fragile Heroics), or a documented control that is not protecting live operations (Paper Compliance), shows up here."
    )
    table = doc.add_table(rows=1, cols=4)
    _set_header_row(table, [spec.item_label_singular, "Capability", "Observed KPI", "What It Suggests"])
    for c in rows:
        row = table.add_row().cells
        row[0].text = f"{c['practice_id']} {c['practice_name']}" if c["practice_name"] != c["practice_id"] else str(c["practice_id"])
        row[1].text = f"{_score(c['capability_score'])} ({spec.score_to_level_fn(c['capability_score'])})" if c["capability_score"] is not None else "—"
        row[2].text = f"{c['kpi_label']}: {c['kpi_value']}"
        _muted_line(row[2], str(c["kpi_status"]))
        row[3].text = f"{c['classification']} — {c['interpretation']}"
    _format_table(table, doc)
    doc.add_paragraph()
    low, high = spec.fragile_heroics_low_cap, spec.execution_lag_high_cap
    doc.add_heading("Classification Rules", level=2)
    _table(doc, ["Classification", "Rule", "Interpretation"], (
        ("Fragile Heroics", f"KPI on target, capability below {low:g}", "The result depends on individuals and may not last."),
        ("Paper Compliance / Execution Lag", f"KPI off target, capability {high:g} or higher", "The control is documented but is not delivering."),
        ("Aligned (Strong)", f"KPI on target, capability {high:g} or higher", "A repeatable capability sustains the result."),
        ("Aligned (Developing)", f"KPI on target, capability {low:g} to below {high:g}", "Results are good. Make the practice repeatable."),
        ("Aligned (Priority Gap)", f"KPI off target, capability below {high:g}", "Low maturity and a weak result point to the same gap."),
    ))
    flags = detect_fragile_heroics(spec, data)
    if flags:
        doc.add_heading("Alerts", level=2)
        for f in flags:
            _bold_lead(doc, f"{f['classification']} — {f['kpi_label']} ({f['kpi_value']})", f["interpretation"])
    return True


def _add_dimensions(spec: CyberFrameworkSpec, doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any]) -> bool:
    summary = summarize_dimension_bottlenecks(spec, data)
    if not summary.get("has_data"):
        return False
    doc.add_heading("6.0 5-Dimension Capability Assessment", level=1)
    doc.add_paragraph(f"Capability is scored 0–4 on five dimensions: {', '.join(d[1].lower() for d in CYBER_DIMENSIONS)}. Totals are out of 20.")
    _add_centered_picture(doc, bundle.get("dimension_radar"), 4.2, "5-Dimension Current vs. Target Profile (0–4 Scale).")
    _bold_lead(
        doc, "Weakest Dimension",
        f"{summary['weakest_dimension']} ({summary['weakest_avg']:.2f}/4.0). Strongest: {summary['strongest_dimension']} ({summary['strongest_avg']:.2f}/4.0).",
    )
    _table(doc, ["Dimension", "Current Average (0-4)", "Target Average (0-4)", "Gap", "Samples"], (
        (d["dimension"], _score(d["current_avg"]), _score(d.get("target_avg")), f"{d['gap']:+.2f}" if d.get("gap") is not None else "—", d["sample_count"])
        for d in summary["dimensions"]
    ))
    rows = []
    for rec in _dict_items(data, "dimension_assessments") if has_captured_dimension_assessments(data) else []:
        parsed = extract_dimension_scores_0_to_20(rec, spec.item_name_field)
        current, target = parsed["current_total"], parsed["target_total"]
        area = str(rec.get("domain") or rec.get("function") or "")
        known = next((d.display_name for d in spec.domains if area in (d.key, d.code)), area)
        rows.append((
            parsed["practice"] if parsed["practice"] != "Item" else known or "—", parsed["target_group"] or "—",
            "—" if current is None else f"{current:g}", "—" if target is None else f"{target:g}",
            f"{current / target * 100:.0f}%" if current is not None and target else "—", _captured(rec.get("notes") or rec.get("comments")),
        ))
    if rows:
        doc.add_paragraph("Percent of Target is the current total divided by the target total. It is not a percentage of full maturity.").paragraph_format.keep_with_next = True
        _table(doc, ["Area", "Cohort", "Current (0-20)", "Target (0-20)", "Percent of Target", "Assessor Notes"], rows)
    return True


def _add_confidence(spec: CyberFrameworkSpec, doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any]) -> bool:
    from process_toolkit.assessment.confidence_report import build_assessment_confidence_profile

    conf_info = bundle["confidence"]
    report = build_assessment_confidence_profile(spec.schema_type, data)
    cur = report["current_confidence"]
    proj = report["projected_confidence"]
    assumptions = report.get("assumptions") or []
    gaps = report.get("confidence_gaps") or []

    doc.add_heading("7.0 Assessment Confidence, Assumptions & Evidence Gaps", level=1)
    doc.add_paragraph(
        f"Overall evidence confidence is {cur['pct']:.0f}% ({cur['label']}) across "
        f"{cur['assessed_items_count']} of {cur['total_items_count']} {spec.items_text} "
        f"({cur['evidence_count']} evidence item(s)). It rates how well each area is evidenced, not how mature the area is. "
        f"{proj['summary']}"
    )

    doc.add_heading("Confidence Level & Rationale", level=2)
    _table(doc, ["Confidence Metric", "Assessment Value"], (
        ("Current Confidence Level", f"{cur['pct']:.0f}% ({cur['label']})"),
        ("Projected Confidence (If Gaps Closed)", f"{proj['pct']:.0f}% ({proj['label']})" + (f" (+{proj['delta_pct']:.0f} pts)" if proj["delta_pct"] > 0 else "")),
        ("Assessed Scope", f"{cur['assessed_items_count']} of {cur['total_items_count']} {spec.items_text}"),
        ("Evidence Items Reviewed", str(cur["evidence_count"])),
    ))
    _bullets(doc, cur.get("rationale") or [])

    if conf_info.get("has_data"):
        _add_centered_picture(doc, bundle.get("confidence_summary"), 6.1, f"Evidence Confidence by {spec.group_label_singular}.")
        recorded = [(d, p) for d in assessed_domains(bundle["profile"]) for p in rated_items(d) if p.get("evidence_quality")]
        quality: Dict[str, List[str]] = {}
        for _, p in recorded:
            quality.setdefault(p["evidence_quality"], []).append(p["id"])
        if quality:
            _table(doc, ["Evidence Quality", "Count", spec.item_label_plural], ((k, len(v), ", ".join(v)) for k, v in sorted(quality.items(), key=lambda x: -len(x[1]))))
        low = extract_low_confidence_items(bundle["profile"])
        if low:
            doc.add_heading(f"{spec.item_label_plural} to Verify Before Relying on Their Rating", level=2)
            doc.add_paragraph("The evidence for these is weak, so their scores carry a wider uncertainty band. Check them against system data before committing Phase 2 spend.")
            _table(doc, ["ID", spec.item_label_singular, "Score (± Band)", "Confidence", "Current Evidence"], (
                (p["id"], p["name"], f"{_score(p['current_score'])} ± {CONFIDENCE_UNCERTAINTY_BANDS.get(p['confidence_label'], 0.25):.2f}", p["confidence_label"], p.get("evidence_quality") or "Not recorded")
                for p in low
            ))

    if assumptions:
        doc.add_heading("Key Assumptions Made During This Assessment", level=2)
        doc.add_paragraph(
            "The following assumptions were relied upon while deriving maturity ratings and risk-reduction estimates:"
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
            f"No material evidence gaps remain across assessed areas; periodic telemetry refresh and control testing will sustain {cur['label']} confidence."
        )
    return True


def _add_interviews(doc: docx.Document, data: Dict[str, Any]) -> bool:
    if not has_captured_stakeholder_interviews(data):
        return False
    doc.add_heading("8.0 Stakeholder & Cultural Interviews", level=1)
    table = doc.add_table(rows=1, cols=4)
    _set_header_row(table, ["Stakeholder", "Focus Areas", "Self-Rating", "Key Observations"])
    for s in _dict_items(data, "stakeholder_interviews"):
        row = table.add_row().cells
        role, cohort = s.get("stakeholder_role") or s.get("role") or s.get("topic"), s.get("cohort") or s.get("id")
        row[0].text = str(role or cohort or "—")
        if role and has_captured_value(cohort):
            _muted_line(row[0], str(cohort))
        focus = s.get("focus_areas") or (s.get("topic") if s.get("topic") != role else None)
        row[1].text = ", ".join(map(str, focus)) if isinstance(focus, list) else _captured(focus)
        row[2].text = _captured(s.get("self_rating") or s.get("maturity"))
        row[3].text = _captured(s.get("notes") or s.get("key_insights") or s.get("observations") or s.get("summary"))
    _format_table(table, doc)
    doc.add_paragraph()
    return True


# ------------------------------------------------------------------ 9.0 to 13.0 findings & delivery


def _add_findings(spec: CyberFrameworkSpec, doc: docx.Document, data: Dict[str, Any]) -> bool:
    findings = [f for f in _dict_items(data, "observations_and_findings") if has_captured_value(f)] if has_captured_findings(data) else []
    if not findings:
        return False
    doc.add_heading("9.0 Observations & Gap Analysis", level=1)
    doc.add_paragraph("Gaps that need action. The traceability table after the recommendations links each one to its remedy.")
    table = doc.add_table(rows=1, cols=4)
    _set_header_row(table, ["Finding ID", "Finding", "Description", "Business Impact"])
    for f in sorted(findings, key=lambda x: _natural_sort_key(x.get("id") or x.get("finding_id"))):
        row = table.add_row().cells
        row[0].text = str(f.get("id") or f.get("finding_id") or "")
        row[0].add_paragraph(str(f.get("severity") or ""))
        row[1].text = str(f.get("title") or "")
        if has_captured_value(f.get("domain") or f.get("function")):
            _muted_line(row[1], str(f.get("domain") or f.get("function")))
        row[2].text = str(f.get("description") or "")
        if has_captured_value(f.get("evidence_sources")):
            sources = _lines(f["evidence_sources"])
            _muted_line(row[2], f"Evidence: {', '.join(sources) if isinstance(sources, list) else sources}")
        row[3].text = _captured(f.get("business_impact"))
    _format_table(table, doc)
    doc.add_paragraph()
    return True


def _add_risks(spec: CyberFrameworkSpec, doc: docx.Document, data: Dict[str, Any]) -> bool:
    risks = extract_top_risks(spec, data, limit=5)
    if not risks:
        return False
    doc.add_heading(f"10.0 Top {len(risks)} Cybersecurity Risks" if len(risks) > 1 else "10.0 Top Cybersecurity Risk", level=1)
    table = doc.add_table(rows=1, cols=4)
    _set_header_row(table, ["Rank", "Risk", "Exposure", "Mitigation"])
    for n, r in enumerate(risks, start=1):
        row = table.add_row().cells
        row[0].text = f"#{n} {r.get('id') or ''}".strip()
        row[0].add_paragraph(str(r.get("severity") or ""))
        row[1].text = str(r.get("title") or r.get("risk") or "")
        if has_captured_value(r.get("domain")):
            _muted_line(row[1], str(r["domain"]))
        # Impact is a rating in some assessments and a sentence in others.
        row[2].text = "\n".join(f"{label}: {r[key]}" for label, key in (("Likelihood", "likelihood"), ("Impact", "impact")) if has_captured_value(r.get(key))) or "—"
        row[3].text = _captured(r.get("mitigation")) if has_captured_value(r.get("mitigation")) else "None captured"
        links = [str(r[k]) for k in ("finding_id", "recommendation_id") if has_captured_value(r.get(k))]
        if links:
            _muted_line(row[3], f"See {', '.join(links)}")
    _format_table(table, doc)
    doc.add_paragraph()
    return True


def _add_recommendations(spec: CyberFrameworkSpec, doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any]) -> bool:
    recs = rank_recommendations_by_profile(spec, data) if has_captured_recommendations(data) else []
    if not recs:
        return False
    doc.add_heading("11.0 Prioritized Recommendations", level=1)
    doc.add_paragraph("Recommendations ordered by priority and expected value.")
    _note(doc, "Per-recommendation risk-reduction and efficiency figures are gross, unvalidated estimates.")
    _add_centered_picture(doc, bundle.get("roi_matrix"), 6.35, "Risk Reduction vs. Implementation Effort Prioritization Matrix.")
    table = doc.add_table(rows=1, cols=4)
    _set_header_row(table, ["Rec ID", "Recommendation", "Impact", "Action Plan"])
    for r in recs:
        row = table.add_row().cells
        row[0].text = str(r.get("id") or r.get("recommendation_id") or "")
        row[0].add_paragraph(str(r.get("priority") or ""))
        row[1].text = str(r.get("title") or "")
        if has_captured_value(r.get("domain")):
            row[1].add_paragraph().add_run(str(r["domain"])).italic = True
        for label, key in (("Effort", "effort"), ("Timeframe", "horizon"), ("Owner", "owner"), ("Evidence confidence", "confidence")):
            if has_captured_value(r.get(key)):
                row[1].add_paragraph(f"{label}: {r[key]}")
        impacts = [str(r[k]) for k in ("financial_impact", "operational_impact") if has_captured_value(r.get(k))]
        row[2].text = impacts[0] if impacts else "—"
        for text in impacts[1:]:
            _muted_line(row[2], text)
        plan = r.get("action_plan")
        if isinstance(plan, str) and "\n" in plan:
            plan = [re.sub(r"^\s*\d+\.\s*", "", line).strip() for line in plan.splitlines() if line.strip()]
        if isinstance(plan, list):
            _set_cell_bullets(row[3], plan)
        else:
            row[3].text = _captured(plan)
    _format_table(table, doc)
    doc.add_paragraph()
    doc.add_heading("Traceability", level=2)
    doc.add_paragraph("What each finding leads to, who is accountable, and how success is measured.")
    _table(doc, ["Finding", "Recommendation", "Roadmap", "Owner", "Success Measure"], (
        (t["finding_id"], f"{t['recommendation_id']} {t['title']}", t["roadmap_phase"], t["owner"], t["success_measure"]) for t in build_traceability(spec, data)
    ))
    return True


_PHASE_TITLES = {
    "phase_1_quick_wins": "Phase 1: Immediate Risk Reduction & Quick Wins (Days 0–90)",
    "phase_2_foundations": "Phase 2: Core Control Foundations (Months 3–6)",
    "phase_3_scale_and_culture": "Phase 3: Resilient & Adaptive Scale (Months 6–12)",
}


def _add_roadmap(doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any]) -> bool:
    phases = get_captured_roadmap_phases(data)
    if not phases:
        return False
    doc.add_heading("12.0 Phased Implementation Roadmap", level=1)
    doc.add_paragraph(
        "Phase timings are planning assumptions. Confirm each against change approval, procurement lead times, maintenance windows, "
        "and dependencies on other teams before committing to dates."
    )
    owners = {
        str(r.get("id") or r.get("recommendation_id")): str(r["owner"]) if has_captured_value(r.get("owner")) else ""
        for r in _dict_items(data, "actionable_recommendations") if r.get("id") or r.get("recommendation_id")
    }
    any_linked = any(re.search(rf"\b{re.escape(i)}\b", t) for i in owners for items in phases.values() for t in items)
    for key, items in phases.items():
        doc.add_heading(_PHASE_TITLES.get(key, _label(key)), level=2)
        for text in items:
            doc.add_paragraph(_roadmap_line(text, owners, any_linked)).paragraph_format.space_after = Pt(4)
    if bundle.get("impact_scenario"):
        doc.add_heading("12-Month Modeled Scenario", level=2)
        doc.add_paragraph(
            "A formula-based what-if built from the captured KPIs, spend and risk exposure. It is separate from the assessor's estimate in the "
            "executive summary, so the two will not match. Neither is validated."
        )
        _add_centered_picture(doc, bundle["impact_scenario"], 6.3, "12-Month Modeled Risk Reduction by Lever (Unvalidated).")
    return True


def _add_playbook(spec: CyberFrameworkSpec, doc: docx.Document, data: Dict[str, Any]) -> bool:
    playbook = data.get("adoption_playbook")
    if not has_captured_adoption_playbook(data) or not isinstance(playbook, dict):
        return False
    doc.add_heading("13.0 Adoption Playbook & Operating Model", level=1)
    doc.add_paragraph("How the security program is governed, and how the changes will be introduced.")
    _table(doc, ["Governance Dimension", "Current Posture / Assessment Input"], ((_label(k), _lines(v)) for k, v in playbook.items() if has_captured_value(v)))
    return True


# ------------------------------------------------------------------ 14.0 method & 15.0 reference


def _add_methodology(spec: CyberFrameworkSpec, doc: docx.Document, data: Dict[str, Any], bundle: Dict[str, Any]) -> bool:
    domains = assessed_domains(bundle["profile"])
    rated = sum(len(rated_items(d)) for d in domains)
    method = resolve_scoring_methodology(spec, data)
    doc.add_heading("14.0 Assessment Methodology & Limitations", level=1)
    scope = f"{len(domains)} of {len(spec.domains)} {spec.group_label_plural.lower()} and {rated} of {len(spec.practices)} {spec.items_text}"
    doc.add_paragraph(
        f"The assessment covers {scope} on the {spec.scale_label} scale ({', '.join(spec.maturity_levels)}). Capability maturity is assessed separately from security KPIs."
        + (" Anything outside that scope is left out of this report, and the weights are normalized to 100% across what was covered." if rated < len(spec.practices) else "")
    )
    doc.add_heading("Score Derivation & Evidence Sources", level=2)
    _bold_lead(doc, "5-Dimension Formula", method["five_dimension_formula"])
    if method.get("single_question_policy"):
        doc.add_paragraph(str(method["single_question_policy"]))
    _table(doc, ["Score Source", "Weight", "Evidence & Calibration Role"], ((s["source"], f"{s['weight_pct']}%", s["description"]) for s in method["score_sources"]))
    doc.add_paragraph("How much confidence those sources support depends on the depth of the assessment. The typical tiers are:").paragraph_format.keep_with_next = True
    _table(doc, ["Assessment Tier", "Typical Effort", "Scope & Expected Confidence"], ((t["tier"], t["duration"], t["scope_and_confidence"]) for t in ASSESSMENT_EFFORT_TIERS))

    doc.add_heading("Observable Evidence for Each Maturity Level", level=2)
    _table(doc, ["Maturity Level (Score)", "Characterization", "Observable Evidence Required"], (
        (f"{name} ({level['score']:.1f})", level["summary"], list(level["observable_criteria"])) for name, level in spec.observable_evidence.items()
    ))
    bmeta = resolve_benchmark_metadata(spec, data)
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
    _table(doc, ["Category", "Methodological Scope Boundaries & Limitations"], (
        (k, list(v) if isinstance(v, (list, tuple)) else v) for k, v in resolve_assumptions_and_limitations(spec, data).items()
    ))
    return True


def _add_glossary(doc: docx.Document, data: Dict[str, Any]) -> bool:
    terms = [g for g in _dict_items(data, "glossary_and_references") if has_captured_value(g)]
    if not terms:
        return False
    doc.add_heading("15.0 Glossary & Industry References", level=1)
    _table(doc, ["Term / Reference", "Definition"], ((g.get("term") or g.get("name") or "", g.get("definition") or g.get("description") or "") for g in terms))
    return True


# What the sections above, or the scoring behind them, use. Anything else goes to an appendix.
_CONSUMED_KEYS = {
    "assessment_type", "schema_version", "framework_version", "standard_reference", "benchmark_metadata", "document_metadata",
    "assessment_metadata", "executive_summary", "operational_kpis", "assessment_confidence", "assessment_interview_state",
    "guided_interview_state", "scopes", "questionnaire_responses",
    "stakeholder_interviews", "top_risks", "practice_responses", "subcategory_responses", "practice_weights", "category_weights", "domain_weights", "function_weights",
    "weights", "industry_profile", "maturity_history", "dimension_assessments", "maturity_matrix", "observations_and_findings",
    "actionable_recommendations", "roadmap", "adoption_playbook", "glossary_and_references", "scoring_methodology", "assumptions_and_limitations", "appendix",
}


def build_cyber_document(
    spec: CyberFrameworkSpec,
    doc: docx.Document,
    data: Dict[str, Any],
    process_name: str,
    output_path: Optional[str] = None,
) -> str:
    """Renders the cybersecurity maturity Word report (.docx) on the FinOps / ITSM report structure.
    Sections with nothing captured are left out, and the final pass renumbers what remains."""
    validate_critical_data(spec, data, artifact_label=f"{spec.display_name} Word report")
    gate = enforce_consistency_gate(spec, data, artifact_label=f"{spec.display_name} Word report", strict=True, auto_sync=True)
    data = gate["data"]
    org_name = get_captured_organization_name(data) or process_name or spec.short_name
    meta = data.get("document_metadata") if isinstance(data.get("document_metadata"), dict) else {}

    _add_header_footer(spec, doc, org_name)
    _add_cover(spec, doc, data, org_name)
    add_iso_page_break(doc)
    _add_version_history_table(
        doc,
        version=str(meta.get("version") or "1.0"),
        author=str(meta.get("assessor") or meta.get("author") or org_name),
        description=f"{spec.display_name} report generated from captured assessment data.",
        date_label="Generated On",
    )
    doc.add_heading("Framework & Attribution Notice", level=1)
    doc.add_paragraph(spec.trademark_notice_full)
    add_iso_page_break(doc)
    doc.add_heading("Table of Contents", level=1)
    _add_table_of_contents(doc)

    bundle = generate_chart_bundle(spec, data)
    for section, args in (
        (_add_executive_summary, (spec, doc, data, bundle, gate["issues"])),
        (_add_dashboard, (spec, doc, data, bundle)),
        (_add_item_details, (spec, doc, bundle)),
        (_add_area_evaluations, (spec, doc, data, bundle)),
        (_add_kpi_correlation, (spec, doc, data, bundle)),
        (_add_dimensions, (spec, doc, data, bundle)),
        (_add_confidence, (spec, doc, data, bundle)),
        (_add_interviews, (doc, data)),
        (_add_findings, (spec, doc, data)),
        (_add_risks, (spec, doc, data)),
        (_add_recommendations, (spec, doc, data, bundle)),
        (_add_roadmap, (doc, data, bundle)),
        (_add_playbook, (spec, doc, data)),
        (_add_methodology, (spec, doc, data, bundle)),
        (_add_glossary, (doc, data)),
        (_add_additional_data_section, (doc, {k: v for k, v in data.items() if has_captured_value(v)}, _CONSUMED_KEYS | {spec.domains_key, spec.items_key, spec.weights_key})),
    ):
        before = len(doc.element.body)
        add_iso_page_break(doc)
        if not section(*args):
            # Nothing captured for this section, so take its page break back out.
            for element in list(doc.element.body)[before - 1:-1]:
                doc.element.body.remove(element)

    tidy_finops_punctuation(doc)
    finalize_standard_document(doc, keep_tables_whole=True)
    safe_org = re.sub(r"[^A-Za-z0-9_-]+", "_", str(org_name)).strip("_") or spec.short_name
    target_path = output_path or paths.output_path(f"{safe_org}_{spec.schema_type}_Assessment_Report.docx")
    os.makedirs(os.path.dirname(os.path.abspath(target_path)), exist_ok=True)
    doc.save(target_path)
    return os.path.abspath(target_path)
