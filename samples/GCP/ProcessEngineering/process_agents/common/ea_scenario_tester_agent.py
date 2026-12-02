"""Standalone, load-only agent for interactive what-if scenario testing against an EXISTING Enterprise Architecture artifact set."""

from ..common.utils import load_full_ea_context, load_requirements_summary
from ..common.agent_wrappers import ProcessLlmAgent

ea_scenario_tester_agent = ProcessLlmAgent(
    name="EA_Scenario_Tester",
    description=(
        "Use this agent to test and reason about what-if scenarios against an EXISTING Enterprise "
        "Architecture artifact set, tracing its real traceability/dependency links. It cannot "
        "create new Enterprise Architecture artifacts."
    ),
    instruction_file="common/ea_scenario_tester_agent.txt",
    tools=[load_full_ea_context, load_requirements_summary],
)
