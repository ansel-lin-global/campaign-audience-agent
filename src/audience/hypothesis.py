"""Audience ideas ("hypotheses"), their fingerprint, and the deterministic join."""

import hashlib
from typing import Literal

from pydantic import BaseModel

from audience.brief import Brief

Action = Literal["bought", "viewed", "added to cart", "registered"]

# Which source must produce at least one idea, by campaign type.
REQUIRED_SOURCES: dict[str, list[str]] = {
    "launch": ["sales_kit"],
    "winback": ["history"],
}


class Targeting(BaseModel):
    action: Action
    product_lines: list[str]
    window_days: int | None = None  # None: left for the text-to-SQL agent to ask about
    qualifier: str | None = None  # e.g. "high-value"; the text-to-SQL agent may ask what it means


class Hypothesis(BaseModel):
    label: str
    targeting: Targeting
    sources: list[str]


def _window_bucket(days: int | None) -> str:
    if days is None:
        return "any"
    if days <= 30:
        return "recent"
    if days <= 180:
        return "mid"
    return "long"


def fingerprint(h: Hypothesis) -> str:
    """Same audience, different wording, same fingerprint.

    Windows are bucketed: 90 and 120 days are treated as the same idea, 30 and 365
    are not. Labels are ignored on purpose.
    """
    t = h.targeting
    parts = [t.action, ",".join(sorted(t.product_lines)), _window_bucket(t.window_days)]
    key = "|".join(parts + [t.qualifier or ""])
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def join(ideas: list[Hypothesis]) -> list[Hypothesis]:
    """Pool ideas in input order; the first idea with a fingerprint keeps its wording,
    later duplicates only add their sources."""
    pooled: dict[str, Hypothesis] = {}
    for h in ideas:
        fp = fingerprint(h)
        if fp not in pooled:
            pooled[fp] = h.model_copy(deep=True)
            continue
        kept = pooled[fp]
        kept.sources += [s for s in h.sources if s not in kept.sources]
    return list(pooled.values())


def missing_required(ideas: list[Hypothesis], brief: Brief) -> list[str]:
    produced = {s for h in ideas for s in h.sources}
    return [s for s in REQUIRED_SOURCES.get(brief.campaign_type, []) if s not in produced]
