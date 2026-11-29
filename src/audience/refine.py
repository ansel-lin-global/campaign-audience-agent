"""The marketer's refinement loop: adjust a card, swap it for another idea, or accept.

`revise` is a plain function over the plan's cards so it can be tested without the
graph; the graph pauses with `interrupt()` before each call.
"""

import json
from typing import Literal

import duckdb
from pydantic import BaseModel

from audience.brief import Brief
from audience.evidence import Evidence, fetch_evidence
from audience.hypothesis import Hypothesis, Targeting, fingerprint
from audience.llm import ChatModel
from audience.sizing import Sizing, size
from audience.text_to_sql import TextToSqlProvider

SHOW_MAX = 5
MAX_REVISIONS = 5


class Adjustment(BaseModel):
    request: str
    before: Targeting
    after: Targeting


class Card(BaseModel):
    idea: Hypothesis
    evidence: Evidence
    sizing: Sizing | None
    adjustments: list[Adjustment] = []


class Reply(BaseModel):
    action: Literal["accept", "adjust", "want_other"]
    idea: str | None = None  # fingerprint of the card the reply is about
    instruction: str = ""


class AdjustedIdea(BaseModel):
    label: str
    targeting: Targeting


ADJUST_PROMPT = """Adjust this audience as the marketer asked. Change only what the
request says; keep every other part of the targeting as it is.
Context JSON: {context}"""


def adjust_idea(idea: Hypothesis, instruction: str, llm: ChatModel) -> Hypothesis:
    context = {"idea": idea.model_dump(), "request": instruction}
    out = llm.structured(ADJUST_PROMPT.format(context=json.dumps(context)), AdjustedIdea)
    return Hypothesis(label=out.label, targeting=out.targeting, sources=idea.sources)


def build_cards(
    ideas: list[Hypothesis], evidence: list[Evidence], sizing: list[Sizing | None]
) -> tuple[list[Card], list[Card]]:
    cards = [
        Card(idea=h, evidence=e, sizing=s) for h, e, s in zip(ideas, evidence, sizing, strict=True)
    ]
    return cards[:SHOW_MAX], cards[SHOW_MAX:]


def revise(
    state: dict,
    reply: Reply,
    llm: ChatModel,
    provider: TextToSqlProvider,
    warehouse: duckdb.DuckDBPyConnection,
) -> dict:
    """Apply one marketer reply. Returns the state keys that change."""
    if reply.action == "accept":
        return {"status": "accepted", "message": "Accepted."}

    brief: Brief = state["brief"]
    cards: list[Card] = list(state["cards"])
    reserve: list[Card] = list(state["reserve"])
    excluded: list[str] = list(state["excluded"])
    revisions = state["revisions"] + 1
    index = next(i for i, c in enumerate(cards) if fingerprint(c.idea) == reply.idea)
    card = cards[index]

    if reply.action == "want_other":
        excluded.append(reply.idea)
        reserve = [c for c in reserve if fingerprint(c.idea) not in excluded]
        if reserve:
            cards[index] = reserve.pop(0)
            message = f"Swapped out '{card.idea.label}' for '{cards[index].idea.label}'."
        else:
            cards.pop(index)
            message = f"No other ideas left; removed '{card.idea.label}'."
    else:
        new_idea = adjust_idea(card.idea, reply.instruction, llm)
        new_fp = fingerprint(new_idea)
        shown = {fingerprint(c.idea) for i, c in enumerate(cards) if i != index}
        if new_idea.targeting == card.idea.targeting:
            message = f"Could not apply '{reply.instruction}': the audience would not change."
        elif new_fp in excluded:
            message = f"Not adjusted: that matches an idea you swapped out ('{reply.instruction}')."
        elif new_fp in shown:
            message = f"Not adjusted: that idea is already on the board ('{reply.instruction}')."
        else:
            evidence = fetch_evidence(brief, new_idea, provider, llm)
            cards[index] = Card(
                idea=new_idea,
                evidence=evidence,
                sizing=size(warehouse, evidence, brief.markets),
                adjustments=[
                    *card.adjustments,
                    Adjustment(
                        request=reply.instruction,
                        before=card.idea.targeting,
                        after=new_idea.targeting,
                    ),
                ],
            )
            message = f"Adjusted '{card.idea.label}'."

    status = "awaiting_feedback"
    if revisions >= MAX_REVISIONS:
        status = "capped"
        message += f" Revision limit ({MAX_REVISIONS}) reached; the plan stands as shown."
    return {
        "cards": cards,
        "reserve": reserve,
        "excluded": excluded,
        "revisions": revisions,
        "status": status,
        "message": message,
    }
