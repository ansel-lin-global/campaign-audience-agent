"""Plan audiences for one campaign brief on synthetic data.

uv run python -m audience.demo --brief "Launch our new monitor in DE and JP"
"""

import argparse

from audience import synthetic
from audience.brief import extract_brief
from audience.fakes import fake_responder
from audience.graph import run_plan
from audience.llm import ChatModel, FakeChatModel, GeminiChatModel
from audience.text_to_sql import MockTextToSql

DEFAULT_BRIEF = "Launch our new monitor in DE and JP"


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

    out = run_plan(brief, llm, agent)
    print("\nSources:")
    for run in out["source_runs"]:
        print(f"  {run['source']:<13} {run['status']:<8} {run['ideas']} ideas")
    if out["missing_required"]:
        print(f"Missing required source: {', '.join(out['missing_required'])}")

    print(f"\nAudience ideas ({len(out['ideas'])} after removing duplicates):")
    for h, ev in zip(out["ideas"], out["evidence"], strict=True):
        size = f"{ev.count:>6,} members" if ev.count is not None else f"{ev.status:>14}"
        print(f"  {size}  {h.label}  [{', '.join(h.sources)}]")
        for c in ev.conditions:
            print(f"  {'':>14}  negotiated {c.id} = {c.value} ({c.basis})")
        if ev.reason:
            print(f"  {'':>14}  {ev.reason}")


if __name__ == "__main__":
    main()
