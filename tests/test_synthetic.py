import pandas as pd

from audience import synthetic


def test_same_seed_gives_identical_tables():
    a = synthetic.generate(n_members=500, seed=7)
    b = synthetic.generate(n_members=500, seed=7)
    for name in a:
        pd.testing.assert_frame_equal(a[name], b[name])


def test_different_seed_gives_different_tables():
    a = synthetic.generate(n_members=500, seed=1)
    b = synthetic.generate(n_members=500, seed=2)
    assert not a["members"].equals(b["members"])


def test_tables_are_consistent():
    t = synthetic.generate(n_members=1000, seed=0)
    members, orders, events = t["members"], t["orders"], t["events"]

    assert members["member_id"].is_unique
    assert set(members["market"]) == set(synthetic.MARKETS)
    assert set(orders["member_id"]) <= set(members["member_id"])
    assert set(events["member_id"]) <= set(members["member_id"])
    assert set(orders["product_line"]) <= set(synthetic.PRODUCT_LINES)
    assert set(events["event"]) <= set(synthetic.EVENTS)
    assert orders["order_date"].max() <= synthetic.TODAY
    assert events["event_date"].max() <= synthetic.TODAY
    # Some opted-in members are blocked, so "opted in" and "reachable" differ.
    reachable = members["email_opt_in"] & ~members["email_blocked"]
    assert 0 < reachable.sum() < members["email_opt_in"].sum()


def test_load_into_duckdb():
    t = synthetic.generate(n_members=300, seed=0)
    con = synthetic.load(t)
    assert con.execute("select count(*) from members").fetchone()[0] == 300
