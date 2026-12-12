# ADK Yahoo Finance Multi-Agent Sample

A stock-market analysis assistant built with [Google ADK](https://google.github.io/adk-docs/) agents and
market data from Yahoo Finance (via the `yfinance` library). Ask questions in a chat, run indicator
trend reports, build or analyse portfolios, follow a watchlist and read the latest news — from a
browser, a REST API or the ADK dev UI.

> Educational demo, run on your own machine. **Not financial advice.**

## Contents

- [Quick start](#quick-start)
- [Features](#features)
- [Using the web client](#using-the-web-client) — [Chat](#chat) · [Trends](#trends) · [Portfolio](#portfolio) · [Watchlist](#watchlist)
- [Running the server](#running-the-server) — options, HTTPS, Docker, ADK dev UI
- [Models (Gemini and LiteLLM)](#models-gemini-and-litellm)
- [Configuration](#configuration)
- [REST API](#rest-api)
- [Troubleshooting](#troubleshooting)
- [Development and tests](#development-and-tests)
- [Reference](#reference) — repository layout, analytical methods, sample prompts
- [Limitations and disclaimer](#limitations-and-disclaimer)

## Quick start

You need [uv](https://docs.astral.sh/uv/) (`brew install uv`, or `curl -LsSf https://astral.sh/uv/install.sh | sh`).
It installs the right Python (3.14, pinned in `.python-version`) and every dependency for you.

```bash
cd samples/GCP/FinanceADK
uv sync
export GOOGLE_API_KEY="your-key-here"   # only for Chat — get one at https://aistudio.google.com/apikey
uv run python -m finance_api
```

Open <http://127.0.0.1:8080/>. **Trends, Portfolio and Watchlist work without a key** — they use
market data only, no AI model. Stop the server with Ctrl+C.

## Features

| | What you get |
| :-- | :-- |
| **Chat** | Ask in plain English. A router agent hands each question to a specialist: the **Calculation agent** (prices, charts, beta, CAPM, Sharpe/Sortino/Treynor, Jensen's alpha, correlation, RSI/MACD/SMA/OBV, P/E, PEG, EBITDA, Piotroski F-Score, company snapshots, news — see [Analytical methods](#analytical-methods)) or the **Portfolio agent** (build a portfolio from an index, or analyse yours). Answers stream in with live agent and tool activity and inline charts and cards |
| **Trends** | Up to 8 stocks or *trackers* (an index such as `^GSPC` or an ETF such as `SPY`) × 13 indicators, reported daily, weekly, monthly, every 3 months or every 6 months, with a rule-based **Buy / Hold / Avoid** card per symbol, a **company snapshot** and **recent news** |
| **Portfolio** | **Build** a diversified, weighted portfolio from the S&P 500, NASDAQ-100, FTSE 100 or Dow Jones for a low / medium / high risk level — explained, risk-rated, back-tested and projected, with a 10-slide **PowerPoint** summary — or **analyse your own holdings** the same way |
| **Watchlist** | The symbols you follow in one table: price, today's move, 52-week range, P/E, dividend yield, next earnings, analyst consensus and the tone of recent news. Saved in your browser |
| **News** | Recent headlines (up to ~6 months) from Yahoo Finance, BBC News and Sky News that name the company, each with a short summary and a ▲ green / ▼ red / ▬ grey arrow for how the story reads for the share price |
| **Glossary** | An ⓘ next to metrics such as Sharpe ratio, beta, maximum drawdown, P/E or dividend yield explains them in plain English |
| **API** | REST + Server-Sent Events (SSE, a standard way for a server to stream updates over HTTP): token-by-token text, agent hand-offs, tool calls and results |
| **Models** | Gemini or any [LiteLLM](https://docs.litellm.ai/docs/providers) provider (Anthropic, OpenAI, Vertex AI, Bedrock, Ollama…), a different model per agent, and a model picker per conversation |
| **Resilience** | Retries with backoff on rate limits, a per-request model-call budget, capped tool output, friendly error events, cached market data |

Trends, Portfolio, Watchlist, news and company snapshots call the Python analytics directly: they are
deterministic, fairly quick and use **no model quota**.

```
                                  ┌──────────────────────────────┐
  browser ── GET / (web client) ─▶│ finance_api (FastAPI/uvicorn)│── ADK Runner ──▶ Finance_Router_Agent
          ── /api/* REST + SSE ──▶│  hosts WebClient/FinanceADK  │                    ├─▶ Financial_Calculation_Agent ─▶ yfinance tools
                                  └──────────────────────────────┘                    └─▶ Portfolio_Agent ─▶ recommend / analyse
                                          │                                                                   (Wikipedia + yfinance)
                                          └── Trends, Portfolio, Watchlist, news: Python analytics, no model
```

---

## Using the web client

The header has four tabs — **Chat**, **Trends**, **Portfolio**, **Watchlist** — each with its own URL
(`/#chat`, `/#trends`, …), and a theme button that cycles **Auto** (follows your system's light/dark
setting) → **Light** → **Dark**. If the server can't be reached, the header says so and opens
**Connection settings** in the sidebar.

### Chat

- **Conversations:** the sidebar's **Recent conversations** lists your last 10 chats; **+ New
  conversation** starts another, × removes one. A copy of each is kept in your browser. The agents'
  own memory of a conversation lives in the server, so after a server restart an old conversation is
  shown from the browser's copy with a note, and your next message starts a new one.
- **Keyboard:** **Enter** sends, **Shift+Enter** adds a line, **↑ / ↓** step through what you've sent
  (↓ past the newest brings back your draft).
- **Suggestions:** a grey completion appears as you type — from your earlier questions, sample
  prompts, finance terms ("Sharpe ratio") and company names ("Coca" → "Coca-Cola"). **Tab** or **→**
  accepts it, **Esc** dismisses it.
- **Replies:** a **Copy** button copies a reply's text; when you scroll up, a round **↓** button jumps
  back to the latest message. Charts, portfolios, news and company snapshots appear as cards inside the
  reply.

Things to try: "Tell me about Coca-Cola", "Any recent news on Tesla and BP?", "Analyse my portfolio
AAPL 40, MSFT 30, KO 30", "Suggest a low-risk portfolio from the FTSE 100". More in
[Sample prompts](#sample-prompts).

### Trends

1. **Pick symbols** (up to 8): type a ticker (`AAPL`, `BP.L` for London) or a company name — the box
   searches as you type ("Co" lists Costco, Coinbase, ConocoPhillips…) — or click a tracker (S&P 500,
   FTSE 100, SPY, QQQ, sector ETFs, gold…). **Enter** adds an exact ticker, or a company name with a
   single match. Each chip is checked: **green ✓** = found (hover for the company name), **red !** =
   not found on Yahoo Finance (remove it before running). If Yahoo's lookup is down, chips stay neutral.
2. **Choose how often** — Daily, Weekly, Monthly, 3 months or 6 months — how many periods, and which
   indicators. In the frequency buttons, the arrow keys move between options.
3. **Run report.** You get, in order:

- **Buy, hold or avoid?** — one card per symbol with the call, a one-line reason and the points for
  (▲) and against (▼). It is rule-based (no AI model) and always uses the latest daily data:

  | Signal | +1 when | −1 when |
  | :-- | :-- | :-- |
  | Long-term trend | price above its 200-day average | below it |
  | Medium-term trend | price above its 50-day average | below it |
  | MACD momentum | MACD histogram positive | negative |
  | RSI | — | above 70 (overbought) |
  | Relative strength | 6-month return beats the benchmark by 2+ points | lags it by 2+ points |
  | Risk-adjusted return | 3-month Sharpe ratio above 1 | below 0 |
  | Distance from high | — | 20% or more below the 52-week high |

  Anything else scores 0. **+3 or more = Buy, −2 or less = Avoid**, anything between = Hold. With fewer
  than 4 signals available (a short history) the card says **Not enough data**. Each card lists its
  four strongest points, flags very volatile stocks (annualised 21-day volatility above 40%) and
  reminds you that an index is bought through a tracker fund. **+ Watchlist** and **Ask in chat** on
  each card take it further.

  ![Trends: buy, hold or avoid](Images/webui_trends_verdict.jpg)

- **Company snapshot** — sector, market cap, P/E (trailing and forward), dividend yield, beta,
  price-to-book, next earnings date, where the price sits in its 52-week range, and the analyst
  consensus (rating, mean price target and implied upside). Indices and ETFs show what Yahoo has for them.

  ![Trends: company snapshot](Images/webui_company_snapshot.jpg)
- **Recent news** — each symbol's latest relevant headlines as links, with a short summary and an
  arrow: **▲ green** if the story reads as good for the share price, **▼ red** if bad, **▬ grey** if
  neutral. See [How news is chosen](#how-news-is-chosen).

  ![Trends: recent news](Images/webui_trends_news.jpg)

- **Summary table** — each symbol's latest value, change over the report, trend (▲ ▼ ▬) and a
  plain-English signal (e.g. RSI *overbought*). **Download CSV** exports every row.

  ![Trends: controls and summary](Images/webui_trends_report.jpg)

- **One chart per indicator** — prices are rebased to 100 so different price levels compare; hover
  for every symbol's value in that period — and a full table per symbol.

  ![Trends: indicator charts](Images/webui_trends_charts.jpg)

  ![Trends: hover read-out](Images/webui_trends_hover.jpg)

Trackers work the same way — here a weekly report of the S&P 500, FTSE 100, QQQ and gold:

![Trends: weekly tracker report](Images/webui_trends_trackers.jpg)

**How indicators are computed:** level indicators (price, RSI, MACD, Bollinger %B, distance from the
50/200-day averages, drawdown from the 52-week high, rolling 63-day beta and Sharpe) are taken on the
last trading day of each period; **period return** is close-to-close from the previous period's end;
**volatility** is the annualised standard deviation of daily returns inside the period (trailing 21
days for daily reports); **volume** is the period's average. The latest period is flagged as in
progress until it closes. Beta is measured against the S&P 500, or the FTSE 100 for `.L` listings.

#### How news is chosen

- **Sources:** Yahoo Finance news for the symbol (its latest ~100 articles — days for heavily covered
  companies, weeks for smaller ones), plus the **BBC News Business** and **Sky News Business** RSS
  feeds. Change or add feeds with `NEWS_RSS_FEEDS`. Ground News isn't included: it has no public feed
  or API.
- **Relevance:** only stories whose headline or summary names the company or ticker are kept,
  headline mentions first. Broker notes about *other* companies ("Barclays' $288 target on Sandisk…")
  are dropped. Duplicates across sources are merged.
- **The arrow is rule-based** — a finance word list over the headline and summary ("beats estimates",
  "upgrade", "buyback" ▲; "misses", "downgrade", "lawsuit", "plunges" ▼, with simple negation). It
  reads the wording, not the economics: "oil falls" scores ▼ even for an airline. A quick guide, not a
  forecast.

### Portfolio

The Portfolio tab has two modes.

#### Build from an index

Choose an index, a look-back (1–5 years), the number of holdings (5–25) and a **risk level**:

| Risk level | Who it is for | Selection | Weighting |
| :-- | :-- | :-- | :-- |
| **Low** — stable return | Capital preservation | beta ≤ 0.9, volatility below the index median, ranked by Sortino then lowest volatility | Inverse volatility |
| **Medium** — higher return | Market-like risk | 0.8 ≤ beta ≤ 1.2, volatility in the lower 80% of the index, ranked by Sharpe | Equal |
| **High** — greater return | Growth, accepts larger swings | beta ≥ 1.2, ranked by return then Sortino | Towards higher Sharpe |

All levels require a positive return and Sharpe ratio, prefer healthy fundamentals (P/E 0–35 and
Piotroski F-Score ≥ 5, when **Check fundamentals** is ticked), skip stocks highly correlated with ones
already chosen, and cap any holding at 15% (1.5× equal weight when only a few stocks qualify). A build
takes **30–90 seconds** the first time (it downloads every constituent's prices); repeats within 15
minutes are instant. (Terms like Sortino, CAPM and in-sample are explained in
[Analytical methods](#analytical-methods).)

![Portfolio: choosing a risk level](Images/webui_portfolio_form.jpg)

The result shows:

- **Why this portfolio** — a headline and the reasons (fit with the risk level, return per unit of
  risk, downside, diversification, financial health, and the selection funnel from every constituent
  down to the chosen few), plus a one-line reason for every holding. All generated from the numbers —
  no AI model.
- **Portfolio vs index** — annual return, volatility, Sharpe ratio, beta and maximum drawdown — and a
  **back-test** chart.
- **Holdings** with weights, sectors and metrics.
- **Risk assessment** — each measure rated Low / Moderate / High: volatility, beta, maximum drawdown,
  1-day and 1-month Value at Risk (VaR: the loss exceeded on only 5% of days), worst month,
  concentration, the largest sector, stress tests (index −10/−20/−30%) and the key risks in plain words.
- **Projections** — what 10,000 (in the index currency) could become after 1, 3 and 5 years: the
  median, the 5th–95th percentile range and the chance of a loss. The expected return comes from CAPM
  (risk-free rate + beta × an equity risk premium, default 5%), deliberately *not* from the back-test.
  Illustrative, not a forecast.
- **Checks** — a *Warning* explains anything that fell short, e.g. too few stocks in the beta band.
- **Recent news on the largest holdings.**

![Portfolio: low-risk FTSE 100 result — why, stats and back-test](Images/webui_portfolio_result.jpg)

![Portfolio: holdings with sectors and the reason for each](Images/webui_portfolio_holdings.jpg)

![Portfolio: risk assessment](Images/webui_portfolio_risk.jpg)

![Portfolio: projected outcomes](Images/webui_portfolio_projections.jpg)

![Portfolio: high-risk NASDAQ-100 result](Images/webui_portfolio_high_risk.jpg)

> The back-test is **in-sample**: the holdings were chosen using the same period, so it flatters the
> portfolio.

**Download executive summary (PowerPoint)** builds a 10-slide deck from the same result, with native,
editable charts and speaker notes:

| Slide | Content |
| :-- | :-- |
| 1 | Title, headline, check status and overall risk rating |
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

An example deck — a low-risk FTSE 100 portfolio from live data on 11 December 2026 — is in
[`examples/portfolio_ftse100_low_example.pptx`](examples/portfolio_ftse100_low_example.pptx).

#### Analyse my holdings

Type the holdings you have, one per line or comma-separated: `AAPL 40, MSFT 30, KO 20, XOM 10`.
Weights can be percentages, money amounts or any units — they're scaled to 100% — or left out for equal
weights. Choose what to compare with (**Auto** picks the FTSE 100 when most holdings are `.L`
listings, otherwise the S&P 500) and a look-back. You get the same statistics, back-test, risk
assessment, projections and news as a built portfolio, plus checks for a large single position (over
25%), one sector over 40% and holdings that move together. Symbols without enough price history are
listed and left out; a holding listed partway through the period counts from its first price (the
others' weights are scaled up until then). The back-test holds your current weights over the past
period — a description of the past, not a recommendation. Under the results, **Add holdings to
watchlist** and **Open in Trends** carry the holdings over.

![Portfolio: analysing your own holdings](Images/webui_portfolio_analyse.jpg)

### Watchlist

Add symbols (several at once: `AAPL MSFT KO`) to see them in one table: price, today's move, where the
price sits in its 52-week range, P/E, dividend yield, next earnings date, the analyst consensus with
implied upside, and a ▲ / ▼ count of recent headlines. Click a symbol for its full company snapshot and
news; **Trends** opens it in a trend report. Click a column heading to sort by it (again to reverse;
**Back to your order** undoes it). From the second day you use it, a **Since your last visit** line
shows how each price has moved since then. Up to 24 symbols, saved in this browser only.
**Refresh** reloads the data. Company cards in Trends and Chat, and portfolio results, have a
**+ Watchlist** button too.

![Watchlist](Images/webui_watchlist.jpg)

### Dark theme and phones

![Dark theme](Images/webui_trends_dark.jpg)

<p>
  <img src="Images/webui_mobile_trends.jpg" alt="Trends on a phone" width="280">
  &nbsp;
  <img src="Images/webui_mobile_portfolio.jpg" alt="Portfolio on a phone" width="280">
</p>

To use the app from a phone on the same network, start the server with `-s 0.0.0.0` and set
`FINANCE_API_KEY` (with a key, any host name is accepted). Open `http://<computer's address>:8080/`
on the phone and enter the key under **Connection settings**. Without a key you can list the address
in `ALLOWED_HOSTS` instead (for example `ALLOWED_HOSTS=192.168.1.20`), but then anyone on your network
can use your model quota.

---

## Running the server

```bash
uv run python -m finance_api                          # http://127.0.0.1:8080/
uv run python -m finance_api -s 0.0.0.0 -p 9000       # listen on another address / port
uv run python -m finance_api --help                   # every option
```

The server hosts the web client at `/` and the API under `/api/` (interactive API docs at `/docs`).
`uv run <command>` runs anything inside the project's environment, so there's no virtualenv to activate.

| Option | Environment variable, default | Purpose |
| :-- | :-- | :-- |
| `-s` / `--server` / `--host HOST` | `HOST`, `127.0.0.1` | Address to listen on (`0.0.0.0` = all interfaces) |
| `-p` / `--port PORT` | `PORT`, `8080` | TCP port |
| `--uds PATH` | `UNIX_SOCKET` | Listen on a Unix domain socket instead of host/port |
| `--certfile F --keyfile F` | `SSL_CERTFILE`, `SSL_KEYFILE` | Serve HTTPS |
| `--webclient-dir DIR` | `WEBCLIENT_DIR`, `samples/WebClient/FinanceADK/public` | Web client folder to host |
| `--no-webclient` | — | API only |
| `--log-level LEVEL` | `UVICORN_LOG_LEVEL`, `info` | Server log level (`debug`, `info`, `warning`, …) |

### HTTPS

```bash
./scripts/make_dev_cert.sh               # writes certs/dev-cert.pem + certs/dev-key.pem (git-ignored; valid 30 days)
uv run python -m finance_api --certfile certs/dev-cert.pem --keyfile certs/dev-key.pem
```

Open <https://127.0.0.1:8080/> and accept the browser's warning about the self-signed certificate. In
production, terminate TLS at a load balancer or Cloud Run and leave `SSL_*` unset.

### Serving the web client from somewhere else

The client is plain static files, so any web server can host a copy and point it at a Finance server.
See [samples/WebClient/FinanceADK](../../WebClient/FinanceADK/README.md).

### Docker

The image runs the server with the web client. Build it from the **repository root**, because it
includes `samples/WebClient/FinanceADK`:

```bash
# from the repository root (three levels up from samples/GCP/FinanceADK)
docker build -f samples/GCP/FinanceADK/Dockerfile -t adkfinance .
docker run --rm -p 8080:8080 -e GOOGLE_API_KEY="your-key-here" adkfinance
```

Open <http://localhost:8080/>. The container listens on all interfaces, so without `FINANCE_API_KEY`
it logs a warning about a non-loopback address — expected for local use. Server options go after the image name (`adkfinance --no-webclient`);
set the port with `-e PORT=…` rather than `--port` so the container health check follows it.

With HTTPS: run `./scripts/make_dev_cert.sh` in `samples/GCP/FinanceADK` first (it writes `certs/`
there), then from the repository root mount it:

```bash
docker run --rm -p 8443:8443 -e PORT=8443 -e GOOGLE_API_KEY="your-key-here" \
  -v "$PWD/samples/GCP/FinanceADK/certs:/certs:ro" \
  -e SSL_CERTFILE=/certs/dev-cert.pem -e SSL_KEYFILE=/certs/dev-key.pem adkfinance
```

On Linux the container user can't read the key file (the script makes it owner-only): for this local
development certificate, `chmod 644 certs/dev-key.pem` first.

On Cloud Run, `PORT` is injected, TLS is handled by the platform, and any host name is accepted.
Set `FINANCE_API_KEY` there.

### ADK dev UI

```bash
uv run adk web                           # from samples/GCP/FinanceADK; open http://localhost:8000, pick "finance_agents"
```

It loads `finance_agents.agent.root_agent` — the same agents, in ADK's own debugging UI.

---

## Models (Gemini and LiteLLM)

Each agent's model is set by name. Plain names (`gemini-3.5-flash-lite`) use Gemini directly;
provider-prefixed names go through [LiteLLM](https://docs.litellm.ai/docs/providers), a library that
gives one interface to many providers — `anthropic/…`, `openai/…`, `vertex_ai/…`, `bedrock/…`,
`azure/…`, or a local model with `ollama_chat/…`. Set the provider's usual key (`ANTHROPIC_API_KEY`,
`OPENAI_API_KEY`, `OLLAMA_API_BASE`, …) alongside.

Two ways to use several models, which combine:

- **A model per agent.** `FINANCE_MODEL` is the default; `FINANCE_MODEL_ROUTER`,
  `FINANCE_MODEL_CALCULATION` and `FINANCE_MODEL_PORTFOLIO` override it for one agent — for example a
  small, fast model for routing and a stronger one for analysis:

  ```bash
  FINANCE_MODEL=gemini-3.5-flash-lite \
  FINANCE_MODEL_ROUTER=anthropic/claude-haiku-5-5 \
  FINANCE_MODEL_PORTFOLIO=openai/gpt-5 \
  ANTHROPIC_API_KEY=… OPENAI_API_KEY=… GOOGLE_API_KEY=… \
  uv run python -m finance_api
  ```

- **A model per conversation.** `FINANCE_MODELS` lists extra models users may choose; the web client
  then shows a **Model** picker in the sidebar. Choosing one runs every agent in that conversation on
  it (the history carries over if you switch). Over REST, pass `"model": "<name>"` to `/api/chat` or
  `/api/chat/stream`; only listed models are accepted (400 otherwise), so callers can't run up costs on
  an arbitrary model.

  ```bash
  FINANCE_MODELS=anthropic/claude-sonnet-5-5,openai/gpt-5,ollama_chat/llama3.2 \
  uv run python -m finance_api
  ```

**Vertex AI instead of an API key:** `GOOGLE_GENAI_USE_VERTEXAI=TRUE GOOGLE_CLOUD_PROJECT=<project id>
GOOGLE_CLOUD_LOCATION=<region, e.g. europe-west2>`, after `gcloud auth application-default login`.

Tool-calling quality varies: small local models may route or call tools less reliably than Gemini,
Claude or GPT models.

## Configuration

All settings are environment variables. The common ones:

| Variable | Default | Purpose |
| :-- | :-- | :-- |
| `GOOGLE_API_KEY` | — | Gemini API key for Chat (or use Vertex AI — see [Models](#models-gemini-and-litellm)) |
| `FINANCE_MODEL` | `gemini-3.5-flash-lite` | Default model for every agent |
| `FINANCE_MODEL_ROUTER` / `_CALCULATION` / `_PORTFOLIO` | `FINANCE_MODEL` | A different model for one agent |
| `FINANCE_MODELS` | — | Comma-separated extra models users can pick per conversation |
| `FINANCE_API_KEY` | — | If set, `/api/*` (except `/api/health`) requires `X-API-Key: <key>` or `Authorization: Bearer <key>`. **Set it whenever others can reach the server** — the server warns at start-up if it listens on a non-local address without one |
| `ALLOWED_HOSTS` | local names | Without an API key the server only answers requests addressed to `localhost` / `127.0.0.1` / `[::1]`, so a web page can't reach it through DNS rebinding. Add a LAN address here, or `*`. When unset, any host is accepted on Cloud Run or when `FINANCE_API_KEY` is set |
| `CORS_ORIGINS` | local origins | Origins of client pages hosted elsewhere that may call the API (comma-separated, or `*`). Not needed for the client the server hosts |
| `NEWS_RSS_FEEDS` | BBC News + Sky News business | News feeds as comma-separated `Name\|URL` pairs, or `none` |
| `NEWS_WINDOW_DAYS` / `NEWS_CACHE_SECONDS` | `183` / `1800` | Oldest headline kept (at most 366 days); how long fetched news is reused |
| `SNAPSHOT_CACHE_SECONDS` | `3600` | How long company snapshots are reused |
| `PORTFOLIO_CACHE_SECONDS` | `900` | How long built portfolios are reused |
| `MAX_SESSIONS` | `200` | Conversations kept in memory; the least recently used are dropped beyond this |
| `EQUITY_RISK_PREMIUM` | `0.05` | Equity risk premium (decimal) for CAPM projections |
| `RISK_FREE_RATE_OVERRIDE` | — | Fixed risk-free rate as a decimal, e.g. `0.045` (tool parameters take percent: `risk_free_rate_percent=4.5`) |
| `LOGLEVEL` | `WARNING` | Python logging level for the agents and analytics |

The server options (`HOST`, `PORT`, `UNIX_SOCKET`, `SSL_CERTFILE`, `SSL_KEYFILE`, `WEBCLIENT_DIR`,
`UVICORN_LOG_LEVEL`) are listed under [Running the server](#running-the-server).

<details>
<summary><b>Advanced settings</b> — limits, retries, portfolio tuning</summary>

| Variable | Default | Purpose |
| :-- | :-- | :-- |
| `LLM_RETRY_ATTEMPTS` / `LLM_RETRY_INITIAL_DELAY` / `LLM_RETRY_MAX_DELAY` | `5` / `2` / `60` | Retries on 408/429/5xx from the model (the delays apply to Gemini; LiteLLM uses only the attempt count) |
| `LLM_TEMPERATURE` / `LLM_MAX_OUTPUT_TOKENS` | `0.2` / `8192` | Model sampling settings |
| `MAX_LLM_CALLS` | `40` | Per-request cap on model calls |
| `MAX_CONCURRENT_RUNS` / `REQUEST_TIMEOUT_SECONDS` | `8` / `600` | Concurrent chats; time limit per request |
| `MAX_CONCURRENT_DATA_JOBS` | `4` | Worker threads for trend / portfolio / news / PowerPoint jobs |
| `TOOL_THREAD_POOL_SIZE` | `8` | Worker threads for the agents' (blocking) tools |
| `PING_SECONDS` | `15` | Keep-alive comment on the SSE stream, so proxies don't drop long requests |
| `MAX_MESSAGE_CHARS` | `4000` | Longest chat message accepted |
| `MAX_TOOL_DATA_CHARS` | `60000` | Largest tool result sent to the client in a `tool_result` event |
| `MAX_CHART_POINTS` / `MAX_OHLCV_ROWS` / `MAX_COMPARE_SYMBOLS` | `260` / `260` / `25` | Caps on tool output sizes |
| `TRENDS_MAX_SYMBOLS` | `8` | Symbols per trend report (8 is the maximum: one chart colour each) |
| `PORTFOLIO_MAX_WEIGHT` | `0.15` | Per-holding cap for risk-level portfolios |
| `PORTFOLIO_FETCH_WORKERS` / `PORTFOLIO_MAX_SYMBOLS` / `PORTFOLIO_MIN_OBSERVATIONS` | `6` / `520` / `120` | Parallel downloads, universe size cap, minimum days of history per stock |
| `PORTFOLIO_BUCKET_SIZE` / `PORTFOLIO_FUNDAMENTALS_SHORTLIST` | `10` / `20` | Chat's two-bucket portfolio (`build_index_portfolio`): holdings per bucket; stocks whose fundamentals are fetched |
| `MIN_RETURNS_LENGTH` / `EXPECTED_COUNT_TOTAL` | `10` / 2 × bucket size | Two-bucket portfolio: fewest daily returns a stock needs; how many holdings the QA review expects |
| `BETA_HIGH_MIN` / `BETA_LOW_MAX` / `MAX_AVG_CORR` | `1.2` / `1.0` / `0.4` | Chat's two-bucket portfolio: beta thresholds and the correlation limit. The Portfolio tab's risk levels use their own fixed bands (`RISK_PROFILES` in `portfolio_agent.py`) |
| `INDEX_CACHE_TTL_SECONDS` / `INDEX_FAILURE_CACHE_TTL_SECONDS` | `43200` / `900` | Cache for index constituents scraped from Wikipedia; after a failed scrape, the bundled snapshot is used this long before retrying |
| `WIKIPEDIA_TIMEOUT` | `15` | Seconds to wait for Wikipedia |
| `FINANCE_APP_NAME` | `finance_agents` | ADK app name for sessions |

</details>

---

## REST API

Full request and response schemas are at `/docs` on a running server.

| Method | Path | Description |
| :-- | :-- | :-- |
| `GET` | `/api/health` | Liveness (never needs the API key) |
| `GET` | `/api/info` | Model, agents, sample prompts |
| `POST` | `/api/sessions` | `{user_id?, session_id?}` → `{session_id, user_id}` |
| `GET` | `/api/sessions/{id}?user_id=` | Conversation history |
| `DELETE` | `/api/sessions/{id}?user_id=` | Delete a conversation |
| `POST` | `/api/chat` | `{message, session_id?, user_id?, model?}` → `{session_id, user_id, reply, agent, model, tool_calls, errors, stats}` |
| `POST` | `/api/chat/stream` | Same body; responds with an SSE stream (below) |
| `GET` | `/api/markets/options` | Trend frequencies, indicators, trackers, indices, risk levels and portfolio periods — the valid values for the requests below |
| `POST` | `/api/trends` | `{symbols[1–8], frequency?, indicators?, periods?, benchmark?}` → trend report with a Buy / Hold / Avoid `verdict` per symbol. `frequency`: `daily`, `weekly`, `monthly` (default), `quarterly` (the UI's "3 months"), `semiannual` ("6 months") |
| `GET` | `/api/symbols/search?q=…&limit=8` (`limit` ≤ 10) | Tickers matching a ticker or company name, best first; `exact` when `q` is itself a ticker |
| `GET` | `/api/symbols/validate?symbols=A,B` | Up to 8 symbols → `{results: {SYMBOL: {valid, name, exchange, type}}}` |
| `GET` | `/api/company?symbols=A,B` | Up to 8 symbols → company snapshot: profile, price, market cap, P/E, dividend yield (decimal), beta, 52-week range and position, next earnings, analyst consensus |
| `GET` | `/api/news?symbols=A,B&limit=5` (`limit` ≤ 10) | Up to 8 symbols → relevant headlines with `title`, `url`, `publisher`, `published`, `summary`, `sentiment.label` and per-symbol `counts` |
| `POST` | `/api/portfolio/recommend` | `{index, risk_level?, period?, holdings?, include_fundamentals?, risk_free_rate_percent?}` → portfolio with `why`, stats, back-test, `risk_assessment`, `projections`, checks. `index`: `SP500`, `NASDAQ100`, `FTSE100`, `DOWJONES` (names like "S&P 500" also work); `risk_level`: `low` / `medium` (default) / `high`; `period`: `1y`, `2y` (default), `3y`, `5y`; `holdings`: 5–25 (default 12). Cached 15 min |
| `POST` | `/api/portfolio/report.pptx` | Same body → executive-summary PowerPoint |
| `POST` | `/api/portfolio/analyse` | `{holdings, benchmark?, period?}` → your portfolio's stats, back-test, risk and projections. `holdings`: `"AAPL 40, MSFT 30"`, `{"AAPL": 40}`, `[{"symbol", "weight"}]` or `["AAPL", "MSFT"]` (equal weights), 2–30 holdings; `benchmark`: `auto` (default) or an index key |

Errors come back as `{"detail": "<message>"}`: **400** bad input, **401** missing API key, **404** no
data or unknown session, **413** message longer than `MAX_MESSAGE_CHARS`, **422** empty or malformed
body, **503** an upstream source (Yahoo, Wikipedia, news feeds) is unreachable. `/api/chat` also
returns **409** (the session is still answering another message), **429** (model rate limit) and
**502** (model or data failure) — but if some answer text was produced it returns 200 with the
problems in `errors[]`. Internal error details are logged with a reference, never sent to the client.

Examples:

```bash
# Trend report
curl -X POST http://127.0.0.1:8080/api/trends -H 'Content-Type: application/json' \
  -d '{"symbols": ["AAPL", "^GSPC"], "frequency": "quarterly", "indicators": ["return", "rsi", "beta"]}'

# Analyse your own holdings
curl -X POST http://127.0.0.1:8080/api/portfolio/analyse -H 'Content-Type: application/json' \
  -d '{"holdings": "AAPL 40, MSFT 30, KO 20, XOM 10"}'

# Executive-summary PowerPoint
curl -X POST http://127.0.0.1:8080/api/portfolio/report.pptx -H 'Content-Type: application/json' \
  -d '{"index": "FTSE100", "risk_level": "low"}' -o ftse100_low.pptx

# Streaming chat
curl -N -X POST http://127.0.0.1:8080/api/chat/stream -H 'Content-Type: application/json' \
  -d '{"message": "What are the RSI and MACD values for TSLA over 6 months?"}'
```

### Streaming events

Each SSE event has an `event:` name and a JSON `data:` line:

| Event | Payload | Meaning |
| :-- | :-- | :-- |
| `session` | `{session_id, user_id, model}` | Always first; reuse `session_id` for follow-ups |
| `agent` | `{name}` | The active agent changed |
| `transfer` | `{from, to}` | The router handed the turn to a specialist |
| `tool_call` | `{id, name, args, agent}` | A tool started |
| `tool_result` | `{id, name, agent, ok, error?, data? \| chart? \| portfolio? \| risk_portfolio? \| news? \| company?}` | A tool finished; `chart`, `portfolio`, `risk_portfolio`, `news` and `company` are structured for drawing cards |
| `text_delta` | `{agent, text}` | Streamed text chunk |
| `message` | `{agent, text}` | Complete text of one model message (replaces the deltas) |
| `error` | `{code, message, ref?}` | `rate_limited`, `llm_call_limit`, `auth`, `model_unavailable`, `model_error`, `timeout`, `busy`, `internal`; `ref` matches the server log line |
| `done` | `{model, elapsed_ms, llm_calls, tokens, final_agent, final_text}` | Always last |

A `: ping` comment is sent every `PING_SECONDS` so proxies keep long requests open.

### Conversations (sessions)

Conversations are held in the server's memory: they're lost on restart, not shared between server
processes, and the least recently used are dropped beyond `MAX_SESSIONS`. To keep them in a database,
`create_app()` takes any ADK session service. Add ADK's database extra and an async driver
(`uv add "google-adk[db]" aiosqlite`), then run this instead of `python -m finance_api`:

```python
# serve.py — the Finance API with conversations kept in a database
import uvicorn
from google.adk.sessions import DatabaseSessionService
from finance_api.server import create_app

app = create_app(session_service=DatabaseSessionService(db_url="sqlite+aiosqlite:///./finance_sessions.db"))
uvicorn.run(app, host="127.0.0.1", port=8080)
```

The URL must name an async driver: `sqlite+aiosqlite://`, `postgresql+asyncpg://` or
`mysql+aiomysql://`. On Google Cloud, `VertexAiSessionService` keeps sessions in Vertex AI Agent Engine.

---

## Troubleshooting

| Symptom | Cause and fix |
| :-- | :-- |
| Chat replies with an `auth` or `model_unavailable` error | `GOOGLE_API_KEY` is missing or wrong, or that model isn't enabled for your key. Trends, Portfolio and Watchlist still work |
| Chat says `rate_limited` | The model's free tier allows few requests per minute. Wait a minute, use a paid key, or spread agents across providers ([Models](#models-gemini-and-litellm)) |
| `address already in use` on start | Another program uses port 8080: `uv run python -m finance_api -p 9000` |
| The header says the API can't be reached | Check the address under **Connection settings**. For a client hosted elsewhere, start the server with `CORS_ORIGINS=<that page's origin>` |
| `Invalid host header` (400) | You reached the server by a name other than `localhost` / `127.0.0.1` without an API key. Set `FINANCE_API_KEY`, or add the name to `ALLOWED_HOSTS` |
| Browser warns about the certificate | Expected with the self-signed development certificate; it also expires after 30 days — run `make_dev_cert.sh` again |
| A symbol shows **red !** or "no data" | Yahoo doesn't know it. London listings need `.L` (`BP.L`), indices `^` (`^GSPC`) |
| "unavailable right now" (503) for symbols, news or company data | Yahoo or a news feed is unreachable or throttling; try again in a minute. Index constituents fall back to a bundled snapshot when Wikipedia is down. `uv run python -m finance_agents.index_symbols --refresh` prints a fresh snapshot to paste over `FALLBACK_SYMBOLS` in `finance_agents/index_symbols.py` |
| A portfolio takes a minute | Normal for the first build: hundreds of price histories are downloaded ([Portfolio](#portfolio)) |
| Web-client tests are skipped | Node.js isn't installed; the Python tests still run |

---

## Development and tests

```bash
uv run pytest                            # no API key or network needed
```

CI runs the same (`uv sync --locked`, then `uv run --locked pytest tests/ -q`) in the
`finance_adk_tests` job, plus a Docker build with smoke checks of the hosted client and API. Node.js is
used for the web-client tests when installed. To add or upgrade a dependency, use `uv add <package>` or
`uv lock --upgrade-package <package>` and commit both `pyproject.toml` and `uv.lock`.

<details>
<summary><b>What each test file covers</b></summary>

| File | Covers |
| :-- | :-- |
| `tests/test_calculation_tools.py` | Every calculation tool against a fake yfinance (`tests/fakes.py`) with synthetic prices and known betas: beta/CAPM/Sharpe/Sortino/Treynor/Jensen maths, units, custom periods, rate-limit retry, technicals, fundamentals, output caps |
| `tests/test_portfolio_and_index.py` | `build_index_portfolio` and `recommend_portfolio` end-to-end on synthetic indices (beta bands, risk ordering, weights and caps, warnings, back-test, fundamentals) and the Wikipedia scraper |
| `tests/test_portfolio_insights.py` | The "why", risk assessment, projections and the PowerPoint (10 slides, native charts, notes, nothing off-slide) |
| `tests/test_new_features.py` | Own-portfolio analysis (parsing, rescaling, missing symbols, benchmark choice), company snapshots (units, ETFs, outages), their API routes and chat tools, and the watchlist / money-format / glossary helpers under Node |
| `tests/test_review_fixes.py` | Sharpe on simple returns, RSI of a flat series, drawdown from the starting value, the in-memory session cap, the trusted-host check, symbol-directory retry |
| `tests/test_review_fixes_2.py` | Holdings parsing speed and limits, returns across another exchange's holidays, holdings listed partway through, naive news timestamps, keeping busy sessions, not caching empty snapshots |
| `tests/test_trends.py` | Trend engine: every frequency, warm-up history, one batched download, beta recovery, MACD, edge cases, partial periods, trend/signal rules, validation |
| `tests/test_news.py` | News sentiment and negation, summaries, relevance and broker notes, RSS parsing and feed config, window / de-duplication / unsafe links, outages and failed-feed back-off, caching, `/api/news`, the chat tool |
| `tests/test_symbol_search.py` | Symbol search ranking, validation, caching, Yahoo outage → 503, the `/api/symbols/*` endpoints |
| `tests/test_api_markets.py` | `/api/markets/options`, `/api/trends`, `/api/portfolio/*`: success, validation, caching, de-duplicated concurrent builds, API-key auth, no internal error text reaching clients |
| `tests/test_api_streaming.py` | The real agent tree driven by a scripted fake model: routing, per-turn re-routing, SSE stream, history, rate-limit errors, auth, session-lock cleanup |
| `tests/test_multi_model.py` | Per-agent and per-conversation models, unlisted models refused, history kept when switching, concurrent conversations |
| `tests/test_hosting.py` | Hosting the web client (API routes first, nothing outside the folder), API-only mode, CORS, command-line options |
| `tests/test_server_units.py` | ADK event → SSE translation, error mapping, SSE framing, model factory, config helpers |
| `tests/test_tools_offline.py` | Ticker normalisation, index aliases, snapshot fallback, portfolio selection and review rules |
| `tests/test_webclient_markdown.py` | The client's Markdown renderer under Node: injection payloads, links, tables |
| `tests/test_webclient_trends.py` | Trends period alignment across trading calendars, under Node |
| `tests/test_webclient_composer.py` | Chat box history and predictive text, under Node |

</details>

---

## Reference

### Repository layout

```
samples/GCP/FinanceADK/
├── Dockerfile
├── pyproject.toml / uv.lock        # dependencies (uv); .python-version pins Python 3.14
├── finance_agents/                 # ADK agents and analytics (adk web loads finance_agents.agent.root_agent)
│   ├── agent.py                    # router agent
│   ├── calculation_agent.py        # market-data / metrics tools + Calculation agent
│   ├── portfolio_agent.py          # build_index_portfolio, recommend_portfolio (risk levels) + Portfolio agent
│   ├── portfolio_analysis.py       # analyse_portfolio: the user's own holdings
│   ├── portfolio_insights.py       # why / risk assessment / projections
│   ├── report_pptx.py              # executive-summary PowerPoint (python-pptx, native charts)
│   ├── review_agent.py             # deterministic portfolio checks
│   ├── trends.py                   # trend-report engine and Buy / Hold / Avoid verdicts
│   ├── company.py                  # company snapshots
│   ├── news.py                     # headlines (Yahoo + BBC / Sky RSS), summaries, sentiment
│   ├── index_symbols.py            # S&P 500 / NASDAQ-100 / FTSE 100 / Dow constituents
│   ├── symbol_search.py            # ticker / company-name lookup and validation
│   ├── market_data.py              # yfinance helpers, units, JSON safety
│   └── config.py                   # model factory (Gemini / LiteLLM), retries, limits, logging
├── finance_api/server.py           # the server: REST + SSE API, hosts the web client
├── scripts/make_dev_cert.sh        # self-signed certificate for local HTTPS
├── tests/                          # pytest suite (no network or API key needed)
├── examples/                       # example executive-summary PowerPoint
└── Images/                         # README screenshots

samples/WebClient/FinanceADK/public/  # the web client (static files, no build step)
├── index.html, styles.css, app.js    # shell, tabs, chat view, theme, connection settings
├── trends.js, portfolio.js, watchlist.js
├── company.js, news.js, glossary.js  # snapshot cards, news cards, ⓘ explanations
├── actions.js                        # + Watchlist / Trends / Ask in chat buttons on cards
├── composer.js                       # chat-box history and predictive text
└── charts.js, markdown.js            # inline-SVG charts, safe Markdown renderer
```

### Analytical methods

| Method | Category | What it measures | How to read it |
| :--- | :--- | :--- | :--- |
| **Simple Moving Average (SMA)** | Technical | Average price over N periods (e.g. 50 or 200 days), smoothing out noise | Price above the SMA suggests an uptrend, below a downtrend |
| **Relative Strength Index (RSI)** | Technical | Momentum on a 0–100 scale: recent gains vs losses (14-day, Wilder) | Above 70 is called overbought, below 30 oversold |
| **MACD** | Technical | The gap between the 12- and 26-day exponential moving averages, with a 9-day signal line | MACD above its signal line (positive histogram) = upward momentum |
| **On-Balance Volume (OBV)** | Technical | Running total of volume, added on up days and subtracted on down days | Price rising while OBV falls suggests a weak move |
| **Bollinger %B** | Technical | Where the price sits within its 20-day bands (0 = lower band, 1 = upper) | Near or above 1 = stretched high; near or below 0 = stretched low |
| **CAPM** | Risk & return | Required return for the market risk taken: $E(R_i) = R_f + \beta_i (E(R_m) - R_f)$ | A benchmark for what a stock "should" return; used here for projections |
| **Beta ($\beta$)** | Risk & return | Sensitivity to the market (S&P 500, or FTSE 100 for `.L` listings) | Above 1 moves more than the market, below 1 less |
| **Sharpe ratio** | Risk & return | Return above the risk-free rate per unit of total volatility (from simple daily returns, annualised) | Higher is better; above 1 is good |
| **Sortino ratio** | Risk & return | Like Sharpe, but only downside volatility counts as risk | Higher is better |
| **Treynor ratio** | Risk & return | Return above the risk-free rate per unit of beta | Higher is better; for a holding inside a diversified portfolio |
| **Jensen's alpha** | Risk & return | Return above what CAPM predicts for the stock's beta | Positive = beat the market for its risk |
| **Maximum drawdown** | Risk | Largest fall from a peak to a later low, counted from the starting value | The worst loss a buyer at the top would have seen |
| **Value at Risk (VaR)** | Risk | The loss exceeded on only 5% of days (historical, 95%); expected shortfall is the average loss on those days | Bigger = more tail risk |
| **Piotroski F-Score** | Fundamental | 0–9 score from nine profitability, leverage/liquidity and efficiency checks | 7–9 strong, 0–2 weak |
| **PEG ratio** | Fundamental | P/E divided by annual earnings growth | Near or below 1 is generally considered good value for the growth |

### Sample prompts

- "Tell me about Coca-Cola and Pepsi — dividend yield, P/E and what analysts think"
- "Any recent news on Tesla and BP?"
- "Analyse my portfolio: AAPL 40, MSFT 30, KO 20, XOM 10. What are the main risks?"
- "Suggest a low-risk, stable portfolio of 10 stocks from the FTSE 100"
- "Build an aggressive (high-risk) portfolio from the NASDAQ-100 using 3 years of data"
- "Recommend a medium-risk portfolio from the S&P 500 — why these stocks, what are the main risks, and what could $10,000 become in 5 years?"
- "Show monthly RSI and MACD trends for AAPL, MSFT and the S&P 500 (^GSPC)"
- "How has volatility trended every 3 months for SPY, QQQ and GLD?"
- "Between Apple, Microsoft, Amazon, Google, Tesla and Nvidia, which has the highest return for the lowest risk?"
- "Calculate the Sortino ratio for Tesla (TSLA) over the last 3 years using an annual risk-free rate of 4.2%."
- "What is the CAPM expected return of CTSH compared with the FTSE 100 over the last 5 years?"
- "Calculate Jensen's alpha for NVIDIA: actual return 65%, beta 1.5, market return 10%, risk-free rate 4.5%."
- "What is the Piotroski F-Score for Exxon Mobil (XOM)?"
- "What is the PEG ratio for Netflix (NFLX)?"
- "What is the correlation matrix of daily returns for MSFT, XOM and V over the past 5 years?"
- "What is the current On-Balance Volume for Amazon (AMZN) over the last 2 years?"
- "Get the stock price for BP from the FTSE 100"

<details>
<summary><b>Changes from the original version of this sample</b></summary>

| Area | Problem | Fix |
| :-- | :-- | :-- |
| Index symbols | `pd.read_html(r.text)` treats literal HTML as a file path in pandas 3, so S&P 500 / FTSE scrapes always failed | Parse via `io.StringIO` |
| Index symbols | Wikipedia pages and headers moved; `BRK.B` / `BT.A` aren't Yahoo tickers; spoofed browser User-Agent | Ordered source pages, normalised columns, ticker normalisation, row-count checks, descriptive User-Agent, 12 h cache, dated fallback snapshot |
| Routing | The root agent sent every request to a portfolio flow and named an agent that didn't exist | `Finance_Router_Agent` with exact specialist names |
| Routing | Follow-ups stayed with whichever specialist replied last | Each turn starts at the router (covered by a test) |
| Limits | The portfolio flow passed every stock's daily returns through the model (hundreds of KB) | Built server-side; ~6 KB to the model |
| Limits | No retry on 429/503; unbounded tool outputs | Backoff retry, call budget, output caps and downsampling |
| Tools | yfinance MultiIndex columns crashed indicators and charts; outdated statement row names broke 2 of 9 Piotroski checks | Flattening helpers; current row names with fallbacks |
| Tools | Rates in mixed units; NaN broke JSON; one bad symbol could raise | Rates explicitly in percent; `tool_guard` returns JSON-safe data and errors as data |
| Docker | The entrypoint imported a module and exited | The image runs the server with a health check |

</details>

---

## Limitations and disclaimer

- Market data comes from Yahoo Finance through the unofficial `yfinance` library: it can be delayed,
  incomplete or throttled under heavy use.
- The risk-free rate uses US Treasury yields (`^IRX`, falling back to `^TNX`), also for FTSE analysis;
  set `RISK_FREE_RATE_OVERRIDE` to a UK rate if precision matters.
- Back-tests describe the past (and for built portfolios are in-sample); projections are illustrative;
  verdicts and news arrows are simple rules. None of it is a forecast.
- This sample is provided for demonstration only, with NO WARRANTY OR GUARANTEE OF FUNCTIONALITY. See
  [LICENSE](../../../LICENSE) and [THIRD_PARTY_NOTICES.md](../../../THIRD_PARTY_NOTICES.md).

This is an independent educational demonstration and is **not financial or investment advice**.
`Yahoo Finance`® is a registered trademark of Yahoo Inc.; this project is not affiliated with or
endorsed by Yahoo Inc., and `yfinance` is an unofficial open-source library whose use is subject to
Yahoo's Terms of Service.
