# C2M2 v2.1 Cybersecurity Capability Maturity Assessment — Example Deliverables

> **Framework & Attribution Notice:** These example deliverables are produced by an independent, MIT-licensed open-source utility structured around the **Cybersecurity Capability Maturity Model (C2M2) v2.1**, published by the **U.S. Department of Energy (DOE) Office of Cybersecurity, Energy Security, and Emergency Response (CESER)** in collaboration with **Carnegie Mellon University Software Engineering Institute (CMU SEI)**. This project and its generated reports, spreadsheets, and slide decks are **not affiliated with, endorsed by, sponsored by, or certified by the U.S. DOE, CESER, or CMU SEI**. All example organizations and metrics (`GridCore Energy Systems`) are fictional illustrative fixtures.

## Contents

| File | Description |
| :--- | :--- |
| [c2m2_data.json](c2m2_data.json) | Canonical master JSON for the illustrative **GridCore Energy Systems** assessment (`assessment_type: "c2m2"`, 10 C2M2 Domains, 43 Objectives, MIL0–MIL3 on 0.0–3.0 scale, responses to all 356 practices, 5 Orthogonal Dimensions, operational security KPIs, evidence confidence model, stakeholder interviews, Top 5 risks, 6 benefit-range recommendations, 3-phase 365-day roadmap). |
| [c2m2_assessment_report.docx](c2m2_assessment_report.docx) | Full executive Word report in the same 15-chapter layout as the FinOps and ITSM reports: Executive Summary with Top-10 Q&A and weighting model, Maturity Dashboard (Objective heatmap, Practice Self-Evaluation, gap summary, journey and trend), a section for each of the 43 Objectives, Domain Evaluations, Capability vs. Security Performance (Fragile Heroics / Paper Compliance), 5-Dimension Assessment, Evidence Confidence, Stakeholder Interviews, Findings, Top 5 Risks, Recommendations with an impact/effort matrix and traceability, Roadmap with a 12-month modeled scenario, Adoption Playbook, Methodology & Limitations, Glossary, and non-affiliation notices. |
| [c2m2_assessment_executive_deck.pptx](c2m2_assessment_executive_deck.pptx) | 27-slide 16:9 executive deck in the FinOps and ITSM deck style (also synced to `../ExecutiveDecks/c2m2_assessment_executive_deck.pptx`): agenda, KPI cards, Top-10 Q&A, MIL0–MIL3 overview, Objective heatmap, Practice Self-Evaluation, journey, trend, weighting, full dashboard, value by recommendation, modeled scenario, Domain evaluations, evidence confidence, KPIs vs. capability, 5-Dimension scores and radar, Top 5 Risks, findings, impact/effort matrix, recommendations, roadmap, adoption playbook, next steps and summary. Slides with no captured data are left out. |
| [c2m2_questionnaire.xlsx](c2m2_questionnaire.xlsx) | Blank bidirectional multi-tab C2M2 v2.1 discovery & maturity assessment Excel workbook ready for client intake (Cover, Executive Scorecard with live formulas & chart, Weights & Objectives, domain questionnaire tabs with MIL0–MIL3 dropdowns & conditional formatting, 5-Dimension Diagnostics, Practice Self-Evaluation with all 356 practices, Security KPIs & Risks, Findings, Recommendations, Roadmap, Stakeholder Interviews, Methodology & Rubric, 5-Dimension Rubric & Model, Instructions & Guide, Visual Analytics & Results). |
| [c2m2_example_populated.xlsx](c2m2_example_populated.xlsx) | Populated multi-tab Excel workbook synced to `c2m2_data.json` with live formulas, native charts, and a Visual Analytics & Results tab with the dashboard, heatmap, weighting, value, radar and impact/effort charts. |
| [portfolio_backlog.json](portfolio_backlog.json) / [portfolio_backlog.xlsx](portfolio_backlog.xlsx) | **52-week remediation backlog** (3 phase Epics, 6 Features, 18 Stories) written from `c2m2_data.json` (`source_artifact: "c2m2_assessment"`), tracing `R1`–`R5`, `FIND-01`–`FIND-05`, and `REC-01`–`REC-06`, with WSJF scoring and editable USD planning assumptions. |
| [portfolio_backlog_project_plan.xml](portfolio_backlog_project_plan.xml) / [portfolio_backlog_pert_cpm.png](portfolio_backlog_pert_cpm.png) | **MS Project / ProjectLibre schedule** and **PERT/CPM network diagram** exported from `portfolio_backlog.json` via `build_portfolio_backlog_project_plan(...)`. |

## Deterministic Regeneration (Zero LLM)

Regenerate all C2M2 example deliverables (`.docx`, `.pptx`, and blank/populated `.xlsx` workbooks) directly from `c2m2_data.json` without any API keys:

```bash
uv run --project shared/process_toolkit python scripts/regenerate_artifacts.py --c2m2-examples
```
