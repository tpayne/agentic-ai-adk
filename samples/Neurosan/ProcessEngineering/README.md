# Business Process Architect (neuro-san)

This multi-agent suite — built on [Cognizant's neuro-san](https://github.com/cognizant-ai-lab/neuro-san) framework — turns a rough, plain-language brief into a fully designed, tested, and documented business process, or a full architectural design document (HLD/LLD/Combined), complete with a professional, ISO-aligned Word document and diagrams. Built for architects, consultants, and engineering leads who need defensible, standards-aligned documentation fast, without hand-crafting it themselves.

Under the hood, a pipeline of specialized agents hands work off in sequence — one analyzes your requirements, one drafts the process or design, one audits it for compliance, one simulates it for bottlenecks or risks — looping back for revisions automatically until the output passes every check, then a final agent renders the Word document and diagrams.

This project was developed alongside [`samples/GCP/ProcessEngineering`](../../GCP/ProcessEngineering/README.md) and shares much of its core logic — document generation, executive decks, workbooks, diagram layout, simulations, and schema validation all route through `shared/process_interface` (in-process `local` mode by default, or remote HTTP `mcp` mode via `PROCESS_TOOLKIT_MODE=mcp`) backed by the common `shared/process_toolkit` package — so both ports produce the same output from the same schema. The real difference is the agent framework each one runs on: this version uses neuro-san's declarative HOCON agent networks, which means it can run against any LLM provider neuro-san supports (Gemini, Claude, OpenAI, Bedrock, Ollama, OpenRouter, ...) — see [TECHNICAL_NOTES.md](TECHNICAL_NOTES.md) for how to configure that.

**Note - All examples provided are fictional and do not use any organization's processes or information unless it is freely available.**

---

## ✨ What it does

- Turns a plain-language brief into a fully designed, reviewed, and documented **business process**.
- Does the same for **architecture design documents** (High-Level, Low-Level, or Combined design — always rendered as separate `*_HLD.docx` and `*_LLD.docx` files when both layers are produced).
- Generates and refines **cloud architecture diagrams** (AWS/Azure/GCP) from a design document, including natural-language edits (e.g. "add a WAF in front of the load balancer").
- Answers questions, runs **"what-if" scenarios**, and **simulates** resilience/scalability/security/latency against an existing process, design, or diagram.
- Runs an **adversarial attack-path simulation** against a cloud architecture diagram, estimates its **monthly cost** with optimization suggestions (preferring live AWS/Azure/GCP catalog pricing with heuristic fallback), and generates parser-validated **Infrastructure-as-Code** (`cloudarch_iac`: Terraform, CloudFormation, ARM/Bicep, Pulumi, or AWS CDK) packaged as a downloadable `.zip`.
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
- **Renders rich inline chat charts, diagrams, and live session artifact embeds** in the companion browser WebClient (auto-served at `/` under `cli.py -d --flask`), exposes **Open Agentic Web MVP 0.2 & Agent Discovery endpoints** (`/.well-known/agent.json`, `/agent-manifest.json`, `/networks/<name>.network.json`, 70 Agent Cards, 11 Workflow Definitions, 21 Artifact Contracts), and supports **optional SSO (Google/Microsoft/OIDC) & GDPR/CCPA data export/erasure**.

---

## 🕸️ Agent Networks

This suite comprises **80 product neuro-san agent networks** — **74 user-facing networks** (the top-level `process_architect` router + 73 routed domain networks, each invocable directly via `--agent <name>` or `ns chat <name>`) plus **6 internal map-reduce chunk helper networks** (`/requirements_chunk_extractor`, `/test_case_chunk_generator`, `/finops_chunk_extractor`, `/itsm_maturity_chunk_extractor`, `/c2m2_chunk_extractor`, `/nist_csf_chunk_extractor`). The table below covers all 74 user-facing entry points (full detail is in [Agent inventory](TECHNICAL_NOTES.md#agent-inventory)):

| Network | What it is | What it does | Sub-agents it uses |
| :--- | :--- | :--- | :--- |
| `process_architect` | Top-level router (`Process_Architect_Orchestrator`) | Routes a request to whichever of the 73 domain networks below fits it, plus local `download_artifact` and `clear_pipeline_lock` tools. | All 73 routed networks in this table |
| `process` | Creation pipeline (`Process_Pipeline`) | Analyzes requirements, designs, compliance-reviews, and simulates a new business process until it passes, then expands subprocesses and renders the final document. | `Analysis_Agent`, `Design_Agent`, `Compliance_Agent`, `Simulation_Agent`, `Subprocess_Driver_Agent`, `Subprocess_Generator_Agent` |
| `process_update` | Update pipeline (`Process_Update_Pipeline`) | Same generate/review loop, applied as a delta against an existing process. | `Process_Update_Analyst`, `Design_Agent`, `Compliance_Agent`, `Simulation_Agent`, `Subprocess_Driver_Agent`, `Subprocess_Generator_Agent` |
| `process_consultant` | Consultant (`Process_Consultant_Agent`) | Answers questions about an existing business process. | — |
| `process_scenario_tester` | Scenario tester (`Process_Scenario_Tester`) | Tests "what-if" scenarios against an existing process. | — |
| `process_simulation_query` | Simulation query (`Process_Simulation_Query_Agent`) | Runs a cycle-time simulation over an existing process and explains bottlenecks. | — |
| `process_import` | Import (`Process_Import_Agent`) | Imports an already-existing business process document, SOP, or JPG/PNG diagram/flowchart directly into `process_data.json` via text parsing or multimodal vision interpretation. | — |
| `design` | Creation pipeline (`Design_Doc_Pipeline`) | Analyzes requirements, builds the HLD then elaborates the LLD (two separate stages), compliance-reviews, and simulates a new design document, then renders the final document. `Design_Doc_Agent` only applies review feedback on a revision pass -- it never builds from scratch. | `Design_Doc_Analysis_Agent`, `Design_Doc_HLD_Agent`, `Design_Doc_LLD_Agent`, `Design_Doc_Agent`, `Compliance_Agent`, `Simulation_Agent` |
| `design_update` | Update pipeline (`Design_Doc_Update_Pipeline`) | Same generate/review loop, applied as a delta against an existing design document. | `Design_Doc_Update_Analyst`, `Design_Doc_Agent`, `Compliance_Agent`, `Simulation_Agent` |
| `design_consultant` | Consultant (`Design_Consultant_Agent`) | Answers questions about an existing design document, with license to bring in outside best practice. | — |
| `design_scenario_tester` | Scenario tester (`Design_Scenario_Tester`) | Tests "what-if" scenarios against an existing design document. | — |
| `design_simulation_query` | Simulation query (`Design_Architecture_Simulation_Query_Agent`) | Runs the composite resilience/scalability/security/latency simulation over an existing design document. | — |
| `design_import` | Import (`Design_Import_Agent`) | Imports an already-existing design document (HLD/LLD/Combined) directly into `design_data.json`. | — |
| `cloudarch` | Creation/refinement pipeline (`CloudArch_Pipeline`) | Generates, refines, and reviews a cloud architecture diagram until it's approved; also applies natural-language edits to an existing one. | `CloudArch_Agent`, `CloudArch_Reviewer_Agent` |
| `cloudarch_consultant` | Consultant (`CloudArch_Consultant_Agent`) | Answers questions about an existing cloud architecture diagram. | — |
| `cloudarch_import` | Import (`CloudArch_Import_Agent`) | Restores an already-existing cloud architecture diagram (a drawio/mxGraph XML export) verbatim as the active diagram — no re-interpretation. | — |
| `cloudarch_simulation_query` | Simulation query (`CloudArch_Simulation_Query_Agent`) | Runs a resilience/scalability/latency simulation over an existing diagram. | — |
| `cloudarch_attack_simulation_query` | Attack simulation (`CloudArch_Attack_Simulation_Query_Agent`) | Runs an adversarial attack-path simulation over an existing diagram. Analysis-only. | — |
| `cloudarch_finops` | Cost estimator (`CloudArch_FinOps_Agent`) | Estimates monthly cost and recommends optimizations for an existing diagram. | — |
| `cloudarch_iac` | IaC generation pipeline (`CloudArch_IaC_Pipeline`) | Generates validated Infrastructure-as-Code (Terraform/CloudFormation/ARM-Bicep/Pulumi/CDK) implementing an existing diagram, then zips it for download. | `CloudArch_IaC_Agent`, `CloudArch_IaC_Validator_Agent` |
| `requirements_summary` | Requirements summarizer (`Requirements_Summary_Agent`) | Reads a directory of files or a JPG/PNG architecture diagram/wireframe image and saves a structured, traceable requirements summary. | `/requirements_chunk_extractor` |
| `requirements_consultant` | Requirements consultant (`Requirements_Consultant_Agent`) | Answers questions about the saved requirements summary. | — |
| `requirements_reviewer` | Requirements reviewer (`Requirements_Reviewer_Agent`) | Audits the saved requirements summary for quality (SRS/ISO-29148 criteria); fixes only when explicitly asked. | — |
| `requirements_simulation_query` | Requirements simulation query (`Requirements_Simulation_Query_Agent`) | Runs a fresh completeness/gap analysis against the saved requirements summary. | — |
| `requirements_doc_pipeline` | Creation pipeline (`Requirements_Doc_Pipeline`) | Synthesizes a brand-new requirements register from a description (or files) and renders the requirements document. | `Requirements_Synthesis_Agent`, `Requirements_Reviewer_Agent` |
| `proposal_response_pipeline` | Creation pipeline (`Proposal_Response_Pipeline`) | Drafts a formal Response to Proposal against a saved (or self-analyzed) requirements summary and renders the document. | `Ensure_Requirements_Summary_Agent` |
| `proposal_response_consultant` | Proposal response consultant (`Proposal_Response_Consultant_Agent`) | Answers questions about the saved proposal response. | — |
| `proposal_response_reviewer` | Proposal response reviewer (`Proposal_Response_Reviewer_Agent`) | Audits the saved proposal response for honesty/substance; fixes only when explicitly asked. | — |
| `test_specification` | Test specification generator (`Test_Specification_Pipeline`) | Reads whichever of the saved requirements/design/cloud architecture exist (self-extracting the requirements summary from a named directory first, if none is saved yet), generates a traceable test specification with coverage-gap analysis, and renders the final document. | `Ensure_Requirements_Summary_Agent`, `/test_case_chunk_generator` |
| `portfolio_backlog` | Enterprise Agile Portfolio Backlog generator/updater (`Portfolio_Backlog_Pipeline`) | Creates a backlog from saved design, requirements, or FinOps / ITSM Maturity / C2M2 / NIST CSF 2.0 assessments, or applies explicit user-requested changes to the saved backlog JSON and regenerates its 4-tab Excel workbook. | `Portfolio_Backlog_Agent`, `Portfolio_Backlog_Reviewer_Agent` |
| `portfolio_backlog_consultant` | Portfolio backlog consultant (`Portfolio_Backlog_Consultant_Agent`) | Answers questions about the saved portfolio backlog, or general agile/SAFe planning questions. | — |
| `portfolio_backlog_reviewer` | Portfolio backlog reviewer (`Portfolio_Backlog_Reviewer_Agent`) | Audits the saved portfolio backlog for WBS breakdown realism, non-duplication, acceptance criteria rigor, and goal satisfaction. | — |
| `project_plan_export` | Project plan exporter (`Project_Plan_Export_Agent_Main`) | Exports an illustrative Microsoft Project (MSPDI XML) project plan and companion PERT/CPM chart from a saved portfolio backlog or proposal response and runs an automated review loop. | `Project_Plan_Export_Agent`, `Project_Plan_Reviewer_Agent` |
| `project_plan_reviewer` | Project plan reviewer (`Project_Plan_Reviewer_Agent`) | Audits the exported project plan for timescale compliance, concurrency, calendar/holidays, resourcing, and goal alignment. | — |
| `enterprise_architecture` | Enterprise Architecture artifact generator/updater (`EA_Pipeline`) | Builds or updates an Enterprise Architecture artifact set (loosely aligned with general ADM Phase A–G concepts) from saved design/requirements, audited by a lightweight governance review, then renders the Architecture Vision and/or Architecture Definition documents. | `EA_Architect_Agent`, `EA_Governance_Agent` |
| `ea_consultant` | Enterprise Architecture consultant (`EA_Consultant_Agent`) | Answers general Enterprise Architecture / ADM questions or questions about the saved Enterprise Architecture artifact set. | — |
| `ea_scenario_tester` | Scenario tester (`EA_Scenario_Tester`) | Tests "what-if" scenarios against an existing Enterprise Architecture artifact set, tracing its real traceability/dependency links. | — |
| `itsm` | Creation pipeline (`ITSM_Pipeline`) | Analyzes requirements, builds the ITSM process document, compliance-reviews, and runs a structural risk/coverage analysis until it passes, then renders the final document. | `ITSM_Analysis_Agent`, `ITSM_Agent`, `ITSM_Compliance_Agent`, `ITSM_Simulation_Agent` |
| `itsm_update` | Update pipeline (`ITSM_Update_Pipeline`) | Same generate/review loop, applied as a delta against an existing ITSM process document. | `ITSM_Update_Analyst`, `ITSM_Agent`, `ITSM_Compliance_Agent`, `ITSM_Simulation_Agent` |
| `itsm_import` | Import (`ITSM_Import_Agent`) | Imports an already-existing ITSM process document (runbooks, incident/change/problem procedures, SLAs, a CMDB export) directly into `itsm_data.json`. | — |
| `itsm_consultant` | Consultant (`ITSM_Consultant_Agent`) | Answers questions about an existing ITSM process document. | — |
| `itsm_reviewer` | Reviewer (`ITSM_Reviewer_Agent`) | Audits the saved ITSM process document for quality (vague RACI entries, missing SLA targets, unverifiable escalation paths); fixes only when explicitly asked. | — |
| `itsm_scenario_tester` | Scenario tester (`ITSM_Scenario_Tester`) | Tests "what-if" scenarios against an existing ITSM process document, tracing its real RACI/escalation/CI dependency links. | — |
| `itsm_simulation_query` | Simulation query (`ITSM_Simulation_Query_Agent`) | Runs the structural risk/coverage analysis over an existing ITSM process document and explains bottlenecks/coverage gaps. | — |
| `finops` | Creation pipeline (`FinOps_Pipeline`) | Conducts an end-to-end FinOps Foundation 2026 maturity and optimization assessment (4 domains, 22 capabilities, 5-Lens diagnostic), audited for financial reconciliation and consistency, producing a Word report, executive deck, and 14-tab Excel workbook. | `FinOps_Analysis_Agent`, `FinOps_Agent`, `FinOps_Reviewer_Agent` |
| `finops_update` | Update pipeline (`FinOps_Update_Pipeline`) | Applies delta updates against an existing FinOps assessment (rates, commitments, spend, weights) and regenerates the Word report and Excel workbook in lockstep. | `FinOps_Update_Analysis_Agent`, `FinOps_Agent`, `FinOps_Reviewer_Agent` |
| `finops_import` | Import & ETL (`FinOps_Import_Agent`) | Multi-asset FinOps directory importer (FOCUS CSV exports, 14-tab Excel questionnaires, docs, decks) with map-reduce chunk extraction into `finops_data.json`. | `/finops_chunk_extractor` |
| `finops_consultant` | Consultant & objective rater (`FinOps_Consultant_Agent`) | Crafts practical client interview prep & blind validation kits, drives turn-by-turn guided self-assessments, suggests objective Crawl/Walk/Run ratings from partial data or raw notes, diagnoses missing fields, explains 5-Lens bottlenecks, manages baselines, runs consistency checks, exports/imports 14-tab Excel workbooks, and builds `.pptx` decks. | — |
| `finops_reviewer` | Reviewer (`FinOps_Reviewer_Agent`) | Audits the saved FinOps assessment for framework alignment, financial reconciliation, benefit-type separation, overlapping compute savings, evidence confidence, and narrative consistency; fixes only when explicitly requested. | — |
| `finops_simulation_query` | Simulator (`FinOps_Simulation_Query_Agent`) | Runs deterministic 12-month FinOps savings simulations with sequential netting (workload waste recapture first, then commitment coverage gap to 80%). Functional CLI test script: `examples/Tests/finops_cli_test_commands.txt`. | — |
| `itsm_maturity` | Creation pipeline (`ITSM_Maturity_Pipeline`) | Conducts an end-to-end vendor-neutral Enterprise ITSM Maturity Assessment (4 domains, 24 practices, 5 dimensions; independent, not affiliated with or endorsed by PeopleCert, AXELOS Limited, or ISO) and generates 15-chapter Word report, executive deck, and 13-tab Excel workbook. | `ITSM_Maturity_Analysis_Agent`, `ITSM_Maturity_Agent`, `ITSM_Maturity_Reviewer_Agent` |
| `itsm_maturity_update` | Update pipeline (`ITSM_Maturity_Update_Pipeline`) | Applies delta updates (including scope filtering & 7 weighting presets) to an existing ITSM maturity assessment and regenerates Word report, executive deck, and 13-tab Excel workbook in lockstep. | `ITSM_Maturity_Update_Analysis_Agent`, `ITSM_Maturity_Agent`, `ITSM_Maturity_Reviewer_Agent` |
| `itsm_maturity_import` | Import & ETL (`ITSM_Maturity_Import_Agent`) | Multi-asset ITSM discovery directory importer (ticket/change CSV logs, 13-tab Excel questionnaires, docs, decks) with map-reduce chunk extraction into `itsm_maturity_data.json`. | `/itsm_maturity_chunk_extractor` |
| `itsm_maturity_consultant` | Consultant & objective rater (`ITSM_Maturity_Consultant_Agent`) | Crafts practical discovery interview kits, drives turn-by-turn guided self-assessments, suggests objective Initial-to-Optimizing ratings with Fragile Heroics detection, diagnoses missing fields, explains 5-Dimension bottlenecks, manages baselines, applies 7 weighting presets & scope filtering, exports/imports 13-tab Excel workbooks, and builds `.pptx` decks. | — |
| `itsm_maturity_reviewer` | Reviewer (`ITSM_Maturity_Reviewer_Agent`) | Audits the saved ITSM maturity assessment for 5-dimension derived scoring integrity across 24 practices, evidence rigor, deterministic consistency, and vendor-neutral trademark compliance; fixes only when explicitly requested. | — |
| `itsm_maturity_simulation_query` | Simulator (`ITSM_Maturity_Simulation_Query_Agent`) | Runs deterministic 12-month ITSM operational efficiency simulations (Self-Service Deflection, FCR/KCS Shift-Left, Problem Repeat Reduction, CFR Reduction). Functional CLI test script: `examples/Tests/itsm_maturity_cli_test_commands.txt`. | — |
| `c2m2` | Creation pipeline (`C2M2_Pipeline`) | Conducts an end-to-end **C2M2 v2.1** cybersecurity maturity assessment (10 Domains, 43 Objectives, optional 356-practice self-evaluation, MIL0–MIL3 0.0–3.0 scale, 5 orthogonal dimensions; independent utility not affiliated with or endorsed by U.S. DOE, CESER, or CMU SEI) and generates 15-chapter Word report, executive deck, and 17–18 tab Excel workbook. | `C2M2_Analysis_Agent`, `C2M2_Agent`, `C2M2_Reviewer_Agent` |
| `c2m2_update` | Update pipeline (`C2M2_Update_Pipeline`) | Applies delta updates (security KPIs, practice self-evaluation, weighting presets, scope filtering) to an existing C2M2 assessment and regenerates Word report, deck, and Excel workbook in lockstep. | `C2M2_Update_Analysis_Agent`, `C2M2_Agent`, `C2M2_Reviewer_Agent` |
| `c2m2_import` | Import & ETL (`C2M2_Import_Agent`) | Multi-asset C2M2 discovery directory importer (SOC/vuln/IAM CSV telemetry, Excel questionnaires, docs, decks) with map-reduce chunk extraction into `c2m2_data.json`. | `/c2m2_chunk_extractor` |
| `c2m2_consultant` | Consultant & objective rater (`C2M2_Consultant_Agent`) | Crafts discovery interview kits, drives turn-by-turn guided self-assessments, records optional 356-practice self-evaluations, suggests objective MIL0–MIL3 ratings with Fragile Heroics / Paper Compliance detection, manages baselines, exports/imports Excel workbooks, and builds `.pptx` decks. | — |
| `c2m2_reviewer` | Reviewer (`C2M2_Reviewer_Agent`) | Audits the saved C2M2 assessment for MIL0–MIL3 validity, 5-Dimension integrity, evidence rigor, deterministic consistency, and DOE/CESER/CMU SEI non-endorsement compliance. | — |
| `c2m2_simulation_query` | Simulator (`C2M2_Simulation_Query_Agent`) | Runs deterministic 12-month cybersecurity risk-reduction & SOC efficiency simulations with what-if assumptions. Functional CLI test script: `examples/Tests/c2m2_cli_test_commands.txt`. | — |
| `nist_csf` | Creation pipeline (`NIST_CSF_Pipeline`) | Conducts an end-to-end **NIST CSF 2.0** cybersecurity assessment (6 Core Functions, 22 Categories `GV.OC`–`RC.CO`, optional 106-subcategory self-evaluation, Implementation Tiers 1–4 1.0–4.0 scale, 5 orthogonal dimensions; independent utility not affiliated with or endorsed by NIST) and generates 15-chapter Word report, executive deck, and 17–18 tab Excel workbook. | `NIST_CSF_Analysis_Agent`, `NIST_CSF_Agent`, `NIST_CSF_Reviewer_Agent` |
| `nist_csf_update` | Update pipeline (`NIST_CSF_Update_Pipeline`) | Applies delta updates (security KPIs, subcategory self-evaluation, weighting presets, scope filtering) to an existing NIST CSF 2.0 assessment and regenerates Word report, deck, and Excel workbook in lockstep. | `NIST_CSF_Update_Analysis_Agent`, `NIST_CSF_Agent`, `NIST_CSF_Reviewer_Agent` |
| `nist_csf_import` | Import & ETL (`NIST_CSF_Import_Agent`) | Multi-asset NIST CSF 2.0 discovery directory importer (SecOps/IAM CSV telemetry, Excel questionnaires, docs, decks) with map-reduce chunk extraction into `nist_csf_data.json`. | `/nist_csf_chunk_extractor` |
| `nist_csf_consultant` | Consultant & objective rater (`NIST_CSF_Consultant_Agent`) | Crafts discovery interview kits, drives turn-by-turn guided self-assessments, records optional 106-subcategory self-evaluations, suggests objective Tier 1–4 ratings with Fragile Heroics / Paper Compliance detection, manages baselines, exports/imports Excel workbooks, and builds `.pptx` decks. | — |
| `nist_csf_reviewer` | Reviewer (`NIST_CSF_Reviewer_Agent`) | Audits the saved NIST CSF 2.0 assessment for Tier 1–4 validity, 5-Dimension integrity, evidence rigor, deterministic consistency, and NIST non-endorsement compliance. | — |
| `nist_csf_simulation_query` | Simulator (`NIST_CSF_Simulation_Query_Agent`) | Runs deterministic 12-month cybersecurity risk-reduction & SOC efficiency simulations with what-if assumptions. Functional CLI test script: `examples/Tests/nist_csf_cli_test_commands.txt`. | — |
| `test_consultant` | Test specification consultant (`Test_Consultant_Agent`) | Answers questions about the saved test specification. | — |
| `test_reviewer` | Test specification reviewer (`Test_Reviewer_Agent`) | Audits the saved test specification for quality (verifiability, traceability, coverage honesty); fixes only when explicitly asked. | — |
| `regenerate_document` | Document regenerator (`Regenerate_Document_Agent`) | Regenerates the Word document (plus companion `.pptx` deck and `.xlsx` workbook where applicable) from any of the 11 saved artifact schemas on disk — no re-analysis, no review. | — |
| `process_subprocess_regenerate` | Subprocess regenerator (`Subprocess_Driver_Agent_Main`) | Expands every top-level step of an already-saved process into its own detailed level-2/3 subprocess — no re-analysis, no process regeneration. | `Subprocess_Generator_Agent_Main` |
| `process_visio_export` | Visio export (`Visio_Export_Agent_Main`) | Exports whichever process/design flow diagram is already saved on disk as a real Visio (`.vsdx`) file — on demand only; determines process vs. design from the request's own wording. | — |
| `cloudarch_visio_export` | Visio export (`Cloudarch_Visio_Export_Agent_Main`) | Exports the cloud architecture diagram already saved on disk as a real Visio (`.vsdx`) file — on demand only. | — |

---

## 📦 Outputs

Every run leaves behind a set of reusable artifacts in `output/` (or `output/<session_id>/` when running detached via `cli.py -d --flask`):

- A professional, ISO-aligned Word document (`.docx`) — the process, design (`*_HLD.docx` and `*_LLD.docx` always rendered as separate files), requirements, proposal response, test specification, Enterprise Architecture (separate Vision and Definition `.docx` files), ITSM, or maturity assessment report.
- **A professional, 16:9 widescreen PowerPoint presentation deck (`.pptx`)** — automatically generated as a companion executive deliverable across **8 domains** (`process`, `design`, `enterprise_architecture`, `itsm`, `finops`, `itsm_maturity`, `c2m2`, and `nist_csf`). Features C-level summaries, KPI tiles, native Microsoft Office charts (capability maturity comparisons and 5-lens/5-dimension diagnostic profiles), styled tables with status badges, and phased roadmap timeline cards.
- Flow/architecture diagrams (level 1 and 2 process diagrams, or a cloud architecture diagram) as embedded images and, for cloud diagrams, editable drawio/mxGraph XML (`cloudarch_drawio.xml`).
- Generated, parser-validated Infrastructure-as-Code packaged as `cloudarch_iac.zip` when `cloudarch_iac` is run.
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
- Saved longitudinal assessment baselines under `output/assessment_baselines/<schema_type>/*.json`, plus restart-recoverable web chat snapshots (`output/<session_id>/.web_chat_state.json`) and session logs under `-d --flask`.

Ten end-to-end scripted CLI test suites are also included under [`examples/Tests/`](examples/Tests/) covering Process, HLD/LLD Split, Requirements/Proposal, Test Specification, Enterprise Architecture, Operational ITSM, FinOps, ITSM Maturity, C2M2, and NIST CSF 2.0 (`uv run python cli.py -f examples/Tests/<script>.txt`).

---

## 🖼️ Sample Outputs

The following are a few real life outputs from the tool for Cloud architecture.

### Central Backup Solution
![Central Backup Solution](../../GCP/ProcessEngineering/examples/XML/BackupSolution/cloudarch_drawio.jpg)

### Data Processing Solution
![Data Processing](../../GCP/ProcessEngineering/examples/XML/DataProcessing/cloudarch_drawio.jpg)

### Hybrid Cloud Solution
![Hybrid Setup](../../GCP/ProcessEngineering/examples/XML/Hybrid/cloudarch_drawio.jpg)

More examples — including business process documents and diagrams — are in [Sample Cloud Architecture Diagrams](TECHNICAL_NOTES.md#sample-cloud-architecture-diagrams).

### Browser Client

A few views from [`samples/WebClient/ProcessEngineering`](../../WebClient/ProcessEngineering/README.md), the browser chat UI that talks to either this or the ADK backend:

**Chat** — replies with inline charts, the pipeline in use, and a text size control.
![Chat tab](./images/WebClient/Image008.png)

**Agent Network** — a live graph of which agents were invoked this turn; click any node for its own invocation history and per-call token/cost detail.
![Agent Network tab](./images/WebClient/Image005.png)

**Artefact Browser** — the generated process, design or other artefact JSON, browsable as a collapsible tree.
![Artefact Browser tab](./images/WebClient/Image006.png)

**Token Usage** — per-turn token counts and estimated session cost.
![Token Usage tab](./images/WebClient/Image007.png)

---

## 🚀 Quick start

To quickly run the utility, you can do the following.

```bash
uv sync

export GOOGLE_API_KEY="<YourKey>"   # or ANTHROPIC_API_KEY, etc. -- see TECHNICAL_NOTES.md
uv run ns check-llm-keys            # confirm it's picked up correctly

uv run python cli.py
```

You'll get an interactive prompt:

```bash
[user]: create a simple 3-step vendor onboarding process
- Starting process pipeline. This will take some time...
[ArchitectBot]: Successfully generated a professional ISO-formatted Word document: output/Vendor_Onboarding.docx
[user]: exit
```

Prefer neuro-san's own chat UI? Then

`uv run ns run` 

starts it at `:4173`.  This will run the agent UI as shown
below

![NS Client](./images/NS01.png)

It can also run **detached as a REST API** using (`-d --flask`, which automatically serves the built-in WebClient at `/`) or in **Docker** — see [Running as a Web Service](TECHNICAL_NOTES.md#running-as-a-web-service-rest-api) and [Docker Usage](TECHNICAL_NOTES.md#docker-usage) for more information.

A ready-made browser chat UI that talks to either this or the ADK version is at [`samples/WebClient/ProcessEngineering`](../../WebClient/ProcessEngineering/README.md).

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

For the full feature list, repository layout, configuration options, complete REST API reference, compliance mappings, agent/network inventory, and known issues, see **[TECHNICAL_NOTES.md](TECHNICAL_NOTES.md)**.
