"""Quality checks for plan cards, with human labels as ground truth.

Marketer thumbs up/down is the label, as given; rules only filter out noise. Each
LLM judge runs in shadow mode next to the human labels and graduates on its own once
its agreement (Cohen's kappa, on enough labels) is high enough. A judge only sees what
the person labelling saw.
"""

import json
import re
from typing import Literal

from pydantic import BaseModel

from audience.evidence import Evidence
from audience.llm import ChatModel
from audience.refine import Card

Check = Literal["structural", "rubric", "instruction_fidelity", "faithfulness"]

MIN_LABELS = 30
GRADUATE_KAPPA = 0.6

_NOISE = re.compile(r"^\s*(test|testing|asdf|x+|\.+)\s*$", re.IGNORECASE)


# --- what the marketer saw ----------------------------------------------------------------


class ShownCondition(BaseModel):
    id: str
    value: str
    basis: str


class MarketerView(BaseModel):
    """Exactly what a card shows the marketer: no SQL, no targeting internals."""

    label: str
    sources: list[str]
    adjusted_by_marketer: list[str]
    status: str
    reachable: int | None
    matched: int | None
    tiers: dict[str, str]
    conditions: list[ShownCondition]


def marketer_view(card: Card) -> MarketerView:
    sz = card.sizing
    return MarketerView(
        label=card.idea.label,
        sources=card.idea.sources,
        adjusted_by_marketer=[a.request for a in card.adjustments],
        status=card.evidence.status,
        reachable=sz.reachable if sz else None,
        matched=sz.matched if sz else None,
        tiers={m.market: m.tier for m in sz.markets} if sz else {},
        conditions=[
            ShownCondition(id=c.id, value=c.value, basis=c.basis) for c in card.evidence.conditions
        ],
    )


# --- feedback becomes the label ---------------------------------------------------------------


class Feedback(BaseModel):
    card: str  # fingerprint
    # Marketers can judge these two; faithfulness needs the evidence, so a curator labels it.
    check: Literal["rubric", "instruction_fidelity"]
    thumbs_up: bool
    notes: str = ""


def to_label(fb: Feedback) -> bool | None:
    """The marketer's thumbs is the label. Obvious test noise is dropped; nothing is
    re-scored."""
    if fb.notes and _NOISE.match(fb.notes):
        return None
    return fb.thumbs_up


# --- checks ------------------------------------------------------------------------------------


def structural_check(card: Card) -> bool:
    """Code, not a judge: the card is internally consistent."""
    ev, sz = card.evidence, card.sizing
    if (ev.status == "retrieved") != (sz is not None):
        return False
    if ev.status != "retrieved" and not ev.reason:
        return False
    if any(not c.basis for c in ev.conditions):
        return False
    if sz:
        if sz.reachable > sz.matched:
            return False
        if any(m.reachable > m.matched or m.reachable > m.reachable_base for m in sz.markets):
            return False
    return True


class JudgeVerdict(BaseModel):
    passed: bool
    reason: str


JUDGE_PROMPT = """You are checking one audience card. Answer passed or not, with a reason.
rubric: is this a sensible audience for the campaign brief?
instruction_fidelity: did the adjustment do what the marketer asked?
faithfulness: do the card's numbers and conditions match the evidence?
Check: {check}
Input JSON: {payload}"""


def rubric_input(brief_text: str, view: MarketerView) -> dict:
    return {"brief": brief_text, "card": view.model_dump()}


def fidelity_input(request: str, before: MarketerView, after: MarketerView) -> dict:
    return {"request": request, "before": before.model_dump(), "after": after.model_dump()}


def faithfulness_input(view: MarketerView, evidence: Evidence) -> dict:
    # The curator labelling faithfulness reads the evidence, so the judge may too.
    return {"card": view.model_dump(), "evidence": evidence.model_dump(exclude={"fingerprint"})}


def judge(check: Check, payload: dict, llm: ChatModel) -> JudgeVerdict:
    prompt = JUDGE_PROMPT.format(check=check, payload=json.dumps(payload))
    return llm.structured(prompt, JudgeVerdict)


# --- agreement and graduation ----------------------------------------------------------------


def cohen_kappa(human: list[bool], judge_: list[bool]) -> float | None:
    """None when undefined: if human and judge are both constant and agree, chance
    agreement is 1 and the labels say nothing about the judge."""
    n = len(human)
    po = sum(h == j for h, j in zip(human, judge_, strict=True)) / n
    ph, pj = sum(human) / n, sum(judge_) / n
    pe = ph * pj + (1 - ph) * (1 - pj)
    if pe == 1:
        return None
    return (po - pe) / (1 - pe)


class CheckReport(BaseModel):
    check: str
    n: int
    raw_agreement: float
    kappa: float | None
    status: Literal["shadow", "graduated"]


def check_report(check: str, human: list[bool], judge_: list[bool]) -> CheckReport:
    n = len(human)
    raw = sum(h == j for h, j in zip(human, judge_, strict=True)) / n if n else 0.0
    kappa = cohen_kappa(human, judge_) if n else None
    graduated = n >= MIN_LABELS and kappa is not None and kappa >= GRADUATE_KAPPA
    return CheckReport(
        check=check,
        n=n,
        raw_agreement=raw,
        kappa=kappa,
        status="graduated" if graduated else "shadow",
    )
