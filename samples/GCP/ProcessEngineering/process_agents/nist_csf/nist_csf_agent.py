# process_agents/nist_csf/nist_csf_agent.py

from google.genai import types

from ..common.utils import (
    load_iteration_feedback,
    load_master_nist_csf_json,
    validate_nist_csf_json,
    persist_final_nist_csf_json,
)
from ..common.agent_wrappers import ProcessLlmAgent

nist_csf_agent = ProcessLlmAgent(
    name="NIST_CSF_Agent",
    description=(
        "Builds a comprehensive NIST CSF 2.0 aligned cybersecurity maturity assessment document "
        "(executive summary, 6-function / 22-category Tier 1-4 evaluations, 5-dimension scoring, "
        "observations, prioritized remediation recommendations, and phased roadmap) from extracted data, "
        "or applies review feedback on a revision pass."
    ),
    instruction_file="nist_csf/nist_csf_agent.txt",
    tools=[
        load_master_nist_csf_json,
        load_iteration_feedback,
        validate_nist_csf_json,
        persist_final_nist_csf_json,
    ],
    generate_content_config=types.GenerateContentConfig(temperature=0.2),
)
