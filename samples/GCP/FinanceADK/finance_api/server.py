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
  GET    /api/markets/options               trend frequencies/indicators/trackers, indices, risk levels
  POST   /api/trends                        indicator trend report (no LLM involved)
  GET    /api/symbols/search?q=…            tickers matching a symbol or company name (autocomplete)
  GET    /api/symbols/validate?symbols=A,B  is each symbol real, and the company's name
  GET    /api/news?symbols=A,B&limit=5      recent headlines + summary + sentiment (no LLM involved)
  GET    /api/company?symbols=A,B           company snapshot: profile, valuation, 52-week range, analysts
  POST   /api/portfolio/analyse             analyse YOUR holdings (symbols + weights) vs an index
  POST   /api/portfolio/recommend           risk-profile portfolio for an index (no LLM involved)
  POST   /api/portfolio/report.pptx         executive-summary PowerPoint for the same request
  GET    /                                  the web client (static files from
                                            samples/WebClient/FinanceADK/public, or --webclient-dir),
                                            hosted by this server; --no-webclient serves the API only

Run:  uv run python -m finance_api [--host HOST] [--port PORT] [--certfile F --keyfile F] ...
      (uv run python -m finance_api --help lists every option)

SSE event types (``event:`` line, JSON ``data:``)
  session      {session_id, user_id, model}
  agent        {name}                              active agent changed
  transfer     {from, to}                          router hand-off
  tool_call    {id, name, args, agent}
  tool_result  {id, name, agent, ok, error?, data?, chart?, portfolio?, risk_portfolio?, news?, company?}
  text_delta   {agent, text}                       streamed token chunk
  message      {agent, text}                       complete text of one model message
  error        {code, message, ref?}             ref matches the server log line
  done         {model, elapsed_ms, llm_calls, tokens, final_agent, final_text}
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
from pathlib import Path
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
from contextlib import asynccontextmanager
from typing import Annotated, Any, AsyncIterator, Callable, Dict, List, Optional, Union

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from google.adk.agents import BaseAgent
from google.adk.agents.run_config import RunConfig, StreamingMode, ToolThreadPoolConfig
from google.adk.runners import Runner
from google.adk.sessions import BaseSessionService, InMemorySessionService
from google.genai import types
from pydantic import BaseModel, Field

from finance_agents import company, news, report_pptx, symbol_search, trends
from finance_agents.portfolio_analysis import analyse_portfolio, parse_holdings
from finance_agents.config import MAX_LLM_CALLS, available_models, env_int, get_logger, is_litellm, model_name
from finance_agents.index_symbols import INDEXES
from finance_agents.market_data import json_safe
from finance_agents.portfolio_agent import RISK_PROFILES, recommend_portfolio

logger = get_logger("finance_api")

APP_NAME = os.getenv("FINANCE_APP_NAME", "finance_agents")
PING_SECONDS = env_int("PING_SECONDS", 15)
MAX_MESSAGE_CHARS = env_int("MAX_MESSAGE_CHARS", 4000)
MAX_TOOL_DATA_CHARS = env_int("MAX_TOOL_DATA_CHARS", 60_000)
REQUEST_TIMEOUT_SECONDS = env_int("REQUEST_TIMEOUT_SECONDS", 600)
# The web client this server hosts: samples/WebClient/FinanceADK/public (index.html + JS/CSS),
# the same layout as samples/WebClient/ProcessEngineering. WEBCLIENT_DIR / --webclient-dir override it.
def _default_webclient_dir() -> Path:
    """samples/WebClient/FinanceADK/public in a repo checkout. Outside one (e.g. the Docker image,
    where this file is /app/finance_api/server.py) there is no such folder; WEBCLIENT_DIR says where."""
    parents = Path(__file__).resolve().parents
    return (parents[3] if len(parents) > 3 else parents[-1]) / "WebClient" / "FinanceADK" / "public"


DEFAULT_WEBCLIENT_DIR = _default_webclient_dir()
# Pages on these origins may call the API when CORS_ORIGINS is not set: a copy of the web
# client served locally from another port (e.g. python3 -m http.server 5500). No cookies
# are involved (allow_credentials=False); FINANCE_API_KEY still gates every call.
LOCAL_ORIGIN_REGEX = r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$"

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
    "Suggest a low-risk, stable portfolio from the FTSE 100",
    "Show monthly RSI and MACD trends for AAPL, MSFT and the S&P 500 (^GSPC)",
]


# -----------------------------------------------------------------------------
# Models
# -----------------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    session_id: Optional[str] = Field(default=None, max_length=128)
    user_id: str = Field(default="web_user", max_length=128)
    # One of /api/info "models" (FINANCE_MODELS): every agent then uses it. Omitted, or the
    # default model's name, = the configured per-agent models (FINANCE_MODEL_<ROLE>).
    model: Optional[str] = Field(default=None, max_length=200)


class TrendRequest(BaseModel):
    symbols: List[str] = Field(..., min_length=1, max_length=8)
    frequency: str = Field(default="monthly", max_length=20)
    indicators: Optional[List[str]] = Field(default=None, max_length=20)
    periods: Optional[int] = Field(default=None, ge=2, le=250)
    benchmark: Optional[str] = Field(default=None, max_length=16)


class PortfolioRequest(BaseModel):
    index: str = Field(..., max_length=40)
    risk_level: str = Field(default="medium", max_length=20)
    period: str = Field(default="2y", max_length=8)
    holdings: int = Field(default=12, ge=5, le=25)
    include_fundamentals: bool = True
    # Percent, e.g. 4.5. Lets a chat result (where the user named a rate) be rebuilt identically.
    risk_free_rate_percent: Optional[float] = Field(default=None, ge=-5, le=25)


class AnalyseRequest(BaseModel):
    # "AAPL 40, MSFT 30, KO 30", {"AAPL": 40, ...} or [{"symbol": "AAPL", "weight": 40}, ...]
    # (also a list of bare symbols, for equal weights)
    holdings: Union[Annotated[str, Field(max_length=2000)],
                    Annotated[Dict[str, float], Field(max_length=30)],
                    Annotated[List[Union[Dict[str, Any], str]], Field(max_length=30)]]
    benchmark: str = Field(default="auto", max_length=40)
    period: str = Field(default="2y", max_length=8)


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
    "auth": ("The model provider rejected or is missing the server's credentials. Check the "
             "provider's key on the server: GOOGLE_API_KEY for Gemini, or e.g. ANTHROPIC_API_KEY / "
             "OPENAI_API_KEY for LiteLLM models."),
    "model_unavailable": ("The configured model isn't available from its provider (retired, renamed or not "
                          "enabled for this key). Set FINANCE_MODEL (or the FINANCE_MODEL_<AGENT> override) on "
                          "the server to a current model and restart it."),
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
    low = msg.lower()
    if scode in ("401", "403") or "PERMISSION_DENIED" in msg or "PERMISSION_DENIED" in scode \
            or "UNAUTHENTICATED" in scode or "Authentication" in name \
            or any(k in low for k in ("api key", "api_key", "missing credentials", "invalid x-api-key",
                                      "unauthorized", "incorrect api key")):
        # Gemini ("API key not valid") and LiteLLM providers ("Missing credentials …
        # OPENAI_API_KEY", AuthenticationError, 401) all land here.
        return "auth"
    if scode == "404" or "NOT_FOUND" in msg or "NOT_FOUND" in scode or "NotFoundError" in name \
            or ("model" in low and any(k in low for k in ("not found", "no longer available",
                                                          "does not exist", "is not supported"))):
        # Gemini: 404 NOT_FOUND "models/<x> is no longer available"; LiteLLM: NotFoundError.
        return "model_unavailable"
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
        code = getattr(exc, "code", None) or getattr(exc, "status_code", None)   # Gemini / LiteLLM
        category = _classify_error(type(exc).__name__, str(exc), code)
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
            elif fr.name in ("recommend_portfolio", "analyse_portfolio") and isinstance(resp, dict) \
                    and resp.get("holdings"):
                payload["risk_portfolio"] = resp
            elif fr.name == "get_stock_news" and isinstance(resp, dict) and resp.get("results"):
                payload["news"] = resp
            elif fr.name == "get_company_snapshot" and isinstance(resp, dict) and resp.get("results"):
                payload["company"] = resp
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
class _NoCacheStaticFiles(StaticFiles):
    """The web client's files with ``Cache-Control: no-cache``.

    Without it browsers (Safari especially) may reuse a stale styles.css / *.js after an
    update while fetching the new index.html, which mixes old and new client code. no-cache
    still lets them keep a copy; they just revalidate it (ETag -> 304) on every load."""

    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


def create_app(agent: Optional[BaseAgent] = None,
               session_service: Optional[BaseSessionService] = None,
               agent_factory: Optional[Callable[[str], BaseAgent]] = None,
               webclient_dir: Optional[str | Path] = None) -> FastAPI:
    """
    ``webclient_dir``: folder of the web client this server hosts at ``/`` (default
    WEBCLIENT_DIR or samples/WebClient/FinanceADK/public). Pass "" to serve the API only.

    ``agent`` serves the default model. Every other model in FINANCE_MODELS gets its own
    agent tree from ``agent_factory`` (default: finance_agents.agent.build_agent_tree),
    built on first use. All runners share one session service and app name, so a
    conversation keeps its history if the client switches model, and conversations on
    different models run at the same time.
    """
    if agent is None:
        from finance_agents.agent import root_agent as agent  # noqa: N813
    if agent_factory is None:
        from finance_agents.agent import build_agent_tree as agent_factory  # noqa: N813
    session_service = session_service or InMemorySessionService()
    default_model = model_name()
    models = available_models()
    runner = Runner(app_name=APP_NAME, agent=agent, session_service=session_service)
    runners: Dict[str, Runner] = {default_model: runner}

    def runner_for(model: Optional[str]) -> Runner:
        name = (model or "").strip() or default_model
        if name not in models:
            raise HTTPException(status_code=400, detail=f"Unknown model. Available: {', '.join(models)}.")
        if name not in runners:   # first use: build that model's agent tree
            runners[name] = Runner(app_name=APP_NAME, agent=agent_factory(name), session_service=session_service)
            logger.info("Built agent tree for model %s", name)
        return runners[name]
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
        pool = getattr(_app.state, "data_pool", None)
        if pool is not None:   # don't let a hung market-data call block shutdown
            pool.shutdown(wait=False, cancel_futures=True)
        for r in list(runners.values()):
            close = getattr(r, "close", None)
            if close:
                try:
                    await close()
                except Exception:  # pragma: no cover
                    pass

    app = FastAPI(title="Finance ADK API", version="2.0.0", lifespan=lifespan)
    app.state.session_locks = session_locks  # exposed for tests/diagnostics
    # The web client hosted at / is same-origin and needs no CORS. A copy of it served
    # from somewhere else (samples/WebClient/FinanceADK/public on any static server) does:
    # local origins are allowed by default, others via CORS_ORIGINS (comma-separated, or "*").
    origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_origin_regex=None if origins else LOCAL_ORIGIN_REGEX,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-API-Key", "Authorization"],
        expose_headers=["Content-Disposition"],      # lets the client name the PowerPoint download
        allow_credentials=False,                      # auth is a header, never cookies
        max_age=600,
    )

    api_key = os.getenv("FINANCE_API_KEY")
    # Without an API key, only answer requests addressed to this machine by a local name, so
    # a web page can't reach the server through DNS rebinding. ALLOWED_HOSTS widens it (e.g. a
    # LAN address for a phone, or "*"); on Cloud Run (K_SERVICE set) any host is accepted.
    hosts = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()]
    if not hosts and not api_key and not os.getenv("K_SERVICE"):
        hosts = ["localhost", "127.0.0.1", "[::1]", "::1", "*.localhost"]
    if hosts and "*" not in hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    async def require_key(request: Request) -> None:
        if not api_key:
            return
        supplied = request.headers.get("x-api-key") or ""
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            supplied = supplied or auth[7:]
        if not hmac.compare_digest(supplied.encode(), api_key.encode()):
            raise HTTPException(status_code=401, detail="Missing or invalid API key")

    # In-memory sessions keep every event, so cap how many are kept: the least recently used
    # are dropped beyond MAX_SESSIONS. Any other session service is left alone.
    max_sessions = env_int("MAX_SESSIONS", 200)
    recent: "OrderedDict[tuple, None]" = OrderedDict()
    app.state.recent_sessions = recent

    async def _touch(user_id: str, sid: str) -> None:
        if not isinstance(session_service, InMemorySessionService):
            return
        recent[(user_id, sid)] = None
        recent.move_to_end((user_id, sid))
        excess = len(recent) - max_sessions
        if excess <= 0:
            return
        # Oldest first, skipping sessions mid-turn (they stay tracked and go on a later call) and
        # the one just used.
        victims = [k for k in recent if k != (user_id, sid)
                   and not ((lk := session_locks.get(k)) and lk.locked())][:excess]
        for old_user, old_sid in victims:
            recent.pop((old_user, old_sid), None)
            try:
                await session_service.delete_session(app_name=APP_NAME, user_id=old_user, session_id=old_sid)
            except Exception:  # pragma: no cover - already gone
                pass

    async def _ensure_session(user_id: str, session_id: Optional[str]) -> str:
        if session_id:
            s = await session_service.get_session(app_name=APP_NAME, user_id=user_id, session_id=session_id)
            if s:
                await _touch(user_id, s.id)
                return s.id
        s = await session_service.create_session(app_name=APP_NAME, user_id=user_id,
                                                 session_id=session_id or uuid.uuid4().hex)
        await _touch(user_id, s.id)
        return s.id

    def _validate(req: ChatRequest) -> str:
        msg = req.message.strip()
        if not msg:
            raise HTTPException(status_code=422, detail="Empty message")
        if len(msg) > MAX_MESSAGE_CHARS:
            raise HTTPException(status_code=413, detail=f"Message longer than {MAX_MESSAGE_CHARS} characters")
        return msg

    async def run_turn(user_id: str, session_id: str, message: str, run: Optional[Runner] = None,
                       model: Optional[str] = None) -> AsyncIterator[tuple[str, Dict[str, Any]]]:
        """Run one user turn and yield translated events. Serialised per session."""
        key = (user_id, session_id)
        lock = session_locks.setdefault(key, asyncio.Lock())
        if lock.locked():
            yield ("error", {"code": "busy", "message": "This session is already processing a message."})
            return
        try:
            async for item in _run_locked(lock, user_id, session_id, message, run or runner,
                                          model or default_model):
                yield item
        finally:
            # Busy requests return immediately rather than waiting, so once the
            # owner releases the lock nobody else holds a reference to it.
            if not lock.locked() and session_locks.get(key) is lock:
                session_locks.pop(key, None)

    async def _run_locked(lock: asyncio.Lock, user_id: str, session_id: str, message: str,
                          run: Runner, model: str) -> AsyncIterator[tuple[str, Dict[str, Any]]]:
        async with lock, run_slots:
            tr = TurnTranslator()
            started = time.monotonic()
            run_config = RunConfig(streaming_mode=StreamingMode.SSE, max_llm_calls=MAX_LLM_CALLS,
                                   tool_thread_pool_config=tool_pool)
            content = types.Content(role="user", parts=[types.Part(text=message)])
            try:
                async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
                    async for ev in run.run_async(user_id=user_id, session_id=session_id,
                                                     new_message=content, run_config=run_config):
                        for item in tr.translate(ev):
                            yield item
                if tr.pending_error:
                    yield ("error", tr.pending_error)
            except Exception as e:  # logged server-side with a ref; client gets a fixed message
                yield ("error", _friendly_error(e))
            yield ("done", {"model": model, "elapsed_ms": int((time.monotonic() - started) * 1000),
                            "llm_calls": tr.llm_calls, "tokens": tr.tokens,
                            "final_agent": tr.final_agent, "final_text": "\n\n".join(tr.final_text)})

    # ------------------------------------------------------------------ routes
    @app.get("/api/health")
    async def health():
        return {"status": "ok", "model": model_name(), "root_agent": agent.name}

    @app.get("/api/info", dependencies=[Depends(require_key)])
    async def info():
        from finance_agents.agent import agent_models
        return {"model": default_model, "root_agent": agent.name,
                # Models a conversation may use (FINANCE_MODELS); "agents" maps each
                # agent to its model when the default is used (FINANCE_MODEL_<ROLE>).
                "models": [{"name": m, "default": m == default_model,
                            "provider": m.split("/", 1)[0] if is_litellm(m) else "gemini"} for m in models],
                "agent_models": agent_models(agent),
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
        run = runner_for(req.model)
        sid = await _ensure_session(req.user_id, req.session_id)
        tools: List[Dict[str, Any]] = []
        errors: List[Dict[str, Any]] = []
        done: Dict[str, Any] = {}
        async for kind, data in run_turn(req.user_id, sid, msg, run, req.model):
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
            "agent": done.get("final_agent"), "model": done.get("model"), "tool_calls": tools, "errors": errors,
            "stats": {k: done.get(k) for k in ("elapsed_ms", "llm_calls", "tokens")},
        })

    @app.post("/api/chat/stream", dependencies=[Depends(require_key)])
    async def chat_stream(req: ChatRequest, request: Request):
        msg = _validate(req)
        run = runner_for(req.model)
        sid = await _ensure_session(req.user_id, req.session_id)

        async def gen() -> AsyncIterator[bytes]:
            yield sse("session", {"session_id": sid, "user_id": req.user_id,
                                  "model": (req.model or "").strip() or default_model})
            queue: asyncio.Queue = asyncio.Queue()

            async def produce():
                try:
                    async for item in run_turn(req.user_id, sid, msg, run, req.model):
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

    # ------------------------------------------------------------ market data (no LLM)
    # These run the same Python the agents use, directly: instant, deterministic
    # and they cost no model quota. Blocking work goes to a worker thread.
    # A dedicated, bounded pool: on timeout the await is cancelled but the thread
    # cannot be, so the pool size (not a semaphore) is what caps running jobs.
    data_pool = ThreadPoolExecutor(max_workers=env_int("MAX_CONCURRENT_DATA_JOBS", 4),
                                   thread_name_prefix="finance-data")
    app.state.data_pool = data_pool
    portfolio_cache: Dict[tuple, tuple[float, Dict[str, Any]]] = {}
    portfolio_inflight: Dict[tuple, asyncio.Future] = {}
    portfolio_ttl = env_int("PORTFOLIO_CACHE_SECONDS", 900)

    async def _data_job(fn, *args):
        loop = asyncio.get_running_loop()
        try:
            return await asyncio.wait_for(loop.run_in_executor(data_pool, fn, *args), REQUEST_TIMEOUT_SECONDS)
        except (trends.NoDataError, symbol_search.LookupUnavailable, news.NewsUnavailable,
                company.SnapshotUnavailable):
            raise
        except Exception as e:  # logged with a ref; the client gets a fixed message
            err = _friendly_error(e)
            raise HTTPException(status_code=502, detail=err["message"]) from e

    async def _portfolio(body: "PortfolioRequest") -> Dict[str, Any]:
        """Cached, de-duplicated risk-portfolio build (shared by the JSON and PowerPoint endpoints)."""
        key = (body.index.strip().lower(), body.risk_level.strip().lower(), body.period.strip().lower(),
               body.holdings, body.include_fundamentals, body.risk_free_rate_percent)
        hit = portfolio_cache.get(key)
        if hit and time.monotonic() - hit[0] < portfolio_ttl:
            return {**hit[1], "cached": True}

        async def build() -> Dict[str, Any]:
            # Call the unguarded function: tool_guard turns exceptions into an error
            # string (fine for the model) that must not be echoed to HTTP clients.
            res = json_safe(await _data_job(recommend_portfolio.__wrapped__, body.index, body.risk_level,
                                            body.period, body.holdings, body.include_fundamentals,
                                            body.risk_free_rate_percent, 260))
            if "error" not in res:   # cached by the build itself, even if every caller has gone
                now = time.monotonic()
                for k in [k for k, (t, _) in portfolio_cache.items() if now - t >= portfolio_ttl]:
                    portfolio_cache.pop(k, None)
                portfolio_cache[key] = (now, res)
            return res

        def _done(f: asyncio.Future, k=key) -> None:
            portfolio_inflight.pop(k, None)
            if not f.cancelled():
                f.exception()        # mark retrieved: callers that went away don't log noise

        fut = portfolio_inflight.get(key)
        if fut is None:  # identical concurrent requests share one build
            fut = asyncio.ensure_future(build())
            portfolio_inflight[key] = fut
            fut.add_done_callback(_done)
        res = await asyncio.shield(fut)   # one client disconnecting doesn't cancel the others
        if "error" in res:
            raise HTTPException(status_code=400, detail=res["error"])
        return res

    @app.get("/api/markets/options", dependencies=[Depends(require_key)])
    async def market_options():
        return {**trends.options(),
                "indices": [{"key": k, "label": v.display_name} for k, v in INDEXES.items()],
                "risk_levels": [{"key": p.key, "label": p.label, "description": p.summary}
                                for p in RISK_PROFILES.values()],
                "portfolio_periods": ["1y", "2y", "3y", "5y"]}

    @app.post("/api/trends", dependencies=[Depends(require_key)])
    async def trend_report(body: TrendRequest):
        # Validate up front so only OUR messages become 400s; any exception from
        # the data/indicator code later is an internal error (generic 502).
        try:
            trends.validate_request(body.symbols, body.frequency, body.indicators, body.periods)
            if body.benchmark:
                trends.validate_benchmark(body.benchmark)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        try:
            return await _data_job(trends.trend_report, body.symbols, body.frequency, body.indicators,
                                   body.periods, body.benchmark)
        except trends.NoDataError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

    @app.get("/api/symbols/search", dependencies=[Depends(require_key)])
    async def symbols_search(q: str = Query(..., max_length=symbol_search.MAX_QUERY_LEN),
                             limit: int = Query(8, ge=1, le=symbol_search.MAX_RESULTS)):
        """Autocomplete for the symbol box: match a ticker or company name to Yahoo symbols."""
        try:
            symbol_search.clean_query(q)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        try:
            return await _data_job(symbol_search.search, q, limit)
        except symbol_search.LookupUnavailable as e:
            logger.warning("Symbol search failed: %s", e.__cause__ or e)
            raise HTTPException(status_code=503, detail="Symbol lookup is unavailable right now.") from e

    @app.get("/api/symbols/validate", dependencies=[Depends(require_key)])
    async def symbols_validate(symbols: str = Query(..., max_length=200)):
        """{"results": {SYMBOL: {"valid", "name", "exchange", "type"}}} for up to 8 symbols."""
        syms = [x for x in (p.strip() for p in symbols.split(",")) if x]
        if not syms:
            raise HTTPException(status_code=400, detail="Give one or more comma-separated symbols.")
        if len(syms) > symbol_search.MAX_VALIDATE:
            raise HTTPException(status_code=400,
                                detail=f"Validate at most {symbol_search.MAX_VALIDATE} symbols at a time.")
        try:
            return {"results": await _data_job(symbol_search.validate, syms)}
        except symbol_search.LookupUnavailable as e:
            logger.warning("Symbol validation failed: %s", e.__cause__ or e)
            raise HTTPException(status_code=503, detail="Symbol lookup is unavailable right now.") from e

    @app.get("/api/news", dependencies=[Depends(require_key)])
    async def get_news(symbols: str = Query(..., max_length=200), limit: int = Query(5, ge=1, le=news.MAX_ITEMS)):
        """Recent relevant headlines per symbol (Yahoo Finance + BBC / Sky business RSS), each with a
        short summary and a rule-based positive / negative / neutral sentiment."""
        try:
            syms = news.validate_symbols(symbols.split(","))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        try:
            return await _data_job(news.get_news, syms, limit)
        except news.NewsUnavailable as e:
            logger.warning("News unavailable: %s", e)
            raise HTTPException(status_code=503, detail="News is unavailable right now.") from e

    @app.get("/api/company", dependencies=[Depends(require_key)])
    async def get_company(symbols: str = Query(..., max_length=200)):
        """Company snapshot per symbol: profile, valuation, 52-week range, next earnings, analysts."""
        try:
            syms = news.validate_symbols(symbols.split(","))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        try:
            return json_safe(await _data_job(company.snapshots, syms))
        except company.SnapshotUnavailable as e:
            logger.warning("Company data unavailable: %s", e)
            raise HTTPException(status_code=503, detail="Company data is unavailable right now.") from e

    @app.post("/api/portfolio/analyse", dependencies=[Depends(require_key)])
    async def portfolio_analyse(body: AnalyseRequest):
        """Statistics, back-test, risk and projections for the caller's own holdings."""
        try:
            await asyncio.to_thread(parse_holdings, body.holdings)   # fast 400 before any download
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        res = json_safe(await _data_job(analyse_portfolio.__wrapped__, body.holdings, body.benchmark, body.period))
        if "error" in res:
            raise HTTPException(status_code=400, detail=res["error"])
        return res

    @app.post("/api/portfolio/recommend", dependencies=[Depends(require_key)])
    async def portfolio_recommend(body: PortfolioRequest):
        return await _portfolio(body)

    PPTX_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"

    @app.post("/api/portfolio/report.pptx", dependencies=[Depends(require_key)],
              response_class=Response, responses={200: {"content": {PPTX_TYPE: {}}}})
    async def portfolio_report(body: PortfolioRequest):
        """Executive-summary PowerPoint for the same (cached) recommendation."""
        res = await _portfolio(body)
        deck = await _data_job(report_pptx.build_executive_summary, res)
        return Response(deck, media_type=PPTX_TYPE, headers={
            "Content-Disposition": f'attachment; filename="{report_pptx.report_filename(res)}"',
            "Cache-Control": "no-store"})

    # ------------------------------------------------------------ hosted web client
    # Mounted last so every /api route above takes precedence. The client is static
    # files that call the API above from the browser on the same origin.
    web = Path(os.getenv("WEBCLIENT_DIR", str(DEFAULT_WEBCLIENT_DIR))) if webclient_dir is None \
        else (Path(webclient_dir) if str(webclient_dir) else None)
    if web is not None:
        if not (web / "index.html").is_file():
            raise RuntimeError(f"Web client not found: {web}/index.html (use --no-webclient for API only)")
        app.mount("/", _NoCacheStaticFiles(directory=web, html=True), name="webclient")
        logger.info("Hosting the web client from %s", web)
    else:
        @app.get("/", include_in_schema=False)
        async def index():
            return {"service": "Finance ADK API", "version": app.version, "health": "/api/health",
                    "docs": "/docs", "web_client": None}

    return app


def parse_args(argv: Optional[List[str]] = None):
    """Command-line options; each defaults to its environment variable."""
    import argparse

    p = argparse.ArgumentParser(
        prog="python -m finance_api",
        description="Finance ADK server: the REST/SSE API plus the web client it hosts at /.")
    p.add_argument("-s", "--server", "--host", dest="host", default=os.getenv("HOST", "127.0.0.1"),
                   help="address to listen on, e.g. 0.0.0.0 for all interfaces (env HOST; default 127.0.0.1)")
    p.add_argument("-p", "--port", type=int, default=int(os.getenv("PORT", "8080")),
                   help="TCP port to listen on (env PORT; default 8080)")
    p.add_argument("--uds", default=os.getenv("UNIX_SOCKET"), metavar="PATH",
                   help="listen on this Unix domain socket instead of host/port (env UNIX_SOCKET)")
    p.add_argument("--certfile", default=os.getenv("SSL_CERTFILE"),
                   help="TLS certificate (PEM) to serve HTTPS (env SSL_CERTFILE)")
    p.add_argument("--keyfile", default=os.getenv("SSL_KEYFILE"),
                   help="TLS private key (PEM) to serve HTTPS (env SSL_KEYFILE)")
    p.add_argument("--webclient-dir", default=os.getenv("WEBCLIENT_DIR", str(DEFAULT_WEBCLIENT_DIR)),
                   metavar="DIR", help="web client folder to host at / (env WEBCLIENT_DIR; default samples/WebClient/FinanceADK/public)")
    p.add_argument("--no-webclient", action="store_true",
                   help="serve the API only, without the web client")
    p.add_argument("--log-level", default=os.getenv("UVICORN_LOG_LEVEL", "info"),
                   choices=["critical", "error", "warning", "info", "debug", "trace"],
                   help="uvicorn log level (env UVICORN_LOG_LEVEL; default info)")
    a = p.parse_args(argv)
    if bool(a.certfile) != bool(a.keyfile):
        p.error("--certfile and --keyfile must be given together")
    if not 0 < a.port < 65536:
        p.error("--port must be 1-65535")
    return a


def main(argv: Optional[List[str]] = None) -> None:  # pragma: no cover
    import uvicorn

    a = parse_args(argv)
    scheme = "https" if a.certfile else "http"
    where = f"unix:{a.uds}" if a.uds else f"{scheme}://{a.host}:{a.port}"
    print(f"Finance ADK on {where}  (model: {model_name()})")
    if not a.no_webclient and not a.uds:
        print(f"  web client: {where}/     API: {where}/api/   docs: {where}/docs")
    if not a.uds and a.host not in ("127.0.0.1", "localhost", "::1") and not os.getenv("FINANCE_API_KEY"):
        print("WARNING: listening on a non-loopback address without FINANCE_API_KEY. Anyone who can reach "
              "this port can use your model quota. Set FINANCE_API_KEY (or put an authenticating proxy in front).")
    app = create_app(webclient_dir="" if a.no_webclient else a.webclient_dir)
    uvicorn.run(app, host=a.host, port=a.port, uds=a.uds, ssl_certfile=a.certfile, ssl_keyfile=a.keyfile,
                log_level=a.log_level, timeout_keep_alive=75)


if __name__ == "__main__":  # pragma: no cover
    main()
