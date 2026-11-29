import pytest

from audience.fakes import fake_responder
from audience.llm import FakeChatModel


@pytest.fixture
def fake_llm():
    return FakeChatModel(fake_responder)
