# Agentic ADK Samples
Sample code for ADK

# Status
[![Build and Test Docker Images](https://github.com/tpayne/agentic-ai-adk/actions/workflows/testbuild.yml/badge.svg)](https://github.com/tpayne/agentic-ai-adk/actions/workflows/testbuild.yml)
[![CodeQL Scan](https://github.com/tpayne/agentic-ai-adk/actions/workflows/codescanner.yaml/badge.svg)](https://github.com/tpayne/agentic-ai-adk/actions/workflows/codescanner.yaml)

# Samples

| Platform | Sample | What it does | README |
|---|---|---|---|
| **Claude** (Google ADK + Claude models via LiteLLM) | FinanceADK | Google ADK agent wired to Claude models that exposes Yahoo Finance tools (prices, beta/volatility, risk-free rate, time series) through a conversational root agent. | [README](samples/Claude/FinanceADK/README.md) |
| **GCP** (Google Agent Development Kit) | EmailProcessing | ADK agents that read, triage, and respond to emails (e.g. Gmail) using AI, demonstrating automated inbox processing. | [README](samples/GCP/EmailProcessing/README.md) |
| **GCP** (Google Agent Development Kit) | FinanceADK | ADK agent exposing Yahoo Finance tools via a root LLM agent, running on Google's own models. | [README](samples/GCP/FinanceADK/README.md) |
| **GCP** (Google Agent Development Kit) | FinanceProcessing | An alternate ADK-style Yahoo Finance agent with its own tool registry/dispatcher, schema validation, and CLI interactive/batch modes. | [README](samples/GCP/FinanceProcessing/README.md) |
| **GCP** (Google Agent Development Kit) | ProcessEngineering | Multi-agent Business Process Architect: takes a rough prompt and designs, tests, and documents a full business process or architecture design (HLD/LLD), including diagrams. | [README](samples/GCP/ProcessEngineering/README.md) |
| **MCP** ([FastMCP](https://gofastmcp.com) server + client) | ProcessToolkitServer | A standalone MCP server exposing the shared `process_toolkit` library's document/diagram/workbook generation (requirements, design, enterprise architecture, process, portfolio backlog) to any MCP client outside the GCP/neuro-san agent apps -- Streamable HTTP or stdio, optional HTTPS, per-IP rate limiting. | [README](samples/MCP/ProcessToolkitServer/README.md) |
| **Neurosan** ([neuro-san](https://github.com/cognizant-ai-lab/neuro-san) framework) | ProcessEngineering | The same Business Process Architect capability, ported to neuro-san's declarative HOCON agent networks and Python `CodedTool`s, provider-agnostic (Gemini, Anthropic, OpenAI, Bedrock, Azure OpenAI). | [README](samples/Neurosan/ProcessEngineering/README.md) |
| **WebClient** (backend-agnostic browser UI) | ProcessEngineering | A static, no-build chat UI that talks to either ProcessEngineering backend (GCP ADK or neuro-san) over their shared REST API. | [README](samples/WebClient/ProcessEngineering/README.md) |

## Trademark & Non-Affiliation Notice

This repository is an independent, MIT-licensed open-source project. Where Enterprise Architecture workflows reference general Architecture Development Method (ADM) Phase A–G concepts, they are original schemas and document-generation utilities — they do not bundle, reproduce, or distribute official Open Group specifications or templates, and generated outputs are not certified or compliant with any proprietary standard.

`TOGAF`® is a registered trademark of The Open Group; `ITIL`® is a registered trademark of PeopleCert / AXELOS Limited; `ISO`® is a registered trademark of the International Organization for Standardization. Cybersecurity maturity workflows align with U.S. Government public-domain frameworks (**U.S. DOE C2M2 v2.1** developed with CMU SEI, and **NIST CSF 2.0 / NIST CSWP 29**). This project is not affiliated with, endorsed by, sponsored by, or certified by The Open Group, PeopleCert, AXELOS Limited, ISO, U.S. DOE, CESER, CMU SEI, or NIST. All other framework names and trademarks mentioned in sample workflows (such as SAFe®, FinOps Foundation®, Yahoo Finance®) remain the property of their respective owners.

For complete Creative Commons Attribution 4.0 (CC BY 4.0) credits, third-party trademark disclaimers, and open-source dependency licensing notes, see **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)**.
