"""Spots long-running agent jobs in a turn's neuro-san message stream.

A "job" is one call from the front-man to another agent network. neuro-san
journals each as an "Invoking" message naming the network (e.g.
"__portfolio_backlog") within seconds of the turn starting, and a matching
"Got result" message when it returns. Estimates live in
process_interface.job_estimates; the GCP port has its own equivalent of this
tracker (process_agents/common/long_running_jobs.py).
"""

import time
from typing import Any, Dict, Optional

from process_interface.job_estimates import job_started_event, record_duration

# Generate/review pipelines: assumed long before there is any history. Every
# other network is announced only once its own history shows it is slow.
PIPELINE_LABELS: Dict[str, str] = {
    "process": "Designing the process",
    "process_update": "Updating the process",
    "process_import": "Importing the process",
    "process_subprocess_regenerate": "Regenerating the subprocesses",
    "design": "Writing the design document",
    "design_update": "Updating the design document",
    "design_import": "Importing the design",
    "enterprise_architecture": "Creating the enterprise architecture",
    "itsm": "Creating the ITSM process",
    "itsm_update": "Updating the ITSM process",
    "itsm_import": "Importing the ITSM process",
    "itsm_maturity": "Running the ITSM maturity assessment",
    "itsm_maturity_update": "Updating the ITSM maturity assessment",
    "itsm_maturity_import": "Importing the ITSM maturity assessment",
    "c2m2": "Running the C2M2 cybersecurity assessment",
    "c2m2_update": "Updating the C2M2 cybersecurity assessment",
    "c2m2_import": "Importing the C2M2 cybersecurity assessment",
    "nist_csf": "Running the NIST CSF 2.0 cybersecurity assessment",
    "nist_csf_update": "Updating the NIST CSF 2.0 cybersecurity assessment",
    "nist_csf_import": "Importing the NIST CSF 2.0 cybersecurity assessment",
    "finops": "Running the FinOps assessment",
    "finops_update": "Updating the FinOps assessment",
    "finops_import": "Importing the FinOps assessment",
    "cloudarch": "Designing the cloud architecture",
    "cloudarch_import": "Importing the cloud architecture",
    "cloudarch_iac": "Generating the infrastructure code",
    "requirements_summary": "Summarizing the requirements",
    "requirements_doc_pipeline": "Writing the requirements document",
    "proposal_response_pipeline": "Writing the proposal response",
    "test_specification": "Writing the test specification",
    "portfolio_backlog": "Creating the portfolio backlog",
    "project_plan_export": "Building and reviewing the project plan",
}

def network_name(tool: Any) -> Optional[str]:
    """"/portfolio_backlog" is journaled as "__portfolio_backlog"."""
    if not isinstance(tool, str):
        return None
    for prefix in ("__", "/"):
        if tool.startswith(prefix) and len(tool) > len(prefix):
            return tool[len(prefix):]
    return None


class JobTracker:
    """Follows one turn's messages. Create a fresh one per turn."""

    def __init__(self) -> None:
        self._started: Dict[str, float] = {}

    def observe(self, response: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Returns a "job_started"/"job_finished" event for this message, if any."""
        structure = response.get("structure")
        if not isinstance(structure, dict):
            return None

        if structure.get("invoking_start"):
            job = network_name(structure.get("invoked_agent_name"))
            if job is None or job in self._started:
                return None
            self._started[job] = time.monotonic()
            return job_started_event(job, PIPELINE_LABELS.get(job))

        if structure.get("tool_end"):
            origin = response.get("origin") or []
            last = origin[-1] if origin and isinstance(origin[-1], dict) else {}
            job = network_name(last.get("tool"))
            started = self._started.pop(job, None) if job else None
            if started is None:
                return None
            if not structure.get("tool_error"):
                record_duration(job, time.monotonic() - started)
            return {"status": "job_finished", "job": job}
        return None


__all__ = ["JobTracker", "PIPELINE_LABELS", "network_name"]
