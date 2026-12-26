import pytest

from process_toolkit.llm_errors import credit_exhausted_message, is_credit_exhausted_message

GEMINI = (
    "Error calling model 'gemini-3-flash-preview' (RESOURCE_EXHAUSTED): 402 RESOURCE_EXHAUSTED. {'error': {'code': 402, 'message': "
    "'Your prepayment credits are depleted. Please go to AI Studio at https://aistudio.google.com/projects'}}"
)


@pytest.mark.parametrize("error, provider", [
    (GEMINI, "Google Gemini"),
    (Exception(GEMINI), "Google Gemini"),
    ("402 RESOURCE_EXHAUSTED. {'error': {}}", "Google Gemini"),
    ("Error code: 429 - {'error': {'code': 'insufficient_quota'}}", "OpenAI"),
    ("Your credit balance is too low to access the Anthropic API.", "Anthropic"),
    ("Insufficient credits. Add more using https://openrouter.ai/settings/credits", "OpenRouter"),
])
def test_an_empty_account_is_named_with_the_place_to_add_credit(error, provider):
    message = credit_exhausted_message(error)
    assert provider in message and "add credit at https://" in message and is_credit_exhausted_message(message)
    assert credit_exhausted_message(message) == message


@pytest.mark.parametrize("error", [
    None, "", "429 RESOURCE_EXHAUSTED. You exceeded your current quota, please retry in 4s.", "Gemini: 400 API key not valid", TimeoutError("timed out"),
])
def test_rate_limits_and_other_errors_are_not_reported_as_an_empty_account(error):
    assert credit_exhausted_message(error) is None and not is_credit_exhausted_message(error)
