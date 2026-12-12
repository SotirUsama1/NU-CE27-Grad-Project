"""C6 F4: the chat model can be told to answer with valid JSON only (OPENAI_JSON_MODE)."""

import pytest

from helpers.config import get_settings
from stores.llm import build_llm


@pytest.fixture
def settings(monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:1/v1")
    yield
    get_settings.cache_clear()


def test_json_mode_asks_the_server_for_a_json_object(settings, monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_JSON_MODE", "1")
    get_settings.cache_clear()
    llm = build_llm()
    assert llm is not None and llm.model_kwargs == {"response_format": {"type": "json_object"}}


def test_without_json_mode_the_request_is_unchanged(settings) -> None:
    llm = build_llm()
    assert llm is not None and llm.model_kwargs == {}


def test_without_a_key_there_is_no_model(monkeypatch) -> None:
    get_settings.cache_clear()
    monkeypatch.setenv("OPENAI_API_KEY", "")
    assert build_llm() is None
    get_settings.cache_clear()
