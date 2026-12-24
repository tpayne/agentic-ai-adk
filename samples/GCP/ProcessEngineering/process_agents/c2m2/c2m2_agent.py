# process_agents/c2m2/c2m2_agent.py

from google.genai import types

from ..common.utils import (
    load_iteration_feedback,
    load_master_c2m2_json,
    validate_c2m2_json,
    persist_final_c2m2_json,
)
from ..common.agent_wrappers import ProcessLlmAgent

c2m2_agent = ProcessLlmAgent(
    name="C2M2_Agent",
    description=(
        "Builds a comprehensive C2M2 v2.1 aligned cybersecurity maturity assessment document "
        "(executive summary, 10-domain / 23-objective MIL0-MIL3 evaluations, 5-dimension scoring, "
        "observations, prioritized remediation recommendations, and phased roadmap) from extracted data, "
        "or applies review feedback on a revision pass."
    ),
    instruction_file="c2m2/c2m2_agent.txt",
    tools=[
        load_master_c2m2_json,
        load_iteration_feedback,
        validate_c2m2_json,
        persist_final_c2m2_json,
    ],
    generate_content_config=types.GenerateContentConfig(temperature=0.2),
)
