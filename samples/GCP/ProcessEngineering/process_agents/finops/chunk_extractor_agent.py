# process_agents/finops/chunk_extractor_agent.py
#
# The MAP half of a map-reduce ETL extraction strategy for multi-asset FinOps
# directory imports: given ONE bounded, token-budgeted, already-wrapped chunk
# of source material (from inspect_finops_directory_assets / load_directory_context
# -> "chunks"), extracts ONLY verifiable FinOps JSON fragments supported by
# that chunk alone. Called once per chunk via AgentTool by FinOps_Import_Agent,
# which then reduces and merges all partial extractions deterministically via
# etl_merge_finops_extractions.

from ..common.agent_wrappers import ProcessLlmAgent

finops_chunk_extractor_agent = ProcessLlmAgent(
    name="FinOps_Chunk_Extractor_Agent",
    description=(
        "Extracts verifiable FinOps assessment data (metadata, cloud spend, domain metrics, "
        "capabilities, 5-Lens ratings, findings, recommendations, roadmap items, and cross-file "
        "discrepancies) from ONE CHUNK of a multi-asset directory -- never fabricating unmentioned "
        "domains. Used by FinOps_Import_Agent as the map half of map-reduce ETL for large directories."
    ),
    instruction_file="finops/chunk_extractor_agent.txt",
    tools=[],
)
