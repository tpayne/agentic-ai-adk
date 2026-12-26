"""Ends a model call that is never answered, and asks again.

CONFIRMED AS A REAL PRODUCTION BUG: the "timeout" in config/llm_config.hocon was
not enough. neuro-san treats a timed-out call as final and does not retry it, and
the clock behind that timeout stands still while the computer is asleep, so a run
that slept in the middle of a call stayed silent long after it.

It also asks again when Gemini reports its own reply as malformed. Such a reply
arrives as an empty message, so the agent's answer was lost without an error.
"""

import asyncio
import functools
import logging
import warnings
from typing import Any, Callable, Optional

from langchain_core.language_models.chat_models import BaseChatModel

from process_interface.long_calls import wall_clock_limit

logger = logging.getLogger("ProcessArchitect.ModelCallLimit")

MAX_ATTEMPTS = 3
_RETRY_DELAY_SECONDS = 2.0


def _connection_errors() -> tuple:
    """What a dropped connection raises. The computer waking up is a common cause."""
    errors: list = [TimeoutError, ConnectionError]
    try:
        import aiohttp
        errors.append(aiohttp.ClientConnectionError)
        errors.append(aiohttp.ClientPayloadError)
    except ImportError:
        pass
    try:
        import httpx
        errors.append(httpx.TransportError)
    except ImportError:
        pass
    return tuple(errors)


def _is_malformed(result: Any) -> bool:
    """True for an empty reply that the model itself reports as malformed."""
    generations = getattr(result, "generations", None) or []
    if not generations:
        return False
    message = getattr(generations[0], "message", None)
    info = {**(getattr(message, "response_metadata", None) or {}), **(getattr(generations[0], "generation_info", None) or {})}
    return str(info.get("finish_reason") or "").startswith("MALFORMED") and not getattr(message, "content", None) and not getattr(message, "tool_calls", None)


def install(notify: Optional[Callable[[str], None]] = None) -> None:
    """Applies to every chat model with a "timeout" in its config. `notify` shows the user why a reply takes longer."""
    original = BaseChatModel._agenerate_with_cache
    if getattr(original, "_has_call_limit", False):
        return
    retryable = _connection_errors()
    # The SDK prints this for each reason it does not know yet, in the middle of the chat.
    warnings.filterwarnings("ignore", message=".*is not a valid FinishReason")

    @functools.wraps(original)
    async def with_limit(self: Any, *args: Any, **kwargs: Any) -> Any:
        seconds = getattr(self, "timeout", None)
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds <= 0:
            return await original(self, *args, **kwargs)
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                async with wall_clock_limit(seconds):
                    result = await original(self, *args, **kwargs)
                if attempt == MAX_ATTEMPTS or not _is_malformed(result):
                    return result
                message = f"The model sent an unusable reply. Asking again (attempt {attempt + 1} of {MAX_ATTEMPTS})."
                logger.info("%s", message)
                if notify:
                    notify(message)
            except retryable as e:
                what = f"did not answer within {seconds:g} seconds" if isinstance(e, TimeoutError) else "dropped the connection"
                if attempt == MAX_ATTEMPTS:
                    raise TimeoutError(f"The model {what}, {MAX_ATTEMPTS} times in a row. Check the network connection and try again.") from e
                message = f"The model {what}. Asking again (attempt {attempt + 1} of {MAX_ATTEMPTS})."
                logger.info("%s Cause: %s: %s", message, type(e).__name__, e)
                if notify:
                    notify(message)
                await asyncio.sleep(_RETRY_DELAY_SECONDS)

    with_limit._has_call_limit = True
    BaseChatModel._agenerate_with_cache = with_limit
