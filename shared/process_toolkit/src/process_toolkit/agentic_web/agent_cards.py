"""ProcessEngineering's own Agent Card descriptors.

This is this project's own machine-readable capability-discovery metadata, designed for
MCP-style clients (Claude, Cursor, VS Code, OpenAI Agent SDK) to inspect what each
specialist agent/pipeline does -- purpose, inputs, outputs, produced/consumed artifacts,
operational permissions, provenance, and semantic versioning. It is NOT an implementation
of the external "Open Agentic Web" standard (https://github.com/cognizant-ai-labs/agentic-web),
which has a different model entirely (a resolved Neuro-San HOCON network published as
portable JSON, executed by a browser runtime with visitor-supplied LLM credentials). It
also predates, and is not an implementation of, the A2A protocol's own "Agent Card" concept.
"""

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


@dataclass
class AgentProvenance:
    owner: str = "Agentic-AI-ADK"
    provider: str = "ProcessEngineering Platform"
    license: str = "Apache-2.0"
    trust_level: str = "verified"
    permissions: List[str] = field(default_factory=lambda: ["read_workspace", "write_artifacts"])


@dataclass
class AgentCard:
    name: str
    description: str
    version: str = "1.0.0"
    category: str = "general"
    agent_type: str = "generator"  # generator, consultant, reviewer, simulator, orchestrator
    inputs: List[str] = field(default_factory=list)
    outputs: List[str] = field(default_factory=list)
    artifacts: List[str] = field(default_factory=list)
    dependencies: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    provenance: AgentProvenance = field(default_factory=AgentProvenance)

    def to_dict(self) -> Dict[str, Any]:
        result = asdict(self)
        return result

    def to_summary_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "category": self.category,
            "agent_type": self.agent_type,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "artifacts": self.artifacts,
        }


AGENT_CARDS: Dict[str, AgentCard] = {
    # -------------------------------------------------------------
    # Orchestrator
    # -------------------------------------------------------------
    "process_architect": AgentCard(
        name="process_architect",
        description="Top-level master orchestrator that routes user requests across all ProcessEngineering specialist pipelines.",
        category="orchestration",
        agent_type="orchestrator",
        inputs=["user_prompt", "attachment_directory", "file_context"],
        outputs=["routed_response", "lifecycle_report"],
        artifacts=["process_definition", "high_level_design", "cloud_architecture", "requirements_summary", "proposal_response", "test_specification", "portfolio_backlog", "ea_artifacts", "itsm_artifacts", "itsm_maturity_artifacts", "finops_artifacts", "c2m2_artifacts", "nist_csf_artifacts", "project_plan", "pert_cpm"],
        dependencies=[],
        tags=["orchestrator", "router", "intent_classification", "multi_domain"],
    ),

    # -------------------------------------------------------------
    # Requirements Domain
    # -------------------------------------------------------------
    "requirements_summary": AgentCard(
        name="requirements_summary",
        description="Extracts and synthesizes functional and non-functional requirements from document directories, text briefs, or JPG/PNG architecture diagrams and UI mockups via multimodal interpretation.",
        category="requirements",
        agent_type="generator",
        inputs=["document_directory", "plain_text_brief", "extracted_chunks", "image_file"],
        outputs=["requirements_summary"],
        artifacts=["requirements_summary"],
        dependencies=[],
        tags=["srs", "iso_29148", "functional_requirements", "non_functional_requirements", "multimodal", "image_import"],
    ),
    "requirements_consultant": AgentCard(
        name="requirements_consultant",
        description="Explains, searches, and answers questions about the saved requirements register without mutating state.",
        category="requirements",
        agent_type="consultant",
        inputs=["requirements_summary", "query"],
        outputs=["explanation_report"],
        artifacts=["requirements_summary"],
        dependencies=["requirements_summary"],
        tags=["query", "qa", "read_only"],
    ),
    "requirements_reviewer": AgentCard(
        name="requirements_reviewer",
        description="Audits saved requirements for quality against ISO 29148 / IEEE 830 criteria (vagueness, testability, atomicity).",
        category="requirements",
        agent_type="reviewer",
        inputs=["requirements_summary"],
        outputs=["review_feedback"],
        artifacts=["requirements_summary"],
        dependencies=["requirements_summary"],
        tags=["audit", "quality_review", "iso_29148"],
    ),
    "requirements_simulation_query": AgentCard(
        name="requirements_simulation_query",
        description="Simulates requirements completeness, gap analysis, and conflicting constraint detection.",
        category="requirements",
        agent_type="simulator",
        inputs=["requirements_summary", "scenario_query"],
        outputs=["simulation_report"],
        artifacts=["requirements_summary", "simulation_report"],
        dependencies=["requirements_summary"],
        tags=["gap_analysis", "conflict_detection", "completeness"],
    ),
    "requirements_doc_pipeline": AgentCard(
        name="requirements_doc_pipeline",
        description="End-to-end pipeline to extract, synthesize, format, and generate a Word document for the Requirements Specification.",
        category="requirements",
        agent_type="generator",
        inputs=["source_directory", "plain_text_brief"],
        outputs=["requirements_summary", "requirements_document_docx"],
        artifacts=["requirements_summary"],
        dependencies=["requirements_summary"],
        tags=["pipeline", "docx_generation", "iso_table_formatting"],
    ),

    # -------------------------------------------------------------
    # Business Process Domain
    # -------------------------------------------------------------
    "process": AgentCard(
        name="process",
        description="Generates end-to-end business process models, roles, steps, approval gates, and BPMN-style swimlane diagrams.",
        category="process",
        agent_type="generator",
        inputs=["process_description", "requirements_summary"],
        outputs=["process_definition", "process_flow_diagram"],
        artifacts=["process_definition"],
        dependencies=[],
        tags=["bpmn", "swimlane", "workflow", "sop", "governance"],
    ),
    "process_import": AgentCard(
        name="process_import",
        description="Imports an already-existing business process document, SOP, or JPG/PNG diagram/flowchart directly into the structured process schema via text parsing or multimodal vision interpretation.",
        category="process",
        agent_type="generator",
        inputs=["document_directory", "image_file", "process_diagram"],
        outputs=["process_definition", "process_flow_diagram"],
        artifacts=["process_definition"],
        dependencies=[],
        tags=["import", "ingestion", "sop", "multimodal", "image_import", "diagram_import"],
    ),
    "process_update": AgentCard(
        name="process_update",
        description="Applies natural-language modifications to an existing business process while preserving step IDs and structure.",
        category="process",
        agent_type="generator",
        inputs=["process_definition", "modification_request"],
        outputs=["process_definition", "process_flow_diagram"],
        artifacts=["process_definition"],
        dependencies=["process"],
        tags=["update", "delta_patch", "refinement"],
    ),
    "process_consultant": AgentCard(
        name="process_consultant",
        description="Explains process steps, responsibilities, approval gates, and compliance rules from saved process definitions.",
        category="process",
        agent_type="consultant",
        inputs=["process_definition", "query"],
        outputs=["explanation_report"],
        artifacts=["process_definition"],
        dependencies=["process"],
        tags=["query", "read_only", "explanation"],
    ),
    "process_simulation_query": AgentCard(
        name="process_simulation_query",
        description="Simulates business process cycle time, throughput, bottleneck risks, and resource utilization.",
        category="process",
        agent_type="simulator",
        inputs=["process_definition", "query"],
        outputs=["simulation_report"],
        artifacts=["process_definition", "simulation_report"],
        dependencies=["process"],
        tags=["simulation", "bottleneck_analysis", "sla_modeling"],
    ),
    "process_scenario_tester": AgentCard(
        name="process_scenario_tester",
        description="Performs what-if contingency and failure analysis on business process execution paths.",
        category="process",
        agent_type="simulator",
        inputs=["process_definition", "what_if_scenario"],
        outputs=["impact_assessment"],
        artifacts=["process_definition"],
        dependencies=["process"],
        tags=["what_if", "resilience", "contingency"],
    ),

    # -------------------------------------------------------------
    # Technical Architecture & Design Document Domain
    # -------------------------------------------------------------
    "design": AgentCard(
        name="design",
        description="Creates comprehensive High-Level Design (HLD) and Low-Level Design (LLD) documents with component and integration specs.",
        category="design",
        agent_type="generator",
        inputs=["system_brief", "requirements_summary"],
        outputs=["high_level_design", "low_level_design", "design_document_docx", "design_flow_diagram"],
        artifacts=["high_level_design", "low_level_design"],
        dependencies=[],
        tags=["hld", "lld", "software_architecture", "api_design", "database_design"],
    ),
    "design_import": AgentCard(
        name="design_import",
        description="Imports an already-existing technical design or architecture document (HLD/LLD/Combined) directly into the structured design schema.",
        category="design",
        agent_type="generator",
        inputs=["document_directory"],
        outputs=["high_level_design", "low_level_design"],
        artifacts=["high_level_design", "low_level_design"],
        dependencies=[],
        tags=["import", "ingestion", "architecture", "hld", "lld"],
    ),
    "design_update": AgentCard(
        name="design_update",
        description="Modifies existing architecture designs, updating component topologies, interfaces, and security controls.",
        category="design",
        agent_type="generator",
        inputs=["high_level_design", "low_level_design", "modification_request"],
        outputs=["high_level_design", "low_level_design", "design_document_docx"],
        artifacts=["high_level_design", "low_level_design"],
        dependencies=["design"],
        tags=["architecture_evolution", "refinement", "delta_update"],
    ),
    "design_consultant": AgentCard(
        name="design_consultant",
        description="Explains component architecture, integration contracts, technology choices, and architectural trade-offs.",
        category="design",
        agent_type="consultant",
        inputs=["high_level_design", "low_level_design", "query"],
        outputs=["explanation_report"],
        artifacts=["high_level_design", "low_level_design"],
        dependencies=["design"],
        tags=["architecture_review", "qa", "read_only"],
    ),
    "design_simulation_query": AgentCard(
        name="design_simulation_query",
        description="Simulates architecture resilience, SPOFs, latency budgets, scalability limits, and security boundaries.",
        category="design",
        agent_type="simulator",
        inputs=["high_level_design", "low_level_design", "query"],
        outputs=["simulation_report"],
        artifacts=["high_level_design", "low_level_design", "simulation_report"],
        dependencies=["design"],
        tags=["spof_detection", "latency_budget", "security_boundary", "simulation"],
    ),
    "design_scenario_tester": AgentCard(
        name="design_scenario_tester",
        description="Traces hypothetical component failure and regional outage scenarios against technical design graphs.",
        category="design",
        agent_type="simulator",
        inputs=["high_level_design", "low_level_design", "what_if_scenario"],
        outputs=["impact_assessment"],
        artifacts=["high_level_design", "low_level_design"],
        dependencies=["design"],
        tags=["fault_injection", "disaster_recovery", "what_if"],
    ),

    # -------------------------------------------------------------
    # Cloud Architecture & DrawIO Domain
    # -------------------------------------------------------------
    "cloudarch": AgentCard(
        name="cloudarch",
        description="Generates professional cloud architecture diagrams in structured DrawIO / mxGraph XML.",
        category="cloudarch",
        agent_type="generator",
        inputs=["architecture_brief", "high_level_design", "requirements_summary"],
        outputs=["cloud_architecture", "drawio_xml"],
        artifacts=["cloud_architecture", "drawio_xml"],
        dependencies=[],
        tags=["aws", "azure", "gcp", "drawio", "mxgraph", "cloud_diagram"],
    ),
    "cloudarch_consultant": AgentCard(
        name="cloudarch_consultant",
        description="Explains cloud resources, connectivity, network boundaries, and design patterns in generated cloud architectures.",
        category="cloudarch",
        agent_type="consultant",
        inputs=["drawio_xml", "query"],
        outputs=["explanation_report"],
        artifacts=["cloud_architecture", "drawio_xml"],
        dependencies=["cloudarch"],
        tags=["read_only", "diagram_qa"],
    ),
    "cloudarch_simulation_query": AgentCard(
        name="cloudarch_simulation_query",
        description="Simulates availability zones, multi-region failover, load balancing, and connectivity paths in cloud diagrams.",
        category="cloudarch",
        agent_type="simulator",
        inputs=["drawio_xml", "query"],
        outputs=["simulation_report"],
        artifacts=["cloud_architecture", "drawio_xml", "simulation_report"],
        dependencies=["cloudarch"],
        tags=["reliability", "ha", "network_path_analysis"],
    ),
    "cloudarch_attack_simulation_query": AgentCard(
        name="cloudarch_attack_simulation_query",
        description="Simulates adversarial threat modeling, STRIDE vectors, perimeter traversal, and attack graphs on cloud architectures.",
        category="cloudarch",
        agent_type="simulator",
        inputs=["drawio_xml", "threat_query"],
        outputs=["security_audit_report"],
        artifacts=["cloud_architecture", "drawio_xml", "simulation_report"],
        dependencies=["cloudarch"],
        tags=["stride", "threat_modeling", "security", "attack_tree"],
    ),
    "cloudarch_finops": AgentCard(
        name="cloudarch_finops",
        description="Estimates monthly cloud infrastructure costs, pricing breakdowns, and FinOps optimization recommendations.",
        category="cloudarch",
        agent_type="simulator",
        inputs=["drawio_xml", "high_level_design"],
        outputs=["finops_report"],
        artifacts=["cloud_architecture", "drawio_xml", "finops_report"],
        dependencies=["cloudarch"],
        tags=["cost_estimation", "finops", "aws_pricing", "tco"],
    ),
    "cloudarch_iac": AgentCard(
        name="cloudarch_iac",
        description="Generates production-grade Infrastructure-as-Code packages (Terraform, CloudFormation, Pulumi) from cloud diagrams.",
        category="cloudarch",
        agent_type="generator",
        inputs=["drawio_xml", "high_level_design"],
        outputs=["iac_package"],
        artifacts=["cloud_architecture", "drawio_xml", "iac_package"],
        dependencies=["cloudarch"],
        tags=["terraform", "cloudformation", "pulumi", "iac_zip"],
    ),

    # -------------------------------------------------------------
    # Test Specification Domain
    # -------------------------------------------------------------
    "test_specification": AgentCard(
        name="test_specification",
        description="Generates end-to-end test specifications, test cases, and verification matrices mapped to requirements and designs.",
        category="testing",
        agent_type="generator",
        inputs=["requirements_summary", "high_level_design", "drawio_xml"],
        outputs=["test_specification", "test_specification_docx"],
        artifacts=["test_specification"],
        dependencies=[],
        tags=["qa", "test_cases", "traceability", "verification"],
    ),
    "test_consultant": AgentCard(
        name="test_consultant",
        description="Explains test coverage, test case steps, preconditions, and requirements verification status.",
        category="testing",
        agent_type="consultant",
        inputs=["test_specification", "query"],
        outputs=["explanation_report"],
        artifacts=["test_specification"],
        dependencies=["test_specification"],
        tags=["test_qa", "read_only"],
    ),
    "test_reviewer": AgentCard(
        name="test_reviewer",
        description="Audits test specifications for completeness, edge case coverage, and assertions quality.",
        category="testing",
        agent_type="reviewer",
        inputs=["test_specification"],
        outputs=["review_feedback"],
        artifacts=["test_specification"],
        dependencies=["test_specification"],
        tags=["test_audit", "quality_review"],
    ),

    # -------------------------------------------------------------
    # Portfolio Backlog Domain
    # -------------------------------------------------------------
    "portfolio_backlog": AgentCard(
        name="portfolio_backlog",
        description="Decomposes architecture, requirements, FinOps assessments, ITSM maturity assessments, C2M2 assessments, or NIST CSF 2.0 assessments into Enterprise Agile Epics, Features, and Stories with WSJF scoring and Excel workbook generation.",
        category="portfolio",
        agent_type="generator",
        inputs=["requirements_summary", "high_level_design", "finops_artifacts", "itsm_maturity_artifacts", "c2m2_artifacts", "nist_csf_artifacts"],
        outputs=["portfolio_backlog", "portfolio_backlog_xlsx"],
        artifacts=["portfolio_backlog"],
        dependencies=[],
        tags=["agile", "safe", "wsjf", "epics_features_stories", "excel_generation"],
    ),
    "portfolio_backlog_consultant": AgentCard(
        name="portfolio_backlog_consultant",
        description="Answers questions about an existing Enterprise Agile Portfolio Backlog, or general agile/SAFe backlog-planning questions that need no saved backlog at all.",
        category="portfolio",
        agent_type="consultant",
        inputs=["portfolio_backlog", "query"],
        outputs=["explanation_report"],
        artifacts=["portfolio_backlog"],
        dependencies=["portfolio_backlog"],
        tags=["agile_qa", "wsjf", "read_only", "general_knowledge"],
    ),
    "portfolio_backlog_reviewer": AgentCard(
        name="portfolio_backlog_reviewer",
        description="Audits the saved Enterprise Agile Portfolio Backlog for WBS breakdown realism, non-duplication, acceptance criteria rigor, resourcing realism, and goal satisfaction.",
        category="portfolio",
        agent_type="reviewer",
        inputs=["portfolio_backlog", "requirements_summary", "finops_artifacts", "itsm_maturity_artifacts", "c2m2_artifacts", "nist_csf_artifacts"],
        outputs=["review_feedback"],
        artifacts=["portfolio_backlog"],
        dependencies=["portfolio_backlog"],
        tags=["agile_audit", "wbs_review", "quality_review", "safe"],
    ),
    "project_plan_export": AgentCard(
        name="project_plan_export",
        description="Exports an illustrative Microsoft Project (MSPDI XML) project plan and companion PERT/CPM network diagram from a saved portfolio backlog or proposal response.",
        category="planning",
        agent_type="generator",
        inputs=["portfolio_backlog", "proposal_response"],
        outputs=["project_plan_xml", "pert_cpm_diagram"],
        artifacts=["project_plan", "pert_cpm"],
        dependencies=["portfolio_backlog"],
        tags=["mspdi", "project_plan", "pert_cpm", "schedule_export", "gantt"],
    ),
    "project_plan_reviewer": AgentCard(
        name="project_plan_reviewer",
        description="Audits the exported Microsoft Project (MSPDI XML) project plan and companion PERT/CPM chart for timescale compliance, concurrency, calendar/holidays, resourcing, and goal alignment.",
        category="planning",
        agent_type="reviewer",
        inputs=["project_plan", "portfolio_backlog"],
        outputs=["review_feedback"],
        artifacts=["project_plan"],
        dependencies=["project_plan_export"],
        tags=["schedule_audit", "timescale_compliance", "concurrency_review", "quality_review"],
    ),

    # -------------------------------------------------------------
    # Proposal Response (RFP / RtP) Domain
    # -------------------------------------------------------------
    "proposal_response_pipeline": AgentCard(
        name="proposal_response_pipeline",
        description="Drafts formal commercial and technical responses to RFPs / client solicitations with compliance matrices and pricing estimates.",
        category="proposal",
        agent_type="generator",
        inputs=["requirements_summary", "system_brief"],
        outputs=["proposal_response", "proposal_response_docx"],
        artifacts=["proposal_response"],
        dependencies=["requirements_summary"],
        tags=["rfp", "rtp", "bid_response", "compliance_matrix"],
    ),
    "proposal_response_consultant": AgentCard(
        name="proposal_response_consultant",
        description="Explains drafted proposal responses, compliance claims, solution approaches, and commercial terms.",
        category="proposal",
        agent_type="consultant",
        inputs=["proposal_response", "query"],
        outputs=["explanation_report"],
        artifacts=["proposal_response"],
        dependencies=["proposal_response_pipeline"],
        tags=["proposal_qa", "read_only"],
    ),
    "proposal_response_reviewer": AgentCard(
        name="proposal_response_reviewer",
        description="Audits proposal responses for honesty of compliance claims, substance, and defensibility.",
        category="proposal",
        agent_type="reviewer",
        inputs=["proposal_response"],
        outputs=["review_feedback"],
        artifacts=["proposal_response"],
        dependencies=["proposal_response_pipeline"],
        tags=["rfp_audit", "compliance_check"],
    ),

    # -------------------------------------------------------------
    # Enterprise Architecture (ADM Phase A-G) Domain
    # -------------------------------------------------------------
    "enterprise_architecture": AgentCard(
        name="enterprise_architecture",
        description="Generates Enterprise Architecture deliverables loosely aligned with general ADM Phase A-G concepts: Architecture Vision Document and Architecture Definition Document.",
        category="governance",
        agent_type="generator",
        inputs=["high_level_design", "requirements_summary"],
        outputs=["ea_artifacts", "architecture_vision_docx", "architecture_definition_docx"],
        artifacts=["ea_artifacts"],
        dependencies=["design"],
        tags=["enterprise_architecture", "adm", "architecture_vision", "architecture_definition", "traceability_matrix"],
    ),
    "ea_scenario_tester": AgentCard(
        name="ea_scenario_tester",
        description="Traces qualitative impacts of capability deprecation, vendor changes, and compliance risks across Enterprise Architecture matrices.",
        category="governance",
        agent_type="simulator",
        inputs=["ea_artifacts", "what_if_scenario"],
        outputs=["impact_assessment"],
        artifacts=["ea_artifacts"],
        dependencies=["enterprise_architecture"],
        tags=["ea_what_if", "capability_impact", "traceability_audit"],
    ),
    "ea_consultant": AgentCard(
        name="ea_consultant",
        description="Answers questions about an existing Enterprise Architecture artifact set, or general enterprise-architecture (ADM Phase A-G) questions that need no saved artifact set at all.",
        category="governance",
        agent_type="consultant",
        inputs=["ea_artifacts", "query"],
        outputs=["explanation_report"],
        artifacts=["ea_artifacts"],
        dependencies=["enterprise_architecture"],
        tags=["ea_qa", "adm", "read_only", "general_knowledge"],
    ),

    # -------------------------------------------------------------
    # ITSM (IT Service Management) Domain
    # -------------------------------------------------------------
    "itsm": AgentCard(
        name="itsm",
        description="Generates a best-of-breed ITSM process document authored fresh from a brief: incident/problem/change management, request fulfillment, service level management, a light CMDB, and RACI governance, audited by compliance and structural risk/coverage review.",
        category="itsm",
        agent_type="generator",
        inputs=["itsm_brief", "directory_context", "requirements_summary"],
        outputs=["itsm_artifacts", "itsm_document_docx"],
        artifacts=["itsm_artifacts"],
        dependencies=[],
        tags=["itil", "incident_management", "problem_management", "change_management", "service_catalog", "cmdb", "raci"],
    ),
    "itsm_update": AgentCard(
        name="itsm_update",
        description="Applies a natural-language change request to an existing ITSM process document while preserving unrelated content, audited by the same compliance and risk/coverage review.",
        category="itsm",
        agent_type="generator",
        inputs=["itsm_artifacts", "modification_request"],
        outputs=["itsm_artifacts", "itsm_document_docx"],
        artifacts=["itsm_artifacts"],
        dependencies=["itsm"],
        tags=["update", "delta_patch", "refinement"],
    ),
    "itsm_import": AgentCard(
        name="itsm_import",
        description="Imports an already-existing ITSM process document (runbooks, incident/change/problem procedures, SLAs, a CMDB export) directly into the structured ITSM schema.",
        category="itsm",
        agent_type="generator",
        inputs=["document_directory"],
        outputs=["itsm_artifacts"],
        artifacts=["itsm_artifacts"],
        dependencies=[],
        tags=["import", "ingestion", "runbooks"],
    ),
    "itsm_consultant": AgentCard(
        name="itsm_consultant",
        description="Explains an existing ITSM process document -- incident/problem/change procedures, SLAs, the CMDB, RACI assignments, tooling -- without mutating state.",
        category="itsm",
        agent_type="consultant",
        inputs=["itsm_artifacts", "query"],
        outputs=["explanation_report"],
        artifacts=["itsm_artifacts"],
        dependencies=["itsm"],
        tags=["query", "qa", "read_only"],
    ),
    "itsm_reviewer": AgentCard(
        name="itsm_reviewer",
        description="Audits the saved ITSM process document for quality -- vague RACI entries, missing SLA targets, unverifiable escalation paths, incomplete process steps; fixes only when explicitly asked.",
        category="itsm",
        agent_type="reviewer",
        inputs=["itsm_artifacts"],
        outputs=["review_feedback"],
        artifacts=["itsm_artifacts"],
        dependencies=["itsm"],
        tags=["audit", "quality_review"],
    ),
    "itsm_scenario_tester": AgentCard(
        name="itsm_scenario_tester",
        description="Traces what-if scenarios (a role unavailable, a configuration item failing) against an existing ITSM process document's real RACI/escalation/CI dependency links.",
        category="itsm",
        agent_type="simulator",
        inputs=["itsm_artifacts", "what_if_scenario"],
        outputs=["impact_assessment"],
        artifacts=["itsm_artifacts"],
        dependencies=["itsm"],
        tags=["what_if", "dependency_tracing", "raci"],
    ),
    "itsm_simulation_query": AgentCard(
        name="itsm_simulation_query",
        description="Runs a structural risk/coverage analysis over an existing ITSM process document -- role-concentration bottlenecks, missing escalation paths, missing SLA measurement fields, outsized CI blast radius, RACI coverage gaps. Not a timing/cost simulation.",
        category="itsm",
        agent_type="simulator",
        inputs=["itsm_artifacts", "query"],
        outputs=["simulation_report"],
        artifacts=["itsm_artifacts", "simulation_report"],
        dependencies=["itsm"],
        tags=["structural_analysis", "bottleneck_analysis", "coverage_gaps"],
    ),

    # -------------------------------------------------------------
    # FinOps Domain
    # -------------------------------------------------------------
    "finops": AgentCard(
        name="finops",
        description="Comprehensive Cloud FinOps maturity and optimization assessment aligned with FinOps Foundation best practices across Inform, Optimize, and Operate phases.",
        category="finops",
        agent_type="pipeline",
        inputs=["finops_brief", "directory_context", "cloud_spend_data"],
        outputs=["finops_artifacts", "finops_document_docx", "finops_executive_deck_pptx", "finops_assessment_spreadsheet_xlsx"],
        artifacts=["finops_artifacts", "executive_deck"],
        dependencies=[],
        tags=["finops", "cloud_financial_management", "cost_optimization", "maturity_assessment", "executive_deck"],
    ),
    "finops_update": AgentCard(
        name="finops_update",
        description="State-aware updater for an existing FinOps assessment that updates commitment coverage, spend figures, or policies and regenerates the Word report and executive presentation deck.",
        category="finops",
        agent_type="pipeline",
        inputs=["finops_artifacts", "modification_request"],
        outputs=["finops_artifacts", "finops_document_docx", "finops_executive_deck_pptx", "finops_assessment_spreadsheet_xlsx"],
        artifacts=["finops_artifacts", "executive_deck"],
        dependencies=["finops"],
        tags=["finops", "update", "delta_analysis"],
    ),
    "finops_import": AgentCard(
        name="finops_import",
        description="Directly imports a directory of source assets (billing exports, cost reports, architecture docs) into finops_data.json.",
        category="finops",
        agent_type="importer",
        inputs=["directory_path"],
        outputs=["finops_artifacts"],
        artifacts=["finops_artifacts"],
        dependencies=[],
        tags=["import", "finops", "billing_import", "file_extraction"],
    ),
    "finops_consultant": AgentCard(
        name="finops_consultant",
        description="Practical Cloud FinOps Consultant, Field Interview Guide, and Objective Maturity Rater: crafts practical client interview kits and blind validation questions without assuming unknown services, computes objective Crawl/Walk/Run suggested ratings from partial assessments or raw notes, explains 5-Lens bottlenecks, runs deterministic consistency checks, exports/imports 14-tab Excel workbooks, applies lockstep weight/metric updates, and generates executive PowerPoint decks.",
        category="finops",
        agent_type="consultant",
        inputs=["finops_artifacts", "interview_notes", "query"],
        outputs=["interview_guidance", "objective_maturity_rating", "finops_consultation", "executive_deck"],
        artifacts=["finops_artifacts", "executive_deck"],
        dependencies=["finops"],
        tags=["finops", "consultant", "interview_prep", "interview_guidance", "objective_rating", "questionnaire", "executive_deck"],
    ),
    "finops_reviewer": AgentCard(
        name="finops_reviewer",
        description="Audits a saved FinOps assessment for FinOps Foundation framework alignment, deterministic financial reconciliation, benefit-type separation, overlapping compute savings netting, evidence confidence, narrative consistency, and high-impact optimization improvements.",
        category="finops",
        agent_type="reviewer",
        inputs=["finops_artifacts"],
        outputs=["audit_findings", "consistency_report", "suggested_improvements"],
        artifacts=["finops_artifacts"],
        dependencies=["finops"],
        tags=["audit", "finops", "quality_review", "consistency", "financial_reconciliation", "recommendations"],
    ),
    "finops_simulation_query": AgentCard(
        name="finops_simulation_query",
        description="Simulates cloud cost trajectories, commitment coverage sensitivity (1-year vs 3-year term commitments), workload waste elimination, and 12-month savings curves over an existing FinOps assessment.",
        category="finops",
        agent_type="simulator",
        inputs=["finops_artifacts", "query"],
        outputs=["simulation_report"],
        artifacts=["finops_artifacts", "simulation_report"],
        dependencies=["finops"],
        tags=["simulation", "finops", "cost_trajectory", "commitment_sensitivity"],
    ),

    # -------------------------------------------------------------
    # Vendor-Neutral ITSM Maturity Assessment Domain
    # -------------------------------------------------------------
    "itsm_maturity": AgentCard(
        name="itsm_maturity",
        description="Vendor-neutral IT Service Management (ITSM) maturity assessment across 4 domains, 24 practices, 5 orthogonal dimensions, separated operational KPIs, evidence/confidence model, and industry profiles (independent; not affiliated with or endorsed by PeopleCert, AXELOS Limited, or ISO), producing Word report, executive deck, and 13-tab Excel workbook.",
        category="itsm_maturity",
        agent_type="pipeline",
        inputs=["itsm_maturity_brief", "directory_context", "service_desk_telemetry"],
        outputs=["itsm_maturity_artifacts", "itsm_maturity_document_docx", "itsm_maturity_executive_deck_pptx", "itsm_maturity_spreadsheet_xlsx"],
        artifacts=["itsm_maturity_artifacts", "executive_deck"],
        dependencies=[],
        tags=["itsm_maturity", "service_management", "iso_20000", "maturity_assessment", "executive_deck"],
    ),
    "itsm_maturity_update": AgentCard(
        name="itsm_maturity_update",
        description="State-aware updater for an existing ITSM maturity assessment that updates operational telemetry (FCR, MTTR, CFR, CMDB accuracy), practice weights, or policies and regenerates Word/PPTX/Excel deliverables.",
        category="itsm_maturity",
        agent_type="pipeline",
        inputs=["itsm_maturity_artifacts", "modification_request"],
        outputs=["itsm_maturity_artifacts", "itsm_maturity_document_docx", "itsm_maturity_executive_deck_pptx", "itsm_maturity_spreadsheet_xlsx"],
        artifacts=["itsm_maturity_artifacts", "executive_deck"],
        dependencies=["itsm_maturity"],
        tags=["itsm_maturity", "update", "delta_analysis", "weights"],
    ),
    "itsm_maturity_import": AgentCard(
        name="itsm_maturity_import",
        description="Directly imports a directory of heterogeneous ITSM source assets (ticket/change CSV exports, questionnaire spreadsheets, service desk decks, SOPs) into itsm_maturity_data.json.",
        category="itsm_maturity",
        agent_type="importer",
        inputs=["directory_path"],
        outputs=["itsm_maturity_artifacts"],
        artifacts=["itsm_maturity_artifacts"],
        dependencies=[],
        tags=["import", "itsm_maturity", "telemetry_import", "file_extraction"],
    ),
    "itsm_maturity_consultant": AgentCard(
        name="itsm_maturity_consultant",
        description="Practical Vendor-Neutral ITSM Maturity Consultant, Field Discovery Guide, and Objective Rater: crafts practical evidence-probing ITSM interview kits, computes objective Initial-to-Optimizing suggested ratings with Fragile Heroics detection from partial assessments or raw notes, explains 5-dimension bottlenecks, runs consistency checks, adjusts practice weights and scope filters, exports/imports 13-tab Excel workbooks, and generates executive PowerPoint decks.",
        category="itsm_maturity",
        agent_type="consultant",
        inputs=["itsm_maturity_artifacts", "interview_notes", "query"],
        outputs=["interview_guidance", "objective_maturity_rating", "itsm_maturity_consultation", "executive_deck"],
        artifacts=["itsm_maturity_artifacts", "executive_deck"],
        dependencies=["itsm_maturity"],
        tags=["itsm_maturity", "consultant", "interview_prep", "interview_guidance", "objective_rating", "questionnaire", "executive_deck"],
    ),
    "itsm_maturity_reviewer": AgentCard(
        name="itsm_maturity_reviewer",
        description="Audits a saved ITSM maturity assessment for 5-dimension derived scoring integrity across 24 practices, Fragile Heroics detection, evidence rigor, trademark/vendor-neutral compliance, deterministic consistency, and high-impact service modernization opportunities.",
        category="itsm_maturity",
        agent_type="reviewer",
        inputs=["itsm_maturity_artifacts"],
        outputs=["audit_findings", "suggested_improvements"],
        artifacts=["itsm_maturity_artifacts"],
        dependencies=["itsm_maturity"],
        tags=["audit", "itsm_maturity", "quality_review", "recommendations"],
    ),
    "itsm_maturity_simulation_query": AgentCard(
        name="itsm_maturity_simulation_query",
        description="Simulates 12-month ITSM operational efficiency trajectories across self-service deflection, FCR/KCS shift-left, proactive problem repeat reduction, and change failure rate reduction over an existing ITSM maturity assessment.",
        category="itsm_maturity",
        agent_type="simulator",
        inputs=["itsm_maturity_artifacts", "query"],
        outputs=["simulation_report"],
        artifacts=["itsm_maturity_artifacts", "simulation_report"],
        dependencies=["itsm_maturity"],
        tags=["simulation", "itsm_maturity", "shift_left", "mttr_cfr_modeling"],
    ),

    # -------------------------------------------------------------
    # C2M2 v2.1 Cybersecurity Capability Maturity Domain
    # -------------------------------------------------------------
    "c2m2": AgentCard(
        name="c2m2",
        description="C2M2 v2.1 aligned cybersecurity maturity assessment across 10 domains, 43 objectives, an optional 356-practice self-evaluation, MIL0-MIL3 scale, 5 orthogonal dimensions, separated security KPIs, evidence confidence model, and industry profiles (independent; not affiliated with or endorsed by U.S. DOE, CESER, or CMU SEI), producing Word report, executive deck, and multi-tab Excel workbook.",
        category="c2m2",
        agent_type="pipeline",
        inputs=["c2m2_brief", "directory_context", "security_telemetry"],
        outputs=["c2m2_artifacts", "c2m2_document_docx", "c2m2_executive_deck_pptx", "c2m2_spreadsheet_xlsx"],
        artifacts=["c2m2_artifacts", "executive_deck"],
        dependencies=[],
        tags=["c2m2", "cybersecurity", "maturity_assessment", "mil0_mil3", "ot_ics", "executive_deck"],
    ),
    "c2m2_update": AgentCard(
        name="c2m2_update",
        description="State-aware updater for an existing C2M2 assessment that updates security KPIs (Patch SLA, MFA, PAM, EDR/SIEM, MTTD/MTTR, Backup Recovery), individual practice responses, objective weights, or policies and regenerates Word/PPTX/Excel deliverables.",
        category="c2m2",
        agent_type="pipeline",
        inputs=["c2m2_artifacts", "modification_request"],
        outputs=["c2m2_artifacts", "c2m2_document_docx", "c2m2_executive_deck_pptx", "c2m2_spreadsheet_xlsx"],
        artifacts=["c2m2_artifacts", "executive_deck"],
        dependencies=["c2m2"],
        tags=["c2m2", "cybersecurity", "update", "delta_analysis", "weights"],
    ),
    "c2m2_import": AgentCard(
        name="c2m2_import",
        description="Directly imports a directory of heterogeneous cybersecurity source assets (vulnerability/SOC/IAM CSV telemetry, C2M2 Excel workbooks, security decks, policies) into c2m2_data.json.",
        category="c2m2",
        agent_type="importer",
        inputs=["directory_path"],
        outputs=["c2m2_artifacts"],
        artifacts=["c2m2_artifacts"],
        dependencies=[],
        tags=["import", "c2m2", "cybersecurity", "telemetry_import", "file_extraction"],
    ),
    "c2m2_consultant": AgentCard(
        name="c2m2_consultant",
        description="Practical C2M2 v2.1 Cybersecurity Consultant, Field Discovery Coach, and Objective Rater: crafts evidence-probing C2M2 interview kits, drives optional turn-by-turn guided self-assessments and practice-by-practice self-evaluations, computes objective MIL0-MIL3 ratings with Fragile Heroics / Paper Compliance detection, explains 5-dimension bottlenecks, manages baselines/comparisons, exports/imports Excel workbooks, and generates executive PowerPoint decks.",
        category="c2m2",
        agent_type="consultant",
        inputs=["c2m2_artifacts", "interview_notes", "query"],
        outputs=["interview_guidance", "objective_maturity_rating", "c2m2_consultation", "executive_deck"],
        artifacts=["c2m2_artifacts", "executive_deck"],
        dependencies=["c2m2"],
        tags=["c2m2", "cybersecurity", "consultant", "practice_self_evaluation", "interview_prep", "objective_rating", "questionnaire", "executive_deck"],
    ),
    "c2m2_reviewer": AgentCard(
        name="c2m2_reviewer",
        description="Audits a saved C2M2 assessment for MIL0-MIL3 scoring integrity across 10 domains, 43 objectives and any practice responses, Fragile Heroics / Paper Compliance detection, evidence rigor, DOE/CESER/SEI non-endorsement compliance, deterministic consistency, and high-impact remediation opportunities.",
        category="c2m2",
        agent_type="reviewer",
        inputs=["c2m2_artifacts"],
        outputs=["audit_findings", "suggested_improvements"],
        artifacts=["c2m2_artifacts"],
        dependencies=["c2m2"],
        tags=["audit", "c2m2", "cybersecurity", "quality_review", "recommendations"],
    ),
    "c2m2_simulation_query": AgentCard(
        name="c2m2_simulation_query",
        description="Simulates 12-month cybersecurity risk-reduction and SOC efficiency trajectories across vulnerability patch automation, MFA/PAM hardening, EDR/SIEM detection, and immutable backup recovery over an existing C2M2 assessment.",
        category="c2m2",
        agent_type="simulator",
        inputs=["c2m2_artifacts", "query"],
        outputs=["simulation_report"],
        artifacts=["c2m2_artifacts", "simulation_report"],
        dependencies=["c2m2"],
        tags=["simulation", "c2m2", "cybersecurity", "risk_reduction", "what_if"],
    ),

    # -------------------------------------------------------------
    # NIST CSF 2.0 Cybersecurity Maturity Domain
    # -------------------------------------------------------------
    "nist_csf": AgentCard(
        name="nist_csf",
        description="NIST CSF 2.0 aligned cybersecurity maturity assessment across 6 core functions (Govern, Identify, Protect, Detect, Respond, Recover), 22 official categories (GV.OC-RC.CO), an optional 106-subcategory self-evaluation, Implementation Tiers 1-4, 5 orthogonal dimensions, separated security KPIs, evidence confidence model, and industry profiles (independent; not affiliated with or endorsed by NIST), producing Word report, executive deck, and multi-tab Excel workbook.",
        category="nist_csf",
        agent_type="pipeline",
        inputs=["nist_csf_brief", "directory_context", "security_telemetry"],
        outputs=["nist_csf_artifacts", "nist_csf_document_docx", "nist_csf_executive_deck_pptx", "nist_csf_spreadsheet_xlsx"],
        artifacts=["nist_csf_artifacts", "executive_deck"],
        dependencies=[],
        tags=["nist_csf", "csf_2_0", "cybersecurity", "maturity_assessment", "tiers_1_4", "executive_deck"],
    ),
    "nist_csf_update": AgentCard(
        name="nist_csf_update",
        description="State-aware updater for an existing NIST CSF 2.0 assessment that updates security KPIs, category/function tiers, individual subcategory responses, category weights, or policies and regenerates Word/PPTX/Excel deliverables.",
        category="nist_csf",
        agent_type="pipeline",
        inputs=["nist_csf_artifacts", "modification_request"],
        outputs=["nist_csf_artifacts", "nist_csf_document_docx", "nist_csf_executive_deck_pptx", "nist_csf_spreadsheet_xlsx"],
        artifacts=["nist_csf_artifacts", "executive_deck"],
        dependencies=["nist_csf"],
        tags=["nist_csf", "cybersecurity", "update", "delta_analysis", "weights"],
    ),
    "nist_csf_import": AgentCard(
        name="nist_csf_import",
        description="Directly imports a directory of heterogeneous cybersecurity source assets (vulnerability/SOC/IAM CSV telemetry, NIST CSF 2.0 Excel workbooks, executive decks, policies) into nist_csf_data.json.",
        category="nist_csf",
        agent_type="importer",
        inputs=["directory_path"],
        outputs=["nist_csf_artifacts"],
        artifacts=["nist_csf_artifacts"],
        dependencies=[],
        tags=["import", "nist_csf", "cybersecurity", "telemetry_import", "file_extraction"],
    ),
    "nist_csf_consultant": AgentCard(
        name="nist_csf_consultant",
        description="Practical NIST CSF 2.0 Cybersecurity Consultant, Field Discovery Coach, and Objective Rater: crafts evidence-probing CSF 2.0 interview kits, drives optional turn-by-turn guided self-assessments and subcategory-by-subcategory self-evaluations, computes objective Tier 1-4 ratings with Fragile Heroics / Paper Compliance detection, explains 5-dimension bottlenecks, manages baselines/comparisons, exports/imports Excel workbooks, and generates executive PowerPoint decks.",
        category="nist_csf",
        agent_type="consultant",
        inputs=["nist_csf_artifacts", "interview_notes", "query"],
        outputs=["interview_guidance", "objective_maturity_rating", "nist_csf_consultation", "executive_deck"],
        artifacts=["nist_csf_artifacts", "executive_deck"],
        dependencies=["nist_csf"],
        tags=["nist_csf", "cybersecurity", "consultant", "subcategory_self_evaluation", "interview_prep", "objective_rating", "questionnaire", "executive_deck"],
    ),
    "nist_csf_reviewer": AgentCard(
        name="nist_csf_reviewer",
        description="Audits a saved NIST CSF 2.0 assessment for Tier 1-4 scoring integrity across 6 functions, 22 categories and any subcategory responses, Fragile Heroics / Paper Compliance detection, evidence rigor, NIST non-endorsement compliance, deterministic consistency, and high-impact remediation opportunities.",
        category="nist_csf",
        agent_type="reviewer",
        inputs=["nist_csf_artifacts"],
        outputs=["audit_findings", "suggested_improvements"],
        artifacts=["nist_csf_artifacts"],
        dependencies=["nist_csf"],
        tags=["audit", "nist_csf", "cybersecurity", "quality_review", "recommendations"],
    ),
    "nist_csf_simulation_query": AgentCard(
        name="nist_csf_simulation_query",
        description="Simulates 12-month cybersecurity risk-reduction and SOC efficiency trajectories across vulnerability patch automation, MFA/PAM hardening, EDR/SIEM detection, and immutable backup recovery over an existing NIST CSF 2.0 assessment.",
        category="nist_csf",
        agent_type="simulator",
        inputs=["nist_csf_artifacts", "query"],
        outputs=["simulation_report"],
        artifacts=["nist_csf_artifacts", "simulation_report"],
        dependencies=["nist_csf"],
        tags=["simulation", "nist_csf", "cybersecurity", "risk_reduction", "what_if"],
    ),

    # -------------------------------------------------------------
    # Document Regeneration Utility
    # -------------------------------------------------------------
    "regenerate_document": AgentCard(
        name="regenerate_document",
        description="Standalone document renderer that compiles saved artifact data into formatted ISO Word documents and diagrams.",
        category="utility",
        agent_type="generator",
        inputs=["saved_json_artifact"],
        outputs=["rendered_docx", "rendered_png"],
        artifacts=["process_definition", "high_level_design", "requirements_summary", "proposal_response", "test_specification", "ea_artifacts", "itsm_artifacts", "itsm_maturity_artifacts", "finops_artifacts", "c2m2_artifacts", "nist_csf_artifacts"],
        dependencies=[],
        tags=["docgen", "docx", "rendering"],
    ),
}


def get_all_agent_cards() -> List[Dict[str, Any]]:
    """Returns all Agent Cards in detailed dictionary format."""
    return [card.to_dict() for card in AGENT_CARDS.values()]


def get_agent_card(name: str) -> Optional[Dict[str, Any]]:
    """Look up an individual Agent Card by name (case-insensitive and alias-tolerant)."""
    if not name:
        return None
    # 1. Exact key match
    if name in AGENT_CARDS:
        return AGENT_CARDS[name].to_dict()

    # 2. Case-insensitive key or card.name match
    target = name.strip().lower()
    for key, card in AGENT_CARDS.items():
        if key.lower() == target or card.name.lower() == target:
            return card.to_dict()

    # 3. Normalized alias (e.g. Design_Agent -> design, Design_Pipeline -> design)
    normalized = target.replace("-", "_")
    if normalized.endswith("_agent"):
        trimmed = normalized[:-6]
    elif normalized.endswith("_pipeline"):
        trimmed = normalized[:-9]
    else:
        trimmed = normalized

    for key, card in AGENT_CARDS.items():
        if key.lower() == trimmed or card.name.lower() == trimmed:
            return card.to_dict()

    return None


def list_agent_summaries(category: Optional[str] = None, artifact: Optional[str] = None, agent_type: Optional[str] = None) -> List[Dict[str, Any]]:
    """List agent summaries with optional category/artifact/agent_type filtering."""
    results = []
    for card in AGENT_CARDS.values():
        if category and card.category.lower() != category.lower():
            continue
        if agent_type and card.agent_type.lower() != agent_type.lower():
            continue
        if artifact and artifact.lower() not in [a.lower() for a in card.artifacts]:
            continue
        results.append(card.to_summary_dict())
    return results
