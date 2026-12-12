"""Own-portfolio analysis, company snapshot, their API routes and chat tools, and the web-client
helpers (watchlist, money formatting, glossary) — all offline."""
import importlib
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

pan = importlib.import_module("finance_agents.portfolio_analysis")
pa = importlib.import_module("finance_agents.portfolio_agent")
calc = importlib.import_module("finance_agents.calculation_agent")
company = importlib.import_module("finance_agents.company")
server = importlib.import_module("finance_api.server")


# ------------------------------------------------------------------ parse_holdings
@pytest.mark.parametrize("raw,want", [
    ("AAPL 30, msft:20%, BP.L 50", {"AAPL": .3, "MSFT": .2, "BP.L": .5}),
    ("AAPL\nMSFT", {"AAPL": .5, "MSFT": .5}),                                     # equal weights
    ({"AAPL": 3, "KO": 1}, {"AAPL": .75, "KO": .25}),
    ([{"symbol": "AAPL", "weight": 1}, ["KO", 1], ], {"AAPL": .5, "KO": .5}),
    ("AAPL 10, AAPL 10, KO 20", {"AAPL": .5, "KO": .5}),                           # repeats add up
])
def test_parse_holdings(raw, want):
    got = pan.parse_holdings(raw)
    assert got.keys() == want.keys() and all(abs(got[k] - want[k]) < 1e-9 for k in want)


@pytest.mark.parametrize("raw,msg", [
    ("AAPL", "at least 2"), ("AAPL 10, MSFT", "every holding"), ("AAPL -5, MSFT 5", "positive"),
    ("AAPL 1, <script> 2", "not a valid"), (",".join(f"S{i}" for i in range(31)), "At most"),
])
def test_parse_holdings_rejects(raw, msg):
    with pytest.raises(ValueError, match=msg):
        pan.parse_holdings(raw)


# ------------------------------------------------------------------ analyse_portfolio
@pytest.fixture()
def market(monkeypatch):
    idx = pd.bdate_range("2023-01-02", periods=300)
    rng = np.random.default_rng(7)
    m = rng.normal(0.0004, 0.01, len(idx))
    cols = {"^GSPC": m, "AAPL": 1.3 * m + rng.normal(0, .01, len(idx)),
            "KO": 0.4 * m + rng.normal(0, .006, len(idx)), "XOM": 0.8 * m + rng.normal(0, .012, len(idx))}
    close = pd.DataFrame({k: 100 * np.cumprod(1 + v) for k, v in cols.items()}, index=idx)
    monkeypatch.setattr(pan, "close_frame", lambda syms, period: close[[s for s in syms if s in close]])
    monkeypatch.setattr(calc, "get_risk_free_rate", lambda region="US": {"rate_decimal_annual": 0.04, "rate_symbol": "^IRX"})
    monkeypatch.setattr(pa, "_sector", lambda s: {"AAPL": "Technology", "KO": "Consumer Defensive"}.get(s))
    return close


def test_analyse_portfolio(market):
    r = pan.analyse_portfolio("AAPL 50, KO 30, XOM 20, NOPE 10")
    assert r["kind"] == "analysis" and r["display_name"] == "S&P 500" and r["missing"] == ["NOPE"]
    assert [h["symbol"] for h in r["holdings"]] == ["AAPL", "KO", "XOM"]
    assert abs(sum(h["weight"] for h in r["holdings"]) - 1) < 1e-3                 # rescaled without NOPE
    assert r["equity_curve"][0]["portfolio"] == 100.0 and r["equity_curve"][0]["benchmark"] == 100.0
    assert 0.5 < r["portfolio_stats"]["beta"] < 1.2 and r["benchmark_stats"]["beta"] == 1.0
    assert r["risk_assessment"]["overall_rating"] and r["projections"]["currency"] == "$"
    assert any("NOPE" in o for o in r["review"]["observations"]) and r["review"]["review_status"] == "Warning"
    assert "buy" not in json.dumps(r["why"]).lower()                                # describes, doesn't advise


def test_analyse_portfolio_errors(market):
    assert "error" in pan.analyse_portfolio("NOPE 1, NADA 1")
    assert "Unsupported benchmark" in pan.analyse_portfolio("AAPL 1, KO 1", benchmark="Nikkei")["error"]
    assert pan._default_benchmark(["BP.L", "SHEL.L", "AAPL"]) == "FTSE100"


# ------------------------------------------------------------------ company snapshot
INFO = {"AAPL": {"longName": "Apple Inc.", "quoteType": "EQUITY", "currency": "USD", "sector": "Technology",
                 "currentPrice": 300.0, "fiftyTwoWeekLow": 200.0, "fiftyTwoWeekHigh": 400.0, "marketCap": 4.5e12,
                 "trailingPE": 30.0, "dividendYield": 0.4, "recommendationKey": "strong_buy",
                 "numberOfAnalystOpinions": 40, "targetMeanPrice": 330.0},
        "SPY": {"shortName": "SPDR S&P 500", "quoteType": "ETF", "currency": "USD", "regularMarketPrice": 700.0,
                "totalAssets": 7e11, "trailingAnnualDividendYield": 0.012}}


@pytest.fixture()
def info(monkeypatch):
    def fake(sym):
        if sym == "DOWN":
            raise ConnectionError("blocked")
        return INFO.get(sym, {})
    monkeypatch.setattr(company, "ticker_info", fake)
    monkeypatch.setattr(company, "_next_earnings", lambda s: "2027-01-28")
    company._cache.clear()
    yield
    company._cache.clear()


def test_snapshot_fields(info):
    a = company.snapshot("aapl")
    assert a["name"] == "Apple Inc." and a["dividend_yield"] == pytest.approx(0.004)   # percent -> decimal
    assert a["week52_position"] == 0.5 and a["analysts"]["consensus"] == "strong buy"
    assert a["analysts"]["upside"] == pytest.approx(0.1) and a["next_earnings"] == "2027-01-28"
    s = company.snapshot("SPY")
    assert s["type"] == "etf" and s["market_cap"] == 7e11 and s["dividend_yield"] == 0.012 and s["next_earnings"] is None
    assert company.snapshot("ZZZ")["error"]


def test_snapshots_and_outage(info):
    r = company.snapshots(["AAPL", "DOWN"])
    assert set(r["results"]) == {"AAPL"} and r["unavailable"] == ["DOWN"]
    with pytest.raises(company.SnapshotUnavailable):
        company.snapshots(["DOWN"])
    with pytest.raises(ValueError):
        company.snapshots(["bad sym!"])


# ------------------------------------------------------------------ API + chat tools
@pytest.fixture()
def client():
    from finance_agents.agent import root_agent
    with TestClient(server.create_app(agent=root_agent, webclient_dir="")) as c:
        yield c


def test_api_company(client, info):
    assert client.get("/api/company", params={"symbols": "AAPL,SPY"}).json()["results"]["SPY"]["type"] == "etf"
    assert client.get("/api/company", params={"symbols": "bad sym!"}).status_code == 400
    r = client.get("/api/company", params={"symbols": "DOWN"})
    assert r.status_code == 503 and "blocked" not in r.text


def test_api_analyse(client, market):
    r = client.post("/api/portfolio/analyse", json={"holdings": "AAPL 60, KO 40", "period": "1y"})
    assert r.status_code == 200 and r.json()["kind"] == "analysis"
    assert client.post("/api/portfolio/analyse", json={"holdings": "AAPL"}).status_code == 400
    assert client.post("/api/portfolio/analyse", json={"holdings": "NOPE 1, NADA 1"}).status_code == 400


def test_chat_tools_registered():
    from finance_agents.agent import root_agent
    calc_agent, port_agent = root_agent.sub_agents
    assert "get_company_snapshot" in {t.__name__ for t in calc_agent.tools}
    assert "analyse_portfolio" in {t.__name__ for t in port_agent.tools}


# ------------------------------------------------------------------ web client helpers (Node)
PUBLIC = Path(__file__).resolve().parents[3] / "WebClient" / "FinanceADK" / "public"
node = shutil.which("node")


@pytest.mark.skipif(node is None, reason="node not installed")
def test_client_helpers():
    script = f"""
      import {{ parseList, batches }} from {json.dumps((PUBLIC / "watchlist.js").as_uri())};
      import {{ money, bigMoney }} from {json.dumps((PUBLIC / "company.js").as_uri())};
      import {{ GLOSSARY }} from {json.dumps((PUBLIC / "glossary.js").as_uri())};
      console.log(JSON.stringify({{
        list: parseList('["AAPL","bad sym",3,"BP.L"]'), junk: parseList("{{not json"),
        b: batches([1,2,3,4,5,6,7,8,9], 8).map((x) => x.length),
        m: [money(541.3, "GBp"), money(338.65, "USD"), money(null, "USD"), bigMoney(4.92e12, "USD"), bigMoney(8.3e10, "GBp")],
        terms: Object.values(GLOSSARY).every(([t, d]) => t && d.length > 20),
      }}));"""
    p = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert out["list"] == ["AAPL", "BP.L"] and out["junk"] == [] and out["b"] == [8, 1]
    assert out["m"] == ["541.3p", "$338.65", "—", "$4.92T", "£83.00B"] and out["terms"]


@pytest.mark.skipif(node is None, reason="node not installed")
def test_watchlist_sorting_and_moves_since_last_visit():
    script = f"""
      import {{ sortList, sinceLastVisit }} from {json.dumps((PUBLIC / "watchlist.js").as_uri())};
      const co = {{ A: {{ price: 10, pe_trailing: 30 }}, B: {{ price: 5, pe_trailing: null }}, C: {{ price: 20, pe_trailing: 12 }} }};
      let v = sinceLastVisit(null, null, {{ A: 10, B: 5 }}, "2026-12-10");
      const first = v.moves.length;
      v = sinceLastVisit(v.seen, v.base, {{ A: 11, B: 4.5, C: 3 }}, "2026-12-11");
      const again = sinceLastVisit(v.seen, v.base, {{ A: 12, B: 4.5, C: 3 }}, "2026-12-11");
      console.log(JSON.stringify({{
        pe: sortList(["A", "B", "C"], {{ key: "pe", dir: 1 }}, co), price: sortList(["A", "B", "C"], {{ key: "price", dir: -1 }}, co),
        own: sortList(["B", "A"], null, co), first, moves: v.moves, again: again.moves.map((m) => m.symbol), base: again.base.day,
      }}));"""
    p = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert out["pe"] == ["C", "A", "B"] and out["price"] == ["C", "A", "B"] and out["own"] == ["B", "A"]   # no data last
    assert out["first"] == 0 and [m["symbol"] for m in out["moves"]] == ["A", "B"]     # first day: nothing to compare
    assert out["moves"][0]["change"] == pytest.approx(0.1) and out["base"] == "2026-12-10"
    assert out["again"] == ["A", "B"]          # same day: still compared with the previous day, not reset
