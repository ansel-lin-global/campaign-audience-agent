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


# --- evidence: the initial design's handling of text-to-SQL replies ---------------


def forward_to_marketer(reply) -> str:
    """The initial design passed clarifying questions straight to the marketer."""
    return "Please answer: " + " / ".join(q.text for q in reply.questions)


def sum_breakdown(reply) -> int:
    """The first negotiator read a per-segment breakdown as the audience size."""
    return sum(reply.rows.values())


def settle(settled: dict, new_answers: dict) -> dict:
    """The first negotiator kept only the latest round's answers."""
    return dict(new_answers)


# --- sizing: the initial hard gate ---------------------------------------------------

GATE_SMALL = 0.01  # illustrative values
GATE_LARGE = 0.75


def size_gate(matched: int, all_members: int) -> bool:
    """The initial design kept an idea only if its raw share of all members was inside
    the gate; anything outside was discarded and the run replanned."""
    share = matched / all_members
    return GATE_SMALL <= share <= GATE_LARGE


# --- refinement: the initial design ran once, start to finish ------------------------


def run_again(run_plan, brief, llm, provider, warehouse):
    """With no refinement loop, the only way to get a different idea was to run the
    whole plan again, which proposes the same ideas."""
    return run_plan(brief, llm, provider, warehouse=warehouse)


# --- eval: the initial plan re-scored marketer feedback --------------------------------


def curator_rescore(feedback, curator_opinion: bool):
    """The initial plan had a curator re-judge each piece of feedback; the curator's
    opinion, not the marketer's, became the label."""
    return curator_opinion
