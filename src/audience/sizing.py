"""Size a retrieved idea: matched members, then members the channel can reach.

The size tier is advisory: it labels an idea `small`, `healthy` or `large` per market
and never removes an idea or forces a replan. `small` is a count of reachable members
(too few to read a send's result); `large` is a share of the market's reachable base
(barely targeting at all). This is one of the few queries the agent owns directly: a fixed query over
the member list the text-to-SQL agent returned, never written by an LLM.
"""

from dataclasses import dataclass
from typing import Literal

import duckdb
from pydantic import BaseModel

from audience.evidence import Evidence

Tier = Literal["small", "healthy", "large"]

# Reachable on email: opted in and not blocked.
REACHABLE = "m.email_opt_in and not m.email_blocked"


@dataclass(frozen=True)
class TierCutoffs:
    min_reachable: int  # fewer reachable members than this: `small`
    large_share: float  # more than this share of the reachable base: `large`


# See docs/adr/003-size-is-advisory.md and scripts/backtest_size_tier.py.
DEFAULT_CUTOFFS = TierCutoffs(min_reachable=50, large_share=0.5)
MARKET_OVERRIDES: dict[str, TierCutoffs] = {}  # e.g. {"JP": TierCutoffs(80, 0.5)}


class MarketSize(BaseModel):
    market: str
    matched: int
    reachable: int
    reachable_base: int
    share: float
    tier: Tier


class Sizing(BaseModel):
    fingerprint: str
    matched: int
    reachable: int
    markets: list[MarketSize]


def cutoffs_for(market: str) -> TierCutoffs:
    return MARKET_OVERRIDES.get(market, DEFAULT_CUTOFFS)


def tier(reachable: int, base: int, cutoffs: TierCutoffs) -> Tier:
    if reachable < cutoffs.min_reachable:
        return "small"
    if base and reachable / base > cutoffs.large_share:
        return "large"
    return "healthy"


def size(con: duckdb.DuckDBPyConnection, evidence: Evidence, markets: list[str]) -> Sizing | None:
    if evidence.status != "retrieved" or not evidence.sql:
        return None
    cur = con.cursor()
    market_list = ", ".join(f"'{m}'" for m in markets)
    hits = {
        row[0]: row[1:]
        for row in cur.execute(
            f"""select m.market, count(*), count(*) filter (where {REACHABLE})
                from ({evidence.sql}) h join members m using (member_id)
                where m.market in ({market_list}) group by m.market"""
        ).fetchall()
    }
    bases = dict(
        cur.execute(
            f"""select m.market, count(*) filter (where {REACHABLE})
                from members m where m.market in ({market_list}) group by m.market"""
        ).fetchall()
    )
    sized = []
    for market in markets:
        matched, reachable = hits.get(market, (0, 0))
        base = bases.get(market, 0)
        sized.append(
            MarketSize(
                market=market,
                matched=matched,
                reachable=reachable,
                reachable_base=base,
                share=reachable / base if base else 0.0,
                tier=tier(reachable, base, cutoffs_for(market)),
            )
        )
    return Sizing(
        fingerprint=evidence.fingerprint,
        matched=sum(m.matched for m in sized),
        reachable=sum(m.reachable for m in sized),
        markets=sized,
    )
