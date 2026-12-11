# server.py
"""
REST + SSE streaming API for the Finance ADK agents, independent of ``adk web``.

Endpoints (all JSON unless noted)
  GET    /api/health                        liveness + model/agent info
  GET    /api/info                          agents, model, sample prompts
  POST   /api/sessions                      create a session        -> {session_id, user_id}
  GET    /api/sessions/{id}?user_id=…       conversation history
  DELETE /api/sessions/{id}?user_id=…       delete a session
  POST   /api/chat                          run one turn, return the final answer
  POST   /api/chat/stream                   run one turn, stream events (text/event-stream)
  GET    /                                  bundled web client (../webclient)

SSE event types (``event:`` line, JSON ``data:``)
  session      {session_id, user_id}
  agent        {name}                              active agent changed
  transfer     {from, to}                          router hand-off
  tool_call    {id, name, args, agent}
  tool_result  {id, name, agent, ok, error?, data?, chart?, portfolio?}
  text_delta   {agent, text}                       streamed token chunk
  message      {agent, text}                       complete text of one model message
  error        {message, code}
  done         {elapsed_ms, llm_calls, tokens}
A ``: ping`` comment is sent every PING_SECONDS so proxies (Cloud Run, nginx,
corporate HTTPS proxies) keep the connection open during long tool calls.

HTTPS: set SSL_CERTFILE and SSL_KEYFILE (see scripts/make_dev_cert.sh) or run
behind a TLS-terminating proxy / Cloud Run. Optional API key: FINANCE_API_KEY.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from google.adk.agents import BaseAgent
from google.adk.agents.run_config import RunConfig, StreamingMode, ToolThreadPoolConfig
from google.adk.runners import Runner
from google.adk.sessions import BaseSessionService, InMemorySessionService
from google.genai import types
from pydantic import BaseModel, Field

from finance_agents.config import MAX_LLM_CALLS, env_int, get_logger, model_name

logger = get_logger("finance_api")

APP_NAME = os.getenv("FINANCE_APP_NAME", "finance_agents")
PING_SECONDS = env_int("PING_SECONDS", 15)
MAX_MESSAGE_CHARS = env_int("MAX_MESSAGE_CHARS", 4000)
MAX_TOOL_DATA_CHARS = env_int("MAX_TOOL_DATA_CHARS", 60_000)
REQUEST_TIMEOUT_SECONDS = env_int("REQUEST_TIMEOUT_SECONDS", 600)
WEBCLIENT_DIR = Path(os.getenv("WEBCLIENT_DIR", Path(__file__).resolve().parent.parent / "webclient"))

SAMPLE_PROMPTS = [
    "What can you do?",
    "Get the stock price for BP from the FTSE 100",
    "What is the CAPM of CTSH when compared to the FTSE 100 for the last 5 years?",
    "What are the RSI and MACD values for Tesla (TSLA) based on the last 6 months?",
    "Chart Microsoft's closing price over the last year",
    "Calculate the Sortino ratio for TSLA over the last 3 years using a risk-free rate of 4.2%",
    "What is the correlation matrix for MSFT, XOM and V over the past 5 years?",
    "What is the Piotroski F-Score for Exxon Mobil (XOM)?",
    "Between Apple, Microsoft, Amazon, Google, Tesla and Nvidia, which has the best return for the risk over 2 years?",
    "List the constituents of the Dow Jones",
    "Build me a diversified portfolio from the FTSE 100",
    "Recommend a portfolio from the NASDAQ-100 using 3 years of data",
]


# -----------------------------------------------------------------------------
# Models
# -----------------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    session_id: Optional[str] = None
    user_id: str = Field(default="web_user", max_length=128)


class SessionCreate(BaseModel):
    user_id: str = Field(default="web_user", max_length=128)
    session_id: Optional[str] = Field(default=None, max_length=128)


# -----------------------------------------------------------------------------
# Event translation (ADK Event -> client events)
# -----------------------------------------------------------------------------
def _clip(obj: Any, limit: int = MAX_TOOL_DATA_CHARS) -> Any:
    """Return obj unless its JSON is larger than limit, in which case a preview string."""
    try:
        s = json.dumps(obj, default=str)
    except Exception:
        s = str(obj)
    if len(s) <= limit:
        return obj
    return {"truncated": True, "preview": s[: min(limit, 2000)] + "…", "size_chars": len(s)}


# Client-facing error messages are FIXED strings per category. Exception text
# and provider error bodies can contain stack details, request ids, key
# fragments or internal paths, so they are only written to the server log,
# tagged with a short reference id that the client can quote.
_PUBLIC_ERRORS: Dict[str, str] = {
    "llm_call_limit": (f"This request needed more than {MAX_LLM_CALLS} model calls and was stopped. "
                       "Try a narrower question (fewer symbols or a single metric)."),
    "rate_limited": ("The model provider's rate limit or quota was hit (retries were exhausted). "
                     "Wait a minute and try again, use a paid key, or set FINANCE_MODEL to another model."),
    "auth": ("The model provider rejected the server's credentials. Check GOOGLE_API_KEY "
             "(or the provider key for FINANCE_MODEL) on the server."),
    "timeout": f"The request exceeded {REQUEST_TIMEOUT_SECONDS}s.",
    "model_error": "The model returned an error for this request. Please try again.",
    "internal": "An internal error occurred while processing this request.",
}


def _classify_error(name: str, msg: str, code: Any) -> str:
    if name == "LlmCallsLimitExceededError":
        return "llm_call_limit"
    scode = str(code or "")
    if scode == "429" or "RESOURCE_EXHAUSTED" in msg or "RESOURCE_EXHAUSTED" in scode \
            or "429" in msg or "RateLimit" in name:
        return "rate_limited"
    if scode in ("401", "403") or "API key" in msg or "PERMISSION_DENIED" in msg \
            or "PERMISSION_DENIED" in scode or "UNAUTHENTICATED" in scode:
        return "auth"
    if name == "TimeoutError":
        return "timeout"
    return "internal"


def _public_error(category: str) -> Dict[str, str]:
    """Build the client payload: category, fixed message and a log reference id."""
    ref = uuid.uuid4().hex[:8]
    return {"code": category, "message": f"{_PUBLIC_ERRORS[category]} (ref {ref})", "ref": ref}


def _friendly_error(exc: BaseException) -> Dict[str, str]:
    """Map an exception to a safe client payload and log the details server-side."""
    if isinstance(exc, asyncio.TimeoutError):
        category = "timeout"
    else:
        category = _classify_error(type(exc).__name__, str(exc), getattr(exc, "code", None))
    payload = _public_error(category)
    logger.error("Request failed [ref %s, %s]: %s: %s", payload["ref"], category,
                 type(exc).__name__, exc, exc_info=exc)
    return payload


class TurnTranslator:
    """Stateful translation of one turn's ADK events into client events."""

    def __init__(self) -> None:
        self.current_agent: Optional[str] = None
        self.llm_calls = 0
        self.tokens = 0
        self.final_text: List[str] = []
        self.final_agent: Optional[str] = None
        self.tool_names: Dict[str, str] = {}
        self.pending_error: Optional[Dict[str, str]] = None

    def translate(self, event) -> List[tuple[str, Dict[str, Any]]]:
        out: List[tuple[str, Dict[str, Any]]] = []
        author = event.author or "unknown"
        if author != "user" and author != self.current_agent:
            self.current_agent = author
            out.append(("agent", {"name": author}))

        if getattr(event, "error_code", None) and not (event.content and event.content.parts):
            # Held back: ADK usually raises right after an error event, and the
            # raised exception gives a friendlier message. Flushed by run_turn
            # only if no exception follows.
            category = _classify_error("", event.error_message or "", event.error_code)
            if category == "internal":
                category = "model_error"
            self.pending_error = _public_error(category)
            logger.error("Model error event [ref %s]: %s: %s", self.pending_error["ref"],
                         event.error_code, event.error_message)
            return out

        parts = (event.content.parts if event.content and event.content.parts else [])
        if event.partial:
            text = "".join(p.text for p in parts if p.text and not getattr(p, "thought", False))
            if text:
                out.append(("text_delta", {"agent": author, "text": text}))
            return out

        if author != "user" and event.content and event.content.role == "model":
            self.llm_calls += 1  # one completed (non-partial) model response
        if event.usage_metadata:
            self.tokens += event.usage_metadata.total_token_count or 0

        for fc in event.get_function_calls():
            if fc.name == "transfer_to_agent":
                target = (fc.args or {}).get("agent_name")
                out.append(("transfer", {"from": author, "to": target}))
                continue
            self.tool_names[fc.id or fc.name] = fc.name
            out.append(("tool_call", {"id": fc.id, "name": fc.name, "args": _clip(fc.args or {}, 4000),
                                      "agent": author}))

        for fr in event.get_function_responses():
            if fr.name == "transfer_to_agent":
                continue
            resp = fr.response or {}
            payload: Dict[str, Any] = {"id": fr.id, "name": fr.name, "agent": author,
                                       "ok": not (isinstance(resp, dict) and "error" in resp)}
            if isinstance(resp, dict) and "error" in resp:
                payload["error"] = str(resp["error"])
            if fr.name == "generate_time_series_chart_data" and isinstance(resp, dict) and resp.get("data_points"):
                payload["chart"] = {"title": resp.get("title"), "metric": resp.get("metric"),
                                    "symbol": resp.get("symbol"), "points": resp["data_points"]}
            elif fr.name == "build_index_portfolio" and isinstance(resp, dict) and resp.get("portfolio"):
                payload["portfolio"] = resp
            else:
                payload["data"] = _clip(resp)
            out.append(("tool_result", payload))

        text = "".join(p.text for p in parts if p.text and not getattr(p, "thought", False))
        if text and author != "user":
            out.append(("message", {"agent": author, "text": text}))
            if not event.get_function_calls():
                self.final_text.append(text)
                self.final_agent = author
        return out


def sse(event: str, data: Dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n".encode()


# -----------------------------------------------------------------------------
# App factory
# -----------------------------------------------------------------------------
def create_app(agent: Optional[BaseAgent] = None,
               session_service: Optional[BaseSessionService] = None) -> FastAPI:
    if agent is None:
        from finance_agents.agent import root_agent as agent  # noqa: N813
    session_service = session_service or InMemorySessionService()
    runner = Runner(app_name=APP_NAME, agent=agent, session_service=session_service)
    # Keyed by (user_id, session_id); entries are removed when a turn ends so the
    # map cannot grow without bound.
    session_locks: Dict[tuple[str, str], asyncio.Lock] = {}
    # All tools are synchronous (yfinance, Wikipedia, portfolio build). Without
    # a pool ADK runs them ON the event loop, which froze every other stream,
    # the keep-alive pings, /api/health and the request timeout while e.g. an
    # S&P 500 portfolio was being built.
    tool_pool = ToolThreadPoolConfig(max_workers=env_int("TOOL_THREAD_POOL_SIZE", 8))
    run_slots = asyncio.Semaphore(env_int("MAX_CONCURRENT_RUNS", 8))

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        close = getattr(runner, "close", None)
        if close:
            try:
                await close()
            except Exception:  # pragma: no cover
                pass

    app = FastAPI(title="Finance ADK API", version="2.0.0", lifespan=lifespan)
    app.state.session_locks = session_locks  # exposed for tests/diagnostics
    origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"],
                           allow_headers=["*"], allow_credentials=False)

    api_key = os.getenv("FINANCE_API_KEY")

    async def require_key(request: Request) -> None:
        if not api_key:
            return
        supplied = request.headers.get("x-api-key") or ""
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            supplied = supplied or auth[7:]
        if not hmac.compare_digest(supplied.encode(), api_key.encode()):
            raise HTTPException(status_code=401, detail="Missing or invalid API key")

    async def _ensure_session(user_id: str, session_id: Optional[str]) -> str:
        if session_id:
            s = await session_service.get_session(app_name=APP_NAME, user_id=user_id, session_id=session_id)
            if s:
                return s.id
        s = await session_service.create_session(app_name=APP_NAME, user_id=user_id,
                                                 session_id=session_id or uuid.uuid4().hex)
        return s.id

    def _validate(req: ChatRequest) -> str:
        msg = req.message.strip()
        if not msg:
            raise HTTPException(status_code=422, detail="Empty message")
        if len(msg) > MAX_MESSAGE_CHARS:
            raise HTTPException(status_code=413, detail=f"Message longer than {MAX_MESSAGE_CHARS} characters")
        return msg

    async def run_turn(user_id: str, session_id: str, message: str) -> AsyncIterator[tuple[str, Dict[str, Any]]]:
        """Run one user turn and yield translated events. Serialised per session."""
        key = (user_id, session_id)
        lock = session_locks.setdefault(key, asyncio.Lock())
        if lock.locked():
            yield ("error", {"code": "busy", "message": "This session is already processing a message."})
            return
        try:
            async for item in _run_locked(lock, user_id, session_id, message):
                yield item
        finally:
            # Busy requests return immediately rather than waiting, so once the
            # owner releases the lock nobody else holds a reference to it.
            if not lock.locked() and session_locks.get(key) is lock:
                session_locks.pop(key, None)

    async def _run_locked(lock: asyncio.Lock, user_id: str, session_id: str, message: str
                          ) -> AsyncIterator[tuple[str, Dict[str, Any]]]:
        async with lock, run_slots:
            tr = TurnTranslator()
            started = time.monotonic()
            run_config = RunConfig(streaming_mode=StreamingMode.SSE, max_llm_calls=MAX_LLM_CALLS,
                                   tool_thread_pool_config=tool_pool)
            content = types.Content(role="user", parts=[types.Part(text=message)])
            try:
                async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
                    async for ev in runner.run_async(user_id=user_id, session_id=session_id,
                                                     new_message=content, run_config=run_config):
                        for item in tr.translate(ev):
                            yield item
                if tr.pending_error:
                    yield ("error", tr.pending_error)
            except Exception as e:  # logged server-side with a ref; client gets a fixed message
                yield ("error", _friendly_error(e))
            yield ("done", {"elapsed_ms": int((time.monotonic() - started) * 1000),
                            "llm_calls": tr.llm_calls, "tokens": tr.tokens,
                            "final_agent": tr.final_agent, "final_text": "\n\n".join(tr.final_text)})

    # ------------------------------------------------------------------ routes
    @app.get("/api/health")
    async def health():
        return {"status": "ok", "model": model_name(), "root_agent": agent.name}

    @app.get("/api/info", dependencies=[Depends(require_key)])
    async def info():
        return {"model": model_name(), "root_agent": agent.name,
                "agents": [{"name": a.name, "description": a.description} for a in [agent, *agent.sub_agents]],
                "sample_prompts": SAMPLE_PROMPTS, "max_llm_calls": MAX_LLM_CALLS,
                "auth_required": bool(api_key)}

    @app.post("/api/sessions", dependencies=[Depends(require_key)])
    async def create_session(body: SessionCreate):
        sid = await _ensure_session(body.user_id, body.session_id)
        return {"session_id": sid, "user_id": body.user_id}

    @app.get("/api/sessions/{session_id}", dependencies=[Depends(require_key)])
    async def get_session(session_id: str, user_id: str = "web_user"):
        s = await session_service.get_session(app_name=APP_NAME, user_id=user_id, session_id=session_id)
        if not s:
            raise HTTPException(status_code=404, detail="Session not found")
        messages = []
        for ev in s.events:
            if ev.partial or not ev.content or not ev.content.parts:
                continue
            text = "".join(p.text for p in ev.content.parts if p.text and not getattr(p, "thought", False))
            if text:
                messages.append({"role": "user" if ev.author == "user" else "assistant",
                                 "agent": ev.author, "text": text, "timestamp": ev.timestamp})
        return {"session_id": s.id, "user_id": user_id, "messages": messages}

    @app.delete("/api/sessions/{session_id}", dependencies=[Depends(require_key)])
    async def delete_session(session_id: str, user_id: str = "web_user"):
        await session_service.delete_session(app_name=APP_NAME, user_id=user_id, session_id=session_id)
        # The lock entry (if a turn is in flight) is left alone; run_turn
        # removes it when that turn finishes.
        return {"deleted": session_id}

    @app.post("/api/chat", dependencies=[Depends(require_key)])
    async def chat(req: ChatRequest):
        msg = _validate(req)
        sid = await _ensure_session(req.user_id, req.session_id)
        tools: List[Dict[str, Any]] = []
        errors: List[Dict[str, Any]] = []
        done: Dict[str, Any] = {}
        async for kind, data in run_turn(req.user_id, sid, msg):
            if kind == "tool_call":
                tools.append({"name": data["name"], "args": data["args"], "agent": data["agent"]})
            elif kind == "error":
                errors.append(data)
            elif kind == "done":
                done = data
        status = 200
        if errors and not done.get("final_text"):
            status = 429 if errors[0]["code"] == "rate_limited" else (409 if errors[0]["code"] == "busy" else 502)
        return JSONResponse(status_code=status, content={
            "session_id": sid, "user_id": req.user_id, "reply": done.get("final_text", ""),
            "agent": done.get("final_agent"), "tool_calls": tools, "errors": errors,
            "stats": {k: done.get(k) for k in ("elapsed_ms", "llm_calls", "tokens")},
        })

    @app.post("/api/chat/stream", dependencies=[Depends(require_key)])
    async def chat_stream(req: ChatRequest, request: Request):
        msg = _validate(req)
        sid = await _ensure_session(req.user_id, req.session_id)

        async def gen() -> AsyncIterator[bytes]:
            yield sse("session", {"session_id": sid, "user_id": req.user_id})
            queue: asyncio.Queue = asyncio.Queue()

            async def produce():
                try:
                    async for item in run_turn(req.user_id, sid, msg):
                        await queue.put(item)
                finally:
                    await queue.put(None)

            task = asyncio.create_task(produce())
            try:
                while True:
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=PING_SECONDS)
                    except asyncio.TimeoutError:
                        if await request.is_disconnected():
                            break
                        yield b": ping\n\n"
                        continue
                    if item is None:
                        break
                    yield sse(*item)
            finally:
                if not task.done():
                    task.cancel()

        return StreamingResponse(gen(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",  # disable nginx buffering
            "Connection": "keep-alive",
        })

    # ------------------------------------------------------------ web client
    if WEBCLIENT_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=WEBCLIENT_DIR), name="static")

        @app.get("/", include_in_schema=False)
        async def index():
            return FileResponse(WEBCLIENT_DIR / "index.html")

    return app


def main() -> None:  # pragma: no cover
    import uvicorn

    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8080"))
    certfile, keyfile = os.getenv("SSL_CERTFILE"), os.getenv("SSL_KEYFILE")
    scheme = "https" if certfile and keyfile else "http"
    print(f"Finance ADK API on {scheme}://{host}:{port}  (model: {model_name()})")
    if host not in ("127.0.0.1", "localhost", "::1") and not os.getenv("FINANCE_API_KEY"):
        print("WARNING: listening on a non-loopback address without FINANCE_API_KEY. Anyone who can reach "
              "this port can use your model quota. Set FINANCE_API_KEY (or put an authenticating proxy in front).")
    uvicorn.run(create_app(), host=host, port=port, ssl_certfile=certfile, ssl_keyfile=keyfile,
                log_level=os.getenv("UVICORN_LOG_LEVEL", "info"), timeout_keep_alive=75)


if __name__ == "__main__":  # pragma: no cover
    main()
