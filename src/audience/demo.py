"""Plan audiences for one campaign brief on synthetic data, then refine them in a
scripted conversation: swap one idea out, adjust another, accept.

uv run python -m audience.demo --brief "Launch our new monitor in DE and JP"
"""

import argparse

from audience import synthetic
from audience.brief import extract_brief
from audience.fakes import fake_responder
from audience.graph import PlanSession
from audience.hypothesis import fingerprint
from audience.llm import ChatModel, FakeChatModel, GeminiChatModel
from audience.refine import Card
from audience.text_to_sql import MockTextToSql

DEFAULT_BRIEF = "Launch our new monitor in DE and JP"
# (action, card position, instruction): the marketer's side of the conversation.
SCRIPT = [
    ("want_other", 2, ""),
    ("adjust", 0, "only the last 30 days"),
    ("accept", None, ""),
]


def print_board(cards: list[Card]) -> None:
    print("  reachable  (matched)  tier by market")
    for n, card in enumerate(cards, 1):
        h, ev, sz = card.idea, card.evidence, card.sizing
        if sz:
            tiers = ", ".join(f"{m.market} {m.tier}" for m in sz.markets)
            print(f"{n} {sz.reachable:>9,}  ({sz.matched:>7,})  {tiers}")
        else:
            print(f"{n} {ev.status:>9}")
        print(f"  {'':>20}  {h.label}  [{', '.join(h.sources)}]")
        for adj in card.adjustments:
            print(f"  {'':>20}  adjusted by the marketer: {adj.request!r}")
        for c in ev.conditions:
            print(f"  {'':>20}  negotiated {c.id} = {c.value} ({c.basis})")
        if ev.reason:
            print(f"  {'':>20}  {ev.reason}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--brief", default=DEFAULT_BRIEF)
    parser.add_argument("--members", type=int, default=20_000)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--llm", choices=["fake", "gemini"], default="fake")
    args = parser.parse_args(argv)

    llm: ChatModel = FakeChatModel(fake_responder) if args.llm == "fake" else GeminiChatModel()
    agent = MockTextToSql(synthetic.load(synthetic.generate(args.members, args.seed)))

    brief = extract_brief(args.brief, llm)
    print(f"Brief: {args.brief}")
    print(f"Markets: {', '.join(brief.markets)}")
    print(f"Product line: {brief.product_line}")
    print(f"Campaign type: {brief.campaign_type}")

    session = PlanSession(llm, agent, agent.con)
    out = session.start(brief)
    print("\nSources:")
    for run in out["source_runs"]:
        print(f"  {run['source']:<13} {run['status']:<8} {run['ideas']} ideas")
    if out["missing_required"]:
        print(f"Missing required source: {', '.join(out['missing_required'])}")

    print(
        f"\nAudience ideas: {len(out['ideas'])} after removing duplicates, "
        f"{len(out['cards'])} shown, {len(out['reserve'])} in reserve"
    )
    print_board(out["cards"])

    for action, position, instruction in SCRIPT:
        if not session.waiting:
            break
        reply = {"action": action, "instruction": instruction}
        said = action.replace("_", " ")
        if position is not None:
            reply["idea"] = fingerprint(out["cards"][position].idea)
            said += f" card {position + 1}"
        if instruction:
            said += f": {instruction!r}"
        print(f"\nMarketer> {said}")
        out = session.send(reply)
        print(f"Agent> {out['message']}")
        if out["status"] == "awaiting_feedback":
            print_board(out["cards"])


if __name__ == "__main__":
    main()
