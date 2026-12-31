# ADK Business Process Architect — Technical Notes

This is the deep-dive reference for this sample: full feature list, repository layout, every
configuration/deployment option, the complete REST API reference, compliance mappings, and the
full agent inventory. **If you just want to know what this does and how to run it, see
[README.md](README.md) instead** — this document assumes you've already read that.

---

## Status

This sample has been tested and is generally stable; however, it may occasionally produce overly verbose chat outputs.

Treat this ADK sample as a BETA. While current Large Language Models (LLMs) are increasingly reliable, you should always verify the tool's output to ensure it meets your specific requirements and remains stable.

`Process_Architect_Orchestrator` exposes **74 direct sub-agents/pipelines** across Process Engineering, Solution Design (HLD/LLD), Cloud Architecture (Draw.io, Simulation, Attack, FinOps, IaC), Requirements/Proposal/Test Specification, Portfolio Backlog, Project Planning (MSPDI + PERT/CPM), Enterprise Architecture (ADM A–G), Operational ITSM, FinOps Assessment, Vendor-Neutral ITSM Maturity, C2M2 v2.1, NIST CSF 2.0, and Visio export — backed by `shared/process_interface` (`local` in-process or remote `mcp` mode) and `shared/process_toolkit`. See [Agent inventory](#agent-inventory) for the full list and [Testing and verification](#testing-and-verification) for the test suite.

---

## Notes

- Treat this ADK sample as a BETA. Large language models can produce unpredictable results.
- In local CLI modes (`python -m process_agents.agent`, `-f`, `-i`), artifacts are stored in flat `output/`. If you are generating a brand-new artifact from scratch, clear stale files from `output/` first; if you are querying, reviewing, simulating, or updating an existing artifact, leave `output/` intact.
- In detached web service mode (`-d`), every session's files are isolated automatically under `output/<session_id>/` (see [Per-session output isolation](#per-session-output-isolation)).
- If the top-level `Process_Architect_Orchestrator` ever misroutes a request across domains, name the target agent or pipeline explicitly in your prompt (e.g., *"using `Design_Consultant_Agent`..."*, *"using `FinOps_Consultant_Agent`..."*, *"using `C2M2_Consultant_Agent`..."*, or *"using `NIST_CSF_Consultant_Agent`..."*). The full list of 74 direct sub-agents is in [Agent inventory](#agent-inventory).
- See [Known issues and caveats](#known-issues-and-caveats) at the end of this document for operational caveats, diagram-layout tips, remote `download_artifact` considerations, and attachment prompt-injection notes.

---

## ⚙️ Features

The ADK pipeline provides:

- **Autonomous Multi-Agent Pipeline**: A high-velocity "Process Architect" workflow that transforms raw requirements into final artifacts without manual intervention. `Analysis_Agent` converts natural-language intent into a machine-readable JSON Requirements Specification.
- **Zero-Loss Data Normalization**: A JSON Normalizer Agent sanitizes and stabilizes free-form design outputs to a fixed, enriched document schema.
- **Self-Auditing Compliance Gate**: A Compliance Agent acts as an automated release manager, triggering recursive revisions if regulatory or security gaps are found and preventing progression until resolved.
- **Self-Auditing Simulation Gate**: A Simulation Agent runs Monte Carlo-style simulations to identify bottlenecks and suggests optimizations or reports unresolved issues.
- **Automated High-Fidelity Artifacts & Companion Executive Decks (`.pptx`)**:
  - Process diagrams (level 1 and 2) and architecture/sequence diagrams embedded in ISO-aligned Word documents (`.docx`).
  - Automatic 16:9 widescreen executive PowerPoint decks (`.pptx`) generated as companion deliverables across **8 domains** (`process`, `design`, `enterprise_architecture`, `itsm`, `finops`, `itsm_maturity`, `c2m2`, `nist_csf`) via `process_interface.docgen.generation._refresh_companion_assets`.
- **Autonomous Design Document Pipeline (Separate HLD / LLD Files)**: A parallel "Solution Architect" workflow (`Full_Design_Doc_Pipeline` / `Update_Design_Doc_Pipeline`) that transforms raw architecture requirements into a High-Level Design (HLD), Low-Level Design (LLD), or Combined design document (`design_variant="hld"|"lld"|"both"`). When both layers are requested or generated, HLD and LLD are always rendered as separate `*_HLD.docx` and `*_LLD.docx` documents (plus a companion `.pptx` deck).
- **Self-Auditing Design Review Loop**: A design-side review/compliance loop iterates over the HLD/LLD/Combined document, checking it against `design_document_schema.json` and standards references (e.g. general ADM concepts, C4 Model, ISO/IEC/IEEE 42010) until it is structurally and content-complete.
- **Self-Auditing Design Simulation Gate**: A `Design_Architecture_Simulation_Agent` runs the same four-dimension simulation (below) as an internal gate inside `Full_Design_Doc_Pipeline`/`Update_Design_Doc_Pipeline`, triggering revisions if resilience, scalability, security, or latency issues are found — the design-side equivalent of the process pipeline's Self-Auditing Simulation Gate.
- **Cloud Architecture Diagramming (`CloudArch_Pipeline`)**: A dedicated reviewer/generator loop (`cloudarch_agent`, `cloudarch_reviewer_agent`) produces and iteratively refines a cloud/UML-style architecture diagram from the design document's components, dependencies, and integration points. The same pipeline also applies natural-language refinements to an existing diagram (e.g. "add a WAF in front of the load balancer") — the generator loads the current diagram (`load_drawio`) before modifying it, rather than only ever starting from scratch. By default, every generation and refinement (including the automatic review-loop revision pass) is expressed as plain zones/components/edges content with no coordinates, and saved via `save_drawio_structured`: a deterministic layout engine (`shared/process_toolkit/src/process_toolkit/cloudarch/layout.py`) computes every box's size/position and every edge's route, so icons never overlap their own label, boxes are never too short for their text, and edges route as clean axis-aligned lines instead of ad hoc hand-placed waypoints — the same engine also enforces the diagram's visual conventions (icon-forward borderless components, left-to-right pipeline flow grouped into zones of 2-4 related services, AWS/Azure/GCP service-category color coding, no default edge numbering) so every diagram reads like a professional cloud-provider reference diagram rather than a block diagram. The free-hand path (`save_drawio`, a complete hand-written XML document) is only used when the user's own request explicitly asks for "native"/"raw"/"hand-written" XML — never as a fallback for an architecture the model finds hard to decompose into zones and components. Diagram XML is validated/saved locally regardless of which tool produced it. Optionally, setting `enableDrawioShapeSearch = True` in `agentapp.properties` (off by default) also gives `CloudArch_Agent` a `search_shapes` tool backed by the official [draw.io MCP server](https://www.drawio.com/docs/manual/generate/drawio-mcp-server/) (`npx -y @drawio/mcp`, requires Node.js on PATH) so it can look up accurate platform-specific shape style strings instead of guessing them; the server's other, browser-opening tools are not used since this pipeline runs unattended.
- **Cloud Architecture Consultant & Simulation**: A `CloudArch_Consultant_Agent` answers questions about an existing cloud architecture diagram (its purpose, components, and connections) grounded strictly in the diagram's own XML, while a `CloudArch_Simulation_Query_Agent` runs a structural resilience (blast-radius Monte Carlo), scalability (fan-in bottleneck), and latency (dependency chain depth) simulation directly against the diagram — not the source design document, since the diagram is often more granular (WAF/KMS/IAM/CloudFront-level detail a design document's abstract component list wouldn't enumerate). The consultant automatically hands quantitative or "dry run" requests off to the simulation agent, and modification requests off to `CloudArch_Pipeline`.
- **Cloud Architecture Attack Simulation**: A `CloudArch_Attack_Simulation_Query_Agent` runs an adversarial attack-path simulation over an existing cloud architecture diagram from a hacker's perspective — unauthenticated access, lateral movement, privilege escalation, data exfiltration, and credential compromise — each derived deterministically from the diagram's own graph structure and each component's shape/label vocabulary (entry points, WAF/firewall/MFA-SSO/KMS/monitoring controls, data stores), explaining what an attacker could reach and what controls are missing. Analysis-only — it never modifies the diagram. Kept as its own agent rather than folded into the resilience simulation or consultant agents above, since adversarial attack-path reasoning is a genuinely distinct capability with its own output shape.
- **Cloud Architecture FinOps**: A `CloudArch_FinOps_Agent` estimates per-component and total monthly costs, and recommends cost optimizations. It attempts provider catalog pricing by default for every component; explicit SKU, monthly usage, and region details are used when available. Otherwise it tries to match the service to a catalog SKU and applies a disclosed representative usage baseline (730 hours, 100 GB capacity/transfer, 1 million requests, or one monthly unit). The estimate reports which component costs are grounded in live provider catalogs and which fall back to heuristics, distinguishing API prices from general LLM reasoning. Sources are Azure Retail Prices, AWS Price List (AWS credentials with `pricing:GetProducts` required), and Google Cloud Billing Catalog (`GOOGLE_CLOUD_BILLING_API_KEY` or `GOOGLE_API_KEY` and the Billing API enabled). Ambiguous/unavailable matches use the existing heuristic. Baseline usage is not actual workload consumption; public catalog prices exclude account-specific discounts and are not a quote. Confirm assumptions with the provider's pricing calculator or actual billing data. A request to *"optimize"*/*"reduce the cost of"* the diagram routes here (read-only analysis + recommendations) by default, not to `CloudArch_Pipeline`'s own diagram-mutating pipeline, unless you explicitly ask to apply the suggested changes to the diagram itself.
- **Cloud Architecture Infrastructure-as-Code Generation**: `CloudArch_IaC_Pipeline` generates deployable Infrastructure-as-Code -- Terraform, AWS CloudFormation, Azure ARM/Bicep, Pulumi, or AWS CDK, your choice -- implementing the current cloud architecture diagram. `CloudArch_IaC_Agent` grounds every resource and relationship strictly in the diagram's own components/edges (the same discipline `CloudArch_Consultant_Agent` already uses), writing a real multi-file project structure rather than one monolithic file. `CloudArch_IaC_Validator_Agent` then checks every file's syntax with a REAL parser for its own format -- `python-hcl2` for Terraform, `PyYAML` for YAML, `json`/`ast` for JSON/Python -- not an LLM's own self-assessment; a language with no bundled parser (TypeScript, Go, Java, C#, real `.bicep`) falls back to a clearly-flagged best-effort heuristic check instead of a false claim of validation. Once approved (or the revision limit is hit, in which case any remaining issues are reported plainly), `CloudArch_IaC_Zip_Agent` zips the files into a single downloadable archive (`GET /artifacts/cloudarch_iac/download`, or the web client's **Cloud Architecture** tab "Download IaC ZIP" button) -- if you didn't already say where to save it, it asks rather than guessing a default path. Works the same whether the diagram already exists in the session or is attached directly to the same request (e.g. *"take this cloud architecture and create Terraform for it"*, with a diagram attached) -- the pipeline recognizes and reconstructs an attached/referenced diagram itself before generating.
- **Real LLD Sequence Diagrams**: Each Low-Level Design component's `sequence_flows` entries carry their own inline participants and ordered steps (`design_document_schema.json`'s `sequenceDiagramSpec`), rendered as an actual UML-style sequence diagram (lifelines, sync/async calls, returns) and embedded in the generated document — not a placeholder reference to a diagram that was never produced.
- **Four-Dimension Design Simulation**: A `Design_Architecture_Simulation_Query_Agent` runs a single composite simulation over an existing design document covering:
  - **Resilience** — a Monte Carlo blast-radius/cascading-failure model built from component dependencies, integration points, declared availability targets, and risk register entries, identifying single points of failure and an overall resilience risk rating.
  - **Scalability** — structural bottleneck detection (components many others depend on with no declared elastic/auto-scaling technology), plus any scalability-tagged risks.
  - **Security** — a control-coverage checklist, compliance-standard status tally, security-tagged risks, and an externally-exposed-without-full-controls check.
  - **Latency** — declared performance/latency targets cross-checked against the deepest dependency chain in the architecture, flagging undeclared latency budgets on long request paths.
- **Design Consultant & Scenario Testing**: A `Design_Consultant_Agent` answers general questions about an existing design document (ownership, component responsibilities, requirements clarification), while a `Design_Scenario_Tester` reasons through "what-if" scenarios (e.g. "what if the payments region goes down?") by tracing impact through the dependency and integration-point graph — handing off to the simulation agent for any quantitative estimate.
- **File-Based Requirements Extraction & Multimodal Image Interpretation (opt-in)**: Any process, design-document, or cloud-architecture creation/refinement request can source its requirements from a directory of files instead of (or alongside) direct chat text — just ask, e.g. *"read the files in ./vendor-docs and create a process for onboarding new vendors."* `load_directory_context` extracts and combines text from `.txt`/`.md`/`.csv`/`.docx`/`.pptx`/`.pdf`/`.eml`/`.msg`/`.xls`/`.xlsx`/`.xml`/`.json`/`.vsdx`/`.vsdm` files, plus images (`.png`/`.jpg`/`.jpeg`/`.gif`/`.webp`/`.bmp`/`.tif`/`.tiff`). Images are interpreted via **genuine multimodal vision** (`process_toolkit.ingestion.image_interpreter` using `google-genai` with automatic model fallback `gemini-3.8-flash` → `gemini-3-flash` → `gemini-2.0-flash`, configurable via `GEMINI_IMAGE_MODEL` / `GEMINI_API_KEY`) with `pytesseract` / `tesseract-ocr` OCR fallback when no vision key is available. This enables direct image-to-process (`process_data.json`), image-to-requirements (`requirements_summary.json`), and image-to-cloudarch (`cloudarch_drawio.xml`) translation on both the ADK and Neuro-SAN ports. This is strictly opt-in — absent explicit phrasing, no agent ever reads a directory on its own.
- **Standalone Requirements Summarization & Consultation**: A `Requirements_Summary_Agent` can read a directory of files on its own — without running a full creation pipeline — synthesize a structured requirements summary, report it in plain language in chat, and save it to `output/requirements_summary.json` for later reuse (e.g. *"read the files in ./vendor-docs and summarize the requirements"*). A `Requirements_Consultant_Agent` then lets you ask follow-up questions about that saved summary at any time (e.g. *"what's in the saved requirements summary?"*), and any later process/design/architecture creation request can reuse it instead of re-reading the original documents by saying so explicitly (e.g. *"create a process using the saved requirements summary"*). A `Requirements_Reviewer_Agent` audits that saved summary for quality (SRS/ISO-29148 criteria), a `Requirements_Simulation_Query_Agent` runs a fresh completeness/gap analysis against it, and `Requirements_Doc_Pipeline` synthesizes a brand-new register from a plain-language description and renders it as an ISO/IEC/IEEE 29148-style requirements document in one call.
- **Proposal Response Generation**: Given an already-saved requirements summary (produced by summarizing an RFP/proposal's own files) and a description of your organization's solution/offering, `Proposal_Response_Pipeline` drafts a formal Response to Proposal — a point-by-point compliance matrix addressing every requirement, proposed solution, differentiators, qualifications, risks and mitigations, and pricing approach — grounded in general bid/proposal-management best practice (APMP's Proposal Management Body of Knowledge, Shipley Associates' capture/proposal method) rather than a single named standard, and renders the final Word document in one call (e.g. *"respond to this proposal — our solution offers a cloud-native vendor portal with 24/7 support"*). If no requirements summary is saved yet and the same request also names a directory of RFP/proposal files, `Ensure_Requirements_Summary_Agent` analyzes them itself first, in the same turn — no separate standalone requirements-extraction request needed. Never fabricates pricing figures, certifications, or client-specific facts beyond what the request actually provides. A `Proposal_Response_Consultant_Agent` answers follow-up questions about the saved response, and a `Proposal_Response_Reviewer_Agent` audits it for honesty and substance (fabricated compliance claims, thin placeholder sections, unsupported pricing), applying mechanical corrections only when explicitly asked to fix as well as review.
- **Test Specification Generation**: `Test_Specification_Pipeline` reads whichever of a saved requirements summary, design document, and cloud architecture diagram currently exist (none, one, two, or all three — it checks all of them itself and reports if none are found), self-extracting and saving the requirements summary itself first (reusing `Ensure_Requirements_Summary_Agent`, the SAME pipeline stage `Proposal_Response_Pipeline` uses) when none is saved yet AND the request also names a directory of source files -- e.g. *"import the requirements from ./rfp-docs and create a test specification to drive TDD"* now self-serves the import in the same call, rather than silently dropping the test-specification half of the request. It then generates a structured, traceable test specification validating them: test cases with concrete steps and a specific pass/fail expected result, traceability (`traces_to`) back to the exact requirement id or component name each one targets, mandatory positive/negative test pairing for every security/validation/access-control requirement, explicit state coverage for matching/routing/triage logic (exact-match, ambiguous-match, non-match, each its own test case), quantified SLA criteria for performance targets (percentile vs. hard maximum, flagged as an open question when the source material doesn't say which), and a coverage-gap analysis (`coverage_summary`) listing every requirement/component as either covered or not-covered per source artifact. Large combined source material is handled the same map-reduce way as `Requirements_Summary_Agent` — `Test_Case_Chunk_Generator_Agent` generates test cases from one bounded chunk at a time, and the results are merged, deduplicated, and globally renumbered. Mirrors `Requirements_Doc_Pipeline`'s/`Proposal_Response_Pipeline`'s own one-shot generate-and-render shape -- it renders the final document in the SAME call via `Doc_Creation_Agent`, confirmed via live testing that a bare "create a test specification" request expects an actual document, not just saved JSON. A LATER, separate "regenerate the test specification document" request (e.g. after a reviewer fix) still works through the generic `Create_Doc_Agent` mechanism. A `Test_Consultant_Agent` answers follow-up questions about the saved specification (test cases, coverage gaps, risks, open questions), and a `Test_Reviewer_Agent` audits it for quality — vague steps, unverifiable expected results, missing traceability, duplicate test cases, missing positive/negative pairing, unquantified SLAs, or coverage claims that don't match the actual test cases — applying mechanical corrections only when explicitly asked to fix as well as review.
- **Importing/Restoring Already-Existing Process/Design Documents or a Cloud Architecture Diagram**: Distinct from the directory-based requirements extraction above (which treats a directory's contents as *background* for a *new* process/design the user describes in the same request), `Process_Import_Agent`, `Design_Import_Agent`, and `CloudArch_Import_Agent` treat the directory's contents as an **already-finished** artifact to bring into the toolkit as-is — no brief, no fresh design decisions. Point `Process_Import_Agent`/`Design_Import_Agent` at a directory (e.g. *"import the process documented in ./legacy-sops as a process document"*, *"load the design in ./old-hld-doc and bring it into the toolkit"*) and it reads every supported file, normalizes the content against the real `process_data.json`/`design_data.json` schema (inferring only what the material clearly implies, never inventing steps/components it doesn't support), determines the design document's type (HLD/LLD/Combined) when relevant, validates against the same structural rules every other generator uses, and persists the result — asking first if doing so would overwrite an existing baseline. `CloudArch_Import_Agent` is simpler and stricter: there's no prose to extract from, so it looks for a file that's already valid drawio/mxGraph XML (typically one previously downloaded via `GET /artifacts/cloudarch/download`, re-attached) and persists it **VERBATIM** — no re-derivation at all — after the same overwrite-confirmation step. An attachment literally named `cloudarch_drawio.xml` (or a request like *"use this architectural diagram for further questions"*) routes here, not to `Design_Import_Agent`, even though a diagram and a design document sound similar. Once imported, the artifact is immediately available to every other tool in its own domain (consultant, scenario testing, simulation, updates) exactly as if it had been generated from scratch.
- **Exporting a Flow/Architecture Diagram as Visio (.vsdx), on demand only**: The reverse direction of the Visio import above — `Visio_Export_Agent` exports whichever process or design flow/architecture diagram is already saved on disk as a real Visio file (determining which domain from the request's own wording, e.g. *"export the process flow diagram as Visio"* vs. *"give me a .vsdx of the design architecture"*), and `Cloudarch_Visio_Export_Agent` does the same for the cloud architecture diagram (e.g. *"export this cloud architecture as Visio"*). Neither re-runs analysis, generation, or review, and neither modifies the saved data itself — this is purely additive, triggered ONLY by an explicit request naming "Visio"/".vsdx", never as a side effect of a creation/update/regenerate request. Built from a single committed shape template (`process_toolkit/docgen/templates/blank_shape.vsdx`), copied once per node and connected via the `vsdx` package's own `Connect.create` — the same shared rendering module (`process_toolkit.docgen.vsdx_export`) backs both the ADK and Neuro-San ports, and also the standalone `samples/MCP/ProcessToolkitServer` (its own `export_process_design_vsdx`/`export_cloudarch_vsdx` tools). Download an already-exported file via `download_artifact` (a target phrase containing "vsdx"/"visio") or the dedicated `/artifacts/process_flow_vsdx/download`, `/artifacts/design_flow_vsdx/download`, `/artifacts/cloudarch_vsdx/download` routes.
- **Requirements-Quality Analysis**: Both the standalone summarizer and the pipeline's own analysis agents flag: requirements that conflict with each other (`conflicting_requirements`), requirements too vague to act on (`requirements_needing_clarification`), relative priority (`requirement_priorities` — critical/high/medium/low), important requirements that are *not* stated in the source material but can reasonably be inferred (`inferred_requirements` — always clearly labeled as inferred and **never used by a generation pipeline unless the request explicitly asks to include them**), and entire standard categories (security, disaster recovery, data privacy, etc.) the source material never addresses at all (`coverage_gaps`). All of this is surfaced in chat, saved to the requirements JSON, and carried into the design/process/diagramming pipelines so generation agents can resolve trade-offs using priority rather than guessing.
- **Requirement Traceability Register**: Every atomic requirement identified during analysis gets a stable id (`FR-001`/`NFR-001`/`GOAL-001`/`CON-001`, or `INF-001` for an inferred one), a record of which source file it came from, and one or more concrete acceptance criteria. For the design-document pipeline, this register is mapped directly into `design_document_schema.json`'s `requirements.functional_requirements`/`requirements.non_functional_requirements`/`requirements.traceability_matrix` sections — closing a gap where the HLD/Combined generator previously never populated that part of the schema — giving every generated design document real, ISO/IEC/IEEE 29148-style requirement traceability.
- **Requirements-Aware Consultation & Simulation**: Every consultant, scenario-tester, and simulation-query agent (`Consultant_Agent`, `Design_Consultant_Agent`, `Scenario_Tester`, `Design_Scenario_Tester`, `CloudArch_Consultant_Agent`, `CloudArch_Simulation_Query_Agent`, `CloudArch_Attack_Simulation_Query_Agent`, `CloudArch_FinOps_Agent`, `Design_Architecture_Simulation_Query_Agent`, `Simulation_Optimization_Query_Agent`) also checks once per conversation for a saved requirements summary (`load_requirements_summary`) alongside the process/design/diagram it's actually answering about. A `NOT_FOUND` status changes nothing. If a summary exists and the question is specifically about requirement fulfillment, coverage, or a gap (e.g. *"does this diagram satisfy the encryption-at-rest requirement?"*, *"would this what-if scenario breach our SLA?"*), the agent cross-checks the stated requirement against the actual process/design/diagram data and says plainly whether it's met, partially met, at risk, or not addressed — naming the responsible component or step. For any other question it stays silent on the subject; it never volunteers the requirements summary unprompted. The three pipeline-internal auto-revision gates (`Compliance_Agent`, `Design_Architecture_Simulation_Agent`, `Simulation_Optimization_Agent`) are deliberately excluded, since they run automatically mid-creation with no user turn to ask a fulfillment question against.
- **Enterprise Agile Portfolio Backlog (`Portfolio_Backlog_Pipeline`)**: Generates or updates a traceable Enterprise Agile Portfolio Backlog (`portfolio_backlog.json` + 4-tab Excel workbook `portfolio_backlog.xlsx` with WSJF scoring, Cost of Delay, role-mix costing at \$1,200/person-day, 1.5 person-days/SP, and 20% contingency) from a saved design, saved requirements summary, **or** a saved FinOps, ITSM Maturity, C2M2, or NIST CSF 2.0 assessment — backed by `Portfolio_Backlog_Consultant_Agent` and `Portfolio_Backlog_Reviewer_Agent`.
- **Microsoft Project (MSPDI XML) & PERT/CPM Project Planning (`Project_Plan_Pipeline`, `Project_Plan_Export_Agent`, `Project_Plan_Reviewer_Agent`)**: Exports illustrative MSPDI XML project plans (`portfolio_backlog_project_plan.xml` or `proposal_response_project_plan.xml`) and companion PERT/CPM critical-path network diagrams (`*_pert_cpm.png`), enforcing working days, holidays, concurrency caps, and target timescales, audited by `Project_Plan_Reviewer_Agent`.
- **Enterprise Architecture Artifacts (`EA_Pipeline`, `EA_Consultant_Agent`, `EA_Scenario_Tester`)**: Generates and updates Enterprise Architecture artifacts (`ea_data.json`, separate Architecture Vision and Architecture Definition `.docx` files, and companion `.pptx`) loosely aligned with general ADM Phases A–G, audited by `EA_Governance_Agent`. *(Independent open-source utility; not affiliated with, endorsed by, or certified by The Open Group.)*
- **Operational ITSM Process Engineering (`Full_ITSM_Pipeline`, `Update_ITSM_Pipeline`, `ITSM_Import_Agent`, `ITSM_Consultant_Agent`, `ITSM_Reviewer_Agent`, `ITSM_Scenario_Tester`, `ITSM_Simulation_Query_Agent`)**: Full lifecycle for the core five ITIL practices (Incident, Problem, Change, Request Fulfillment, Service Level Management) plus light CMDB and RACI governance (`itsm_data.json`, `.docx`, `.pptx`).
- **FinOps Assessment & Cost Optimization (`Full_FinOps_Pipeline` + 5 companion agents)**: End-to-end FinOps Foundation 2026 maturity assessment (4 Domains × 22 Capabilities, 5-Lens diagnostic, Crawl/Walk/Run scoring, 4 weighting presets: `enterprise_default`, `regulated_banking`, `cost_reduction_sprint`, `equal`), with multi-asset map-reduce ETL import (FOCUS CSVs, Excel, decks, docs), interview kits, guided turn-by-turn self-assessments, longitudinal baselines (`output/assessment_baselines/finops/`), deterministic 12-month sequential-netting savings simulation, and synchronized Word report, `.pptx` deck, and 14-tab `finops_assessment_questionnaire.xlsx`.
- **Vendor-Neutral Enterprise ITSM Maturity Assessment (`Full_ITSM_Maturity_Pipeline` + 5 companion agents)**: End-to-end maturity assessment across 4 Domains × 24 Practices and 5 Orthogonal Dimensions (Initial 1.0 to Optimizing 5.0), 7 weighting presets (6 industry profiles + `equal`), Fragile Heroics detection, multi-asset ETL, guided turn-by-turn interviews, saved baselines, deterministic 12-month operational efficiency simulation, and synchronized 15-chapter `.docx`, `.pptx`, and 13-tab `itsm_maturity_questionnaire.xlsx`. *(Independent utility; not affiliated with or endorsed by PeopleCert, AXELOS Limited, or ISO.)*
- **Cybersecurity Maturity Assessments — C2M2 v2.1 & NIST CSF 2.0 (`Full_C2M2_Pipeline` / `Full_NIST_CSF_Pipeline` + 5 companion agents each)**:
  - **C2M2 v2.1**: 10 Domains, 43 Objectives, optional **356-practice** self-evaluation (`Practice Self-Evaluation`), MIL0–MIL3 (0.0–3.0 scale), 5 Orthogonal Dimensions, separated security KPIs, Fragile Heroics / Paper Compliance detection, 7 weighting presets (`enterprise_default`, `critical_infrastructure_ot`, `regulated_banking`, `healthcare`, `cloud_saas_digital`, `public_sector`, `equal`), multi-asset ETL, guided turn-by-turn self-assessment, saved baselines, deterministic 12-month risk-reduction simulation, and synchronized 15-chapter `.docx`, 16:9 `.pptx`, and 17–18 tab `c2m2_questionnaire.xlsx`.
  - **NIST CSF 2.0**: 6 Core Functions, 22 Categories (`GV.OC`–`RC.CO`), optional **106-subcategory** self-evaluation (`Subcategory Self-Evaluation`), Implementation Tiers 1–4 (1.0–4.0 scale), 5 Orthogonal Dimensions, separated security KPIs, Fragile Heroics / Paper Compliance detection, 7 weighting presets (same 6 industry profiles + `equal`), multi-asset ETL, guided turn-by-turn self-assessment, saved baselines, deterministic 12-month risk-reduction simulation, and synchronized 15-chapter `.docx`, 16:9 `.pptx`, and 17–18 tab `nist_csf_questionnaire.xlsx`.
- **Inline Chat Visuals, Agent Discovery API, SSO/GDPR & MCP Transport**:
  - Agents emit fenced ```` ```chart ```` and ```` ```diagram ```` specs (and live session `artifact` embeds) rendered inline as interactive, PNG-exportable SVGs in the companion WebClient.
  - Exposes a full **Agent Discovery API** (`/.well-known/agent.json`, `/agents`, `/capabilities`, `/workflows`, `/artifacts/contracts` — 70 Agent Cards, 11 Workflow Definitions, 21 Artifact Contracts) and serves the static WebClient directly at `/`.
  - Supports **optional SSO (Google, Microsoft Entra ID, generic OIDC)** with encrypted session cookies, CLI `--login`/`--logout`/`--whoami`, and **GDPR/CCPA self-service data export & erasure** (`/auth/user/export`, `DELETE /auth/user/data`).
  - Routes all toolkit operations through `shared/process_interface`, allowing seamless switching between in-process execution (`PROCESS_TOOLKIT_MODE=local`, default) and the standalone MCP server (`PROCESS_TOOLKIT_MODE=mcp`, `PROCESS_TOOLKIT_MCP_URL`).
- **Downloading Generated Artifacts**: Save a copy of generated Word documents (`.docx`), executive decks (`.pptx`), Excel workbooks (`.xlsx`), Visio diagrams (`.vsdx`), cloud architecture XML (`cloudarch_drawio.xml`), IaC archives (`cloudarch_iac.zip`), MSPDI project plans (`.xml`), PERT/CPM diagrams (`.png`), or structured JSON artifacts — three ways: natural-language `download_artifact` in chat, local CLI control lines (`list` / `download <filename> [destination]`), or the REST API / WebClient download buttons (see [Downloading generated artifacts](#downloading-generated-artifacts) below). See [Known issues and caveats](#known-issues-and-caveats) for a caveat on exposing the chat-driven download tool beyond local use. Developed in tandem with the neuro-san port's own identical feature.

---

### 🚀 Autonomous Execution Flow

1. **Requirement Extraction**: The Analysis Agent converts user intent into a machine-readable JSON Requirements Specification.
2. **Iterative Refinement**: Design and Compliance agents loop, refining the process until operational and regulatory criteria are satisfied. This cycle includes testing and optimization.
3. **Schema Stabilization**: The Normalizer Agent maps the finalized design to a stable documentation contract and saves the state to `process_data.json`.
4. **Artifact Engineering**: The Documentation Agent renders diagrams and generates the final specification (Word document) from the local state.

---

### 🚀 Autonomous Design Document Execution Flow

1. **Requirement Extraction**: The Design Analysis Agent converts user intent (target architecture, constraints, quality attributes) into a machine-readable design requirements specification, and determines whether an HLD, LLD, or Combined document is being requested.
2. **Iterative Refinement**: Design and review agents loop over the HLD/LLD/Combined content — components, dependencies, integration points, risk register, security architecture, scalability/performance targets — until the document is structurally complete against `design_document_schema.json`.
3. **Schema Stabilization**: The design-side Normalizer Agent maps the finalized design to the stable `design_document_schema.json` contract and saves the state to `output/design_data.json`.
4. **Cloud Architecture Diagramming**: The `CloudArch_Pipeline` reviewer/generator loop renders a cloud/UML-style architecture diagram from the components, dependencies, and integration points in the finalized design.
5. **Artifact Engineering**: The Documentation Agent renders the final design specification (Word document) from the local `design_data.json` state, alongside the generated architecture diagram.

Once a design document exists on disk, it can be queried (`Design_Consultant_Agent`), tested against what-if scenarios (`Design_Scenario_Tester`), simulated across resilience/scalability/security/latency (`Design_Architecture_Simulation_Query_Agent`), or updated and re-documented (`Update_Design_Doc_Pipeline`) — mirroring the equivalent process-side capabilities above. Once a cloud architecture diagram exists, it has the same query/simulate/update parity: queried (`CloudArch_Consultant_Agent`), simulated across resilience/scalability/latency (`CloudArch_Simulation_Query_Agent`), attack-simulated from an adversarial perspective (`CloudArch_Attack_Simulation_Query_Agent`), cost-estimated and optimized (`CloudArch_FinOps_Agent`), or modified via natural language (`CloudArch_Pipeline`).

---

## 🏗️ Repository Layout

```
samples/GCP/ProcessEngineering/
├── CODE_OF_CONDUCT.md
├── CONTRIBUTORS.md
├── Dockerfile                  # Production image (build from repo root)
├── Dockerfile.ollama           # Self-contained Ollama + ADK REST service via supervisord
├── README.md
├── TECHNICAL_NOTES.md
├── pyproject.toml              # Editable dependency on shared/process_interface (+ uv.lock)
├── requirements.txt            # Pip requirements (editable shared/process_interface & process_toolkit)
├── requirements-dev.txt
├── supervisord.conf
├── codeDoc/                    # Architecture class/sequence docs and diagram generator
├── demo/                       # Demo recordings
├── examples/                   # 30+ sample domains (AgileSCRUM, ScaledAgile, DesignServiceHLD,
│                               # EnterpriseArchitecture, ExecutiveDecks, FinOps, ITSM_Maturity,
│                               # C2M2, NIST_CSF, PortfolioBacklog, Proposals, TestSpecifications, XML, ...)
├── images/                     # Process Viewer and WebClient inline graphic SVG samples
├── instructions/               # Domain-grouped LLM prompt templates (.txt)
│   ├── common/
│   ├── process/
│   ├── design/
│   ├── cloudarch/
│   ├── itsm/
│   ├── finops/
│   ├── itsm_maturity/
│   ├── c2m2/
│   └── nist_csf/
├── process_agents/             # 140 Python modules across 9 domain subpackages + 5 root shims
│   ├── agent.py                # CLI / -d Flask entry point
│   ├── app.py                  # Standalone Process Viewer web app
│   ├── common/                 # 46 modules: orchestrator, REST API, SSE, SSO/GDPR, Agent Discovery,
│   │                           # requirements, proposal, test spec, portfolio backlog, project plan, EA, Visio
│   ├── process/                # 13 modules: process create/update, compliance, sim, subprocess, import
│   ├── design/                 # 12 modules: HLD/LLD create/update, compliance, 4D sim, import
│   ├── cloudarch/              # 13 modules: Draw.io pipeline, sim, attack, FinOps, IaC pipeline, import
│   ├── itsm/                   # 11 modules: operational ITSM create/update, review, sim, import
│   ├── finops/                 # 10 modules: FinOps Foundation 2026 assessment & optimization suite
│   ├── itsm_maturity/          # 10 modules: vendor-neutral ITSM maturity assessment suite
│   ├── c2m2/                   # 10 modules: C2M2 v2.1 cybersecurity maturity suite
│   └── nist_csf/               # 10 modules: NIST CSF 2.0 cybersecurity maturity suite
├── properties/
│   └── agentapp.properties     # Model, retry/timeout, compaction, web service, feature flags
└── tests/                      # 49 pytest modules (wiring, REST/SSE/SSO, CLI, domain workflows)
```

Shared deterministic logic is **not** duplicated here — this sample depends on editable
[`shared/process_interface`](../../../shared/process_interface) (11 test modules; switches between
in-process `local` execution and remote HTTP `mcp` calls via `PROCESS_TOOLKIT_MODE`), which wraps
[`shared/process_toolkit`](../../../shared/process_toolkit) (87 test modules; JSON schemas,
Word/PowerPoint/Excel generators, deterministic Draw.io layout, Visio `.vsdx` export, MSPDI/PERT-CPM
export, simulations, multimodal vision/OCR ingestion, SSO, and Agent Discovery). Both the ADK and
Neuro-SAN ports share these packages so their outputs stay byte-for-byte compatible.

---

## 🛠 Requirements

- **Google API Key** (or another supported LLM provider's key — see [Choosing a Model / LLM Provider](#choosing-a-model--llm-provider) below): set as `GOOGLE_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or `OPENROUTER_API_KEY` as appropriate. No API key is needed when using a locally-served Ollama model.
- **Python 3.12+** (pinned via `.python-version` / `pyproject.toml`).
- **Dependencies**: See `requirements.txt` and `pyproject.toml` (depends on editable `shared/process_interface`, which pulls in `shared/process_toolkit`). Optional system packages: `graphviz` (for Graphviz-rendered diagrams) and `tesseract-ocr` (OCR fallback for image extraction when no `GEMINI_API_KEY` / `GOOGLE_API_KEY` vision key is configured).

---

## Setup and Run Locally

Run from `samples/GCP/ProcessEngineering/`:

```bash
# Option A: standard venv + pip
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Option B: uv (uses pyproject.toml + uv.lock)
uv sync

# Set the API key matching your configured MODEL in properties/agentapp.properties
export GOOGLE_API_KEY="<YourKey>"

# Run the interactive CLI (primary entry point)
python -m process_agents.agent

# Or run via Google ADK CLI / web UI
.venv/bin/adk run process_agents
```

Notes:
- Consider storing secrets in a `.env` file or secrets manager rather than shell history.
- Both `requirements.txt` and `pyproject.toml` install `shared/process_interface` and `shared/process_toolkit` in editable mode from the monorepo root.

### Configuration & Environment Variables Reference

Most GCP ADK settings can be set in `properties/agentapp.properties` **or** overridden by an environment variable of the same name (case-insensitive via `getProperty()`). Key settings and environment variables:

| Setting / Env Var | Default | Purpose |
|---|---|---|
| `MODEL` | `"gemini-3.8-flash"` | Active LLM model (bare Gemini uses native ADK; prefixed `anthropic/...`, `openai/...`, `bedrock/...`, `ollama_chat/...`, `openrouter/...` uses `LiteLlm`). |
| `GOOGLE_API_KEY` / `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `OPENROUTER_API_KEY` | — | Provider API credentials (or `GOOGLE_CLOUD_PROJECT` for Vertex AI; none needed for Ollama). |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Local or remote Ollama endpoint. |
| `GEMINI_IMAGE_MODEL` | `gemini-3.8-flash` | Override vision model used by `process_toolkit.ingestion.image_interpreter` (auto-falls back to `gemini-3-flash` → `gemini-2.0-flash` → `pytesseract` OCR). |
| `PROCESS_TOOLKIT_MODE` | `local` | `shared/process_interface` dispatch mode: `local` (in-process Python calls) or `mcp` (HTTP calls to `samples/MCP/ProcessToolkitServer`). |
| `PROCESS_TOOLKIT_MCP_URL` | `http://127.0.0.1:8090/mcp` | Remote MCP server URL when `PROCESS_TOOLKIT_MODE=mcp`. |
| `PROCESS_TOOLKIT_MCP_TIMEOUT` | `30.0` | HTTP timeout in seconds for MCP toolkit calls. |
| `loopIterations` | `2` | Maximum generate/review loop iterations for creation/update pipelines. |
| `modelSleep` / `modelTimeoutSeconds` | `3` / `300` | Inter-call pacing delay and per-call LLM timeout (seconds, counting time the computer was asleep). `-f` and `-i` runs keep a Mac awake unless `KEEP_AWAKE=0`. |
| `contextCompactionTokenThreshold` / `contextCompactionEventRetention` | `150000` / `8` | ADK context compaction trigger threshold (tokens) and retained raw events. |
| `maxLlmCallsPerInvocation` | `200` | Circuit breaker capping total LLM calls per top-level user turn. |
| `enableGroundingAgent` / `enableDrawioShapeSearch` | `False` / `False` | Optional OpenAPI grounding stage (`OPENAPI_SPEC`) and `@drawio/mcp` shape lookup tool. |
| `cloudarchTemperature` / `cloudarchTopP` | `0.1` / `1` | Sampling settings for `CloudArch_Agent`. |
| `GOOGLE_CLOUD_BILLING_API_KEY` / AWS credentials | — | Optional live cloud catalog pricing for `CloudArch_FinOps_Agent` (falls back to heuristics when absent). |
| `host` / `port` / `sslCertFile` / `sslKeyFile` | `127.0.0.1` / `8080` | Web service bind host, port, and optional TLS certificate/key paths. |
| `webApiKey` / `allowInsecureWebService` / `webRateLimitPerMinute` | unset / `False` / `30` | Shared-secret API key, non-loopback opt-in, and per-IP rate limit (`<= 0` disables). |
| `sessionMaxAgeDays` / `sessionPurgeIntervalSeconds` | `3` / `3600` | Per-session `output/<session_id>/` retention and background cleanup cadence. |
| `WEBSESSIONDATABASEURL` (`webSessionDatabaseUrl`) | `output/web_sessions.db` | SQLAlchemy URL for ADK `DatabaseSessionService` web chat persistence. |
| `SSO_ENABLED`, `SSO_REQUIRED`, `SSO_SESSION_SECRET`, `SSO_ALLOWED_REDIRECT_ORIGINS`, `SSO_GOOGLE_*`, `SSO_MICROSOFT_*`, `SSO_OIDC_*` | disabled | Optional OAuth2/OIDC Single Sign-On and GDPR/CCPA user data export/erasure routes. |
| `LOGLEVEL` / `debug` / `ALLOW_INSECURE_HTTPS` | `DEBUG` / `True` / `True` | Logging verbosity, debug output, and TLS verification toggle for local testing. |

---

## Choosing a Model / LLM Provider

The active model is configured via the `MODEL` property in `properties/agentapp.properties`. The
format of the model string determines which provider is used. Commented-out examples for every
supported provider are already included in that file.

### Gemini (default)

No prefix. Uses either Vertex AI (when `GOOGLE_CLOUD_PROJECT` / `GOOGLE_PROJECT_ID` is set) or
the Gemini Developer API (when `GOOGLE_API_KEY` is set).

```ini
MODEL = "gemini-3.8-flash"
```

```bash
export GOOGLE_API_KEY="<YourKey>"
# or for Vertex AI:
export GOOGLE_CLOUD_PROJECT="<your-gcp-project>"
```

### Anthropic (Claude)

```ini
MODEL = "anthropic/claude-sonnet-5"
```

```bash
export ANTHROPIC_API_KEY="<YourKey>"
```

### OpenAI

```ini
MODEL = "openai/gpt-4o"
```

```bash
export OPENAI_API_KEY="<YourKey>"
```

### AWS Bedrock

```ini
MODEL = "bedrock/us.anthropic.claude-sonnet-4-5-20250929-v1:0"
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

2. Set the model in `properties/agentapp.properties`:

   ```ini
   MODEL = "ollama_chat/llama3.2"
   ```

3. *(Optional)* Override the Ollama endpoint if it's not on `localhost:11434`, either via
   `agentapp.properties`:

   ```ini
   OLLAMA_BASE_URL = "http://your-host:11434"
   ```

   or via an environment variable:

   ```bash
   export OLLAMA_BASE_URL="http://your-host:11434"
   ```

No API key is needed. The `configure_model_provider` function in `agent.py` detects the
`ollama_chat/` or `ollama/` prefix and skips the credential check; `_resolve_model` in
`agent_wrappers.py` constructs a `LiteLlm` instance with `api_base` set to the Ollama server URL
so every agent's model call is routed correctly.

> [!NOTE]
> This project's agent pipelines make heavy use of structured JSON tool-calls. Use a capable model
> (e.g. `llama3.2`, `qwen2.5:7b`, `mistral-nemo`) that reliably follows tool-calling instructions.
> Smaller or older models may produce malformed JSON or skip tool calls entirely.

### OpenRouter

[OpenRouter](https://openrouter.ai/) is a unified gateway that routes to 300+ models from
OpenAI, Anthropic, Meta, Google, Mistral, and many others — useful when you want to experiment with
different providers without managing separate API keys for each.

1. Get an API key at <https://openrouter.ai/keys>.

2. Set the model in `properties/agentapp.properties` using the `openrouter/` prefix:

   ```ini
   MODEL = "openrouter/openai/gpt-4o"
   # or: MODEL = "openrouter/anthropic/claude-sonnet-4-5"
   # or: MODEL = "openrouter/meta-llama/llama-3.1-8b-instruct"
   # or: MODEL = "openrouter/google/gemini-flash-1.5"
   ```

   Browse available model strings at <https://openrouter.ai/models>.

3. Export your key:

   ```bash
   export OPENROUTER_API_KEY="sk-or-v1-..."
   ```

No other configuration is needed. `configure_model_provider` in `agent.py` validates the key is
present; `_resolve_model` in `agent_wrappers.py` wraps the model string in `LiteLlm`, which
recognises the `openrouter/` prefix and authenticates via `OPENROUTER_API_KEY` automatically.

---

## Test Deployment Emulation using WebUI

To run the web UI locally (emulates the GCP ADK environment):

```bash
.venv/bin/python -m pip install --force-reinstall --no-cache-dir google-adk
.venv/bin/adk web
```

## Using the Agent Locally

To run the agent application via Python:

```bash
python -m process_agents.agent
```

### CLI Flags

| Flag | Description |
|---|---|
| `-i`, `--input "<prompt>"` | Run a single non-interactive prompt and exit. |
| `-f`, `--file <path>` | Execute a batch script of prompts and control lines from a file. |
| `-d`, `--detached` | Run as a detached Flask REST web service (see [Running as a Web Service](#running-as-a-web-service-rest-api)). |
| `--http` | With `-d`, serve plain HTTP on port `8080` instead of HTTPS on port `443`. |
| `-p`, `--port <port>` | With `-d`, override the listening port. |
| `-s`, `--server <host>` | With `-d`, override the bind host (default: `127.0.0.1`). |
| `--login` / `--sso-login` | Authenticate the CLI against a configured SSO provider and cache a local token. |
| `--logout` / `--sso-logout` | Clear the cached CLI SSO token. |
| `--whoami` | Print the currently authenticated CLI SSO user identity. |

### Interactive & Batch Control Lines

In interactive chat or `-f` script files, the CLI handles these local control lines directly (without invoking the LLM):

- `exit` / `quit` / `stop` — exit the CLI cleanly.
- `clear` — clear the terminal screen.
- `# <comment>` — ignored comment line (useful in `-f` test scripts).
- `sleep <seconds>` / `wait <seconds>` — pause execution between scripted turns.
- `$ <shell command>` — run a local shell command inline during a batch script.
- `list` / `list documents` / `ls` — list generated artifacts in `output/` (`.docx`, `.pptx`, `.xlsx`, `cloudarch_drawio.xml`, `cloudarch_iac.zip`, `.vsdx`, `.xml`, `.png`) with size and modified timestamp.
- `download <filename> [destination]` — copy an output artifact to `destination` (defaults to current directory).
- Trailing `\` — multi-line prompt continuation.

Example session:

```bash
python -m process_agents.agent
- Starting Process Architect Orchestrator in local chat mode...

Process Architect Orchestrator (local mode)
Type 'exit' to quit.

[user]: create an End-to-End AI Governance process that includes (RAI + Risk Management + Operating Models + Change Management)      
- Starting process pipeline at 2026-02-10 13:05:12. This will take some time...
- Finished process pipeline at 2026-02-10 13:17:19...

[ArchitectBot]: Successfully generated a professional ISO-formatted Word document: output/End-to-End_AI_Governance_Process.docx
[user]: list
[user]: exit
Exiting Process Architect Orchestrator.
```

---

## Running as a Web Service (REST API)

The same root agent (`process_agents.agent`) can also be run **detached** as a
Flask web service instead of a local CLI chat loop, exposing the orchestrator
over a REST `/chat` endpoint. This is off by default -- it only activates when
`-d`/`--detached` is passed.

```bash
python -m process_agents.agent -d
```

Flags:

| Flag | Description |
|---|---|
| `-d`, `--detached` | Run as a detached web service instead of the interactive/file/single-prompt CLI. |
| `--http` | Serve plain HTTP on port `8080` instead of the default HTTPS on port `443`. |
| `-p`, `--port` | Override the listening port (default: `443` for HTTPS, `8080` for `--http`). |
| `-s`, `--server` | Override the host it binds to (default: the `host` property/env var, or `127.0.0.1`). Only valid with `-d`/`--detached`. |

`-d` alone serves **HTTPS on port 443** by default. Add `--http` for plain
HTTP on port 8080, `-p`/`--port` to listen on a different port either way,
or `-s`/`--server` to bind to a different host than the `host` property:

```bash
# HTTPS on the default port 443 (requires root/cap_net_bind_service on most systems)
python -m process_agents.agent -d

# HTTPS on a non-privileged port
python -m process_agents.agent -d -p 8443

# Plain HTTP on the default port 8080
python -m process_agents.agent -d --http

# Plain HTTP on a custom port
python -m process_agents.agent -d --http -p 9000

# Bind to all interfaces instead of loopback-only (requires webApiKey/WEBAPIKEY to be
# set, or allowInsecureWebService=True, or this refuses to start -- see "Authentication
# and rate limiting" below)
python -m process_agents.agent -d --http -s 0.0.0.0
```

### TLS certificates

If `sslCertFile` and `sslKeyFile` are set in `properties/agentapp.properties`
(or the equivalent env vars), those are used for HTTPS. Otherwise an ad-hoc,
self-signed certificate is generated automatically (requires the `pyOpenSSL`
package, already listed in `requirements.txt`) -- fine for local testing, but
you should supply real certificates for anything beyond that:

```ini
[SETTINGS]
sslCertFile = "/path/to/fullchain.pem"
sslKeyFile  = "/path/to/privkey.pem"
```

### Authentication and rate limiting

`-d` defaults to HTTPS on `127.0.0.1` (loopback-only) specifically so it's
safe to run with no further config for local use. **Set `webApiKey` before
exposing it beyond your own machine** (i.e. before changing `host` to
`0.0.0.0` or any other non-loopback address):

```ini
[SETTINGS]
webApiKey = "a-long-random-value"
```

Once set, API routes require `webApiKey` via either header (`Authorization: Bearer <key>` or `X-API-Key: <key>`), **except** public liveness, static WebClient assets (`/` and `/index.html`, `/style.css`, `/app.js`, `/favicon.ico`), `/auth/*` SSO/compliance endpoints, and the public Agent Discovery endpoints (`/.well-known/agent.json`, `/agents`, `/agents/<name>`, `/capabilities`, `/workflows`, `/workflows/<workflow_name>`, `/artifacts/contracts`, `/artifacts/contracts/<artifact_type>` — note `/agents/<name>/instructions` remains auth-protected). When SSO is enabled (`SSO_ENABLED=true`), authenticated SSO session cookies and bearer tokens are also honored alongside `webApiKey`.

```bash
curl -sk -X POST https://localhost:8443/chat \
  -H "Authorization: Bearer a-long-random-value" \
  -H "Content-Type: application/json" \
  -d '{"query": "hello"}'

# or: -H "X-API-Key: a-long-random-value"
```

If `host` is changed to a non-loopback address with no `webApiKey`
configured, the service refuses to start at all rather than silently running
an unauthenticated, model-backed chat API reachable from anywhere the port
is open — set `allowInsecureWebService = True` instead if you specifically
want that (e.g. a trusted internal network with no key). Every route is also
capped at `webRateLimitPerMinute` requests/minute per source IP (default 30;
`<= 0` disables it). `sessionMaxAgeDays`/`sessionPurgeIntervalSeconds` (see
[Per-session output isolation](#per-session-output-isolation) below) follow
this same properties-file-or-env-var convention.

### REST API

The service exposes the following route groups (and automatically serves the static WebClient UI from `samples/WebClient/ProcessEngineering/public` at `GET /`, `/index.html`, `/style.css`, `/app.js`, `/favicon.ico` when present):

#### Chat, Streaming & Session Logs

| Method | Path | Description |
|---|---|---|
| `POST` | `/chat` | Send a query (`{"query": "...", "session_id": "...", "files": [{"name", "mime_type", "data_base64"}]}`) and receive the full response + token usage. |
| `POST` | `/chat/stream` | Same request body (including optional `"files"` attachments); streams `text/event-stream` SSE progress, job-duration, delta, usage, and done events. |
| `POST` | `/chat/<session_id>/stop` | Cancel that session's in-flight `/chat/stream` turn, if any. |
| `DELETE` | `/chat/<session_id>` | Drop a session's server-side DB state and delete `output/<session_id>/`. |
| `GET` | `/logs` | Retrieve recent server-side session logs (scoped by cookie or `?session_id=`). |
| `GET` | `/chat/<session_id>/logs` | Retrieve server-side execution logs for a specific session. |
| `GET` | `/status` | Liveness probe — reports `{"status": "live", "backend": "adk", "model": "..."}`. |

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

#### Agent Discovery API & Agent Instructions

Powered by `process_toolkit.agentic_web` (**70 Agent Cards**, **11 Workflow Definitions**, **21 Artifact Contracts**):

| Method | Path | Description |
|---|---|---|
| `GET` | `/.well-known/agent.json` | Machine-readable A2A / Agentic Web discovery manifest for the orchestrator. |
| `GET` | `/agents` | List all 70 Agent Cards (filterable by domain/capability). |
| `GET` | `/agents/<name>` | Retrieve a single Agent Card by name. |
| `GET` | `/agents/<name>/instructions` | Retrieve an agent's live ADK `instruction` text (auth-protected; powers the WebClient Agent Network tab). |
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

It replies with the `session_id` (create a new one if you didn't supply one,
or if the one you supplied is unknown), the original `query`, the agent's
`response`, and a `usage` field reporting how many tokens that turn spent:

```json
{
  "status": "ok",
  "session_id": "2c5689ca-095a-465d-971e-06b18e200ea9",
  "query": "create an End-to-End AI Governance process ...",
  "response": "Successfully generated a professional ISO-formatted Word document: output/End-to-End_AI_Governance_Process.docx",
  "usage": {"prompt_tokens": 18420, "completion_tokens": 3190, "total_tokens": 21610, "model": "gemini-3.8-flash"}
}
```

`usage` is accumulated from each non-partial `Event`'s own `usage_metadata` across the whole turn (a
multi-agent turn makes several separate model calls, one per sub-agent/tool-using step). Restricted
to non-partial events deliberately -- ADK's own `Runner` only ever persists non-partial events into
session history ("We should append non-partial events only" -- see `Runner._should_append_event` in
the installed `google-adk` package), so there is exactly one non-partial event per real model call,
with no risk of a single streamed call's chunks being counted more than once; see
`_accumulate_event_usage`'s own docstring for the full reasoning. `model` is this deployment's single
statically-configured `MODEL` property (also reported standalone by `GET /status`, below). `usage` is
`null` if, for whatever reason, no model call reported any usage metadata at all. The web client's
**Token Usage**
tab (see its own README) is what actually consumes this.

The response also sets a `process_architect_session` cookie carrying the same
`session_id`, so browser-based or cookie-aware clients (e.g. a follow-up chat
UI) get multi-turn continuity for free without having to track and resend
`session_id` themselves. Send `"new_session": true` without a
`session_id` to ignore the cookie and start a fresh chat, as the web client's **+ New chat** does. Pure REST clients (curl, server-to-server callers)
can instead track and resend `session_id` explicitly -- whichever is
supplied wins, and if neither resolves to a known session a fresh one is
created and handed back both ways. Each session keeps its own conversation
history server-side, so multiple chats/users can run concurrently against the
same running service.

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

(`-k` above skips certificate verification, appropriate only when testing
against the ad-hoc self-signed certificate -- drop it once you're using a
real certificate.)

### Streaming

`POST /chat/stream` takes the exact same request body as `POST /chat`, but instead of blocking
until the whole turn is done and returning one JSON body, it responds with `Content-Type:
text/event-stream` -- a live sequence of `data: {...}\n\n` events as the agent network actually
works, ending with a `"status": "done"` event carrying the same `response` text `/chat` would have
returned:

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
  (`process_agents/common/active_pipeline.py`). The web client shows it as a colored label.
- `"job_started"` / `"job_finished"` events announce a job expected to be slow:
  `{"status": "job_started", "job": "Portfolio_Backlog_Pipeline", "label": "...", "text": "...",
  "estimated_seconds": 240, "estimate_basis": "default"}`. The estimate is the median of that job's
  last 10 real durations (`output/job_durations.json`, `"estimate_basis": "history"`); until it has
  run once it is a rough 4-minute default. A job counts as long at 30 seconds or more. The web client
  shows these as a progress bar with the estimated time left.
- `"delta"` events carry the answer text **so far** -- always the full current state, not a
  fragment to append -- so a client can just replace whatever it's showing with the latest `text`.
  Genuine typewriter-effect partial chunks come through here when the underlying model streams
  tokens (via `StreamingMode.SSE`, a separate `RunConfig` used only for this route -- `POST /chat`
  and every other call site are unaffected).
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
**real** cancellation of the running asyncio `Task` driving that turn's model calls, not merely the
client giving up on the HTTP connection -- a client that just stops reading the stream does NOT, by
itself, stop the background thread's actual model call (and its real token cost) from running to
completion regardless. The cancelled turn's own `/chat/stream` response receives one final
`{"status": "stopped", "response": "<partial answer so far>", "usage": {...}}` event over the
**same, still-open** connection before it closes, reporting whatever text/tokens had accrued up to
the moment of cancellation. See `_accumulate_event_usage`/`_active_stream_tasks`/`chat_stop` in
`agent.py` for the mechanics -- in short, the Flask route that used to just `asyncio.run(...)` the
turn's coroutine now creates it as a trackable `Task` on an explicitly-managed event loop, registers
`(loop, task)` for that session, and `chat_stop` reaches in via
`loop.call_soon_threadsafe(task.cancel)`. The web client's Stop button (shown in place of Send while
a turn is streaming) is what actually calls this in practice.

### Process/Design artifacts

`GET /artifacts/<name>` supports all **18 canonical artifact names** (plus aliases) listed in the REST API table above — returning parsed JSON for the 12 schema artifacts (`process`, `design`, `requirements`, `proposal_response`, `test_specification`, `portfolio_backlog`, `enterprise_architecture`, `itsm`, `finops`, `itsm_maturity`, `c2m2`, `nist_csf`), raw drawio XML for `cloudarch`, parsed Visio graph JSON for `process_flow_vsdx`/`design_flow_vsdx`/`cloudarch_vsdx`, and parsed MSPDI schedule JSON for `portfolio_backlog_project_plan`/`proposal_response_project_plan`:

```json
{"status": "ok", "name": "process", "data": { "...": "..." }}
```

Pass `?session_id=<id>` (or rely on the `process_architect_session` cookie) to target a specific web session. Derived artifacts (Visio graphs, MSPDI project plans, PERT/CPM charts) are auto-generated on demand via `ensure_derived_artifact()` when their parent JSON exists; otherwise 404 is returned if the artifact has not been generated yet, or 400 for an unrecognized `name`. This is deliberately a raw file read rather than `load_master_process_json`/`load_master_design_json` (which fall back to blank templates). The web client's **Artefact Browser** tab consumes this endpoint.

### Downloading generated artifacts

Three ways to get a local copy of a generated Word document, the cloud architecture diagram, or the
generated IaC zip, sharing the same underlying resolution/copy logic
(`process_agents/common/artifact_downloads.py`):

**In chat (natural language)** -- the root orchestrator's `download_artifact` tool. Just ask,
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

**Saving/resuming a requirements summary** works the same way but through one agent instead of two:
`GET /artifacts/requirements/download` (web client: the **Artefact Browser** tab's dropdown, set
to **Requirements JSON**) saves the exact, current `requirements_summary.json`. Re-attaching it to a later chat turn is
recognized by `Requirements_Summary_Agent` itself (not a separate import agent -- it already reads a
directory and already calls `save_requirements_summary` directly, with no review loop to bypass, so
the literal-restore check is just one more step in its own instructions), which restores it
**verbatim** rather than re-summarizing it as prose. Unlike process/design, `requirements_summary.json`
has no JSON Schema validation at all (by design -- see `process_toolkit.schema.requirements_json`),
so there is no "failed validation" rejection case here; any JSON object containing a
`requirements_register` (or old-format) key is accepted as-is.

**Saving/resuming a proposal response** works the same way: `GET /artifacts/proposal_response/
download` (web client: the same tab's dropdown, set to **Proposal Response JSON**) saves the
exact, current `proposal_response.json`. Re-attaching it to a later chat turn is recognized by
`Proposal_Response_Agent` itself (same reasoning as `Requirements_Summary_Agent` -- it already
calls `save_proposal_response` directly, with no review loop to bypass), which restores it
**verbatim** rather than re-drafting it. Also no JSON Schema validation on the save path (see
`process_toolkit.schema.proposal_response_json`); any JSON object containing a `compliance_matrix`
key is accepted as-is.

**Downloading (but not resuming) a test specification**: `GET /artifacts/test_specification/
download` (web client: the same tab's dropdown, set to **Test Specification JSON**) saves the
exact, current `test_specification.json`. Unlike the four artifacts above, this one is
**download-only** -- `Test_Specification_Pipeline`'s own main agent never reads a directory or an
uploaded file itself (it only ever reads the already-saved requirements/design/cloudarch artifacts
directly; its own `Ensure_Requirements_Summary_Agent` pre-stage reads a directory only to extract a
REQUIREMENTS SUMMARY, never a `test_specification.json`), so there is no literal-restore step
anywhere in this pipeline's own instructions to recognize a re-attached `test_specification.json`.
Re-attaching it to a later chat turn has no special handling; it is not currently possible to
resume a test specification the way a process/design/requirements summary/proposal response can be.

The cloud architecture diagram works the same way: `GET /artifacts/cloudarch/download` (web client:
the **Cloud Architecture** tab's own "Download XML" button) saves the exact, current
`cloudarch_drawio.xml`. Re-attaching it to a later chat turn -- "use this architectural diagram for
further questions", or any import/restore phrasing -- is recognized by `CloudArch_Import_Agent`,
which restores it **verbatim** (byte-for-byte, no re-generation) rather than treating it as source
material to redesign from, after the same overwrite-confirmation step.

### Per-session output isolation

Every file a turn generates (`process_data.json`/`design_data.json`, `cloudarch_drawio.xml`,
generated `.docx` documents, `pipeline.lock`, everything resolved through `process_toolkit.paths`) is
written under `output/<session_id>/` instead of flat `output/` under `-d` mode, where `<session_id>`
is the same server-minted id already returned as `"session_id"` in every `/chat`/`/chat/stream`
response and set as the `process_architect_session` cookie -- two concurrent web sessions can no
longer read or overwrite each other's artifacts. `GET /artifacts/*` and the download routes above
resolve the same way, via that same cookie; a caller with no session cookie at all (e.g. a direct API
client that never called `/chat` first) falls back to flat `output/`, unchanged from before this
existed. Same contract as the neuro-san port's own `cli.py -d --flask`.

The interactive/`-f`/plain CLI modes are unaffected -- they never serve more than one session at a
time, so there was no cross-session collision to fix there, and they still write straight to flat
`output/`.

A background thread sweeps `output/` for session directories untouched for `sessionMaxAgeDays`
(property/env var, default `3`), checking every `sessionPurgeIntervalSeconds` (property/env var,
default `3600`, hourly) -- started once when `-d` boots, following this port's own `getProperty`
convention (properties file, falling back to `SESSIONMAXAGEDAYS`/`SESSIONPURGEINTERVALSECONDS`). A
session directory with a request currently in flight is never purged regardless of how stale it
looks. `DELETE /chat/<session_id>` also removes that session's directory immediately, rather than
waiting for the next sweep.

Web conversation history is stored separately from this per-session artifact directory by ADK's
`DatabaseSessionService`. By default it uses the SQLite database `output/web_sessions.db`; set
`WEBSESSIONDATABASEURL` (or `webSessionDatabaseUrl` in the properties file) to use another
SQLAlchemy-supported database URL. Keep this database on durable storage to retain chats across
backend restarts. Idle eviction only drops the in-memory cache; `DELETE /chat/<session_id>` removes
the persisted ADK session. Sessions created before database-backed persistence was enabled cannot
be recovered after a restart.

### Browser client

[`samples/WebClient/ProcessEngineering`](../../WebClient/ProcessEngineering/README.md) is a small
static chat UI (no build step, no server of its own) for this REST API, including an **Artefact
Browser** tab that hierarchically browses whichever artifact `GET /artifacts/<name>` above returns.
It also works unmodified against the neuro-san port's own `cli.py -d --flask`, which exposes an
identical contract -- point it at whichever backend's Base URL you're running.

The service responds to cross-origin requests (reflecting the caller's `Origin` header on every
response, including the `OPTIONS` preflight) so that static page can call it directly from a
browser without a proxy in front. This doesn't widen the service's actual exposure: the web client
authenticates each turn via an explicit `session_id` in the request body rather than a cross-origin
cookie, and every route is still gated by `webApiKey`/`webRateLimitPerMinute` exactly as above.

## Docker Usage

Build from the **repository root** (required because the Dockerfile copies `shared/process_interface` and `shared/process_toolkit` from the monorepo):

```bash
docker build -f samples/GCP/ProcessEngineering/Dockerfile -t adkprocesseng .
```

Interactive run (persist output to local `output/` directory):

```bash
docker run -it --rm \
  -v "$(pwd)/output:/app/samples/GCP/ProcessEngineering/output" \
  -e GOOGLE_API_KEY="${GOOGLE_API_KEY}" \
  adkprocesseng:latest
```

Detached REST API + built-in WebClient run:

```bash
docker run --rm -p 8080:8080 \
  -v "$(pwd)/output:/app/samples/GCP/ProcessEngineering/output" \
  -e GOOGLE_API_KEY="${GOOGLE_API_KEY}" \
  -e WEBAPIKEY="change-me" \
  adkprocesseng:latest \
  python -m process_agents.agent -d --http -s 0.0.0.0 -p 8080
```

Notes:
- The image's default `CMD` runs `python -m process_agents.agent` (the interactive CLI, not `adk run`).
- Ensure your host `output/` folder is writable by the container's non-root user.

### Self-Contained Local Ollama Server (`Dockerfile.ollama`)

A dedicated multi-process Dockerfile is provided that runs the **Ollama daemon**, pulls an appropriate model (default: `llama3.2`), and starts the **ADK REST service** (`process_agents.agent -d --http -p 8080`) orchestrated via `supervisord`. No external API keys or remote connections are needed.

Build from repository root:

```bash
docker build -f \
  samples/GCP/ProcessEngineering/Dockerfile.ollama \
  -t adkprocesseng-ollama .
```

Run container:

```bash
docker run --rm \
  -p 8080:8080 \
  -p 11434:11434 \
  -v "$(pwd)/output:/app/samples/GCP/ProcessEngineering/output" \
  adkprocesseng-ollama
```

To run with a different Ollama model (e.g. `qwen2.5:7b` or `mistral`):

```bash
docker run --rm \
  -p 8080:8080 \
  -p 11434:11434 \
  -e OLLAMA_MODEL="qwen2.5:7b" \
  -e MODEL="ollama_chat/qwen2.5:7b" \
  -v "$(pwd)/output:/app/samples/GCP/ProcessEngineering/output" \
  adkprocesseng-ollama
```

To persist downloaded Ollama models across container restarts, mount `/home/adk_process_user/.ollama`:

```bash
docker run --rm \
  -p 8080:8080 \
  -p 11434:11434 \
  -v ollama_models:/home/adk_process_user/.ollama \
  -v "$(pwd)/output:/app/samples/GCP/ProcessEngineering/output" \
  adkprocesseng-ollama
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
- "As an enterprise architect, I want you to create a detailed enterprise-level ADM-aligned Enterprise Architecture management process document that will allow me to manage the enterprise architecture for different integrated products created by different teams working on different cadences, ensuring dependencies are coordinated and features are approved at an architectural level before implementation."
- "Please create me a data governance and management process strategy for managing corporate data that will be used in AI strategies"
- "Please compose an HR process that utilizes generative artificial intelligence (GenAI) to augment tasks such as curriculum vitae (CV) review, job specification creation, employee reviews, employee grievance processes and ALL other standard HR process. Implement robust safeguards to ensure that human intervention is utilized when necessary, and prevent GenAI from adversely affecting processes or reputation by being excessively employed in areas where human expertise is required. Additionally, ensure that all training data or AI-generated results adhere to privacy and ethical usage regulations."
- "Please create me an SDLC process for developing products at the Enterprise/Program-level using the latest Agile SAFe framework. I want the process to include - Program level management, release train management, ERM program release planning, big room planning, deployment management of releases, processes for handling dependencies be groups, configuration management procedures, processes for interacting with the System Team and anything else I might have missed that is relevant to SAFe."
- "Act as COO/Architect. Design a SaaS L0 Value Chain with 6 phases: 1. Strategic Management, 2. Product Strategy, 3. Go-To-Market, 4. SDLC, 5. Customer Success, 6. Corporate Functions (HR/Finance/Security). For each phase, provide: Professional description paragraph, Primary Stakeholders, Inputs/Outputs (artifacts), and 3-5 Sub-processes. Flow: Strategy -> Product -> Engineering -> Sales. Ensure active voice and format for mapping to JSON keys: process_name, stakeholders, process_steps, and process_owner."
- "Act as a Pharma COO and Architect to design an end-to-end Level 0 Value Chain for a drug development company, covering the lifecycle from Discovery and Pre-Clinical testing through Clinical Development, Regulatory approval, Manufacturing, and Commercial market access."
- "You are a god. you want to create a world in 1 month and you need to put together a detailed process on how you are going to create that world, with its natural processes, ecosystems and balanced life forms. Ensure the process descriptions are detailed and cover the main activities that you need to do in other to create a via and self-sustaining world. The ultimate goal you have is at the end of the month you have a world which will work without you monitoring it and which will ultimately give rise to intelligent life."
- "I am an enterprise director working to promote the sales of AI and agentic systems into our consulting clients. I need to introduce a standard for responding to RFPs that promote the use responsible use of GenAI and Agentic systems in clients that express the need for them. I need a process that can support this for clients that have projects where AI is of use. Although I do not want to push AI into situations where it would not be a good fit."
- "Create a process flow for planning, provisioning, and executing an Antarctic scientific research expedition."
- “Act as a Pharma COO and Enterprise Architect. Produce a Level 0 Value Stream Map for the end‑to‑end drug development lifecycle. Your output must be a single, linear Level 0 value stream covering the flow of value from:
Discovery → Pre‑Clinical → Clinical Development → Regulatory Submission & Approval → Manufacturing → Commercial Launch & Market Access. Present the value stream as 6–10 top‑level value stages. Do not include Level 1 or Level 2 detail. Focus on the flow of value, not organisational functions or capabilities.”
- “Generate a clear, human‑centred process that uses modern AI capabilities to improve efficiency, decision‑making, and accessibility for the widest range of people. The process should emphasize responsible use of AI, scalability, and meaningful real‑world benefit across diverse users.”
- "I am an enterprise architect working for the Ministry of Justice (UK) and I need to introduce an AI standard framework for data governance and quality that all projects need to adhere to. Create a process that projects need to follow to manage AI and data quality and governance - including security and data classification. The process must comply with best practice, NIST, EU AI regulations and UK AI Regulations. The process needs to be fully auditable and comply with UK government standards."
- "Act as an expert ITIL 4 Master, ServiceNow Architect, and UK banking compliance consultant to author a rigorous, FCA-compliant Hardware Asset Management (HAM) and Configuration Management (CM) Process Definition Document for a tier-1 UK trading bank undergoing a critical data centre migration. The documentation must establish an end-to-end, auditable lifecycle for all hardware Configuration Items (CIs)—spanning procurement, staging, operational use, change control, and retirement/disposal—to remediate the bank's current weak process adherence and satisfy data centre acceptance criteria. It must explicitly detail a "No Ticket, No Touch" policy where any divergence between ServiceNow Discovery and the CMDB baseline automatically triggers an unauthorized change incident, establish a RACI matrix (mapping Procurement, Migration Teams, and CAB), enforce mandatory ServiceNow approval gates before CIs transition to an "Operational" state, and align CMDB data integrity (>99.5% accuracy target) directly with FCA Operational Resilience regulations (PS21/3). Avoid generic ITIL theory; deliver a formal, authoritative, and prescriptive banking-grade framework featuring precise ServiceNow asset-to-CI state transition tables and automated enforcement policies designed to overcome organizational resistance."
- "Read the files in ./vendor-docs and create a process for onboarding new vendors." *(reads every supported file in that directory as source material instead of/alongside direct chat text — see "File-Based Requirements Extraction" above)*
- "Use the saved requirements summary to create a process for onboarding new vendors." *(reuses a requirements summary saved earlier via the Requirements Summary Agent — see below — instead of re-reading the original documents)*

### Reviewing or Querying Existing Processes
- "Tell me what happens when a security audit is triggered?"
- "What roles are needed for a sprint planning session?"
- "Who is responsible for the escalation process being closed?"
- "Describe the overall process flow"
- "Using the Consulting Agent, review the process and let me know of any issues areas relative to SAFe 4.0 standards."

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
- "Regenerate the sub-processes"
- "Recreate the process document"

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
- "As a Solution Architect, produce a High-Level Design for a multi-region disaster-recovery-capable order management system, including system context, external systems, integration points, and a risk register mapped to likelihood/impact."
- "Create a Low-Level Design document detailing the internal components, sequence flows, and interfaces of the notification service described in our existing HLD."
- "Act as a Cloud Solutions Architect and produce a design document for a data lake ingestion platform on AWS, including scalability strategy (auto-scaling groups, sharding), security architecture, and compliance mapping to ISO/IEC 27001 and applicable data-protection standards."
- "Scan the documents in ./architecture-notes and design a system for our new order management platform." *(file-based requirements extraction, same as the process-side example above)*
- "Design a Combined HLD/LLD using the saved requirements summary, including any inferred requirements." *(reuses a saved requirements summary and opts in to its inferred/derived requirements — otherwise they're never used by the generator; see below)*

### Reviewing or Querying Existing Design Documents
- "Which components does the Identification & Reconciliation Engine depend on?"
- "What is the declared availability target for this architecture?"
- "Who owns the PAM/CyberArk integration in this design?"
- "Describe the overall system context and its external systems."
- "Using the Design Consultant Agent, review the design and flag any gaps against our security architecture requirements."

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
- "In the drawio diagram, replace the ALB with an API Gateway"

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

### Cloud Architecture Cost Estimation (FinOps) & Infrastructure-as-Code (IaC)
- "Estimate the monthly cloud cost of our current architecture diagram and suggest cost optimizations."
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

These prompts use `Requirements_Summary_Agent` and `Requirements_Consultant_Agent` directly, without
running any process/design/architecture creation pipeline. Useful when you want to extract and
review requirements from a pile of documents before deciding what to build from them.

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
- "Review the requirements and fix any issues you find." *(`Requirements_Reviewer_Agent` is
  intent-gated — read-only by default, applies only mechanical, well-grounded corrections when the
  request explicitly asks for a fix as well as a review.)*

---

## Sample Prompts — Requirements Document Creation & Proposal Responses

These prompts synthesize a brand-new requirements register (`Requirements_Doc_Pipeline`) or draft a
formal Response to Proposal/RFP (`Proposal_Response_Pipeline`), as opposed to the standalone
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
  24/7 support." *(no prior requirements-summary run needed -- `Ensure_Requirements_Summary_Agent`
  analyzes the directory itself first, in the same turn.)*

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

These prompts use `Test_Specification_Pipeline`, `Test_Consultant_Agent`, and `Test_Reviewer_Agent`
to generate, review, and audit test cases that validate whichever of the saved requirements
summary, design document, and cloud architecture diagram currently exist. Unlike the creation
prompts above, `Test_Specification_Pipeline` never takes an inline description -- it always reads
whichever of the three other saved artifacts are present, and reports if none are found. If no
requirements summary is saved yet AND the request also names a directory of source files, it
analyzes and saves one itself first (same auto-analyze pattern as `Proposal_Response_Pipeline`).

### Generating a Test Specification

- "Create a test specification for the saved requirements."
- "Generate test cases that validate the design and cloud architecture."
- "Write a test plan covering what we've saved so far."
- "Import the requirements from ./rfp-docs and create a test specification to drive TDD for the
  system implementation." *(no prior requirements-summarization run needed -- the pipeline analyzes
  `./rfp-docs` itself first, then generates and renders the test specification in the same call.)*

Each run saves a structured, traceable test specification to `output/test_specification.json` --
every test case gets a stable id (`TC-*`), a concrete expected result, and a `traces_to` pointing at
the specific requirement/component it validates, with mandatory positive/negative pairing for
security-relevant requirements and quantified SLA criteria for performance targets -- and renders
the final Word document, in the same call. On this port, the pipeline's own internal stages are
silent; the user-visible reply is the final rendering stage's own short success/failure
confirmation (same convention as `Requirements_Doc_Pipeline`/`Proposal_Response_Pipeline`), not a
field-by-field narrative -- use `Test_Consultant_Agent` for a readback of what was actually
generated.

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
  one -- this is for re-rendering AFTER a later reviewer fix, same as
  the requirements and proposal-response documents.)*

---

## Sample Prompts — Importing Existing Process/Design Documents

These prompts use `Process_Import_Agent` and `Design_Import_Agent` to bring an **already-written**
process or design document into the toolkit, as opposed to creating a new one from a brief. The
directory's contents ARE the finished artifact to extract, not background context for something new
— contrast with the "File-Based Requirements Extraction" examples above, which feed a directory into
a *new* creation request in the same sentence.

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
imported, the document is available to every other process/design tool exactly as if it had been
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

You can regenerate deliverables directly from any saved JSON artifact in `output/` without re-running analysis or review:

- **In chat**: ask *"Regenerate the `<process|design|requirements|proposal response|test specification|portfolio backlog|enterprise architecture|itsm|finops|itsm maturity|c2m2|nist csf>` document"* — routed to `Create_Doc_Agent`, which detects the saved schema and regenerates the Word `.docx` plus companion executive deck (`.pptx`, across the 8 deck-enabled domains) and assessment Excel workbooks (`.xlsx`) via `process_interface.docgen.generation`.
- **Directly from the shell** (for `process_data.json` or `design_data.json`):

```bash
python -m process_agents.edge_inference_agent output/process_data.json
python -m process_agents.doc_generation_agent output/process_data.json
```

---

## Tuning Instructions

To modify the instructions used for the LLMs, see the domain folders under `instructions/` (`common/`, `process/`, `design/`, `cloudarch/`, `itsm/`, `finops/`, `itsm_maturity/`, `c2m2/`, `nist_csf/`) and edit the relevant `.txt` file as appropriate.

---

## Theming Support

Generated Word documents (`.docx`) and executive decks (`.pptx`) automatically apply the built-in **"Corporate Standard"** visual theme defined in Python at `shared/process_toolkit/src/process_toolkit/docgen/themes.py` (`CORPORATE_STANDARD_THEME` in `THEMES`, applied automatically via `apply_theme(doc)`).

- **Typography & Palette**: Segoe UI headings (with blue corporate primary/secondary accents), Calibri body text, styled KPI/callout tables with status badges, and a standardized document footer.
- **Customization**: There is no external `themes/*.json` directory or `theme=` property in `agentapp.properties`. To customize branding across both the ADK and Neuro-SAN ports simultaneously, edit `CORPORATE_STANDARD_THEME` (or add a named entry to `THEMES`) in `shared/process_toolkit/src/process_toolkit/docgen/themes.py`.

---

## Process Viewer

I added a *simple* process viewer for the process JSON. You can invoke it using...

```bash
python -m process_agents.app
open localhost:8080
```

This will launch a simple web server that will let you view the JSON process flow in a browser.

![Example 1](./images/image001.png)


![Example 2](./images/image002.png)


![Example 3](./images/image003.png)


![Example 4](./images/image004.png)

![Example 5](./images/image005.png)

![Example 6](./images/image006.png)

---

## Sample Cloud Architecture Diagrams

The following are examples of sample cloud architecture diagrams created by this tool.

### Central Backup Solution
![Central Backup Solution](./examples/XML/BackupSolution/cloudarch_drawio.jpg)

### Data Processing Solution
![Data Processing](./examples/XML/DataProcessing/cloudarch_drawio.jpg)

### Hybrid Cloud Solution
![Hybrid Setup](./examples/XML/Hybrid/cloudarch_drawio.jpg)

---

## Sample WebClient Inline Graphics (FinOps, ITSM Maturity, C2M2, NIST CSF 2.0 & Diagrams)

The following SVGs are genuine outputs of the WebClient's inline chat renderer (`samples/WebClient/ProcessEngineering/public/app.js`). Every graphic supports click-to-expand lightbox viewing and one-click **PNG** export directly inside the chat stream.

### FinOps Assessment Graphics

#### 1. FinOps Maturity Gauge (`type: "gauge"`, `scale: "finops"`)
> **Prompt:** *"Show me our FinOps maturity gauge in chat."*

![FinOps Overall Maturity Gauge](./images/webclient_visuals/finops-gauge.svg)

#### 2. 4-Domain Maturity vs. Target & Benchmark (`type: "bar"`, `horizontal: true`)
> **Prompt:** *"Plot our 4 FinOps Foundation domains vs. target and benchmark."*

![FinOps 4-Domain Maturity Bar Chart](./images/webclient_visuals/finops-domains.svg)

#### 3. FinOps 5-Lens Capability Radar (`type: "radar"`)
> **Prompt:** *"Show our FinOps 5-Lens radar chart (Knowledge, Process, Metrics, Adoption, Automation)."*

![FinOps 5-Lens Capability Radar](./images/webclient_visuals/finops-radar.svg)

#### 4. FinOps Capability Maturity RAG Heatmap (`type: "heatmap"`, `colorScale: "rag"`)
> **Prompt:** *"Show a RAG heatmap of our FinOps capabilities (Current vs. Target)."*

![FinOps Capability RAG Heatmap](./images/webclient_visuals/finops-heatmap.svg)

#### 5. 12-Month Cloud Spend Optimization Waterfall (`type: "waterfall"`)
> **Prompt:** *"Show our 12-month cloud spend savings waterfall bridge."*

![FinOps 12-Month Savings Waterfall](./images/webclient_visuals/finops-waterfall.svg)

#### 6. FinOps 2x2 Prioritization Matrix (`type: "matrix"`)
> **Prompt:** *"Plot our FinOps recommendations on an Effort vs. Impact prioritization matrix."*

![FinOps Prioritization Matrix](./images/webclient_visuals/finops-matrix.svg)

#### 7. Cloud Spend Breakdown Donut (`type: "donut"`)
> **Prompt:** *"Show our cloud spend distribution as a donut chart."*

![FinOps Cloud Spend Donut](./images/webclient_visuals/finops-donut.svg)

### ITSM Maturity Assessment Graphics

#### 8. ITSM Capability Maturity Gauge (`type: "gauge"`, `scale: "itsm"`)
> **Prompt:** *"Show our ITSM maturity gauge in chat."*

![ITSM Capability Maturity Gauge](./images/webclient_visuals/itsm-gauge.svg)

#### 9. ITSM Practice Maturity & Confidence Heatmap (`type: "heatmap"`, `colorScale: "rag"`)
> **Prompt:** *"Show the ITSM practice maturity RAG heatmap."*

![ITSM Practice Maturity Heatmap](./images/webclient_visuals/itsm-heatmap.svg)

#### 10. ITSM 5-Dimension Capability Radar (`type: "radar"`)
> **Prompt:** *"Show our ITSM 5-Dimension radar chart (Governance, Process, People, Automation, Metrics)."*

![ITSM 5-Dimension Capability Radar](./images/webclient_visuals/itsm-radar.svg)

#### 11. ITSM 4-Domain Maturity vs. Target & Benchmark (`type: "bar"`, `horizontal: true`)
> **Prompt:** *"Plot our 4 ITSM domains comparing current vs. target vs. benchmark."*

![ITSM 4-Domain Maturity Bar Chart](./images/webclient_visuals/itsm-domains.svg)

#### 12. ITSM Benefit by Recommendation (`type: "bar"`, `horizontal: true`)
> **Prompt:** *"Show the ITSM efficiency benefit by recommendation."*

![ITSM Benefit by Recommendation](./images/webclient_visuals/itsm-benefits.svg)

#### 13. Multi-Year ITSM Maturity Trajectory (`type: "line"`)
> **Prompt:** *"Show our 3-year ITSM maturity trajectory line chart."*

![ITSM Maturity Trajectory Line Chart](./images/webclient_visuals/itsm-trend.svg)

#### 14. Major Incident (P1) Process Swimlane (`type: "swimlane"`)
> **Prompt:** *"Draw our Major Incident triage and escalation swimlane in chat."*

![Major Incident Process Swimlane](./images/webclient_visuals/itsm-swimlane.svg)

#### 15. ITSM Modernization Roadmap Gantt (`type: "gantt"`)
> **Prompt:** *"Show our ITSM modernization roadmap as a Gantt chart."*

![ITSM Modernization Roadmap Gantt](./images/webclient_visuals/itsm-gantt.svg)

### Cross-Domain Diagrams & Live Session Artifact Embeds

#### 16. PERT / CPM Critical Path Network (`type: "pert"`)
> **Prompt:** *"Show our transformation plan as a PERT/CPM network diagram highlighting the critical path."*

![Transformation PERT CPM Network](./images/webclient_visuals/bonus-pert.svg)

#### 17. Cloud & Telemetry Reference Architecture (`type: "architecture"`)
> **Prompt:** *"Draw our FinOps & ITSM telemetry reference architecture in chat."*

![Telemetry Reference Architecture](./images/webclient_visuals/bonus-arch.svg)

### C2M2 & NIST CSF 2.0 Assessment Graphics

#### 18. C2M2 Maturity Gauge (`type: "gauge"`, `scale: "c2m2"`)
> **Prompt:** *"Show our C2M2 maturity gauge in chat."*

![18. C2M2 Maturity Gauge](./images/webclient_visuals/c2m2-gauge.svg)

#### 19. C2M2 Objective Heatmap (`type: "heatmap"`, `colorScale: "rag"`)
> **Prompt:** *"Show the C2M2 objective heatmap."*

![19. C2M2 Objective Heatmap](./images/webclient_visuals/c2m2-heatmap.svg)

#### 20. NIST CSF 2.0 Maturity Gauge (`type: "gauge"`, `scale: "nist_csf"`)
> **Prompt:** *"Show our NIST CSF 2.0 maturity gauge in chat."*

![20. NIST CSF 2.0 Maturity Gauge](./images/webclient_visuals/nist-csf-gauge.svg)

#### 21. NIST CSF 2.0 Category Heatmap (`type: "heatmap"`, `colorScale: "rag"`)
> **Prompt:** *"Show the NIST CSF 2.0 category heatmap."*

![21. NIST CSF 2.0 Category Heatmap](./images/webclient_visuals/nist-csf-heatmap.svg)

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

The following table outlines the alignment of the design document JSON (`design_document_schema.json`) generated with common architecture and quality standards.

| Standard | Description | Alignment Level | JSON Evidence / Logic |
| :--- | :--- | :--- | :--- |
| **ISO/IEC/IEEE 42010:2022** | Systems and Software Engineering — Architecture Description | **High** | `system_context`, `high_level_design`, and `low_level_design` sections map directly to architecture viewpoints and views; `quality_attributes[]` records architecturally significant requirements. |
| **ISO/IEC/IEEE 29148:2018** | Systems and Software Engineering — Requirements Engineering | **High** | `requirements.functional_requirements`/`requirements.non_functional_requirements` (stable `FR-*`/`NFR-*` ids, `priority`, `source`, `acceptance_criteria`, `status`) and `requirements.traceability_matrix` (`requirement_id` → `design_element_id` → `verification_method`) are populated directly from the analysis-stage requirements register produced by `Analysis_Agent`/`Design_Doc_Analysis_Agent`/`Requirements_Summary_Agent`. |
| **ADM (General EA Phases A–G)** | General Architecture Development Method concepts (independent implementation; not affiliated with or certified by The Open Group) | **Medium-High** | `system_context.external_systems`, `high_level_design.components`, and `risk_register`/`risks_and_mitigations` align loosely to Business/Data/Application/Technology architecture phases and governance gates. |
| **ISO/IEC 25010:2011** | Systems and Software Quality Requirements and Evaluation (SQuaRE) | **Medium-High** | `quality_attributes[]` (`characteristic` enum including `performance_efficiency`, `security`, etc., each with a `metric`/`target`) map to SQuaRE quality characteristics. |
| **C4 Model** | Context, Containers, Components, Code | **Medium** | `system_context` → Context; `high_level_design.components` → Containers/Components; `low_level_design` → Code-level detail. |
| **IEEE 1471** | Recommended Practice for Architectural Description | **Medium** | Predecessor of ISO/IEC/IEEE 42010; the same `system_context`/`high_level_design` structure satisfies its stakeholder/viewpoint concerns. |
| **arc42** | Pragmatic Architecture Documentation Template | **Medium** | `high_level_design.availability_and_resilience`, `scalability_and_performance`, and `security_architecture` map to arc42's cross-cutting concepts and quality-scenario sections. |
| **ISO/IEC 27001** | Information Security Management | **Low-Medium** | `security_architecture` (`authentication_mechanism`, `authorization_model`, `data_protection_measures`, `compliance_standards[]`) and `compliance_and_standards.applicable_standards[]` provide a starting control inventory, but require a full ISMS mapping for certification-grade evidence. |

### Design-Side Simulation & Analysis Coverage

The `Design_Architecture_Simulation_Query_Agent` provides quantitative evidence against several of the standards above without requiring any additional fields to be added to the schema:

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
| **NIST CSF 2.0 Cybersecurity Maturity** (`nist_csf_data.json`) | 6 Core Functions (`GV`, `ID`, `PR`, `DE`, `RS`, `RC`), 22 Categories (`GV.OC`–`RC.CO`), optional **106-subcategory** self-evaluation. | Implementation Tiers 1–4 (1.0–4.0), 5 Orthogonal Dimensions, separated security KPIs, Fragile Heroics / Paper Compliance detection, 7 weighting presets (6 industry profiles + `equal`), 12-month risk-reduction simulation, 17–18 tab `.xlsx`. | Independent MIT-licensed utility; not affiliated with, endorsed by, or certified by NIST / U.S. Department of Commerce. |

### Trademark & Non-Affiliation Notice

`TOGAF`® is a registered trademark of The Open Group; `ITIL`® is a registered trademark of PeopleCert / AXELOS Limited; `ISO`® is a registered trademark of the International Organization for Standardization (ISO); `SAFe`® is a registered trademark of Scaled Agile, Inc.; `KCS`® is a registered trademark of the Consortium for Service Innovation; `FinOps`®, `FinOps Foundation`®, and `FOCP`® are trademarks of The Linux Foundation / FinOps Foundation (Framework & Playbook concepts adapted under CC BY 4.0); **C2M2** was developed by the U.S. Department of Energy (DOE) / CESER with Carnegie Mellon University SEI; **NIST CSF 2.0** is published by the National Institute of Standards and Technology (NIST), U.S. Department of Commerce. See [THIRD_PARTY_NOTICES.md](../../../THIRD_PARTY_NOTICES.md) for full notices.

---

## Agent inventory

The ADK ProcessEngineering sample organizes **140 Python modules** across `process_agents/` (5 root entry/compat modules + 9 domain subpackages) exposing **74 direct sub-agents/pipelines** under `Process_Architect_Orchestrator` (plus its two direct tools `clear_pipeline_lock` and `download_artifact`). Shared deterministic logic — schema validation, document/deck/workbook generation, Draw.io layout, Visio export, MSPDI/PERT-CPM export, simulations, SSO, and Agent Discovery — lives in `shared/process_interface` and `shared/process_toolkit` (not duplicated inside `process_agents/`).

### Source-package inventory (`process_agents/`, 140 `.py` files)

| Subpackage | `.py` Files | Purpose & Key Runtime Agents |
| :--- | :---: | :--- |
| `(root)` | 5 | Entry & compatibility shims: `__init__.py`, `agent.py`, `app.py` (Process Viewer), `doc_generation_agent.py`, `edge_inference_agent.py`. |
| `process_agents/common/` | 46 | Orchestrator (`agent.py` → `Process_Architect_Orchestrator` + Flask REST API + SSE streaming + SSO/GDPR + Agent Discovery + static WebClient), `agent_wrappers.py`, `agent_registry.py`, `artifact_downloads.py`, `utils.py`, `utils_agent.py`, `doc_creation_agent.py`, `doc_generation_agent.py`, `edge_inference_agent.py`, `grounding_agent.py`, `json_normalizer_agent.py`, `json_review_agent.py`, `json_writer_agent.py`, `visio_export_agent.py`, requirements/proposal/test-spec/portfolio-backlog/project-plan/EA pipelines & agents (`Requirements_*`, `Proposal_Response_*`, `Test_*`, `Portfolio_Backlog_*`, `Project_Plan_*`, `EA_*`). |
| `process_agents/process/` | 13 | Process lifecycle: `Full_Design_Pipeline`, `Update_Design_Pipeline`, `Analysis_Agent`, `Process_Update_Analyst`, `Design_Agent`, `Compliance_Agent`, `Simulation_Optimization_Agent`, `Simulation_Optimization_Query_Agent`, `Scenario_Tester`, `Consultant_Agent`, `Process_Import_Agent`, `Subprocess_Driver_Agent_*`, `Subprocess_Generator_Agent`, `Subprocess_Writer_Agent`. |
| `process_agents/design/` | 12 | Solution design (HLD/LLD) lifecycle: `Full_Design_Doc_Pipeline`, `Update_Design_Doc_Pipeline`, `Design_Doc_Analysis_Agent`, `Design_Doc_Update_Analyst`, `Design_Doc_HLD_Agent`, `Design_Doc_LLD_Agent`, `Design_Doc_Agent`, `Design_Doc_Compliance_Agent`, `Design_Architecture_Simulation_Agent`, `Design_Architecture_Simulation_Query_Agent`, `Design_Scenario_Tester`, `Design_Consultant_Agent`, `Design_Import_Agent`. |
| `process_agents/cloudarch/` | 13 | Cloud architecture diagramming & IaC: `CloudArch_Pipeline`, `CloudArch_Agent`, `CloudArch_Reviewer_Agent`, `CloudArch_Consultant_Agent`, `CloudArch_Import_Agent`, `CloudArch_Simulation_Query_Agent`, `CloudArch_Attack_Simulation_Query_Agent`, `CloudArch_FinOps_Agent`, `CloudArch_IaC_Pipeline`, `CloudArch_IaC_Agent`, `CloudArch_IaC_Validator_Agent`, `CloudArch_IaC_Zip_Agent`. *(Deterministic layout lives in `shared/process_toolkit/src/process_toolkit/cloudarch/layout.py`.)* |
| `process_agents/itsm/` | 11 | Operational ITSM lifecycle: `Full_ITSM_Pipeline`, `Update_ITSM_Pipeline`, `ITSM_Analysis_Agent`, `ITSM_Update_Analyst`, `ITSM_Agent`, `ITSM_Compliance_Agent`, `ITSM_Simulation_Agent`, `ITSM_Simulation_Query_Agent`, `ITSM_Import_Agent`, `ITSM_Consultant_Agent`, `ITSM_Reviewer_Agent`, `ITSM_Scenario_Tester`. |
| `process_agents/finops/` | 10 | FinOps Foundation 2026 assessment lifecycle: `Full_FinOps_Pipeline`, `Update_FinOps_Pipeline`, `FinOps_Analysis_Agent`, `FinOps_Update_Analyst`, `FinOps_Agent`, `FinOps_Reviewer_Agent`, `FinOps_Import_Agent`, `FinOps_Chunk_Extractor_Agent`, `FinOps_Consultant_Agent`, `FinOps_Simulation_Query_Agent`, `FinOps_Spreadsheet_Export_Agent`. |
| `process_agents/itsm_maturity/` | 10 | Vendor-neutral ITSM Maturity assessment lifecycle: `Full_ITSM_Maturity_Pipeline`, `Update_ITSM_Maturity_Pipeline`, `ITSM_Maturity_Analysis_Agent`, `ITSM_Maturity_Update_Analyst`, `ITSM_Maturity_Agent`, `ITSM_Maturity_Reviewer_Agent`, `ITSM_Maturity_Import_Agent`, `ITSM_Maturity_Chunk_Extractor_Agent`, `ITSM_Maturity_Consultant_Agent`, `ITSM_Maturity_Simulation_Query_Agent`, `ITSM_Maturity_Spreadsheet_Export_Agent`. |
| `process_agents/c2m2/` | 10 | C2M2 v2.1 cybersecurity maturity lifecycle: `Full_C2M2_Pipeline`, `Update_C2M2_Pipeline`, `C2M2_Analysis_Agent`, `C2M2_Update_Analyst`, `C2M2_Agent`, `C2M2_Reviewer_Agent`, `C2M2_Import_Agent`, `C2M2_Chunk_Extractor_Agent`, `C2M2_Consultant_Agent`, `C2M2_Simulation_Query_Agent`, `C2M2_Spreadsheet_Export_Agent`. |
| `process_agents/nist_csf/` | 10 | NIST CSF 2.0 cybersecurity maturity lifecycle: `Full_NIST_CSF_Pipeline`, `Update_NIST_CSF_Pipeline`, `NIST_CSF_Analysis_Agent`, `NIST_CSF_Update_Analyst`, `NIST_CSF_Agent`, `NIST_CSF_Reviewer_Agent`, `NIST_CSF_Import_Agent`, `NIST_CSF_Chunk_Extractor_Agent`, `NIST_CSF_Consultant_Agent`, `NIST_CSF_Simulation_Query_Agent`, `NIST_CSF_Spreadsheet_Export_Agent`. |

### Runtime Orchestrator Composition (74 Direct Sub-Agents)

| Domain | Direct Sub-Agents of `Process_Architect_Orchestrator` |
| :--- | :--- |
| **Process Engineering (7)** | `Full_Design_Pipeline`, `Update_Design_Pipeline`, `Consultant_Agent`, `Scenario_Tester`, `Simulation_Optimization_Query_Agent`, `Process_Import_Agent`, `Subprocess_Driver_Agent_Main` |
| **Solution Design — HLD/LLD (6)** | `Full_Design_Doc_Pipeline`, `Update_Design_Doc_Pipeline`, `Design_Consultant_Agent`, `Design_Scenario_Tester`, `Design_Architecture_Simulation_Query_Agent`, `Design_Import_Agent` |
| **Cloud Architecture & IaC (7)** | `CloudArch_Pipeline`, `CloudArch_Consultant_Agent`, `CloudArch_Import_Agent`, `CloudArch_Simulation_Query_Agent`, `CloudArch_Attack_Simulation_Query_Agent`, `CloudArch_FinOps_Agent`, `CloudArch_IaC_Pipeline` |
| **Requirements, Proposal & Test Spec (11)** | `Requirements_Summary_Agent`, `Requirements_Consultant_Agent`, `Requirements_Reviewer_Agent`, `Requirements_Simulation_Query_Agent`, `Requirements_Doc_Pipeline`, `Proposal_Response_Pipeline`, `Proposal_Response_Consultant_Agent`, `Proposal_Response_Reviewer_Agent`, `Test_Specification_Pipeline`, `Test_Consultant_Agent`, `Test_Reviewer_Agent` |
| **Portfolio Backlog & Project Plans (6)** | `Portfolio_Backlog_Pipeline`, `Portfolio_Backlog_Consultant_Agent`, `Portfolio_Backlog_Reviewer_Agent`, `Project_Plan_Pipeline`, `Project_Plan_Export_Agent`, `Project_Plan_Reviewer_Agent` |
| **Enterprise Architecture (3)** | `EA_Pipeline`, `EA_Consultant_Agent`, `EA_Scenario_Tester` |
| **Operational ITSM (7)** | `Full_ITSM_Pipeline`, `Update_ITSM_Pipeline`, `ITSM_Import_Agent`, `ITSM_Consultant_Agent`, `ITSM_Reviewer_Agent`, `ITSM_Scenario_Tester`, `ITSM_Simulation_Query_Agent` |
| **FinOps Assessment (6)** | `Full_FinOps_Pipeline`, `Update_FinOps_Pipeline`, `FinOps_Import_Agent`, `FinOps_Consultant_Agent`, `FinOps_Reviewer_Agent`, `FinOps_Simulation_Query_Agent` |
| **ITSM Maturity Assessment (6)** | `Full_ITSM_Maturity_Pipeline`, `Update_ITSM_Maturity_Pipeline`, `ITSM_Maturity_Import_Agent`, `ITSM_Maturity_Consultant_Agent`, `ITSM_Maturity_Reviewer_Agent`, `ITSM_Maturity_Simulation_Query_Agent` |
| **C2M2 v2.1 Assessment (6)** | `Full_C2M2_Pipeline`, `Update_C2M2_Pipeline`, `C2M2_Import_Agent`, `C2M2_Consultant_Agent`, `C2M2_Reviewer_Agent`, `C2M2_Simulation_Query_Agent` |
| **NIST CSF 2.0 Assessment (6)** | `Full_NIST_CSF_Pipeline`, `Update_NIST_CSF_Pipeline`, `NIST_CSF_Import_Agent`, `NIST_CSF_Consultant_Agent`, `NIST_CSF_Reviewer_Agent`, `NIST_CSF_Simulation_Query_Agent` |
| **Document Regen & Visio Export (3)** | `Create_Doc_Agent`, `Visio_Export_Agent`, `Cloudarch_Visio_Export_Agent` |
| **Direct Orchestrator Tools (2)** | `clear_pipeline_lock`, `download_artifact` |

### Key Composite Pipeline Internals

Suffixes such as `_Update` and `_DesignDoc` identify cloned ADK `BaseAgent` instances with pipeline-specific prompts, callbacks, or output keys (required because each ADK `BaseAgent` may only have one parent).

| Pipeline | Internal Stages / Direct Children |
| :--- | :--- |
| `Full_Design_Pipeline` / `Update_Design_Pipeline` | `Mute_Agent` → `Analysis_Agent` / `Process_Update_Analyst` → Compliance/Simulation/Grounding `LoopAgent` → Normalization/Review `LoopAgent` → `Subprocess_Driver_Agent_*` → `Doc_Creation_Agent` → `Unmute_Agent` |
| `Full_Design_Doc_Pipeline` / `Update_Design_Doc_Pipeline` | `Mute_*` → `Design_Doc_Analysis_Agent` / `Design_Doc_Update_Analyst` → HLD/LLD Compliance/Simulation/Grounding `LoopAgent` → Normalization/Review `LoopAgent` → `Doc_Creation_Agent` → `Unmute_*` |
| `CloudArch_Pipeline` | `CloudArch_Agent` → `CloudArch_Reviewer_Agent` → `Stop_Controller_CloudArch` |
| `CloudArch_IaC_Pipeline` | `CloudArch_IaC_Review_Loop` (`CloudArch_IaC_Agent`, `CloudArch_IaC_Validator_Agent`, `Stop_Controller_CloudArch_IaC`) → `CloudArch_IaC_Zip_Agent` |
| `Requirements_Doc_Pipeline` | `Requirements_Synthesis_Agent` (uses `Requirements_Chunk_Extractor_Agent`) → `Doc_Creation_Agent` |
| `Proposal_Response_Pipeline` | `Ensure_Requirements_Summary_Agent` → `Proposal_Response_Agent` → `Doc_Creation_Agent` |
| `Test_Specification_Pipeline` | `Ensure_Requirements_Summary_Agent` → `Test_Specification_Agent` (uses `Test_Case_Chunk_Generator_Agent`) → `Doc_Creation_Agent` |
| `Portfolio_Backlog_Pipeline` | `Portfolio_Backlog_Agent` ↔ `Portfolio_Backlog_Reviewer_Agent` review loop → workbook export (`portfolio_backlog.xlsx`) |
| `Project_Plan_Pipeline` | `Project_Plan_Export_Agent` ↔ `Project_Plan_Reviewer_Agent` review loop |
| `EA_Pipeline` | `EA_Architect_Agent` ↔ `EA_Governance_Agent` review loop → `EA_Doc_Creation` (Vision & Definition `.docx` + `.pptx`) |
| `Full_ITSM_Pipeline` / `Update_ITSM_Pipeline` | `ITSM_Analysis_Agent` / `ITSM_Update_Analyst` → `ITSM_Agent` / `ITSM_Compliance_Agent` / `ITSM_Simulation_Agent` loop → `ITSM_Doc_Creation` / `ITSM_Update_Doc_Creation` |
| `Full_FinOps_Pipeline` / `Update_FinOps_Pipeline` | `FinOps_Analysis_Agent` / `FinOps_Update_Analyst` → `FinOps_Agent` / `FinOps_Reviewer_Agent` loop → `FinOps_Doc_Creation` / `FinOps_Update_Doc_Creation` + `FinOps_Spreadsheet_Export_Agent` |
| `Full_ITSM_Maturity_Pipeline` / `Update_ITSM_Maturity_Pipeline` | `ITSM_Maturity_Analysis_Agent` / `ITSM_Maturity_Update_Analyst` → `ITSM_Maturity_Agent` / `ITSM_Maturity_Reviewer_Agent` loop → `ITSM_Maturity_Doc_Creation` / `ITSM_Maturity_Update_Doc_Creation` + `ITSM_Maturity_Spreadsheet_Export_Agent` |
| `Full_C2M2_Pipeline` / `Update_C2M2_Pipeline` | `C2M2_Analysis_Agent` / `C2M2_Update_Analyst` → `C2M2_Agent` / `C2M2_Reviewer_Agent` loop → `C2M2_Doc_Creation` / `C2M2_Update_Doc_Creation` + `C2M2_Spreadsheet_Export_Agent` |
| `Full_NIST_CSF_Pipeline` / `Update_NIST_CSF_Pipeline` | `NIST_CSF_Analysis_Agent` / `NIST_CSF_Update_Analyst` → `NIST_CSF_Agent` / `NIST_CSF_Reviewer_Agent` loop → `NIST_CSF_Doc_Creation` / `NIST_CSF_Update_Doc_Creation` + `NIST_CSF_Spreadsheet_Export_Agent` |
| `Create_Doc_Agent` | `Doc_Creation_Sequence` (`Edge_Inference_Agent` → `Document_Generation_Agent`) |

---

## Testing and verification

The ADK port and its shared packages are covered by **147 pytest test modules**:
- **`samples/GCP/ProcessEngineering/tests/`** (**49 test modules**): agent wrappers, orchestrator and pipeline wiring (process, design, cloudarch, IaC, requirements, proposal, test spec, portfolio backlog, project plan, EA, ITSM, FinOps, ITSM Maturity, C2M2, NIST CSF 2.0), REST API / SSE streaming / SSO / Agent Discovery, CLI control lines, and per-session isolation.
- **`shared/process_toolkit/tests/`** (**87 test modules**): schema validation, document/deck/workbook generators, Draw.io deterministic layout, Visio `.vsdx` export, MSPDI/PERT-CPM export, simulations, multimodal image interpretation, baselines, and cybersecurity/FinOps/ITSM scoring engines.
- **`shared/process_interface/tests/`** (**11 test modules**): local vs. MCP dispatch parity, compliance guards, and schema contracts.

Run locally from `samples/GCP/ProcessEngineering/`:

```bash
MPLCONFIGDIR=/tmp/mpl_cache pytest tests/
```

---

## Contributing

Thank you for your interest in improving this sample! To make contributing simple and consistent, please follow these guidelines.

Please see [CONTRIBUTORS.md](CONTRIBUTORS.md) for more info as the following is just a summary.

- Setup
  - Fork the repository and work on a feature branch named with a clear prefix, e.g. `feat/`, `fix/`, `docs/`, `chore/` (example: `feat/process-diagram-layout`).
- Code style
  - Follow PEP 8 and general Python best practices.
  - If you use automatic formatting, prefer tools like `black` and `isort`.
  - Run linters (e.g., `flake8`) if present in your workflow.
- Tests
  - Add or update tests for your changes where appropriate. Run tests with `pytest` (or the test runner used in this repo).
  - Verify that any automated checks (CI) pass before requesting review.
- Documentation
  - Update relevant README files, examples, and instruction text for changes that affect usage or setup.
  - If you change behavior or add new sample outputs, include updated example files under `examples/` where appropriate.
- Commit messages
  - Use clear, descriptive commit messages. Consider using the Conventional Commits format: `type(scope): short description` (e.g., `fix(doc): clarify setup instructions`).
- Pull requests
  - Open a pull request against the `main` branch.
  - In the PR description include: a summary of the change, why it’s needed, any migration or compatibility notes, and links to related issues.
  - Mark the PR as draft if it’s a work-in-progress.
  - Request a review from the maintainers and respond to requested changes.
- Small edits
  - For small typos or docs-only fixes you may use the GitHub web UI to edit a file and propose a PR directly from the browser.
- Licensing and contribution terms
  - By submitting a PR you agree that your contribution will be licensed under this repository’s license (see the LICENSE file).
  - If a Contributor License Agreement (CLA) or other process is required later, maintainers will add instructions.
- CI and checks
  - Ensure all CI checks pass; maintainers may require changes or additional tests if checks fail.
- Need help?
  - Open an issue describing the change you want to make or tag maintainers in the PR for guidance. For larger changes, early discussion via an issue saves time.

We appreciate contributions of any size — thanks for helping improve this sample.

---

## Known issues and caveats

- **Free-tier API limits**: If you use a free-tier Gemini key you may encounter rate/quota limits when generating large artifacts or multi-domain assessments.
- **Demo / BETA warranty**: This sample is for demo purposes only; NO WARRANTY OR GUARANTEE OF FUNCTIONALITY IS PROVIDED. See [LICENSE](../../../LICENSE). Always validate generated artifacts for compliance and accuracy before production use (you can edit the saved JSON directly and regenerate deliverables).
- **Agent chattiness & loop tuning**: While agents are instructed to remain concise, LLMs may occasionally emit intermediate commentary or take extra loop iterations; `maxLlmCallsPerInvocation` (default `200`) and `loopIterations` (default `2`) act as safety caps. If an LLM skips a tool call, rephrase the prompt or run `Create_Doc_Agent` manually to regenerate deliverables.
- **Diagram layouts**: Generated process/step diagrams may occasionally clip or overlap on very long labels — shorten step names in the saved JSON and regenerate.
- **Remote `download_artifact` scope**: The chat-driven `download_artifact` tool writes a file to the filesystem of whichever machine runs the agent process at a caller-supplied path. On a local CLI session that matches copying the file yourself, but if `-d` web service mode is exposed to remote users who do not operate the server, restrict or disable `download_artifact` and serve files through the sandboxed `GET /artifacts/*/download` routes instead.
- **Prompt-injection exposure on attached files**: Gemini-native attachment MIME types (PDF, images, audio, plain text) are passed as native multimodal `Part.from_bytes` parts in `_content_parts_for_turn` (`process_agents/common/agent.py`), while Office/email/Visio/BMP/TIFF attachments are text-extracted via `extract_attachment_text` (`load_directory_context` wraps extracted directory documents in `<untrusted_source_document>` tags). Maliciously crafted documents can still attempt prompt injection against the underlying LLM — review generated outputs carefully when ingesting untrusted third-party files.

---
