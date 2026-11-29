"""The planning graph.

Five hypothesis sources run in parallel, a deterministic join pools them, then one
evidence branch per idea sizes it through the text-to-SQL agent (`Send` map-reduce).
"""

import operator
from typing import Annotated, TypedDict

import duckdb
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from audience.brief import Brief
from audience.evidence import Evidence, fetch_evidence
from audience.hypothesis import Hypothesis, fingerprint, join, missing_required
from audience.llm import ChatModel
from audience.sizing import Sizing, size
from audience.sources import SOURCES, Source
from audience.text_to_sql import TextToSqlProvider

EVIDENCE_MAX_CONCURRENCY = 5


class PlanState(TypedDict, total=False):
    brief: Brief
    hypotheses: Annotated[list[Hypothesis], operator.add]
    source_runs: Annotated[list[dict], operator.add]
    ideas: list[Hypothesis]
    missing_required: list[str]
    evidence_raw: Annotated[list[Evidence], operator.add]  # branches append, in any order
    evidence: list[Evidence]  # one per idea, in idea order
    sizing: list[Sizing | None]  # one per idea; None when there is no evidence to size


class EvidenceTask(TypedDict):
    brief: Brief
    idea: Hypothesis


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


def _fan_out(state: PlanState) -> list[Send] | str:
    if not state["ideas"]:
        return "evidence_join"
    return [Send("evidence_branch", {"brief": state["brief"], "idea": h}) for h in state["ideas"]]


def _evidence_node(provider: TextToSqlProvider, llm: ChatModel):
    def run(task: EvidenceTask) -> dict:
        return {"evidence_raw": [fetch_evidence(task["brief"], task["idea"], provider, llm)]}

    return run


def _evidence_join(state: PlanState) -> dict:
    by_fp = {e.fingerprint: e for e in state.get("evidence_raw", [])}
    return {"evidence": [by_fp[fingerprint(h)] for h in state["ideas"]]}


def _sizing_node(warehouse: duckdb.DuckDBPyConnection):
    def run(state: PlanState) -> dict:
        markets = state["brief"].markets
        return {"sizing": [size(warehouse, e, markets) for e in state["evidence"]]}

    return run


def build_plan_graph(
    llm: ChatModel, provider: TextToSqlProvider, warehouse: duckdb.DuckDBPyConnection
):
    g = StateGraph(PlanState)
    for source in SOURCES.values():
        g.add_node(source.name, _source_node(source, llm))
        g.add_edge(START, source.name)
        g.add_edge(source.name, "hypothesis_join")
    g.add_node("hypothesis_join", _join_node)
    g.add_node("evidence_branch", _evidence_node(provider, llm))
    g.add_node("evidence_join", _evidence_join)
    g.add_conditional_edges("hypothesis_join", _fan_out, ["evidence_branch", "evidence_join"])
    g.add_edge("evidence_branch", "evidence_join")
    g.add_node("sizing", _sizing_node(warehouse))
    g.add_edge("evidence_join", "sizing")
    g.add_edge("sizing", END)
    return g.compile()


def run_plan(
    brief: Brief,
    llm: ChatModel,
    provider: TextToSqlProvider,
    warehouse: duckdb.DuckDBPyConnection,
    max_concurrency: int = EVIDENCE_MAX_CONCURRENCY,
) -> PlanState:
    graph = build_plan_graph(llm, provider, warehouse)
    return graph.invoke({"brief": brief}, config={"max_concurrency": max_concurrency})
