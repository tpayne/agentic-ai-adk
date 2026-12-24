# process_agents/c2m2/chunk_extractor_agent.py

from ..common.agent_wrappers import ProcessLlmAgent

c2m2_chunk_extractor_agent = ProcessLlmAgent(
    name="C2M2_Chunk_Extractor_Agent",
    description=(
        "Extracts verifiable C2M2 v2.1 cybersecurity maturity data (metadata, security spend/exposure, "
        "10-domain metrics, 43-objective MIL0-MIL3 scores, 5-dimension ratings, findings, recommendations, "
        "roadmap items, and cross-file discrepancies) from ONE CHUNK of a multi-asset directory without fabrication."
    ),
    instruction_file="c2m2/chunk_extractor_agent.txt",
    tools=[],
)
