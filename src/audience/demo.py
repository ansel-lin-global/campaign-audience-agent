"""Plan audiences for one campaign brief on synthetic data.

uv run python -m audience.demo --brief "Launch our new monitor in DE and JP"
"""

import argparse
import re

from audience import synthetic
from audience.brief import extract_brief
from audience.llm import ChatModel, FakeChatModel, GeminiChatModel
from audience.text_to_sql import MockTextToSql

DEFAULT_BRIEF = "Launch our new monitor in DE and JP"


def fake_responder(prompt: str, schema: type) -> dict:
    """Keyword stand-in for an LLM, reading only the brief part of the prompt."""
    text = prompt.split("Brief:", 1)[1]
    markets = [m for m in synthetic.MARKETS if re.search(rf"\b{m}\b", text)]
    product = next(p for p in synthetic.PRODUCT_LINES if p in text.lower())
    return {"markets": markets, "product_line": product}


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

    question = (
        f"How many members in {' and '.join(brief.markets)} "
        f"bought a {brief.product_line} in the last 365 days?"
    )
    answer = agent.ask(question)
    print(f"Placeholder idea, recent buyers: {answer.count:,} members")


if __name__ == "__main__":
    main()
