"""The initial design, kept only to prove the current one fixes it.

One blended LLM call produced every audience idea at once. Nothing recorded which
kind of evidence an idea came from, and nothing removed duplicates.
"""

from pydantic import BaseModel

from audience.brief import Brief
from audience.hypothesis import Targeting
from audience.llm import ChatModel


class BlendedIdea(BaseModel):
    label: str
    targeting: Targeting


class BlendedIdeas(BaseModel):
    ideas: list[BlendedIdea]


def blended_ideas(brief: Brief, llm: ChatModel) -> list[BlendedIdea]:
    prompt = (
        "Propose audiences using behavior, purchase history, the sales kit and "
        f"business review notes.\nBrief: {brief.model_dump_json()}"
    )
    return llm.structured(prompt, BlendedIdeas).ideas
