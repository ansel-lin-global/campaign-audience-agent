"""Answer the text-to-SQL agent's clarifying questions on the marketer's behalf.

One structured LLM call per clarification round. The answer comes from the brief and
the idea; code then enforces the rules the LLM must not break.
"""

import json

from pydantic import BaseModel

from audience.brief import Brief
from audience.hypothesis import Hypothesis
from audience.llm import ChatModel
from audience.text_to_sql import ClarifyingQuestion


class NegotiatedAnswer(BaseModel):
    id: str
    value: str
    basis: str  # why this value: shown to the marketer next to the number


class NegotiationReply(BaseModel):
    answers: list[NegotiatedAnswer]
    give_up: bool = False
    reason: str = ""


PROMPT = """A text-to-SQL agent is sizing an audience and asks clarifying questions.
Answer each question from the campaign brief and the audience idea. Never add a market
that is not in the brief. Give a short basis for every answer. If the brief does not
let you answer, set give_up.
Context JSON: {context}"""


def negotiate(
    brief: Brief, idea: Hypothesis, questions: list[ClarifyingQuestion], llm: ChatModel
) -> NegotiationReply:
    context = {
        "brief": brief.model_dump(),
        "idea": idea.model_dump(),
        "questions": [q.model_dump() for q in questions],
    }
    out = llm.structured(PROMPT.format(context=json.dumps(context)), NegotiationReply)
    if out.give_up:
        return out

    asked = {q.id for q in questions}
    answers = [a for a in out.answers if a.id in asked]  # ignore answers to other questions

    for a in answers:
        if a.id == "markets":
            extra = {m.strip() for m in a.value.split(",")} - set(brief.markets)
            if extra:
                return NegotiationReply(
                    answers=[], give_up=True, reason=f"would add markets {sorted(extra)}"
                )

    missing = asked - {a.id for a in answers}
    if missing:
        return NegotiationReply(answers=[], give_up=True, reason=f"no answer for {sorted(missing)}")
    return NegotiationReply(answers=answers)
