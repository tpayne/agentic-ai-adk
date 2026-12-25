# Requirements and Proposal Response Test Samples

These are fictional, text-searchable PDF documents for exercising the
Requirements Summary and Proposal Response workflows. Names, organizations,
dates, and procurement details are invented; the samples are not live tenders
or real supplier credentials.

## Requirements Summary

Each folder is an independent input set. The requirements reader processes
files directly inside the selected folder; do not summarize the parent
`RequirementsManagement` directory, which contains separate scenarios.

- `RequirementsManagement/MetroLink_RFP_Package/` contains a public-sector
  procurement RFP and a clarifications addendum. The addendum explicitly
  changes some requirements and leaves a recovery-point conflict unresolved.
- `RequirementsManagement/Healthcare_Referral_Baseline/` contains a draft
  healthcare interoperability requirements baseline with measurable targets,
  open decisions, and clinical-safety boundaries.

Example request from the ProcessEngineering project directory:

> Read the files in `./examples/TestSamples/RequirementsManagement/MetroLink_RFP_Package` and summarize the requirements. Identify conflicts, priorities, and questions that need clarification.

Repeat with the healthcare folder to test a different sector and document
style.

## Proposal Response

First summarize the MetroLink RFP package and save its requirements summary.
Then use `ResponseToProposal/04_Bidder_Offering_Brief_Harborlight_Digital.pdf`
as source material for the bidder's fictional capabilities. The proposal
response workflow uses the saved requirements summary plus the offering
description supplied in the request; include the relevant facts in that
request rather than relying on the response workflow to ingest the PDF.

Example request:

> Respond to the MetroLink solicitation using the saved requirements summary. Our fictional offering is Harborlight Digital's configurable supplier onboarding portal with resumable applications, configurable review and approval workflows, expiry alerts, audit history, and integration to a finance platform using an API or scheduled encrypted file transfer. We propose deployment in a customer-controlled UK cloud subscription, subject to discovery and architecture review. Discovery, configuration, integration, migration of active supplier records, testing, training, and launch are in scope. Pricing, service targets, certifications, and customer references are not provided; do not invent them. Identify assumptions, exceptions, and the unresolved recovery-point conflict.

The bidder brief deliberately omits prices, certifications, customer
references, and binding service-level commitments so the response can be
checked for unsupported claims.

## FinOps Multi-Asset Assessment Import

`FinOps/Northwind_Cloud_Baseline/` is a fictional multi-asset FinOps assessment
package containing 5 distinct file formats to exercise multi-asset directory
import, cross-file conflict detection, deterministic FOCUS CSV pre-ETL,
questionnaire pre-ETL, and partial-data reporting:

- `01_Baseline_Self_Assessment.docx` — Draft self-assessment claiming `Walk`
  maturity (85% tag allocation, 75% commitment coverage) while explicitly
  marking **Cloud Sustainability** and **AI & Data Platforms** as unassessed.
- `02_FOCUS_1_1_Billing_Export.csv` — Fictional FOCUS 1.1 multi-cloud billing
  export (AWS + GCP, \$1.0M monthly sample) whose actual figures intentionally
  conflict with the self-assessment (67.5% tagged spend vs. claimed 85%, and
  44.0% committed spend vs. claimed 75%).
- `03_Executive_Unit_Economics_Review.pptx` — Executive deck covering unit cost
  per shipped parcel, idle non-prod waste, orphaned EBS volumes, and NAT Gateway
  egress share.
- `04_FinOps_Governance_Notes.md` — Stakeholder notes covering decentralized
  operating model, Finance vs. Engineering cohort divergence, and priority
  recommendations.
- `05_FinOps_Questionnaire_Partial.xlsx` — Partially populated FinOps Foundation
  questionnaire workbook including a 5-Lens Allocation entry with 0/4 Automation.

Example import request from the ProcessEngineering project directory:

> Import the FinOps baseline assessment assets in `./examples/TestSamples/FinOps/Northwind_Cloud_Baseline` into `finops_data.json`. Highlight any discrepancies between the self-assessment and the FOCUS billing export, and leave unassessed domains empty.

## Vendor-Neutral ITSM Maturity Multi-Asset Assessment Import

`ITSM_Maturity/Apex_ServiceDesk_Baseline/` is a fictional multi-asset Vendor-Neutral ITSM Maturity discovery package containing 5 distinct file formats to exercise multi-asset directory import, deterministic CSV ticket/change telemetry extraction, cross-file conflict detection, questionnaire pre-ETL, and partial-data reporting (independent utility; ITIL® is a registered trademark of PeopleCert / AXELOS Limited; ISO® is a registered trademark of ISO; not affiliated with, endorsed by, or certified by PeopleCert, AXELOS Limited, or ISO):

- `01_service_desk_self_assessment.docx` — Management self-assessment claiming 71% FCR and 8% Change Failure Rate, with 5-Dimension ratings showing cohort divergence between Service Desk Leadership and Platform Engineering, while explicitly excluding Continual Improvement & Culture.
- `02_itsm_ticket_and_change_export.csv` — ServiceNow-style ticket & change telemetry export whose empirical metrics deliberately conflict with the management narrative (actual FCR 52.0%, actual Change Failure Rate 20.0%, P1 MTTR 95m, SLA attainment 84.0%, repeat incident rate 24.0%).
- `03_executive_ops_review.pptx` — Executive Q3 operations deck covering \$8.4M annual IT Ops budget, 88,000 tickets/yr, 61% CMDB accuracy, and 19% self-service deflection.
- `04_cab_and_cmdb_notes.md` — Engineering/SRE retrospective notes detailing manual CAB delays and CMDB staleness.
- `05_partial_questionnaire.xlsx` — Partially populated 7-tab ITSM Maturity workbook (subset of the full 12-tab template) covering Service Desk, Incident, Change, and CMDB baselines.

Example import request from the ProcessEngineering project directory:

> Import the ITSM maturity baseline assets in `./examples/TestSamples/ITSM_Maturity/Apex_ServiceDesk_Baseline` into `itsm_maturity_data.json`. Highlight any discrepancies between the self-assessment narrative and the ticket/change CSV telemetry export, and do not fabricate unassessed domains.

## C2M2 v2.1 Cybersecurity Multi-Asset Assessment Import

`C2M2/GridCore_Energy_Baseline/` is a fictional multi-asset C2M2 v2.1 discovery package (5 formats: `.docx`, `.csv`, `.pptx`, `.md`, two partial `.xlsx`) for `GridCore Energy Systems` featuring an intentional discrepancy between claimed patch SLA/MFA (88% / 94%) in the narrative/deck and empirical CSV telemetry (50% / 70%), plus unassessed domains. `05_partial_questionnaire.xlsx` uses the earlier 23-objective layout and must be converted by name. `06_practice_self_evaluation.xlsx` answers three individual practices, too few to settle an objective, so they must be saved without giving it a score (independent MIT-licensed utility; not affiliated with or endorsed by U.S. DOE, CESER, or CMU SEI).

> Import the C2M2 baseline assets in `./examples/TestSamples/C2M2/GridCore_Energy_Baseline` into `c2m2_data.json`. Highlight any discrepancies between the self-assessment narrative and the security telemetry CSV export, and do not fabricate unassessed domains.

## NIST CSF 2.0 Cybersecurity Multi-Asset Assessment Import

`NIST_CSF/Northstar_Financial_Baseline/` is a fictional multi-asset NIST CSF 2.0 discovery package (5 formats: `.docx`, `.csv`, `.pptx`, `.md`, two partial `.xlsx`) for `Northstar Financial Group` featuring an intentional discrepancy between claimed patch SLA/MFA (91% / 96%) and empirical CSV telemetry (60% / 80%), plus unassessed functions. `06_subcategory_self_evaluation.xlsx` answers three `GV.OC` subcategories, too few to settle the 5-subcategory category, so they must be saved without giving `GV.OC` a score (independent MIT-licensed utility; not affiliated with or endorsed by NIST).

> Import the NIST CSF 2.0 baseline assets in `./examples/TestSamples/NIST_CSF/Northstar_Financial_Baseline` into `nist_csf_data.json`. Highlight any discrepancies between the self-assessment narrative and the security telemetry CSV export, and do not fabricate unassessed functions.
