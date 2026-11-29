import duckdb
import pandas as pd
import pytest

from audience import synthetic
from audience.brief import Brief
from audience.evidence import Evidence
from audience.graph import run_plan
from audience.sizing import DEFAULT_CUTOFFS, MARKET_OVERRIDES, TierCutoffs, cutoffs_for, size, tier
from audience.text_to_sql import MockTextToSql
from tests import initial_design


def tiny_warehouse() -> duckdb.DuckDBPyConnection:
    """DE: 1000 members, 600 reachable. Members 1-50 opted out of email."""
    ids = range(1, 1001)
    members = pd.DataFrame(
        {
            "member_id": list(ids),
            "market": ["DE"] * 1000,
            "email_opt_in": [i > 50 and i <= 650 for i in ids],
            "email_blocked": [False] * 1000,
        }
    )
    con = duckdb.connect()
    con.register("_m", members)
    con.execute("create table members as select * from _m")
    return con


def ev(sql: str) -> Evidence:
    return Evidence(fingerprint="fp", status="retrieved", count=0, sql=sql)


# --- the tier ------------------------------------------------------------------------


def test_tier_boundaries():
    c = TierCutoffs(min_reachable=50, large_share=0.5)
    assert tier(49, 1000, c) == "small"
    assert tier(50, 1000, c) == "healthy"
    assert tier(500, 1000, c) == "healthy"
    assert tier(501, 1000, c) == "large"


def test_small_is_a_count_not_a_share():
    # The same 40 reachable members are too few in a small market and in a large one.
    c = DEFAULT_CUTOFFS
    assert tier(40, 1_000, c) == tier(40, 100_000, c) == "small"


def test_market_override_wins_over_the_default(monkeypatch):
    override = TierCutoffs(min_reachable=80, large_share=0.5)
    monkeypatch.setitem(MARKET_OVERRIDES, "JP", override)
    assert cutoffs_for("JP") == override
    assert cutoffs_for("DE") == DEFAULT_CUTOFFS


# --- the funnel: matched, then reachable -----------------------------------------------


def test_tier_uses_reachable_numerator_and_denominator():
    con = tiny_warehouse()
    # 50 members, all opted out: a healthy raw share, but nobody can receive the email.
    s = size(con, ev("select member_id from members where member_id <= 50"), ["DE"])
    de = s.markets[0]
    assert (de.matched, de.reachable, de.reachable_base) == (50, 0, 600)
    assert de.tier == "small"


def test_reachable_is_opted_in_and_not_blocked():
    con = tiny_warehouse()
    con.execute("update members set email_blocked = true where member_id = 100")
    s = size(con, ev("select member_id from members where member_id between 51 and 150"), ["DE"])
    assert s.markets[0].reachable == 99
    assert s.markets[0].reachable_base == 599


def test_unretrieved_evidence_is_not_sized():
    con = tiny_warehouse()
    assert size(con, Evidence(fingerprint="fp", status="unretrieved"), ["DE"]) is None


# --- regression: advisory, not a gate --------------------------------------------------


def test_initial_gate_discards_a_small_valid_audience():
    # 12 reachable members out of 20,000: a niche launch list the marketer may well want.
    assert not initial_design.size_gate(matched=12, all_members=20_000)


def test_small_audiences_stay_in_the_plan_with_a_label():
    brief = Brief(markets=["TW"], product_line="router", campaign_type="promotion")
    con = synthetic.load(synthetic.generate(n_members=20_000, seed=0))
    out = run_plan(brief, _fake(), MockTextToSql(con), warehouse=con)
    assert len(out["sizing"]) == len(out["ideas"])
    tiers = {m.tier for s in out["sizing"] if s for m in s.markets}
    assert "small" in tiers
    tw_members = con.execute("select count(*) from members where market = 'TW'").fetchone()[0]
    gated = [s for s in out["sizing"] if s and not initial_design.size_gate(s.matched, tw_members)]
    assert gated, "the initial gate would have discarded at least one of these ideas"


def _fake():
    from audience.fakes import fake_responder
    from audience.llm import FakeChatModel

    return FakeChatModel(fake_responder)


@pytest.mark.parametrize("market", synthetic.MARKETS)
def test_every_market_has_a_reachable_base(market):
    con = synthetic.load(synthetic.generate(n_members=2000, seed=0))
    s = size(con, ev("select member_id from members"), [market])
    assert s.markets[0].reachable_base > 0
