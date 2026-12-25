# NIST CSF 2.0 Cybersecurity Assessment — Example Deliverables

> **Framework & Attribution Notice:** These example deliverables are produced by an independent, MIT-licensed open-source utility structured around the **NIST Cybersecurity Framework (CSF) 2.0 (NIST CSWP 29)**, published by the **National Institute of Standards and Technology (NIST)**, U.S. Department of Commerce. This project and its generated reports, spreadsheets, and slide decks are **not affiliated with, endorsed by, sponsored by, or certified by NIST or the U.S. Department of Commerce**. All example organizations and metrics (`Northstar Financial Group`) are fictional illustrative fixtures.

## Contents

| File | Description |
| :--- | :--- |
| [nist_csf_data.json](nist_csf_data.json) | Canonical master JSON for the illustrative **Northstar Financial Group** assessment (`assessment_type: "nist_csf"`, 6 Core Functions `GV`/`ID`/`PR`/`DE`/`RS`/`RC`, all 22 official Categories `GV.OC`–`RC.CO`, responses to 91 of the 106 subcategories, Implementation Tiers 1–4 on 1.0–4.0 scale, 5 Orthogonal Dimensions, operational security KPIs, evidence confidence model, stakeholder interviews, Top 5 risks, 6 benefit-range recommendations, 3-phase 365-day roadmap). |
| [nist_csf_assessment_report.docx](nist_csf_assessment_report.docx) | Full executive Word report in the same 15-chapter layout as the FinOps and ITSM reports: Executive Summary with Top-10 Q&A and weighting model, Maturity Dashboard (Category heatmap, subcategory self-evaluation, gap summary, journey and trend), a section for each of the 22 Categories, Function Evaluations, Capability vs. Security Performance (Fragile Heroics / Paper Compliance), 5-Dimension Assessment, Evidence Confidence, Stakeholder Interviews, Findings, Top 5 Risks, Recommendations with an impact/effort matrix and traceability, Roadmap with a 12-month modeled scenario, Adoption Playbook, Methodology & Limitations, Glossary, and non-affiliation notices. |
| [nist_csf_assessment_executive_deck.pptx](nist_csf_assessment_executive_deck.pptx) | 26-slide 16:9 executive deck in the FinOps and ITSM deck style (also synced to `../ExecutiveDecks/nist_csf_assessment_executive_deck.pptx`): agenda, KPI cards, Top-10 Q&A, Tier 1–4 overview, Category heatmap, subcategory self-evaluation, journey, trend, weighting, full dashboard, value by recommendation, modeled scenario, Function evaluations, evidence confidence, KPIs vs. capability, 5-Dimension scores and radar, Top 5 Risks, findings, impact/effort matrix, recommendations, roadmap, adoption playbook, next steps and summary. Slides with no captured data are left out. |
| [nist_csf_questionnaire.xlsx](nist_csf_questionnaire.xlsx) | Blank bidirectional multi-tab NIST CSF 2.0 discovery & maturity assessment Excel workbook ready for client intake (Cover, Executive Scorecard with live formulas & chart, Weights & Categories, Function questionnaire tabs with Tier 1–4 dropdowns & conditional formatting, 5-Dimension Diagnostics, optional Subcategory Self-Evaluation, Security KPIs & Risks, Findings, Recommendations, Roadmap, Stakeholder Interviews, Methodology & Rubric, 5-Dimension Rubric & Model, Instructions & Guide, Visual Analytics & Results). |
| [nist_csf_example_populated.xlsx](nist_csf_example_populated.xlsx) | Populated multi-tab Excel workbook synced to `nist_csf_data.json` with live formulas, native charts, and a Visual Analytics & Results tab with the dashboard, heatmap, weighting, value, radar and impact/effort charts. |
| [portfolio_backlog.json](portfolio_backlog.json) / [portfolio_backlog.xlsx](portfolio_backlog.xlsx) | **52-week remediation backlog** (3 phase Epics, 6 Features, 18 Stories) written from `nist_csf_data.json` (`source_artifact: "nist_csf_assessment"`), tracing `R1`–`R5`, `FIND-01`–`FIND-05`, and `REC-01`–`REC-06`, with WSJF scoring and editable USD planning assumptions. |
| [portfolio_backlog_project_plan.xml](portfolio_backlog_project_plan.xml) / [portfolio_backlog_pert_cpm.png](portfolio_backlog_pert_cpm.png) | **MS Project / ProjectLibre schedule** and **PERT/CPM network diagram** exported from `portfolio_backlog.json` via `build_portfolio_backlog_project_plan(...)`. |

## Deterministic Regeneration (Zero LLM)

Regenerate all NIST CSF 2.0 example deliverables (`.docx`, `.pptx`, and blank/populated `.xlsx` workbooks) directly from `nist_csf_data.json` without any API keys:

```bash
uv run --project shared/process_toolkit python scripts/regenerate_artifacts.py --nist-csf-examples
```
