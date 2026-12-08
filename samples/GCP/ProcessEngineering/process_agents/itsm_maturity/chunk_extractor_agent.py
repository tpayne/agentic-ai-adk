# process_agents/itsm_maturity/chunk_extractor_agent.py

from ..common.agent_wrappers import ProcessLlmAgent

itsm_maturity_chunk_extractor_agent = ProcessLlmAgent(
    name="ITSM_Maturity_Chunk_Extractor_Agent",
    description=(
        "Extracts verifiable vendor-neutral ITSM maturity data (metadata, IT Ops spend, ticket "
        "volumes, domain metrics, 20-practice scores, 5-dimension ratings, findings, recommendations, "
        "roadmap items, and cross-file discrepancies) from ONE CHUNK of a multi-asset directory — "
        "never fabricating unmentioned domains. Used by ITSM_Maturity_Import_Agent as the map half "
        "of map-reduce ETL."
    ),
    instruction_file="itsm_maturity/chunk_extractor_agent.txt",
    tools=[],
)
