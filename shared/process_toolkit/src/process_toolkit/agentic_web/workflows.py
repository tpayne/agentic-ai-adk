"""ProcessEngineering's own engineering lifecycle workflow publication.

Exposes this project's own machine-readable workflow sequences, phase transitions, and
agent coordination graphs, consumable by external orchestration engines and multi-agent
frameworks via this project's Agent Discovery API. Not an implementation of the external
"Open Agentic Web" standard (https://github.com/cognizant-ai-labs/agentic-web), which
defines no such workflow-publication concept.
"""

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


@dataclass
class WorkflowDefinition:
    workflow: str
    name: str
    description: str
    version: str = "1.0.0"
    steps: List[str] = field(default_factory=list)
    required_inputs: List[str] = field(default_factory=list)
    produced_artifacts: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


WORKFLOW_DEFINITIONS: Dict[str, WorkflowDefinition] = {
    "architecture_lifecycle": WorkflowDefinition(
        workflow="architecture_lifecycle",
        name="Cloud & Software Architecture Lifecycle",
        description="End-to-end technical engineering lifecycle from requirements to HLD/LLD design, simulation, Draw.io diagramming, FinOps cost estimation, and IaC generation.",
        version="1.0.0",
        steps=[
            "requirements_summary",
            "design",
            "design_simulation_query",
            "cloudarch",
            "cloudarch_simulation_query",
            "cloudarch_finops",
            "cloudarch_iac",
        ],
        required_inputs=["system_brief", "document_directory"],
        produced_artifacts=["requirements_summary", "high_level_design", "low_level_design", "cloud_architecture", "drawio_xml", "simulation_report", "finops_report", "iac_package"],
    ),
    "process_engineering_lifecycle": WorkflowDefinition(
        workflow="process_engineering_lifecycle",
        name="Business Process Engineering & Optimization Lifecycle",
        description="Business process modeling lifecycle from requirements extraction to BPMN workflow generation, SLA simulation, what-if contingency testing, and iterative refinement.",
        version="1.0.0",
        steps=[
            "requirements_summary",
            "process",
            "process_simulation_query",
            "process_scenario_tester",
            "process_update",
        ],
        required_inputs=["process_description"],
        produced_artifacts=["requirements_summary", "process_definition", "simulation_report"],
    ),
    "enterprise_architecture_adm_lifecycle": WorkflowDefinition(
        workflow="enterprise_architecture_adm_lifecycle",
        name="Enterprise Architecture (ADM Phase A-G) Lifecycle",
        description="Enterprise Architecture Phase A-G governance lifecycle loosely aligned with general ADM concepts, producing Architecture Vision, Architecture Requirements, Principles, and Architecture Definition deliverables.",
        version="1.0.0",
        steps=[
            "requirements_summary",
            "design",
            "enterprise_architecture",
            "ea_scenario_tester",
        ],
        required_inputs=["requirements_summary", "high_level_design"],
        produced_artifacts=["requirements_summary", "high_level_design", "ea_artifacts"],
    ),
    "test_assurance_lifecycle": WorkflowDefinition(
        workflow="test_assurance_lifecycle",
        name="Software Quality & Verification Lifecycle",
        description="Comprehensive testing lifecycle generating traceability-driven test cases, test specifications, and quality reviews mapped to requirements and designs.",
        version="1.0.0",
        steps=[
            "requirements_summary",
            "design",
            "cloudarch",
            "test_specification",
            "test_reviewer",
        ],
        required_inputs=["requirements_summary", "high_level_design"],
        produced_artifacts=["requirements_summary", "high_level_design", "test_specification"],
    ),
    "portfolio_planning_lifecycle": WorkflowDefinition(
        workflow="portfolio_planning_lifecycle",
        name="Enterprise Agile Portfolio Planning Lifecycle",
        description="Agile portfolio breakdown lifecycle decomposing requirements and technical designs into Epics, Features, and Stories with WSJF scoring, quality review, and project plan export.",
        version="1.0.0",
        steps=[
            "requirements_summary",
            "design",
            "portfolio_backlog",
            "portfolio_backlog_reviewer",
            "project_plan_export",
            "project_plan_reviewer",
        ],
        required_inputs=["requirements_summary", "high_level_design"],
        produced_artifacts=["requirements_summary", "high_level_design", "portfolio_backlog", "project_plan"],
    ),
    "itsm_management_lifecycle": WorkflowDefinition(
        workflow="itsm_management_lifecycle",
        name="ITSM Process Management Lifecycle",
        description="ITIL service-management lifecycle authoring a best-of-breed ITSM process document (incident/problem/change management, request fulfillment, service level management, a light CMDB, RACI governance), with structural risk/coverage simulation, what-if scenario testing, and iterative update.",
        version="1.0.0",
        steps=[
            "itsm",
            "itsm_simulation_query",
            "itsm_scenario_tester",
            "itsm_update",
        ],
        required_inputs=["itsm_brief", "document_directory"],
        produced_artifacts=["itsm_artifacts", "simulation_report"],
    ),
    "finops_assessment_lifecycle": WorkflowDefinition(
        workflow="finops_assessment_lifecycle",
        name="FinOps Assessment & Cost Optimization Lifecycle",
        description="End-to-end FinOps Foundation assessment lifecycle: multi-asset directory/billing import, practical interview prep & objective Crawl/Walk/Run rating, full 22-capability & 5-lens maturity assessment, sequential-netting savings simulation, deterministic consistency & peer quality audit, and Word/PPTX/14-tab Excel deliverable generation.",
        version="2.0.0",
        steps=[
            "finops_import",
            "finops_consultant",
            "finops",
            "finops_simulation_query",
            "finops_reviewer",
            "finops_update",
        ],
        required_inputs=["finops_brief", "cloud_spend_data", "document_directory"],
        produced_artifacts=["finops_artifacts", "executive_deck", "simulation_report"],
    ),
    "itsm_maturity_assessment_lifecycle": WorkflowDefinition(
        workflow="itsm_maturity_assessment_lifecycle",
        name="Vendor-Neutral ITSM Maturity Assessment & Modernization Lifecycle",
        description="End-to-end vendor-neutral IT Service Management (ITSM) maturity assessment lifecycle v2.0 (informed by general service-management, SRE, and ISO/IEC 20000-1 principles; independent, not affiliated with or endorsed by PeopleCert, AXELOS Limited, or ISO): multi-asset telemetry import, guided discovery & stakeholder interviews, 4-domain / 24-practice / 5-dimension evaluation, separated KPI correlation, confidence scoring, benefit-range simulation, peer quality audit, and Word/PPTX/13-tab Excel deliverable generation.",
        version="1.0.0",
        steps=[
            "itsm_maturity_import",
            "itsm_maturity_consultant",
            "itsm_maturity",
            "itsm_maturity_simulation_query",
            "itsm_maturity_reviewer",
            "itsm_maturity_update",
        ],
        required_inputs=["itsm_maturity_brief", "service_desk_telemetry", "document_directory"],
        produced_artifacts=["itsm_maturity_artifacts", "executive_deck", "simulation_report"],
    ),
    "c2m2_assessment_lifecycle": WorkflowDefinition(
        workflow="c2m2_assessment_lifecycle",
        name="C2M2 v2.1 Cybersecurity Capability Maturity Lifecycle",
        description="End-to-end C2M2 v2.1 aligned cybersecurity maturity assessment lifecycle (independent; not affiliated with or endorsed by U.S. DOE, CESER, or CMU SEI): multi-asset security telemetry import, guided discovery & SME interviews, 10-domain / 43-objective / MIL0-MIL3 / 5-dimension evaluation, separated security KPI correlation, risk-reduction simulation, peer quality audit, and Word/PPTX/Excel deliverable generation.",
        version="1.0.0",
        steps=[
            "c2m2_import",
            "c2m2_consultant",
            "c2m2",
            "c2m2_simulation_query",
            "c2m2_reviewer",
            "c2m2_update",
        ],
        required_inputs=["c2m2_brief", "security_telemetry", "document_directory"],
        produced_artifacts=["c2m2_artifacts", "executive_deck", "simulation_report"],
    ),
    "nist_csf_assessment_lifecycle": WorkflowDefinition(
        workflow="nist_csf_assessment_lifecycle",
        name="NIST CSF 2.0 Cybersecurity Maturity Lifecycle",
        description="End-to-end NIST CSF 2.0 aligned cybersecurity maturity assessment lifecycle (independent; not affiliated with or endorsed by NIST): multi-asset security telemetry import, guided discovery & SME interviews, 6-function / 22-category / Tier 1-4 / 5-dimension evaluation, separated security KPI correlation, risk-reduction simulation, peer quality audit, and Word/PPTX/Excel deliverable generation.",
        version="1.0.0",
        steps=[
            "nist_csf_import",
            "nist_csf_consultant",
            "nist_csf",
            "nist_csf_simulation_query",
            "nist_csf_reviewer",
            "nist_csf_update",
        ],
        required_inputs=["nist_csf_brief", "security_telemetry", "document_directory"],
        produced_artifacts=["nist_csf_artifacts", "executive_deck", "simulation_report"],
    ),
    "bid_proposal_lifecycle": WorkflowDefinition(
        workflow="bid_proposal_lifecycle",
        name="Commercial Bid & RFP Response Lifecycle",
        description="RFP solicitation response lifecycle from client requirements ingestion to compliance matrix formulation, solution drafting, and audit review.",
        version="1.0.0",
        steps=[
            "requirements_summary",
            "proposal_response_pipeline",
            "proposal_response_reviewer",
        ],
        required_inputs=["document_directory", "rfp_text"],
        produced_artifacts=["requirements_summary", "proposal_response"],
    ),
}


def get_all_workflows() -> List[Dict[str, Any]]:
    """Returns all workflow definitions in dictionary format."""
    return [wf.to_dict() for wf in WORKFLOW_DEFINITIONS.values()]


def get_workflow(workflow_name: str) -> Optional[Dict[str, Any]]:
    """Retrieve a specific workflow definition by name (case-insensitive)."""
    if not workflow_name:
        return None
    if workflow_name in WORKFLOW_DEFINITIONS:
        return WORKFLOW_DEFINITIONS[workflow_name].to_dict()
    target = workflow_name.strip().lower()
    for key, wf in WORKFLOW_DEFINITIONS.items():
        if key.lower() == target or wf.workflow.lower() == target or wf.name.lower() == target:
            return wf.to_dict()
    return None
