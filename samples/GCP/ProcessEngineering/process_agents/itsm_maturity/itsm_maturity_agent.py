# process_agents/itsm_maturity/itsm_maturity_agent.py

from google.genai import types

from ..common.utils import (
    load_iteration_feedback,
    load_master_itsm_maturity_json,
    validate_itsm_maturity_json,
    persist_final_itsm_maturity_json,
)
from ..common.agent_wrappers import ProcessLlmAgent

itsm_maturity_agent = ProcessLlmAgent(
    name="ITSM_Maturity_Agent",
    description=(
        "Builds a comprehensive, vendor-neutral IT Service Management (ITSM) maturity "
        "assessment document (executive summary, 4-domain / 20-practice evaluations, "
        "5-dimension capability scoring, observations, prioritized recommendations, and "
        "phased roadmap) from extracted data, or applies review feedback on a revision pass."
    ),
    instruction_file="itsm_maturity/itsm_maturity_agent.txt",
    tools=[
        load_master_itsm_maturity_json,
        load_iteration_feedback,
        validate_itsm_maturity_json,
        persist_final_itsm_maturity_json,
    ],
    generate_content_config=types.GenerateContentConfig(temperature=0.2),
)
