# Vendor-Neutral Enterprise ITSM Maturity Assessment — Example Deliverables

> **Framework & Trademark Notice:** These example deliverables are produced by an independent, MIT-licensed open-source utility structured around vendor-neutral IT Service Management (ITSM) best practices (informed by general service-management principles and ISO/IEC 20000-1 concepts). **ITIL®** is a registered trademark of **PeopleCert / AXELOS Limited**; **ISO®** is a registered trademark of the **International Organization for Standardization (ISO)**. This project and its generated reports, spreadsheets, and slide decks are **not affiliated with, endorsed by, sponsored by, or certified by PeopleCert, AXELOS Limited, or ISO**. All example organizations and metrics (`Meridian Global Services Ltd`) are fictional illustrative fixtures.

## Contents

| File | Description |
| :--- | :--- |
| [itsm_maturity_data.json](itsm_maturity_data.json) | Canonical v2.0 master JSON for the illustrative **Meridian Global Services Ltd** assessment (`assessment_type: "itsm_maturity"`, 4 domains, 24 practices, 5 orthogonal dimensions, separated operational KPIs, evidence confidence model, explicit benchmark attribution, stakeholder interviews, Top 5 risks, 6 benefit-range recommendations, 3-phase roadmap). |
| [itsm_maturity_assessment_report.docx](itsm_maturity_assessment_report.docx) | Full Word assessment report in the same structure as the FinOps report: executive summary with the benefit estimate split by recommendation, six-panel maturity dashboard, a section per practice with a dashboard card per domain, service area evaluations, **Assessment Confidence, Assumptions & Evidence Gaps** (Section 7.0 with confidence rationale, assumptions table, and evidence gaps → projected resulting confidence), findings, recommendations with traceability, roadmap, and playbook. It also covers KPI correlation, 5-dimension scores, interviews, top risks, methodology, and the trademark notice. |
| [itsm_maturity_assessment_executive_deck.pptx](itsm_maturity_assessment_executive_deck.pptx) | 26-slide 16:9 widescreen executive presentation deck (also synced to `../ExecutiveDecks/itsm_maturity_assessment_executive_deck.pptx`) with KPI cards, Maturity Heatmap, Maturity Journey, Confidence & KPI Correlation, **Assessment Confidence, Assumptions & Evidence Gaps**, Top 5 Risks, native 5-Dimension chart, roadmap, and non-endorsement footer on every slide. |
| [itsm_maturity_questionnaire.xlsx](itsm_maturity_questionnaire.xlsx) | Blank 13-tab bidirectional discovery & maturity assessment workbook ready for client intake (separated Capability Maturity vs. Operational KPI tiers, Evidence Quality & Confidence dropdowns, Stakeholder Interviews tab, Observable Evidence rubric, 24-practice Industry Profiles). |
| [itsm_maturity_example_populated.xlsx](itsm_maturity_example_populated.xlsx) | Populated 13-tab Excel workbook synced to `itsm_maturity_data.json` with live formula evaluation, KPI Correlation table, and embedded analytics charts. |
| [portfolio_backlog.json](portfolio_backlog.json) / [portfolio_backlog.xlsx](portfolio_backlog.xlsx) | **180-day ITSM Modernization Backlog** (3 phase Epics, 8 Features, 16 Stories) generated directly from `itsm_maturity_data.json` (`source_artifact: "itsm_maturity_assessment"`) tracing `R1`–`R5`, `FIND-01`–`FIND-05`, and `REC-01`–`REC-06`, with WSJF scoring, vendor-neutral ITSM role rates, and editable USD planning assumptions. |
| [portfolio_backlog_project_plan.xml](portfolio_backlog_project_plan.xml) / [portfolio_backlog_pert_cpm.png](portfolio_backlog_pert_cpm.png) | **MS Project / ProjectLibre MSPDI XML Schedule** (`2027-01-04` to `2027-07-02`, 26 weeks) and companion **PERT/CPM Critical Path Network Diagram** exported from `portfolio_backlog.json` via `build_portfolio_backlog_project_plan(...)`. |

## Deterministic Regeneration (Zero LLM)

Regenerate the core assessment deliverables (`.docx`, `.pptx`, and blank/populated `.xlsx` workbooks) directly from `itsm_maturity_data.json` without any API keys:

```bash
uv run --project shared/process_toolkit python scripts/regenerate_artifacts.py --itsm-maturity-examples
```

*(The companion remediation `portfolio_backlog.*` and `portfolio_backlog_project_plan.xml` / `portfolio_backlog_pert_cpm.png` files are generated via `save_portfolio_backlog(...)` and `build_portfolio_backlog_project_plan(...)`.)*
