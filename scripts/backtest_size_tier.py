"""Backtest the size tier on synthetic data (ADR 003).

Runs the full plan for every product line x campaign type x single market, sizes every
retrieved idea, and compares labelling rules against one criterion: a list is too small
when it has fewer than MIN_READABLE reachable members, too few to read a send's result.
MIN_READABLE is an assumption, not a measured value; change it and re-run.

    uv run python scripts/backtest_size_tier.py
"""

import itertools
from collections import defaultdict

from audience import synthetic
from audience.brief import Brief
from audience.fakes import fake_responder
from audience.graph import run_plan
from audience.llm import FakeChatModel
from audience.text_to_sql import MockTextToSql

MIN_READABLE = 50
SHARE_CUTOFFS = [0.005, 0.01, 0.02, 0.03, 0.04, 0.05]
SEEDS = [0, 1, 2]
MEMBERS = 20_000


def f1(pred: list[bool], truth: list[bool]) -> float:
    tp = sum(p and t for p, t in zip(pred, truth, strict=True))
    fp = sum(p and not t for p, t in zip(pred, truth, strict=True))
    fn = sum(t and not p for p, t in zip(pred, truth, strict=True))
    return 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else 1.0


def collect() -> dict[str, list[tuple[int, int, int, int]]]:
    """market -> [(reachable, reachable_base, matched, all_members_in_market)]"""
    llm = FakeChatModel(fake_responder)
    points = defaultdict(list)
    for seed in SEEDS:
        con = synthetic.load(synthetic.generate(MEMBERS, seed))
        agent = MockTextToSql(con)
        market_sizes = dict(
            con.execute("select market, count(*) from members group by 1").fetchall()
        )
        for product, kind, market in itertools.product(
            synthetic.PRODUCT_LINES, ["launch", "winback", "promotion"], synthetic.MARKETS
        ):
            brief = Brief(markets=[market], product_line=product, campaign_type=kind)
            for s in run_plan(brief, llm, agent, warehouse=con)["sizing"]:
                if s:
                    m = s.markets[0]
                    points[market].append(
                        (m.reachable, m.reachable_base, m.matched, market_sizes[market])
                    )
    return points


def main() -> None:
    points = collect()
    markets = list(synthetic.MARKETS)

    print(
        f"Criterion: fewer than {MIN_READABLE} reachable members. Seeds {SEEDS}, {MEMBERS:,} members.\n"
    )
    print("| market | mean reachable base | sized ideas | below criterion |")
    print("|---|---:|---:|---:|")
    for m in markets:
        pts = points[m]
        base = sum(p[1] for p in pts) / len(pts)
        small = sum(p[0] < MIN_READABLE for p in pts)
        print(f"| {m} | {base:,.0f} | {len(pts)} | {small} |")

    print("\nF1 of `share of reachable base < cutoff` against the criterion:\n")
    print("| cutoff | " + " | ".join(markets) + " | all |")
    print("|---|" + "---:|" * (len(markets) + 1))
    for c in SHARE_CUTOFFS:
        row, all_pred, all_truth = [], [], []
        for m in markets:
            pred = [p[0] / p[1] < c for p in points[m]]
            truth = [p[0] < MIN_READABLE for p in points[m]]
            row.append(f"{f1(pred, truth):.2f}")
            all_pred += pred
            all_truth += truth
        print(f"| {c:.1%} | " + " | ".join(row) + f" | {f1(all_pred, all_truth):.2f} |")

    all_pts = [p for m in markets for p in points[m]]
    gate = sum(not (0.01 <= p[2] / p[3] <= 0.75) for p in all_pts)
    print(
        f"\nInitial hard gate (raw share of all members in the market outside 1%-75%): "
        f"discards {gate} of {len(all_pts)} sized ideas."
    )
    raw_small = sum(p[2] / p[3] < 0.01 for p in all_pts)
    reach_small = sum(p[0] / p[1] < 0.01 for p in all_pts)
    disagree = sum((p[2] / p[3] < 0.01) != (p[0] / p[1] < 0.01) for p in all_pts)
    print(
        f"At a 1% cutoff, raw vs reachable denominators: {raw_small} vs {reach_small} ideas "
        f"labelled small; {disagree} ideas get a different label."
    )
    print(f"Largest reachable share of any idea: {max(p[0] / p[1] for p in all_pts):.1%}")


if __name__ == "__main__":
    main()
