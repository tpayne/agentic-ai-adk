# ADK Yahoo Finance Multi-Agent Sample

A multi-agent [Google ADK](https://google.github.io/adk-docs/) application for stock-market analysis,
backed by `yfinance`. It runs three ways:

1. **Stand-alone web client + REST/SSE API** (`finance_api/` + `webclient/`) — no ADK web UI needed.
2. **ADK dev UI** (`adk web`) — unchanged; it loads `finance_agents.agent.root_agent`.
3. **Docker / Cloud Run** — the image runs the API server and serves the web client.

## Features

- **Router agent** (`Finance_Router_Agent`) that classifies every user turn and hands it to one specialist:
  - `Financial_Calculation_Agent` — prices, history, charts, index constituents, beta/CAPM,
    Sharpe/Sortino/Treynor/Jensen's alpha, correlation, RSI/MACD/SMA/OBV, P/E, PEG, EBITDA, Piotroski F-Score.
  - `Portfolio_Agent` — builds and QA-reviews a 20-stock diversified portfolio from the
    S&P 500, NASDAQ-100, FTSE 100 or Dow Jones in **one server-side tool call**.
- **REST API with streaming over HTTP(S)** using Server-Sent Events: token-by-token text,
  agent hand-offs, tool calls and tool results as they happen.
- **Web client** (vanilla HTML/JS, no build step): streaming chat, live agent/tool activity,
  inline price charts, portfolio beta-vs-return scatter, Markdown tables, light/dark, mobile layout.
- **Rate-limit resilience**: automatic retry with exponential backoff on 429/5xx, a per-request
  LLM-call budget, capped tool outputs, and friendly error events instead of failed runs.
- **Reliable index constituents** from Wikipedia with ticker normalisation, caching and a dated fallback snapshot.

```
                 ┌──────────────────────────────┐
 browser ──SSE──▶│ finance_api (FastAPI/uvicorn)│── ADK Runner ──▶ Finance_Router_Agent
 (webclient)     └──────────────────────────────┘                    ├─▶ Financial_Calculation_Agent ─▶ yfinance tools
                                                                     └─▶ Portfolio_Agent ─▶ build_index_portfolio
                                                                                             (Wikipedia + yfinance + QA review)
```

---

## Repository Layout

```
├── Dockerfile
├── requirements.txt / requirements-dev.txt
├── finance_agents/                 # ADK agents (adk web loads finance_agents.agent.root_agent)
│   ├── agent.py                    # root router agent
│   ├── calculation_agent.py        # market-data / metrics tools + specialist agent
│   ├── portfolio_agent.py          # build_index_portfolio + portfolio specialist agent
│   ├── review_agent.py             # deterministic portfolio QA review
│   ├── index_symbols.py            # S&P 500 / NASDAQ-100 / FTSE 100 / Dow constituents
│   ├── market_data.py              # yfinance helpers, unit handling, JSON safety
│   └── config.py                   # model factory (Gemini/LiteLLM), retries, limits, logging
├── finance_api/                    # REST + SSE server (python -m finance_api)
│   └── server.py
├── webclient/                      # static web client served at /
│   ├── index.html, styles.css, app.js, markdown.js, charts.js
├── scripts/make_dev_cert.sh        # self-signed cert for local HTTPS
├── tests/                          # pytest suite (no network / API key needed)
└── Images/
```

---

## Setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt          # or requirements-dev.txt to run the tests
export GOOGLE_API_KEY=<YourKey>
```

### Run the web client + API

```bash
python -m finance_api                    # http://127.0.0.1:8080/
```

Open <http://127.0.0.1:8080/>. Sample prompts are listed in the sidebar.

### Run over HTTPS

```bash
./scripts/make_dev_cert.sh               # writes certs/dev-cert.pem + certs/dev-key.pem (git-ignored)
SSL_CERTFILE=certs/dev-cert.pem SSL_KEYFILE=certs/dev-key.pem python -m finance_api
```

Open <https://127.0.0.1:8080/> and accept the self-signed-certificate warning. In production,
terminate TLS at a load balancer / Cloud Run and leave `SSL_*` unset. The stream sends a
`: ping` comment every 15 s so proxies don't drop long-running requests (portfolio builds take 30–60 s).

### Run in the ADK dev UI (unchanged)

```bash
adk web                                  # from this directory; pick "finance_agents"
```

Sample runs in ADK
![Sample run](Images/sample001.png)

Sample flow
![Sample run](Images/sample002.png)

Sample CAPM flow calculation
![Sample run](Images/sample003.png)

Sample Stock Recommendation
![Sample run](Images/sample004.png)

![Sample run](Images/sample005.png)

### Run the tests

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -q
```

No API key or network is needed — CI runs the same command in the `finance_adk_tests` job.

| File | Covers |
| :-- | :-- |
| `tests/test_calculation_tools.py` | Every calculation tool against a fake yfinance (`tests/fakes.py`) that returns the same MultiIndex shape as real yfinance and synthetic prices with known betas: beta/CAPM/Sharpe/Sortino/Treynor/Jensen maths, unit handling, custom periods, rate-limit retry, technicals, fundamentals (Piotroski, EBITDA, P/E, PEG), output caps |
| `tests/test_portfolio_and_index.py` | `build_index_portfolio` end-to-end on a synthetic index (bucket selection, single batched download, QA review, compact output, errors) and the Wikipedia scraper (retry, source fallback, caching, header/ticker parsing) |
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
| `tool_result` | `{id, name, ok, error?, data? \| chart? \| portfolio?}` | A tool finished (chart/portfolio payloads are structured for rendering) |
| `text_delta` | `{agent, text}` | Streamed text chunk |
| `message` | `{agent, text}` | Complete text of a model message (replaces the deltas) |
| `error` | `{code, message}` | `rate_limited`, `llm_call_limit`, `auth`, `timeout`, `busy`, `internal` |
| `done` | `{elapsed_ms, llm_calls, tokens, final_agent, final_text}` | Always last |

Sessions are held in memory (`InMemorySessionService`); they are lost on restart (the web client
then starts a new one automatically) and are not expired, so a long-running public deployment
should swap in a persistent ADK session service or restart periodically.

---

## Configuration

| Variable | Default | Purpose |
| :-- | :-- | :-- |
| `GOOGLE_API_KEY` | — | Gemini API key (or use Vertex AI via `GOOGLE_GENAI_USE_VERTEXAI=TRUE` + project/location) |
| `FINANCE_MODEL` | `gemini-2.5-flash` | Model for all agents. Provider-prefixed names (e.g. `anthropic/<model>`) go through LiteLLM |
| `LLM_RETRY_ATTEMPTS` / `LLM_RETRY_INITIAL_DELAY` / `LLM_RETRY_MAX_DELAY` | `5` / `2` / `60` | Backoff on 408/429/5xx |
| `MAX_LLM_CALLS` | `40` | Per-request cap on model calls |
| `HOST` / `PORT` | `127.0.0.1` / `8080` | Bind address (the Docker image uses `0.0.0.0`) |
| `SSL_CERTFILE` / `SSL_KEYFILE` | — | Serve HTTPS directly |
| `FINANCE_API_KEY` | — | If set, `/api/*` (except health) requires `X-API-Key` or `Authorization: Bearer`. **Set it whenever the server is reachable by others** (the server warns at start-up when bound to a non-loopback address without it) |
| `CORS_ORIGINS` | — | Comma-separated origins, when the web client is hosted elsewhere |
| `MAX_CONCURRENT_RUNS` / `REQUEST_TIMEOUT_SECONDS` | `8` / `600` | Server-side limits |
| `PORTFOLIO_BUCKET_SIZE` | `10` | Holdings per risk bucket |
| `BETA_HIGH_MIN` / `BETA_LOW_MAX` / `MAX_AVG_CORR` | `1.2` / `1.0` / `0.4` | Portfolio selection thresholds |
| `PORTFOLIO_FUNDAMENTALS_SHORTLIST` | `20` | Symbols for which P/E and F-Score are fetched |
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
| Index symbols | Nasdaq-100 and Dow constituents moved to `List_of_…_companies` pages; footnoted headers (`ISIN[35]`); `BRK.B`, `BT.A` not valid Yahoo tickers; spoofed browser User-Agent | Ordered source pages, normalised column matching, Yahoo ticker normalisation, row-count validation, descriptive UA, 12 h cache, dated fallback snapshot (`python -m finance_agents.index_symbols --refresh`) |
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

**Build:**

```bash
docker build . -t adkfinance
```

**Run** (web client on <http://localhost:8080/>):

```bash
docker run --rm -p 8080:8080 -e GOOGLE_API_KEY=<YourKey> adkfinance
```

**Run with HTTPS** (mount a cert and key):

```bash
docker run --rm -p 8443:8443 -e PORT=8443 -e GOOGLE_API_KEY=<YourKey> \
  -v "$PWD/certs:/certs:ro" -e SSL_CERTFILE=/certs/dev-cert.pem -e SSL_KEYFILE=/certs/dev-key.pem adkfinance
```

**Notes:**

- The image's ENTRYPOINT is `python3 -m finance_api`. Configure it with environment variables (see Configuration).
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

--- 

## Issues to keep in mind

- The Gemini free tier has low requests-per-minute limits. Calls are retried with backoff, and the portfolio flow now needs only a few model calls, but bursts of questions can still exhaust the quota; the API then returns a `rate_limited` error event. Use a paid key or another `FINANCE_MODEL` for heavier use.
- Yahoo Finance throttles heavy use. Building an S&P 500 portfolio downloads ~500 price histories in one batch plus fundamentals for a short-list; expect 30–90 s.
- The risk-free rate uses US Treasury yields (`^IRX`, falling back to `^TNX`). For FTSE analysis set `RISK_FREE_RATE_OVERRIDE` to a UK rate if precision matters.
- As this sample code is presented for demo purposes only, NO WARRANTY OR OTHER GUARANTEES OF FUNCTIONALITY ARE PROVIDED. See [LICENSE](../../../LICENSE) and [THIRD_PARTY_NOTICES.md](../../../THIRD_PARTY_NOTICES.md) for more details.

### Disclaimer & Trademark Notice

This sample is an independent educational demonstration and is **not financial or investment advice**. `Yahoo Finance`® is a registered trademark of Yahoo Inc.; this project is not affiliated with or endorsed by Yahoo Inc., and `yfinance` is an unofficial open-source library whose use is subject to Yahoo's Terms of Service.
