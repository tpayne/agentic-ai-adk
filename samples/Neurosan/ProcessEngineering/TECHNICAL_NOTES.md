# Business Process Architect (neuro-san) — Technical Notes

This is the deep-dive reference for this sample: full feature list, repository layout, every
configuration/deployment option, the complete REST API reference, compliance mappings, the full
agent/network inventory, and neuro-san-specific implementation notes. **If you just want to know
what this does and how to run it, see [README.md](README.md) instead** — this document assumes
you've already read that.

---

## Status

This sample has been tested and is generally stable; however, it may occasionally produce overly verbose chat outputs.

Treat this neuro-san sample as a BETA. While current Large Language Models (LLMs) are increasingly reliable, you should always verify the tool's output to ensure it meets your specific requirements and remains stable.

All **80 product agent networks** that make up this project (**74 user-facing networks** — the top-level `process_architect` router + 73 routed domain networks — plus **6 internal map-reduce chunk helper networks**) are wired and verified end-to-end — see [Agent inventory](#agent-inventory) for the full list and [Verification](#verification) for how that's confirmed.

---

## Notes

- Treat this neuro-san sample as a BETA. Large language models can produce unpredictable results.
- In local CLI modes (`cli.py`, `-f`, `-i`) and `ns run`, artifacts are stored in flat `output/`. Clear stale files from `output/` before generating a brand-new artifact from scratch; leave `output/` intact when querying, simulating, reviewing, or updating an existing artifact.
- Under `cli.py -d --flask`, every web session's files are automatically isolated under `output/<session_id>/` (see [Per-session output isolation](#per-session-output-isolation)).
- If the top-level front-man (`process_architect`) ever misroutes a request across domains, either name the target agent explicitly in your prompt (e.g., *"using `Design_Consultant_Agent`..."*, *"using `FinOps_Consultant_Agent`..."*, *"using `C2M2_Consultant_Agent`..."*, or *"using `NIST_CSF_Consultant_Agent`..."*) or invoke that network directly via `uv run python cli.py --agent <network>` (or `uv run ns chat <network>`). The full list of all 80 product networks is in [Agent inventory](#agent-inventory).
- See [Known issues and caveats](#known-issues-and-caveats) at the end of this document for operational caveats (`ns run` vs. `-d --flask` isolation/auth, diagram layout tips, remote `download_artifact` scope, and prompt-injection notes).

---

## ⚙️ Features

This neuro-san network suite provides:

- **Autonomous Multi-Agent Pipeline**: A high-velocity "Process Architect" workflow that transforms raw requirements into final artifacts without manual intervention. `Analysis_Agent` converts natural-language intent into a machine-readable requirements specification.
- **Zero-Loss Data Normalization**: Every pipeline validates and persists its own JSON directly against the real `process_data.json`/`design_data.json` schema via `validate_process_json`/`save_process_json`-style `CodedTool`s, rather than routing through a separate normalizer agent.
- **Self-Auditing Compliance Gate**: `Compliance_Agent` acts as an automated release manager, triggering recursive revisions if regulatory or security gaps are found and preventing progression until resolved.
- **Self-Auditing Simulation Gate**: `Simulation_Agent` runs Monte Carlo-style simulations to identify bottlenecks and suggests optimizations or reports unresolved issues.
- **Automated High-Fidelity Artifacts & Companion Executive Decks (`.pptx`)**:
  - Process diagrams (level 1 and 2) and architecture/sequence diagrams embedded in ISO-aligned Word documents (`.docx`).
  - Automatic 16:9 widescreen executive PowerPoint decks (`.pptx`) generated as companion deliverables across **8 domains** (`process`, `design`, `enterprise_architecture`, `itsm`, `finops`, `itsm_maturity`, `c2m2`, `nist_csf`) via `process_interface.docgen.generation._refresh_companion_assets`.
- **Autonomous Design Document Pipeline (Separate HLD / LLD Files)**: A parallel "Solution Architect" workflow (`design`/`design_update`) that transforms raw architecture requirements into a High-Level Design (HLD), Low-Level Design (LLD), or Combined design document (`design_variant="hld"|"lld"|"both"`). When both layers are requested or produced, HLD and LLD are always rendered as separate `*_HLD.docx` and `*_LLD.docx` documents (plus a companion `.pptx` deck).
- **Self-Auditing Design Review Loop**: A design-side review/compliance loop iterates over the HLD/LLD/Combined document, checking it against the design schema and standards references (e.g. general ADM concepts, C4 Model, ISO/IEC/IEEE 42010) until it is structurally and content-complete.
- **Self-Auditing Design Simulation Gate**: `Simulation_Agent` also runs the same four-dimension simulation (below) as an internal gate inside `design`/`design_update`, triggering revisions if resilience, scalability, security, or latency issues are found — the design-side equivalent of the process pipeline's Self-Auditing Simulation Gate.
- **Cloud Architecture Diagramming** (`cloudarch`): A dedicated reviewer/generator loop (`CloudArch_Agent`, `CloudArch_Reviewer_Agent`) produces and iteratively refines a cloud/UML-style architecture diagram from the design document's components, dependencies, and integration points. The same network also applies natural-language refinements to an existing diagram (e.g. "add a WAF in front of the load balancer") — the generator loads the current diagram (`load_drawio`) before modifying it, rather than only ever starting from scratch. Every generation and refinement is expressed as plain zones/components/edges content with no coordinates, and saved via `save_drawio_structured`: a deterministic layout engine (`process_toolkit/cloudarch/layout.py`, shared with the ADK version) computes every box's size/position and every edge's route, so icons never overlap their own label, boxes are never too short for their text, and edges route as clean axis-aligned lines instead of ad hoc hand-placed waypoints — the same engine also enforces the diagram's visual conventions (icon-forward borderless components, left-to-right pipeline flow grouped into zones of 2-4 related services, AWS/Azure/GCP service-category color coding, real provider-specific VPC/VNet containers with support for nested zones) so every diagram reads like a professional cloud-provider reference diagram rather than a block diagram.
- **Cloud Architecture Consultant & Simulation**: `cloudarch_consultant`'s `CloudArch_Consultant_Agent` answers questions about an existing cloud architecture diagram (its purpose, components, and connections) grounded strictly in the diagram's own XML, while `cloudarch_simulation_query`'s `CloudArch_Simulation_Query_Agent` runs a structural resilience (blast-radius Monte Carlo), scalability (fan-in bottleneck), and latency (dependency chain depth) simulation directly against the diagram — not the source design document, since the diagram is often more granular (WAF/KMS/IAM/CDN-level detail a design document's abstract component list wouldn't enumerate).
- **Cloud Architecture Attack Simulation**: `cloudarch_attack_simulation_query`'s `CloudArch_Attack_Simulation_Query_Agent` runs an adversarial attack-path simulation over an existing cloud architecture diagram from a hacker's perspective — unauthenticated access, lateral movement, privilege escalation, data exfiltration, and credential compromise — each derived deterministically from the diagram's own graph structure and each component's shape/label vocabulary (entry points, WAF/firewall/MFA-SSO/KMS/monitoring controls, data stores), explaining what an attacker could reach and what controls are missing. Analysis-only — it never modifies the diagram. Kept as its own network rather than folded into the resilience simulation or consultant networks above, since adversarial attack-path reasoning is a genuinely distinct capability with its own output shape.
- **Cloud Architecture FinOps** (`cloudarch_finops`): `CloudArch_FinOps_Agent` estimates per-component and total monthly costs, and recommends cost optimizations. It attempts provider catalog pricing by default for every component; explicit SKU, monthly usage, and region details are used when available. Otherwise it tries to match the service to a catalog SKU and applies a disclosed representative usage baseline (730 hours, 100 GB capacity/transfer, 1 million requests, or one monthly unit). The estimate reports which component costs are grounded in live provider catalogs and which fall back to heuristics, distinguishing API prices from general LLM reasoning. Sources are Azure Retail Prices, AWS Price List (AWS credentials with `pricing:GetProducts` required), and Google Cloud Billing Catalog (`GOOGLE_CLOUD_BILLING_API_KEY` or `GOOGLE_API_KEY` and the Billing API enabled). Ambiguous/unavailable matches use the existing heuristic. Baseline usage is not actual workload consumption; public catalog prices exclude account-specific discounts and are not a quote. Confirm assumptions with the provider's pricing calculator or actual billing data. A request to *"optimize"*/*"reduce the cost of"* the diagram routes here (read-only analysis + recommendations) by default, not to `cloudarch`'s own diagram-mutating pipeline, unless you explicitly ask to apply the suggested changes to the diagram itself.
- **Cloud Architecture Infrastructure-as-Code Generation** (`cloudarch_iac`): `CloudArch_IaC_Pipeline` generates deployable Infrastructure-as-Code -- Terraform, AWS CloudFormation, Azure ARM/Bicep, Pulumi, or AWS CDK, your choice -- implementing the current cloud architecture diagram. `CloudArch_IaC_Agent` grounds every resource and relationship strictly in the diagram's own components/edges (the same discipline `CloudArch_Consultant_Agent` already uses), writing a real multi-file project structure rather than one monolithic file. `CloudArch_IaC_Validator_Agent` then checks every file's syntax with a REAL parser for its own format -- `python-hcl2` for Terraform, `PyYAML` for YAML, `json`/`ast` for JSON/Python -- not an LLM's own self-assessment; a language with no bundled parser (TypeScript, Go, Java, C#, real `.bicep`) falls back to a clearly-flagged best-effort heuristic check instead of a false claim of validation. Once approved (or the revision limit is hit, in which case any remaining issues are reported plainly), the files are zipped into a single downloadable archive (`GET /artifacts/cloudarch_iac/download`, or the web client's **Cloud Architecture** tab "Download IaC ZIP" button) -- if you didn't already say where to save it, the pipeline asks rather than guessing a default path. Works the same whether the diagram already exists in the session or is attached directly to the same request (e.g. *"take this cloud architecture and create Terraform for it"*, with a `cloudarch_drawio.xml` attached) -- the pipeline restores an attached/referenced diagram itself before generating.
- **Real LLD Sequence Diagrams**: Each Low-Level Design component's `sequence_flows` entries carry their own inline participants and ordered steps, rendered as an actual UML-style sequence diagram (lifelines, sync/async calls, returns) and embedded in the generated document — not a placeholder reference to a diagram that was never produced.
- **Four-Dimension Design Simulation**: `design_simulation_query`'s `Design_Architecture_Simulation_Query_Agent` runs a single composite simulation over an existing design document covering:
  - **Resilience** — a Monte Carlo blast-radius/cascading-failure model built from component dependencies, integration points, declared availability targets, and risk register entries, identifying single points of failure and an overall resilience risk rating.
  - **Scalability** — structural bottleneck detection (components many others depend on with no declared elastic/auto-scaling technology), plus any scalability-tagged risks.
  - **Security** — a control-coverage checklist, compliance-standard status tally, security-tagged risks, and an externally-exposed-without-full-controls check.
  - **Latency** — declared performance/latency targets cross-checked against the deepest dependency chain in the architecture, flagging undeclared latency budgets on long request paths.
- **Design Consultant & Scenario Testing**: `design_consultant`'s `Design_Consultant_Agent` answers general questions about an existing design document (ownership, component responsibilities, requirements clarification), while `design_scenario_tester`'s `Design_Scenario_Tester` reasons through "what-if" scenarios (e.g. "what if the payments region goes down?") by tracing impact through the dependency and integration-point graph — handing off to the simulation network for any quantitative estimate.
- **File-Based Requirements Extraction & Multimodal Image Interpretation (opt-in)**: Any process, design-document, or cloud-architecture creation/refinement request can source its requirements from a directory of files instead of (or alongside) direct chat text — just ask, e.g. *"read the files in ./vendor-docs and create a process for onboarding new vendors."* `load_directory_context` extracts and combines text from `.txt`/`.md`/`.csv`/`.docx`/`.pptx`/`.pdf`/`.eml`/`.msg`/`.xls`/`.xlsx`/`.xml`/`.json`/`.vsdx`/`.vsdm` files, plus images (`.png`/`.jpg`/`.jpeg`/`.gif`/`.webp`/`.bmp`/`.tif`/`.tiff`). Images are interpreted via **genuine multimodal vision** (`process_toolkit.ingestion.image_interpreter` calling `google-genai` with automatic model fallback `gemini-3.8-flash` → `gemini-3-flash` → `gemini-2.0-flash`, configurable via `GEMINI_IMAGE_MODEL` / `GEMINI_API_KEY`) with `pytesseract` / `tesseract-ocr` OCR fallback when no vision key is configured — enabling direct image-to-process (`process_data.json`), image-to-requirements (`requirements_summary.json`), and image-to-cloudarch (`cloudarch_drawio.xml`) translation on **both** the Neuro-SAN and ADK ports. This is strictly opt-in — absent explicit phrasing, no network ever reads a directory on its own.
- **Standalone Requirements Summarization & Consultation**: `requirements_summary`'s `Requirements_Summary_Agent` can read a directory of files on its own — without running a full creation pipeline — synthesize a structured requirements summary, report it in plain language in chat, and save it to `output/requirements_summary.json` for later reuse (e.g. *"read the files in ./vendor-docs and summarize the requirements"*). `requirements_consultant`'s `Requirements_Consultant_Agent` then lets you ask follow-up questions about that saved summary at any time (e.g. *"what's in the saved requirements summary?"*), and any later process/design/architecture creation request can reuse it instead of re-reading the original documents by saying so explicitly (e.g. *"create a process using the saved requirements summary"*). `requirements_reviewer`'s `Requirements_Reviewer_Agent` audits that saved summary for quality (SRS/ISO-29148 criteria), `requirements_simulation_query`'s `Requirements_Simulation_Query_Agent` runs a fresh completeness/gap analysis against it, and `requirements_doc_pipeline`'s `Requirements_Doc_Pipeline` synthesizes a brand-new register from a plain-language description and renders it as an ISO/IEC/IEEE 29148-style requirements document in one call.
- **Proposal Response Generation**: Given an already-saved requirements summary (produced by summarizing an RFP/proposal's own files) and a description of your organization's solution/offering, `proposal_response_pipeline`'s `Proposal_Response_Pipeline` drafts a formal Response to Proposal — a point-by-point compliance matrix addressing every requirement, proposed solution, differentiators, qualifications, risks and mitigations, and pricing approach — grounded in general bid/proposal-management best practice (APMP's Proposal Management Body of Knowledge, Shipley Associates' capture/proposal method) rather than a single named standard, and renders the final Word document in one call (e.g. *"respond to this proposal — our solution offers a cloud-native vendor portal with 24/7 support"*). If no requirements summary is saved yet and the same request also names a directory of RFP/proposal files, the pipeline analyzes them itself first, in the same turn — no separate standalone requirements-extraction request needed. Never fabricates pricing figures, certifications, or client-specific facts beyond what the request actually provides. `proposal_response_consultant`'s `Proposal_Response_Consultant_Agent` answers follow-up questions about the saved response, and `proposal_response_reviewer`'s `Proposal_Response_Reviewer_Agent` audits it for honesty and substance, applying mechanical corrections only when explicitly asked to fix as well as review.
- **Test Specification Generation**: `test_specification`'s `Test_Specification_Pipeline` reads whichever of a saved requirements summary, design document, and cloud architecture diagram currently exist (none, one, two, or all three — it checks all of them itself and reports if none are found), self-extracting and saving the requirements summary itself first (reusing the SAME grounded-extraction discipline as `requirements_summary`, including its own chunked map-reduce path) when none is saved yet AND the request also names a directory of source files -- same auto-analyze pattern as `proposal_response_pipeline`'s own `Ensure_Requirements_Summary_Agent`. It then generates a structured, traceable test specification validating them: test cases with concrete steps and a specific pass/fail expected result, traceability (`traces_to`) back to the exact requirement id or component name each one targets, mandatory positive/negative test pairing for every security/validation/access-control requirement, explicit state coverage for matching/routing/triage logic (exact-match, ambiguous-match, non-match, each its own test case), quantified SLA criteria for performance targets (percentile vs. hard maximum, flagged as an open question when the source material doesn't say which), and a coverage-gap analysis (`coverage_summary`) listing every requirement/component as either covered or not-covered per source artifact. Large combined source material is handled the same map-reduce way as `requirements_summary` — `test_case_chunk_generator`'s `Test_Case_Chunk_Generator_Agent` generates test cases from one bounded chunk at a time, and the results are merged, deduplicated, and globally renumbered. Mirrors `Requirements_Doc_Pipeline`'s/`Proposal_Response_Pipeline`'s own one-shot generate-and-render shape -- it renders the final document in the SAME call, confirmed via live testing that a bare "create a test specification" request expects an actual document, not just saved JSON. A LATER, separate "regenerate the test specification document" request (e.g. after a reviewer fix) still works through the generic `regenerate_document` mechanism. `test_consultant`'s `Test_Consultant_Agent` answers follow-up questions about the saved specification, and `test_reviewer`'s `Test_Reviewer_Agent` audits it for quality -- including the same positive/negative pairing, state-coverage, and quantified-SLA criteria -- applying mechanical corrections only when explicitly asked to fix as well as review.
- **Importing/Restoring Already-Existing Process/Design Documents or a Cloud Architecture Diagram**: Distinct from the directory-based requirements extraction above (which treats a directory's contents as *background* for a *new* process/design the user describes in the same request), `process_import`/`design_import`/`cloudarch_import` treat the directory's contents as an **already-finished** artifact to bring into the toolkit as-is — no brief, no fresh design decisions. Point `process_import`/`design_import` at a directory (e.g. *"import the process documented in ./legacy-sops as a process document"*, *"load the design in ./old-hld-doc and bring it into the toolkit"*) and it reads every supported file, normalizes the content against the real `process_data.json`/`design_data.json` schema (inferring only what the material clearly implies, never inventing steps/components it doesn't support), determines the design document's type (HLD/LLD/Combined) when relevant, validates against the same structural rules every other generator uses, and persists the result — asking first if doing so would overwrite an existing baseline. `cloudarch_import` is simpler and stricter: there's no prose to extract from, so it looks for a file that's already valid drawio/mxGraph XML (typically one previously downloaded via `GET /artifacts/cloudarch/download`, re-attached) and persists it **VERBATIM** — no re-derivation at all — after the same overwrite-confirmation step. An attachment literally named `cloudarch_drawio.xml` (or a request like *"use this architectural diagram for further questions"*) routes here, not to `design_import`, even though a diagram and a design document sound similar. Once imported, the artifact is immediately available to every other network in its own domain (consultant, scenario testing, simulation, updates) exactly as if it had been generated from scratch.
- **Exporting a Flow/Architecture Diagram as Visio (.vsdx), on demand only**: The reverse direction of the Visio import above — `process_visio_export` exports whichever process or design flow/architecture diagram is already saved on disk as a real Visio file (determining which domain from the request's own wording, e.g. *"export the process flow diagram as Visio"* vs. *"give me a .vsdx of the design architecture"*), and `cloudarch_visio_export` does the same for the cloud architecture diagram (e.g. *"export this cloud architecture as Visio"*). Neither re-runs analysis, generation, or review, and neither modifies the saved data itself — this is purely additive, triggered ONLY by an explicit request naming "Visio"/".vsdx", never as a side effect of a creation/update/regenerate request. Built from a single committed shape template (`process_toolkit/docgen/templates/blank_shape.vsdx`), copied once per node and connected via the `vsdx` package's own `Connect.create` — the same shared rendering module (`process_toolkit.docgen.vsdx_export`) backs both this port and the ADK port, and also the standalone `samples/MCP/ProcessToolkitServer` (its own `export_process_design_vsdx`/`export_cloudarch_vsdx` tools). Download an already-exported file via `download_artifact` (a target phrase containing "vsdx"/"visio") or the dedicated `/artifacts/process_flow_vsdx/download`, `/artifacts/design_flow_vsdx/download`, `/artifacts/cloudarch_vsdx/download` routes.
- **Requirements-Quality Analysis**: Both the standalone summarizer and the pipeline's own analysis agents flag: requirements that conflict with each other (`conflicting_requirements`), requirements too vague to act on (`requirements_needing_clarification`), relative priority (`requirement_priorities` — critical/high/medium/low), important requirements that are *not* stated in the source material but can reasonably be inferred (`inferred_requirements` — always clearly labeled as inferred and **never used by a generation pipeline unless the request explicitly asks to include them**), and entire standard categories (security, disaster recovery, data privacy, etc.) the source material never addresses at all (`coverage_gaps`). All of this is surfaced in chat, saved to the requirements JSON, and carried into the design/process/diagramming pipelines so generation agents can resolve trade-offs using priority rather than guessing.
- **Requirement Traceability Register**: Every atomic requirement identified during analysis gets a stable id (`FR-001`/`NFR-001`/`GOAL-001`/`CON-001`, or `INF-001` for an inferred one), a record of which source file it came from, and one or more concrete acceptance criteria. For the design-document pipeline, this register is mapped directly into the design schema's `requirements.functional_requirements`/`requirements.non_functional_requirements`/`requirements.traceability_matrix` sections, giving every generated design document real, ISO/IEC/IEEE 29148-style requirement traceability.
- **Requirements-Aware Consultation & Simulation**: Every consultant, scenario-tester, and simulation-query network also checks once per conversation for a saved requirements summary (`load_requirements_summary`) alongside the process/design/diagram it's actually answering about. A `NOT_FOUND` status changes nothing. If a summary exists and the question is specifically about requirement fulfillment, coverage, or a gap (e.g. *"does this diagram satisfy the encryption-at-rest requirement?"*, *"would this what-if scenario breach our SLA?"*), the agent cross-checks the stated requirement against the actual process/design/diagram data and says plainly whether it's met, partially met, at risk, or not addressed — naming the responsible component or step. For any other question it stays silent on the subject; it never volunteers the requirements summary unprompted.
- **Enterprise Agile Portfolio Backlog (`portfolio_backlog`, `portfolio_backlog_consultant`, `portfolio_backlog_reviewer`)**: Generates or updates a traceable Enterprise Agile Portfolio Backlog (`portfolio_backlog.json` + 4-tab Excel workbook `portfolio_backlog.xlsx` with WSJF scoring, Cost of Delay, role-mix costing at \$1,200/person-day, 1.5 person-days/SP, and 20% contingency) from a saved design, saved requirements summary, **or** a saved FinOps, ITSM Maturity, C2M2, or NIST CSF 2.0 assessment.
- **Microsoft Project (MSPDI XML) & PERT/CPM Project Planning (`project_plan_export`, `project_plan_reviewer`)**: Exports illustrative MSPDI XML project plans (`portfolio_backlog_project_plan.xml` or `proposal_response_project_plan.xml`) and companion PERT/CPM critical-path network diagrams (`*_pert_cpm.png`), enforcing working days, holidays, concurrency caps, and target timescales, audited by `Project_Plan_Reviewer_Agent`.
- **Enterprise Architecture Artifacts (`enterprise_architecture`, `ea_consultant`, `ea_scenario_tester`)**: Generates and updates Enterprise Architecture artifacts (`ea_data.json`, separate Architecture Vision and Architecture Definition `.docx` files, and companion `.pptx`) loosely aligned with general ADM Phases A–G, audited by `EA_Governance_Agent`. *(Independent open-source utility; not affiliated with, endorsed by, or certified by The Open Group.)*
- **Operational ITSM Process Engineering (`itsm`, `itsm_update`, `itsm_import`, `itsm_consultant`, `itsm_reviewer`, `itsm_scenario_tester`, `itsm_simulation_query`)**: Full lifecycle for the core five ITIL practices (Incident, Problem, Change, Request Fulfillment, Service Level Management) plus light CMDB and RACI governance (`itsm_data.json`, `.docx`, `.pptx`).
- **FinOps Assessment & Cost Optimization (`finops` + 6 companion networks)**: End-to-end FinOps Foundation 2026 maturity assessment (4 Domains × 22 Capabilities, 5-Lens diagnostic, Crawl/Walk/Run scoring, 4 weighting presets: `enterprise_default`, `regulated_banking`, `cost_reduction_sprint`, `equal`), with multi-asset map-reduce ETL import (FOCUS CSVs, Excel, decks, docs), interview kits, guided turn-by-turn self-assessments, longitudinal baselines (`output/assessment_baselines/finops/`), deterministic 12-month sequential-netting savings simulation, and synchronized Word report, `.pptx` deck, and 14-tab `finops_assessment_questionnaire.xlsx`.
- **Vendor-Neutral Enterprise ITSM Maturity Assessment (`itsm_maturity` + 6 companion networks)**: End-to-end maturity assessment across 4 Domains × 24 Practices and 5 Orthogonal Dimensions (Initial 1.0 to Optimizing 5.0), 7 weighting presets (6 industry profiles + `equal`), Fragile Heroics detection, multi-asset ETL, guided turn-by-turn interviews, saved baselines, deterministic 12-month operational efficiency simulation, and synchronized 15-chapter `.docx`, `.pptx`, and 13-tab `itsm_maturity_questionnaire.xlsx`. *(Independent utility; not affiliated with or endorsed by PeopleCert, AXELOS Limited, or ISO.)*
- **Cybersecurity Maturity Assessments — C2M2 v2.1 & NIST CSF 2.0 (`c2m2` / `nist_csf` + 6 companion networks each)**:
  - **C2M2 v2.1**: 10 Domains, 43 Objectives, optional **356-practice** self-evaluation (`Practice Self-Evaluation`), MIL0–MIL3 (0.0–3.0 scale), 5 Orthogonal Dimensions, separated security KPIs, Fragile Heroics / Paper Compliance detection, 7 weighting presets (`enterprise_default`, `critical_infrastructure_ot`, `regulated_banking`, `healthcare`, `cloud_saas_digital`, `public_sector`, `equal`), multi-asset ETL, guided turn-by-turn self-assessment, saved baselines, deterministic 12-month risk-reduction simulation, and synchronized 15-chapter `.docx`, 16:9 `.pptx`, and 17–18 tab `c2m2_questionnaire.xlsx`.
  - **NIST CSF 2.0**: 6 Core Functions, 22 Categories (`GV.OC`–`RC.CO`), optional **106-subcategory** self-evaluation (`Subcategory Self-Evaluation`), Implementation Tiers 1–4 (1.0–4.0 scale), 5 Orthogonal Dimensions, separated security KPIs, Fragile Heroics / Paper Compliance detection, 7 weighting presets (same 6 industry profiles + `equal`), multi-asset ETL, guided turn-by-turn self-assessment, saved baselines, deterministic 12-month risk-reduction simulation, and synchronized 15-chapter `.docx`, 16:9 `.pptx`, and 17–18 tab `nist_csf_questionnaire.xlsx`.
- **Inline Chat Visuals, Open Agentic Web / Agent Discovery, SSO/GDPR & MCP Transport**:
  - Agents emit fenced ```` ```chart ```` and ```` ```diagram ```` specs (and live session `artifact` embeds) rendered inline as interactive, PNG-exportable SVGs in the companion WebClient (auto-served at `/` under `cli.py -d --flask`).
  - Exposes **Open Agentic Web MVP 0.2** (`GET /agent-manifest.json`, `GET /networks/<name>.network.json`) alongside the shared **Agent Discovery API** (`/.well-known/agent.json`, `/agents`, `/capabilities`, `/workflows`, `/artifacts/contracts` — 70 Agent Cards, 11 Workflow Definitions, 21 Artifact Contracts).
  - Supports **optional SSO (Google, Microsoft Entra ID, generic OIDC)** with signed session cookies, CLI `--login`/`--logout`/`--whoami`, and **GDPR/CCPA self-service data export & erasure** (`/auth/user/export`, `DELETE /auth/user/data`).
  - Routes all toolkit operations through `shared/process_interface`, allowing seamless switching between in-process execution (`PROCESS_TOOLKIT_MODE=local`, default) and the standalone MCP server (`PROCESS_TOOLKIT_MODE=mcp`, `PROCESS_TOOLKIT_MCP_URL`).
- **Downloading Generated Artifacts**: Save a copy of generated Word documents (`.docx`), executive decks (`.pptx`), Excel workbooks (`.xlsx`), Visio diagrams (`.vsdx`), cloud architecture XML (`cloudarch_drawio.xml`), IaC archives (`cloudarch_iac.zip`), MSPDI project plans (`.xml`), PERT/CPM diagrams (`.png`), or structured JSON artifacts — three ways: natural-language `download_artifact` in chat, local CLI control lines (`list` / `download <filename> [destination]`), or the REST API / WebClient download buttons (see [Downloading generated artifacts](#downloading-generated-artifacts) below). See [Known issues and caveats](#known-issues-and-caveats) for a caveat on exposing the chat-driven download tool beyond local use.

---

### 🚀 Autonomous Execution Flow

1. **Requirement Extraction**: `Analysis_Agent` converts user intent into a machine-readable JSON Requirements Specification.
2. **Iterative Refinement**: `Design_Agent` and `Compliance_Agent`/`Simulation_Agent` loop, refining the process until operational and regulatory criteria are satisfied. This cycle includes testing and optimization.
3. **Schema Stabilization**: The finalized design is validated and saved to `output/process_data.json`.
4. **Artifact Engineering**: Diagrams are rendered and the final specification (Word document) is generated from that state.

---

### 🚀 Autonomous Design Document Execution Flow

1. **Requirement Extraction**: `Design_Doc_Analysis_Agent` converts user intent (target architecture, constraints, quality attributes) into a machine-readable design requirements specification, and determines whether an HLD, LLD, or Combined document is being requested.
2. **Initial Build (two stages)**: `Design_Doc_HLD_Agent` builds and persists the High-Level Design (business context, requirements, system context, architecture), then `Design_Doc_LLD_Agent` elaborates and persists the Low-Level Design on top of it, upgrading `document_type` to `"Combined"`. Split into two smaller stages deliberately — asking one agent to build the entire Combined document in a single pass proved unreliable in practice (confirmed live: multiple runs never completed a single persist call), mirroring the ADK port's own HLD/LLD split.
3. **Iterative Refinement**: once a real baseline exists, `Design_Doc_Agent` (revision-only — it never builds from scratch) and the review agents loop over it — components, dependencies, integration points, risk register, security architecture, scalability/performance targets — until the document is structurally complete against the design schema.
4. **Schema Stabilization**: The finalized design is validated and saved to `output/design_data.json`.
5. **Cloud Architecture Diagramming**: `cloudarch`'s reviewer/generator loop renders a cloud/UML-style architecture diagram from the components, dependencies, and integration points in the finalized design, if requested.
6. **Artifact Engineering**: The final design specification (Word document) is rendered from the local `design_data.json` state, alongside the generated architecture diagram when one exists.

Once a design document exists on disk, it can be queried (`design_consultant`), tested against what-if scenarios (`design_scenario_tester`), simulated across resilience/scalability/security/latency (`design_simulation_query`), or updated and re-documented (`design_update`) — mirroring the equivalent process-side capabilities above. Once a cloud architecture diagram exists, it has the same query/simulate/update parity: queried (`cloudarch_consultant`), simulated across resilience/scalability/latency (`cloudarch_simulation_query`), attack-simulated from an adversarial perspective (`cloudarch_attack_simulation_query`), cost-estimated and optimized (`cloudarch_finops`), or modified via natural language (`cloudarch`).

---

## 🏗️ Repository Layout

```
samples/Neurosan/ProcessEngineering/
├── .env.example                # Example environment variables (API keys, SSO, MCP mode, Flask)
├── .python-version             # Pinned Python 3.14
├── BUSINESS-CASES.md
├── Dockerfile                  # Production image (build from repo root)
├── Dockerfile.ollama           # Self-contained Ollama + Neuro-SAN Flask service via supervisord
├── README.md
├── TECHNICAL_NOTES.md
├── cli.py                      # Interactive / -f / -i CLI + -d --flask REST API / SSE / SSO / WebClient
├── network_publishing.py       # Open Agentic Web MVP 0.2 (/agent-manifest.json, /networks/*.network.json)
├── pyproject.toml              # Editable dependency on shared/process_interface + langchain-openrouter
├── supervisord.conf
├── codeDoc/                    # Architecture class/sequence docs and diagram generator
├── coded_tools/                # 80 per-network CodedTool directories + common/
│   └── common/                 # artifact_downloads.py, assessment_baseline_base.py,
│                               # cloudarch_drawio_session.py, drawio_persistence.py,
│                               # logging_setup.py, long_running_jobs.py, loop_control.py,
│                               # pipeline_lock.py, release_pipeline_lock_for_turn_base.py,
│                               # reset_loop_state_base.py
├── config/                     # llm_config.hocon (active model + pipeline_middleware), plugins.hocon
├── examples/
│   ├── README.md
│   └── Tests/                  # 10 scripted CLI functional test suites (*.txt)
├── images/                     # nsflow UI and WebClient screenshot assets
├── registries/                 # 80 product .hocon networks (74 user-facing + 6 map-reduce helpers),
│                               # 2 shared include fragments, manifest.hocon, plus neuro-san-studio scaffolding
└── tests/                      # 66 pytest modules (HOCON/class resolution, wiring, REST/SSE/SSO, CLI)
```

Shared deterministic logic — JSON schemas, Word/PowerPoint/Excel generators, deterministic Draw.io
layout, Visio `.vsdx` export, MSPDI/PERT-CPM export, simulations, multimodal vision/OCR ingestion,
SSO, and Agent Discovery — is **not** duplicated here. `pyproject.toml` depends on editable
[`shared/process_interface`](../../../shared/process_interface) (11 test modules; switches between
in-process `local` execution and remote HTTP `mcp` calls via `PROCESS_TOOLKIT_MODE`), which wraps
[`shared/process_toolkit`](../../../shared/process_toolkit) (87 test modules). Both the Neuro-SAN
and ADK ports share these packages so their outputs stay byte-for-byte compatible.

---

## 🛠 Requirements

- **An LLM provider API key**: whichever provider is configured in `config/llm_config.hocon` (e.g. `GOOGLE_API_KEY` for Gemini, `ANTHROPIC_API_KEY` for Claude, `OPENAI_API_KEY`, `OPENROUTER_API_KEY` for OpenRouter — see neuro-san's own [`docs/api_key.md`](https://github.com/cognizant-ai-lab/neuro-san/blob/main/docs/api_key.md)). No API key is needed when using a locally-served Ollama model.
- **Python 3.14** (pinned via `.python-version`/`pyproject.toml`'s `requires-python`).
- **[`uv`](https://docs.astral.sh/uv/)** for dependency management and running — see `pyproject.toml`/`uv.lock`. Note: some optional features (e.g. OCR via `pytesseract`) require system packages (`tesseract-ocr`) — document any environment-specific installs here as you discover them.

---

## Setup and Run Locally

Suggested local setup (non-destructive):

```bash
# install dependencies into a project-local .venv
uv sync

# set your API key (consider using a .env or secrets manager in production)
# use the key appropriate to the model configured in config/llm_config.hocon
export GOOGLE_API_KEY="<YourKey>"
export ANTHROPIC_API_KEY="<YourKey>"

# confirm the configured provider's key is present and valid
uv run ns check-llm-keys

# run the top-level front-man, which routes to every other network
uv run python cli.py
```

Notes:
- Avoid running `rm -r .venv` unless you are sure you want to remove the virtual environment.
- Consider storing secrets in a secure location or using a `.env` file and a tool like direnv.
- Run the test suite with `uv run pytest`.
- `uv run ns validate registries/<name>.hocon` structurally validates a network file without needing an API key — useful while editing.

---

## Choosing a Model / LLM Provider

The active model is set in `config/llm_config.hocon` via `"model_name"`. The format of the model
string determines which provider is used. Commented-out examples for every supported provider are
already included in that file.

### Gemini (default)

No prefix. Uses either Vertex AI (when `GOOGLE_CLOUD_PROJECT` / `GOOGLE_PROJECT_ID` is set) or
the Gemini Developer API (when `GOOGLE_API_KEY` is set).

```hocon
"model_name": "gemini-3-flash"
```

```bash
export GOOGLE_API_KEY="<YourKey>"
# or for Vertex AI:
export GOOGLE_CLOUD_PROJECT="<your-gcp-project>"
```

### Anthropic (Claude)

```hocon
"model_name": "claude-sonnet-4-5"
```

```bash
export ANTHROPIC_API_KEY="<YourKey>"
```

### OpenAI

```hocon
"model_name": "gpt-4o"
```

```bash
export OPENAI_API_KEY="<YourKey>"
```

### AWS Bedrock

```hocon
"model_name": "bedrock/us.anthropic.claude-sonnet-4-5-20250929-v1:0"
```

```bash
export AWS_REGION_NAME="us-east-1"
# plus your AWS credentials (access keys or IAM role)
```

### Local Ollama

Run any model locally with [Ollama](https://ollama.ai/) — **no API key required**. Use the
`ollama_chat/` prefix for chat and tool-calling models (recommended for this project), or `ollama/`
for text-generation / embedding models.

1. Install Ollama and pull your model:

   ```bash
   ollama pull llama3.2
   # or: ollama pull mistral, ollama pull qwen2.5:7b, etc.
   ```

2. Set the model name in `config/llm_config.hocon`:

   ```hocon
   "model_name": "ollama_chat/llama3.2"
   ```

3. *(Optional)* Override the default endpoint if Ollama is not on `localhost:11434`:

   ```bash
   export OLLAMA_BASE_URL="http://your-host:11434"
   ```

No API key is needed. neuro-san routes the call through LiteLLM, which handles the Ollama REST API
transparently.

> [!NOTE]
> This project's agent networks make heavy use of structured JSON tool-calls. Use a capable model
> (e.g. `llama3.2`, `qwen2.5:7b`, `mistral-nemo`) that reliably follows tool-calling instructions.
> Smaller or older models may produce malformed JSON or skip tool calls entirely.

### OpenRouter

[OpenRouter](https://openrouter.ai/) is a unified gateway that routes to 300+ models from
OpenAI, Anthropic, Meta, Google, Mistral, and many others — useful when you want to experiment with
different providers without managing separate API keys for each.

1. Get an API key at <https://openrouter.ai/keys>.

2. `langchain-openrouter` is already bundled directly in `pyproject.toml` (`langchain-openrouter>=0.3.0`) and installed automatically by `uv sync` — no separate `uv add` step is required.

3. Set the model via environment variables -- no edit to `config/llm_config.hocon` needed at all:

   ```bash
   export OPENROUTER_API_KEY="sk-or-v1-..."
   export MODEL_NAME="anthropic/claude-sonnet-4-5"
   export LLM_CLASS="openrouter"
   # or: "openai/gpt-4o"
   # or: "meta-llama/llama-3.1-8b-instruct"
   # or: "google/gemini-flash-1.5"
   ```

   NO leading `openrouter/` on `MODEL_NAME` -- OpenRouter's own model ids are plain
   `<provider>/<model>` (confirmed against neuro-san's own `default_llm_info.hocon` comment: "Models
   are addressed as 'provider/model', e.g. 'anthropic/claude-sonnet-4-5'"). That prefix is a
   LiteLLM-only convention; `model_name` passes straight through to the real OpenRouter API call
   here, so a prefixed string reaches OpenRouter as a literal, invalid model id --
   CONFIRMED AS A REAL BUG from a live run: `"openrouter/anthropic/claude-sonnet-4-5"` failed with
   `... is not a valid model ID`. The ONLY model strings that genuinely carry that prefix are the
   two meta-router aliases `openrouter/free`/`openrouter/auto` (it's their own real OpenRouter-side
   id, not a routing prefix).

   Browse available model strings at <https://openrouter.ai/models>. `llm_config.hocon`'s own
   `"model_name"`/`"class"` lines set `${?MODEL_NAME}`/`${?LLM_CLASS}` as overrides of their
   hardcoded defaults, so these env vars always win when set (same convention as
   `config/plugins.hocon`'s own `${?PHOENIX_ENABLED}`/`${?LOGBRIDGE_ENABLED}`) -- editing the file
   directly (uncommenting one of the example lines there) still works too, if you'd rather make
   the switch permanent for this checkout.

   `LLM_CLASS="openrouter"` is REQUIRED, not optional, for any model string other than the two
   pre-registered router aliases `openrouter/free`/`openrouter/auto` -- confirmed directly:
   neuro-san resolves `model_name` against its own `classes`-keyed LLM registry
   (`default_llm_info.hocon`, not LiteLLM -- this version has no LiteLLM dependency at all), which
   has an entry for those two aliases but none for an arbitrary `openrouter/<provider>/<model>`
   string; without an explicit `"class"`, that lookup fails with `No llm entry for model_name
   openrouter/<provider>/<model>`. Setting `"class"` routes around the per-model_name lookup
   entirely (see neuro-san's own `registries/music_nerd_pro_llm_openrouter.hocon` example), and
   `model_name` still passes through to the actual API call either way.

If a single conversation turn grows large enough to cross `llm_config.hocon`'s own
`pipeline_middleware` summarization trigger (150,000 tokens), also set `MIDDLEWARE_MODEL_NAME` to
keep that middleware's own model in sync -- see that file's own comment for the exact format
(LangChain's `init_chat_model("<provider>:<model>")`, a different convention than `MODEL_NAME`'s
own provider-prefix string, since the middleware goes through LangChain directly rather than
neuro-san's own LLM factory). Leaving it unset keeps the Gemini default there even after switching
`MODEL_NAME`, which silently fails once/if that middleware actually fires -- the project's own
previously-confirmed production bug for this exact drift.

---

## Test Deployment Emulation using WebUI

To run the web UI locally (neuro-san's own `nsflow` chat UI):

```bash
uv run ns run
```

Starts the neuro-san server (`:8080`) and the nsflow chat UI (`:4173`); choose any of the networks
listed in [Agent inventory](#agent-inventory) in the UI.

## Using the Agent Locally

To run the agent application via the standalone CLI:

```bash
uv run python cli.py
```

### CLI Flags

| Flag | Description |
|---|---|
| `--agent <name>` | Target a specific network directly (default: `process_architect`). |
| `-i`, `--input "<prompt>"` | Run a single non-interactive prompt and exit. |
| `-f`, `--file <path>` | Execute a batch script of prompts and control lines from a file (see `examples/Tests/*.txt`). |
| `-d`, `--detached` | Run detached (launches `ns run` by default; add `--flask` for this project's Flask REST API). |
| `--flask` | With `-d`, serve this project's Flask REST API (ADK-parity contract + built-in WebClient at `/`). |
| `--http` | With `-d --flask`, serve plain HTTP on port `8080` instead of HTTPS on port `443`. |
| `-p`, `--port <port>` | With `-d --flask`, override the listening port. |
| `-s`, `--server <host>` | With `-d --flask`, override the bind host (default: `127.0.0.1`). |
| `--login` / `--sso-login` | Authenticate the CLI against a configured SSO provider and cache a local token. |
| `--logout` / `--sso-logout` | Clear the cached CLI SSO token. |
| `--whoami` | Print the currently authenticated CLI SSO user identity. |

### Interactive & Batch Control Lines

In interactive chat or `-f` script files, `cli.py` handles these local control lines directly (without calling the LLM):

- `exit` / `quit` / `stop` — exit the CLI cleanly.
- `clear` — clear the terminal screen.
- `# <comment>` — ignored comment line (used extensively in `examples/Tests/*.txt`).
- `sleep <seconds>` / `wait <seconds>` — pause execution between scripted turns.
- `$ <shell command>` — run a local shell command inline during a batch script.
- `list` / `list documents` / `ls` — list generated artifacts in `output/` (`.docx`, `.pptx`, `.xlsx`, `cloudarch_drawio.xml`, `cloudarch_iac.zip`, `.vsdx`, `.xml`, `.png`) with size and modified timestamp.
- `download <filename> [destination]` — copy an output artifact to `destination` (defaults to current directory).
- Trailing `\` — multi-line prompt continuation.

Example session:

```bash
uv run python cli.py
Process Architect (neuro-san) -- local chat mode
Type 'exit' to quit.

[user]: create an End-to-End AI Governance process that includes (RAI + Risk Management + Operating Models + Change Management)
- Starting process pipeline. This will take some time...
- Finished process pipeline...

[ArchitectBot]: Successfully generated a professional ISO-formatted Word document: output/End-to-End_AI_Governance_Process.docx
[user]: list
[user]: exit
Exiting.
```

To talk to a specific network directly instead of the top-level front-man:

```bash
uv run python cli.py --agent cloudarch
uv run python cli.py --agent design_consultant
```

Or run one of the 10 bundled functional CLI test scripts:

```bash
uv run python cli.py -f examples/Tests/c2m2_cli_test_commands.txt
uv run python cli.py -f examples/Tests/nist_csf_cli_test_commands.txt
```

Or, via neuro-san's own CLI (set `PYTHONPATH` first — Python reads it at interpreter startup):

```bash
export PYTHONPATH="$(pwd)"
uv run ns chat requirements_summary
uv run ns chat process_architect   # top-level front-man, routes across all other networks
```

---

## Running as a Web Service (REST API)

The same top-level front-man (`process_architect`) can also be run **detached** as a Flask web
service instead of a local CLI chat loop, exposing the orchestrator over a REST `/chat` endpoint.
This is off by default — it only activates when `-d`/`--detached` **and** `--flask` are both passed
(plain `-d` alone instead launches neuro-san's own `ns run` server/UI — see
[Known issues and caveats](#known-issues-and-caveats) below for why `--flask` is the one with built-in auth/rate-limiting).

```bash
uv run python cli.py -d --flask
```

Flags:

| Flag | Description |
|---|---|
| `-d`, `--detached` | Run as a detached web service instead of the interactive/file/single-prompt CLI. |
| `--flask` | Serve this project's own Flask REST API (ADK-parity contract) instead of `ns run`'s own server/UI. |
| `--http` | Serve plain HTTP on port `8080` instead of the default HTTPS on port `443`. |
| `-p`, `--port` | Override the listening port (default: `443` for HTTPS, `8080` for `--http`). |
| `-s`, `--server` | Override the `HOST` env var (default: `127.0.0.1`) it binds to. Only valid with `-d --flask` -- plain `-d` (`ns run`) has no equivalent host override. |
| `--agent` | Which network to serve/chat with (default: `process_architect`). |

`-d --flask` alone serves **HTTPS on port 443** by default. Add `--http` for plain HTTP on port
8080, `-p`/`--port` to listen on a different port either way, or `-s`/`--server` to bind to a
different host than the `HOST` env var:

```bash
# HTTPS on the default port 443 (requires root/cap_net_bind_service on most systems)
uv run python cli.py -d --flask

# HTTPS on a non-privileged port
uv run python cli.py -d --flask -p 8443

# Plain HTTP on the default port 8080
uv run python cli.py -d --flask --http

# Plain HTTP on a custom port
uv run python cli.py -d --flask --http -p 9000

# Bind to all interfaces instead of loopback-only (requires WEBAPIKEY to be set, or
# ALLOWINSECUREWEBSERVICE=true, or this refuses to start -- see "Authentication and rate
# limiting" below)
uv run python cli.py -d --flask --http -s 0.0.0.0
```

### TLS certificates

If `SSLCERTFILE` and `SSLKEYFILE` env vars are set, those are used for HTTPS. Otherwise an ad-hoc,
self-signed certificate is generated automatically (requires the `pyOpenSSL` package, already a
dependency) — fine for local testing, but you should supply real certificates for anything beyond
that:

```bash
export SSLCERTFILE="/path/to/fullchain.pem"
export SSLKEYFILE="/path/to/privkey.pem"
```

### Authentication and rate limiting

`-d --flask` defaults to HTTPS on `127.0.0.1` (loopback-only) specifically so it's safe to run with
no further config for local use. **Set `WEBAPIKEY` before exposing it beyond your own machine**
(i.e. before changing `HOST` to `0.0.0.0` or any other non-loopback address):

```bash
export WEBAPIKEY="a-long-random-value"
```

Once set, API routes require `WEBAPIKEY` via either header (`Authorization: Bearer <key>` or `X-API-Key: <key>`), **except** public liveness (`/status`), static WebClient assets (`/` and `/index.html`, `/style.css`, `/app.js`, `/favicon.ico`), `/auth/*` SSO/compliance endpoints, Open Agentic Web endpoints (`/agent-manifest.json`, `/networks/<name>.network.json`), and the public Agent Discovery endpoints (`/.well-known/agent.json`, `/agents`, `/agents/<name>`, `/capabilities`, `/workflows`, `/workflows/<workflow_name>`, `/artifacts/contracts`, `/artifacts/contracts/<artifact_type>` — note `/agents/<name>/instructions` remains auth-protected). When SSO is enabled (`SSO_ENABLED=true`), authenticated SSO session cookies and bearer tokens are also honored alongside `WEBAPIKEY`.

```bash
curl -sk -X POST https://localhost:8443/chat \
  -H "Authorization: Bearer a-long-random-value" \
  -H "Content-Type: application/json" \
  -d '{"query": "hello"}'

# or: -H "X-API-Key: a-long-random-value"
```

If `HOST` is changed to a non-loopback address with no `WEBAPIKEY` configured, the service refuses
to start at all rather than silently running an unauthenticated, model-backed chat API reachable
from anywhere the port is open — set `ALLOWINSECUREWEBSERVICE=True` instead if you specifically want
that (e.g. a trusted internal network with no key). Every route is also capped at
`WEBRATELIMITPERMINUTE` requests/minute per source IP (default 30; `<= 0` disables it). Configured
entirely via environment variables (this project has no properties-file config layer — put these in
this project's own `.env` file so they persist across runs): `WEBAPIKEY`, `WEBRATELIMITPERMINUTE`,
`HOST`, `SSLCERTFILE`/`SSLKEYFILE`, `ALLOWINSECUREWEBSERVICE`, `FLASK_SECRET_KEY`, `SESSIONMAXAGEDAYS`,
`SESSIONPURGEINTERVALSECONDS` (see [Per-session output isolation](#per-session-output-isolation)
below).

### Environment Variables Reference

This project is configured entirely via environment variables (put persistent values in `.env` — see `.env.example`):

| Environment Variable | Default | Purpose |
|---|---|---|
| `GOOGLE_API_KEY` / `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `OPENROUTER_API_KEY` | — | LLM provider API keys (none needed for local Ollama). |
| `MODEL_NAME` / `LLM_CLASS` / `MIDDLEWARE_MODEL_NAME` | `config/llm_config.hocon` | Runtime overrides for the active LLM, provider class (e.g. `openrouter`), and summarization middleware model. |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Local or remote Ollama server URL. |
| `GEMINI_IMAGE_MODEL` | `gemini-3.8-flash` | Vision model used by `process_toolkit.ingestion.image_interpreter` (auto-falls back to `gemini-3-flash` → `gemini-2.0-flash` → `pytesseract` OCR). |
| `PROCESS_TOOLKIT_MODE` | `local` | `shared/process_interface` dispatch mode: `local` (in-process) or `mcp` (HTTP calls to `samples/MCP/ProcessToolkitServer`). |
| `PROCESS_TOOLKIT_MCP_URL` / `PROCESS_TOOLKIT_MCP_TIMEOUT` | `http://127.0.0.1:8090/mcp` / `30.0` | Remote MCP server URL and request timeout (seconds) when `PROCESS_TOOLKIT_MODE=mcp`. |
| `LOOP_HARD_STOP` / `LOGLEVEL` | `5` / `INFO` | Loop hard-stop cap for generate/review cycles and logging verbosity. |
| `HOST` / `SSLCERTFILE` / `SSLKEYFILE` / `FLASK_SECRET_KEY` | `127.0.0.1` | Flask REST service bind host, TLS cert/key paths, and Flask session signing key. |
| `WEBAPIKEY` / `ALLOWINSECUREWEBSERVICE` / `WEBRATELIMITPERMINUTE` | unset / `False` / `30` | Shared-secret API key, non-loopback opt-in, and per-IP rate limit (`<= 0` disables). |
| `SESSIONMAXAGEDAYS` / `SESSIONPURGEINTERVALSECONDS` / `WEBSESSIONIDLETIMEOUTSECONDS` | `3` / `3600` / `1800` | Per-session `output/<session_id>/` retention, cleanup cadence, and in-memory session idle eviction timeout. |
| `SSO_ENABLED`, `SSO_REQUIRED`, `SSO_SESSION_SECRET`, `SSO_ALLOWED_REDIRECT_ORIGINS`, `SSO_GOOGLE_*`, `SSO_MICROSOFT_*`, `SSO_OIDC_*` | disabled | Optional OAuth2/OIDC Single Sign-On and GDPR/CCPA data export/erasure endpoints. |
| `GOOGLE_CLOUD_BILLING_API_KEY` / AWS credentials | — | Optional live cloud catalog pricing for `cloudarch_finops` (falls back to heuristics when absent). |
| `PHOENIX_ENABLED` / `LOGBRIDGE_ENABLED` | `config/plugins.hocon` | Optional neuro-san observability plugin toggles. |

### REST API

The `-d --flask` service exposes the following route groups (and automatically serves the static WebClient UI from `samples/WebClient/ProcessEngineering/public` at `GET /`, `/index.html`, `/style.css`, `/app.js`, `/favicon.ico` when present):

#### Chat, Streaming & Session Logs

| Method | Path | Description |
|---|---|---|
| `POST` | `/chat` | Send a query (`{"query": "...", "session_id": "...", "files": [{"name", "mime_type", "data_base64"}]}`) and receive the full response + `token_accounting` usage. |
| `POST` | `/chat/stream` | Same request body (including optional `"files"` attachments); streams `text/event-stream` SSE progress, job-duration, delta, usage, and done events. |
| `POST` | `/chat/<session_id>/stop` | Cancel that session's in-flight `/chat/stream` turn via `AsyncioExecutor.cancel_current_tasks()`. |
| `DELETE` | `/chat/<session_id>` | Drop a session's in-memory state, `.web_chat_state.json`, and `output/<session_id>/`. |
| `GET` | `/logs` | Retrieve recent server-side session logs (scoped by cookie or `?session_id=`). |
| `GET` | `/chat/<session_id>/logs` | Retrieve server-side execution logs for a specific session. |
| `GET` | `/status` | Liveness probe — `{"status": "live", "backend": "ns"}` (no static model name — see below). |

#### Artifacts & Downloads

All `/artifacts/*` routes honor `?session_id=<id>` (falling back to the `process_architect_session` cookie unless `?new_session=1` is sent, then flat `output/`), and auto-build derived artifacts on demand via `ensure_derived_artifact()`.

| Method | Path | Description |
|---|---|---|
| `GET` | `/artifacts/<name>` | Read-only JSON/XML access for **18 canonical artifact names** (plus aliases): JSON (`process`, `design`, `requirements`, `proposal_response`, `test_specification`, `portfolio_backlog`, `enterprise_architecture` [`ea`, `togaf`], `itsm`, `finops`, `itsm_maturity` [`smm`, `itsm_assessment`], `c2m2` [`c2m2_maturity`, `c2m2_assessment`], `nist_csf` [`nist_csf_2`, `nist_csf_2_0`, `csf`, `nist_csf_assessment`]); raw XML (`cloudarch`); parsed Visio graphs (`process_flow_vsdx`, `design_flow_vsdx`, `cloudarch_vsdx`); parsed MSPDI schedules (`portfolio_backlog_project_plan`, `proposal_response_project_plan`). |
| `GET` | `/artifacts/<name>/download` | Download any of the 12 saved JSON artifacts as a file attachment. |
| `GET` | `/artifacts/documents` | List every generated **`.docx`, `.pptx`, and `.xlsx`** deliverable in the active session directory. |
| `GET` | `/artifacts/documents/<filename>/download` | Download a specific generated `.docx`, `.pptx`, or `.xlsx` deliverable as a file attachment. |
| `GET` | `/artifacts/portfolio_backlog_workbook/download` | Download `portfolio_backlog.xlsx` as a file attachment. |
| `GET` | `/artifacts/cloudarch/download` | Download `cloudarch_drawio.xml` as a file attachment. |
| `GET` | `/artifacts/cloudarch_iac/download` | Download `cloudarch_iac.zip` as a file attachment. |
| `GET` | `/artifacts/<kind>_vsdx/download` | Download exported Visio `.vsdx` (`process_flow_vsdx`, `design_flow_vsdx`, or `cloudarch_vsdx`). |
| `GET` | `/artifacts/<kind>_project_plan/download` | Download MSPDI XML (`portfolio_backlog_project_plan` or `proposal_response_project_plan`). |
| `GET` | `/artifacts/<kind>_pert_cpm/download` | Download PERT/CPM network PNG (`portfolio_backlog_pert_cpm` or `proposal_response_pert_cpm`). |

#### Open Agentic Web & Agent Discovery API

Powered by `network_publishing.py` (Open Agentic Web MVP 0.2) and `process_toolkit.agentic_web` (**70 Agent Cards**, **11 Workflow Definitions**, **21 Artifact Contracts**):

| Method | Path | Description |
|---|---|---|
| `GET` | `/.well-known/agent.json` | Machine-readable A2A / Agentic Web discovery manifest for the orchestrator. |
| `GET` | `/agent-manifest.json` | Open Agentic Web MVP 0.2 manifest of published neuro-san networks. |
| `GET` | `/networks/<name>.network.json` | Open Agentic Web MVP 0.2 network descriptor for a published HOCON network. |
| `GET` | `/agents` | List all 70 Agent Cards (filterable by domain/capability). |
| `GET` | `/agents/<name>` | Retrieve a single Agent Card by name. |
| `GET` | `/agents/<name>/instructions` | Retrieve an agent's live HOCON `instructions` text (auth-protected; powers the WebClient Agent Network tab). |
| `GET` | `/capabilities` | List all declared agent capabilities and skill tags. |
| `GET` | `/workflows` | List all 11 end-to-end Workflow Definitions. |
| `GET` | `/workflows/<workflow_name>` | Retrieve a single Workflow Definition. |
| `GET` | `/artifacts/contracts` | List all 21 structured Artifact Contracts and schema metadata. |
| `GET` | `/artifacts/contracts/<artifact_type>` | Retrieve a single Artifact Contract by type. |

#### SSO & GDPR / CCPA Compliance (`/auth/*`)

| Method | Path | Description |
|---|---|---|
| `GET` | `/auth/providers` | List enabled OAuth2/OIDC SSO providers (Google, Microsoft Entra ID, generic OIDC) and whether SSO is required. |
| `GET` | `/auth/login/<provider_id>` | Initiate browser OAuth2/OIDC authorization redirect. |
| `POST` | `/auth/login/token` | Exchange an ID/access token directly (used by CLI `--login` and API clients). |
| `GET` | `/auth/callback/<provider_id>` | OAuth2/OIDC callback setting the signed SSO session cookie. |
| `GET` | `/auth/session` / `/auth/me` | Return current authenticated user profile and session status. |
| `POST` | `/auth/logout` | Clear the active SSO session cookie. |
| `GET` | `/auth/compliance/notice` | Machine-readable privacy & data-handling notice. |
| `GET` | `/auth/compliance/privacy-policy` | Privacy policy document. |
| `GET` | `/auth/compliance/terms` | Terms of service document. |
| `GET` | `/auth/user/export` | GDPR/CCPA self-service export of the signed-in user's stored session data. |
| `DELETE` | `/auth/user/data` | GDPR/CCPA self-service erasure of the signed-in user's sessions and artifacts. |

`POST /chat` takes a JSON body with a `query` field, an optional `session_id` to continue an existing conversation, and an optional `files` array of base64-encoded attachments (`[{"name": "...", "mime_type": "...", "data_base64": "..."}]`):

```json
{
  "query": "create an End-to-End AI Governance process that includes (RAI + Risk Management + Operating Models + Change Management)",
  "session_id": "optional-existing-session-id"
}
```

It replies with the `session_id` (create a new one if you didn't supply one, or if the one you
supplied is unknown), the original `query`, the agent's `response`, and a `usage` field reporting
how many tokens that turn spent:

```json
{
  "status": "ok",
  "session_id": "2c5689ca-095a-465d-971e-06b18e200ea9",
  "query": "create an End-to-End AI Governance process ...",
  "response": "Successfully generated a professional ISO-formatted Word document: output/End-to-End_AI_Governance_Process.docx",
  "usage": {"prompt_tokens": 18420, "completion_tokens": 3190, "total_tokens": 21610, "model": "gemini-3.8-flash"}
}
```

Unlike the ADK version's single static `MODEL` property, this project's own `token_accounting`
(neuro-san's own built-in, already-aggregated per-request token/cost accounting) reports the REAL
model(s) genuinely invoked that turn, so `model` here can differ turn to turn if different
pipelines/agents in this network are configured against different models. `usage` is `null` if no
model call reported any usage metadata at all. `GET /status` does NOT report a model name the way
the ADK version's does, for the same reason — there is no single static answer to give. The web
client's **Token Usage** tab (see its own README) is what actually consumes this.

The response also sets a `process_architect_session` cookie carrying the same `session_id`, so
browser-based or cookie-aware clients (e.g. a follow-up chat UI) get multi-turn continuity for free
without having to track and resend `session_id` themselves. Send `"new_session": true` without a
`session_id` to ignore the cookie and start a fresh chat, as the web client's **+ New chat** does. Pure REST clients (curl,
server-to-server callers) can instead track and resend `session_id` explicitly — whichever is
supplied wins, and if neither resolves to a known session a fresh one is created and handed back
both ways. Each session keeps its own conversation history server-side, so multiple chats/users can
run concurrently against the same running service (though see the per-session artifact isolation
caveat under [Known issues and caveats](#known-issues-and-caveats)).

Example with curl, preserving the session cookie across calls:

```bash
# First turn -- starts a new session
curl -sk -c cookies.txt -X POST https://localhost:8443/chat \
  -H "Content-Type: application/json" \
  -d '{"query": "create a simple 3-step onboarding process"}'

# Follow-up turn -- reuses the session via the cookie jar
curl -sk -b cookies.txt -X POST https://localhost:8443/chat \
  -H "Content-Type: application/json" \
  -d '{"query": "now add an approval step before go-live"}'

# Or track the session explicitly instead of using cookies
curl -sk -X POST https://localhost:8443/chat \
  -H "Content-Type: application/json" \
  -d '{"query": "now add an approval step before go-live", "session_id": "<session_id from the first response>"}'

# Drop a session's state when you're done with it
curl -sk -X DELETE https://localhost:8443/chat/<session_id>
```

(`-k` above skips certificate verification, appropriate only when testing against the ad-hoc
self-signed certificate -- drop it once you're using a real certificate.)

### Streaming

`POST /chat/stream` takes the exact same request body as `POST /chat`, but instead of blocking
until the whole turn is done and returning one JSON body, it responds with `Content-Type:
text/event-stream` -- a live sequence of `data: {...}\n\n` events as the agent network actually
works, built on neuro-san's own `streaming_chat()` generator, ending with a `"status": "done"` event
carrying the same `response` text `/chat` would have returned:

```
data: {"status": "progress", "origin": "CloudArch_Pipeline", "text": "responding...", "session_id": "..."}

data: {"status": "delta", "text": "Here's a **3-step onboarding", "session_id": "..."}

data: {"status": "delta", "text": "Here's a **3-step onboarding process**:\n\n1. Collect vendor docs", "session_id": "..."}

data: {"status": "done", "response": "Here's a **3-step onboarding process**:\n\n1. Collect vendor docs\n2. ...", "session_id": "...", "usage": {"prompt_tokens": 1840, "completion_tokens": 210, "total_tokens": 2050, "model": "gemini-3.8-flash"}}
```

- `"progress"` events report which sub-agent is currently active, or which tool it's calling --
  useful for showing the user something is actually happening during a long multi-agent turn
  instead of total silence.
- `"pipeline"` events say which pipeline the turn is now working with:
  `{"status": "pipeline", "pipeline": "finops", "label": "FinOps Assessment"}`. One is sent for each
  change within a turn, and none when the front-man answers by itself. It comes from the real routing
  (`coded_tools/common/active_pipeline.py`). The web client shows it as a colored label.
- `"job_started"` / `"job_finished"` events announce a job expected to be slow:
  `{"status": "job_started", "job": "portfolio_backlog", "label": "...", "text": "...",
  "estimated_seconds": 240, "estimate_basis": "default"}`. The estimate is the median of that job's
  last 10 real durations (`output/job_durations.json`, `"estimate_basis": "history"`); until it has
  run once it is a rough 4-minute default. A job counts as long at 30 seconds or more. The web client
  shows these as a progress bar with the estimated time left.
- `"delta"` events carry the answer text **so far** -- always the full current state, not a
  fragment to append -- so a client can just replace whatever it's showing with the latest `text`.
  `"error"` events can appear mid-stream if the turn itself fails after the response has already
  started (HTTP headers, and the 200 status, are already sent by that point, so an error can't
  become an HTTP 5xx -- it has to be communicated in-band like this instead).
- `"done"` also carries `usage` -- same shape, same accumulation, as `/chat`'s own (see above).
- The session cookie is set on the very first byte of the response, same as `/chat`, so it's
  available even though the body itself streams.
- `POST /chat` is unchanged and remains the right choice for a script, `curl`, or any
  server-to-server caller that only wants the final text.

### Stopping a turn

`POST /chat/<session_id>/stop` cancels that session's currently in-flight `/chat/stream` turn:

```json
{"status": "ok", "session_id": "...", "stopped": true}
```

(`"stopped": false` if nothing was actually running -- not an error, just nothing to do.) This is a
**real** cancellation, not merely the client giving up on the HTTP connection: it reaches directly
into the underlying `DirectAgentSession`'s own `AsyncioExecutor`
(`session.session.invocation_context.get_asyncio_executor().cancel_current_tasks()`) and cancels
whatever's genuinely in flight there -- neuro-san's own `streaming_chat()` explicitly documents this
as the intended way to interrupt it. The cancelled turn's own `/chat/stream` response receives one
final `{"status": "stopped", "response": "<partial answer so far>"}` event over the **same,
still-open** connection before it closes. See `chat_stop`/`ChatSession.send_streaming` in `cli.py`.
The web client's Stop button (shown in place of Send while a turn is streaming) is what actually
calls this in practice.

### Process/Design artifacts

`GET /artifacts/<name>` supports all **18 canonical artifact names** (plus aliases) listed in the REST API table above — returning parsed JSON for the 12 schema artifacts (`process`, `design`, `requirements`, `proposal_response`, `test_specification`, `portfolio_backlog`, `enterprise_architecture`, `itsm`, `finops`, `itsm_maturity`, `c2m2`, `nist_csf`), raw drawio XML for `cloudarch`, parsed Visio graph JSON for `process_flow_vsdx`/`design_flow_vsdx`/`cloudarch_vsdx`, and parsed MSPDI schedule JSON for `portfolio_backlog_project_plan`/`proposal_response_project_plan`:

```json
{"status": "ok", "name": "process", "data": { "...": "..." }}
```

Pass `?session_id=<id>` (or rely on the `process_architect_session` cookie) to target a specific web session. Derived artifacts (Visio graphs, MSPDI project plans, PERT/CPM charts) are auto-generated on demand via `ensure_derived_artifact()` when their parent JSON exists; otherwise 404 is returned if the artifact has not been generated yet, or 400 for an unrecognized `name`. This is a raw file read rather than the `process_interface.schema.*` helpers (which fall back to blank templates). The web client's **Artefact Browser** tab consumes this endpoint.

### Downloading generated artifacts

Three ways to get a local copy of a generated Word document, the cloud architecture diagram, or the
generated IaC zip, sharing the same underlying resolution/copy logic
(`coded_tools/common/artifact_downloads.py`):

**In chat (natural language)** -- the top-level orchestrator's `download_artifact` tool. Just ask,
e.g. *"download the cloud architecture diagram to /tmp"*, *"save the Terraform zip to ~/Downloads"*,
*"save the design doc to my Desktop"*, *"export it to ~/Downloads/report.docx"*. `target` is
resolved from what you said: a phrase containing "cloudarch"/"diagram"/"architecture" means the
diagram; a phrase containing "iac"/"terraform"/"cloudformation"/"pulumi"/"infrastructure"/"infra"
means the IaC zip; an exact or partial filename match means that document; omitted/vague ("the
document"/"it") means whichever document was generated most recently. If nothing matches, the tool
reports exactly what IS available rather than guessing. **This writes a file to the filesystem of
whatever machine is running the agent process** -- on a local CLI session that's your own machine,
no different from copying the file yourself; see [Known issues and caveats](#known-issues-and-caveats) for why this needs
reconsidering before this agent is ever served to a remote client that isn't also the person
operating the server.

**CLI control lines** (interactive/`-f` modes only -- see [Using the Agent Locally](#using-the-agent-locally)) --
`list` (or `ls`) shows every generated document plus the cloud architecture diagram, with size and
modified time; `download <filename> [destination]` copies one out, `destination` defaulting to the
current working directory. `filename` is exactly what `list` just printed (documents have no fixed
name -- see below). Neither touches the agent; both are plain local file operations handled before
anything would be sent to the LLM.

**REST API** (for the web client's own download buttons) --

```
GET /artifacts/documents
{"status": "ok", "documents": [
  {"filename": "Vendor_Onboarding.docx", "size_bytes": 48213, "modified": "2026-10-24T21:46:38Z"},
  {"filename": "Vendor_Onboarding.pptx", "size_bytes": 112408, "modified": "2026-10-24T21:46:39Z"},
  {"filename": "c2m2_questionnaire.xlsx", "size_bytes": 94112, "modified": "2026-10-24T21:46:40Z"}
]}

GET /artifacts/documents/<filename>/download               # .docx, .pptx, or .xlsx bytes, as an attachment
GET /artifacts/cloudarch/download                          # cloudarch_drawio.xml bytes
GET /artifacts/cloudarch_iac/download                      # cloudarch_iac.zip bytes
GET /artifacts/<json_name>/download                        # any of the 12 saved JSON artifacts (process, design, requirements, proposal_response, test_specification, portfolio_backlog, enterprise_architecture, itsm, finops, itsm_maturity, c2m2, nist_csf)
GET /artifacts/portfolio_backlog_workbook/download         # portfolio_backlog.xlsx
GET /artifacts/process_flow_vsdx/download                  # exported process flow .vsdx
GET /artifacts/design_flow_vsdx/download                   # exported design flow .vsdx
GET /artifacts/cloudarch_vsdx/download                     # exported cloud architecture .vsdx
GET /artifacts/portfolio_backlog_project_plan/download     # portfolio_backlog_project_plan.xml (MSPDI)
GET /artifacts/proposal_response_project_plan/download     # proposal_response_project_plan.xml (MSPDI)
GET /artifacts/portfolio_backlog_pert_cpm/download         # portfolio_backlog_pert_cpm.png
GET /artifacts/proposal_response_pert_cpm/download         # proposal_response_pert_cpm.png
```

A generated document's filename is never fixed -- each one is named after whatever process/design
name was actually generated (`safe_filename_component(name) + ".docx"`), so `output/` can hold
several at once and "what documents exist" has to be a directory listing, not a known path.
`<filename>/download` validates the name stays strictly inside `output/` (realpath + containment
check, not just a string pattern) before serving it. Subject to the same auth/rate-limiting as every
other route except `/status`.

**Saving/resuming a process or design (download then re-upload)** -- `GET /artifacts/process/
download`/`GET /artifacts/design/download` (web client: the **Artefact Browser** tab's own "Download JSON" button) save the exact, current
`process_data.json`/`design_data.json`.
Re-attaching that exact file to a later chat turn -- the composer's existing "attach file(s)" button,
the same mechanism as any other upload, no separate UI -- resumes work on it: `Process_Import_Agent`/
`Design_Import_Agent` recognize an attachment literally named `process_data.json`/`design_data.json`
and restore it **verbatim** (no LLM re-derivation of its fields) rather than running it through their
normal prose-extraction flow, after the same overwrite-confirmation step a fresh import already asks
for. If the uploaded file fails schema validation (e.g. hand-edited into an invalid shape), the
agent reports the exact issues and asks for a corrected re-upload rather than guessing field values
to force it to pass.

**Saving/resuming a requirements summary** works the same way but through one network instead of
two: `GET /artifacts/requirements/download` (web client: the **Artefact Browser** tab's dropdown, set to **Requirements JSON**)
saves the exact, current `requirements_summary.json`. Re-attaching it to a later chat turn is
recognized by `Requirements_Summary_Agent` itself (not a separate import network -- it already reads
a directory and already calls `save_requirements_summary` directly, with no review loop to bypass,
so the literal-restore check is just one more step in its own instructions), which restores it
**verbatim** rather than re-summarizing it as prose. Unlike process/design, `requirements_summary.json`
has no JSON Schema validation at all (by design -- see `process_toolkit.schema.requirements_json`),
so there is no "failed validation" rejection case here; any JSON object containing a
`requirements_register` (or old-format) key is accepted as-is.

**Saving/resuming a proposal response** works the same way: `GET /artifacts/proposal_response/
download` (web client: the same tab's dropdown, set to **Proposal Response JSON**) saves the exact, current
`proposal_response.json`. Re-attaching it to a later chat turn is recognized by
`Proposal_Response_Pipeline` itself (same reasoning as `Requirements_Summary_Agent` -- it already
calls `save_proposal_response` directly, with no review loop to bypass), which restores it
**verbatim** rather than re-drafting it. Also no JSON Schema validation on the save path (see
`process_toolkit.schema.proposal_response_json`); any JSON object containing a `compliance_matrix`
key is accepted as-is.

**Downloading (but not resuming) a test specification**: `GET /artifacts/test_specification/
download` (web client: the same tab's dropdown, set to **Test Specification JSON**) saves the
exact, current `test_specification.json`. Unlike the four artifacts above, this one is
**download-only** -- the pipeline's own main agent never reads a directory or an uploaded file
itself (it only ever reads the already-saved requirements/design/cloudarch artifacts directly; its
own `Ensure_Requirements_Summary_Agent` pre-stage reads a directory only to extract a REQUIREMENTS
SUMMARY, never a `test_specification.json`), so there is no literal-restore step anywhere in this
pipeline's own instructions to recognize a re-attached `test_specification.json`. Re-attaching it to
a later chat turn has no special handling; it is not currently possible to resume a test
specification the way a process/design/requirements summary/proposal response can be.

The cloud architecture diagram works the same way: `GET /artifacts/cloudarch/download` (web client:
the **Cloud Architecture** tab's own "Download XML" button) saves the exact, current
`cloudarch_drawio.xml`. Re-attaching it to a later chat turn -- "use this architectural diagram for
further questions", or any import/restore phrasing -- is recognized by `CloudArch_Import_Agent`,
which restores it **verbatim** (byte-for-byte, no re-generation) rather than treating it as source
material to redesign from, after the same overwrite-confirmation step.

### Per-session output isolation

`-d --flask` only (not plain `ns run` -- see [Known issues and caveats](#known-issues-and-caveats)). Every file a turn
generates (`process_data.json`/`design_data.json`, `cloudarch_drawio.xml`, generated `.docx`
documents, `pipeline.lock`, everything under `process_toolkit.paths`) is written under
`output/<session_id>/` instead of flat `output/`, where `<session_id>` is the same server-minted id
already returned as `"session_id"` in every `/chat`/`/chat/stream` response and set as the
`process_architect_session` cookie -- two concurrent web sessions can no longer read or overwrite
each other's artifacts. `GET /artifacts/*` and the download routes above resolve the same way, via
that same cookie; a caller with no session cookie at all (e.g. a direct API client that never called
`/chat` first) falls back to flat `output/`, unchanged from before this existed.

The interactive/`-f`/plain CLI modes are unaffected -- they never had more than one `ChatSession`
alive at a time, so there was no cross-session collision to fix there, and they still write straight
to flat `output/`.

A background thread sweeps `output/` for session directories untouched for `SESSIONMAXAGEDAYS` (env
var, default `3`), checking every `SESSIONPURGEINTERVALSECONDS` (env var, default `3600`, hourly) --
started once when `-d --flask` boots. A session directory with a request currently in flight is never
purged regardless of how stale it looks. `DELETE /chat/<session_id>` also removes that session's
directory immediately, rather than waiting for the next sweep.

For restart recovery, each web conversation's `chat_context` and `sly_data` are atomically saved in
`output/<session_id>/.web_chat_state.json` after each completed turn. Keep `output/` on durable
storage if chats must survive backend restarts. Idle eviction closes only the in-memory neuro-san
session; the snapshot remains available to restore it. The normal session-age purge and
`DELETE /chat/<session_id>` remove the snapshot along with that session's artifacts. Conversations
created before this persistence was enabled cannot be recovered if they are no longer in memory.

### Browser client

[`samples/WebClient/ProcessEngineering`](../../WebClient/ProcessEngineering/README.md) is a small
static chat UI (no build step, no server of its own) for this REST API, including an **Artefact
Browser** tab that hierarchically browses whichever artifact `GET /artifacts/<name>` above returns.
It also works unmodified against the ADK version's own `-d` mode, which exposes an identical
contract -- point it at whichever backend's Base URL you're running.

The service responds to cross-origin requests (reflecting the caller's `Origin` header on every
response, including the `OPTIONS` preflight) so that static page can call it directly from a
browser without a proxy in front. This doesn't widen the service's actual exposure: the web client
authenticates each turn via an explicit `session_id` in the request body rather than a cross-origin
cookie, and every route is still gated by `WEBAPIKEY`/`WEBRATELIMITPERMINUTE` exactly as above.

---

## Docker Usage

Build from the **repository root** (required because the Dockerfile copies `shared/process_interface` and `shared/process_toolkit` from the monorepo):

```bash
docker build -f samples/Neurosan/ProcessEngineering/Dockerfile -t processengineering-neurosan .
```

Run container (persist output to local `output/` directory):

```bash
docker run --rm \
  -p 8080:8080 \
  -v "$(pwd)/output:/app/samples/Neurosan/ProcessEngineering/output" \
  -e GOOGLE_API_KEY="${GOOGLE_API_KEY}" \
  processengineering-neurosan
```

Notes:
- Ensure your host `output/` folder is writable by the container's non-root user.
- The image's default command runs `ns run --server-only` — the neuro-san HTTP/chat API on `:8080`,
  without the nsflow UI. To get the nsflow UI too, override the command and publish `:4173`:
  ```bash
  docker run --rm -p 8080:8080 -p 4173:4173 \
    -v "$(pwd)/output:/app/samples/Neurosan/ProcessEngineering/output" \
    -e GOOGLE_API_KEY="${GOOGLE_API_KEY}" \
    processengineering-neurosan \
    uv run ns run
  ```
- To run the ADK-parity Flask REST API + built-in WebClient instead:
  ```bash
  docker run --rm -p 8080:8080 \
    -v "$(pwd)/output:/app/samples/Neurosan/ProcessEngineering/output" \
    -e GOOGLE_API_KEY="${GOOGLE_API_KEY}" \
    -e WEBAPIKEY="change-me" \
    processengineering-neurosan \
    uv run python cli.py -d --flask --http -s 0.0.0.0 -p 8080
  ```
- Pass whichever provider key you're using via `-e` (`GOOGLE_API_KEY`/`ANTHROPIC_API_KEY`/
  `OPENAI_API_KEY`/`OPENROUTER_API_KEY`/etc.) — never bake one into the image.
- The container builds and starts cleanly with no LLM key set too; you'll only hit the "no LLM API
  key configured" wall once you actually chat with it.

### Self-Contained Local Ollama Server (`Dockerfile.ollama`)

A dedicated multi-process Dockerfile is provided that runs the **Ollama daemon**, pulls an appropriate model (default: `llama3.2`), and starts the **NeuroSAN Flask service** on port `8080` orchestrated via `supervisord`. No external API keys or remote connections are needed.

Build from repository root:

```bash
docker build \
  -f samples/Neurosan/ProcessEngineering/Dockerfile.ollama \
  -t processengineering-neurosan-ollama .
```

Run container:

```bash
docker run --rm \
  -p 8080:8080 \
  -p 11434:11434 \
  -v "$(pwd)/output:/app/samples/Neurosan/ProcessEngineering/output" \
  processengineering-neurosan-ollama
```

To run with a different Ollama model (e.g. `qwen2.5:7b` or `mistral`) and map container port `8080` to host port `8081`:

```bash
docker run --rm \
  -p 8081:8080 \
  -p 11434:11434 \
  -e HOST=0.0.0.0 \
  -e ALLOWINSECUREWEBSERVICE=true \
  -e OLLAMA_MODEL="qwen2.5:7b" \
  -v "$(pwd)/output:/app/samples/Neurosan/ProcessEngineering/output" \
  processengineering-neurosan-ollama
```

To persist downloaded Ollama models across container restarts, mount `/home/neurosan_process_user/.ollama`:

```bash
docker run --rm \
  -p 8080:8080 \
  -p 11434:11434 \
  -v ollama_models:/home/neurosan_process_user/.ollama \
  -v "$(pwd)/output:/app/samples/Neurosan/ProcessEngineering/output" \
  processengineering-neurosan-ollama
```

---

## Sample Prompts

The following are sample prompts you can use to...
- Creating new processes
- Update existing processes
- Investigate existing processes
- Reviewing "what-if" scenarios on existing processes
- Running simulations on process flows to detect issues, bottlenecks or optimisation issues

### Creating Processes
- "Create an Enterprise Architecture and Business Enterprise Architecture SDLC process to track EA decisions, outcomes, and progress, with escalation flows."
- "Design a detailed business process for handling inventory stock-outs in a retail environment."
- "Create an SDLC and release process for a WebDev application with microservices using an Agile Scrum base."
- "Please create me a data governance and management process strategy for managing corporate data that will be used in AI strategies."
- "Please create me an SDLC process for developing products at the Enterprise/Program-level using the latest Agile SAFe framework, including program-level management, release train management, big room planning, and dependency handling between groups."
- "Act as a Pharma COO and Architect to design an end-to-end Level 0 Value Chain for a drug development company, covering the lifecycle from Discovery and Pre-Clinical testing through Clinical Development, Regulatory approval, Manufacturing, and Commercial market access."
- "Create a process flow for planning, provisioning, and executing an Antarctic scientific research expedition."
- "Read the files in ./vendor-docs and create a process for onboarding new vendors." *(reads every supported file in that directory as source material instead of/alongside direct chat text — see "File-Based Requirements Extraction" above)*
- "Use the saved requirements summary to create a process for onboarding new vendors." *(reuses a requirements summary saved earlier via `requirements_summary` — see below — instead of re-reading the original documents)*

### Reviewing or Querying Existing Processes
- "Tell me what happens when a security audit is triggered?"
- "What roles are needed for a sprint planning session?"
- "Who is responsible for the escalation process being closed?"
- "Describe the overall process flow"
- "Using the Process Consultant, review the process and let me know of any issues areas relative to SAFe 4.0 standards."

### Running What-If Scenarios on Existing Processes
- "What would happen if a security audit failed?"
- "What would be the impact on a delivery if releases did not happen on time?"
- "I need to look at the security reviews on the process - where do they need to be added?"

### Applying Updates to Existing Processes & Regenerating the Documentation
- "Update the process to add security reviews at key stages"
- "Add a code review process to the development steps"
- "Modify the process to add test quality review steps prior to releases being done"

### Running Simulations
- "Dry-run the process and identify any issues"

### Adhoc Commands
- "Regenerate the process document" *(uses `regenerate_document` -- see below)*

---

## Sample Prompts — Design Documents

The following are sample prompts for the design-document (HLD/LLD/Combined architecture) side of the pipeline:
- Creating new design documents (HLD, LLD, or Combined)
- Querying or reviewing an existing design document
- Reviewing "what-if" scenarios on an existing design document
- Running the four-dimension (resilience/scalability/security/latency) architecture simulation
- Updating an existing design document and regenerating the documentation
- Generating or regenerating a cloud architecture diagram from a design document
- Modifying an existing cloud architecture diagram via natural language
- Querying or reviewing an existing cloud architecture diagram
- Running a resilience/scalability/latency simulation over an existing cloud architecture diagram

### Creating Design Documents
- "Create a High-Level Design document for a ServiceNow-based Configuration Management and Discovery platform covering AWS and on-premises MID Server clusters, ECC Queue, and Identification & Reconciliation Engine, including component dependencies, integration points, availability targets, and a risk register."
- "Design a Combined HLD/LLD document for a payments microservices platform on AWS, including component-level interfaces, technology stack, security architecture (authN/authZ, data protection, compliance standards), and scalability/performance targets."
- "Create a Low-Level Design document detailing the internal components, sequence flows, and interfaces of the notification service described in our existing HLD."
- "Act as a Cloud Solutions Architect and produce a design document for a data lake ingestion platform on AWS, including scalability strategy (auto-scaling groups, sharding), security architecture, and compliance mapping to ISO/IEC 27001 and applicable data-protection standards."
- "Scan the documents in ./architecture-notes and design a system for our new order management platform." *(file-based requirements extraction, same as the process-side example above)*
- "Design a Combined HLD/LLD using the saved requirements summary, including any inferred requirements." *(reuses a saved requirements summary and opts in to its inferred/derived requirements — otherwise they're never used by the generator; see below)*

### Reviewing or Querying Existing Design Documents
- "Which components does the Identification & Reconciliation Engine depend on?"
- "What is the declared availability target for this architecture?"
- "Who owns the PAM/CyberArk integration in this design?"
- "Describe the overall system context and its external systems."
- "Using the Design Consultant, review the design and flag any gaps against our security architecture requirements."

### Running What-If Scenarios on Existing Design Documents
- "What if the AWS MID Server cluster region goes down — what else is affected?"
- "What would happen if the ServiceNow ECC Queue became unavailable for an hour?"
- "If the PAM/secrets vault integration is compromised, which components and stakeholders are impacted?"

### Running Design Architecture Simulations
- "Run a simulation on the design to check for resilience, scalability, security, and latency issues."
- "Can you check this architecture for single points of failure and scalability bottlenecks?"
- "Is this design's security and compliance posture adequate, and are there any latency risks in the longest dependency chain?"

### Applying Updates to Existing Design Documents & Regenerating the Documentation
- "Update the design to add a secondary AWS region for the MID Server cluster for resilience"
- "Add an explicit auto-scaling strategy for the Identification & Reconciliation Engine"
- "Modify the design to document a compliance control for the discovery service accounts risk"

### Generating or Regenerating Cloud Architecture Diagrams
- "Generate a cloud architecture diagram for the current design document"
- "Regenerate the architecture diagram to reflect the updated component list"

### Modifying Cloud Architecture Diagrams via Natural Language
- "Add a WAF in front of the load balancer in the architecture diagram"
- "Update the cloud diagram to include a Redis cache between the API and the database"

### Reviewing or Querying Existing Cloud Architecture Diagrams
- "What does this cloud architecture diagram show?"
- "What connects to the load balancer in the diagram?"
- "Review the current diagram for best-practice gaps — is there anything missing for security or observability?"

### Running Cloud Architecture Diagram Simulations
- "Simulate a failure in this cloud architecture diagram — what are the single points of failure?"
- "Will the architecture in the diagram scale under load?"
- "Do a dry run of this cloud architecture diagram"

### Running Cloud Architecture Diagram Attack Simulations
- "If an attacker compromises the public API Gateway, what could they reach?"
- "Run a threat model / pentest against this cloud architecture diagram."
- "Red-team this cloud architecture — what's the blast radius of a credential compromise?"

### Estimating Cloud Architecture Costs & Generating Infrastructure-as-Code (IaC)
- "Estimate the monthly cost of this diagram and identify the best optimization opportunities."
- "Use the `Standard_D2s_v3` VM in `eastus` for the application server and ground its estimate in the Azure price catalog."
- "Estimate an EC2 `m5.xlarge` in `us-east-1` and a GCE `n2-standard-4` in `us-central1`."
- "Generate Terraform Infrastructure-as-Code implementing the current cloud architecture diagram and zip it for download."
- "Create AWS CloudFormation YAML (or Azure Bicep / Pulumi Python) for the attached `cloudarch_drawio.xml`."

### Exporting Visio (`.vsdx`) Diagrams & Importing Images Directly
- "Export our saved process flow diagram as a Visio `.vsdx` file."
- "Export our cloud architecture diagram as Visio."
- "Import the flowchart image `./diagrams/onboarding_swimlane.png` directly into `process_data.json`."
- "Translate the attached cloud architecture screenshot into an editable `cloudarch_drawio.xml` diagram."

### Enterprise Agile Portfolio Backlog & Microsoft Project / PERT-CPM Plans
- "Generate an Enterprise Agile Portfolio Backlog and Excel costing workbook from our saved design document."
- "Turn our saved FinOps (or ITSM Maturity / C2M2 / NIST CSF 2.0) assessment recommendations into a prioritized portfolio backlog."
- "Export a Microsoft Project (MSPDI XML) schedule and PERT/CPM critical-path diagram from our portfolio backlog targeting an 8-month delivery window."
- "Review our exported project plan for timescale compliance, holiday exceptions, and resource concurrency."

### Enterprise Architecture (ADM Phases A–G) & Operational ITSM
- "Generate Enterprise Architecture artifacts (Architecture Vision and Architecture Definition documents) from our saved design."
- "Run a what-if impact analysis on our saved Enterprise Architecture if our core identity provider is replaced."
- "Create an ITSM process document covering Incident, Problem, Change, Request Fulfillment, SLAs, light CMDB, and RACI governance for a 24/7 SaaS operations team."
- "Import our existing ITSM runbooks from `./itsm-runbooks` and run a structural risk and coverage simulation."

### Longitudinal Assessment Baselines, Chat Downloads & Pipeline Recovery
- "Save the current C2M2 (or FinOps / ITSM Maturity / NIST CSF 2.0) assessment as baseline `Q1-2026`."
- "Compare our current NIST CSF 2.0 assessment against the `Q1-2026` baseline."
- "Download the latest assessment Word report (or Excel workbook / PowerPoint deck / Terraform zip) to `~/Downloads`."
- "Clear any stale pipeline lock."

---

## Sample Prompts — Standalone Requirements Extraction & Review

These prompts use `requirements_summary` and `requirements_consultant` directly, without running
any process/design/architecture creation pipeline. Useful when you want to extract and review
requirements from a pile of documents before deciding what to build from them.

### Reading & Summarizing Files

- "Read the files in ./vendor-docs and summarize the requirements."
- "Just read the files in that folder and summarize the requirements to the screen."
- "Scan ./architecture-notes and extract the requirements into a requirements summary file for later use."

Each run reports a plain-language narrative in chat (goals, requirements, constraints, and any
flagged conflicts/priorities/clarifications/inferred requirements/coverage gaps) and saves a
structured, traceable requirements register to `output/requirements_summary.json` — every
requirement gets a stable id (`FR-*`/`NFR-*`/`GOAL-*`/`CON-*`), the source file(s) it came from, and
concrete acceptance criteria where testable.

### Reviewing a Saved Requirements Summary

- "What's in the saved requirements summary?"
- "Review the requirements summary for conflicts."
- "Are there any conflicting requirements in the saved summary?"
- "What's the priority of the requirements we extracted?"
- "Which requirements need further clarification?"
- "What inferred or derived requirements did you identify, and why?"
- "What areas aren't covered at all by the source material?"

### Reusing a Saved Requirements Summary in a Creation Request

- "Create a process using the saved requirements summary."
- "Design a system using the saved requirements summary, including any inferred requirements." *(the
  "including any inferred requirements" phrasing is required to opt in — otherwise inferred/derived
  requirements are never used to drive scope, by design.)*

### Reviewing Requirements Quality

- "Review the requirements for quality."
- "Are these requirements reasonable?"
- "Audit the saved requirements against SRS best practice."
- "Review the requirements and fix any issues you find." *(`requirements_reviewer` is intent-gated —
  read-only by default, applies only mechanical, well-grounded corrections when the request
  explicitly asks for a fix as well as a review.)*

---

## Sample Prompts — Requirements Document Creation & Proposal Responses

These prompts synthesize a brand-new requirements register (`requirements_doc_pipeline`) or draft a
formal Response to Proposal/RFP (`proposal_response_pipeline`), as opposed to the standalone
file-reading mode above.

### Creating a Requirements Document

- "Create a requirements document for a new payments API, covering PCI-DSS and GDPR."
- "Draft a requirements register for an onboard flight-safety system, grounded in DO-178C."
- "Review the documents in ./rfp-docs and create a requirements management document."

### Drafting a Proposal Response

- "Respond to this RFP -- our solution offers a cloud-native vendor portal with 24/7 support and a
  proven track record in retail." *(after the RFP's requirements were already summarized)*
- "Draft our proposal response. We propose a fixed-price implementation plus an annual subscription."
- "Analyze the RFP in ./rfp-docs and draft our response -- we offer a cloud-native vendor portal with
  24/7 support." *(no prior requirements-summary run needed -- the pipeline analyzes the directory
  itself first, in the same turn.)*

### Reviewing a Saved Proposal Response

- "What's in the saved proposal response?"
- "What's our compliance status on FR-003?"
- "What's the pricing approach in the response?"
- "What open questions were flagged for the client?"
- "Review the proposal response for quality." / "Audit the compliance matrix for honesty."
- "Review the proposal response and fix any issues you find." *(same intent-gated read-only-by-default
  behavior as the requirements reviewer, above.)*

---

## Sample Prompts — Test Specification

These prompts use `test_specification`, `test_consultant`, and `test_reviewer` to generate, review,
and audit test cases that validate whichever of the saved requirements summary, design document,
and cloud architecture diagram currently exist. Unlike the creation prompts above,
`Test_Specification_Pipeline` never takes an inline description -- it always reads whichever of the
three other saved artifacts are present, and reports if none are found. If no requirements summary
is saved yet AND the request also names a directory of source files, it analyzes and saves one
itself first (same auto-analyze pattern as `proposal_response_pipeline`).

### Generating a Test Specification

- "Create a test specification for the saved requirements."
- "Generate test cases that validate the design and cloud architecture."
- "Write a test plan covering what we've saved so far."
- "Import the requirements from ./rfp-docs and create a test specification to drive TDD for the
  system implementation." *(no prior requirements-summarization run needed -- the pipeline analyzes
  `./rfp-docs` itself first, then generates and renders the test specification in the same call.)*

Each run reports which source artifacts it tested against, how many test cases it generated and of
what types, and any coverage gaps/risks/open questions, saves a structured, traceable test
specification to `output/test_specification.json` -- every test case gets a stable id (`TC-*`), a
concrete expected result, and a `traces_to` pointing at the specific requirement/component it
validates, with mandatory positive/negative pairing for security-relevant requirements and
quantified SLA criteria for performance targets -- and renders the final Word document, all in the
same call.

### Reviewing a Saved Test Specification

- "What's in the saved test specification?"
- "What test cases cover the payment processing requirement?"
- "What's not yet covered by a test case?"
- "What testing risks were flagged?"

### Auditing Test Specification Quality

- "Review the test specification for quality."
- "Are these test cases actually verifiable?"
- "Audit the coverage claims against the actual test cases."
- "Review the test specification and fix any issues you find." *(same intent-gated
  read-only-by-default behavior as the other reviewer agents.)*

### Regenerating the Test Specification Document

- "Regenerate the test specification document." *(the original creation request already rendered
  one -- this is for re-rendering AFTER a later reviewer fix, same as the requirements and
  proposal-response documents' own regeneration mechanism.)*

---

## Sample Prompts — Importing Existing Process/Design Documents

These prompts use `process_import` and `design_import` to bring an **already-written** process or
design document into the toolkit, as opposed to creating a new one from a brief. The directory's
contents ARE the finished artifact to extract, not background context for something new — contrast
with the "File-Based Requirements Extraction" examples above, which feed a directory into a *new*
creation request in the same sentence.

### Importing an Existing Process

- "Import the process documented in ./legacy-sops as a process document."
- "Scan ./runbooks and ingest whatever process is described there."
- "Load the onboarding process in ./old-process-docs and bring it into the toolkit."

### Importing an Existing Design Document

- "Load the design in ./old-hld-doc and bring it into the toolkit."
- "Import the architecture documented in ./legacy-design-notes as a design document."
- "Convert the LLD in ./notification-service-lld into our design document format."

Each run reads every supported file in the directory, faithfully extracts what it already says
(inferring only what the material clearly implies — never inventing steps, components, or decisions
it doesn't support), normalizes the result against the real schema, validates it, and persists it to
`output/process_data.json` or `output/design_data.json`. If a baseline with that name already exists,
the agent asks for confirmation before overwriting it rather than silently replacing it. Once
imported, the document is available to every other process/design network exactly as if it had been
generated from scratch — e.g. follow up with "review this process for compliance" or "simulate this
design for resilience and scalability."

---

## Sample Prompts — FinOps, ITSM Maturity, C2M2 & NIST CSF 2.0 Assessments & Inline Chat Graphics

The Process Architect WebClient renders fenced ```` ```chart ```` and ```` ```diagram ```` JSON blocks directly inside chat replies as interactive, expandable, PNG-exportable SVG visuals — and can also hydrate live saved session artifacts (`finops`, `itsm_maturity`, `c2m2`, `nist_csf`, `cloudarch`, Visio `.vsdx`, MMP/ProjectLibre Gantt, and PERT/CPM PNGs) inline.

### FinOps Assessment & Inline Visuals

- "I am running a partially blind interview with a FinOps lead on Azure (not sure which services they use yet) to validate their self-assessment. Give me practical behavioral questions and 'show me' checks."
- "Give me an objective suggested Crawl/Walk/Run maturity rating based on the notes we gathered so far and compare it against their self-assessment."
- "Show me our FinOps maturity gauge in chat."
- "Plot our 4 FinOps Foundation domains vs. target and benchmark as a horizontal bar chart."
- "Show our FinOps 5-Lens radar chart (Knowledge, Process, Metrics, Adoption, Automation) in chat."
- "Show a RAG heatmap of our FinOps capabilities comparing current vs. target."
- "Show our 12-month cloud spend savings waterfall bridge in chat."
- "Plot our FinOps recommendations on an Effort vs. Impact 2x2 prioritization matrix."
- "Show our cloud spend distribution as a donut chart."
- "Show our saved FinOps dashboard visuals directly in chat." *(live session embed: `artifact: "finops"`, views: `dashboard`, `gauge`, `domains`, `radar`)*

### Vendor-Neutral ITSM Maturity Assessment & Inline Visuals

- "I am preparing for a discovery session with an ITSM lead and Service Desk manager to validate their maturity self-assessment. Give me practical field questions and Fragile Heroics red flags."
- "Suggest an objective ITSM maturity rating (Initial to Optimizing) from our discovery notes so far and flag any Fragile Heroics."
- "Show our ITSM maturity gauge in chat."
- "Show the ITSM practice maturity and confidence RAG heatmap."
- "Show our ITSM 5-Dimension radar chart (Governance, Process, People, Automation, Metrics)."
- "Plot our 4 ITSM domains comparing current vs. target vs. benchmark."
- "Show the 12-month IT Ops operational efficiency waterfall bridge."
- "Show our 3-year ITSM maturity trajectory line chart (2026–2028)."
- "Draw our Major Incident (P1) triage and escalation swimlane in chat."
- "Show our ITSM modernization roadmap as a Gantt chart."
- "Embed our saved ITSM maturity dashboard directly in chat." *(live session embed: `artifact: "itsm_maturity"`, views: `dashboard`, `gauge`, `heatmap`, `radar`)*

### C2M2 v2.1 & NIST CSF 2.0 Cybersecurity Assessments & Inline Visuals

- "I am interviewing a CISO and an OT operations head to validate their C2M2 self-assessment. Give me practical questions and 'show me' checks."
- "Suggest an objective C2M2 MIL0–MIL3 rating from our discovery notes and flag any Fragile Heroics or Paper Compliance."
- "ASSET-3a, ASSET-3b and ASSET-3c are largely implemented; ASSET-3d is partially implemented. Record that in our C2M2 self-evaluation."
- "Show our C2M2 maturity gauge and objective heatmap in chat." *(live session embed: `artifact: "c2m2"`, views: `dashboard`, `gauge`, `heatmap`, `radar`)*
- "Give me an objective NIST CSF 2.0 Tier 1–4 rating for our saved assessment and compare it with their self-assessment."
- "PR.AT-01 is fully implemented and PR.AT-02 is largely implemented. Record that in our NIST CSF 2.0 self-evaluation."
- "Embed our saved NIST CSF 2.0 dashboard directly in chat." *(live session embed: `artifact: "nist_csf"`, views: `dashboard`, `gauge`, `heatmap`, `radar`)*
- "What if we reach 98% MFA coverage and 92% critical patch SLA in our C2M2 simulation?"
- "Turn our saved NIST CSF 2.0 assessment recommendations into a remediation backlog and project plan."

### Cross-Domain Diagrams & Live Session Artifact Embeds

- "Show our transformation plan as a PERT/CPM network diagram highlighting the critical path."
- "Draw our FinOps & ITSM telemetry reference architecture in chat."
- "Embed our saved cloud architecture diagram in chat." *(live session embed: `artifact: "cloudarch"`)*
- "Show the Visio process diagram inline in chat." *(live session embed: `artifact: "process_flow_vsdx"` / `"design_flow_vsdx"` / `"cloudarch_vsdx"`)*
- "Show our project plan Gantt and PERT/CPM diagram in chat." *(live session embed: `artifact: "portfolio_backlog_project_plan"` / `"portfolio_backlog_pert_cpm"`)*

### Guided Turn-by-Turn Self-Assessment (Agent-Driven SME Interview)

- "Start a guided FinOps self-assessment for Contoso Retail and ask me the questions one at a time."
- "Walk me through just Cost Allocation, Rate Optimization, and Governance in our FinOps assessment — ask one question per turn."
- "Start a guided ITSM maturity self-assessment for Apex Global and interview me step by step on what's still outstanding."
- "Start a guided C2M2 self-assessment covering only THREAT, ACCESS and RESPONSE, one question at a time."
- "Walk me through a guided NIST CSF 2.0 self-assessment for Govern and Protect."
- *(During any turn)*: Answer with what you know, say **"Not known"** to record an honest verification gap without guessing, say **"N/A"** to exclude an out-of-scope area, or say **"That's all I have — finish and generate the rating and deliverables"** at any point to compute objective ratings and build `.docx`, `.pptx`, and `.xlsx` in lockstep.

### Updating Assessment JSON from Chat & Regenerating All Assets

- "Record our agreed Rate Optimization score (3.4, High confidence), Cost Allocation 5-Lens scores (3/2/3/2/1), and the non-prod tagging finding into `finops_data.json`, and regenerate the Word report, PowerPoint deck, and Excel workbook."
- "Commit the suggested objective ratings from our ITSM discovery notes, update Incident Management 5-Dimension scores to 3/3/3/2/3, exclude out-of-scope uncovered areas, and regenerate all ITSM deliverables."
- "Regenerate the FinOps assessment report and deliverables from the saved JSON."
- "Regenerate the ITSM maturity assessment report and assets from the saved JSON."
- "Update MFA coverage to 91% in our C2M2 assessment and apply the critical infrastructure weights."
- "Regenerate the C2M2 assessment report from the saved JSON."
- "Regenerate the NIST CSF 2.0 assessment report from the saved JSON."

---

## Running the document generator manually

To regenerate deliverables directly from any of the **11 saved JSON schemas** on disk (`process`,
`design`, `requirements`, `proposal_response`, `test_specification`, `portfolio_backlog`,
`enterprise_architecture`, `itsm`, `finops`, `itsm_maturity`, `c2m2`, `nist_csf`) — no
re-analysis, no compliance/simulation review, and the saved JSON itself is never modified — talk to
the `regenerate_document` network:

```bash
uv run python cli.py --agent regenerate_document -i "Please regenerate the process document."
uv run python cli.py --agent regenerate_document -i "Regenerate the design document."
uv run python cli.py --agent regenerate_document -i "Regenerate the C2M2 assessment report and deliverables."
```

It auto-detects which schema artifacts exist on disk (or targets the schema you name) and regenerates
the Word `.docx` along with companion 16:9 executive decks (`.pptx`, across the 8 deck-enabled
domains) and assessment Excel workbooks (`.xlsx`) via `process_interface.docgen.generation`. The
top-level front-man (`process_architect`) also routes any "regenerate the document" request here
automatically.

---

## Tuning Instructions

To modify the instructions used for the LLMs, see the `registries/<name>.hocon` file for the
relevant network and edit the agent's own `"instructions"` text as appropriate (or shared include
fragments under `registries/`).

---

## Document Theming

Generated Word documents (`.docx`) and executive decks (`.pptx`) automatically apply the built-in
**"Corporate Standard"** visual theme defined in Python at
`shared/process_toolkit/src/process_toolkit/docgen/themes.py` (`CORPORATE_STANDARD_THEME` in
`THEMES`, applied automatically via `apply_theme(doc)` — Segoe UI headings, Calibri body, blue
corporate accent colors, status-badged tables, and a standardized footer). Both the Neuro-SAN and
ADK ports share this exact theming module; edit `themes.py` directly to customize branding across
both ports simultaneously.

---

## Process Viewer

The ADK version includes a small standalone Flask app (`python -m process_agents.app`) for
browsing the process JSON flow in a browser. That convenience viewer has not been ported here yet —
see [`samples/GCP/ProcessEngineering`](../../GCP/ProcessEngineering/TECHNICAL_NOTES.md#process-viewer) if you
want to use it against a `process_data.json` this project generated (the schema is identical between
both implementations).

---

## Sample Cloud Architecture Diagrams

The following are examples of sample cloud architecture diagrams created by this tool.

### Central Backup Solution
![Central Backup Solution](../../GCP/ProcessEngineering/examples/XML/BackupSolution/cloudarch_drawio.jpg)


### Data Processing Solution
![Data Processing](../../GCP/ProcessEngineering/examples/XML/DataProcessing/cloudarch_drawio.jpg)


### Hybrid Cloud Solution
![Hybrid Setup](../../GCP/ProcessEngineering/examples/XML/Hybrid/cloudarch_drawio.jpg)

---

## Sample WebClient Inline Graphics (FinOps, ITSM Maturity, C2M2, NIST CSF 2.0 & Diagrams)

The following SVGs are genuine outputs of the WebClient's inline chat renderer (`samples/WebClient/ProcessEngineering/public/app.js`). Every graphic supports click-to-expand lightbox viewing and one-click **PNG** export directly inside the chat stream.

### FinOps Assessment Graphics

#### 1. FinOps Maturity Gauge (`type: "gauge"`, `scale: "finops"`)
> **Prompt:** *"Show me our FinOps maturity gauge in chat."*

![FinOps Overall Maturity Gauge](../../GCP/ProcessEngineering/images/webclient_visuals/finops-gauge.svg)

#### 2. 4-Domain Maturity vs. Target & Benchmark (`type: "bar"`, `horizontal: true`)
> **Prompt:** *"Plot our 4 FinOps Foundation domains vs. target and benchmark."*

![FinOps 4-Domain Maturity Bar Chart](../../GCP/ProcessEngineering/images/webclient_visuals/finops-domains.svg)

#### 3. FinOps 5-Lens Capability Radar (`type: "radar"`)
> **Prompt:** *"Show our FinOps 5-Lens radar chart (Knowledge, Process, Metrics, Adoption, Automation)."*

![FinOps 5-Lens Capability Radar](../../GCP/ProcessEngineering/images/webclient_visuals/finops-radar.svg)

#### 4. FinOps Capability Maturity RAG Heatmap (`type: "heatmap"`, `colorScale: "rag"`)
> **Prompt:** *"Show a RAG heatmap of our FinOps capabilities (Current vs. Target)."*

![FinOps Capability RAG Heatmap](../../GCP/ProcessEngineering/images/webclient_visuals/finops-heatmap.svg)

#### 5. 12-Month Cloud Spend Optimization Waterfall (`type: "waterfall"`)
> **Prompt:** *"Show our 12-month cloud spend savings waterfall bridge."*

![FinOps 12-Month Savings Waterfall](../../GCP/ProcessEngineering/images/webclient_visuals/finops-waterfall.svg)

#### 6. FinOps 2x2 Prioritization Matrix (`type: "matrix"`)
> **Prompt:** *"Plot our FinOps recommendations on an Effort vs. Impact prioritization matrix."*

![FinOps Prioritization Matrix](../../GCP/ProcessEngineering/images/webclient_visuals/finops-matrix.svg)

#### 7. Cloud Spend Breakdown Donut (`type: "donut"`)
> **Prompt:** *"Show our cloud spend distribution as a donut chart."*

![FinOps Cloud Spend Donut](../../GCP/ProcessEngineering/images/webclient_visuals/finops-donut.svg)

### ITSM Maturity Assessment Graphics

#### 8. ITSM Capability Maturity Gauge (`type: "gauge"`, `scale: "itsm"`)
> **Prompt:** *"Show our ITSM maturity gauge in chat."*

![ITSM Capability Maturity Gauge](../../GCP/ProcessEngineering/images/webclient_visuals/itsm-gauge.svg)

#### 9. ITSM Practice Maturity & Confidence Heatmap (`type: "heatmap"`, `colorScale: "rag"`)
> **Prompt:** *"Show the ITSM practice maturity RAG heatmap."*

![ITSM Practice Maturity Heatmap](../../GCP/ProcessEngineering/images/webclient_visuals/itsm-heatmap.svg)

#### 10. ITSM 5-Dimension Capability Radar (`type: "radar"`)
> **Prompt:** *"Show our ITSM 5-Dimension radar chart (Governance, Process, People, Automation, Metrics)."*

![ITSM 5-Dimension Capability Radar](../../GCP/ProcessEngineering/images/webclient_visuals/itsm-radar.svg)

#### 11. ITSM 4-Domain Maturity vs. Target & Benchmark (`type: "bar"`, `horizontal: true`)
> **Prompt:** *"Plot our 4 ITSM domains comparing current vs. target vs. benchmark."*

![ITSM 4-Domain Maturity Bar Chart](../../GCP/ProcessEngineering/images/webclient_visuals/itsm-domains.svg)

#### 12. ITSM Benefit by Recommendation (`type: "bar"`, `horizontal: true`)
> **Prompt:** *"Show the ITSM efficiency benefit by recommendation."*

![ITSM Benefit by Recommendation](../../GCP/ProcessEngineering/images/webclient_visuals/itsm-benefits.svg)

#### 13. Multi-Year ITSM Maturity Trajectory (`type: "line"`)
> **Prompt:** *"Show our 3-year ITSM maturity trajectory line chart."*

![ITSM Maturity Trajectory Line Chart](../../GCP/ProcessEngineering/images/webclient_visuals/itsm-trend.svg)

#### 14. Major Incident (P1) Process Swimlane (`type: "swimlane"`)
> **Prompt:** *"Draw our Major Incident triage and escalation swimlane in chat."*

![Major Incident Process Swimlane](../../GCP/ProcessEngineering/images/webclient_visuals/itsm-swimlane.svg)

#### 15. ITSM Modernization Roadmap Gantt (`type: "gantt"`)
> **Prompt:** *"Show our ITSM modernization roadmap as a Gantt chart."*

![ITSM Modernization Roadmap Gantt](../../GCP/ProcessEngineering/images/webclient_visuals/itsm-gantt.svg)

### Cross-Domain Diagrams & Live Session Artifact Embeds

#### 16. PERT / CPM Critical Path Network (`type: "pert"`)
> **Prompt:** *"Show our transformation plan as a PERT/CPM network diagram highlighting the critical path."*

![Transformation PERT CPM Network](../../GCP/ProcessEngineering/images/webclient_visuals/bonus-pert.svg)

#### 17. Cloud & Telemetry Reference Architecture (`type: "architecture"`)
> **Prompt:** *"Draw our FinOps & ITSM telemetry reference architecture in chat."*

![Telemetry Reference Architecture](../../GCP/ProcessEngineering/images/webclient_visuals/bonus-arch.svg)

### C2M2 & NIST CSF 2.0 Assessment Graphics

#### 18. C2M2 Maturity Gauge (`type: "gauge"`, `scale: "c2m2"`)
> **Prompt:** *"Show our C2M2 maturity gauge in chat."*

![18. C2M2 Maturity Gauge](../../GCP/ProcessEngineering/images/webclient_visuals/c2m2-gauge.svg)

#### 19. C2M2 Objective Heatmap (`type: "heatmap"`, `colorScale: "rag"`)
> **Prompt:** *"Show the C2M2 objective heatmap."*

![19. C2M2 Objective Heatmap](../../GCP/ProcessEngineering/images/webclient_visuals/c2m2-heatmap.svg)

#### 20. NIST CSF 2.0 Maturity Gauge (`type: "gauge"`, `scale: "nist_csf"`)
> **Prompt:** *"Show our NIST CSF 2.0 maturity gauge in chat."*

![20. NIST CSF 2.0 Maturity Gauge](../../GCP/ProcessEngineering/images/webclient_visuals/nist-csf-gauge.svg)

#### 21. NIST CSF 2.0 Category Heatmap (`type: "heatmap"`, `colorScale: "rag"`)
> **Prompt:** *"Show the NIST CSF 2.0 category heatmap."*

![21. NIST CSF 2.0 Category Heatmap](../../GCP/ProcessEngineering/images/webclient_visuals/nist-csf-heatmap.svg)

#### Live Session Artifact Embed Reference (`type: "artifact"`)

When a session already has saved files on disk, agents can embed live artifacts directly in chat without copying raw numbers:

| Artifact Name | Description | Example Prompt |
| :--- | :--- | :--- |
| `"finops"` (`view`: `dashboard` / `gauge` / `domains` / `radar`) | Hydrates live charts from `finops_data.json` | *"Show our saved FinOps dashboard visuals in chat."* |
| `"itsm_maturity"` (`view`: `dashboard` / `gauge` / `heatmap` / `radar`) | Hydrates live charts from `itsm_maturity_data.json` | *"Embed our saved ITSM maturity dashboard in chat."* |
| `"c2m2"` (`view`: `dashboard` / `gauge` / `heatmap` / `radar`) | Hydrates live charts from `c2m2_data.json` | *"Embed our saved C2M2 dashboard in chat."* |
| `"nist_csf"` (`view`: `dashboard` / `gauge` / `heatmap` / `radar`) | Hydrates live charts from `nist_csf_data.json` | *"Embed our saved NIST CSF 2.0 dashboard in chat."* |
| `"cloudarch"` | Live Draw.io cloud architecture XML | *"Show our cloud architecture diagram in chat."* |
| `"process_flow_vsdx"` / `"design_flow_vsdx"` / `"cloudarch_vsdx"` | Live Visio `.vsdx` diagram viewer | *"Show the Visio diagram inline in chat."* |
| `"portfolio_backlog_project_plan"` / `"proposal_response_project_plan"` | Live MMP / ProjectLibre Gantt chart | *"Display our project plan Gantt in chat."* |
| `"portfolio_backlog_pert_cpm"` / `"proposal_response_pert_cpm"` | Live PERT / CPM network PNG | *"Embed our PERT/CPM critical path diagram in chat."* |
| `"process"` / `"design"` / `"itsm"` / `"enterprise_architecture"` | Live swimlane, component flow, or EA capability charts | *"Draw our saved process swimlane in chat."* |

---

### ISO Compliance Mapping

The following table outlines the alignment of the process JSON generated with international ISO standards.

| ISO Standard | Description | Compliance Level | JSON Evidence / Logic |
| :--- | :--- | :--- | :--- |
| **ISO 9001:2015** | Quality Management Systems (QMS) | **High** | Integrated PDCA cycle via `metrics`, `continuous_improvement`, and `risks_and_controls`. |
| **ISO 15378:2017** | QMS for Medicinal Products & GxP | **High** | Explicit inclusion of `governance_requirements` (GMP, GLP, GCP) and rigorous `change_management`. |
| **ISO 31000:2018** | Risk Management Guidelines | **Medium-High** | Detailed `risks_and_controls` and `critical_failure_factors` mapping to risk identification. |
| **ISO 13485:2016** | Medical Devices Quality Management | **Medium** | Alignment of `design_control` phases and `system_requirements` (LIMS/CTMS). |
| **ISO 14001:2015** | Environmental Management | **Low** | Core structure exists, but requires specific environmental impact and waste metrics. |
| **ISO/IEC 27001** | Information Security Management | **Low** | Requires further detail on digital access controls and data encryption protocols. |

### Primary Compliance Pillars

1. **Quality (ISO 9001):** The process architecture enforces a "Risk-Based Thinking" approach. By defining `process_owners` and `success_criteria` for every stage, the design ensures accountability and measurable performance.
2. **Regulatory (ISO 15378):** As a pharmaceutical-specific standard, compliance is demonstrated through the mandatory **Change Control** procedures and the enforcement of GxP standards across the Discovery-to-Commercialization lifecycle.
3. **Risk (ISO 31000):** The design moves beyond simple identification by pairing every identified `risk` with a specific `control` mechanism, creating a resilient operational framework.

---

### Design Document Standards Alignment

The following table outlines the alignment of the design document JSON generated with common architecture and quality standards.

| Standard | Description | Alignment Level | JSON Evidence / Logic |
| :--- | :--- | :--- | :--- |
| **ISO/IEC/IEEE 42010:2022** | Systems and Software Engineering — Architecture Description | **High** | `system_context`, `high_level_design`, and `low_level_design` sections map directly to architecture viewpoints and views; `quality_attributes[]` records architecturally significant requirements. |
| **ISO/IEC/IEEE 29148:2018** | Systems and Software Engineering — Requirements Engineering | **High** | `requirements.functional_requirements`/`requirements.non_functional_requirements` (stable `FR-*`/`NFR-*` ids, `priority`, `source`, `acceptance_criteria`, `status`) and `requirements.traceability_matrix` (`requirement_id` → `design_element_id` → `verification_method`) are populated directly from the analysis-stage requirements register. |
| **ADM (General EA Phases A–G)** | General Architecture Development Method concepts (independent implementation; not affiliated with or certified by The Open Group) | **Medium-High** | `system_context.external_systems`, `high_level_design.components`, and `risk_register`/`risks_and_mitigations` align loosely to Business/Data/Application/Technology architecture phases and governance gates. |
| **ISO/IEC 25010:2011** | Systems and Software Quality Requirements and Evaluation (SQuaRE) | **Medium-High** | `quality_attributes[]` (`characteristic` enum including `performance_efficiency`, `security`, etc., each with a `metric`/`target`) map to SQuaRE quality characteristics. |
| **C4 Model** | Context, Containers, Components, Code | **Medium** | `system_context` → Context; `high_level_design.components` → Containers/Components; `low_level_design` → Code-level detail. |
| **IEEE 1471** | Recommended Practice for Architectural Description | **Medium** | Predecessor of ISO/IEC/IEEE 42010; the same `system_context`/`high_level_design` structure satisfies its stakeholder/viewpoint concerns. |
| **arc42** | Pragmatic Architecture Documentation Template | **Medium** | `high_level_design.availability_and_resilience`, `scalability_and_performance`, and `security_architecture` map to arc42's cross-cutting concepts and quality-scenario sections. |
| **ISO/IEC 27001** | Information Security Management | **Low-Medium** | `security_architecture` (`authentication_mechanism`, `authorization_model`, `data_protection_measures`, `compliance_standards[]`) and `compliance_and_standards.applicable_standards[]` provide a starting control inventory, but require a full ISMS mapping for certification-grade evidence. |

### Design-Side Simulation & Analysis Coverage

`design_simulation_query` provides quantitative evidence against several of the standards above without requiring any additional fields to be added to the schema:

1. **Resilience/Availability:** A Monte Carlo blast-radius simulation over `high_level_design.components[].dependencies`, `integration_points[]`, `availability_and_resilience.availability_target`, and the combined `risk_register`/`risks_and_mitigations` produces single-point-of-failure and cascading-failure evidence relevant to ISO/IEC 42010 and arc42's availability quality scenarios.
2. **Scalability:** Fan-in ("structural bottleneck") analysis against `scalability_and_performance.scaling_strategy` and declared elastic technologies in `technology_stack[]` produces evidence relevant to ISO/IEC 25010's Performance Efficiency and Capacity sub-characteristics.
3. **Security/Compliance:** A control-coverage checklist plus a tally of `compliance_and_standards.applicable_standards[].compliance_status` produces evidence relevant to ISO/IEC 27001 and the standards declared in `security_architecture.compliance_standards[]`.
4. **Latency:** Declared `quality_attributes[]` performance targets cross-checked against the deepest dependency chain in the component graph produce evidence relevant to ISO/IEC 25010's Time Behaviour sub-characteristic.

### Test Specification Standards Alignment

| Standard | Description | Alignment Level | JSON Evidence / Logic |
| :--- | :--- | :--- | :--- |
| **ISO/IEC/IEEE 29119** | Software Testing — test design, test cases, and test documentation | **High** | `test_cases[]` (stable `TC-*` ids, `preconditions`, `steps`, `expected_result`, `priority`, `verification_method`) map directly to 29119's test-case specification elements; `coverage_summary` provides the traceability evidence 29119 expects between test items and the requirements/design/architecture they validate. |
| **ISO/IEC/IEEE 29148** | Systems and Software Engineering — Requirements Engineering | **Medium-High** | `test_cases[].traces_to` closes the loop back to the `FR-*`/`NFR-*`/`GOAL-*`/`CON-*` ids in `requirements_summary.json`'s own 29148-aligned register, giving each requirement a verification method as 29148 itself expects. |

### Enterprise Architecture, ITSM, FinOps & Cybersecurity Maturity Frameworks Alignment

| Framework / Domain | Scope & Structure | Scale & Key Controls | Attribution & Independence |
| :--- | :--- | :--- | :--- |
| **Enterprise Architecture (ADM Phases A–G)** (`ea_data.json`) | Phase A Vision, Architecture Requirements Spec, Principles, light Phase B, Phase C (Data/App), Phase D (Tech), Phase E, light Phase F & G. Phase H out of scope. | Separate Vision & Definition `.docx` + `.pptx`; governance review gate (`EA_Governance_Agent`). | Independent utility; not affiliated with or certified by The Open Group (`TOGAF`®). |
| **Operational ITSM** (`itsm_data.json`) | Service catalog, roles/RACI, Incident, Problem, Change, Request Fulfillment, Service Level Management, light CMDB. | Single `.docx` + `.pptx` + inline diagrams; compliance & structural risk/coverage simulation. | Independent utility; not affiliated with or certified by PeopleCert / AXELOS (`ITIL`®). |
| **FinOps Assessment** (`finops_data.json`) | 4 Domains × 22 Capabilities, 5-Lens diagnostic (Knowledge, Process, Metrics, Adoption, Automation). | Crawl / Walk / Run (1.0–5.0); 4 weighting presets (`enterprise_default`, `regulated_banking`, `cost_reduction_sprint`, `equal`); sequential-netting 12-month simulation; 14-tab `.xlsx`. | FinOps Foundation Framework & Playbook concepts adapted under CC BY 4.0; not endorsed or certified by The Linux Foundation / FinOps Foundation (`FinOps`® / `FOCP`®). |
| **Vendor-Neutral ITSM Maturity** (`itsm_maturity_data.json`) | 4 Domains × 24 Practices, 5 Orthogonal Dimensions (Governance, Process, People, Automation, Metrics). | Initial (1.0) to Optimizing (5.0); 7 weighting presets (6 industry profiles + `equal`); Fragile Heroics detection; 12-month efficiency simulation; 13-tab `.xlsx`. | Independent vendor-neutral model; not affiliated with PeopleCert, AXELOS, ISO, or Consortium for Service Innovation (`KCS`®). |
| **C2M2 v2.1 Cybersecurity Maturity** (`c2m2_data.json`) | 10 Domains (`ASSET`, `THREAT`, `RISK`, `ACCESS`, `SITUATION`, `RESPONSE`, `THIRD-PARTIES`, `WORKFORCE`, `ARCHITECTURE`, `PROGRAM`), 43 Objectives, optional **356-practice** self-evaluation. | MIL0–MIL3 (0.0–3.0), 5 Orthogonal Dimensions, separated security KPIs, Fragile Heroics / Paper Compliance detection, 7 weighting presets (6 industry profiles + `equal`), 12-month risk-reduction simulation, 17–18 tab `.xlsx`. | Independent MIT-licensed utility; not affiliated with, endorsed by, or certified by U.S. DOE, CESER, or Carnegie Mellon University SEI. |
| **NIST CSF 2.0 Cybersecurity Maturity** (`nist_csf_data.json`) | 6 Core Functions (`GV`, `ID`, `PR`, `DE`, `RS`, `RC`), 22 Categories (`GV.OC`–`RC.CO`), optional **106-subcategory** self-evaluation. | Implementation Tiers 1–4 (1.0–4.0), 5 Orthogonal Dimensions, separated security KPIs, Fragile Heroics / Paper Compliance detection, 7 weighting presets (same 6 industry profiles + `equal`), 12-month risk-reduction simulation, 17–18 tab `.xlsx`. | Independent MIT-licensed utility; not affiliated with, endorsed by, or certified by NIST / U.S. Department of Commerce. |

### Trademark & Non-Affiliation Notice

`TOGAF`® is a registered trademark of The Open Group; `ITIL`® is a registered trademark of PeopleCert / AXELOS Limited; `ISO`® is a registered trademark of the International Organization for Standardization (ISO); `SAFe`® is a registered trademark of Scaled Agile, Inc.; `KCS`® is a registered trademark of the Consortium for Service Innovation; `FinOps`®, `FinOps Foundation`®, and `FOCP`® are trademarks of The Linux Foundation / FinOps Foundation (Framework & Playbook concepts adapted under CC BY 4.0); **C2M2** was developed by the U.S. Department of Energy (DOE) / CESER with Carnegie Mellon University SEI; **NIST CSF 2.0** is published by the National Institute of Standards and Technology (NIST), U.S. Department of Commerce. See [THIRD_PARTY_NOTICES.md](../../../THIRD_PARTY_NOTICES.md) for full notices.

---

## Agent inventory

This ProcessEngineering port is composed of neuro-san agent networks — one `registries/<name>.hocon`
file per network, each with a front-man agent and, for the pipeline networks, a small set of
sub-agents it coordinates directly (consultant/scenario/simulation-query/import networks are single
leaf agents; tools used by an agent are not listed as sub-agents). `manifest.hocon` registers which
of the files below actually get served; a handful of other `registries/*.hocon` files not listed here
(the `agent_network_designer` family, `aaosa*`, `manifest_and.hocon`, `basic/music_nerd.hocon`) are
neuro-san-studio scaffolding unrelated to this product, installed so a fresh project can design
networks out of the box.

The designer networks run the classes shipped in the `neuro_san_studio.agent_network_designer`
package, so they get upstream fixes with a dependency upgrade. The older copies under
`coded_tools/agent_network_*` and `middleware/agent_network_designer` are no longer referenced by any
registry, except `agent_network_test_generator`, which upstream still copies into the project. When
refreshing these files with `ns import --force`, restore `coded_tools/__init__.py` afterwards: the
import blanks it, and it is what sets up logging for every entry point.

### Complete registry inventory

| Registry file | Purpose | Front-man agent | Direct sub-agents |
| :--- | :--- | :--- | :--- |
| `requirements_summary.hocon` | Reads a directory of files and produces/saves a structured, traceable requirements summary; also recognizes and restores a re-uploaded `requirements_summary.json` verbatim instead of re-summarizing it. | `Requirements_Summary_Agent` | `/requirements_chunk_extractor` |
| `requirements_chunk_extractor.hocon` | Extracts requirements from ONE bounded, token-budgeted, untrusted-data-wrapped chunk of a larger directory/description -- the MAP half of a map-reduce strategy for oversized source material; never invoked directly by a user request. | `Requirements_Chunk_Extractor_Agent` | — |
| `requirements_consultant.hocon` | Answers questions about the saved requirements summary. | `Requirements_Consultant_Agent` | — |
| `requirements_reviewer.hocon` | Audits the saved requirements summary against classic SRS/ISO-29148 "good requirement" criteria and flags vague/compound/untestable/duplicate/conflicting requirements with specific feedback. | `Requirements_Reviewer_Agent` | — |
| `requirements_simulation_query.hocon` | Runs a fresh completeness/gap analysis against the saved requirements summary, reconciling with (not restating) whatever `coverage_gaps`/`inferred_requirements` extraction already flagged. | `Requirements_Simulation_Query_Agent` | — |
| `requirements_doc_pipeline.hocon` | Synthesizes a brand-new requirements register directly from a description (no directory, no already-saved summary required) and renders the final ISO/IEC/IEEE 29148-style requirements document in one call. | `Requirements_Doc_Pipeline` | `Requirements_Synthesis_Agent`, `Requirements_Reviewer_Agent` |
| `proposal_response_pipeline.hocon` | Drafts a formal Response to Proposal (point-by-point compliance matrix, proposed solution, qualifications, risks, pricing approach) against an already-saved requirements summary plus a description of the responding organization's offering, and renders the final document in one call. | `Proposal_Response_Pipeline` | `Ensure_Requirements_Summary_Agent` |
| `proposal_response_consultant.hocon` | Answers questions about a previously-saved proposal response. | `Proposal_Response_Consultant_Agent` | — |
| `proposal_response_reviewer.hocon` | Audits a previously-saved proposal response for honesty and substance -- fabricated compliance claims, thin placeholder sections, unsupported pricing. | `Proposal_Response_Reviewer_Agent` | — |
| `test_specification.hocon` | Reads whichever of a saved requirements summary, design document, and cloud architecture diagram are present -- self-extracting the requirements summary from a named directory first, via a local `Ensure_Requirements_Summary_Agent` sub-tool, if none is saved yet -- generates test cases validating them (with traceability, mandatory positive/negative pairing, and a coverage gap analysis), persists the result, and renders it as a document, all in one call. | `Test_Specification_Pipeline` | `Ensure_Requirements_Summary_Agent`, `/test_case_chunk_generator` |
| `test_case_chunk_generator.hocon` | Generates test cases from ONE CHUNK of a larger combined requirements/design/cloud-architecture payload -- the MAP half of `Test_Specification_Pipeline`'s own map-reduce strategy; never invoked directly by a user request. | `Test_Case_Chunk_Generator_Agent` | — |
| `test_consultant.hocon` | Answers questions about a previously-saved test specification. | `Test_Consultant_Agent` | — |
| `test_reviewer.hocon` | Audits a previously-saved test specification for quality -- vague steps, unverifiable expected results, missing traceability, duplicate test cases, dishonest coverage claims. | `Test_Reviewer_Agent` | — |
| `process_import.hocon` | Imports an already-existing business process document, SOP, or JPG/PNG diagram/flowchart directly into `process_data.json` via text parsing or multimodal vision interpretation -- or, if the uploaded file is literally a previously-downloaded `process_data.json`, restores it verbatim instead of re-extracting it. | `Process_Import_Agent` | — |
| `design_import.hocon` | Imports an already-existing design document (HLD/LLD/Combined) directly into `design_data.json` -- or, if the uploaded file is literally a previously-downloaded `design_data.json`, restores it verbatim instead of re-extracting it. | `Design_Import_Agent` | — |
| `cloudarch.hocon` | Generates/refines a cloud architecture diagram via a deterministic layout engine, audited by a reviewer agent. | `CloudArch_Pipeline` | `CloudArch_Agent`, `CloudArch_Reviewer_Agent` |
| `cloudarch_consultant.hocon` | Answers questions about an existing cloud architecture diagram. | `CloudArch_Consultant_Agent` | — |
| `cloudarch_import.hocon` | Restores an already-existing cloud architecture diagram (a drawio/mxGraph XML export, typically one previously downloaded from this toolkit) verbatim as the active diagram -- no re-interpretation. | `CloudArch_Import_Agent` | — |
| `cloudarch_simulation_query.hocon` | Runs a resilience/scalability/latency simulation over an existing diagram. | `CloudArch_Simulation_Query_Agent` | — |
| `cloudarch_attack_simulation_query.hocon` | Runs an adversarial attack-path simulation over an existing diagram. Analysis-only. | `CloudArch_Attack_Simulation_Query_Agent` | — |
| `cloudarch_finops.hocon` | Estimates diagram costs and optimization opportunities, preferring live provider price catalogs. | `CloudArch_FinOps_Agent` | — |
| `cloudarch_iac.hocon` | Generates validated Infrastructure-as-Code (Terraform/CloudFormation/ARM-Bicep/Pulumi/CDK) implementing an existing diagram, validated with a real parser, zipped for download. | `CloudArch_IaC_Pipeline` | `CloudArch_IaC_Agent`, `CloudArch_IaC_Validator_Agent` |
| `process.hocon` | Generates/refines a business process via analysis → design → compliance → simulation review, expands subprocesses, renders diagrams and the final Word document. | `Process_Pipeline` | `Analysis_Agent`, `Design_Agent`, `Compliance_Agent`, `Simulation_Agent`, `Subprocess_Driver_Agent`, `Subprocess_Generator_Agent` |
| `process_update.hocon` | The same generate/review loop, applied as a delta against an existing process. | `Process_Update_Pipeline` | `Process_Update_Analyst`, `Design_Agent`, `Compliance_Agent`, `Simulation_Agent`, `Subprocess_Driver_Agent`, `Subprocess_Generator_Agent` |
| `process_consultant.hocon` | Answers questions about an existing business process. | `Process_Consultant_Agent` | — |
| `process_scenario_tester.hocon` | Tests what-if scenarios against an existing process. | `Process_Scenario_Tester` | — |
| `process_simulation_query.hocon` | Runs a cycle-time simulation over an existing process. | `Process_Simulation_Query_Agent` | — |
| `design.hocon` | Generates/refines an HLD/LLD/Combined design document via analysis → HLD build → LLD elaboration → compliance → architecture-simulation review (revised by `Design_Doc_Agent` on a CONTINUE pass), then renders a diagram and the final Word document. | `Design_Doc_Pipeline` | `Design_Doc_Analysis_Agent`, `Design_Doc_HLD_Agent`, `Design_Doc_LLD_Agent`, `Design_Doc_Agent`, `Compliance_Agent`, `Simulation_Agent` |
| `design_update.hocon` | The same generate/review loop, applied as a delta against an existing design document. | `Design_Doc_Update_Pipeline` | `Design_Doc_Update_Analyst`, `Design_Doc_Agent`, `Compliance_Agent`, `Simulation_Agent` |
| `design_consultant.hocon` | Answers questions about an existing design document, with license to bring in outside best-practice recommendations. | `Design_Consultant_Agent` | — |
| `design_scenario_tester.hocon` | Tests what-if scenarios against an existing design document by tracing its component dependency graph. | `Design_Scenario_Tester` | — |
| `design_simulation_query.hocon` | Runs the composite resilience/scalability/security/latency simulation over an existing design document. | `Design_Architecture_Simulation_Query_Agent` | — |
| `regenerate_document.hocon` | Regenerates only the diagram and final Word document from whatever is already on disk -- no re-analysis, no review. | `Regenerate_Document_Agent` | — |
| `process_subprocess_regenerate.hocon` | Expands every top-level step of an already-saved process into its own detailed level-2/3 subprocess -- no re-analysis, no process regeneration. Standalone equivalent of `process.hocon`'s own `Subprocess_Driver_Agent`/`Subprocess_Generator_Agent`, reusing the same `subprocess_tool` CodedTool classes. | `Subprocess_Driver_Agent_Main` | `Subprocess_Generator_Agent_Main` |
| `process_visio_export.hocon` | Exports whichever process/design flow diagram is already saved on disk as a real Visio (.vsdx) file -- on demand only, never as a side effect of generation; determines process vs. design from the request's own wording. | `Visio_Export_Agent_Main` | — |
| `cloudarch_visio_export.hocon` | Exports whichever cloud architecture diagram is already saved on disk as a real Visio (.vsdx) file -- on demand only, never as a side effect of generation. | `Cloudarch_Visio_Export_Agent_Main` | — |
| `portfolio_backlog.hocon` / `portfolio_backlog_consultant.hocon` / `portfolio_backlog_reviewer.hocon` | Generates, consults on, and audits an Enterprise Agile Portfolio Backlog (`portfolio_backlog.json` + 4-tab `.xlsx`) from saved design, requirements, or FinOps/ITSM/C2M2/NIST CSF maturity assessments. | `Portfolio_Backlog_Pipeline`, `Portfolio_Backlog_Consultant_Agent`, `Portfolio_Backlog_Reviewer_Agent` | `Portfolio_Backlog_Agent`, `Portfolio_Backlog_Reviewer_Agent` |
| `project_plan_export.hocon` / `project_plan_reviewer.hocon` | Exports and audits an illustrative MSPDI XML project plan and companion PERT/CPM diagram from a saved portfolio backlog or proposal response. | `Project_Plan_Export_Agent_Main`, `Project_Plan_Reviewer_Agent` | `Project_Plan_Export_Agent`, `Project_Plan_Reviewer_Agent` |
| `enterprise_architecture.hocon` / `ea_consultant.hocon` / `ea_scenario_tester.hocon` | Builds, updates, consults on, and scenario-tests Enterprise Architecture artifacts (ADM Phases A–G). | `EA_Pipeline`, `EA_Consultant_Agent`, `EA_Scenario_Tester` | `EA_Architect_Agent`, `EA_Governance_Agent` |
| `itsm.hocon` / `itsm_update.hocon` / `itsm_import.hocon` / `itsm_consultant.hocon` / `itsm_reviewer.hocon` / `itsm_scenario_tester.hocon` / `itsm_simulation_query.hocon` | Full ITSM process lifecycle: creation, delta updates, import, consultant Q&A, review, scenario testing, and structural risk simulation. | `ITSM_Pipeline` (+ 6 companion networks) | `ITSM_Analysis_Agent`, `ITSM_Update_Analyst`, `ITSM_Agent`, `ITSM_Compliance_Agent`, `ITSM_Simulation_Agent` |
| `finops.hocon` / `finops_update.hocon` / `finops_import.hocon` / `finops_chunk_extractor.hocon` / `finops_consultant.hocon` / `finops_reviewer.hocon` / `finops_simulation_query.hocon` | End-to-end FinOps Foundation 2026 maturity assessment (4 domains, 22 capabilities, 5-Lens diagnostic, multi-asset ETL, guided interviews, baselines, simulation, DOCX/PPTX/14-tab XLSX). | `FinOps_Pipeline` (+ 6 companion networks) | `FinOps_Analysis_Agent`, `FinOps_Update_Analysis_Agent`, `FinOps_Agent`, `FinOps_Reviewer_Agent`, `/finops_chunk_extractor` |
| `itsm_maturity.hocon` / `itsm_maturity_update.hocon` / `itsm_maturity_import.hocon` / `itsm_maturity_chunk_extractor.hocon` / `itsm_maturity_consultant.hocon` / `itsm_maturity_reviewer.hocon` / `itsm_maturity_simulation_query.hocon` | End-to-end vendor-neutral Enterprise ITSM Maturity assessment (4 domains, 24 practices, 5 orthogonal dimensions, multi-asset ETL, guided interviews, baselines, simulation, DOCX/PPTX/13-tab XLSX). | `ITSM_Maturity_Pipeline` (+ 6 companion networks) | `ITSM_Maturity_Analysis_Agent`, `ITSM_Maturity_Update_Analysis_Agent`, `ITSM_Maturity_Agent`, `ITSM_Maturity_Reviewer_Agent`, `/itsm_maturity_chunk_extractor` |
| `c2m2.hocon` / `c2m2_update.hocon` / `c2m2_import.hocon` / `c2m2_chunk_extractor.hocon` / `c2m2_consultant.hocon` / `c2m2_reviewer.hocon` / `c2m2_simulation_query.hocon` | End-to-end **C2M2 v2.1** cybersecurity maturity assessment (10 domains, 43 objectives, optional 356-practice self-evaluation, MIL0–MIL3 0.0–3.0 scale, 5 orthogonal dimensions, multi-asset ETL, guided interviews, baselines, risk-reduction simulation, DOCX/PPTX/17–18 tab XLSX; independent utility not affiliated with or endorsed by U.S. DOE, CESER, or CMU SEI). | `C2M2_Pipeline` (+ 6 companion networks) | `C2M2_Analysis_Agent`, `C2M2_Update_Analysis_Agent`, `C2M2_Agent`, `C2M2_Reviewer_Agent`, `/c2m2_chunk_extractor` |
| `nist_csf.hocon` / `nist_csf_update.hocon` / `nist_csf_import.hocon` / `nist_csf_chunk_extractor.hocon` / `nist_csf_consultant.hocon` / `nist_csf_reviewer.hocon` / `nist_csf_simulation_query.hocon` | End-to-end **NIST CSF 2.0** cybersecurity maturity assessment (6 core functions, 22 categories `GV.OC`–`RC.CO`, optional 106-subcategory self-evaluation, Implementation Tiers 1–4 1.0–4.0 scale, 5 orthogonal dimensions, multi-asset ETL, guided interviews, baselines, risk-reduction simulation, DOCX/PPTX/17–18 tab XLSX; independent utility not affiliated with or endorsed by NIST). | `NIST_CSF_Pipeline` (+ 6 companion networks) | `NIST_CSF_Analysis_Agent`, `NIST_CSF_Update_Analysis_Agent`, `NIST_CSF_Agent`, `NIST_CSF_Reviewer_Agent`, `/nist_csf_chunk_extractor` |
| `process_architect.hocon` | Top-level front-man routing a request to whichever of the **73 routed user-facing networks** above fits it (plus local `clear_pipeline_lock` and `download_artifact` tools). Together with `process_architect` itself and the 6 internal map-reduce chunk helpers, this forms **80 product networks** (plus 2 shared HOCON include fragments). | `Process_Architect_Orchestrator` | All 73 user-facing networks above (`/process*`, `/design*`, `/cloudarch*`, `/requirements*`, `/proposal_response*`, `/test_*`, `/portfolio_backlog*`, `/project_plan_*`, `/enterprise_architecture`, `/ea_*`, `/itsm*`, `/finops*`, `/itsm_maturity*`, `/c2m2*`, `/nist_csf*`, `/regenerate_document`) — NOT the 6 internal `*_chunk_extractor` / `/test_case_chunk_generator` helpers |

---

## NeuroSAN implementation notes

This section covers implementation details and deliberate differences worth knowing about if
you're comparing this to the ADK version, or extending it further.

**Why the generate/review loop looks the way it does.** neuro-san has no built-in "run until
approved, then stop" loop primitive. Every pipeline's front-man instead follows the same explicit
convention: *reset state → generate → review(s) → `loop_control` → continue-or-stop*.
`coded_tools/common/` provides the generate/review feedback mailbox
(`output/iteration_feedback*.json`, with a per-channel variant so multiple reviewers in the same
pass don't overwrite each other) and cumulative approval state (`output/approval.json`).
`loop_control` returns an authoritative `"STOP"`/`"CONTINUE"` verdict that a front-man's own
instructions are told to treat as final — checked in the order that matters (approval before
max-iterations, so a genuine approval on the last allowed iteration reports as approved, not
exhausted).

**`max_execution_seconds`.** neuro-san gives every agent a 300-second execution budget by default,
independently at every level of a call chain — a top-level front-man has its own budget, and
whichever pipeline it routes to has a *separate* 300s budget of its own. A full process generation
(analysis → design → compliance → simulation, looped, plus one subprocess-expansion call per
top-level step) can genuinely exceed 5 minutes. `config/llm_config.hocon` sets
`"max_execution_seconds": 3600`, which every network inherits.

**Model calls that are never answered.** `config/llm_config.hocon` gives each call 420 seconds (`MODEL_TIMEOUT_SECONDS`).
neuro-san does not retry a timeout, and the clock behind it stands still while a Mac sleeps, so
`coded_tools/common/model_call_limit.py` counts real time and asks again, up to three attempts, with a line on screen each
time. `cli.py -f` and `-i` also keep a Mac from going to sleep on its own while they run (`KEEP_AWAKE=0` turns that off).
Closing the lid still puts it to sleep.

**A "class" reference resolves per-network, not project-wide -- `ns validate` does not catch a wrong
one.** When a new standalone network reuses an existing CodedTool class (e.g.
`process_subprocess_regenerate.hocon` reusing `process.hocon`'s own `subprocess_tool.py`, or
`cloudarch_import.hocon` reusing `requirements_summary`'s `load_directory_context_tool.py`), neuro-san's
own class resolution (`abstract_class_activation.py`'s `_attempt_resolve`) tries EXACTLY two package
candidates for a flat (non-nested) network name -- `coded_tools.<this_network_name>.<module>` and the
bare `coded_tools.<module>` -- never any OTHER existing network's own subdirectory, no matter how
genuinely shared the real implementation is. `ns validate` only checks HOCON *structure*, not that the
referenced class is actually importable at one of those two locations, so a missing shim passes
validation clean and only fails on a live server the first time an agent actually tries to call the
tool ("Could not find class ... under AGENT_TOOL_PATH 'coded_tools' ... in the agent network
'&lt;name&gt;'" -- confirmed directly, the hard way, for both networks named above). **The fix for a new
network that reuses another's tool class is always a thin per-network shim** --
`coded_tools/&lt;new_network&gt;/&lt;module&gt;.py` that just does
`from coded_tools.&lt;owning_network&gt;.&lt;module&gt; import TheClass` (see
`coded_tools/process_subprocess_regenerate/subprocess_tool.py` or
`coded_tools/cloudarch_import/load_directory_context_tool.py` for the pattern) -- never reference the
owning network's own subdirectory directly in the new network's HOCON "class" field, since that's
exactly the candidate neuro-san's resolver does NOT try. `tests/test_coded_tool_class_resolution.py`
reproduces this exact two-candidate algorithm for every "class" reference in every network this port
owns, so a future standalone network that forgets its own shim fails at test time instead of on a live
server mid-conversation.

**Conversation-history summarization.** A pipeline front-man calls several of its own tools in
sequence within one turn (reset → generate → review(s) → `loop_control`, repeated up to the
pipeline's own iteration cap), and each call+result pair is appended to that agent's own chat
history. Since every stage re-reads its real state from disk (`load_master_process_json`,
`load_iteration_feedback`, etc.) rather than from that accumulated history, it's safe to let
neuro-san's built-in summarization middleware condense older messages once a front-man's own
history crosses a threshold, keeping only the most recent few for continuity.
`config/llm_config.hocon`'s `"pipeline_middleware"` configures
`neuro_san.middleware.neuro_san_summarization_middleware.NeuroSanSummarizationMiddleware`
(triggers at 150,000 tokens, keeps the last 8 messages), referenced via `${pipeline_middleware}`
across **20 multi-step pipeline networks** (`process`, `process_update`, `design`, `design_update`,
`cloudarch`, `cloudarch_iac`, `requirements_doc_pipeline`, `portfolio_backlog`, `project_plan_export`,
`enterprise_architecture`, `itsm`, `itsm_update`, `finops`, `finops_update`, `itsm_maturity`,
`itsm_maturity_update`, `c2m2`, `c2m2_update`, `nist_csf`, `nist_csf_update`) — read-only
consultants, scenario testers, and simulation queries don't run multi-step self-loops, so they don't
need it. One detail worth knowing if you touch this:
the middleware's `"model"` string needs an explicit `google_genai:` provider prefix — LangChain's
`init_chat_model()` otherwise infers a bare `"gemini-..."` name as `model_provider="google_vertexai"`
by default and fails to import a package this project doesn't install, even though the actual model
goes through the Gemini Developer API (`GOOGLE_API_KEY`). The middleware constructs its own
LangChain model and does not inherit the network's `llm_config.model_name`, so if you change
`model_name` to a different provider, update this middleware's own `"model"` (and provide its
matching API key) to match — confirmed as a real production bug directly: this drifted to
`openai:gpt-6-luna` while `model_name` had since moved to `gemini-3-flash` above it, silently
requiring an unset `OPENAI_API_KEY` and causing an unexplained multi-minute freeze (no visible
error at all, since this is a third-party LangChain/neuro-san logger, not one this project's own
logging setup routes anywhere) the moment any turn's conversation crossed the 150,000-token
trigger. Confirmed directly (construction raises without the prefix, and the drift reproduces the
freeze) and locked in by `tests/test_pipeline_middleware.py`.

**Shared `process_interface` chokepoint (Local & MCP modes) and Open Agentic Web publishing.**
Every `CodedTool` delegates deterministic toolkit operations through editable
[`shared/process_interface`](../../../shared/process_interface) rather than importing
`process_toolkit` directly. Setting `PROCESS_TOOLKIT_MODE=mcp` (with `PROCESS_TOOLKIT_MCP_URL`)
routes those calls transparently to the standalone MCP server (`samples/MCP/ProcessToolkitServer`)
without changing any HOCON network. Separately, `network_publishing.py` publishes the active HOCON
networks as Open Agentic Web MVP 0.2 descriptors (`/agent-manifest.json` and
`/networks/<name>.network.json`) alongside the shared `process_toolkit.agentic_web` Agent Discovery
endpoints (`/.well-known/agent.json`, `/agents`, `/capabilities`, `/workflows`, `/artifacts/contracts`).

**The cloud-architecture layout engine is shared, not duplicated.** `shared/process_toolkit/src/process_toolkit/cloudarch/layout.py`
is the single deterministic drawio/mxGraph layout engine behind `save_drawio_structured` for
*both* this project and the ADK version — not a separate copy kept in sync by hand. Every box's
size/position, every edge's route, provider-specific VPC/VNet containers (including nested zones),
and the diagram's visual conventions (icon-forward borderless components, service-category color
coding) are computed here once and consumed by both agent frameworks, so a fix or feature lands for
both implementations simultaneously and they stay byte-for-byte equivalent in their diagram output.

**Deliberate simplifications** (functional parity, not line-for-line fidelity with the ADK version):
- Plain `-d`/`--detached` still defaults to `ns run`'s own server/UI, which has no built-in auth/
  rate-limiting (see [Known issues and caveats](#known-issues-and-caveats) above) — `-d --flask` is the opt-in alternative
  that has both, matching the ADK version's own `-d` mode exactly.
- Per-session artifact isolation exists only under `-d --flask` (see [Per-session output
  isolation](#per-session-output-isolation) and Known issues above) — plain `ns run` has no
  equivalent, since that's neuro-san's own server, not this project's code.
- `cloudarch`'s diagram generation always uses the structured, deterministic layout engine; there's
  no free-hand/hand-written-XML path.
- Document theming always applies the single built-in "Corporate Standard" theme — there's no
  configuration toggle to pick a different theme or disable it.
- There is no standalone process-JSON viewer web app ported yet (see [Process Viewer](#process-viewer) above).
- **No prompt/context caching** (distinct from the summarization middleware above). Confirmed via
  direct inspection of neuro-san's Gemini LLM policy and middleware package: there's no equivalent
  to server-side cached-content reuse across turns — every call sends its full prompt. Only a
  generic LangChain response-cache passthrough exists, and only for the Bedrock provider, unused
  by this project's own default model configuration.
- The design pipeline's optional grounding stage (spec cross-check against an OpenAPI document) is
  not implemented — it would default off regardless.
- `review_and_governance` (review history/change log/approval workflow) is never populated — it
  describes events that haven't happened yet at generation time, so no section is rendered for it.

---

## Verification

- `uv run pytest` — **164 pytest modules** across the Neuro-SAN port and shared packages:
  - **`samples/Neurosan/ProcessEngineering/tests/`** (**66 test modules**): HOCON validation & CodedTool class-resolution checks (`test_coded_tool_class_resolution.py`, `test_hocon_validation.py`), orchestrator and pipeline wiring across all 80 networks (including FinOps, ITSM Maturity, C2M2, and NIST CSF 2.0), Flask REST / SSE / SSO / Open Agentic Web / Agent Discovery routes, CLI control lines, `loop_control` ordering, and `pipeline_middleware` drift guards.
  - **`shared/process_toolkit/tests/`** (**87 test modules**): schemas, Word/PowerPoint/Excel generators, deterministic Draw.io layout, Visio `.vsdx` export, MSPDI/PERT-CPM export, simulations, multimodal vision/OCR ingestion, baselines, and assessment scoring engines.
  - **`shared/process_interface/tests/`** (**11 test modules**): local vs. MCP dispatch parity and compliance checks.
- **10 scripted CLI functional test suites** under `examples/Tests/` (`process`, `design_hld_lld_split`, `rm_rtp`, `test_specification`, `ea`, `itsm`, `finops`, `itsm_maturity`, `c2m2`, `nist_csf`) executed via `uv run python cli.py -f examples/Tests/<script>.txt`.
- `uv run ns chat <network> --one-shot` and `uv run python cli.py -i "..."` — confirm live HOCON loading and direct neuro-san session wiring end-to-end.
- **CI** (`.github/workflows/testbuild.yml`): a dedicated `neurosan_processengineering_tests` job runs the full `pytest` suite on every push/PR touching `samples/**`. The `build_and_test` matrix separately builds and smoke-tests both Docker images (`neurosan_process` and `neurosan_process_ollama`).

---

## Contributing

Thank you for your interest in improving this sample! This project follows the same contribution
guidelines as the rest of this repository — see
[`samples/GCP/ProcessEngineering/CONTRIBUTORS.md`](../../GCP/ProcessEngineering/CONTRIBUTORS.md)
for the full guide; the following is just a summary.

- Setup
  - Fork the repository and work on a feature branch named with a clear prefix, e.g. `feat/`, `fix/`, `docs/`, `chore/` (example: `feat/process-diagram-layout`).
- Code style
  - Follow PEP 8 and general Python best practices.
  - If you use automatic formatting, prefer tools like `black` and `isort`.
  - Run linters (e.g., `flake8`) if present in your workflow.
- Tests
  - Add or update tests for your changes where appropriate. Run tests with `uv run pytest`.
  - Verify that any automated checks (CI) pass before requesting review.
- Documentation
  - Update relevant README files and sample prompts for changes that affect usage or setup.
- Commit messages
  - Use clear, descriptive commit messages. Consider using the Conventional Commits format: `type(scope): short description` (e.g., `fix(doc): clarify setup instructions`).
- Pull requests
  - Open a pull request against the `main` branch.
  - In the PR description include: a summary of the change, why it's needed, any migration or compatibility notes, and links to related issues.
  - Mark the PR as draft if it's a work-in-progress.
  - Request a review from the maintainers and respond to requested changes.
- Small edits
  - For small typos or docs-only fixes you may use the GitHub web UI to edit a file and propose a PR directly from the browser.
- Licensing and contribution terms
  - By submitting a PR you agree that your contribution will be licensed under this repository's license (see the LICENSE file).
- CI and checks
  - Ensure all CI checks pass; maintainers may require changes or additional tests if checks fail.
- Need help?
  - Open an issue describing the change you want to make or tag maintainers in the PR for guidance. For larger changes, early discussion via an issue saves time.

We appreciate contributions of any size — thanks for helping improve this sample.

---

## Known issues and caveats

- **Free-tier API limits**: If you use a free-tier LLM key you may encounter rate/quota limits when generating large artifacts or multi-domain assessments.
- **Demo / BETA warranty**: This sample is for demo purposes only; NO WARRANTY OR GUARANTEE OF FUNCTIONALITY IS PROVIDED. See [LICENSE](../../../LICENSE). Always validate generated artifacts for compliance and accuracy before production use (you can edit saved JSON directly and regenerate via `regenerate_document`).
- **`ns run` lacks per-session isolation and built-in auth/rate-limiting**: Per-session `output/<session_id>/` isolation, `WEBAPIKEY`/SSO auth, and rate limiting exist only under `cli.py -d --flask`. Plain `ns run` (default for `-d` without `--flask`) serves concurrent sessions against one shared `output/` directory without auth — put an authenticating reverse proxy in front of `ns run`, or use `cli.py -d --flask` instead.
- **Diagram layouts & loop tuning**: Generated process/step diagrams may occasionally clip on very long labels (shorten names in the saved JSON and regenerate via `regenerate_document`). If an LLM skips a tool call or loops excessively, rephrase the prompt or rely on `LOOP_HARD_STOP` / `regenerate_document`.
- **Remote `download_artifact` scope**: The chat-driven `download_artifact` tool writes a file to the filesystem of whichever machine runs the agent process at a caller-supplied path. On a local CLI session that matches copying the file yourself, but if `-d --flask` or `ns run` is exposed to remote users who do not operate the server, restrict or disable `download_artifact` and serve files through the sandboxed `GET /artifacts/*/download` routes instead.
- **Prompt-injection exposure on attached/ingested files**: `load_directory_context` (`process_toolkit/ingestion/extractors.py`, used for directory ingestion and staged chat attachments via `stage_attachments_to_directory`) wraps extracted document text inside explicit `<untrusted_source_document>` delimiters via `wrap_untrusted()` / `chunk_and_wrap()`. While this framing reduces naive instruction confusion, LLM prompt injection remains a residual risk whenever untrusted third-party files are ingested — always review generated outputs before relying on them.

---
