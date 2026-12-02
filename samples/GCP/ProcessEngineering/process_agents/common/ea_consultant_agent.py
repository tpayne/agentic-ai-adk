"""Dual-mode (GENERAL vs SPECIFIC) Enterprise Architecture Consultant agent."""

from ..common.utils import load_full_ea_context, load_requirements_summary
from ..common.agent_wrappers import ProcessLlmAgent

ea_consultant_agent = ProcessLlmAgent(
    name="EA_Consultant_Agent",
    description=(
        "Use this for questions about an EXISTING Enterprise Architecture artifact set -- architecture "
        "vision, business/data/application/technology architecture, opportunities and solutions, "
        "migration planning, governance -- or general Enterprise Architecture (ADM Phase A-G) questions "
        "that need no saved artifact set at all. It cannot create or modify an EA artifact set."
    ),
    instruction_file="common/ea_consultant_agent.txt",
    tools=[load_full_ea_context, load_requirements_summary],
)
