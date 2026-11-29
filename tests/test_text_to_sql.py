from datetime import timedelta

import pytest

from audience import synthetic
from audience.text_to_sql import MockTextToSql


@pytest.fixture(scope="module")
def tables():
    return synthetic.generate(n_members=3000, seed=3)


@pytest.fixture
def agent(tables):
    return MockTextToSql(synthetic.load(tables))


def buyers(tables, markets, products, days, min_amount=None):
    m, o = tables["members"], tables["orders"]
    since = synthetic.TODAY - timedelta(days=days)
    hits = o[o["product_line"].isin(products) & (o["order_date"] > since)]
    ids = set(hits["member_id"]) & set(m[m["market"].isin(markets)]["member_id"])
    if min_amount is not None:
        ids &= set(o[o["amount"] >= min_amount]["member_id"])
    return len(ids)


def test_counts_buyers_matching_an_independent_computation(tables, agent):
    r = agent.ask("How many members in DE and JP bought a monitor in the last 180 days?")
    assert r.kind == "count"
    assert r.count == buyers(tables, ["DE", "JP"], ["monitor"], 180) > 0
    assert "select" in r.sql.lower()


def test_counts_viewers(tables, agent):
    r = agent.ask("How many members in US viewed a laptop in the last 30 days?")
    m, e = tables["members"], tables["events"]
    since = synthetic.TODAY - timedelta(days=30)
    hits = e[(e["event"] == "view") & (e["product_line"] == "laptop") & (e["event_date"] > since)]
    assert r.count == len(set(hits["member_id"]) & set(m[m["market"] == "US"]["member_id"]))


def test_asks_for_a_window_then_an_undefined_term_then_answers(tables, agent):
    r = agent.ask("How many high-value members in DE bought a monitor?")
    assert r.kind == "clarification"
    assert [q.id for q in r.questions] == ["window"]

    r = agent.reply(r.task_id, {"window": "365"})
    assert [q.id for q in r.questions] == ["term:high-value"]

    r = agent.reply(r.task_id, {"term:high-value": "300"})
    assert r.kind == "count"
    assert r.count == buyers(tables, ["DE"], ["monitor"], 365, min_amount=300)


def test_asks_for_markets_when_none_are_named(agent):
    r = agent.ask("How many members bought a router in the last 365 days?")
    assert [q.id for q in r.questions] == ["markets"]


def test_several_product_lines_get_a_breakdown_unless_a_distinct_total_is_asked(tables, agent):
    q = "How many members in US bought a monitor or keyboard in the last 365 days?"
    r = agent.ask(q)
    assert r.kind == "breakdown"
    assert set(r.rows) == {"monitor", "keyboard"}

    r = agent.ask(q + " Give one distinct total.")
    assert r.kind == "count"
    assert r.count == buyers(tables, ["US"], ["monitor", "keyboard"], 365)
