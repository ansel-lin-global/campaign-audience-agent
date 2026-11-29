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
                "label": f"{p.capitalize()} owners ready to upgrade",
                "targeting": {"action": "bought", "product_lines": [p], "window_days": 730},
            },
        ]
    }


def fake_responder(prompt: str, schema: type) -> dict:
    if schema.__name__ == "Brief":
        return _brief(prompt.split("Brief:", 1)[1])
    if schema.__name__ == "SourceIdeas":
        return _source_ideas(json.loads(prompt.split("Brief JSON:", 1)[1]))
    raise ValueError(f"fake LLM has no answer for {schema.__name__}")
