"""Naive approaches the agent is designed against.

Each one is reproduced here so a test can show it failing on the same input where the
agent's design passes. None of this code is used by the agent.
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
    """One LLM call for every idea: no provenance, no join step."""
    prompt = (
        "Propose audiences using behavior, purchase history, the sales kit and "
        f"business review notes.\nBrief: {brief.model_dump_json()}"
    )
    return llm.structured(prompt, BlendedIdeas).ideas


# --- evidence: naive handling of text-to-SQL replies --------------------------------


def forward_to_marketer(reply) -> str:
    """Pass clarifying questions straight to the marketer."""
    return "Please answer: " + " / ".join(q.text for q in reply.questions)


def sum_breakdown(reply) -> int:
    """Read a per-segment breakdown as the audience size."""
    return sum(reply.rows.values())


def settle(settled: dict, new_answers: dict) -> dict:
    """Keep only the latest round's answers."""
    return dict(new_answers)


# --- sizing: a hard size gate ------------------------------------------------------

GATE_SMALL = 0.01  # illustrative values
GATE_LARGE = 0.75


def size_gate(matched: int, all_members: int) -> bool:
    """Keep an idea only if its raw share of all members is inside the gate; discard
    anything outside and replan."""
    share = matched / all_members
    return GATE_SMALL <= share <= GATE_LARGE


# --- refinement: a single run, start to finish ----------------------------------------


def run_again(run_plan, brief, llm, provider, warehouse):
    """Without a refinement loop, the only way to get a different idea is to run the
    whole plan again, which proposes the same ideas."""
    return run_plan(brief, llm, provider, warehouse=warehouse)


# --- eval: a curator re-scores marketer feedback -------------------------------------


def curator_rescore(feedback, curator_opinion: bool):
    """A curator re-judges each piece of feedback; the curator's opinion, not the
    marketer's, becomes the label."""
    return curator_opinion
