"""Spots long-running agent jobs in a turn's ADK event stream.

A "job" is one hand-off to another agent via ADK's transfer_to_agent. ADK has
no matching "returned" event: a job ends when control is handed on again, or
when the turn itself completes (see finish()). Estimates live in
process_interface.job_estimates; the neuro-san port has its own equivalent of
this tracker (coded_tools/common/long_running_jobs.py).
"""

import time
from typing import Any, Dict, Iterable, List, Optional

from process_interface.job_estimates import job_started_event, record_duration

ROOT_AGENT_NAME = "Process_Architect_Orchestrator"

# Generate/review pipelines: assumed long before there is any history. Every
# other agent is announced only once its own history shows it is slow.
PIPELINE_LABELS: Dict[str, str] = {
    "Full_Design_Pipeline": "Designing the process",
    "Update_Design_Pipeline": "Updating the process",
    "Process_Import_Agent": "Importing the process",
    "Subprocess_Driver_Agent_Main": "Regenerating the subprocesses",
    "Full_Design_Doc_Pipeline": "Writing the design document",
    "Update_Design_Doc_Pipeline": "Updating the design document",
    "Design_Import_Agent": "Importing the design",
    "EA_Pipeline": "Creating the enterprise architecture",
    "Full_ITSM_Pipeline": "Creating the ITSM process",
    "Update_ITSM_Pipeline": "Updating the ITSM process",
    "ITSM_Import_Agent": "Importing the ITSM process",
    "Full_ITSM_Maturity_Pipeline": "Running the ITSM maturity assessment",
    "Update_ITSM_Maturity_Pipeline": "Updating the ITSM maturity assessment",
    "ITSM_Maturity_Import_Agent": "Importing the ITSM maturity assessment",
    "Full_C2M2_Pipeline": "Running the C2M2 cybersecurity assessment",
    "Update_C2M2_Pipeline": "Updating the C2M2 cybersecurity assessment",
    "C2M2_Import_Agent": "Importing the C2M2 cybersecurity assessment",
    "Full_NIST_CSF_Pipeline": "Running the NIST CSF 2.0 cybersecurity assessment",
    "Update_NIST_CSF_Pipeline": "Updating the NIST CSF 2.0 cybersecurity assessment",
    "NIST_CSF_Import_Agent": "Importing the NIST CSF 2.0 cybersecurity assessment",
    "Full_FinOps_Pipeline": "Running the FinOps assessment",
    "Update_FinOps_Pipeline": "Updating the FinOps assessment",
    "FinOps_Import_Agent": "Importing the FinOps assessment",
    "CloudArch_Pipeline": "Designing the cloud architecture",
    "CloudArch_Import_Agent": "Importing the cloud architecture",
    "CloudArch_IaC_Pipeline": "Generating the infrastructure code",
    "Requirements_Summary_Agent": "Summarizing the requirements",
    "Requirements_Doc_Pipeline": "Writing the requirements document",
    "Proposal_Response_Pipeline": "Writing the proposal response",
    "Test_Specification_Pipeline": "Writing the test specification",
    "Portfolio_Backlog_Pipeline": "Creating the portfolio backlog",
    "Project_Plan_Pipeline": "Building and reviewing the project plan",
}


class JobTracker:
    """Follows one turn's function calls. Create a fresh one per turn."""

    def __init__(self) -> None:
        self._job: Optional[str] = None
        self._started = 0.0

    def observe(self, function_calls: Optional[Iterable[Any]]) -> List[Dict[str, Any]]:
        """Returns the "job_started"/"job_finished" events these calls cause."""
        events: List[Dict[str, Any]] = []
        for call in function_calls or []:
            if call.name != "transfer_to_agent":
                continue
            target = (call.args or {}).get("agent_name")
            if not isinstance(target, str) or target == self._job:
                continue
            if self._job:
                events.append({"status": "job_finished", "job": self._job})
            self.finish()
            if target == ROOT_AGENT_NAME:
                continue
            self._job, self._started = target, time.monotonic()
            started = job_started_event(target, PIPELINE_LABELS.get(target))
            if started:
                events.append(started)
        return events

    def finish(self) -> None:
        """Records the current job's duration. Not called for a stopped or
        failed turn, whose duration says nothing about how long the job takes."""
        if self._job:
            record_duration(self._job, time.monotonic() - self._started)
            self._job = None


__all__ = ["JobTracker", "PIPELINE_LABELS"]
