"""Middleware that serializes tool calls emitted in the same LLM response.

LangGraph's ToolNode dispatches multiple tool calls from a single AIMessage
concurrently via asyncio.gather(). When Process_Architect_Orchestrator handles
a chained multi-stage request (e.g. "generate the backlog and project plan"),
an LLM that emits /portfolio_backlog and /project_plan_export in the same
response causes both pipelines to race on the session's pipeline lock:
whichever hits reset_loop_state second immediately fails with PipelineLockedError
(and if the downstream stage wins the lock first, it fails on a missing
upstream artifact and then releases the lock before the turn finishes --
leaving no lock to clear while repeating the exact same conflict on every retry).

Serializing tool calls with an async lock ensures each pipeline call runs to
completion (and releases its pipeline lock) before the next starts. As a
secondary safety net, if a finished tool call leaves behind a newly acquired
pipeline lock (e.g. an early-stop path where the LLM skipped
release_pipeline_lock_for_turn), that specific token is released before the
next chained stage starts, while any pre-existing lock held before the call is
left untouched.
"""

import asyncio
import logging
import threading
import weakref
from typing import Any, Awaitable, Callable

from langchain.agents.middleware import AgentMiddleware
from process_interface.run_lock import (
    peek_pipeline_lock,
    release_pipeline_lock,
    stop_pipeline_lock_heartbeat,
)

logger = logging.getLogger("ProcessArchitect.SequentialToolCallsMiddleware")


class SequentialToolCallsMiddleware(AgentMiddleware):
    """Runs tool calls from a single model response strictly one at a time."""

    def __init__(self) -> None:
        super().__init__()
        self._sync_lock = threading.Lock()
        self._loop_locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = (
            weakref.WeakKeyDictionary()
        )

    def _get_async_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        lock = self._loop_locks.get(loop)
        if lock is None:
            lock = asyncio.Lock()
            self._loop_locks[loop] = lock
        return lock

    @staticmethod
    def _release_lock_leaked_by_call(token_before: Any, tool_name: str) -> None:
        held_after = peek_pipeline_lock()
        if not held_after:
            return
        token_after = held_after.get("token")
        if token_after and token_after != token_before:
            logger.warning(
                "Tool %r finished while still holding newly acquired pipeline lock token=%s (%r) -- releasing defensively before next tool call.",
                tool_name,
                token_after,
                held_after.get("label"),
            )
            stop_pipeline_lock_heartbeat(token_after)
            release_pipeline_lock(token_after)

    @staticmethod
    def _tool_name(request: Any) -> str:
        tool_call = getattr(request, "tool_call", None)
        if isinstance(tool_call, dict):
            return str(tool_call.get("name") or "<unknown>")
        return "<unknown>"

    async def awrap_tool_call(
        self,
        request: Any,
        handler: Callable[[Any], Awaitable[Any]],
    ) -> Any:
        tool_name = self._tool_name(request)
        async with self._get_async_lock():
            held_before = peek_pipeline_lock()
            token_before = held_before.get("token") if held_before else None
            try:
                return await handler(request)
            finally:
                self._release_lock_leaked_by_call(token_before, tool_name)

    def wrap_tool_call(
        self,
        request: Any,
        handler: Callable[[Any], Any],
    ) -> Any:
        tool_name = self._tool_name(request)
        with self._sync_lock:
            held_before = peek_pipeline_lock()
            token_before = held_before.get("token") if held_before else None
            try:
                return handler(request)
            finally:
                self._release_lock_leaked_by_call(token_before, tool_name)
