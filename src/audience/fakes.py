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


_ACTIONS = ("bought", "viewed", "added to cart", "registered")


def _adjust(context: dict) -> dict:
    """Change only what the request names: action, product lines, window."""
    idea, request = context["idea"], context["request"].lower()
    t = dict(idea["targeting"])
    if found := re.search(r"last (\d+) days", request):
        t["window_days"] = int(found.group(1))
    if action := next((a for a in _ACTIONS if a in request), None):
        t["action"] = action
    if products := [p for p in synthetic.PRODUCT_LINES if p in request]:
        t["product_lines"] = products
    return {"label": f"{idea['label']} ({context['request']})", "targeting": t}


def _judge(check: str, payload: dict) -> dict:
    """Simple, imperfect judges, on purpose: the eval has to tell good from bad."""
    if check == "rubric":
        card = payload["card"]
        ok = card["status"] == "retrieved" and any(t != "small" for t in card["tiers"].values())
        return {"passed": ok, "reason": "reachable in at least one market" if ok else "too small"}
    if check == "instruction_fidelity":
        # Lenient: any visible change counts as following the request.
        ok = payload["before"]["label"] != payload["after"]["label"]
        return {"passed": ok, "reason": "the card changed" if ok else "nothing changed"}
    if check == "faithfulness":
        card, ev = payload["card"], payload["evidence"]
        ok = card["matched"] is None or card["matched"] <= (ev["count"] or 0)
        return {
            "passed": ok,
            "reason": "numbers fit the evidence" if ok else "card exceeds evidence",
        }
    raise ValueError(f"unknown check {check}")


def fake_responder(prompt: str, schema: type) -> dict:
    if schema.__name__ == "Brief":
        return _brief(prompt.split("Brief:", 1)[1])
    if schema.__name__ == "SourceIdeas":
        return _source_ideas(json.loads(prompt.split("Brief JSON:", 1)[1]))
    if schema.__name__ == "NegotiationReply":
        return _negotiation(json.loads(prompt.split("Context JSON:", 1)[1]))
    if schema.__name__ == "JudgeVerdict":
        check = re.search(r"^Check: (\w+)$", prompt, re.MULTILINE).group(1)
        return _judge(check, json.loads(prompt.split("Input JSON:", 1)[1]))
    if schema.__name__ == "AdjustedIdea":
        return _adjust(json.loads(prompt.split("Context JSON:", 1)[1]))
    raise ValueError(f"fake LLM has no answer for {schema.__name__}")
