# Vendor-Neutral Enterprise ITSM Maturity Assessment — Example Deliverables

> **Framework & Trademark Notice:** These example deliverables are produced by an independent, MIT-licensed open-source utility structured around vendor-neutral IT Service Management (ITSM) best practices (informed by general service-management principles and ISO/IEC 20000-1 concepts). **ITIL®** is a registered trademark of **PeopleCert / AXELOS Limited**; **ISO®** is a registered trademark of the **International Organization for Standardization (ISO)**. This project and its generated reports, spreadsheets, and slide decks are **not affiliated with, endorsed by, sponsored by, or certified by PeopleCert, AXELOS Limited, or ISO**. All example organizations and metrics (`Meridian Global Services Ltd`) are fictional illustrative fixtures.

## Contents

| File | Description |
| :--- | :--- |
| [itsm_maturity_data.json](itsm_maturity_data.json) | Canonical master JSON for the illustrative **Meridian Global Services Ltd** assessment (`assessment_type: "itsm_maturity"`, 4 domains, 20 practices, 5 orthogonal dimensions, 4 findings, 6 prioritized recommendations, 3-phase roadmap). |
| [itsm_maturity_assessment_report.docx](itsm_maturity_assessment_report.docx) | Full structured enterprise Word assessment report with embedded high-resolution charts (4-Domain Map, Maturity Gauges, Weighting Model, 20-Practice Dashboard, Operational Efficiency Waterfall, 5-Dimension Radar, Impact vs. Effort Matrix, 3-Stage Adoption Playbook) and trademark disclosure. |
| [itsm_maturity_assessment_executive_deck.pptx](itsm_maturity_assessment_executive_deck.pptx) | 16:9 widescreen executive presentation deck (also synced to `../ExecutiveDecks/itsm_maturity_assessment_executive_deck.pptx`) with KPI cards, native PowerPoint 5-Dimension chart, embedded analytics, roadmap, and non-endorsement footer on every slide. |
| [itsm_maturity_questionnaire.xlsx](itsm_maturity_questionnaire.xlsx) | Blank 12-tab bidirectional discovery & maturity assessment workbook ready for client intake (with dropdown validation, live Excel formulas, configurable Practice Weights, and 5-Dimension scoring rubric). |
| [itsm_maturity_example_populated.xlsx](itsm_maturity_example_populated.xlsx) | Populated 12-tab Excel workbook synced to `itsm_maturity_data.json` with live formula evaluation and embedded analytics charts. |

## Deterministic Regeneration (Zero LLM)

Regenerate every file in this directory directly from `itsm_maturity_data.json` without any API keys:

```bash
uv run --directory shared/process_toolkit python ../../scripts/regenerate_artifacts.py --itsm-maturity-examples
```
