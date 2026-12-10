# Vendor-Neutral Enterprise ITSM Maturity Assessment — Example Deliverables

> **Framework & Trademark Notice:** These example deliverables are produced by an independent, MIT-licensed open-source utility structured around vendor-neutral IT Service Management (ITSM) best practices (informed by general service-management principles and ISO/IEC 20000-1 concepts). **ITIL®** is a registered trademark of **PeopleCert / AXELOS Limited**; **ISO®** is a registered trademark of the **International Organization for Standardization (ISO)**. This project and its generated reports, spreadsheets, and slide decks are **not affiliated with, endorsed by, sponsored by, or certified by PeopleCert, AXELOS Limited, or ISO**. All example organizations and metrics (`Meridian Global Services Ltd`) are fictional illustrative fixtures.

## Contents

| File | Description |
| :--- | :--- |
| [itsm_maturity_data.json](itsm_maturity_data.json) | Canonical v2.0 master JSON for the illustrative **Meridian Global Services Ltd** assessment (`assessment_type: "itsm_maturity"`, 4 domains, 24 practices, 5 orthogonal dimensions, separated operational KPIs, evidence confidence model, explicit benchmark attribution, stakeholder interviews, Top 5 risks, 6 benefit-range recommendations, 3-phase roadmap). |
| [itsm_maturity_assessment_report.docx](itsm_maturity_assessment_report.docx) | Full structured enterprise Word assessment report with Observable Evidence anchors, Benchmark Attribution, Practice Maturity Heatmap, 3-Horizon Maturity Journey, Top 5 Risks, Capability-vs-KPI Correlation, Assessment Confidence Summary, Stakeholder Interviews, Benefit-Range Waterfall, and trademark disclosure. |
| [itsm_maturity_assessment_executive_deck.pptx](itsm_maturity_assessment_executive_deck.pptx) | 16:9 widescreen executive presentation deck (also synced to `../ExecutiveDecks/itsm_maturity_assessment_executive_deck.pptx`) with KPI cards, Maturity Heatmap, Maturity Journey, Confidence & KPI Correlation, Top 5 Risks, native 5-Dimension chart, roadmap, and non-endorsement footer on every slide. |
| [itsm_maturity_questionnaire.xlsx](itsm_maturity_questionnaire.xlsx) | Blank 13-tab bidirectional discovery & maturity assessment workbook ready for client intake (separated Capability Maturity vs. Operational KPI tiers, Evidence Quality & Confidence dropdowns, Stakeholder Interviews tab, Observable Evidence rubric, 24-practice Industry Profiles). |
| [itsm_maturity_example_populated.xlsx](itsm_maturity_example_populated.xlsx) | Populated 13-tab Excel workbook synced to `itsm_maturity_data.json` with live formula evaluation, KPI Correlation table, and embedded analytics charts. |

## Deterministic Regeneration (Zero LLM)

Regenerate every file in this directory directly from `itsm_maturity_data.json` without any API keys:

```bash
uv run --directory shared/process_toolkit python ../../scripts/regenerate_artifacts.py --itsm-maturity-examples
```
