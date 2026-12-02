"""Audits the current Enterprise Architecture artifact set for traceability, groundedness, and naming hygiene."""

from ..common.utils import load_master_ea_json, save_iteration_feedback
from ..common.agent_wrappers import ProcessLlmAgent

ea_governance_agent = ProcessLlmAgent(
    name="EA_Governance_Agent",
    description=(
        "Audits the current Enterprise Architecture artifact set for traceability-chain integrity, "
        "grounded gaps, migration-planning anti-fabrication, and document-metadata naming hygiene."
    ),
    instruction_file="common/ea_governance_agent.txt",
    tools=[
        load_master_ea_json,
        save_iteration_feedback,
    ],
)
