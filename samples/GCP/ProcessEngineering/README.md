# ADK Business Process Architect

This multi-agent suite (built on the Google Agent Development Kit) turns a rough, plain-language brief into a fully designed, tested, and documented business process, or a full architectural design document (HLD/LLD/Combined), complete with a professional, ISO-aligned Word document and diagrams. Built for architects, consultants, and engineering leads who need defensible, standards-aligned documentation fast, without hand-crafting it themselves.

Under the hood, a pipeline of specialized agents hands work off in sequence — one analyzes your requirements, one drafts the process or design, one audits it for compliance, one simulates it for bottlenecks or risks — looping back for revisions automatically until the output passes every check, then a final agent renders the Word document and diagrams.

It is built on Google ADK — using native ADK Gemini routing for bare Gemini models (such as `gemini-3.8-flash` via Vertex AI or the Gemini Developer API) and `LiteLlm` for prefixed providers (`anthropic/...`, `openai/...`, `bedrock/...`, `ollama_chat/...`, `openrouter/...`). Core document generation, diagram layout, simulation, and assessment analytics are routed through `shared/process_interface`, which runs in-process (`local`) by default or over HTTP against the standalone MCP server (`PROCESS_TOOLKIT_MODE=mcp`) — see [TECHNICAL_NOTES.md](TECHNICAL_NOTES.md) for configuration details.

---

## ✨ What it does

- Turns a plain-language brief into a fully designed, reviewed, and documented **business process**.
- Does the same for **architecture design documents** (High-Level, Low-Level, or Combined design — always rendered as separate `*_HLD.docx` and `*_LLD.docx` files when both layers are produced).
- Generates and refines **cloud architecture diagrams** (AWS/Azure/GCP) from a design document, including natural-language edits (e.g. "add a WAF in front of the load balancer").
- Answers questions, runs **"what-if" scenarios**, and **simulates** resilience/scalability/security/latency against an existing process, design, or diagram.
- Runs an **adversarial attack-path simulation** against a cloud architecture diagram, estimates its **monthly cost** with optimization suggestions (preferring live AWS/Azure/GCP catalog pricing with heuristic fallback), and generates parser-validated **Infrastructure-as-Code** (`CloudArch_IaC_Pipeline`: Terraform, CloudFormation, ARM/Bicep, Pulumi, or AWS CDK) packaged as a downloadable `.zip`.
- **Imports** an already-existing process/design document from a folder of files — including Visio diagrams (`.vsdx`/`.vsdm`) and **images** (`.png`/`.jpg`/`.jpeg`/`.gif`/`.webp`/`.bmp`/`.tif`/`.tiff` — diagrams, flowcharts, swimlane charts, wireframes via multimodal vision interpretation with Tesseract OCR fallback) — or **translates an image directly** into a structured process (`process_data.json`), requirements summary (`requirements_summary.json`), or cloud architecture diagram (`cloudarch_drawio.xml`).
- **Exports** a process/design flow diagram, or the cloud architecture diagram, as a real Visio (`.vsdx`) file, on demand only.
- **Drafts a formal Response to Proposal/RFP** against a saved (or self-analyzed) requirements summary, and **generates a traceable test specification** — test cases with coverage-gap analysis — validating whichever of the saved requirements, design, and cloud architecture currently exist.
- **Generates an Enterprise Agile Portfolio Backlog** from the saved design, saved requirements summary, **or** a saved FinOps, ITSM Maturity, C2M2, or NIST CSF 2.0 remediation assessment — with traceable epics/features/stories, WSJF scoring, and a 4-tab template-based Excel workbook (`portfolio_backlog.xlsx`) with editable USD costing assumptions.
- **Exports Microsoft Project / ProjectLibre project plans (MSPDI XML) and companion PERT/CPM network diagrams** from a saved portfolio backlog or proposal response, audited for timescale compliance, concurrency, calendars/holidays, and resourcing.
- **Generates Enterprise Architecture artifacts loosely aligned with general Architecture Development Method (ADM) Phase A–G concepts** (an Architecture Vision Document and an Architecture Definition Document) from the saved design or requirements summary, audited by a lightweight governance review — with consultant Q&A, "what-if" scenario testing, and explicit update/regeneration support. Deliberately scoped to ADM Phases A through G plus a bounded principles set; Phase H (Architecture Change Management) and full capability-maturity assessment are out of scope. *(Independent open-source utility; not affiliated with, endorsed by, or certified by The Open Group.)*
- **Generates a best-of-breed ITSM process document** (incident/problem/change management, request fulfillment, SLAs, a light CMDB, and RACI governance) authored fresh from your own brief or a folder of existing ITSM material, audited by compliance and structural risk/coverage review — with import, consultant Q&A, quality review, "what-if" scenario testing, and explicit update/regeneration support. Deliberately scoped to the "core five" ITIL practices plus governance; Capacity/Availability Management, Continual Service Improvement, Financial Management for IT, Release/Deployment detail, and Knowledge Management are out of scope.
- **Performs an end-to-end FinOps Assessment & Cost Optimization Plan** aligned with the FinOps Foundation Framework (4 Domains × 22 Capabilities, 5-Lens diagnostic, Crawl/Walk/Run scoring, 4 weighting presets) — featuring interview question kits, guided turn-by-turn self-assessment, multi-asset ETL import, saved longitudinal baselines, deterministic 12-month sequential-netting savings simulation, peer review for quality and financial reconciliation, and synchronized Word report (`.docx`), executive deck (`.pptx`), and 14-tab Excel workbook (`finops_assessment_questionnaire.xlsx`).
- **Performs a vendor-neutral Enterprise ITSM Maturity Assessment** (4 Domains × 24 Practices, 5 Orthogonal Dimensions, 7 weighting presets [6 industry profiles + `equal`], Fragile Heroics detection) — featuring discovery interview kits, guided turn-by-turn self-assessment, multi-asset ETL import, saved baselines, deterministic 12-month operational efficiency simulation, and synchronized 15-chapter Word report (`.docx`), executive deck (`.pptx`), and 13-tab Excel workbook (`itsm_maturity_questionnaire.xlsx`). *(Independent utility; not affiliated with, endorsed by, or certified by PeopleCert, AXELOS Limited, or ISO.)*
- **Performs end-to-end Cybersecurity Maturity Assessments aligned with C2M2 v2.1 and NIST CSF 2.0**:
  - **C2M2 v2.1** (10 Domains, 43 Objectives, optional 356-practice self-evaluation, MIL0–MIL3 0.0–3.0 scale, 5 Orthogonal Dimensions, separated security KPIs, Fragile Heroics / Paper Compliance detection, 7 weighting presets [6 industry profiles + `equal`], multi-asset ETL, guided turn-by-turn self-assessment, saved baselines, 12-month risk-reduction simulation, and synchronized 15-chapter `.docx`, 16:9 `.pptx`, and 17–18 tab `c2m2_questionnaire.xlsx`). *(Independent MIT-licensed utility; not affiliated with, endorsed by, or certified by U.S. DOE, CESER, or CMU SEI.)*
  - **NIST CSF 2.0** (6 Core Functions, 22 Categories `GV.OC`–`RC.CO`, optional 106-subcategory self-evaluation, Implementation Tiers 1–4 on 1.0–4.0 scale, 5 Orthogonal Dimensions, separated security KPIs, Fragile Heroics / Paper Compliance detection, 7 weighting presets [6 industry profiles + `equal`], multi-asset ETL, guided turn-by-turn self-assessment, saved baselines, 12-month risk-reduction simulation, and synchronized 15-chapter `.docx`, 16:9 `.pptx`, and 17–18 tab `nist_csf_questionnaire.xlsx`). *(Independent MIT-licensed utility; not affiliated with, endorsed by, or certified by NIST.)*
- **Renders rich inline chat charts, diagrams, and live session artifact embeds** in the companion browser WebClient, exposes an **Agent Discovery API** (`/.well-known/agent.json`, 70 Agent Cards, 11 Workflow Definitions, 21 Artifact Contracts), and supports **optional SSO (Google/Microsoft/OIDC) & GDPR/CCPA data export/erasure** when run as a detached web service.

---

## 🕸️ Agent Networks

This suite is built from a set of ADK agent pipelines — **74 direct sub-agents** (plus `clear_pipeline_lock` and `download_artifact` tools) routed automatically by the top-level `Process_Architect_Orchestrator`. The table below covers every top-level entry point (full detail, including every internal loop/sequence wrapper, is in [Agent inventory](TECHNICAL_NOTES.md#agent-inventory)):

| Pipeline / Agent | What it is | What it does | Sub-agents it uses |
| :--- | :--- | :--- | :--- |
| `Process_Architect_Orchestrator` | Top-level router | Routes a request to whichever pipeline/agent below fits it, plus direct `download_artifact` and `clear_pipeline_lock` tools. | All 74 pipelines/agents in this table |
| `Full_Design_Pipeline` | Creation pipeline | Analyzes requirements, designs, compliance-reviews, and simulates a new business process until it passes, then expands subprocesses and renders the final document. | `Analysis_Agent`, `Design_Agent`, `Compliance_Agent`, `Simulation_Optimization_Agent`, `Subprocess_Generator_Agent`, `Document_Generation_Agent` |
| `Update_Design_Pipeline` | Update pipeline | Same generate/review loop, applied as a delta against an existing process. | `Process_Update_Analyst`, `Design_Agent`, `Compliance_Agent`, `Simulation_Optimization_Agent`, `Subprocess_Generator_Agent`, `Document_Generation_Agent` |
| `Consultant_Agent` | Consultant | Answers questions about an existing business process. | — |
| `Scenario_Tester` | Scenario tester | Tests "what-if" scenarios against an existing process. | — |
| `Simulation_Optimization_Query_Agent` | Simulation query | Answers questions about an existing process's cycle-time simulation results. | — |
| `Process_Import_Agent` | Import | Imports an already-existing business process document, SOP, or JPG/PNG diagram/flowchart directly into `process_data.json` via text parsing or multimodal vision interpretation. | — |
| `Full_Design_Doc_Pipeline` | Creation pipeline | Analyzes requirements, designs (HLD+LLD), compliance-reviews, and simulates a new design document, then renders the final document. | `Design_Doc_Analysis_Agent`, `Design_Doc_HLD_Agent`, `Design_Doc_LLD_Agent`, `Design_Doc_Compliance_Agent`, `Design_Architecture_Simulation_Agent`, `Document_Generation_Agent` |
| `Update_Design_Doc_Pipeline` | Update pipeline | Same generate/review loop, applied as a delta against an existing design document. | `Design_Doc_Update_Analyst`, `Design_Doc_HLD_Agent`, `Design_Doc_LLD_Agent`, `Design_Doc_Compliance_Agent`, `Design_Architecture_Simulation_Agent`, `Document_Generation_Agent` |
| `Design_Consultant_Agent` | Consultant | Answers questions about an existing design document, with license to bring in outside best practice. | — |
| `Design_Scenario_Tester` | Scenario tester | Tests "what-if" scenarios against an existing design document. | — |
| `Design_Architecture_Simulation_Query_Agent` | Simulation query | Runs the composite resilience/scalability/security/latency simulation over an existing design document. | — |
| `Design_Import_Agent` | Import | Imports an already-existing design document (HLD/LLD/Combined) directly into `design_data.json`. | — |
| `CloudArch_Pipeline` | Creation/refinement pipeline | Generates, refines, and reviews a cloud architecture diagram until it's approved; also applies natural-language edits to an existing one. | `CloudArch_Agent`, `CloudArch_Reviewer_Agent` |
| `CloudArch_Consultant_Agent` | Consultant | Answers questions about an existing cloud architecture diagram. | — |
| `CloudArch_Import_Agent` | Import | Restores an already-existing cloud architecture diagram (a drawio/mxGraph XML export) verbatim as the active diagram — no re-interpretation. | — |
| `CloudArch_Simulation_Query_Agent` | Simulation query | Runs a resilience/scalability/latency simulation over an existing diagram. | — |
| `CloudArch_Attack_Simulation_Query_Agent` | Attack simulation | Runs an adversarial attack-path simulation over an existing diagram. Analysis-only. | — |
| `CloudArch_FinOps_Agent` | Cost estimator | Estimates monthly cost and recommends optimizations for an existing diagram. | — |
| `CloudArch_IaC_Pipeline` | IaC generation pipeline | Generates validated Infrastructure-as-Code (Terraform/CloudFormation/ARM-Bicep/Pulumi/CDK) implementing an existing diagram, then zips it for download. | `CloudArch_IaC_Agent`, `CloudArch_IaC_Validator_Agent`, `CloudArch_IaC_Zip_Agent` |
| `Requirements_Summary_Agent` | Requirements summarizer | Reads a directory of files and saves a structured, traceable requirements summary. | `Requirements_Chunk_Extractor_Agent` |
| `Requirements_Consultant_Agent` | Requirements consultant | Answers questions about the saved requirements summary. | — |
| `Requirements_Reviewer_Agent` | Requirements reviewer | Audits the saved requirements summary for quality (SRS/ISO-29148 criteria); fixes only when explicitly asked. | — |
| `Requirements_Simulation_Query_Agent` | Requirements simulation query | Runs a fresh completeness/gap analysis against the saved requirements summary. | — |
| `Requirements_Doc_Pipeline` | Creation pipeline | Synthesizes a brand-new requirements register from a description (or files) and renders the requirements document. | `Requirements_Synthesis_Agent`, `Doc_Creation_Agent` |
| `Proposal_Response_Pipeline` | Creation pipeline | Drafts a formal Response to Proposal against a saved (or self-analyzed) requirements summary and renders the document. | `Ensure_Requirements_Summary_Agent`, `Proposal_Response_Agent`, `Doc_Creation_Agent` |
| `Proposal_Response_Consultant_Agent` | Proposal response consultant | Answers questions about the saved proposal response. | — |
| `Proposal_Response_Reviewer_Agent` | Proposal response reviewer | Audits the saved proposal response for honesty/substance; fixes only when explicitly asked. | — |
| `Test_Specification_Pipeline` | Test specification generator | Reads whichever of the saved requirements/design/cloud architecture exist (self-extracting the requirements summary from a named directory first, if none is saved yet), generates a traceable test specification with coverage-gap analysis, and renders the final document. | `Ensure_Requirements_Summary_Agent`, `Test_Specification_Agent`, `Test_Case_Chunk_Generator_Agent`, `Doc_Creation_Agent` |
| `Portfolio_Backlog_Pipeline` | Enterprise Agile Portfolio Backlog generator/updater | Creates a backlog from saved design, requirements, or FinOps / ITSM Maturity / C2M2 / NIST CSF 2.0 assessments, or applies explicit user-requested changes to the saved backlog JSON and regenerates its 4-tab Excel workbook. | `Portfolio_Backlog_Agent`, `Portfolio_Backlog_Reviewer_Agent` |
| `Portfolio_Backlog_Consultant_Agent` | Portfolio backlog consultant | Answers questions about an existing portfolio backlog, or general agile/SAFe backlog-planning questions. | — |
| `Portfolio_Backlog_Reviewer_Agent` | Portfolio backlog reviewer | Audits the saved portfolio backlog for WBS breakdown realism, non-duplication, acceptance criteria rigor, and goal satisfaction. | — |
| `Project_Plan_Pipeline` | Project plan export & review pipeline | Exports an illustrative Microsoft Project (MSPDI XML) project plan and companion PERT/CPM chart from a saved portfolio backlog or proposal response and runs an automated review loop. | `Project_Plan_Export_Agent`, `Project_Plan_Reviewer_Agent` |
| `Project_Plan_Export_Agent` | Standalone project plan exporter | Directly exports an MSPDI XML project plan and companion PERT/CPM PNG from a saved portfolio backlog or proposal response without running the full review loop. | — |
| `Project_Plan_Reviewer_Agent` | Project plan reviewer | Audits the exported project plan for timescale compliance, concurrency, calendar/holidays, resourcing, and goal alignment. | — |
| `EA_Pipeline` | Enterprise Architecture artifact generator/updater | Builds or updates an Enterprise Architecture artifact set (loosely aligned with general ADM Phase A–G concepts) from saved design/requirements, audited by a lightweight governance review, then renders the Architecture Vision and/or Architecture Definition documents plus companion `.pptx`. | `EA_Architect_Agent`, `EA_Governance_Agent`, `EA_Doc_Creation` |
| `EA_Consultant_Agent` | Enterprise Architecture consultant | Answers general Enterprise Architecture / ADM questions or questions about the saved Enterprise Architecture artifact set. | — |
| `EA_Scenario_Tester` | Scenario tester | Tests "what-if" scenarios against an existing Enterprise Architecture artifact set, tracing its real traceability/dependency links. | — |
| `Full_ITSM_Pipeline` | Creation pipeline | Analyzes requirements, builds the ITSM process document, compliance-reviews, and runs a structural risk/coverage analysis until it passes, then renders the final Word document and companion `.pptx`. | `ITSM_Analysis_Agent`, `ITSM_Agent`, `ITSM_Compliance_Agent`, `ITSM_Simulation_Agent`, `ITSM_Doc_Creation` |
| `Update_ITSM_Pipeline` | Update pipeline | Same generate/review loop, applied as a delta against an existing ITSM process document. | `ITSM_Update_Analyst`, `ITSM_Agent`, `ITSM_Compliance_Agent`, `ITSM_Simulation_Agent`, `ITSM_Update_Doc_Creation` |
| `ITSM_Import_Agent` | Import | Imports an already-existing ITSM process document (runbooks, incident/change/problem procedures, SLAs, a CMDB export) directly into `itsm_data.json`. | — |
| `ITSM_Consultant_Agent` | Consultant | Answers questions about an existing ITSM process document. | — |
| `ITSM_Reviewer_Agent` | Reviewer | Audits the saved ITSM process document for quality (vague RACI entries, missing SLA targets, unverifiable escalation paths); fixes only when explicitly asked. | — |
| `ITSM_Scenario_Tester` | Scenario tester | Tests "what-if" scenarios against an existing ITSM process document, tracing its real RACI/escalation/CI dependency links. | — |
| `ITSM_Simulation_Query_Agent` | Simulation query | Runs the structural risk/coverage analysis over an existing ITSM process document and explains bottlenecks/coverage gaps. | — |
| `Full_FinOps_Pipeline` | Creation pipeline | Conducts an end-to-end FinOps Foundation 2026 maturity and optimization assessment (4 domains, 22 capabilities, 5-Lens diagnostic), audited for financial reconciliation and consistency, producing a Word report, executive deck, and 14-tab Excel workbook. | `FinOps_Analysis_Agent`, `FinOps_Agent`, `FinOps_Reviewer_Agent`, `FinOps_Doc_Creation`, `FinOps_Spreadsheet_Export_Agent` |
| `Update_FinOps_Pipeline` | Update pipeline | Applies delta updates against an existing FinOps assessment (rates, commitments, spend, weights) and regenerates the Word report, executive deck, and 14-tab Excel workbook in lockstep. | `FinOps_Update_Analyst`, `FinOps_Agent`, `FinOps_Reviewer_Agent`, `FinOps_Update_Doc_Creation`, `FinOps_Spreadsheet_Export_Agent` |
| `FinOps_Import_Agent` | Import & ETL | Ingests a directory of billing files, FOCUS CSV exports, spreadsheets, or architecture notes with map-reduce chunk extraction into `finops_data.json`. | `FinOps_Chunk_Extractor_Agent` |
| `FinOps_Consultant_Agent` | Consultant & objective rater | Crafts practical client interview prep & blind validation kits, drives turn-by-turn guided self-assessments, suggests objective Crawl/Walk/Run ratings from partial data or raw notes, diagnoses missing fields, explains 5-Lens bottlenecks, manages baselines, runs consistency checks, exports/imports 14-tab Excel workbooks, and builds `.pptx` decks. | — |
| `FinOps_Reviewer_Agent` | Reviewer | Audits the saved FinOps assessment for framework alignment, financial reconciliation, benefit-type separation, overlapping compute savings, evidence confidence, and narrative consistency; fixes only when explicitly requested. | — |
| `FinOps_Simulation_Query_Agent` | Simulator | Runs deterministic 12-month FinOps savings simulations with sequential netting (workload waste recapture first, then commitment coverage gap to 80%). | — |
| `Full_ITSM_Maturity_Pipeline` | Creation pipeline | Conducts an end-to-end vendor-neutral Enterprise ITSM Maturity Assessment (4 domains, 24 practices, 5 orthogonal dimensions; independent, not affiliated with or endorsed by PeopleCert, AXELOS Limited, or ISO) and generates a 15-chapter Word report, executive deck, and 13-tab Excel workbook. | `ITSM_Maturity_Analysis_Agent`, `ITSM_Maturity_Agent`, `ITSM_Maturity_Reviewer_Agent`, `ITSM_Maturity_Doc_Creation`, `ITSM_Maturity_Spreadsheet_Export_Agent` |
| `Update_ITSM_Maturity_Pipeline` | Update pipeline | Applies delta updates (FCR, MTTR, CFR, CMDB accuracy, practice weights, scope filtering) to an existing ITSM maturity assessment and regenerates Word report, executive deck, and 13-tab Excel workbook in lockstep. | `ITSM_Maturity_Update_Analyst`, `ITSM_Maturity_Agent`, `ITSM_Maturity_Reviewer_Agent`, `ITSM_Maturity_Update_Doc_Creation`, `ITSM_Maturity_Spreadsheet_Export_Agent` |
| `ITSM_Maturity_Import_Agent` | Import & ETL | Ingests heterogeneous ITSM discovery assets (ticket/change CSV logs, 13-tab Excel questionnaires, decks, docs) with map-reduce chunk extraction into `itsm_maturity_data.json`. | `ITSM_Maturity_Chunk_Extractor_Agent` |
| `ITSM_Maturity_Consultant_Agent` | Consultant & objective rater | Crafts practical discovery interview kits, drives turn-by-turn guided self-assessments, suggests objective Initial-to-Optimizing ratings with Fragile Heroics detection, diagnoses missing fields, explains 5-Dimension bottlenecks, manages baselines, applies 7 weighting presets & scope filtering, exports/imports 13-tab Excel workbooks, and builds `.pptx` decks. | — |
| `ITSM_Maturity_Reviewer_Agent` | Reviewer | Audits the saved ITSM maturity assessment for 5-dimension derived scoring integrity across 24 practices, evidence rigor, deterministic consistency, and vendor-neutral trademark compliance; fixes only when explicitly requested. | — |
| `ITSM_Maturity_Simulation_Query_Agent` | Simulator | Runs deterministic 12-month operational efficiency simulations (Self-Service Deflection, FCR/KCS Shift-Left, Problem Repeat Reduction, CFR Reduction) from captured baseline metrics. | — |
| `Full_C2M2_Pipeline` | Creation pipeline | Conducts an end-to-end **C2M2 v2.1** cybersecurity maturity assessment (10 Domains, 43 Objectives, optional 356-practice self-evaluation, MIL0–MIL3 on 0.0–3.0 scale, 5 orthogonal dimensions; independent utility not affiliated with or endorsed by U.S. DOE, CESER, or CMU SEI) and generates 15-chapter Word report, executive deck, and 17–18 tab Excel workbook. | `C2M2_Analysis_Agent`, `C2M2_Agent`, `C2M2_Reviewer_Agent`, `C2M2_Doc_Creation`, `C2M2_Spreadsheet_Export_Agent` |
| `Update_C2M2_Pipeline` | Update pipeline | Applies delta updates (security KPIs, MIL scores, practice self-evaluation, weighting presets, scope filtering) to an existing C2M2 assessment and regenerates Word report, deck, and Excel workbook in lockstep. | `C2M2_Update_Analyst`, `C2M2_Agent`, `C2M2_Reviewer_Agent`, `C2M2_Update_Doc_Creation`, `C2M2_Spreadsheet_Export_Agent` |
| `C2M2_Import_Agent` | Import & ETL | Ingests heterogeneous cybersecurity discovery assets (SOC/vuln/IAM CSV telemetry, Excel questionnaires, decks, docs) with map-reduce chunk extraction into `c2m2_data.json`. | `C2M2_Chunk_Extractor_Agent` |
| `C2M2_Consultant_Agent` | Consultant & objective rater | Crafts discovery interview kits, drives turn-by-turn guided self-assessments, records optional 356-practice self-evaluations, suggests objective MIL0–MIL3 ratings with Fragile Heroics / Paper Compliance detection, diagnoses missing fields, explains 5-Dimension bottlenecks, manages baselines, exports/imports Excel workbooks, and builds `.pptx` decks. | — |
| `C2M2_Reviewer_Agent` | Reviewer | Audits the saved C2M2 assessment for MIL0–MIL3 score validity, 5-Dimension integrity, evidence rigor, deterministic consistency, and DOE/CESER/CMU SEI non-endorsement compliance. | — |
| `C2M2_Simulation_Query_Agent` | Simulator | Runs deterministic 12-month cybersecurity risk-reduction & SOC efficiency simulations (Vulnerability/Patch SLA, MFA/PAM, EDR/SIEM, Immutable Backup Recovery) with what-if assumptions. | — |
| `Full_NIST_CSF_Pipeline` | Creation pipeline | Conducts an end-to-end **NIST CSF 2.0** cybersecurity assessment (6 Core Functions, 22 Categories `GV.OC`–`RC.CO`, optional 106-subcategory self-evaluation, Implementation Tiers 1–4 on 1.0–4.0 scale, 5 orthogonal dimensions; independent utility not affiliated with or endorsed by NIST) and generates 15-chapter Word report, executive deck, and 17–18 tab Excel workbook. | `NIST_CSF_Analysis_Agent`, `NIST_CSF_Agent`, `NIST_CSF_Reviewer_Agent`, `NIST_CSF_Doc_Creation`, `NIST_CSF_Spreadsheet_Export_Agent` |
| `Update_NIST_CSF_Pipeline` | Update pipeline | Applies delta updates (security KPIs, Tier scores, subcategory self-evaluation, weighting presets, scope filtering) to an existing NIST CSF 2.0 assessment and regenerates Word report, deck, and Excel workbook in lockstep. | `NIST_CSF_Update_Analyst`, `NIST_CSF_Agent`, `NIST_CSF_Reviewer_Agent`, `NIST_CSF_Update_Doc_Creation`, `NIST_CSF_Spreadsheet_Export_Agent` |
| `NIST_CSF_Import_Agent` | Import & ETL | Ingests heterogeneous cybersecurity discovery assets (SecOps/IAM CSV telemetry, Excel questionnaires, decks, docs) with map-reduce chunk extraction into `nist_csf_data.json`. | `NIST_CSF_Chunk_Extractor_Agent` |
| `NIST_CSF_Consultant_Agent` | Consultant & objective rater | Crafts discovery interview kits, drives turn-by-turn guided self-assessments, records optional 106-subcategory self-evaluations, suggests objective Tier 1–4 ratings with Fragile Heroics / Paper Compliance detection, diagnoses missing fields, explains 5-Dimension bottlenecks, manages baselines, exports/imports Excel workbooks, and builds `.pptx` decks. | — |
| `NIST_CSF_Reviewer_Agent` | Reviewer | Audits the saved NIST CSF 2.0 assessment for Tier 1–4 score validity, 5-Dimension integrity, evidence rigor, deterministic consistency, and NIST non-endorsement compliance. | — |
| `NIST_CSF_Simulation_Query_Agent` | Simulator | Runs deterministic 12-month cybersecurity risk-reduction & SOC efficiency simulations (Vulnerability/Patch SLA, MFA/PAM, EDR/SIEM, Immutable Backup Recovery) with what-if assumptions. | — |
| `Test_Consultant_Agent` | Test specification consultant | Answers questions about the saved test specification. | — |
| `Test_Reviewer_Agent` | Test specification reviewer | Audits the saved test specification for quality (verifiability, traceability, coverage honesty); fixes only when explicitly asked. | — |
| `Create_Doc_Agent` | Document regenerator | Regenerates only the diagram and final Word document from whatever is already on disk — no re-analysis, no review. | `Edge_Inference_Agent`, `Document_Generation_Agent` |
| `Subprocess_Driver_Agent_Main` | Subprocess regenerator | Expands every top-level step of an already-saved process into its own detailed level-2/3 subprocess — no re-analysis, no process regeneration. | `Subprocess_Generator_Agent` |
| `Visio_Export_Agent` | Visio export | Exports whichever process/design flow diagram is already saved on disk as a real Visio (`.vsdx`) file — on demand only; determines process vs. design from the request's own wording. | — |
| `Cloudarch_Visio_Export_Agent` | Visio export | Exports the cloud architecture diagram already saved on disk as a real Visio (`.vsdx`) file — on demand only. | — |

---

## 📦 Outputs

Every run leaves behind a set of reusable artifacts in `output/` (or `output/<session_id>/` when running detached as a web service via `-d`):

- A professional, ISO-aligned Word document (`.docx`) — the process, design (`*_HLD.docx` and `*_LLD.docx` always rendered as separate files), requirements, proposal response, test specification, Enterprise Architecture (separate Vision and Definition `.docx` files), ITSM, or maturity assessment report.
- **A professional, 16:9 widescreen PowerPoint presentation deck (`.pptx`)** — automatically generated as a companion executive deliverable across **8 domains** (`process`, `design`, `enterprise_architecture`, `itsm`, `finops`, `itsm_maturity`, `c2m2`, and `nist_csf`). Features C-level summaries, KPI tiles, native Microsoft Office charts (capability maturity comparisons and 5-lens/5-dimension diagnostic profiles), styled tables with status badges, and phased roadmap timeline cards.
- Flow/architecture diagrams (level 1 and 2 process diagrams, or a cloud architecture diagram) as embedded images and, for cloud diagrams, editable drawio/mxGraph XML (`cloudarch_drawio.xml`).
- Generated, parser-validated Infrastructure-as-Code packaged as `cloudarch_iac.zip` when `CloudArch_IaC_Pipeline` is run.
- An exported Visio (`.vsdx`) copy of a process/design flow diagram or the cloud architecture diagram, when explicitly requested (on demand only — never produced automatically).
- The underlying structured data (`process_data.json` / `design_data.json`) — versionable, queryable, and reusable as input for later updates, scenarios, or simulations.
- A saved requirements summary (`requirements_summary.json`) when you use the standalone requirements-extraction feature.
- A saved proposal response (`proposal_response.json`) when you draft a Response to Proposal/RFP.
- A saved, traceable test specification (`test_specification.json`) when you generate test cases validating the saved requirements/design/cloud architecture.
- A saved Enterprise Agile Portfolio Backlog (`portfolio_backlog.json`) and 4-tab Excel workbook (`portfolio_backlog.xlsx`) with formula-driven Cost of Delay, WSJF scores/ranks, roll-up costs, and editable assumptions. The `Assumptions` sheet documents scoring rules/defaults and links to the role-mix/rate inputs on `Role Rates`. Initial cost defaults are illustrative: \$1,200 per fully loaded person-day, 1.5 person-days per story point, and 20% contingency. These are labor-planning estimates, not quotes.
- An exported Microsoft Project / ProjectLibre project plan (`portfolio_backlog_project_plan.xml` / `proposal_response_project_plan.xml`) and companion PERT/CPM network diagram (`portfolio_backlog_pert_cpm.png` / `proposal_response_pert_cpm.png`) generated from the portfolio backlog or proposal response, respecting working days, holiday exceptions, concurrency, and target timescale limits.
- A saved Enterprise Architecture artifact set (`ea_data.json`) and its rendered Architecture Vision Document and/or Architecture Definition Document (`.docx`, always separate files) plus executive deck (`.pptx`). Scoped to general ADM Phase A (Architecture Vision), a dedicated Architecture Requirements Specification, a bounded Architecture Principles set, Phase B (Business Architecture, light), Phase C (Data + Application Architecture), Phase D (Technology Architecture), Phase E (Opportunities and Solutions), a light Phase F (Migration Planning — no dates/budget/team-capacity fields exist in the schema at all), and a light Phase G (Architecture Governance Assessment). Phase H (Architecture Change Management) and full capability-maturity assessment are deliberately out of scope — both are ongoing governance practices, not point-in-time document artifacts this generator produces.
- A saved ITSM process document (`itsm_data.json`) and its rendered Word document (`.docx`, always exactly one file — no Vision/Definition- or HLD/LLD-style split) plus executive deck (`.pptx`). Covers the service catalog, roles/RACI, incident/problem/change management, request fulfillment, service level management, and a light CMDB, each with its own diagram rendered inline. Capacity/Availability Management, Continual Service Improvement, Financial Management for IT, Release/Deployment detail, and Knowledge Management are deliberately out of scope — each is an ongoing measurement/governance practice, not a point-in-time document artifact this generator produces.
- A saved FinOps assessment (`finops_data.json`) and its synchronized Word report (`.docx`), executive deck (`.pptx`), and 14-tab Excel workbook (`finops_assessment_questionnaire.xlsx`), covering Crawl/Walk/Run maturity across 4 domains and 22 capabilities, 5-Lens diagnostics, observations, prioritized recommendations, and a 3-phase roadmap.
- A saved vendor-neutral ITSM maturity assessment (`itsm_maturity_data.json`) and its synchronized 15-chapter Word report (`.docx`), executive deck (`.pptx`), and 13-tab Excel workbook (`itsm_maturity_questionnaire.xlsx`).
- Saved cybersecurity maturity assessments (`c2m2_data.json` for C2M2 v2.1 and `nist_csf_data.json` for NIST CSF 2.0) and their synchronized 15-chapter Word reports (`.docx`), 16:9 executive decks (`.pptx`), and bidirectional multi-tab Excel workbooks (`c2m2_questionnaire.xlsx` / `nist_csf_questionnaire.xlsx` — 17 populated tabs, or 18 tabs in blank questionnaire mode including `Instructions & Guide`) with live Executive Scorecard formulas, optional 356-practice / 106-subcategory self-evaluation tabs, 5-Dimension diagnostics, KPIs, and visual analytics.
- Saved longitudinal assessment baselines under `output/assessment_baselines/<schema_type>/*.json`, and persisted web chat session state in `output/web_sessions.db` (configurable via `WEBSESSIONDATABASEURL`).

---

## 🖼️ Sample Outputs

The following are a few real life outputs from the tool for Cloud architecture.

### Central Backup Solution
![Central Backup Solution](./examples/XML/BackupSolution/cloudarch_drawio.jpg)

### Data Processing Solution
![Data Processing](./examples/XML/DataProcessing/cloudarch_drawio.jpg)

### Hybrid Cloud Solution
![Hybrid Setup](./examples/XML/Hybrid/cloudarch_drawio.jpg)

More examples — including business process documents and diagrams — are in [`examples/`](examples/) and [Sample Cloud Architecture Diagrams](TECHNICAL_NOTES.md#sample-cloud-architecture-diagrams).

### Browser Client

A few views from [`samples/WebClient/ProcessEngineering`](../../WebClient/ProcessEngineering/README.md), the browser chat UI that talks to either this or the neuro-san backend:

**Chat** — replies with inline charts, the pipeline in use, and a text size control.
![Chat tab](../../Neurosan/ProcessEngineering/images/WebClient/Image008.png)

**Agent Network** — a live graph of which agents were invoked this turn; click any node for its own invocation history and per-call token/cost detail.
![Agent Network tab](../../Neurosan/ProcessEngineering/images/WebClient/Image005.png)

**Artefact Browser** — the generated process, design or other artefact JSON, browsable as a collapsible tree.
![Artefact Browser tab](../../Neurosan/ProcessEngineering/images/WebClient/Image006.png)

**Token Usage** — per-turn token counts and estimated session cost.
![Token Usage tab](../../Neurosan/ProcessEngineering/images/WebClient/Image007.png)

---

## 🚀 Quick start

To quickly run the utility from `samples/GCP/ProcessEngineering/`:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# or with uv: uv sync

export GOOGLE_API_KEY="<YourKey>"   # or ANTHROPIC_API_KEY, etc. -- see TECHNICAL_NOTES.md

python -m process_agents.agent
```

You'll get an interactive prompt:

```bash
[user]: create a simple 3-step vendor onboarding process
- Starting process pipeline. This will take some time...
[ArchitectBot]: Successfully generated a professional ISO-formatted Word document: output/Vendor_Onboarding.docx
[user]: exit
```

It can also run **detached as a REST API** (`-d` flag) or in **Docker** — see [Running as a Web Service](TECHNICAL_NOTES.md#running-as-a-web-service-rest-api) and [Docker Usage](TECHNICAL_NOTES.md#docker-usage) for more information. 

A ready-made browser chat UI that talks to either this or the neuro-san port is at [`samples/WebClient/ProcessEngineering`](../../WebClient/ProcessEngineering/README.md).

---

## 💬 Example prompts

- "Create an SDLC and release process for a WebDev application with microservices using an Agile Scrum base."
- "What roles are needed for a sprint planning session?"
- "What would happen if a security audit failed?"
- "Create a High-Level Design document for a payments microservices platform on AWS, including security architecture and scalability targets."
- "Generate a cloud architecture diagram for the current design document."
- "Run a simulation on the design to check for resilience, scalability, security, and latency issues."
- "Read the files in ./vendor-docs and create a process for onboarding new vendors."

Many more samples are documented in [Sample Prompts](TECHNICAL_NOTES.md#sample-prompts).

---

## 🧪 Status

**BETA.** Tested and generally stable, but LLM output can be unpredictable — always verify a generated process/design before relying on it. This sample is for demo purposes; NO WARRANTY OR GUARANTEE OF FUNCTIONALITY IS PROVIDED — see [LICENSE](../../../LICENSE).

### Trademark & Non-Affiliation Notice

`TOGAF`® is a registered trademark of The Open Group; `ITIL`® is a registered trademark of PeopleCert / AXELOS Limited; `ISO`® is a registered trademark of the International Organization for Standardization (ISO); `SAFe`® is a registered trademark of Scaled Agile, Inc.; `KCS`® is a registered trademark of the Consortium for Service Innovation; `FinOps`®, `FinOps Foundation`®, and `FOCP`® are trademarks of The Linux Foundation / FinOps Foundation (Framework & Playbook concepts adapted under CC BY 4.0); **C2M2** was developed by the U.S. Department of Energy (DOE) / CESER with Carnegie Mellon University SEI; **NIST CSF 2.0** is published by the National Institute of Standards and Technology (NIST), U.S. Department of Commerce. This independent MIT-licensed utility is not affiliated with, endorsed by, sponsored by, or certified by any of these organizations. See [THIRD_PARTY_NOTICES.md](../../../THIRD_PARTY_NOTICES.md) for full notices.

For the full feature list, repository layout, configuration options, complete REST API reference, compliance mappings, agent inventory, and known issues, see **[TECHNICAL_NOTES.md](TECHNICAL_NOTES.md)**.
