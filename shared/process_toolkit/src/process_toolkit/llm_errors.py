"""Recognises "the model account has run out of credit" and says so plainly.

Providers report it in very different words, often inside a long nested error,
and agent frameworks turn it into generic advice such as "check your API key".
It is not a rate limit: waiting or retrying does not help, only adding credit.
"""

from __future__ import annotations

from typing import Any, NamedTuple, Optional, Tuple


class _Provider(NamedTuple):
    name: str
    billing_url: str
    phrases: Tuple[str, ...]


# Only phrases that mean an empty balance. "Exceeded your current quota" and a bare
# RESOURCE_EXHAUSTED are left out: Gemini uses both for rate limits that pass by themselves.
_PROVIDERS = (
    _Provider("Google Gemini", "https://aistudio.google.com/billing", ("prepayment credits are depleted", "402 resource_exhausted")),
    _Provider("OpenAI", "https://platform.openai.com/settings/organization/billing", ("insufficient_quota", "credit_balance_exhausted")),
    _Provider("Anthropic", "https://console.anthropic.com/settings/billing", ("credit balance is too low",)),
    _Provider("OpenRouter", "https://openrouter.ai/settings/credits", ("insufficient credits", "openrouter.ai/settings/credits")),
)
_HEADLINE = "OUT OF CREDIT: "


def credit_exhausted_message(error: Any) -> Optional[str]:
    """What to tell the user when `error` (an exception or its text) means the account has no credit left, else None."""
    text = str(error or "")
    if text.startswith(_HEADLINE):
        return text
    lowered = text.lower()
    for provider in _PROVIDERS:
        if any(phrase in lowered for phrase in provider.phrases):
            return (
                f"{_HEADLINE}the {provider.name} account that runs the AI model has no credit left, so this request was not completed.\n"
                f"To fix it, add credit at {provider.billing_url} and send the request again.\n"
                "Waiting or retrying without adding credit will not help. This is a billing problem, not a missing API key."
            )
    return None


def is_credit_exhausted_message(text: Any) -> bool:
    """Whether a reply is the message above."""
    return str(text or "").startswith(_HEADLINE)
