"""The text-to-SQL seam and a local mock agent behind it.

In production, evidence for each audience idea comes from a separate text-to-SQL
service. A request is a task: the service may answer with a number, ask a clarifying
question (the caller replies on the same task), or answer with a per-segment
breakdown instead of one total. `MockTextToSql` plays that service over the synthetic
DuckDB tables. It understands a small, fixed phrasing on purpose: it is a test
double, not an NL parser.
"""

import itertools
import re
from typing import Literal, Protocol

import duckdb
from pydantic import BaseModel

from audience import synthetic

_ACTIONS = {
    "bought": ("orders", None),
    "purchased": ("orders", None),
    "viewed": ("events", "view"),
    "added to cart": ("events", "add_to_cart"),
    "registered": ("events", "register_product"),
}
# Terms the mock does not define on its own; it asks what they mean.
_UNDEFINED_TERMS = {
    "high-value": "What counts as high-value? Answer with a minimum order amount.",
}


class ClarifyingQuestion(BaseModel):
    id: str
    text: str


class Reply(BaseModel):
    task_id: str
    kind: Literal["count", "clarification", "breakdown"]
    count: int | None = None
    sql: str | None = None
    questions: list[ClarifyingQuestion] = []
    rows: dict[str, int] = {}


class TextToSqlProvider(Protocol):
    def ask(self, question: str) -> Reply: ...
    def reply(self, task_id: str, answers: dict[str, str]) -> Reply: ...
    def cancel(self, task_id: str) -> None: ...


class MockTextToSql:
    def __init__(
        self,
        con: duckdb.DuckDBPyConnection,
        always_breakdown: bool = False,
        fail_on: str | None = None,
    ):
        self.con = con
        self.always_breakdown = always_breakdown
        self.fail_on = fail_on
        self.tasks: dict[str, dict] = {}
        self.cancelled: list[str] = []
        self._ids = itertools.count(1)

    def ask(self, question: str) -> Reply:
        task_id = f"task-{next(self._ids)}"
        self.tasks[task_id] = {"question": question, "answers": {}}
        return self._step(task_id)

    def reply(self, task_id: str, answers: dict[str, str]) -> Reply:
        self.tasks[task_id]["answers"].update(answers)
        return self._step(task_id)

    def cancel(self, task_id: str) -> None:
        self.cancelled.append(task_id)

    def _clarify(self, task_id: str, qid: str, text: str) -> Reply:
        return Reply(
            task_id=task_id, kind="clarification", questions=[ClarifyingQuestion(id=qid, text=text)]
        )

    def _step(self, task_id: str) -> Reply:
        question, answers = self.tasks[task_id]["question"], self.tasks[task_id]["answers"]
        q = question.lower()

        action = next(a for a in _ACTIONS if a in q)
        products = [p for p in synthetic.PRODUCT_LINES if p in q]
        if self.fail_on and self.fail_on == _ACTIONS[action][1]:
            raise RuntimeError("upstream timeout")

        found = re.search(r"last (\d+) days", q)
        if not found and "window" not in answers:
            return self._clarify(
                task_id, "window", "Which date range? Answer with a number of days."
            )
        days = int(found.group(1)) if found else int(answers["window"])

        min_amounts = []
        for term, text in _UNDEFINED_TERMS.items():
            if term in q:
                if f"term:{term}" not in answers:
                    return self._clarify(task_id, f"term:{term}", text)
                min_amounts.append(float(answers[f"term:{term}"]))

        markets = [m for m in synthetic.MARKETS if re.search(rf"\b{m}\b", question)]
        if not markets:
            if "markets" not in answers:
                return self._clarify(task_id, "markets", "Which markets? Comma-separated codes.")
            markets = [m.strip() for m in answers["markets"].split(",")]

        def sql_for(lines: list[str]) -> str:
            table, event = _ACTIONS[action]
            date_col = "order_date" if table == "orders" else "event_date"
            where = [
                f"t.{date_col} > date '{synthetic.TODAY}' - interval {days} day",
                "t.product_line in (" + ", ".join(f"'{p}'" for p in lines) + ")",
                "m.market in (" + ", ".join(f"'{m}'" for m in markets) + ")",
            ]
            if event:
                where.append(f"t.event = '{event}'")
            for amount in min_amounts:
                where.append(
                    f"m.member_id in (select member_id from orders where amount >= {amount})"
                )
            return (
                f"select distinct m.member_id from members m "
                f"join {table} t using (member_id) where " + " and ".join(where)
            )

        def count(sql: str) -> int:
            return cur.execute(f"select count(*) from ({sql})").fetchone()[0]

        # Evidence branches run in parallel threads; a DuckDB connection serves one call
        # at a time, so every request gets its own cursor.
        cur = self.con.cursor()
        wants_total = "distinct total" in q and not self.always_breakdown
        if len(products) > 1 and not wants_total:
            rows = {p: count(sql_for([p])) for p in products}
            return Reply(task_id=task_id, kind="breakdown", rows=rows)

        sql = sql_for(products)
        return Reply(task_id=task_id, kind="count", count=count(sql), sql=sql)
