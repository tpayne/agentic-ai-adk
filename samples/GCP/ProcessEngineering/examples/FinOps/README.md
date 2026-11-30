# FinOps Assessment Examples (FinOps Framework 2026 & FOCUS 1.1)

This directory contains reference example workbooks and assessment JSON state for Cloud Financial Management (FinOps) assessments, fully aligned with the **FinOps Foundation Framework (2026)** and the **Open Cost & Usage Specification (FOCUS 1.1)**.

## Included Files

| File | Description | Purpose |
|---|---|---|
| `finops_assessment_example_populated.xlsx` | Fully populated multi-cloud enterprise assessment workbook across all 7 domain tabs. | Reference populated sample demonstrating client metric answers, normalized values, autopopulated maturity levels (`Crawl`, `Walk`, `Run`, `N/A`), and conditional formatting. |
| `finops_assessment_sample.xlsx` | Representative sample assessment workbook populated with realistic enterprise cloud and AI workload metrics. | Sample for testing and reviewing scoring calculations and grading logic. |
| `finops_assessment_questionnaire.xlsx` | Blank intake questionnaire with benchmark guidance for AWS, Azure, and GCP. | Distribution workbook provided to clients/interviewees to complete offline before assessment ingestion. |
| `finops_assessment_template.xlsx` | Clean baseline template for generating new assessment workbooks. | Scaffolding template used by `export_finops_assessment_spreadsheet`. |
| `finops_data.json` | Complete target structured assessment JSON state (`schema_version: "2.0.0"`). | Ground truth JSON baseline consumed and updated by `FinOps_Agent`, `FinOps_Consultant_Agent`, and `Update_FinOps_Pipeline`. |

## Executive Presentation Deck (.pptx)

The pipeline automatically generates an executive-ready, 16:9 widescreen PowerPoint slide deck from this directory's `finops_data.json`, designed for C-level leadership (CIO, CTO, CFO, VP Cloud Engineering). See [`../ExecutiveDecks/finops_assessment_executive_deck.pptx`](../ExecutiveDecks/finops_assessment_executive_deck.pptx) (part of the consolidated [executive deck sample gallery](../ExecutiveDecks/README.md)):
- **Slide 1: Executive Cover**: Dark navy background, engagement metadata, framework version, FOCUS alignment badge, and overall maturity indicator.
- **Slide 2: Agenda**: Numbered list of the deck's remaining sections.
- **Slide 3: Executive Summary & Spend Overview**: 4 high-contrast KPI metric cards (Annual Cloud Spend, Maturity Grade, Addressable Savings %, Commitment Coverage), executive takeaway narrative, and 2-column Strengths vs. Vulnerabilities cards.
- **Slide 4: FinOps Foundation Domain Evaluation**: Styled table across 9 framework domains with baseline metrics, FOCUS alignment, and color-coded maturity badges (`Crawl` / `Walk` / `Run`).
- **Slide 5: 5-Lens Capability Maturity Analysis**: Native Microsoft Office clustered column chart comparing Current Score vs. Target Score (out of 20 points) across core enterprise capabilities, with benchmark tier callout cards.
- **Slide 6: 5-Lens Orthogonal Diagnostic Profile**: Native 5-series clustered column chart analyzing the 5 FinOps Foundation lenses (Knowledge, Process, Metrics, Adoption, Automation [0-4 pts]) to isolate systemic bottleneck patterns.
- **Slide 7: Critical Vulnerabilities & Governance Gaps**: Actionable risk cards highlighting high/medium exposure areas, operational findings, and financial blast radius.
- **Slide 8: Prioritized Actionable Recommendations Backlog**: Structured governance backlog table with priority pill badges (`P0-Critical`, `P1-High`, `P2-Medium`), implementation horizon, effort, and business impact.
- **Slide 9: Phased Implementation Roadmap**: 3-horizon timeline cards (0-30 Days Quick Wins, 30-90 Days Foundations, 90-180 Days Scale & Culture) with specific deliverable milestones.
- **Slide 10: Operating Model & 14-Day Immediate Next Steps**: 2-column strategic card layout detailing the hybrid operating model (FinOps CoE + Embedded Champions) and concrete 2-week kickoff actions.
- **Slide 11: Summary, Conclusion & Q&A**: Headline maturity/savings takeaway, key-takeaways recap, and a closing Q&A callout.

## Workbook Architecture

Each questionnaire workbook contains **12 worksheets**:
1. **Overview & Scope**: Organization metadata, cloud provider footprints, annual spend, and assessment boundaries.
2. **Understand Usage & Cost**: Cost allocation keys, tag enforcement mechanisms (SCPs / Azure Policy deny), shared cluster cost attribution, and FOCUS 1.1 EffectiveCost billing normalization.
3. **Quantify Business Value**: Unit economics (cost per transaction/session/order), dynamic 12-month rolling forecasts, and ML anomaly alerting (<8h SLA).
4. **Optimize - Rates & Commit**: Compute commitment coverage (RI / Savings Plans / GCP CUDs), utilization, laddered expiration management, Spot adoption, and Azure Hybrid Benefit (AHB).
5. **Optimize - Workload & Waste**: Automated rightsizing cadences, orphaned volume clean-up, non-prod auto-shutdown, and modern Graviton/ARM compute adoption.
6. **Optimize - Network, Data, AI**: Cross-AZ / cross-region data egress, NAT gateway private endpoint bypass, Slurm / Kubernetes GPU cluster attribution, lakehouse auto-suspend, and GenAI token unit costs.
7. **Manage FinOps Practice**: Operating model (Central CoE + Embedded Champions), certified practitioners (FOCP), PR cost estimation (Infracost), and sustainability carbon tracking.
8. **5-Lens Rubric & Framework**: Official FinOps Foundation reference rubric documenting levels 0-4 for each lens and the complete 22-capability taxonomy across the 4 Framework domains.
9. **5-Lens Assessment**: Official FinOps Foundation capability scoring across 5 orthogonal lenses (Knowledge, Process, Metrics, Adoption, Automation - scored 0 to 4) across all 22 Framework Capabilities and stakeholder target groups (Central FinOps Team, Engineering, Finance, CloudOps / Platform, Product, Executive Leadership, Central IT). Features automated capability maturity scores out of 20 (Crawl 0-7, Walk 8-15, Run 16-20), target comparisons, and relative gap analysis.
10. **Maturity Scorecard & Grading**: Evaluated maturity scoring, composite domain averages (1.0 - 5.0), qualitative ratings (`GOOD`, `NEEDS WORK`, `CRITICAL GAP`), strengths, and priority actions.
11. **Instructions & Framework**: Comprehensive, numbered **Step-by-Step User & Implementation Guide** detailing the entire end-to-end assessment process, dual-track methodology, column-by-column references, and pipeline ingestion.
12. **Visual Analytics & Results** (*The Last Page*): Executive analytics dashboard featuring 4 interactive charts and KPI summary cards:
    - **Chart 1**: Capability Maturity: Current Score vs. Target Score (0-20 pts)
    - **Chart 2**: Capability Relative Gap Analysis (Bottlenecks)
    - **Chart 3**: 5-Lens Orthogonal Profile Across Capabilities (0-4 pts)
    - **Chart 4**: Domain Composite Maturity Scores (1.0 - 5.0 Scale)

## Pipeline Integration

- **Consultant Guidance**: `FinOps_Consultant_Agent` can export questionnaire forms, import completed workbooks, or file update requests via `update_finops_assessment`.
- **Update Synchronization**: The `Update_FinOps_Pipeline` updates `finops_data.json`, regenerates the ISO-styled Word report (`*_FinOps_Assessment.docx`), and synchronizes the Excel questionnaire (`.xlsx`) in lockstep.
