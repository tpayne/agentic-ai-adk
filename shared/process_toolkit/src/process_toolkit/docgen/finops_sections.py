"""Bespoke, professional table-driven Word document renderers for FinOps
assessment reports.

Renders:
1. Executive Summary & Spend Overview
2. FinOps Foundation Domain Evaluations (Cost Allocation, Forecasting, Rate Optimization,
   Workload Optimization, Unit Economics, Governance)
3. Maturity Matrix (Crawl, Walk, Run scoring per capability)
4. Observations and Gaps Analysis (High, Medium, Low severity findings)
5. Prioritized Actionable Recommendations (P1, P2, P3 with effort vs impact)
6. 30-60-90+ Day Implementation Roadmap
7. FinOps Glossary and Framework References
"""

import traceback
from typing import Any, Dict, List, Optional

import docx
from docx.shared import Inches, Pt

from process_toolkit.docgen.structure import apply_iso_table_formatting, _set_cell_bullets
from process_toolkit.docgen.design_sections import _natural_sort_key


def _set_header_row(table, headers: List[str]) -> None:
    for idx, label in enumerate(headers):
        table.rows[0].cells[idx].text = label


def _add_finops_executive_summary_section(
    doc: docx.Document, exec_sum: Optional[Dict[str, Any]], heading: str = "1.0 Executive Summary"
) -> bool:
    if not isinstance(exec_sum, dict) or not exec_sum:
        return False

    doc.add_heading(heading, level=1)
    takeaway = exec_sum.get("executive_takeaway")
    if takeaway:
        doc.add_paragraph(str(takeaway))

    # Metric summary table
    headers = ["Overall Maturity", "Maturity Score (1-5)", "Annual Cloud Spend", "Target Savings"]
    table = doc.add_table(rows=1, cols=len(headers))
    _set_header_row(table, headers)
    row = table.add_row().cells
    row[0].text = str(exec_sum.get("overall_maturity", "Crawl"))
    row[1].text = str(exec_sum.get("maturity_score", "N/A"))
    row[2].text = str(exec_sum.get("annual_cloud_spend_estimate") or exec_sum.get("annual_cloud_spend") or "N/A")
    row[3].text = str(exec_sum.get("estimated_savings_percentage") or exec_sum.get("identified_savings_potential") or "N/A")
    apply_iso_table_formatting(table, doc)
    doc.add_paragraph()

    # Strengths and Gaps
    strengths = exec_sum.get("key_strengths") or []
    if strengths:
        h2 = doc.add_heading("1.1 Key Strengths Observed", level=2)
        for s in strengths:
            doc.add_paragraph(f"• {s}")

    gaps = exec_sum.get("critical_gaps") or []
    if gaps:
        h2 = doc.add_heading("1.2 Critical Gaps & Vulnerabilities", level=2)
        for g in gaps:
            doc.add_paragraph(f"• {g}")

    return True


def _add_finops_domains_section(
    doc: docx.Document, domains: Optional[Dict[str, Any]], heading: str = "2.0 FinOps Foundation Domain Assessments"
) -> bool:
    if not isinstance(domains, dict) or not domains:
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        "Evaluation of cloud financial management operations across the six core FinOps Foundation Framework "
        "domains, assessing policy enforcement, operational telemetry, and optimization maturity."
    )

    domain_configs = [
        ("cost_allocation_and_metadata", "2.1 Cost Allocation & Metadata", [
            ("Tagging Status", "tagging_policy_status"),
            ("Allocated Spend", "allocation_percentage"),
            ("Unallocated Treatment", "unallocated_spend_treatment"),
            ("Account Structure", "account_subscription_structure"),
            ("Maturity Level", "maturity"),
        ]),
        ("budgeting_and_forecasting", "2.2 Budgeting & Forecasting", [
            ("Forecasting Cadence", "forecasting_cadence"),
            ("Budget Alerting", "budget_alerting_mechanisms"),
            ("Variance Threshold", "variance_threshold_percentage"),
            ("Seasonality Tracking", "trend_and_seasonality_analysis"),
            ("Maturity Level", "maturity"),
        ]),
        ("rate_optimization", "2.3 Rate Optimization & Commitments", [
            ("Commitment Coverage", "commitment_coverage_percentage"),
            ("Commitment Utilization", "commitment_utilization_percentage"),
            ("Licensing Optimization", "licensing_optimization"),
            ("Preemptible / Spot Adoption", "spot_preemptible_adoption"),
            ("Maturity Level", "maturity"),
        ]),
        ("workload_optimization", "2.4 Workload Optimization & Waste Elimination", [
            ("Rightsizing Cadence", "compute_rightsizing_cadence"),
            ("Idle & Orphaned Cleanup", "idle_and_orphaned_resource_cleanup"),
            ("Storage Lifecycle Policies", "storage_lifecycle_policies"),
            ("Modernization Strategy", "architecture_modernization"),
            ("Maturity Level", "maturity"),
        ]),
        ("unit_economics_and_kpis", "2.5 Unit Economics & Business Value", [
            ("Primary Unit Metrics", "primary_unit_metrics"),
            ("Tracking Maturity", "unit_economic_tracking_maturity"),
            ("Business Value Ratio", "business_value_metrics"),
            ("Maturity Level", "maturity"),
        ]),
        ("organizational_governance_and_culture", "2.6 Organizational Governance & Culture", [
            ("Operating Model", "finops_operating_model"),
            ("Cross-Functional Alignment", "cross_functional_alignment"),
            ("Policy Guardrails", "cloud_policy_guardrails"),
            ("Enablement & Training", "enablement_and_training"),
            ("Maturity Level", "maturity"),
        ]),
        # CONFIRMED AS A REAL BUG: several field names below (previously
        # cross_az_traffic_spend, nat_gateway_spend_optimization,
        # cross_region_interconnect_architecture, gpu_cluster_cost_attribution,
        # data_warehouse_lakehouse_governance, genai_unit_economics,
        # green_region_policy) were invented without checking what
        # spreadsheet.py's QUESTIONNAIRE_TABS actually writes to `domains.*`
        # -- no importer or update path ever populated them, so these rows
        # always rendered "Not Evaluated" regardless of real answers. Field
        # names below now match the real target_field values; rows with no
        # corresponding real question have been removed rather than left
        # pointing at a dead key.
        ("network_and_data_transfer", "2.7 Network & Data Transfer", [
            ("Egress Spend %", "egress_spend_percentage"),
            ("Private Connectivity Architecture", "private_connectivity_status"),
            ("Maturity Level", "maturity"),
        ]),
        ("ai_and_data_platforms", "2.8 AI & Data Platforms", [
            ("AI Spend Tracking Granularity", "ai_spend_tracking_granularity"),
            ("AI Unit Cost Metric", "ai_unit_cost_metric"),
            ("Lakehouse Cost Governance", "lakehouse_cost_governance"),
            ("Maturity Level", "maturity"),
        ]),
        ("sustainability", "2.9 Cloud Sustainability & Carbon Tracking", [
            ("Carbon Emissions Tracking", "emissions_tracking_status"),
            ("Maturity Level", "maturity"),
        ]),
    ]

    for key, title, fields in domain_configs:
        dom_data = domains.get(key)
        if isinstance(dom_data, dict):
            doc.add_heading(title, level=2)
            headers = ["Dimension", "Assessment Finding / Metric"]
            table = doc.add_table(rows=1, cols=len(headers))
            _set_header_row(table, headers)
            for label, field_name in fields:
                row = table.add_row().cells
                row[0].text = label
                row[1].text = str(dom_data.get(field_name, "Not Evaluated"))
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
    doc: docx.Document, matrix: Optional[List[Dict[str, Any]]], heading: str = "3.0 Capability Maturity Matrix"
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
    doc: docx.Document, lens_assessments: Optional[List[Dict[str, Any]]], heading: str = "3.1 FinOps Foundation 5-Lens Capability Assessment"
) -> bool:
    items = [x for x in (lens_assessments or []) if isinstance(x, dict)]
    if not items:
        return False

    doc.add_heading(heading, level=2)
    doc.add_paragraph(
        "Orthogonal capability maturity evaluation based on the official FinOps Foundation 5-Lens Assessment Model "
        "(Knowledge, Process, Metrics, Adoption, Automation - scored 0 to 4)."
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

        c_tot = item.get("current_lenses", {}).get("total")
        t_tot = item.get("target_lenses", {}).get("total")

        row[2].text = str(c_tot if c_tot is not None else item.get("current_score", "N/A"))
        row[3].text = str(t_tot if t_tot is not None else item.get("target_score", "N/A"))

        rel_gap = item.get("relative_gap")
        if rel_gap is None and c_tot is not None and t_tot is not None:
            rel_gap = c_tot - t_tot
        row[4].text = str(rel_gap if rel_gap is not None else "N/A")

        prog = item.get("progress_percentage")
        if prog is None and c_tot is not None and t_tot and t_tot > 0:
            prog = f"{int(round((c_tot / t_tot) * 100))}%"
        elif isinstance(prog, (int, float)):
            # CONFIRMED AS A REAL BUG: import_finops_assessment_spreadsheet
            # stores this as a plain 0-1 fraction (e.g. 0.6), not a
            # percent string -- rendering it verbatim showed "0.6" in this
            # column for every real imported record instead of "60%".
            prog = f"{int(round(prog * 100))}%"
        row[5].text = str(prog if prog is not None else "N/A")

        row[6].text = str(
            item.get("current_maturity")
            or ("Run" if (c_tot or 0) >= 16 else ("Walk" if (c_tot or 0) >= 8 else "Crawl"))
        )
        row[7].text = str(
            item.get("target_maturity")
            or ("Run" if (t_tot or 0) >= 16 else ("Walk" if (t_tot or 0) >= 8 else "Crawl"))
        )
        row[8].text = str(item.get("comments") or item.get("notes") or "")

    apply_iso_table_formatting(table, doc)
    doc.add_paragraph()
    return True


def _add_finops_findings_section(
    doc: docx.Document, findings: Optional[List[Dict[str, Any]]], heading: str = "4.0 Observations & Gap Analysis"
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
    doc: docx.Document, recommendations: Optional[List[Dict[str, Any]]], heading: str = "5.0 Prioritized Recommendations"
) -> bool:
    items = [r for r in (recommendations or []) if isinstance(r, dict)]
    if not items:
        return False

    doc.add_heading(heading, level=1)
    doc.add_paragraph(
        "Actionable recommendations prioritized by cost-saving potential and implementation velocity."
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
    doc: docx.Document, roadmap: Optional[Dict[str, Any]], heading: str = "6.0 Implementation Roadmap"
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


def _add_finops_glossary_section(
    doc: docx.Document, glossary: Optional[List[Dict[str, Any]]], heading: str = "7.0 FinOps Glossary & References"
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

