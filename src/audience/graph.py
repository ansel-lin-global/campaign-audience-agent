"""The planning graph.

Five hypothesis sources run in parallel, a deterministic join pools them, then one
evidence branch per idea sizes it through the text-to-SQL agent (`Send` map-reduce).
The plan then pauses for the marketer (`interrupt()`) and loops on their replies until
they accept or the revision cap is reached.
"""

import itertools
import operator
from typing import Annotated, Any, TypedDict

import duckdb
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt

from audience.brief import Brief
from audience.evidence import Condition, Evidence, fetch_evidence
from audience.hypothesis import Hypothesis, Targeting, fingerprint, join, missing_required
from audience.llm import ChatModel
from audience.refine import Adjustment, Card, Reply, build_cards, revise
from audience.sizing import MarketSize, Sizing, size
from audience.sources import SOURCES, Source
from audience.text_to_sql import TextToSqlProvider

EVIDENCE_MAX_CONCURRENCY = 5

# Types the checkpointer may read back; anything else is refused by LangGraph.
_CHECKPOINT_TYPES = [
    Brief,
    Hypothesis,
    Targeting,
    Evidence,
    Condition,
    Sizing,
    MarketSize,
    Card,
    Adjustment,
]


class PlanState(TypedDict, total=False):
    brief: Brief
    hypotheses: Annotated[list[Hypothesis], operator.add]
    source_runs: Annotated[list[dict], operator.add]
    ideas: list[Hypothesis]
    missing_required: list[str]
    reply: dict
    evidence_raw: Annotated[list[Evidence], operator.add]  # branches append, in any order
    evidence: list[Evidence]  # one per idea, in idea order
    sizing: list[Sizing | None]  # one per idea; None when there is no evidence to size
    cards: list[Card]  # what the marketer sees
    reserve: list[Card]  # sized ideas not shown yet, used for "want other"
    excluded: list[str]  # fingerprints swapped out in this plan; never shown again
    revisions: int
    status: str  # awaiting_feedback | accepted | capped
    message: str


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
        sizing = [size(warehouse, e, markets) for e in state["evidence"]]
        cards, reserve = build_cards(state["ideas"], state["evidence"], sizing)
        return {
            "sizing": sizing,
            "cards": cards,
            "reserve": reserve,
            "excluded": [],
            "revisions": 0,
            "status": "awaiting_feedback",
            "message": "",
        }

    return run


def _present_node(state: PlanState) -> dict:
    # Runs again from the top when resumed, so nothing before interrupt() has side effects.
    reply = interrupt({"cards": state["cards"], "message": state["message"]})
    return {"reply": reply}


def _revise_node(llm: ChatModel, provider: TextToSqlProvider, warehouse):
    def run(state: PlanState) -> dict:
        return revise(state, Reply.model_validate(state["reply"]), llm, provider, warehouse)

    return run


def _after_revise(state: PlanState) -> str:
    return "present" if state["status"] == "awaiting_feedback" else END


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
    g.add_node("present", _present_node)
    g.add_node("revise", _revise_node(llm, provider, warehouse))
    g.add_edge("sizing", "present")
    g.add_edge("present", "revise")
    g.add_conditional_edges("revise", _after_revise, ["present", END])
    serde = JsonPlusSerializer(
        allowed_msgpack_modules=[(t.__module__, t.__name__) for t in _CHECKPOINT_TYPES]
    )
    return g.compile(checkpointer=InMemorySaver(serde=serde))


def run_plan(
    brief: Brief,
    llm: ChatModel,
    provider: TextToSqlProvider,
    warehouse: duckdb.DuckDBPyConnection,
    max_concurrency: int = EVIDENCE_MAX_CONCURRENCY,
) -> PlanState:
    """Run to the first pause and return the state the marketer would see."""
    return PlanSession(llm, provider, warehouse, max_concurrency).start(brief)


_threads = itertools.count(1)


class PlanSession:
    """One marketer's plan: `start` with a brief, then `send` replies until it ends."""

    def __init__(
        self,
        llm: ChatModel,
        provider: TextToSqlProvider,
        warehouse: duckdb.DuckDBPyConnection,
        max_concurrency: int = EVIDENCE_MAX_CONCURRENCY,
    ):
        self.graph = build_plan_graph(llm, provider, warehouse)
        self.config: dict[str, Any] = {
            "configurable": {"thread_id": f"plan-{next(_threads)}"},
            "max_concurrency": max_concurrency,
        }
        self.history: list[PlanState] = []

    @property
    def waiting(self) -> bool:
        return bool(self.graph.get_state(self.config).next)

    def _run(self, payload) -> PlanState:
        self.graph.invoke(payload, config=self.config)
        state: PlanState = self.graph.get_state(self.config).values
        self.history.append(state)
        return state

    def start(self, brief: Brief) -> PlanState:
        return self._run({"brief": brief})

    def send(self, reply: dict) -> PlanState:
        return self._run(Command(resume=reply))
