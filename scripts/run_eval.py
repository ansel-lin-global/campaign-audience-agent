"""Run the eval on a synthetic labelled set (ADR 005).

Plans are run for a grid of briefs. A simulated marketer labels cards (rubric) and
adjustments (instruction fidelity) by fixed rules plus seeded noise; a simulated
curator labels a small faithfulness set. Each LLM judge runs in shadow mode next to
those labels and is reported per check.

The simulated marketer is a stand-in for real feedback, so the numbers below say how
the graduation mechanism behaves, not how good any judge is in production.

    uv run python scripts/run_eval.py
"""

import itertools
import random

from audience import synthetic
from audience.brief import Brief
from audience.evaluation import (
    Feedback,
    check_report,
    faithfulness_input,
    fidelity_input,
    judge,
    marketer_view,
    rubric_input,
    structural_check,
    to_label,
)
from audience.fakes import fake_responder
from audience.graph import PlanSession
from audience.hypothesis import fingerprint
from audience.llm import FakeChatModel
from audience.text_to_sql import MockTextToSql

SEED = 0
FLIP_RATE = 0.1  # how often the simulated marketer disagrees with their own rule
NOISE_RATE = 0.05  # feedback with "test" in the notes
MARKET_SETS = [["DE", "JP"], ["US"], ["TW", "BR"]]
INSTRUCTIONS = [
    "only the last 30 days",
    "last 90 days",
    "viewed instead",
    "make it more premium",  # the adjuster cannot act on this; nothing changes
    "bought keyboard",
]
CURATOR_SET = 12


def marketer_likes(card, brief) -> bool:
    """Rule: reachable in some market, and about the brief's product or backed by the
    sales kit or purchase history."""
    sz = card.sizing
    reachable = bool(sz) and any(m.tier != "small" for m in sz.markets)
    relevant = brief.product_line in card.idea.targeting.product_lines or bool(
        {"sales_kit", "history"} & set(card.idea.sources)
    )
    return reachable and relevant


def noisy(rng: random.Random, value: bool) -> tuple[bool, str]:
    if rng.random() < NOISE_RATE:
        return value, "test"
    return (not value if rng.random() < FLIP_RATE else value), ""


def main() -> None:
    rng = random.Random(SEED)
    con = synthetic.load(synthetic.generate(20_000, SEED))
    llm = FakeChatModel(fake_responder)
    rubric, fidelity, faithful, structural = [], [], [], []
    filtered = {"rubric": 0, "instruction_fidelity": 0}

    briefs = itertools.product(
        synthetic.PRODUCT_LINES, ["launch", "winback", "promotion"], MARKET_SETS
    )
    for i, (product, kind, markets) in enumerate(briefs):
        brief = Brief(markets=markets, product_line=product, campaign_type=kind)
        brief_text = f"{kind} {product} in {' and '.join(markets)}"
        session = PlanSession(llm, MockTextToSql(con), con)
        first = session.start(brief)

        for card in first["cards"]:
            structural.append(structural_check(card))
            thumbs, notes = noisy(rng, marketer_likes(card, brief))
            fb = Feedback(
                card=fingerprint(card.idea), check="rubric", thumbs_up=thumbs, notes=notes
            )
            label = to_label(fb)
            if label is None:
                filtered["rubric"] += 1
                continue
            verdict = judge("rubric", rubric_input(brief_text, marketer_view(card)), llm)
            rubric.append((label, verdict.passed))
            if len(faithful) < CURATOR_SET:
                v = judge(
                    "faithfulness", faithfulness_input(marketer_view(card), card.evidence), llm
                )
                faithful.append((True, v.passed))  # curator: every card matched its evidence

        before = first["cards"][0]
        request = INSTRUCTIONS[i % len(INSTRUCTIONS)]
        after_state = session.send(
            {"action": "adjust", "idea": fingerprint(before.idea), "instruction": request}
        )
        after = after_state["cards"][0]
        if not after.adjustments:  # refused (would duplicate or revive an idea)
            continue
        structural.append(structural_check(after))
        did_it = after.idea.targeting != before.idea.targeting
        thumbs, notes = noisy(rng, did_it)
        fb = Feedback(
            card=fingerprint(after.idea),
            check="instruction_fidelity",
            thumbs_up=thumbs,
            notes=notes,
        )
        label = to_label(fb)
        if label is None:
            filtered["instruction_fidelity"] += 1
            continue
        payload = fidelity_input(request, marketer_view(before), marketer_view(after))
        fidelity.append((label, judge("instruction_fidelity", payload, llm).passed))

    print(
        f"Synthetic labelled set: seed {SEED}, {len(MARKET_SETS) * 15} briefs, "
        f"flip rate {FLIP_RATE:.0%}, noise rate {NOISE_RATE:.0%}.\n"
    )
    print(f"structural (code): {sum(structural)}/{len(structural)} cards pass\n")
    print("| check | labels | filtered as noise | raw agreement | kappa | status |")
    print("|---|---:|---:|---:|---:|---|")
    for name, pairs in [
        ("rubric", rubric),
        ("instruction_fidelity", fidelity),
        ("faithfulness", faithful),
    ]:
        r = check_report(name, [h for h, _ in pairs], [j for _, j in pairs])
        print(
            f"| {name} | {r.n} | {filtered.get(name, 0)} | {r.raw_agreement:.2f} "
            f"| {'n/a' if r.kappa is None else f'{r.kappa:.2f}'} | {r.status} |"
        )


if __name__ == "__main__":
    main()
