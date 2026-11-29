"""The five hypothesis sources.

Each source is independent: it decides whether it applies to the brief, produces
zero or more ideas, and tags every idea with its own name.
"""

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel

from audience import knowledge
from audience.brief import Brief
from audience.hypothesis import Hypothesis, Targeting
from audience.llm import ChatModel


@dataclass(frozen=True)
class Source:
    name: str
    applies: Callable[[Brief], bool]
    generate: Callable[[Brief, ChatModel], list[Hypothesis]]


def _idea(name: str, label: str, **targeting) -> Hypothesis:
    return Hypothesis(label=label, targeting=Targeting(**targeting), sources=[name])


# --- llm: open brainstorm --------------------------------------------------------


class SourceIdea(BaseModel):
    label: str
    targeting: Targeting


class SourceIdeas(BaseModel):
    ideas: list[SourceIdea]


LLM_PROMPT = """Propose up to three audiences for this campaign.
Each audience is an action (bought, viewed, added to cart, registered) on one or more
product lines within a window of days.
Brief JSON: {brief}"""


def _llm(brief: Brief, llm: ChatModel) -> list[Hypothesis]:
    out = llm.structured(LLM_PROMPT.format(brief=brief.model_dump_json()), SourceIdeas)
    return [Hypothesis(label=i.label, targeting=i.targeting, sources=["llm"]) for i in out.ideas]


# --- behavior: on-site signals for the brief's product line -----------------------


def _behavior(brief: Brief, llm: ChatModel) -> list[Hypothesis]:
    p = brief.product_line
    return [
        _idea(
            "behavior",
            f"Added a {p} to cart",
            action="added to cart",
            product_lines=[p],
            window_days=30,
        ),
        _idea("behavior", f"Viewed a {p}", action="viewed", product_lines=[p], window_days=90),
    ]


# --- history: purchase history ----------------------------------------------------


def _history(brief: Brief, llm: ChatModel) -> list[Hypothesis]:
    p = brief.product_line
    ideas = [
        _idea(
            "history",
            f"Bought a {c} this year",
            action="bought",
            product_lines=[c],
            window_days=365,
        )
        for c in knowledge.load("complements").get(p, [])
    ]
    if brief.campaign_type == "winback":
        ideas.append(
            _idea(
                "history", f"Lapsed {p} buyers", action="bought", product_lines=[p], window_days=730
            )
        )
    return ideas


# --- sales_kit and review_notes: curated knowledge ---------------------------------


def _sales_kit(brief: Brief, llm: ChatModel) -> list[Hypothesis]:
    kit = knowledge.load("sales_kits")[brief.product_line]
    return [_idea("sales_kit", **i) for i in kit["ideas"]]


def _review_notes(brief: Brief, llm: ChatModel) -> list[Hypothesis]:
    notes = knowledge.load("review_notes")
    return [
        _idea("review_notes", **i) for m in brief.markets if m in notes for i in notes[m]["ideas"]
    ]


SOURCES: dict[str, Source] = {
    s.name: s
    for s in [
        Source("llm", lambda b: True, _llm),
        Source("behavior", lambda b: True, _behavior),
        Source("history", lambda b: b.product_line in knowledge.load("complements"), _history),
        Source("sales_kit", lambda b: b.product_line in knowledge.load("sales_kits"), _sales_kit),
        Source(
            "review_notes",
            lambda b: any(m in knowledge.load("review_notes") for m in b.markets),
            _review_notes,
        ),
    ]
}
