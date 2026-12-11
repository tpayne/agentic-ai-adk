"""
Deterministic stand-ins for yfinance used by the unit tests (no network).

``FakeMarket.download`` mimics ``yf.download`` in yfinance >= 0.2.48: it ALWAYS
returns MultiIndex ``(Price, Ticker)`` columns, even for a single symbol — the
shape that broke the original tools — so the tests exercise the real
flattening helpers in ``market_data``.

Prices are built so that each stock's daily return is
``beta * market_return + noise``, which lets tests assert computed betas.
"""
from __future__ import annotations

import zlib
from typing import Dict, Iterable, List, Optional

import numpy as np
import pandas as pd

_PERIOD_DAYS = {"1d": 1, "5d": 5, "1mo": 21, "3mo": 63, "6mo": 126, "ytd": 200, "1y": 252,
                "2y": 504, "5y": 1260, "10y": 2520, "max": 2520}


class SymbolSpec:
    def __init__(self, beta: float = 1.0, drift: float = 0.0004, noise: float = 0.01,
                 start: float = 100.0, constant: Optional[float] = None, volume: int = 1_000_000):
        self.beta, self.drift, self.noise, self.start = beta, drift, noise, start
        self.constant, self.volume = constant, volume


class FakeMarket:
    """Callable replacement for yf.download with configurable symbols."""

    def __init__(self, specs: Optional[Dict[str, SymbolSpec]] = None, market_symbol: str = "^GSPC",
                 seed: int = 7):
        self.specs = specs or {}
        self.market_symbol = market_symbol
        self.seed = seed
        self.calls: List[dict] = []
        self.fail_times = 0          # raise a rate-limit error this many times first
        self.missing: set = set()    # symbols that return no data

    def _n_days(self, period: Optional[str], start: Optional[str]) -> int:
        if start:
            return max(2, int(np.busday_count(pd.Timestamp(start).date(), pd.Timestamp.today().date())))
        return _PERIOD_DAYS.get(period or "1y", 252)

    def _market_returns(self, n: int) -> np.ndarray:
        rng = np.random.default_rng(self.seed)
        return rng.normal(0.0004, 0.01, n)

    def close_path(self, sym: str, n: int) -> np.ndarray:
        spec = self.specs.get(sym, SymbolSpec())
        if spec.constant is not None:
            return np.full(n, spec.constant, dtype=float)
        m = self._market_returns(n)
        if sym == self.market_symbol:
            r = m
        else:
            rng = np.random.default_rng(zlib.crc32(sym.encode()))  # stable across runs (hash() is salted)
            r = spec.beta * m + (spec.drift - spec.beta * 0.0004) + rng.normal(0, spec.noise, n)
        r[0] = 0.0
        return spec.start * np.cumprod(1 + r)

    def __call__(self, tickers, period=None, interval="1d", start=None, end=None, **kw):
        self.calls.append({"tickers": tickers, "period": period, "start": start, "interval": interval})
        if self.fail_times > 0:
            self.fail_times -= 1

            class YFRateLimitError(Exception):
                pass
            raise YFRateLimitError("Too Many Requests. Rate limited.")
        syms = [tickers] if isinstance(tickers, str) else list(tickers)
        n = self._n_days(period, start)
        idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=n)
        frames = {}
        for s in syms:
            if s in self.missing:
                continue
            c = self.close_path(s, n)
            spec = self.specs.get(s, SymbolSpec())
            frames[("Close", s)] = c
            frames[("Open", s)] = c * 0.999
            frames[("High", s)] = c * 1.01
            frames[("Low", s)] = c * 0.99
            frames[("Volume", s)] = np.full(n, spec.volume, dtype=float)
        if not frames:
            return pd.DataFrame()
        df = pd.DataFrame(frames, index=idx)
        df.columns = pd.MultiIndex.from_tuples(df.columns, names=["Price", "Ticker"])
        return df.sort_index(axis=1)


def statements(values: Dict[str, Iterable[float]]) -> pd.DataFrame:
    """Financial statement frame: rows = line items, 2 columns = [latest, prior] fiscal years."""
    cols = [pd.Timestamp("2025-12-31"), pd.Timestamp("2024-12-31")]
    return pd.DataFrame({k: list(v) for k, v in values.items()}, index=cols).T


class FakeTicker:
    """Minimal yf.Ticker replacement. Configure per-symbol data via the class registry."""

    registry: Dict[str, dict] = {}

    def __init__(self, symbol: str):
        self.symbol = symbol
        d = FakeTicker.registry.get(symbol, {})
        self.info = d.get("info", {})
        self.financials = d.get("financials", pd.DataFrame())
        self.balance_sheet = d.get("balance_sheet", pd.DataFrame())
        self.cashflow = d.get("cashflow", pd.DataFrame())
        self._history = d.get("history")

    def history(self, start=None, end=None, interval="1d"):
        if self._history is not None:
            return self._history
        return pd.DataFrame()


# A financially "perfect" company (Piotroski 9/9) and a weak one.
STRONG_STATEMENTS = dict(
    financials=statements({"Net Income": [120, 100], "Gross Profit": [500, 400],
                           "Total Revenue": [1000, 900], "EBIT": [200, 180],
                           "Reconciled Depreciation": [50, 45], "Tax Provision": [30, 25],
                           "Interest Expense": [10, 10]}),
    balance_sheet=statements({"Total Assets": [1000, 1000], "Long Term Debt": [100, 150],
                              "Current Assets": [400, 300], "Current Liabilities": [200, 200],
                              "Ordinary Shares Number": [50, 50]}),
    cashflow=statements({"Operating Cash Flow": [200, 150]}),
)
WEAK_STATEMENTS = dict(
    financials=statements({"Net Income": [-50, 10], "Gross Profit": [100, 200],
                           "Total Revenue": [800, 900]}),
    balance_sheet=statements({"Total Assets": [1000, 900], "Long Term Debt": [300, 200],
                              "Current Assets": [100, 200], "Current Liabilities": [200, 200],
                              "Ordinary Shares Number": [60, 50]}),
    cashflow=statements({"Operating Cash Flow": [-10, 20]}),
)
