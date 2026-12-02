"""Builds or updates an Enterprise Architecture (ADM Phase A-G) artifact set from saved design or requirements JSON."""

from ..common.utils import (
    load_full_design_context,
    load_iteration_feedback,
    load_master_ea_json,
    load_requirements_summary,
    persist_final_ea_json,
)
from ..common.agent_wrappers import ProcessLlmAgent

ea_agent = ProcessLlmAgent(
    name="EA_Architect_Agent",
    description=(
        "Builds a new Enterprise Architecture artifact set (Architecture Vision + Architecture "
        "Definition content, loosely aligned with general ADM Phase A-G concepts) from the saved "
        "design document or, if none exists, the saved requirements summary, or applies explicit "
        "user-requested changes to an existing one, audited by EA_Governance_Agent before being finalized."
    ),
    instruction_file="common/ea_agent.txt",
    tools=[
        load_master_ea_json,
        load_requirements_summary,
        load_full_design_context,
        load_iteration_feedback,
        persist_final_ea_json,
    ],
)
