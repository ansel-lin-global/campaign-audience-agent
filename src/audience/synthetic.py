"""Seeded synthetic members, orders and site events for a multi-market online store.

Stands in for the data warehouse so the whole agent runs offline. Everything is
derived from one seed, so the same seed always gives the same tables.
"""

from datetime import date, timedelta

import duckdb
import numpy as np
import pandas as pd

TODAY = date(2026, 6, 30)
MARKETS = ("US", "DE", "JP", "TW", "BR")
PRODUCT_LINES = ("laptop", "monitor", "headset", "router", "keyboard")
EVENTS = ("view", "add_to_cart", "register_product")

_MARKET_SHARE = np.array([0.35, 0.2, 0.2, 0.1, 0.15])
_OPT_IN_RATE = np.array([0.55, 0.7, 0.45, 0.6, 0.5])  # by market
_BLOCKED_RATE = 0.05
_PRODUCT_SHARE = np.array([0.3, 0.25, 0.2, 0.1, 0.15])
_EVENT_SHARE = np.array([0.75, 0.18, 0.07])
_ORDERS_PER_MEMBER = 0.8
_EVENTS_PER_MEMBER = 4.0
_HISTORY_DAYS = 730


def _dates(rng: np.random.Generator, n: int, days: int) -> pd.Series:
    offsets = rng.integers(0, days, size=n)
    return pd.Series([TODAY - timedelta(days=int(d)) for d in offsets], dtype="object")


def generate(n_members: int = 20_000, seed: int = 0) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)

    market_idx = rng.choice(len(MARKETS), size=n_members, p=_MARKET_SHARE)
    members = pd.DataFrame(
        {
            "member_id": np.arange(1, n_members + 1),
            "market": np.array(MARKETS)[market_idx],
            "signup_date": _dates(rng, n_members, 5 * 365),
            "email_opt_in": rng.random(n_members) < _OPT_IN_RATE[market_idx],
            "email_blocked": rng.random(n_members) < _BLOCKED_RATE,
        }
    )

    n_orders = rng.poisson(_ORDERS_PER_MEMBER, size=n_members)
    order_members = np.repeat(members["member_id"].to_numpy(), n_orders)
    orders = pd.DataFrame(
        {
            "order_id": np.arange(1, len(order_members) + 1),
            "member_id": order_members,
            "product_line": rng.choice(PRODUCT_LINES, size=len(order_members), p=_PRODUCT_SHARE),
            "order_date": _dates(rng, len(order_members), _HISTORY_DAYS),
            "amount": np.round(rng.lognormal(5.0, 0.6, size=len(order_members)), 2),
        }
    )

    n_events = rng.poisson(_EVENTS_PER_MEMBER, size=n_members)
    event_members = np.repeat(members["member_id"].to_numpy(), n_events)
    events = pd.DataFrame(
        {
            "member_id": event_members,
            "event": rng.choice(EVENTS, size=len(event_members), p=_EVENT_SHARE),
            "product_line": rng.choice(PRODUCT_LINES, size=len(event_members), p=_PRODUCT_SHARE),
            "event_date": _dates(rng, len(event_members), _HISTORY_DAYS),
        }
    )

    return {"members": members, "orders": orders, "events": events}


def load(tables: dict[str, pd.DataFrame]) -> duckdb.DuckDBPyConnection:
    """Load the tables into a fresh in-memory DuckDB database."""
    con = duckdb.connect()
    for name, df in tables.items():
        con.register("_df", df)
        con.execute(f"create table {name} as select * from _df")
        con.unregister("_df")
    return con
