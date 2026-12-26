import asyncio

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from coded_tools.common import model_call_limit


class _Model(FakeListChatModel):
    timeout: float | None = None
    fail_first: int = 0
    error: object = None

    async def _agenerate(self, *args, **kwargs):
        _CALLS.append(1)
        if len(_CALLS) <= self.fail_first:
            if self.error:
                raise self.error
            await asyncio.sleep(30)
        return self._generate(*args[:1])


_CALLS: list = []


@pytest.fixture(autouse=True)
def _installed(monkeypatch):
    from langchain_core.language_models.chat_models import BaseChatModel

    _CALLS.clear()
    current = BaseChatModel._agenerate_with_cache
    monkeypatch.setattr(BaseChatModel, "_agenerate_with_cache", getattr(current, "__wrapped__", current))
    monkeypatch.setattr(model_call_limit, "_RETRY_DELAY_SECONDS", 0)
    told: list = []
    model_call_limit.install(told.append)
    return told


@pytest.mark.parametrize("error", [None, ConnectionResetError("gone")])
def test_a_call_that_is_never_answered_or_dropped_is_made_again(_installed, error):
    model = _Model(responses=["ok"], timeout=0.05, fail_first=1, error=error)
    assert asyncio.run(model.ainvoke("hi")).content == "ok"
    assert len(_CALLS) == 2 and len(_installed) == 1 and "Asking again (attempt 2 of 3)" in _installed[0]


def test_it_gives_up_with_a_clear_message(_installed):
    with pytest.raises(TimeoutError, match="did not answer within 0.05 seconds, 3 times in a row"):
        asyncio.run(_Model(responses=["ok"], timeout=0.05, fail_first=9).ainvoke("hi"))
    assert len(_CALLS) == 3


def test_other_errors_and_models_without_a_timeout_are_left_alone(_installed):
    with pytest.raises(ValueError):
        asyncio.run(_Model(responses=["ok"], timeout=5, fail_first=1, error=ValueError("bad")).ainvoke("hi"))
    _CALLS.clear()
    assert asyncio.run(_Model(responses=["ok"]).ainvoke("hi")).content == "ok"
    assert len(_CALLS) == 1 and _installed == []


@pytest.mark.parametrize("bad, calls, text", [(1, 2, "ok"), (9, 3, "")])
def test_a_malformed_reply_is_asked_for_again(_installed, bad, calls, text):
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, ChatResult

    class _Malformed(_Model):
        async def _agenerate(self, *args, **kwargs):
            _CALLS.append(1)
            if len(_CALLS) <= bad:
                return ChatResult(generations=[ChatGeneration(message=AIMessage(content=""), generation_info={"finish_reason": "MALFORMED_RESPONSE"})])
            return self._generate(*args[:1])

    assert asyncio.run(_Malformed(responses=["ok"], timeout=5).ainvoke("hi")).content == text
    assert len(_CALLS) == calls and "unusable reply" in _installed[0]
