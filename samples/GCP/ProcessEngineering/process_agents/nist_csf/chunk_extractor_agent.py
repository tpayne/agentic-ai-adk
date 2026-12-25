# process_agents/nist_csf/chunk_extractor_agent.py

from ..common.agent_wrappers import ProcessLlmAgent

nist_csf_chunk_extractor_agent = ProcessLlmAgent(
    name="NIST_CSF_Chunk_Extractor_Agent",
    description=(
        "Extracts verifiable NIST CSF 2.0 cybersecurity maturity data (metadata, security spend/exposure, "
        "6-function metrics, 22-category Tier 1-4 scores, 5-dimension ratings, findings, recommendations, "
        "roadmap items, and cross-file discrepancies) from ONE CHUNK of a multi-asset directory without fabrication."
    ),
    instruction_file="nist_csf/chunk_extractor_agent.txt",
    tools=[],
)
