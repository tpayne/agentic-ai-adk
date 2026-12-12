"""Recent news: finance_agents.news, /api/news and the chat tool payload (no network)."""
import importlib
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

news = importlib.import_module("finance_agents.news")
server = importlib.import_module("finance_api.server")

NOW = datetime.now(timezone.utc)


def iso(days_ago):
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def yahoo_item(title, summary="", days_ago=1, url="https://finance.yahoo.com/a.html", kind="STORY"):
    return {"content": {"title": title, "summary": summary, "pubDate": iso(days_ago), "contentType": kind,
                        "provider": {"displayName": "Reuters"}, "canonicalUrl": {"url": url},
                        "clickThroughUrl": {"url": url}}}


YAHOO = {
    "AAPL": [
        yahoo_item("Apple beats estimates as iPhone sales surge", "Apple Inc. reported record revenue.", 1),
        yahoo_item("Apple faces antitrust lawsuit in Europe", "Regulators fined the company.", 2),
        yahoo_item("Nvidia chip smuggling ring charged", "A device reviewed alongside Apple's HomeView.", 3),
        yahoo_item("Oil prices steady ahead of OPEC meeting", "Crude was flat.", 1),       # not about Apple
        yahoo_item("Apple beats estimates as iPhone sales surge", "duplicate headline", 1),
        yahoo_item("Apple unveils new campus", "Old news.", 400),                         # outside window
        yahoo_item("Apple &amp; partners launch fund", "Apple &quot;Fund&quot; for &amp; creators.", 4),
        yahoo_item("Apple bad link", "x", 1, url="javascript:alert(1)"),                  # unsafe URL dropped
    ],
    "BARC.L": [
        yahoo_item("Barclays' $288 target says Sandisk's selloff went too far", "", 1),   # broker note
        yahoo_item("AST SpaceMobile soars 9% on Barclays upgrade", "", 1),                # broker note
        yahoo_item("Barclays profit falls as costs rise", "", 2),
    ],
}

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>BBC</title>
<item><title><![CDATA[Apple shares jump to record high]]></title>
<description><![CDATA[<p>The tech giant's <b>stock</b> rose after results.</p>]]></description>
<link>https://www.bbc.co.uk/news/articles/apple1</link><pubDate>%s</pubDate></item>
<item><title>UK economy flatlines in October</title><description>No growth.</description>
<link>https://www.bbc.co.uk/news/articles/econ</link><pubDate>%s</pubDate></item>
<item><title>Undated item</title><link>https://www.bbc.co.uk/x</link></item>
</channel></rss>""" % ((NOW - timedelta(hours=5)).strftime("%a, %d %b %Y %H:%M:%S GMT").encode(),
                       (NOW - timedelta(hours=6)).strftime("%a, %d %b %Y %H:%M:%S GMT").encode())


class FakeTicker:
    fail = set()

    def __init__(self, sym):
        self.sym = sym

    def get_news(self, count=10, tab="news"):
        if self.sym in FakeTicker.fail:
            raise ConnectionError("throttled")
        return YAHOO.get(self.sym, [])


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    FakeTicker.fail = set()
    monkeypatch.setattr(news.yf, "Ticker", FakeTicker)
    monkeypatch.setattr(news, "_fetch_feed", lambda name, url: news._parse_rss(RSS, name))
    monkeypatch.setenv("NEWS_RSS_FEEDS", "BBC News|https://feeds.bbci.co.uk/news/business/rss.xml")
    monkeypatch.setattr(news, "_name_for", lambda s: {"AAPL": "Apple Inc.", "BARC.L": "Barclays PLC"}.get(s))
    news._cache.clear(); news._feed_failed.clear()
    yield
    news._cache.clear(); news._feed_failed.clear()


# ------------------------------------------------------------------ sentiment
@pytest.mark.parametrize("title,label", [
    ("Apple beats estimates as iPhone sales surge", "positive"),
    ("Rolls-Royce raises guidance and announces share buyback", "positive"),
    ("Analysts upgrade Shell to buy rating", "positive"),
    ("Tesla misses estimates, shares plunge", "negative"),
    ("Barclays faces lawsuit over fraud claims", "negative"),
    ("Insiders sold $167 million in stock", "negative"),
    ("Shell to hold annual meeting in May", "neutral"),
    ("Profits did not fall despite weak demand", "positive"),      # negation flips both words
    ("BP Stock Trades at a Discount: Opportunity or Trap?", "neutral"),
])
def test_sentiment_labels(title, label):
    assert news.sentiment(title)["label"] == label


def test_negation_flips_a_word():
    assert news._score_text("shares rise") > 0 and news._score_text("shares did not rise") < 0


# ------------------------------------------------------------------ helpers
def test_concise_summary_and_entities():
    assert news.concise("Chanos &amp; Company joins.") == "Chanos & Company joins."
    long = "First sentence is here and it is quite long enough to count. " * 6
    out = news.concise(long, 120)
    assert len(out) <= 120 and out.endswith(".")
    assert news.concise("word " * 80, 50).endswith("…")


def test_short_name_and_broker_notes():
    assert news.short_name("Coca-Cola Company (The)") == "Coca-Cola" and news.short_name("Barclays PLC") == "Barclays"
    pats = news._patterns("BARC.L", "Barclays PLC")
    assert news._broker_note("Barclays backs Meta with $880 target", pats)
    assert not news._broker_note("Barclays shares jump after results", pats)
    assert news.relevance("Barclays profit falls", "", pats) == 2
    assert news.relevance("Banks rally", "Barclays led gains.", pats) == 1
    assert news.relevance("Oil steady", "", pats) == 0


def test_short_ticker_names_are_case_sensitive():
    pats = news._patterns("BP.L", "BP p.l.c.")
    assert news.relevance("BP to sell Mexico stations", "", pats) == 2
    assert news.relevance("Bpifrance invests", "", pats) == 0


def test_rss_feed_config(monkeypatch):
    monkeypatch.setenv("NEWS_RSS_FEEDS", "BBC|https://a.example/rss, bad|ftp://x, |https://b.example/f.xml")
    assert news.rss_feeds() == [("BBC", "https://a.example/rss"), ("b.example", "https://b.example/f.xml")]
    monkeypatch.setenv("NEWS_RSS_FEEDS", "none")
    assert news.rss_feeds() == []


# ------------------------------------------------------------------ news_for / get_news
def test_news_for_filters_dedupes_and_scores():
    r = news.news_for("AAPL", limit=10)
    titles = [i["title"] for i in r["items"]]
    assert "Oil prices steady ahead of OPEC meeting" not in titles             # not about Apple
    assert "UK economy flatlines in October" not in titles                     # BBC item not about Apple
    assert titles.count("Apple beats estimates as iPhone sales surge") == 1    # de-duplicated
    assert "Apple unveils new campus" not in titles                            # older than the window
    assert "Apple bad link" not in titles                                      # unsafe URL
    assert "Apple shares jump to record high" in titles                        # from the RSS feed
    assert "Apple & partners launch fund" in titles                            # entities decoded
    bbc = next(i for i in r["items"] if i["publisher"] == "BBC News")
    assert bbc["summary"] == "The tech giant's stock rose after results." and bbc["sentiment"]["label"] == "positive"
    assert r["items"] == sorted(r["items"], key=lambda i: i["published"], reverse=True)
    assert r["counts"]["positive"] >= 2 and r["counts"]["negative"] >= 1
    assert r["sources"] == ["Yahoo Finance", "BBC News"] and r["name"] == "Apple"
    smuggling = next(i for i in r["items"] if i["title"].startswith("Nvidia"))
    assert smuggling["relevance"] == "mentioned"                               # name only in the summary


def test_title_mentions_rank_above_summary_mentions():
    r = news.news_for("AAPL", limit=3)
    assert all(i["relevance"] == "headline" for i in r["items"])


def test_broker_notes_are_excluded():
    titles = [i["title"] for i in news.news_for("BARC.L")["items"]]
    assert titles == ["Barclays profit falls as costs rise"]


def test_yahoo_down_still_uses_feeds_and_says_so():
    FakeTicker.fail = {"AAPL"}
    r = news.news_for("AAPL")
    assert [i["publisher"] for i in r["items"]] == ["BBC News"] and r["sources_unavailable"] == ["Yahoo Finance"]


def test_get_news_validation_and_total_outage(monkeypatch):
    with pytest.raises(ValueError):
        news.get_news(["bad symbol!"])
    with pytest.raises(ValueError):
        news.get_news([f"S{i}" for i in range(9)])
    FakeTicker.fail = {"AAPL"}
    monkeypatch.setenv("NEWS_RSS_FEEDS", "none")
    with pytest.raises(news.NewsUnavailable):
        news.get_news(["AAPL"])


def test_results_are_cached():
    calls = []
    orig = FakeTicker.get_news
    FakeTicker.get_news = lambda self, **kw: calls.append(self.sym) or orig(self, **kw)
    try:
        news.get_news(["AAPL"]); news.get_news(["AAPL"])
    finally:
        FakeTicker.get_news = orig
    assert calls == ["AAPL"]


# ------------------------------------------------------------------ API + chat tool
@pytest.fixture()
def client():
    from finance_agents.agent import root_agent
    with TestClient(server.create_app(agent=root_agent, webclient_dir="")) as c:
        yield c


def test_api_news(client):
    r = client.get("/api/news", params={"symbols": "aapl,BARC.L", "limit": 2})
    assert r.status_code == 200
    body = r.json()
    assert set(body["results"]) == {"AAPL", "BARC.L"} and len(body["results"]["AAPL"]["items"]) == 2
    assert body["window_days"] == 183 and any("rule-based" in n for n in body["notes"])
    assert client.get("/api/news", params={"symbols": "bad symbol!"}).status_code == 400
    assert client.get("/api/news", params={"symbols": "AAPL", "limit": 50}).status_code == 422


def test_api_news_outage_is_503_without_details(client, monkeypatch):
    FakeTicker.fail = {"AAPL"}
    monkeypatch.setenv("NEWS_RSS_FEEDS", "none")
    r = client.get("/api/news", params={"symbols": "AAPL"})
    assert r.status_code == 503 and "throttled" not in r.text


def test_chat_tool_is_registered_and_mapped():
    calc = importlib.import_module("finance_agents.calculation_agent")
    assert calc.get_stock_news in calc.CALCULATION_TOOLS
    out = calc.get_stock_news(["AAPL"], 2)
    assert "AAPL" in out["results"]
    assert calc.get_stock_news(["bad symbol!"])["error"]                     # tool_guard: error dict, no raise


def test_failed_feed_is_not_retried_straight_away(monkeypatch):
    calls = []

    def boom(name, url):
        calls.append(url)
        raise ConnectionError("blocked")

    monkeypatch.setattr(news, "_fetch_feed", boom)
    r = news.get_news(["AAPL", "BARC.L"])
    news.get_news(["AAPL"])
    assert len(calls) == 1                                                   # once, then remembered as down
    assert r["results"]["AAPL"]["sources_unavailable"] == ["BBC News"]
