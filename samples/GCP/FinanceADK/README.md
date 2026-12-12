# ADK Yahoo Finance Multi-Agent Sample

A multi-agent [Google ADK](https://google.github.io/adk-docs/) application for stock-market analysis,
backed by `yfinance`. It runs three ways:

1. **Finance server** (`python -m finance_api`) — the REST/SSE API plus the web client it hosts at
   `/`. The client is a static page kept separately in
   [`samples/WebClient/FinanceADK/public`](../../WebClient/FinanceADK/public) (the same layout as
   `samples/WebClient/ProcessEngineering`), so it can also be served by any static web server and
   pointed at a Finance server.
2. **ADK dev UI** (`adk web`) — unchanged; it loads `finance_agents.agent.root_agent`.
3. **Docker / Cloud Run** — one image, `adkfinance`, running the server (API + hosted web client).

## Features

- **Router agent** (`Finance_Router_Agent`) that classifies every user turn and hands it to one specialist:
  - `Financial_Calculation_Agent` — prices, history, charts, index constituents, beta/CAPM,
    Sharpe/Sortino/Treynor/Jensen's alpha, correlation, RSI/MACD/SMA/OBV, P/E, PEG, EBITDA, Piotroski F-Score.
  - `Portfolio_Agent` — builds and QA-reviews a 20-stock diversified portfolio from the
    S&P 500, NASDAQ-100, FTSE 100 or Dow Jones in **one server-side tool call**, or a single
    weighted portfolio for a chosen **risk level** (low / medium / high).
- **Trend reports** — any of 13 indicators (price, returns, volatility, RSI, MACD, moving-average
  gaps, Bollinger %B, drawdown, rolling beta and Sharpe, volume) for up to 8 stocks or trackers
  (indices such as `^GSPC`, ETFs such as `SPY`), reported **daily, weekly, monthly, every 3 months
  or every 6 months**.
- **Risk-based portfolio recommendations** — pick an index and a risk appetite; every constituent is
  scored, a diversified weighted portfolio is built, QA-checked and back-tested against the index.
  Each recommendation explains **why** (portfolio-level reasons and a reason for every holding), rates
  its **risk** (volatility, beta, drawdown, Value-at-Risk, concentration, sector mix, stress tests) and
  **projects** a range of outcomes over 1, 3 and 5 years.
- **Executive-summary PowerPoint** — one click turns a recommendation into a 10-slide deck (native,
  editable charts and speaker notes): the recommendation at a glance, why, holdings, allocation, track
  record, risk assessment, projections, key risks and next steps.
- **REST API with streaming over HTTP(S)** using Server-Sent Events: token-by-token text,
  agent hand-offs, tool calls and tool results as they happen.
- **Web client** (vanilla HTML/JS, no build step) with three views — **Chat** (streaming answers,
  live agent/tool activity, inline charts), **Trends** and **Portfolio** — plus a day/night theme
  (follows the system setting, or pick Light/Dark) and a mobile layout. Trends and Portfolio call the
  Python analytics directly, so they are instant-ish, deterministic and use **no model quota**.
- **Several models at once**: Gemini or any LiteLLM provider (Anthropic, OpenAI, Vertex AI,
  Bedrock, Ollama…), a different model per agent, and a model picker per conversation.
- **Rate-limit resilience**: automatic retry with exponential backoff on 429/5xx, a per-request
  LLM-call budget, capped tool outputs, and friendly error events instead of failed runs.
- **Reliable index constituents** from Wikipedia with ticker normalisation, caching and a dated fallback snapshot.

```
                                  ┌──────────────────────────────┐
  browser ── GET / (web client) ─▶│ finance_api (FastAPI/uvicorn)│── ADK Runner ──▶ Finance_Router_Agent
          ── /api/* REST + SSE ──▶│  hosts WebClient/FinanceADK  │                    ├─▶ Financial_Calculation_Agent ─▶ yfinance tools
                                  └──────────────────────────────┘
                                                                     └─▶ Portfolio_Agent ─▶ build_index_portfolio
                                                                                             (Wikipedia + yfinance + QA review)
```

---

## Repository Layout

```
├── Dockerfile
├── pyproject.toml / uv.lock        # dependencies (uv); .python-version pins 3.12
├── finance_agents/                 # ADK agents (adk web loads finance_agents.agent.root_agent)
│   ├── agent.py                    # root router agent
│   ├── calculation_agent.py        # market-data / metrics tools + specialist agent
│   ├── portfolio_agent.py          # build_index_portfolio, recommend_portfolio (risk levels) + agent
│   ├── trends.py                   # trend-report engine (indicators per day/week/month/quarter/half-year)
│   ├── portfolio_insights.py       # why / risk assessment / projections for a recommendation
│   ├── report_pptx.py              # executive-summary PowerPoint (python-pptx, native charts)
│   ├── review_agent.py             # deterministic portfolio QA review
│   ├── index_symbols.py            # S&P 500 / NASDAQ-100 / FTSE 100 / Dow constituents
│   ├── symbol_search.py            # ticker / company-name lookup and validation (symbol box)
│   ├── news.py                     # recent headlines (Yahoo + BBC / Sky RSS), summary, sentiment
│   ├── market_data.py              # yfinance helpers, unit handling, JSON safety
│   └── config.py                   # model factory (Gemini/LiteLLM), retries, limits, logging
├── finance_api/                    # the server: REST + SSE API, hosts the web client at /
│   └── server.py                   #   python -m finance_api --help
├── scripts/make_dev_cert.sh        # self-signed cert for local HTTPS
├── tests/                          # pytest suite (no network / API key needed)
├── examples/                       # example executive-summary PowerPoint
└── Images/                         # README screenshots

samples/WebClient/FinanceADK/public/  # the web client (static files, no build step)
├── index.html, styles.css, app.js    # shell, tabs, chat view, theme, connection settings
├── trends.js, portfolio.js           # Trends and Portfolio views
└── charts.js, markdown.js            # inline-SVG charts, safe Markdown renderer
```

---

## Setup

The sample uses [uv](https://docs.astral.sh/uv/) (install it with `brew install uv` or
`curl -LsSf https://astral.sh/uv/install.sh | sh`). From this directory:

```bash
uv sync                                  # creates .venv from uv.lock (Python 3.12, dev/test tools included)
export GOOGLE_API_KEY=<YourKey>          # only needed for Chat; Trends and Portfolio need no model
```

`uv run <command>` runs anything inside that environment, so there is no virtualenv to activate.

### Run the server (API + web client)

```bash
uv run python -m finance_api                          # http://127.0.0.1:8080/
uv run python -m finance_api -s 0.0.0.0 -p 9000       # listen on another address / port
uv run python -m finance_api --help                   # every option
```

Open <http://127.0.0.1:8080/>: the server hosts the web client at `/` and the API under `/api/`
(OpenAPI docs at `/docs`). The listening socket is set on the command line, the same flags as the
ProcessEngineering backend:

| Option | Env default | Purpose |
| :-- | :-- | :-- |
| `-s` / `--server` / `--host HOST` | `HOST`, `127.0.0.1` | Address to listen on (`0.0.0.0` = all interfaces) |
| `-p` / `--port PORT` | `PORT`, `8080` | TCP port |
| `--uds PATH` | `UNIX_SOCKET` | Listen on a Unix domain socket instead of host/port |
| `--certfile F --keyfile F` | `SSL_CERTFILE`, `SSL_KEYFILE` | Serve HTTPS |
| `--webclient-dir DIR` | `WEBCLIENT_DIR` | Web client folder to host (default `samples/WebClient/FinanceADK/public`) |
| `--no-webclient` | — | API only |

### Serve the web client from somewhere else (optional)

The client is plain static files, so any web server can serve a copy — exactly like
`samples/WebClient/ProcessEngineering`:

```bash
cd ../../WebClient/FinanceADK/public && python3 -m http.server 5500
```

Open <http://localhost:5500/>. A client page that wasn't loaded from a Finance server uses the
default server address, `http://127.0.0.1:8080`; to use another, enter it under **Connection
settings** in the sidebar (saved in this browser). An API key entered there is stored for that
server address only and never sent to a different one. The server accepts these cross-origin
calls from `localhost` / `127.0.0.1` pages by default; for a client hosted anywhere else, start
the server with `CORS_ORIGINS=<that page's origin>`.

> Serve the folder over HTTP: opening `index.html` straight from disk (`file://`) does not work,
> because browsers block JavaScript modules there.

### Run over HTTPS

```bash
./scripts/make_dev_cert.sh               # writes certs/dev-cert.pem + certs/dev-key.pem (git-ignored)
uv run python -m finance_api --certfile certs/dev-cert.pem --keyfile certs/dev-key.pem
```

Open <https://127.0.0.1:8080/> and accept the self-signed-certificate warning. In production,
terminate TLS at a load balancer / Cloud Run and leave `SSL_*` unset. The stream sends a
`: ping` comment every 15 s so proxies don't drop long-running requests (portfolio builds take 30–60 s).

### Run in the ADK dev UI (unchanged)

```bash
uv run adk web                           # from this directory; pick "finance_agents"
```

---

## Using the web client

The header has three tabs — **Chat**, **Trends**, **Portfolio** — and a theme button that cycles
**Auto** (follow the operating system's light/dark setting) → **Light** → **Dark**. The choice is
remembered in the browser. Each tab has its own URL (`/#chat`, `/#trends`, `/#portfolio`). If the
API can't be reached, the header says so and opens **Connection settings**.

**Recent conversations** in the sidebar lists your last 10 chats (newest first) so you can go back
to one; **+ New conversation** keeps the previous one in the list, and × removes one. The list and a
copy of each conversation's messages are kept in the browser (localStorage, per Finance server).
Conversations themselves live in the server's memory, so after a server restart an old one is shown
from the browser's copy, with a note that the agents no longer remember it and your next message
starts a new conversation.

In the chat box, **↑ / ↓** step through the messages you've sent (the last 100, kept in the browser;
↓ past the newest brings back what you were typing). As you type, a grey **suggestion** completes
the sentence or word — from your own earlier questions first, then the sample prompts, common
finance questions, terms like "Sharpe ratio" or "Bollinger Bands", and company names looked up as
you type ("Coca" → "Coca-Cola"). **Tab** (or → at the end) accepts it; Esc dismisses it. Each reply
has a **Copy** button (copies its Markdown text), and when you scroll up a round **↓** button jumps
back to the latest message.

### Trends

Add up to 8 tickers (`AAPL`, `BP.L`, …) or click a tracker (S&P 500, FTSE 100, SPY, QQQ, sector ETFs,
gold…). The symbol box searches as you type, by ticker **or company name**: "Co" lists Costco,
Coinbase, ConocoPhillips…, "coca" lists the Coca-Cola listings. **Enter** adds an exact ticker, turns
a company name with a single match into its ticker, and keeps the list open to pick from when
there are several. Typed text turns **green** when it is exactly a ticker and **red** when nothing
matches; each symbol chip is checked too — **green ✓** (hover for the company name) or **red !**
(not found; the report won't run until it's removed). If Yahoo's lookup is unreachable, chips stay
neutral rather than being marked invalid. Then choose how often to report — **Daily, Weekly, Monthly, 3 months or 6 months** — how many
periods, and which indicators. The report shows each symbol's latest value, its change over the
report, the trend direction (▲ ▼ ▬) and a plain-English signal (e.g. RSI *overbought*), then one
chart per indicator and a full table per symbol. **Download CSV** exports every row.

![Trends: controls and summary](Images/webui_trends_report.jpg)

**Buy, hold or avoid?** Every report opens with one card per symbol giving a **Buy**, **Hold** or
**Avoid** call, a one-line reason and the key points for (▲) and against (▼) — the same
"why" style as the portfolio recommendation, but only the essentials. The call is rule-based
(not the AI model) and uses the latest daily data whatever indicators or frequency you chose:
seven signals each score +1 / 0 / −1 — long-term trend (vs the 200-day average), medium-term trend
(vs the 50-day average), MACD momentum, RSI (overbought counts against), 6-month return vs the
benchmark, 3-month Sharpe ratio and distance from the 52-week high. A total of +3 or more is Buy,
−2 or less is Avoid, anything between is Hold. Cards also flag very volatile stocks and remind you
that an index has to be bought through a tracker fund. Educational signals, not financial advice.

![Trends: buy, hold or avoid](Images/webui_trends_verdict.jpg)

**Recent news.** Under the verdicts, each symbol gets its latest relevant headlines (up to ~6 months
old) as links, each with a one- or two-line summary and an arrow: **▲ green** if the story reads as
good for the share price, **▼ red** if bad, **▬ grey** if neutral, plus a ▲/▼ tally per symbol. News
loads separately, so the report never waits for it. Sources:

- **Yahoo Finance** news for the symbol (its latest ~100 articles — days for heavily covered
  companies, weeks for smaller ones);
- **BBC News Business** and **Sky News Business** RSS feeds (general business news, so only stories
  that name the company are kept). Change or add feeds with `NEWS_RSS_FEEDS`.

Only stories whose headline or summary names the company (or ticker) are kept, headline mentions
first; broker notes *about other companies* ("Barclays' $288 target on Sandisk…") are dropped. The
arrow is rule-based — a finance word list over the headline and summary ("beats estimates",
"upgrade", "buyback" ▲; "misses", "downgrade", "lawsuit", "plunges" ▼, with simple negation) —
so it reads the wording, not the economics: "oil falls" scores ▼ even for an airline. A quick guide,
not a forecast. Ground News isn't included: it has no public API or feed to read.

![Trends: recent news](Images/webui_trends_news.jpg)

One chart per indicator; prices are rebased to 100 so different price levels compare. Hovering a
chart shows every symbol's value for that period.

![Trends: indicator charts](Images/webui_trends_charts.jpg)

![Trends: hover read-out](Images/webui_trends_hover.jpg)

Trackers work the same way — here a weekly report of the S&P 500, FTSE 100, QQQ and gold with
volatility, rolling beta and rolling Sharpe:

![Trends: weekly tracker report](Images/webui_trends_trackers.jpg)

How each indicator is computed: level indicators (price, RSI, MACD, %B, distance from the 50/200-day
averages, drawdown from the 52-week high, rolling 63-day beta and Sharpe) are taken on the last
trading day of each period; **period return** is close-to-close from the previous period's end;
**volatility** is the annualised standard deviation of the daily returns inside the period (trailing
21 days for daily reports); **volume** is the period's average. The latest period is flagged as in
progress until it closes. Beta is measured against the S&P 500, or the FTSE 100 for `.L` listings.

### Portfolio

Choose an index, a look-back (1–5 years), the number of holdings (5–25) and a risk appetite:

| Risk level | Who it is for | Selection | Weighting |
| :-- | :-- | :-- | :-- |
| **Low** — stable return | Capital preservation | beta ≤ 0.9, volatility below the index median, ranked by Sortino then lowest volatility | Inverse volatility |
| **Medium** — higher return | Market-like risk | 0.8 ≤ beta ≤ 1.2, ranked by Sharpe | Equal |
| **High** — greater return | Growth, accepts larger swings | beta ≥ 1.2, ranked by return then Sortino | Towards higher Sharpe |

All levels require positive return and Sharpe, prefer healthy fundamentals (P/E 0–35 and Piotroski
F-Score ≥ 5, when "Check fundamentals" is ticked), skip stocks that are highly correlated with ones
already chosen, and cap any one holding at 15% (1.5× equal weight when only a few stocks qualify).
The result shows:

- **Why this portfolio** — a headline and the reasons behind it (fit with the risk appetite, return per
  unit of risk, downside, diversification, financial health, and the selection funnel from every
  constituent down to the chosen few). Every holding has its own one-line reason too (its beta and
  volatility against the index median, its rank among eligible stocks, P/E and F-Score, low correlation
  and why it got its weight). All of it is generated from the numbers the selection used — no LLM.
- The portfolio against the index (return, volatility, Sharpe, beta, max drawdown), a back-test chart,
  and the weighted holdings with sectors.
- **Risk assessment** — each measure rated Low / Moderate / High: volatility, beta, maximum drawdown,
  1-day historical VaR (95%), 1-month VaR, worst month, the weight in the 3 largest positions, the
  effective number of holdings, the largest sector, plus beta-implied stress tests (index −10/−20/−30%)
  and the key risks in plain words.
- **Projections** — what 10,000 (in the index currency) could become after 1, 3 and 5 years: the median
  and the 5th–95th percentile range and the chance of a loss, against the index. The expected return
  comes from CAPM (risk-free rate + beta × an equity risk premium, `EQUITY_RISK_PREMIUM`, default 5%) —
  deliberately *not* from the in-sample back-test — and the range assumes log-normal returns with the
  portfolio's historical volatility. Illustrative, not a forecast.
- QA checks. A *Warning* explains anything that fell short — for example too few stocks in the beta band.

**Download executive summary (PowerPoint)** builds a deck from the same (cached) result:

| Slide | Content |
| :-- | :-- |
| 1 | Title, headline, QA status and overall risk rating |
| 2 | At a glance: expected return, volatility, beta, worst fall vs the index, and the bottom line |
| 3 | Why this portfolio, with the selection funnel chart |
| 4 | Holdings with weight, beta, return, volatility, Sharpe and the reason for each (continues if long) |
| 5 | Weight by holding and sector mix charts |
| 6 | Back-test chart against the index, with total return, Sharpe and worst fall |
| 7 | Risk assessment table and a stress-test chart |
| 8 | Projection fan chart and table (1, 3, 5 years) with the method |
| 9 | Key risks and how the analysis was done |
| 10 | Suggested next steps |

![Executive summary PowerPoint (selected slides)](Images/pptx_executive_summary.jpg)

An example deck — a low-risk FTSE 100 portfolio generated from live market data on 11 December 2026 — is in
[`examples/portfolio_ftse100_low_example.pptx`](examples/portfolio_ftse100_low_example.pptx). Its figures are a
snapshot of that day; generate a fresh one from the Portfolio view or the API.

![Portfolio: choosing a risk level](Images/webui_portfolio_form.jpg)

![Portfolio: low-risk FTSE 100 result — why, stats and back-test](Images/webui_portfolio_result.jpg)

![Portfolio: holdings with sectors and the reason for each](Images/webui_portfolio_holdings.jpg)

![Portfolio: risk assessment](Images/webui_portfolio_risk.jpg)

![Portfolio: projected outcomes](Images/webui_portfolio_projections.jpg)

![Portfolio: high-risk NASDAQ-100 result](Images/webui_portfolio_high_risk.jpg)

At the foot of the result, **Recent news on the largest holdings** shows the same headline cards as
Trends (up to 8 holdings, 3 headlines each), loaded after the portfolio is on screen.

> The back-test is **in-sample**: the holdings were chosen using the same period, so it flatters the
> portfolio. Educational demo — not financial advice.

The same features are available in **Chat** ("Show monthly RSI and MACD trends for AAPL, MSFT and
^GSPC", "Suggest a low-risk portfolio from the FTSE 100"); the agents call the same functions
(`get_trend_report`, `recommend_portfolio`), and a risk portfolio is drawn inline in the conversation.
Ask for news ("Any recent news on Tesla and BP?", "Why did Shell fall today?") and the agent calls
`get_stock_news`: the headlines appear as the same linked ▲ / ▼ cards, with a short digest from the
agent above them.

### Dark theme and phones

![Dark theme](Images/webui_trends_dark.jpg)

<p>
  <img src="Images/webui_mobile_trends.jpg" alt="Trends on a phone" width="280">
  &nbsp;
  <img src="Images/webui_mobile_portfolio.jpg" alt="Portfolio on a phone" width="280">
</p>

### Run the tests

```bash
uv run pytest
```

No API key or network is needed — CI runs the same thing (`uv sync --locked` then
`uv run --locked pytest tests/ -q`) in the `finance_adk_tests` job. Node.js is used for the
web client tests when it is installed; they are skipped otherwise.

To add or upgrade a dependency, use `uv add <package>` or `uv lock --upgrade-package <package>`
and commit both `pyproject.toml` and `uv.lock`.

| File | Covers |
| :-- | :-- |
| `tests/test_calculation_tools.py` | Every calculation tool against a fake yfinance (`tests/fakes.py`) that returns the same MultiIndex shape as real yfinance and synthetic prices with known betas: beta/CAPM/Sharpe/Sortino/Treynor/Jensen maths, unit handling, custom periods, rate-limit retry, technicals, fundamentals (Piotroski, EBITDA, P/E, PEG), output caps |
| `tests/test_portfolio_and_index.py` | `build_index_portfolio` and `recommend_portfolio` end-to-end on synthetic indices (beta bands per risk level, risk ordering, inverse-volatility weights, weight cap, shortfall warnings, back-test, fundamentals short-list, errors) and the Wikipedia scraper (retry, source fallback, caching, header/ticker parsing) |
| `tests/test_trends.py` | Trend engine on fake data: every frequency returns the requested periods with enough warm-up history, one batched download, returns consistent with prices, beta recovery, scale-free MACD, constant-price edge cases, partial periods, missing symbols, trend/signal rules, validation |
| `tests/test_news.py` | News: sentiment word list and negation, summaries and HTML entities, relevance (title vs summary, short tickers, broker notes), RSS parsing and feed config, window / de-duplication / unsafe links, Yahoo outage falls back to feeds, caching, `/api/news` (400 / 422 / 503 without details) and the chat tool |
| `tests/test_webclient_composer.py` | Chat box: sent-message history (Up / Down, draft kept, de-duplicated, capped) and predictive text (history first, starters, vocabulary, learnt company names) under Node |
| `tests/test_symbol_search.py` | Symbol search ranking (index constituents by ticker/name prefix first, then Yahoo), futures filtered, exact-ticker handling, caching, validation, Yahoo outage → 503 (never "invalid"), directory parsing, and the `/api/symbols/*` endpoints |
| `tests/test_api_markets.py` | `/api/markets/options`, `/api/trends`, `/api/portfolio/recommend`, `/api/portfolio/report.pptx`: success, validation (400/422), no-data 404, caching, de-duplication of identical concurrent requests, API-key auth, and that internal error text never reaches the client (including tool errors in the chat stream) |
| `tests/test_portfolio_insights.py` | The "why" (grounded in the numbers, one reason per holding), risk assessment (VaR, concentration, effective holdings, sector weights, stress tests, ratings), CAPM/log-normal projections, and the PowerPoint (10 slides, native charts, notes on every slide, nothing off-slide, long holding lists paged, missing sectors) |
| `tests/test_multi_model.py` | Per-agent models across providers, per-conversation model choice, unlisted models refused, history kept when switching, conversations on different models running concurrently |
| `tests/test_hosting.py` | The server hosts the web client at `/` (API routes first, nothing outside the client folder), API-only mode, CORS for locally served client copies or `CORS_ORIGINS`, and the `-s`/`-p`/`--uds`/TLS command-line options |
| `tests/test_webclient_trends.py` | The Trends view's period alignment under Node: symbols on different trading calendars share one axis and are rebased at a common period |
| `tests/test_tools_offline.py` | Ticker normalisation, index aliases, snapshot fallback, portfolio selection and review rules |
| `tests/test_server_units.py` | ADK event → SSE translation, error mapping, SSE framing, model factory and config helpers |
| `tests/test_webclient_markdown.py` | The web client's Markdown renderer under Node (skipped without Node): injection payloads, links vs emphasis, tables |
| `tests/test_api_streaming.py` | The real agent tree + API driven by a scripted fake LLM: routing, per-turn re-routing (no sticky specialist), SSE stream, non-streaming chat, history, rate-limit errors, API-key auth, tools running off the event loop, session-lock cleanup |

---

## REST API

| Method | Path | Description |
| :-- | :-- | :-- |
| `GET` | `/api/health` | Liveness (always unauthenticated) |
| `GET` | `/api/info` | Model, agents, sample prompts |
| `POST` | `/api/sessions` | `{user_id?, session_id?}` → `{session_id, user_id}` |
| `GET` | `/api/sessions/{id}?user_id=` | Conversation history |
| `DELETE` | `/api/sessions/{id}?user_id=` | Delete a session |
| `POST` | `/api/chat` | `{message, session_id?, user_id?}` → `{reply, agent, tool_calls, errors, stats}` |
| `POST` | `/api/chat/stream` | Same body; responds `text/event-stream` |
| `GET` | `/api/markets/options` | Trend frequencies, indicators, trackers, indices and risk levels |
| `POST` | `/api/trends` | `{symbols[1-8], frequency, indicators?, periods?, benchmark?}` → trend report (no LLM), including a Buy / Hold / Avoid `verdict` per symbol |
| `GET` | `/api/symbols/search?q=…&limit=8` | Tickers matching a ticker or company name, best first, with name, type and exchange; `exact` when `q` is itself a ticker. 503 if Yahoo's lookup is unreachable |
| `GET` | `/api/news?symbols=A,B&limit=5` | Up to 8 symbols → recent relevant headlines (Yahoo Finance + BBC / Sky business RSS), each with `title`, `url`, `publisher`, `published`, `summary`, `sentiment.label` (positive / negative / neutral) and per-symbol `counts`. 503 if no source can be reached |
| `GET` | `/api/symbols/validate?symbols=A,B` | Up to 8 symbols → `{valid, name, exchange, type}` each. 503 if the lookup is unreachable (never reported as "not found") |
| `POST` | `/api/portfolio/recommend` | `{index, risk_level, period?, holdings?, include_fundamentals?, risk_free_rate_percent?}` → weighted portfolio with `why`, stats, back-test, `risk_assessment`, `projections`, checks (no LLM; cached 15 min; identical concurrent requests share one build) |
| `POST` | `/api/portfolio/report.pptx` | Same body → executive-summary PowerPoint (`application/vnd.openxmlformats-officedocument.presentationml.presentation`), built from the cached recommendation |

Executive summary example:

```bash
curl -X POST http://127.0.0.1:8080/api/portfolio/report.pptx -H 'Content-Type: application/json' \
  -d '{"index": "FTSE100", "risk_level": "low"}' -o ftse100_low.pptx
```

Trend report example:

```bash
curl -X POST http://127.0.0.1:8080/api/trends -H 'Content-Type: application/json' \
  -d '{"symbols": ["AAPL", "^GSPC"], "frequency": "quarterly", "indicators": ["return", "rsi", "beta"]}'
```

Streaming example:

```bash
curl -N -X POST http://127.0.0.1:8080/api/chat/stream \
  -H 'Content-Type: application/json' \
  -d '{"message": "What are the RSI and MACD values for TSLA over 6 months?"}'
```

SSE events (each `data:` is JSON):

| Event | Payload | Meaning |
| :-- | :-- | :-- |
| `session` | `{session_id, user_id}` | Always first; reuse `session_id` for follow-ups |
| `agent` | `{name}` | The active agent changed |
| `transfer` | `{from, to}` | Router handed the turn to a specialist |
| `tool_call` | `{id, name, args, agent}` | A tool started |
| `tool_result` | `{id, name, ok, error?, data? \| chart? \| portfolio? \| risk_portfolio?}` | A tool finished (chart/portfolio payloads are structured for rendering) |
| `text_delta` | `{agent, text}` | Streamed text chunk |
| `message` | `{agent, text}` | Complete text of a model message (replaces the deltas) |
| `error` | `{code, message}` | `rate_limited`, `llm_call_limit`, `auth`, `model_unavailable`, `timeout`, `busy`, `internal` |
| `done` | `{elapsed_ms, llm_calls, tokens, final_agent, final_text}` | Always last |

Sessions are held in memory (`InMemorySessionService`): they are lost on restart (the web client
then reopens its own copy of the conversation and starts a new session), are **not expired**, and are
**not shared between processes** — run one server process, or put a persistent store behind it.
`create_app()` takes any ADK session service, so swapping one in is a small wrapper script. For a
database store, first add ADK's database extra and an async driver (`uv add "google-adk[db]" aiosqlite`):

```python
# serve.py — the Finance API with conversations kept in a database
import uvicorn
from google.adk.sessions import DatabaseSessionService
from finance_api.server import create_app

app = create_app(session_service=DatabaseSessionService(db_url="sqlite+aiosqlite:///./finance_sessions.db"))
uvicorn.run(app, host="127.0.0.1", port=8080)
```

The URL must name an async driver: `sqlite+aiosqlite://`, `postgresql+asyncpg://` or
`mysql+aiomysql://` (install the matching package). On Google Cloud,
`VertexAiSessionService` keeps sessions in Vertex AI Agent Engine. The other in-process caches are
bounded already: portfolio results expire after `PORTFOLIO_CACHE_SECONDS`, symbol lookups after 6
hours (at most 2,000 entries) and index constituents after `INDEX_CACHE_TTL_SECONDS`.

---

## Models (Gemini and LiteLLM)

Each agent's model is set by name. Plain names (`gemini-3.5-flash-lite`) use Gemini directly;
provider-prefixed names go through [LiteLLM](https://docs.litellm.ai/docs/providers), so any
provider it supports works — `anthropic/…`, `openai/…`, `vertex_ai/…`, `bedrock/…`,
`azure/…`, or a local model with `ollama_chat/…`. Set the provider's usual key
(`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OLLAMA_API_BASE`, …) alongside.

Several models can be used **at the same time**, in two ways that combine:

- **A model per agent.** `FINANCE_MODEL` is the default; `FINANCE_MODEL_ROUTER`,
  `FINANCE_MODEL_CALCULATION` and `FINANCE_MODEL_PORTFOLIO` override it for one agent. For
  example, a small, fast model for routing and a stronger one for the analysis:

  ```bash
  FINANCE_MODEL=gemini-3.5-flash-lite \
  FINANCE_MODEL_ROUTER=anthropic/claude-haiku-5-5 \
  FINANCE_MODEL_PORTFOLIO=openai/gpt-5 \
  ANTHROPIC_API_KEY=… OPENAI_API_KEY=… GOOGLE_API_KEY=… \
  uv run python -m finance_api
  ```

- **A model per conversation.** `FINANCE_MODELS` lists extra models users may choose. The web
  client then shows a **Model** picker in the sidebar. Choosing one of the extra models runs
  every agent in that conversation on it; the default option keeps the per-agent settings above.
  The choice can be changed mid-conversation (the history carries over).
  Conversations on different models run side by side. Each model's agents are built the first
  time it is used.

  ```bash
  FINANCE_MODELS=anthropic/claude-sonnet-5-5,openai/gpt-5,ollama_chat/llama3.2 \
  uv run python -m finance_api
  ```

  Over REST, pass `"model": "<name>"` in `/api/chat` or `/api/chat/stream`; `/api/info` lists
  the models and each agent's model. Only listed models are accepted (400 otherwise), so
  callers can't run up costs on an arbitrary model.

Tool-calling quality varies between models; small local models may route or call tools less
reliably than Gemini, Claude or GPT models. Trends and Portfolio never use a model.

## Configuration

| Variable | Default | Purpose |
| :-- | :-- | :-- |
| `GOOGLE_API_KEY` | — | Gemini API key (or use Vertex AI via `GOOGLE_GENAI_USE_VERTEXAI=TRUE` + project/location) |
| `FINANCE_MODEL` | `gemini-3.5-flash-lite` | Default model for every agent. Provider-prefixed names (e.g. `anthropic/<model>`) go through LiteLLM — see [Models](#models-gemini-and-litellm) |
| `FINANCE_MODEL_ROUTER` / `FINANCE_MODEL_CALCULATION` / `FINANCE_MODEL_PORTFOLIO` | `FINANCE_MODEL` | A different model for one agent |
| `FINANCE_MODELS` | — | Comma-separated extra models the web client can pick per conversation |
| `LLM_RETRY_ATTEMPTS` / `LLM_RETRY_INITIAL_DELAY` / `LLM_RETRY_MAX_DELAY` | `5` / `2` / `60` | Backoff on 408/429/5xx |
| `MAX_LLM_CALLS` | `40` | Per-request cap on model calls |
| `HOST` / `PORT` / `UNIX_SOCKET` | `127.0.0.1` / `8080` / — | Listening socket, if not given as `-s` / `-p` / `--uds` (the Docker image uses `0.0.0.0`) |
| `SSL_CERTFILE` / `SSL_KEYFILE` | — | Serve HTTPS directly (or `--certfile` / `--keyfile`) |
| `WEBCLIENT_DIR` | `samples/WebClient/FinanceADK/public` | Web client folder the server hosts at `/` (or `--webclient-dir`; `--no-webclient` = API only) |
| `FINANCE_API_KEY` | — | If set, `/api/*` (except health) requires `X-API-Key` or `Authorization: Bearer`. **Set it whenever the server is reachable by others** (the server warns at start-up when bound to a non-loopback address without it) |
| `CORS_ORIGINS` | local origins | Origins of client pages served elsewhere that may call the API (comma-separated, or `*`). Unset = any port on `localhost` / `127.0.0.1` / `[::1]`. Not needed for the client the server hosts itself |
| `MAX_CONCURRENT_RUNS` / `REQUEST_TIMEOUT_SECONDS` | `8` / `600` | Server-side limits |
| `PORTFOLIO_BUCKET_SIZE` | `10` | Holdings per risk bucket |
| `BETA_HIGH_MIN` / `BETA_LOW_MAX` / `MAX_AVG_CORR` | `1.2` / `1.0` / `0.4` | Thresholds for the **chat** Portfolio agent's two buckets (`build_index_portfolio`): high-beta growth stocks have beta ≥ `BETA_HIGH_MIN`, stable performers beta < `BETA_LOW_MAX`, and picks keep average pairwise correlation below `MAX_AVG_CORR`. The **Portfolio tab**'s risk levels have their own fixed beta bands (Low ≤ 0.9, Medium 0.8–1.2, High ≥ 1.2 — see `RISK_PROFILES` in `portfolio_agent.py`) and ignore these settings |
| `PORTFOLIO_FUNDAMENTALS_SHORTLIST` | `20` | Symbols for which P/E and F-Score are fetched |
| `PORTFOLIO_MAX_WEIGHT` | `0.15` | Per-holding cap for risk-level portfolios |
| `PORTFOLIO_CACHE_SECONDS` | `900` | How long `/api/portfolio/recommend` results are reused |
| `NEWS_RSS_FEEDS` | BBC News + Sky News business feeds | Extra news sources: comma-separated `Name\|URL` RSS feeds, or `none`. Only items naming the company are used |
| `NEWS_WINDOW_DAYS` / `NEWS_CACHE_SECONDS` | `183` / `1800` | Oldest headline kept, and how long fetched news is reused |
| `TRENDS_MAX_SYMBOLS` | `8` | Symbols per trend report (8 is the maximum: one chart colour each) |
| `MAX_CONCURRENT_DATA_JOBS` | `4` | Worker threads for trend/portfolio/PowerPoint jobs (a timed-out job keeps its thread until it finishes, so this caps the real load) |
| `EQUITY_RISK_PREMIUM` | `0.05` | Equity risk premium (decimal) used for CAPM projections |
| `RISK_FREE_RATE_OVERRIDE` | — | Fixed risk-free rate as a decimal, e.g. `0.045` (tool parameters take percent: `risk_free_rate_percent=4.5`) |
| `INDEX_CACHE_TTL_SECONDS` | `43200` | Cache for scraped index constituents |
| `INDEX_FAILURE_CACHE_TTL_SECONDS` | `900` | After a failed scrape, serve the snapshot this long before retrying |
| `TOOL_THREAD_POOL_SIZE` | `8` | Worker threads for the (blocking) tools, so they never stall the event loop |
| `LOGLEVEL` | `WARNING` | Python logging level |

---

## What was fixed

| Area | Problem | Fix |
| :-- | :-- | :-- |
| Index symbols | `pd.read_html(r.text)` treats literal HTML as a **file path** in pandas 3 (`File name too long`), so S&P 500 / FTSE scrapes always failed | Parse via `io.StringIO` |
| Index symbols | Nasdaq-100 and Dow constituents moved to `List_of_…_companies` pages; footnoted headers (`ISIN[35]`); `BRK.B`, `BT.A` not valid Yahoo tickers; spoofed browser User-Agent | Ordered source pages, normalised column matching, Yahoo ticker normalisation, row-count validation, descriptive UA, 12 h cache, dated fallback snapshot (`uv run python -m finance_agents.index_symbols --refresh`) |
| Routing | Root agent treated every request as a portfolio job and told the LLM to transfer to `Calculation_Agent` — a name that didn't exist | New `Finance_Router_Agent` with exact specialist names |
| Routing | "Sticky" turns: ADK resumes the next turn with whichever sub-agent replied last, so follow-ups stayed with the wrong specialist | Specialists set `disallow_transfer_to_parent/peers`, so each turn starts at the router (covered by a test) |
| Limits | Portfolio flow made the LLM pass every stock's daily returns as tool arguments (hundreds of KB) and bounce JSON between three agents | `build_index_portfolio` does it server-side; ~6 KB to the model |
| Limits | No retry on Gemini 429/503; unbounded tool outputs (5 y OHLCV, chart points) | Backoff retry, `max_llm_calls`, output caps and downsampling |
| Tools | yfinance ≥ 0.2.48 returns MultiIndex columns even for one symbol → technical indicators and chart data crashed | Flattening helpers used by every tool |
| Tools | Piotroski/EBITDA used statement row names that no longer exist, so 2 of 9 checks always failed | Current row names with fallbacks |
| Tools | Rates in mixed, undocumented units; `period='3y'` rejected by Yahoo | Rate parameters are explicitly percent (`risk_free_rate_percent`); any `N d/wk/mo/y` period |
| Tools | NaN in tool results broke the JSON round trip; one bad symbol could raise | `tool_guard`: JSON-safe output, errors returned as data |
| Process | Global `requests_cache.install_cache` patched every `requests` call in the process | Removed |
| Docker | Entrypoint `python -m finance_agents.agent` imported the module and exited | Image runs the API server with a health check |

---

## Docker Usage

The image runs the server: the API plus the web client at `/`. Build it from the **repo root**
(like `samples/GCP/ProcessEngineering`), because it includes `samples/WebClient/FinanceADK`:

```bash
docker build -f samples/GCP/FinanceADK/Dockerfile -t adkfinance .
docker run --rm -p 8080:8080 -e GOOGLE_API_KEY=<YourKey> adkfinance
```

Open <http://localhost:8080/>. Server options go after the image name (e.g. `adkfinance --no-webclient`);
set the port with `-e PORT=...` rather than `-p`/`--port` so the container health check follows it.

**Run with HTTPS** (mount a cert and key):

```bash
docker run --rm -p 8443:8443 -e PORT=8443 -e GOOGLE_API_KEY=<YourKey> \
  -v "$PWD/certs:/certs:ro" -e SSL_CERTFILE=/certs/dev-cert.pem -e SSL_KEYFILE=/certs/dev-key.pem adkfinance
```

**Notes:**

- The image's ENTRYPOINT is `python3 -m finance_api`. Configure it with arguments or environment variables (see Configuration).
- On Cloud Run, `PORT` is injected automatically and TLS is terminated by the platform.

---

## Financial Analytical Methods for Stock Analysis

The financial analytical methods used fall into two main categories: 
**Technical Indicators** (used for market timing and trend analysis) and 
**Risk & Return Models** (used for valuation and risk assessment).

| Method | Category | Description | How to Use (Enrichment) |
| :--- | :--- | :--- | :--- |
| **Simple Moving Average (SMA)** | Technical | A straightforward average of a security's price over a specified number of periods (e.g., the 20-day SMA). It smooths out price fluctuations to show the underlying trend. | Use it to **identify the trend direction** and **dynamic support/resistance levels**. When the price is consistently above the SMA, the trend is bullish; when below, it's bearish. |
| **Relative Strength Index (RSI)** | Technical | A momentum oscillator that measures the speed and change of price movements, calculated on a scale of 0 to 100. | Use it to **identify overbought or oversold conditions**. A reading **above 70** suggests the asset is overbought and may be due for a pullback, while a reading **below 30** suggests it is oversold and may be due for a bounce. |
| **Moving Average Convergence Divergence (MACD)** | Technical | A trend-following momentum indicator that shows the relationship between two exponential moving averages (EMAs) of a security's price. It includes a MACD Line, a Signal Line, and a Histogram. | Use it to **gauge momentum and generate trade signals**. A **positive MACD Histogram** (where the MACD Line is above the Signal Line) suggests upward momentum and a potential buy signal. |
| **On-Balance Volume (OBV)** | Technical | A cumulative volume-based indicator that links volume to price change. It adds volume on up days and subtracts volume on down days. | Use it to **confirm the conviction behind a price trend**. If price rises but **OBV falls**, it suggests a weak move or lack of institutional buyer participation, indicating the price trend may be unreliable or temporary. |
| **Capital Asset Pricing Model (CAPM)** | Risk & Return | A model used to determine the theoretically **required rate of return** for an asset, given its risk relative to the overall market. It is calculated as: $E(R_i) = R_f + \beta_i * (E(R_m) - R_f)$. | Use it to **evaluate if a stock is fairly priced**. If the stock's expected return is **higher** than the CAPM-calculated required return, the stock might be undervalued. |
| **Beta ($\beta$)** | Risk & Return | A measure of the **systematic risk** of a stock—how much the stock's price moves in relation to the overall market (e.g., the FTSE 100). | Use it to **measure sensitivity and risk**. A Beta **greater than 1** means the stock is theoretically more volatile (higher systematic risk) than the market, while a Beta **less than 1** means it is less volatile. |
| **Sharpe Ratio** | Risk & Return | Measures the **excess return** (annualized return minus risk-free rate) per unit of **total risk** (annualized volatility/standard deviation). | Use it to **compare risk-adjusted returns**. A **higher** Sharpe Ratio indicates better performance for the amount of risk taken. |
| **Sortino Ratio** | Risk & Return | Similar to Sharpe, but only penalizes returns for **downside volatility** (risk of negative returns relative to a minimum acceptable return, often the risk-free rate). | Use it to **assess risk-adjusted returns** for risk-averse investors. A **higher** ratio is better, as it ignores "good" volatility from upward movements. |
| **Treynor Ratio** | Risk & Return | Measures the **excess return** (annualized return minus risk-free rate) per unit of **systematic risk** ($\beta$). | Use it to **assess portfolio performance** when the portfolio is a component of a larger, well-diversified portfolio. A **higher** ratio is better. |
| **Jensen's Alpha** | Risk & Return | Measures the **excess return** of an investment compared to its theoretically expected return as predicted by the CAPM. | Use it to **evaluate management skill**. A **positive** Alpha indicates the asset has outperformed the market expectation for its level of risk. |
| **Piotroski F-Score** | Fundamental | A discrete score (0–9) based on nine fundamental criteria related to profitability, leverage/liquidity, and operating efficiency. | Use it to **identify fundamentally strong stocks** (scores 7-9) and avoid weaker ones (scores 0-2). High scores suggest improving financial health. |
| **PEG Ratio** | Fundamental | Price-to-Earnings (P/E) Ratio divided by the annual Earnings Per Share (EPS) growth rate. | Use it to **determine if a stock is fairly valued** based on its expected growth. A PEG Ratio **near or below 1.0** is generally considered favorable. |

---

## Sample Prompts

- "Between the major tech stocks - Apple, Microsoft, Amazon, Google, Tesla, Nvidia - which of these companies is giving the highest return and lowest risk based on the indicators that you support"
- "Calculate the Jensen's Alpha for NVIDIA (NVDA). Assume its actual annualized return is 65%, its Beta is 1.5, the market return is 10%, and the risk-free rate is 4.5%."
- "Calculate the OBV for JPMorgan Chase (JPM) for the 1-year period."
- "Calculate the Price-to-Earnings Ratio for Microsoft (MSFT) and what is its Sharpe Ratio over the last 5 years, assuming a risk-free rate of 4.5%."
- "Calculate the Sortino Ratio for Tesla (TSLA) over the last 3 years using an annual risk-free rate of 4.2%."
- "Build me a diversified portfolio from the FTSE 100"
- "Calculate the Treynor Ratio for Google (GOOGL), assuming its annualized return is 22% and its Beta is 1.05, using a risk-free rate of 4.0%."
- "Can you provide the latest 20-day Simple Moving Average (SMA) for the FTSE 100 (^FTSE) over the past year?"
- "Get the stock price for BP from FTSE100"
- "I need the complete technical indicator data, including the MACD, RSI, and SMA, for Microsoft (MSFT) for the 3-month period."
- "Please check the On-Balance Volume for Alphabet (GOOGL) over the past 3 months."
- "What are the RSI and MACD values for Tesla (TSLA) based on the last 6 months of data?"
- "What is the CAPM of CTSH when compared to the FTSE100 for the last 5 years"
- "What is the PEG Ratio for Netflix (NFLX)?"
- "What is the Piotroski F-Score for Exxon Mobil (XOM)?"
- "What is the correlation matrix for the daily returns of Microsoft (MSFT), Exxon Mobil (XOM), and Visa (V) over the past 5 years?"
- "What is the current On-Balance Volume (OBV) reading for Amazon (AMZN) using the last 2 years of trading data?"
- "Suggest a low-risk, stable portfolio of 10 stocks from the FTSE 100"
- "Build an aggressive (high-risk) portfolio from the NASDAQ-100 using 3 years of data"
- "Recommend a medium-risk portfolio from the S&P 500 — why these stocks, what are the main risks, and what could $10,000 become in 5 years?"
- "Show monthly RSI and MACD trends for AAPL, MSFT and the S&P 500 (^GSPC)"
- "How has volatility trended every 3 months for SPY, QQQ and GLD?"

--- 

## Issues to keep in mind

- The Gemini free tier has low requests-per-minute limits. Calls are retried with backoff, and the portfolio flow now needs only a few model calls, but bursts of questions can still exhaust the quota; the API then returns a `rate_limited` error event. Use a paid key, or spread the load across providers with the [model settings](#models-gemini-and-litellm).
- Yahoo Finance throttles heavy use. Building an S&P 500 portfolio downloads ~500 price histories in one batch plus fundamentals for a short-list; expect 30–90 s.
- The risk-free rate uses US Treasury yields (`^IRX`, falling back to `^TNX`). For FTSE analysis set `RISK_FREE_RATE_OVERRIDE` to a UK rate if precision matters.
- As this sample code is presented for demo purposes only, NO WARRANTY OR OTHER GUARANTEES OF FUNCTIONALITY ARE PROVIDED. See [LICENSE](../../../LICENSE) and [THIRD_PARTY_NOTICES.md](../../../THIRD_PARTY_NOTICES.md) for more details.

### Disclaimer & Trademark Notice

This sample is an independent educational demonstration and is **not financial or investment advice**. `Yahoo Finance`® is a registered trademark of Yahoo Inc.; this project is not affiliated with or endorsed by Yahoo Inc., and `yfinance` is an unofficial open-source library whose use is subject to Yahoo's Terms of Service.
