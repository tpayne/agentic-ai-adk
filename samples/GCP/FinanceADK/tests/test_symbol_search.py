"""Ticker lookup for the symbol box: finance_agents.symbol_search and /api/symbols/* (no network)."""
import importlib

import pytest
from fastapi.testclient import TestClient

ss = importlib.import_module("finance_agents.symbol_search")
server = importlib.import_module("finance_api.server")

DIRECTORY = {
    "COST": {"symbol": "COST", "name": "Costco", "type": "Stock", "exchange": "US", "index": "S&P 500"},
    "COIN": {"symbol": "COIN", "name": "Coinbase", "type": "Stock", "exchange": "US", "index": "S&P 500"},
    "KO": {"symbol": "KO", "name": "Coca-Cola Company (The)", "type": "Stock", "exchange": "US", "index": "S&P 500"},
    "COF": {"symbol": "COF", "name": "Capital One", "type": "Stock", "exchange": "US", "index": "S&P 500"},
    "MSFT": {"symbol": "MSFT", "name": "Microsoft", "type": "Stock", "exchange": "US", "index": "S&P 500"},
    "BP.L": {"symbol": "BP.L", "name": "BP", "type": "Stock", "exchange": "London", "index": "FTSE 100"},
    "TTWO": {"symbol": "TTWO", "name": "Take-Two Interactive", "type": "Stock", "exchange": "US", "index": "S&P 500"},
}

YAHOO = {
    "coca": [
        {"symbol": "KO", "longname": "The Coca-Cola Company", "exchange": "NYQ", "quoteType": "EQUITY"},
        {"symbol": "SKO00=F", "shortname": "Coca-Cola futures", "exchange": "CME", "quoteType": "FUTURE"},
        {"symbol": "COKE", "longname": "Coca-Cola Consolidated, Inc.", "exchange": "NMS", "quoteType": "EQUITY"},
    ],
    "vanguard s&p": [
        {"symbol": "VOO", "longname": "Vanguard S&P 500 ETF", "exchange": "PCX", "quoteType": "ETF"},
        {"symbol": "VUSA.L", "longname": "Vanguard S&P 500 UCITS ETF", "exchange": "LSE", "quoteType": "ETF"},
    ],
    "^GSPC": [{"symbol": "^GSPC", "shortname": "S&P 500", "exchange": "SNP", "quoteType": "INDEX"}],
    "AAPL": [{"symbol": "AAPL", "longname": "Apple Inc.", "exchange": "NMS", "quoteType": "EQUITY"},
             {"symbol": "AAPU", "longname": "Direxion Daily AAPL Bull 2X ETF", "exchange": "NGM", "quoteType": "ETF"}],
}


class FakeSearch:
    calls = []
    fail = False

    def __init__(self, query, **kw):
        FakeSearch.calls.append(query)
        if FakeSearch.fail:
            raise ConnectionError("network down")
        self.quotes = [dict(q) for q in YAHOO.get(query, YAHOO.get(query.lower(), []))]


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    FakeSearch.calls, FakeSearch.fail = [], False
    monkeypatch.setattr(ss.yf, "Search", FakeSearch)
    monkeypatch.setattr(ss, "_directory_snapshot", lambda: dict(DIRECTORY))
    ss._cache.clear()
    yield
    ss._cache.clear()


# ------------------------------------------------------------------ search
def test_short_prefix_ranks_index_companies_by_name_and_ticker():
    r = ss.search("Co", limit=4)
    # ticker AND name start with "Co" first (Costco, Coinbase), then either (Coca-Cola KO, Capital One COF)
    # ties break on the shorter (usually the main) company name
    assert [x["symbol"] for x in r["results"]] == ["COST", "COIN", "COF", "KO"]
    assert FakeSearch.calls == []            # the directory answered fully: no Yahoo round trip


def test_company_name_search_merges_yahoo_and_drops_futures():
    r = ss.search("coca", limit=8)
    syms = [x["symbol"] for x in r["results"]]
    assert syms[0] == "KO" and "COKE" in syms and "SKO00=F" not in syms     # futures filtered out
    assert syms.count("KO") == 1                                             # de-duplicated
    assert r["exact"] is None
    coke = next(x for x in r["results"] if x["symbol"] == "COKE")
    assert coke == {"symbol": "COKE", "name": "Coca-Cola Consolidated, Inc.", "type": "Stock", "exchange": "NASDAQ"}


def test_exact_ticker_comes_first_and_is_reported():
    r = ss.search("AAPL")
    assert r["exact"]["symbol"] == "AAPL" and r["results"][0]["symbol"] == "AAPL"
    assert ss.search("^GSPC")["exact"]["type"] == "Index"


def test_name_word_match_and_ampersand_queries():
    assert [x["symbol"] for x in ss.search("two", limit=3)["results"]][0] == "TTWO"
    assert [x["symbol"] for x in ss.search("vanguard s&p")["results"]] == ["VOO", "VUSA.L"]


def test_answers_are_cached():
    ss.search("coca"); ss.search("COCA"); ss.search("coca")
    assert FakeSearch.calls == ["coca"]


def test_yahoo_down_raises_unavailable_but_keeps_directory_matches():
    FakeSearch.fail = True
    with pytest.raises(ss.LookupUnavailable):
        ss.search("vanguard s&p")
    partial = ss.search("Ca")            # Capital One matches by name in the directory
    assert partial["partial"] is True and [x["symbol"] for x in partial["results"]] == ["COF"]


@pytest.mark.parametrize("bad", ["", "   ", "<script>", "a" * 61, "AAPL;DROP"])
def test_bad_queries_rejected(bad):
    with pytest.raises(ValueError):
        ss.clean_query(bad)


# ------------------------------------------------------------------ validate
def test_validate_valid_invalid_and_bad_format():
    out = ss.validate(["bp.l", "AAPL", "XYZQQ", "not a ticker"])
    assert out["BP.L"]["valid"] is True and out["BP.L"]["name"] == "BP"      # directory: no Yahoo call needed
    assert out["AAPL"] == {"symbol": "AAPL", "name": "Apple Inc.", "type": "Stock", "exchange": "NASDAQ", "valid": True}
    assert out["XYZQQ"]["valid"] is False and out["XYZQQ"]["name"] is None
    assert out["NOT A TICKER"]["valid"] is False and "format" in out["NOT A TICKER"]["reason"]


def test_validate_never_marks_invalid_when_lookup_fails():
    FakeSearch.fail = True
    with pytest.raises(ss.LookupUnavailable):
        ss.validate(["AAPL"])
    assert ss.validate(["BP.L"])["BP.L"]["valid"] is True                   # directory still answers


def test_validate_limit():
    with pytest.raises(ValueError):
        ss.validate([f"S{i}" for i in range(ss.MAX_VALIDATE + 1)])


# ------------------------------------------------------------------ directory parsing
def test_directory_rows_from_a_wikipedia_style_table():
    spec = importlib.import_module("finance_agents.index_symbols").INDEXES["FTSE100"]
    rows = "".join(f"<tr><td>Company {i}</td><td>T{i}.</td></tr>" for i in range(100))
    html = f"<table><tr><th>Company</th><th>Ticker</th></tr><tr><td>BT Group</td><td>BT.A</td></tr>{rows}</table>"
    out = ss._directory_rows(html, spec)
    assert out[0] == {"symbol": "BT-A.L", "name": "BT Group", "type": "Stock", "exchange": "London", "index": "FTSE 100"}
    assert len(out) == 101


# ------------------------------------------------------------------ API
@pytest.fixture()
def client():
    from finance_agents.agent import root_agent
    with TestClient(server.create_app(agent=root_agent, webclient_dir="")) as c:
        yield c


def test_api_search(client):
    r = client.get("/api/symbols/search", params={"q": "coca", "limit": 2})
    assert r.status_code == 200 and [x["symbol"] for x in r.json()["results"]] == ["KO", "COKE"]
    assert client.get("/api/symbols/search", params={"q": "<b>"}).status_code == 400
    assert client.get("/api/symbols/search", params={"q": "x", "limit": 99}).status_code == 422


def test_api_search_unavailable_is_503_not_an_empty_answer(client):
    FakeSearch.fail = True
    r = client.get("/api/symbols/search", params={"q": "vanguard s&p"})
    assert r.status_code == 503 and "unavailable" in r.json()["detail"]
    assert "network down" not in r.text                                      # no internal detail leaks


def test_api_validate(client):
    r = client.get("/api/symbols/validate", params={"symbols": "AAPL, XYZQQ,bp.l"})
    res = r.json()["results"]
    assert r.status_code == 200 and res["AAPL"]["valid"] and not res["XYZQQ"]["valid"] and res["BP.L"]["valid"]
    assert client.get("/api/symbols/validate", params={"symbols": " , "}).status_code == 400
    assert client.get("/api/symbols/validate", params={"symbols": ",".join(f"S{i}" for i in range(9))}).status_code == 400
    FakeSearch.fail = True
    assert client.get("/api/symbols/validate", params={"symbols": "AAPL"}).status_code == 200   # cached answer
    assert client.get("/api/symbols/validate", params={"symbols": "NVDA"}).status_code == 503
