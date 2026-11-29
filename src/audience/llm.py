"""The chat-model seam: a deterministic fake (default) and an optional Gemini adapter.

Every LLM call in the agent asks for structured output validated by a pydantic
schema, so the fake only has to return a dict that fits the schema.
"""

import os
from collections.abc import Callable
from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class ChatModel(Protocol):
    def structured(self, prompt: str, schema: type[T]) -> T: ...


class FakeChatModel:
    """Answers with `responder(prompt, schema)`; records every call for assertions."""

    def __init__(self, responder: Callable[[str, type[BaseModel]], dict]):
        self.responder = responder
        self.calls: list[tuple[str, str]] = []

    def structured(self, prompt: str, schema: type[T]) -> T:
        self.calls.append((prompt, schema.__name__))
        return schema.model_validate(self.responder(prompt, schema))


class GeminiChatModel:
    """Gemini via the `google-genai` SDK (`uv sync --extra gemini`).

    Credentials come from the SDK's own environment variables (an API key, or
    Vertex AI with `GOOGLE_GENAI_USE_VERTEXAI=true`).
    """

    def __init__(self, model: str | None = None):
        from google import genai

        self.client = genai.Client()
        self.model = model or os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

    def structured(self, prompt: str, schema: type[T]) -> T:
        response = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config={"response_mime_type": "application/json", "response_schema": schema},
        )
        return schema.model_validate_json(response.text)
