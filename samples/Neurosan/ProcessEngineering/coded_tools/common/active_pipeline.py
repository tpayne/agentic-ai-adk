"""Tells a UI which pipeline a turn is working with, from neuro-san's own journal.

The front-man calls one agent network per request, and neuro-san journals each
call as an "Invoking" message naming the network. Networks that only other
networks call (such as chunk extractors) are not listed, so a pipeline's inner
steps never change the answer. The GCP port has its own equivalent of this
tracker (process_agents/common/active_pipeline.py).
"""

from typing import Any, Dict, Optional

from coded_tools.common.long_running_jobs import network_name
from process_interface.pipelines import pipeline_event

# Every network the front-man can call -> pipeline id.
NETWORK_PIPELINES: Dict[str, str] = {
    network: pipeline
    for pipeline, networks in {
        "process": (
            "process", "process_update", "process_import", "process_consultant", "process_scenario_tester",
            "process_simulation_query", "process_subprocess_regenerate", "process_visio_export",
        ),
        "design": (
            "design", "design_update", "design_import", "design_consultant", "design_scenario_tester",
            "design_simulation_query",
        ),
        "enterprise_architecture": ("enterprise_architecture", "ea_scenario_tester", "ea_consultant"),
        "cloudarch": (
            "cloudarch", "cloudarch_import", "cloudarch_consultant", "cloudarch_simulation_query",
            "cloudarch_attack_simulation_query", "cloudarch_finops", "cloudarch_visio_export",
        ),
        "cloudarch_iac": ("cloudarch_iac",),
        "itsm": (
            "itsm", "itsm_update", "itsm_import", "itsm_consultant", "itsm_reviewer", "itsm_scenario_tester",
            "itsm_simulation_query",
        ),
        "itsm_maturity": (
            "itsm_maturity", "itsm_maturity_update", "itsm_maturity_import", "itsm_maturity_consultant",
            "itsm_maturity_reviewer", "itsm_maturity_simulation_query",
        ),
        "finops": (
            "finops", "finops_update", "finops_import", "finops_consultant", "finops_reviewer",
            "finops_simulation_query",
        ),
        "c2m2": (
            "c2m2", "c2m2_update", "c2m2_import", "c2m2_consultant", "c2m2_reviewer", "c2m2_simulation_query",
        ),
        "nist_csf": (
            "nist_csf", "nist_csf_update", "nist_csf_import", "nist_csf_consultant", "nist_csf_reviewer",
            "nist_csf_simulation_query",
        ),
        "requirements": (
            "requirements_summary", "requirements_consultant", "requirements_reviewer",
            "requirements_simulation_query", "requirements_doc_pipeline",
        ),
        "proposal_response": (
            "proposal_response_pipeline", "proposal_response_consultant", "proposal_response_reviewer",
        ),
        "test_specification": ("test_specification", "test_consultant", "test_reviewer"),
        "portfolio_backlog": ("portfolio_backlog", "portfolio_backlog_consultant", "portfolio_backlog_reviewer"),
        "project_plan": ("project_plan_export", "project_plan_reviewer"),
        "documents": ("regenerate_document",),
    }.items()
    for network in networks
}


class PipelineTracker:
    """Follows one turn's messages. Create a fresh one per turn."""

    def __init__(self) -> None:
        self._pipeline: Optional[str] = None

    def observe(self, response: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Returns a "pipeline" event when this message changes the pipeline."""
        structure = response.get("structure")
        if not isinstance(structure, dict) or not structure.get("invoking_start"):
            return None
        pipeline = NETWORK_PIPELINES.get(network_name(structure.get("invoked_agent_name")) or "")
        if pipeline is None or pipeline == self._pipeline:
            return None
        self._pipeline = pipeline
        return pipeline_event(pipeline)


__all__ = ["NETWORK_PIPELINES", "PipelineTracker"]
