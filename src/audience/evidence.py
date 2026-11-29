"""Size one audience idea through the text-to-SQL agent."""

from typing import Literal

from pydantic import BaseModel

from audience.brief import Brief
from audience.hypothesis import Hypothesis, fingerprint
from audience.llm import ChatModel
from audience.negotiator import negotiate
from audience.text_to_sql import TextToSqlProvider

MAX_ROUNDS = 3
DISTINCT_TOTAL = " Give one distinct total."


class Condition(BaseModel):
    """A value the agent settled with the text-to-SQL agent; read the number with it."""

    id: str
    value: str
    basis: str


class Evidence(BaseModel):
    fingerprint: str
    status: Literal["retrieved", "unretrieved", "error"]
    count: int | None = None
    sql: str | None = None
    conditions: list[Condition] = []
    reason: str = ""


def question(idea: Hypothesis, markets: list[str]) -> str:
    t = idea.targeting
    who = f"{t.qualifier} members" if t.qualifier else "members"
    where = f" in {' and '.join(markets)}" if markets else ""
    window = f" in the last {t.window_days} days" if t.window_days else ""
    return f"How many {who}{where} {t.action} a {' or '.join(t.product_lines)}{window}?"


def settle(settled: dict[str, str], new_answers: dict[str, str]) -> dict[str, str]:
    """Add newly negotiated values; a value settled in an earlier round never changes."""
    return settled | {k: v for k, v in new_answers.items() if k not in settled}


def fetch_evidence(
    brief: Brief, idea: Hypothesis, provider: TextToSqlProvider, llm: ChatModel
) -> Evidence:
    fp = fingerprint(idea)
    q = question(idea, brief.markets)
    values: dict[str, str] = {}
    bases: dict[str, str] = {}

    def done(status, **kw) -> Evidence:
        conditions = [Condition(id=k, value=v, basis=bases[k]) for k, v in values.items()]
        return Evidence(fingerprint=fp, status=status, conditions=conditions, **kw)

    try:
        reply = provider.ask(q)
        reasked = False
        rounds = 0
        while True:
            if reply.kind == "count":
                return done("retrieved", count=reply.count, sql=reply.sql)

            if reply.kind == "breakdown":
                # A breakdown is not the audience: segments overlap, so never sum it.
                if reasked:
                    return done("unretrieved", reason="breakdown_answer")
                reasked = True
                reply = provider.ask(q + DISTINCT_TOTAL)
                continue

            rounds += 1
            if rounds > MAX_ROUNDS:
                provider.cancel(reply.task_id)
                return done("unretrieved", reason="too_many_rounds")
            pending = [c for c in reply.questions if c.id not in values]
            if pending:
                out = negotiate(brief, idea, pending, llm)
                if out.give_up:
                    provider.cancel(reply.task_id)
                    return done("unretrieved", reason=f"negotiator_gave_up: {out.reason}")
                values = settle(values, {a.id: a.value for a in out.answers})
                bases.update({a.id: a.basis for a in out.answers if a.id not in bases})
            reply = provider.reply(reply.task_id, {c.id: values[c.id] for c in reply.questions})
    except Exception as e:  # one failing branch must not fail the run
        return done("error", reason=f"{type(e).__name__}: {e}")
