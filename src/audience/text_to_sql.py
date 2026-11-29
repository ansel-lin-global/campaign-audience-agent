"""The text-to-SQL seam and a local mock agent behind it.

In production, evidence for each audience idea comes from a separate text-to-SQL
service: the agent sends a natural-language question and gets back a number (or,
later, a clarifying question). `MockTextToSql` plays that service over the
synthetic DuckDB tables. It understands a small, fixed phrasing on purpose: it is
a test double, not an NL parser.
"""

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


class Answer(BaseModel):
    kind: Literal["count"]
    count: int
    sql: str


class TextToSqlProvider(Protocol):
    def ask(self, question: str) -> Answer: ...


class MockTextToSql:
    def __init__(self, con: duckdb.DuckDBPyConnection):
        self.con = con

    def ask(self, question: str) -> Answer:
        q = question.lower()
        markets = [m for m in synthetic.MARKETS if re.search(rf"\b{m}\b", question)]
        products = [p for p in synthetic.PRODUCT_LINES if p in q]
        action = next(a for a in _ACTIONS if a in q)
        days = int(re.search(r"last (\d+) days", q).group(1))

        table, event = _ACTIONS[action]
        date_col = "order_date" if table == "orders" else "event_date"
        where = [
            f"t.{date_col} > date '{synthetic.TODAY}' - interval {days} day",
            "t.product_line in (" + ", ".join(f"'{p}'" for p in products) + ")",
        ]
        if event:
            where.append(f"t.event = '{event}'")
        if markets:
            where.append("m.market in (" + ", ".join(f"'{m}'" for m in markets) + ")")

        sql = (
            f"select count(distinct m.member_id) from members m "
            f"join {table} t using (member_id) where " + " and ".join(where)
        )
        count = self.con.execute(sql).fetchone()[0]
        return Answer(kind="count", count=count, sql=sql)
