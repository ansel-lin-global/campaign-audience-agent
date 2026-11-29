"""The planning graph: five hypothesis sources in parallel, then a deterministic join."""

import operator
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from audience.brief import Brief
from audience.hypothesis import Hypothesis, join, missing_required
from audience.llm import ChatModel
from audience.sources import SOURCES, Source


class PlanState(TypedDict, total=False):
    brief: Brief
    hypotheses: Annotated[list[Hypothesis], operator.add]
    source_runs: Annotated[list[dict], operator.add]
    ideas: list[Hypothesis]
    missing_required: list[str]


def _source_node(source: Source, llm: ChatModel):
    def run(state: PlanState) -> dict:
        brief = state["brief"]
        if not source.applies(brief):
            return {"source_runs": [{"source": source.name, "status": "skipped", "ideas": 0}]}
        ideas = source.generate(brief, llm)
        return {
            "hypotheses": ideas,
            "source_runs": [{"source": source.name, "status": "ran", "ideas": len(ideas)}],
        }

    return run


def _join_node(state: PlanState) -> dict:
    # Parallel branches finish in any order; sort by source order so the join is stable.
    order = list(SOURCES)
    ideas = sorted(state.get("hypotheses", []), key=lambda h: order.index(h.sources[0]))
    pooled = join(ideas)
    return {"ideas": pooled, "missing_required": missing_required(pooled, state["brief"])}


def build_hypothesis_graph(llm: ChatModel):
    g = StateGraph(PlanState)
    for source in SOURCES.values():
        g.add_node(source.name, _source_node(source, llm))
        g.add_edge(START, source.name)
        g.add_edge(source.name, "hypothesis_join")
    g.add_node("hypothesis_join", _join_node)
    g.add_edge("hypothesis_join", END)
    return g.compile()
