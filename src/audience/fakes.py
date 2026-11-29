"""A deterministic stand-in for the LLM, used by the demo and the tests.

It reads only the part of the prompt a real model would act on and answers by
keyword, so runs are reproducible and need no credentials.
"""

import json
import re

from audience import synthetic

_CAMPAIGN_KEYWORDS = {"launch": "launch", "win back": "winback", "winback": "winback"}


def _brief(text: str) -> dict:
    lower = text.lower()
    return {
        "markets": [m for m in synthetic.MARKETS if re.search(rf"\b{m}\b", text)],
        "product_line": next(p for p in synthetic.PRODUCT_LINES if p in lower),
        "campaign_type": next(
            (v for k, v in _CAMPAIGN_KEYWORDS.items() if k in lower), "promotion"
        ),
    }


def _source_ideas(brief: dict) -> dict:
    p = brief["product_line"]
    return {
        "ideas": [
            {
                "label": f"Recent {p} browsers",
                "targeting": {"action": "viewed", "product_lines": [p], "window_days": 120},
            },
            {
                "label": f"High-value {p} owners ready to upgrade",
                "targeting": {"action": "bought", "product_lines": [p], "qualifier": "high-value"},
            },
        ]
    }


def _negotiation(context: dict) -> dict:
    brief = context["brief"]
    known = {
        "window": (
            "730" if brief["campaign_type"] == "winback" else "365",
            f"default look-back for a {brief['campaign_type']} campaign",
        ),
        "term:high-value": ("300", "store definition: an order of 300 or more"),
        "markets": (",".join(brief["markets"]), "markets named in the brief"),
    }
    questions = [q["id"] for q in context["questions"]]
    if any(q not in known for q in questions):
        return {"answers": [], "give_up": True, "reason": "the brief does not say"}
    return {"answers": [{"id": q, "value": known[q][0], "basis": known[q][1]} for q in questions]}


def fake_responder(prompt: str, schema: type) -> dict:
    if schema.__name__ == "Brief":
        return _brief(prompt.split("Brief:", 1)[1])
    if schema.__name__ == "SourceIdeas":
        return _source_ideas(json.loads(prompt.split("Brief JSON:", 1)[1]))
    if schema.__name__ == "NegotiationReply":
        return _negotiation(json.loads(prompt.split("Context JSON:", 1)[1]))
    raise ValueError(f"fake LLM has no answer for {schema.__name__}")
