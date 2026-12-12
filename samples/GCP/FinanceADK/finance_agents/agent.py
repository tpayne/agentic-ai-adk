# agent.py (ROOT)
"""
Root agent for the Finance ADK sample: a ROUTER that classifies each request
and transfers it to exactly one specialist.

    Finance_Router_Agent  (root; answers help/greetings/out-of-scope itself)
      ├── Financial_Calculation_Agent  — stocks, indices, metrics, technicals, fundamentals
      └── Portfolio_Agent              — build + QA-review index portfolios, risk-level recommendations

Routing fixes compared with the previous "Portfolio_Generation_Agent" root:

* The old root treated EVERY request as a portfolio job ("Senior Portfolio
  Manager…") so a simple "price of BP" went through the portfolio workflow.
* Its instructions told the model to transfer to "Calculation_Agent" and
  "Portfolio_Review_Agent", but the actual sub-agent names were
  "Financial_Calculation_Agent_Root_Instance" / "Portfolio_Review_Agent_Root_Instance",
  so transfers failed or the model improvised.
* Sticky routing: ADK resumes the next user turn with whichever sub-agent
  replied last if that agent may transfer back to its parent. Follow-up
  questions therefore stayed with the wrong specialist. Specialists here set
  ``disallow_transfer_to_parent`` / ``disallow_transfer_to_peers`` so every
  new user turn starts at the router again, and the router (which sees the
  whole conversation) resolves follow-ups like "and its beta?".

Run with ``adk web`` (this directory's parent) or the REST/SSE server in
``server/`` which also serves the bundled web client.
"""
from __future__ import annotations

from google.adk.agents import LlmAgent

from .calculation_agent import make_calculation_agent
from .config import agent_model_name, build_model, get_logger
from .portfolio_agent import generate_recommended_portfolio, make_portfolio_agent  # noqa: F401 (re-export)

logger = get_logger("finance_router")

CALC_AGENT_NAME = "Financial_Calculation_Agent"
PORTFOLIO_AGENT_NAME = "Portfolio_Agent"
ROUTER_AGENT_NAME = "Finance_Router_Agent"

_specialist_kw = dict(disallow_transfer_to_parent=True, disallow_transfer_to_peers=True)

ROUTER_INSTRUCTION = f"""
You are the front-door router for a stock-market analysis assistant. You do NOT compute
anything yourself. For each new user message decide, using the whole conversation for
context, which ONE specialist should answer, then call transfer_to_agent immediately
without writing any text first.

Route to {PORTFOLIO_AGENT_NAME} when the user wants to BUILD, RECOMMEND or REVIEW a
portfolio or a list of "best stocks" drawn from an index (S&P 500, NASDAQ-100,
FTSE 100, Dow Jones) — including a portfolio for a stated risk level (low / medium /
high, conservative / balanced / aggressive) — or pastes a portfolio JSON to review, or
gives THEIR OWN holdings (symbols, optionally with weights) to analyse or stress-test.

Route to {CALC_AGENT_NAME} for everything else that involves market data: prices,
history, charts, index constituents, comparisons of a handful of named stocks, beta,
CAPM, Sharpe/Sortino/Treynor/Jensen's alpha, correlation, RSI/MACD/SMA/OBV, P/E, PEG,
EBITDA, Piotroski F-Score, risk-free rate, market return, and daily/weekly/monthly/
quarterly/half-yearly TREND reports of indicators for stocks or trackers (^GSPC, SPY…),
company snapshots / profiles (market cap, dividend yield, 52-week range, next earnings,
analyst targets), and recent NEWS / headlines about companies, stocks or indices.
Follow-ups such as
"what about its beta?" go to the specialist that fits the follow-up.

Answer directly yourself (no transfer) ONLY when:
- the user greets you or asks what you can do: reply in 3–6 bullets describing the
  capabilities above and give two example questions;
- the request is not about financial markets: politely say you only cover market
  analysis;
- the user asks for personalised investment advice (what should *I* buy, how much)
  — a request for an index portfolio at a risk level is NOT personalised; route it:
  say you provide educational analysis only, then offer a relevant analysis.
""".strip()

def build_agent_tree(model: str | None = None) -> LlmAgent:
    """
    Build the router and its two specialists.

    With ``model`` every agent uses that model (a model picked for one conversation).
    Without it each agent uses its configured model, so the router, calculation and
    portfolio agents can each run on a different model or provider at the same time
    (FINANCE_MODEL_ROUTER / _CALCULATION / _PORTFOLIO, defaulting to FINANCE_MODEL).
    """
    return LlmAgent(
        name=ROUTER_AGENT_NAME,
        model=build_model(agent_model_name("router", model)),
        description="Routes finance questions to the calculation or portfolio specialist.",
        instruction=ROUTER_INSTRUCTION,
        sub_agents=[make_calculation_agent(CALC_AGENT_NAME, model=model, **_specialist_kw),
                    make_portfolio_agent(PORTFOLIO_AGENT_NAME, model=model, **_specialist_kw)],
    )


def agent_models(agent: LlmAgent) -> dict[str, str]:
    """Agent name → model name for an agent tree (for /api/info and logs)."""
    out = {}
    for a in [agent, *getattr(agent, "sub_agents", [])]:
        m = getattr(a, "model", None)
        out[a.name] = getattr(m, "model", None) or (m if isinstance(m, str) else "")
    return out


# The default tree (what `adk web` and the API's default model use).
root_agent = build_agent_tree()
calc_instance, portfolio_instance = root_agent.sub_agents   # back-compat names
