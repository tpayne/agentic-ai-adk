"""The pipelines a chat can work with, and the names a UI shows for them.

Shared by both ports; each maps its own agent or network names to these ids in
its active_pipeline.py. Names stay plain descriptions: no third-party
framework edition or certification wording (see THIRD_PARTY_NOTICES.md).
"""

from typing import Any, Dict

PIPELINE_NAMES: Dict[str, str] = {
    "process": "Process Design",
    "design": "Design Document",
    "enterprise_architecture": "Enterprise Architecture",
    "cloudarch": "Cloud Architecture",
    "cloudarch_iac": "Infrastructure as Code",
    "itsm": "ITSM Process",
    "itsm_maturity": "ITSM Maturity Assessment",
    "finops": "FinOps Assessment",
    "c2m2": "C2M2 Assessment",
    "nist_csf": "NIST CSF Assessment",
    "requirements": "Requirements",
    "proposal_response": "Proposal Response",
    "test_specification": "Test Specification",
    "portfolio_backlog": "Portfolio Backlog",
    "project_plan": "Project Plan",
    "documents": "Document Generation",
}


def pipeline_event(pipeline: str) -> Dict[str, Any]:
    """The stream event saying which pipeline the turn is now working with."""
    return {"status": "pipeline", "pipeline": pipeline, "label": PIPELINE_NAMES[pipeline]}


__all__ = ["PIPELINE_NAMES", "pipeline_event"]
