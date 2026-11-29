"""Turn a marketer's free-text campaign brief into structured fields."""

from typing import Literal

from pydantic import BaseModel

from audience.llm import ChatModel
from audience.synthetic import MARKETS, PRODUCT_LINES


class Brief(BaseModel):
    markets: list[str]
    product_line: str
    campaign_type: Literal["launch", "winback", "promotion"]


PROMPT = """Extract the campaign brief fields.
Markets must be a subset of: {markets}. Product line must be one of: {products}.
Campaign type is launch, winback or promotion.

Brief:
{text}"""


def extract_brief(text: str, llm: ChatModel) -> Brief:
    prompt = PROMPT.format(markets=", ".join(MARKETS), products=", ".join(PRODUCT_LINES), text=text)
    return llm.structured(prompt, Brief)
