# config.py
"""
Shared configuration for the Finance ADK agents.

Centralises three things that were previously duplicated (or missing) in each
agent module:

1. Logging            — one guarded logger factory honouring LOGLEVEL.
2. Model selection    — FINANCE_MODEL env var picks the LLM for every agent.
                        Plain names (e.g. ``gemini-2.5-flash``) use Gemini;
                        provider-prefixed names (e.g. ``anthropic/claude-sonnet-4-5``)
                        go through LiteLLM.
3. Rate-limit safety  — Gemini calls get automatic retry with exponential
                        backoff on 429/5xx (the free tier's RPM limit was the
                        main cause of the "resource exhausted" failures), and
                        per-request LLM-call budgets are exposed for the server.

All values are env-tunable so the sample can be run on the free tier or a paid
project without code changes.
"""
from __future__ import annotations

import logging
import os
from typing import Any


# -----------------------------------------------------------------------------
# Logging
# -----------------------------------------------------------------------------
def get_logger(name: str) -> logging.Logger:
    """Return a logger with a single stream handler and LOGLEVEL applied."""
    logger = logging.getLogger(name)
    lvl = os.getenv("LOGLEVEL", "WARNING").upper()
    if lvl not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        lvl = "WARNING"
    logger.setLevel(lvl)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        logger.addHandler(handler)
        logger.propagate = False
    return logger


def env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


# -----------------------------------------------------------------------------
# Model factory
# -----------------------------------------------------------------------------
DEFAULT_MODEL = "gemini-2.5-flash"


def model_name() -> str:
    return os.getenv("FINANCE_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def build_model(name: str | None = None) -> Any:
    """
    Build the model object for an LlmAgent.

    - Gemini models are wrapped in ``Gemini`` with HTTP retry options so that
      429 RESOURCE_EXHAUSTED / 503 UNAVAILABLE responses are retried with
      exponential backoff instead of failing the whole multi-agent run.
    - Names containing a provider prefix (``anthropic/…``, ``openai/…``,
      ``vertex_ai/…``) are routed through LiteLLM.
    """
    name = name or model_name()
    if "/" in name:
        from google.adk.models.lite_llm import LiteLlm

        return LiteLlm(model=name, num_retries=env_int("LLM_RETRY_ATTEMPTS", 5))

    from google.adk.models.google_llm import Gemini
    from google.genai import types

    retry = types.HttpRetryOptions(
        attempts=env_int("LLM_RETRY_ATTEMPTS", 5),
        initial_delay=env_float("LLM_RETRY_INITIAL_DELAY", 2.0),
        max_delay=env_float("LLM_RETRY_MAX_DELAY", 60.0),
        exp_base=2.0,
        jitter=1.0,
        http_status_codes=[408, 429, 500, 502, 503, 504],
    )
    return Gemini(model=name, retry_options=retry)


def generate_content_config() -> Any:
    """Conservative generation settings shared by all agents."""
    from google.genai import types

    return types.GenerateContentConfig(
        temperature=env_float("LLM_TEMPERATURE", 0.2),
        max_output_tokens=env_int("LLM_MAX_OUTPUT_TOKENS", 8192),
    )


# Hard ceiling on LLM calls per user request (stops runaway tool loops that
# previously burned through free-tier quota). Used by the REST server.
MAX_LLM_CALLS = env_int("MAX_LLM_CALLS", 40)
