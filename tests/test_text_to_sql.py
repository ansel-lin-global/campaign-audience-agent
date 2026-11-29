from datetime import timedelta

import pytest

from audience import synthetic
from audience.text_to_sql import MockTextToSql


@pytest.fixture(scope="module")
def tables():
    return synthetic.generate(n_members=3000, seed=3)


@pytest.fixture(scope="module")
def agent(tables):
    return MockTextToSql(synthetic.load(tables))


def expected_buyers(tables, markets, product_line, days):
    m, o = tables["members"], tables["orders"]
    since = synthetic.TODAY - timedelta(days=days)
    hits = o[(o["product_line"] == product_line) & (o["order_date"] > since)]
    ids = set(hits["member_id"]) & set(m[m["market"].isin(markets)]["member_id"])
    return len(ids)


def test_counts_buyers_matching_an_independent_computation(tables, agent):
    answer = agent.ask("How many members in DE and JP bought a monitor in the last 180 days?")
    assert answer.kind == "count"
    assert answer.count == expected_buyers(tables, ["DE", "JP"], "monitor", 180)
    assert answer.count > 0
    assert "select" in answer.sql.lower()


def test_counts_viewers(tables, agent):
    answer = agent.ask("How many members in US viewed a laptop in the last 30 days?")
    m, e = tables["members"], tables["events"]
    since = synthetic.TODAY - timedelta(days=30)
    hits = e[(e["event"] == "view") & (e["product_line"] == "laptop") & (e["event_date"] > since)]
    us = set(m[m["market"] == "US"]["member_id"])
    assert answer.count == len(set(hits["member_id"]) & us)


def test_no_market_means_all_markets(tables, agent):
    answer = agent.ask("How many members bought a router in the last 365 days?")
    assert answer.count == expected_buyers(tables, list(synthetic.MARKETS), "router", 365)
