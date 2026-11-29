from pydantic import BaseModel

from audience.llm import FakeChatModel


class Out(BaseModel):
    word: str


def test_fake_returns_validated_schema_and_records_calls():
    llm = FakeChatModel(lambda prompt, schema: {"word": prompt.split()[0]})
    out = llm.structured("hello world", Out)
    assert out == Out(word="hello")
    assert llm.calls == [("hello world", "Out")]


def test_fake_is_deterministic():
    llm = FakeChatModel(lambda prompt, schema: {"word": str(len(prompt))})
    assert llm.structured("abc", Out) == llm.structured("abc", Out)
