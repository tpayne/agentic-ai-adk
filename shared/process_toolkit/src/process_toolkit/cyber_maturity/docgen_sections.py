"""Executive Word (.docx) document renderer for Cybersecurity Maturity Assessment Reports
(C2M2 v2.1 & NIST CSF 2.0), aligned with the FinOps and ITSM Maturity report standard.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.shared import Inches, Pt, RGBColor

from process_toolkit.docgen.design_sections import _set_header_row
from process_toolkit.docgen.finops_sections import (
    _HEX_ACCENT_BLUE,
    _HEX_DARK_SLATE,
    _HEX_MUTED_TEXT,
    _add_centered_picture,
    _format_table,
    _usd_per_year,
)
from process_toolkit.docgen.structure import (
    _add_page_number,
    _add_table_of_contents,
    _add_version_history_table,
    _set_cell_bullets,
    add_iso_page_break,
    finalize_standard_document,
)

from .charts import generate_chart_bundle, has_inherited_ratings
from .spec import ASSESSMENT_EFFORT_TIERS, CYBER_DIMENSIONS, CyberFrameworkSpec
from .validation import (
    build_executive_top_10_qa,
    build_traceability,
    compute_assessment_confidence,
    compute_benefit_position,
    correlate_capability_vs_performance,
    enforce_consistency_gate,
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


def build_cyber_document(
    spec: CyberFrameworkSpec,
    doc: docx.Document,
    data: Dict[str, Any],
    process_name: str,
    output_path: Optional[str] = None,
) -> str:
    """Renders a complete FinOps/ITSM-aligned cybersecurity maturity Word report (.docx)."""
    validate_critical_data(spec, data, artifact_label=f"{spec.display_name} Word report")
    gate = enforce_consistency_gate(spec, data, artifact_label=f"{spec.display_name} Word report", strict=True, auto_sync=True)
    data = gate["data"]
    org_name = get_captured_organization_name(data) or process_name or spec.short_name

    _add_header_footer(spec, doc, org_name)
    _add_cover(spec, doc, data, org_name)
    add_iso_page_break(doc)

    # Document Control & TOC
    doc.add_heading("Document Control & Attribution", level=1)
    _note(doc, spec.trademark_notice_full)
    meta = data.get("document_metadata") if isinstance(data.get("document_metadata"), dict) else {}
    _add_version_history_table(
        doc,
        str(meta.get("version") or "1.0"),
        str(meta.get("assessor") or meta.get("author") or "Independent Cybersecurity Assessment"),
        description=f"{spec.display_name} baseline assessment report",
    )
    _add_table_of_contents(doc)
    add_iso_page_break(doc)

    bundle = generate_chart_bundle(spec, data)
    profile = bundle["profile"]
    conf_info = bundle["confidence"]
    assessed_doms = [d for d in profile["domains"] if d["assessed"] and d.get("current_score") is not None]
    assessed_items = [p for d in assessed_doms for p in d["practices"] if p["assessed"]]
    inherited = [p for p in assessed_items if p.get("rating_inherited")]

    # Section 1.0 Executive Summary
    if has_captured_executive_summary(data) or assessed_doms:
        es = data.get("executive_summary") or {}
        doc.add_heading("1.0 Executive Summary", level=1)
        if has_captured_value(es.get("executive_takeaway")):
            _bold_lead(doc, "Executive Takeaway", str(es["executive_takeaway"]).strip())

        cur, tgt, bmk = profile.get("overall_current"), profile.get("overall_target"), profile.get("overall_benchmark")
        kpis: List[tuple] = []
        mat = profile.get("overall_current_maturity") or es.get("overall_maturity")
        if has_captured_value(mat):
            kpis.append(("Overall Maturity", str(mat)))
        if cur is not None:
            band = f" (±{profile['overall_uncertainty_band']:.2f})" if profile.get("overall_uncertainty_band") else ""
            kpis.append((f"Weighted Score ({spec.scale_range_hint})", f"{cur:.2f}{band}" + (" provisional" if inherited else "")))
        if tgt is not None:
            kpis.append(("12-Month Target", f"{tgt:.2f}"))
        if bmk is not None:
            kpis.append(("Ref. Benchmark", f"{bmk:.2f}"))
        if assessed_items:
            kpis.append(("Coverage", f"{len(assessed_items)} of {len(spec.practices)}"))

        context: List[tuple] = []
        if conf_info.get("has_data"):
            context.append(("Evidence Confidence", f"{conf_info['overall_confidence_label']} ({conf_info['overall_confidence_pct']:.0f}%)"))
        for lbl, val in (
            ("Annual Security Spend", _resolve_display_money(es, "annual_security_spend_estimate", "annual_security_spend_usd")),
            ("Est. Cyber Risk Exposure", _resolve_display_money(es, "annual_cyber_risk_exposure_estimate", "annual_cyber_risk_exposure_usd")),
            ("Est. Risk Reduction (Unvalidated)", es.get("estimated_risk_reduction_percentage") if has_captured_value(es.get("estimated_risk_reduction_percentage")) else None),
        ):
            if val:
                context.append((lbl, str(val)))

        if kpis:
            _table(doc, [k for k, _ in kpis], [[v for _, v in kpis]])
        if context:
            lead = "Evidence quality and baseline security scale behind these ratings:" if kpis else "Baseline cybersecurity scale:"
            p = doc.add_paragraph(lead)
            p.paragraph_format.keep_with_next = True
            _table(doc, [k for k, _ in context], [[v for _, v in context]])

        # Coverage, Confidence & Benchmark Transparency
        parts = []
        if assessed_items:
            parts.append(f"{len(assessed_items)} of {len(spec.practices)} {spec.item_label_plural.lower()} are rated.")
        if inherited:
            parts.append(
                f"{len(assessed_items) - len(inherited)} were assessed individually and {len(inherited)} inherit their parent "
                f"{spec.group_label_singular.lower()} rating; the composite score is therefore provisional."
            )
        if conf_info.get("has_data"):
            parts.append(
                f"Evidence Confidence is {conf_info['overall_confidence_label']} ({conf_info['overall_confidence_pct']:.0f}% across "
                f"{conf_info['evidence_count']} evidence items)."
            )
        else:
            parts.append("Evidence Confidence: no evidence quality recorded; treat scores as stakeholder-reported.")
        bmeta = resolve_benchmark_metadata(spec, data)
        parts.append(f"Benchmark Basis: {bmeta['source']}, {bmeta['date']}. {bmeta.get('disclaimer') or ''}".strip())
        _bold_lead(doc, "Coverage, Confidence & Benchmark Transparency", " ".join(parts))

        # Benefit / Risk-Reduction position
        pos = bundle.get("benefit_position")
        if pos:
            p = doc.add_paragraph("What the modeled risk-reduction / efficiency estimate rests on:")
            p.paragraph_format.keep_with_next = True
            rows = [("Total modeled opportunity", _usd_per_year(pos["range_low_usd"], pos["range_high_usd"]), "Indicative modeled estimate. Not validated.")]
            if pos["quantified_usd"] > 0:
                rows.append(("Quantified in recommendations (gross)", _usd_per_year(pos["quantified_usd"], pos["quantified_usd"]), "Sum of per-recommendation expected values (gross, unvalidated)."))
                if pos["overlapping_recommendation_ids"]:
                    rows.append(("Net of overlap", "Not yet calculated", f"Lower than gross if benefits overlap: {', '.join(pos['overlapping_recommendation_ids'])}."))
            _table(doc, ["Benefit Category", "Amount", "Basis"], rows)

        _add_centered_picture(doc, bundle.get("domains_map"), 6.3, f"{spec.display_name} Scope Map.")
        if bundle.get("executive_overview"):
            _add_centered_picture(
                doc, bundle["executive_overview"], 6.3,
                f"Overall Current vs. Target Maturity ({spec.scale_label}) with Illustrative Reference Benchmark."
                + (" Composite score is provisional." if inherited else ""),
            )
        if bundle.get("benefits_by_recommendation"):
            _add_centered_picture(doc, bundle["benefits_by_recommendation"], 6.3, "Indicative Annual Risk-Reduction / Efficiency Value by Recommendation (Gross, Unvalidated).")

        history = extract_maturity_history(spec, data, profile)
        if history:
            doc.add_heading("Maturity Trend", level=2)
            _add_centered_picture(doc, bundle.get("maturity_trend"), 6.0, f"{spec.short_name} maturity by period.")
            _table(
                doc,
                ["Period", f"Score ({spec.scale_range_hint})", "Level", "Status", "Note"],
                ((h["period"], f"{h['overall_score']:.2f}", h["level"], h["status"].capitalize(), h["note"] or "—") for h in history),
            )

        for heading, key in (("Key Strengths Observed", "key_strengths"), ("Critical Gaps & Exposures", "critical_gaps")):
            items = [str(x).strip() for x in (es.get(key) or []) if has_captured_value(x)]
            if items:
                doc.add_heading(heading, level=2)
                for it in items:
                    doc.add_paragraph(f"• {it}").paragraph_format.space_after = Pt(3)

        qa = build_executive_top_10_qa(spec, data, profile, conf_info)
        if qa:
            doc.add_heading("Executive Briefing: Key Questions", level=2)
            _table(doc, ["#", "Question", "Answer"], ((q["num"], q["question"], q["answer"]) for q in qa))

        if bundle.get("weighting_model"):
            doc.add_heading("Scoring Methodology & Weighting Model", level=2)
            doc.add_paragraph(str((profile.get("weights") or {}).get("rationale") or ""))
            _add_centered_picture(doc, bundle["weighting_model"], 6.2, f"{spec.short_name} Active Domain Weighting Profile.")

    # Section 2.0 Domain / Function Assessments & Heatmap
    if assessed_doms or normalize_captured_domains(spec, data):
        add_iso_page_break(doc)
        doc.add_heading(f"2.0 {spec.group_label_singular} & {spec.item_label_singular} Assessment", level=1)
        if bundle.get("practice_heatmap"):
            _add_centered_picture(doc, bundle["practice_heatmap"], 6.3, f"{spec.short_name} {spec.item_label_plural} Priority Heatmap (Weakest First).")

        if assessed_doms:
            doc.add_paragraph(f"Summary scorecard across assessed {spec.group_label_plural.lower()}:").paragraph_format.keep_with_next = True
            _table(
                doc,
                [spec.group_label_singular, "Weight", "Current", "Level", "Target", "Ref. Bmk", "Gap"],
                (
                    (
                        f"{d['code']} — {d['display_name']}",
                        f"{d['weight']:.1f}%",
                        f"{d['current_score']:.2f}",
                        d["current_maturity"],
                        f"{d['target_score']:.2f}" if d.get("target_score") is not None else "—",
                        f"{d['benchmark_score']:.2f}" if d.get("benchmark_score") is not None else "—",
                        f"{d['target_score'] - d['current_score']:+.2f}" if d.get("target_score") is not None else "—",
                    )
                    for d in assessed_doms
                ),
            )

        evaluated = [d for d in profile["domains"] if d.get("practice_evaluation")]
        if evaluated:
            _bold_lead(
                doc, "Practice Self-Evaluation",
                "Responses to the individual practices. Levels here are cumulative: one is reached only when every practice up to it is Fully or "
                "Largely Implemented, so they can be lower than the weighted scores above. A dash means that responses are missing.",
            )
            _table(
                doc,
                [spec.group_label_singular, "Answered", "Fully", "Largely", "Partially", "Not", "Level reached"],
                (
                    (
                        f"{d['code']} — {d['display_name']}", f"{e['answered']} of {e['total']}", *e["counts"].values(), e["level_label"] or "—",
                    )
                    for d in evaluated for e in [d["practice_evaluation"]]
                ),
            )

        captured_doms = normalize_captured_domains(spec, data)
        for d in spec.domains:
            dv = captured_doms.get(d.key)
            dp = next((x for x in assessed_doms if x["key"] == d.key), None)
            if not dv and not dp:
                continue
            doc.add_heading(f"2.{d.number} {d.code} — {d.display_name}", level=2)
            if dp and dp.get("current_score") is not None:
                _bold_lead(doc, "Maturity Rating", f"{dp['current_score']:.2f} / {spec.score_max:g} ({dp['current_maturity']})")
            if isinstance(dv, dict):
                if has_captured_value(dv.get("findings")):
                    f_val = dv["findings"]
                    f_str = "; ".join(str(x).strip() for x in f_val if str(x).strip()) if isinstance(f_val, list) else str(f_val).strip()
                    if f_str:
                        _bold_lead(doc, "Key Findings", f_str)
                if has_captured_value(dv.get("recommendations")):
                    r_val = dv["recommendations"]
                    r_str = "; ".join(str(x).strip() for x in r_val if str(x).strip()) if isinstance(r_val, list) else str(r_val).strip()
                    if r_str:
                        _bold_lead(doc, "Targeted Actions", r_str)
            rated_ps = [p for p in (dp["practices"] if dp else []) if p["assessed"]]
            if rated_ps:
                _table(
                    doc,
                    ["ID", spec.item_label_singular, "Current", "Level", "Target", "Confidence", "Notes"],
                    (
                        (
                            p["id"], p["name"], f"{p['current_score']:.2f}", p["current_maturity"],
                            f"{p['target_score']:.2f}" if p.get("target_score") is not None else "—",
                            p.get("confidence_label") or "—",
                            p.get("notes") or "—",
                        )
                        for p in rated_ps
                    ),
                )
            by_practice = (dp or {}).get("practice_evaluation")
            if by_practice and by_practice["gaps"]:
                next_level = spec.maturity_levels[by_practice["level"] + 1]
                doc.add_paragraph(f"Practices to complete to reach {next_level} for the whole {spec.group_label_singular.lower()}:").paragraph_format.keep_with_next = True
                _table(doc, ["ID", "Practice (summary)", "Response"], ((g["id"], g["summary"], g["response"]) for g in by_practice["gaps"]))

    # Section 3.0 Operational KPIs, Fragile Heroics / Paper Compliance & 5-Dimension Diagnostics
    corr_rows = correlate_capability_vs_performance(spec, data, profile)
    dim_summary = summarize_dimension_bottlenecks(spec, data)
    if corr_rows or dim_summary.get("has_data"):
        add_iso_page_break(doc)
        doc.add_heading("3.0 Security Telemetry, Control Reality & 5-Dimension Diagnostics", level=1)
        if corr_rows:
            doc.add_heading("3.1 Separated Operational Security KPIs & Capability Correlation", level=2)
            doc.add_paragraph(
                "Operational security KPIs are evaluated strictly separately from capability maturity to surface "
                "'Fragile Heroics' (strong telemetry masking ad-hoc process) and 'Paper Compliance / Execution Lag' "
                "(documented policy failing to protect live operations)."
            )
            _table(
                doc,
                ["KPI", "Observed", "KPI Status", "Capability", "Classification", "Interpretation"],
                (
                    (
                        c["kpi_label"], c["kpi_value"], c["kpi_status"],
                        f"{c['capability_score']:.2f}" if c.get("capability_score") is not None else "—",
                        c["classification"], c["interpretation"],
                    )
                    for c in corr_rows
                ),
            )
        if dim_summary.get("has_data"):
            doc.add_heading("3.2 5-Dimension Diagnostic Bottlenecks (0–4 Scale)", level=2)
            _bold_lead(
                doc,
                "Systemic Bottleneck",
                f"Weakest dimension is {dim_summary['weakest_dimension']} ({dim_summary['weakest_avg']:.2f}/4.0); "
                f"strongest is {dim_summary['strongest_dimension']} ({dim_summary['strongest_avg']:.2f}/4.0).",
            )
            if bundle.get("dimension_radar"):
                _add_centered_picture(doc, bundle["dimension_radar"], 5.2, f"{spec.short_name} 5-Dimension Diagnostic Radar.")
            _table(
                doc,
                ["Dimension", "Current Avg (/4)", "Target Avg (/4)", "Gap", "Samples"],
                (
                    (
                        d["dimension"], f"{d['current_avg']:.2f}",
                        f"{d['target_avg']:.2f}" if d.get("target_avg") is not None else "—",
                        f"{d['gap']:+.2f}" if d.get("gap") is not None else "—",
                        d["sample_count"],
                    )
                    for d in dim_summary["dimensions"]
                ),
            )

    # Section 4.0 Observations, Top Risks, Recommendations & Traceability
    if has_captured_findings(data) or has_captured_recommendations(data) or extract_top_risks(spec, data):
        add_iso_page_break(doc)
        doc.add_heading("4.0 Findings, Top Risks & Prioritized Remediation Plan", level=1)
        risks = extract_top_risks(spec, data, limit=5)
        if risks:
            doc.add_heading("4.1 Top Cybersecurity Risks", level=2)
            _table(
                doc,
                ["Risk ID", "Severity", spec.group_label_singular, "Risk Title", "Business / Operational Impact"],
                ((r.get("id", ""), r.get("severity", ""), r.get("domain", ""), r.get("title", ""), r.get("impact", "")) for r in risks),
            )
        findings = [f for f in (data.get("observations_and_findings") or []) if isinstance(f, dict) and has_captured_value(f)]
        if findings:
            doc.add_heading("4.2 Detailed Assessment Findings", level=2)
            _table(
                doc,
                ["ID", "Severity", spec.group_label_singular, "Finding", "Description & Impact"],
                (
                    (
                        f.get("id") or f.get("finding_id") or "",
                        f.get("severity") or "",
                        f.get("domain") or f.get("function") or "",
                        f.get("title") or "",
                        f"{f.get('description') or ''} {f.get('business_impact') or ''}".strip(),
                    )
                    for f in findings
                ),
            )
        recs = rank_recommendations_by_profile(spec, data)
        if recs:
            doc.add_heading("4.3 Actionable Remediation Recommendations", level=2)
            _note(doc, "Per-recommendation risk-reduction / efficiency figures are gross, unvalidated estimates.")
            _table(
                doc,
                ["ID", "Priority", "Title", "Effort", "Horizon", "Indicative Value (Gross)", "Owner", "Success Measure"],
                (
                    (
                        r.get("id") or r.get("recommendation_id") or "",
                        r.get("priority") or "",
                        r.get("title") or "",
                        r.get("effort") or "—",
                        r.get("horizon") or "—",
                        r.get("financial_impact") or r.get("operational_impact") or "—",
                        r.get("owner") or "Not assigned",
                        r.get("success_measure") or "Not defined",
                    )
                    for r in recs
                ),
            )
            trace = build_traceability(spec, data)
            if trace:
                doc.add_heading("4.4 Finding-to-Recommendation-to-Roadmap Traceability", level=2)
                _table(
                    doc,
                    ["Rec ID", "Priority", spec.item_label_singular, "Finding ID", "Roadmap Phase", "Owner"],
                    ((t["recommendation_id"], t["priority"], t["practice"], t["finding_id"], t["roadmap_phase"], t["owner"]) for t in trace),
                )

    # Section 5.0 Phased Implementation Roadmap & Stakeholder Perspectives
    roadmap = get_captured_roadmap_phases(data)
    if roadmap or has_captured_stakeholder_interviews(data) or has_captured_adoption_playbook(data):
        add_iso_page_break(doc)
        doc.add_heading("5.0 Implementation Roadmap & Governance Adoption", level=1)
        if roadmap:
            phase_titles = {
                "phase_1_quick_wins": "Phase 1 — Immediate Risk Reduction & Quick Wins (Days 0–90)",
                "phase_2_foundations": "Phase 2 — Core Control Foundations (Months 3–6)",
                "phase_3_scale_and_culture": "Phase 3 — Resilient & Adaptive Scale (Months 6–12)",
            }
            for pk, items in roadmap.items():
                doc.add_heading(phase_titles.get(pk, pk), level=2)
                for it in items:
                    doc.add_paragraph(f"• {it}").paragraph_format.space_after = Pt(3)

        if has_captured_stakeholder_interviews(data):
            doc.add_heading("Stakeholder Perspectives & Cultural Signals", level=2)
            si_rows = [x for x in (data.get("stakeholder_interviews") or []) if isinstance(x, dict)]
            if si_rows:
                _table(
                    doc,
                    ["ID / Cohort", "Role / Topic", "Key Insights"],
                    (
                        (
                            s.get("id") or s.get("cohort") or "",
                            s.get("stakeholder_role") or s.get("role") or s.get("topic") or "",
                            s.get("notes") or s.get("key_insights") or s.get("summary") or "",
                        )
                        for s in si_rows
                    ),
                )

        if has_captured_adoption_playbook(data):
            pb = data.get("adoption_playbook")
            if isinstance(pb, dict):
                doc.add_heading("Governance & Adoption Playbook", level=2)
                for pk, pv in pb.items():
                    if has_captured_value(pv):
                        pv_str = "; ".join(str(x).strip() for x in pv if str(x).strip()) if isinstance(pv, list) else str(pv).strip()
                        if pv_str:
                            _bold_lead(doc, str(pk).replace("_", " ").title(), pv_str)

    # Section 6.0 Methodology, Assumptions & Glossary
    add_iso_page_break(doc)
    doc.add_heading("6.0 Methodology, Assumptions & Reference", level=1)
    meth = resolve_scoring_methodology(spec, data)
    _bold_lead(doc, "5-Dimension Formula", meth["five_dimension_formula"])
    _table(
        doc,
        ["Evidence Source", "Weight", "Description"],
        ((s["source"], f"{s['weight_pct']}%", s["description"]) for s in meth["score_sources"]),
    )

    doc.add_heading("Engagement Sizing & Scope Assumptions", level=2)
    assump = resolve_assumptions_and_limitations(spec, data)
    for grp, bullets in assump.items():
        _bold_lead(doc, grp, " ".join(bullets))

    glossary = [g for g in (data.get("glossary_and_references") or []) if isinstance(g, dict) and has_captured_value(g)]
    if glossary:
        doc.add_heading("Glossary & References", level=2)
        _table(doc, ["Term / Reference", "Definition"], ((g.get("term") or g.get("name") or "", g.get("definition") or g.get("description") or "") for g in glossary))

    import os
    import re
    from process_toolkit import paths

    finalize_standard_document(doc, keep_tables_whole=True)
    safe_org = re.sub(r"[^A-Za-z0-9_-]+", "_", str(org_name or spec.short_name)).strip("_") or spec.short_name
    target_path = output_path or paths.output_path(
        f"{safe_org}_{spec.schema_type}_Assessment_Report.docx"
    )
    os.makedirs(os.path.dirname(os.path.abspath(target_path)), exist_ok=True)
    doc.save(target_path)
    return os.path.abspath(target_path)
