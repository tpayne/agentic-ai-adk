# NIST CSF 2.0 Cybersecurity Assessment — Example Deliverables

> **Framework & Attribution Notice:** These example deliverables are produced by an independent, MIT-licensed open-source utility structured around the **NIST Cybersecurity Framework (CSF) 2.0 (NIST CSWP 29)**, published by the **National Institute of Standards and Technology (NIST)**, U.S. Department of Commerce. This project and its generated reports, spreadsheets, and slide decks are **not affiliated with, endorsed by, sponsored by, or certified by NIST or the U.S. Department of Commerce**. All example organizations and metrics (`Northstar Financial Group`) are fictional illustrative fixtures.

## Contents

| File | Description |
| :--- | :--- |
| [nist_csf_data.json](nist_csf_data.json) | Canonical master JSON for the illustrative **Northstar Financial Group** assessment (`assessment_type: "nist_csf"`, 6 Core Functions `GV`/`ID`/`PR`/`DE`/`RS`/`RC`, all 22 official Categories `GV.OC`–`RC.CO`, Implementation Tiers 1–4 on 1.0–4.0 scale, 5 Orthogonal Dimensions, operational security KPIs, evidence confidence model, stakeholder interviews, Top 5 risks, 6 benefit-range recommendations, 3-phase 365-day roadmap). |
| [nist_csf_assessment_report.docx](nist_csf_assessment_report.docx) | Full executive Word assessment report: Executive Summary, gross/unvalidated benefit table, Top-10 executive Q&A, Maturity Dashboard & Category Heatmap, 6 Core Function evaluation cards, Security KPI Correlation (including Fragile Heroics / Paper Compliance detection), 5-Dimension Diagnostics, Findings, Top 5 Risks, Recommendations & Traceability, Roadmap, Methodology, Glossary, and NIST non-affiliation notices. |
| [nist_csf_assessment_executive_deck.pptx](nist_csf_assessment_executive_deck.pptx) | 16:9 widescreen executive presentation deck (also synced to `../ExecutiveDecks/nist_csf_assessment_executive_deck.pptx`) with KPI cards, Tier 1–4 overview charts, Category Heatmap, 5-Dimension radar, Top 5 Risks, Roadmap, and non-endorsement footer. |
| [nist_csf_questionnaire.xlsx](nist_csf_questionnaire.xlsx) | Blank bidirectional multi-tab NIST CSF 2.0 discovery & maturity assessment Excel workbook ready for client intake (Cover, Executive Scorecard with live formulas & chart, Weights & Categories, Function questionnaire tabs with Tier 1–4 dropdowns & conditional formatting, 5-Dimension Diagnostics, Security KPIs & Risks, Findings, Recommendations, Roadmap, Stakeholder Interviews, Methodology & Rubric). |
| [nist_csf_example_populated.xlsx](nist_csf_example_populated.xlsx) | Populated multi-tab Excel workbook synced to `nist_csf_data.json` with live formula evaluation and embedded charts. |
| [portfolio_backlog.json](portfolio_backlog.json) / [portfolio_backlog.xlsx](portfolio_backlog.xlsx) | **52-week remediation backlog** (3 phase Epics, 6 Features, 18 Stories) written from `nist_csf_data.json` (`source_artifact: "nist_csf_assessment"`), tracing `R1`–`R5`, `FIND-01`–`FIND-05`, and `REC-01`–`REC-06`, with WSJF scoring and editable USD planning assumptions. |
| [portfolio_backlog_project_plan.xml](portfolio_backlog_project_plan.xml) / [portfolio_backlog_pert_cpm.png](portfolio_backlog_pert_cpm.png) | **MS Project / ProjectLibre schedule** and **PERT/CPM network diagram** exported from `portfolio_backlog.json` via `build_portfolio_backlog_project_plan(...)`. |

## Deterministic Regeneration (Zero LLM)

Regenerate all NIST CSF 2.0 example deliverables (`.docx`, `.pptx`, and blank/populated `.xlsx` workbooks) directly from `nist_csf_data.json` without any API keys:

```bash
uv run --project shared/process_toolkit python scripts/regenerate_artifacts.py --nist-csf-examples
```
