"""Tells a UI which pipeline a turn is working with, from ADK's own routing.

Two signals: a hand-off (transfer_to_agent), and the author of a turn's events.
The author matters because ADK resumes a follow-up turn directly at the agent
that answered last, without a new hand-off. The neuro-san port has its own
equivalent of this tracker (coded_tools/common/active_pipeline.py).
"""

from typing import Any, Dict, Iterable, List, Optional

from process_interface.pipelines import pipeline_event

# Every agent the root agent can hand over to -> pipeline id.
AGENT_PIPELINES: Dict[str, str] = {
    agent: pipeline
    for pipeline, agents in {
        "process": (
            "Full_Design_Pipeline", "Update_Design_Pipeline", "Process_Import_Agent", "Consultant_Agent",
            "Scenario_Tester", "Simulation_Optimization_Query_Agent", "Subprocess_Driver_Agent_Main",
            "Visio_Export_Agent",
        ),
        "design": (
            "Full_Design_Doc_Pipeline", "Update_Design_Doc_Pipeline", "Design_Import_Agent",
            "Design_Consultant_Agent", "Design_Scenario_Tester", "Design_Architecture_Simulation_Query_Agent",
        ),
        "enterprise_architecture": ("EA_Pipeline", "EA_Scenario_Tester", "EA_Consultant_Agent"),
        "cloudarch": (
            "CloudArch_Pipeline", "CloudArch_Import_Agent", "CloudArch_Consultant_Agent",
            "CloudArch_Simulation_Query_Agent", "CloudArch_Attack_Simulation_Query_Agent",
            "CloudArch_FinOps_Agent", "Cloudarch_Visio_Export_Agent",
        ),
        "cloudarch_iac": ("CloudArch_IaC_Pipeline",),
        "itsm": (
            "Full_ITSM_Pipeline", "Update_ITSM_Pipeline", "ITSM_Import_Agent", "ITSM_Consultant_Agent",
            "ITSM_Reviewer_Agent", "ITSM_Scenario_Tester", "ITSM_Simulation_Query_Agent",
        ),
        "itsm_maturity": (
            "Full_ITSM_Maturity_Pipeline", "Update_ITSM_Maturity_Pipeline", "ITSM_Maturity_Import_Agent",
            "ITSM_Maturity_Consultant_Agent", "ITSM_Maturity_Reviewer_Agent",
            "ITSM_Maturity_Simulation_Query_Agent",
        ),
        "finops": (
            "Full_FinOps_Pipeline", "Update_FinOps_Pipeline", "FinOps_Import_Agent", "FinOps_Consultant_Agent",
            "FinOps_Reviewer_Agent", "FinOps_Simulation_Query_Agent",
        ),
        "c2m2": (
            "Full_C2M2_Pipeline", "Update_C2M2_Pipeline", "C2M2_Import_Agent", "C2M2_Consultant_Agent",
            "C2M2_Reviewer_Agent", "C2M2_Simulation_Query_Agent",
        ),
        "nist_csf": (
            "Full_NIST_CSF_Pipeline", "Update_NIST_CSF_Pipeline", "NIST_CSF_Import_Agent",
            "NIST_CSF_Consultant_Agent", "NIST_CSF_Reviewer_Agent", "NIST_CSF_Simulation_Query_Agent",
        ),
        "requirements": (
            "Requirements_Summary_Agent", "Requirements_Consultant_Agent", "Requirements_Reviewer_Agent",
            "Requirements_Simulation_Query_Agent", "Requirements_Doc_Pipeline",
        ),
        "proposal_response": (
            "Proposal_Response_Pipeline", "Proposal_Response_Consultant_Agent", "Proposal_Response_Reviewer_Agent",
        ),
        "test_specification": ("Test_Specification_Pipeline", "Test_Consultant_Agent", "Test_Reviewer_Agent"),
        "portfolio_backlog": (
            "Portfolio_Backlog_Pipeline", "Portfolio_Backlog_Consultant_Agent", "Portfolio_Backlog_Reviewer_Agent",
        ),
        "project_plan": ("Project_Plan_Pipeline", "Project_Plan_Export_Agent", "Project_Plan_Reviewer_Agent"),
        "documents": ("Create_Doc_Agent",),
    }.items()
    for agent in agents
}


class PipelineTracker:
    """Follows one turn's events. Create a fresh one per turn."""

    def __init__(self) -> None:
        self._pipeline: Optional[str] = None
        self._handed_over = False

    def observe(self, author: Optional[str], function_calls: Optional[Iterable[Any]]) -> List[Dict[str, Any]]:
        """Returns a "pipeline" event for each change of pipeline this event causes."""
        targets = [
            (call.args or {}).get("agent_name")
            for call in function_calls or [] if call.name == "transfer_to_agent"
        ]
        # Only before the first hand-off: a pipeline may run another
        # pipeline's agent as one of its own steps. When this event itself
        # hands off (e.g. a resumed sub-agent transferring back to root or to a
        # peer), emit only the destination, never the departing agent.
        agents = targets if (self._handed_over or targets) else [author]
        self._handed_over = self._handed_over or bool(targets)

        events = []
        for agent in agents:
            pipeline = AGENT_PIPELINES.get(agent) if isinstance(agent, str) else None
            if pipeline and pipeline != self._pipeline:
                self._pipeline = pipeline
                events.append(pipeline_event(pipeline))
        return events


__all__ = ["AGENT_PIPELINES", "PipelineTracker"]
