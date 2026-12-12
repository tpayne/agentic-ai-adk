# Finance Agent — Web Client

A static web client for the Finance ADK sample's REST/SSE API
([`samples/GCP/FinanceADK`](../../GCP/FinanceADK)). No build step, no framework, and no
server-side code of its own: plain HTML, CSS and JavaScript modules in `public/`.

It has four views:

- **Chat**: talk to the agents, with streamed answers, agent and tool activity, and charts,
  portfolio, news and company cards. **Recent conversations** in the sidebar keeps your last 10
  chats (in this browser) to reopen.
- **Trends**: indicator trend reports for stocks and trackers, with Buy / Hold / Avoid cards, a
  company snapshot and recent news.
- **Portfolio**: build a risk-level portfolio from an index — with the reasoning, a risk assessment,
  projections and a PowerPoint summary — or analyse your own holdings.
- **Watchlist**: the symbols you follow, at a glance.

Trends, Portfolio and Watchlist use market data only, no AI model. The client also has a light/dark
theme, ⓘ explanations of the metrics, and a model picker when the server offers several models.

**What's kept in the browser** (`localStorage`, keys starting `finance.`): the server address and
API key, theme, your Trends / Portfolio settings, the watchlist, recent conversations and sent
messages. Nothing is sent anywhere except the Finance server.

## Running it

### Hosted by the Finance server (usual)

The Finance server hosts this folder at `/`, so starting the server is all you need:

```bash
cd samples/GCP/FinanceADK
uv run python -m finance_api            # then open http://127.0.0.1:8080/
uv run python -m finance_api -s 0.0.0.0 -p 9000    # another address / port
```

The page calls the server it was loaded from.

### Served on its own

Any static web server can serve a copy, for example:

```bash
cd samples/WebClient/FinanceADK/public
python3 -m http.server 5500             # then open http://localhost:5500/
```

A page that wasn't loaded from a Finance server connects to the default server address,
`http://127.0.0.1:8080`. To use another server, enter its address under **Connection settings**
in the sidebar. The address is saved in this browser.

The Finance server accepts these cross-origin calls from `localhost` / `127.0.0.1` pages by
default. For a copy hosted anywhere else, start the server with
`CORS_ORIGINS=<that page's origin>`.

Serve the folder over HTTP. Opening `index.html` straight from disk (`file://`) does not work,
because browsers block JavaScript modules there.

## API key

If the server sets `FINANCE_API_KEY`, enter it under **Connection settings**. It is sent as an
`X-API-Key` header and stored in this browser's `localStorage` for that server address only, so
it is never sent to a different server. No cookies are used.

## REST endpoints used

| Method | Path | Used for |
| :-- | :-- | :-- |
| `GET` | `/api/info` | Agents, models, sample prompts |
| `POST` | `/api/sessions` | Starts a conversation before its first message |
| `POST` | `/api/chat/stream` | A chat turn, streamed as Server-Sent Events |
| `GET` | `/api/sessions/{id}` | Reopening a recent conversation (its history) |
| `GET` | `/api/markets/options` | Trend frequencies, indicators, trackers, indices, risk levels |
| `POST` | `/api/trends` | Trend reports |
| `GET` | `/api/symbols/search` | Symbol box: tickers matching a ticker or company name |
| `GET` | `/api/symbols/validate` | Symbol box: green/red check and company name for each chip |
| `GET` | `/api/news` | News cards in Trends, Portfolio and Watchlist (in Chat they come with the agent's tool result) |
| `GET` | `/api/company` | Company snapshot cards in Trends and Watchlist |
| `POST` | `/api/portfolio/recommend` | Portfolio recommendations |
| `POST` | `/api/portfolio/analyse` | Analysing your own holdings |
| `POST` | `/api/portfolio/report.pptx` | The PowerPoint executive summary |

See the Finance sample's README for the full API, configuration and screenshots.

## Files

| File | What it is |
| :-- | :-- |
| `public/index.html`, `public/styles.css` | Page shell and styles (light/dark) |
| `public/app.js` | App shell: connection, chat, sessions, theme, model picker |
| `public/trends.js`, `public/portfolio.js`, `public/watchlist.js` | Trends, Portfolio and Watchlist views |
| `public/company.js`, `public/news.js` | Company snapshot and news cards (shared by the views and Chat) |
| `public/glossary.js` | The ⓘ explanations of metrics |
| `public/actions.js` | "+ Watchlist", "Trends" and "Ask in chat" buttons on cards |
| `public/composer.js` | Chat box: sent-message history (↑ / ↓) and predictive text |
| `public/charts.js`, `public/markdown.js` | Inline-SVG charts and a safe Markdown renderer |

The tests for these files run under Node from the Finance sample's test suite
(`samples/GCP/FinanceADK/tests/test_webclient_*.py` and `test_new_features.py`); they're skipped if
Node.js isn't installed.
