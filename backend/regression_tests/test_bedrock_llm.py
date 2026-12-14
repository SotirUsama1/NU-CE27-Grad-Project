"""Claude on Amazon Bedrock as the workflow's chat model (stores/llm/bedrock.py): the request it sends and the answer
it hands back, with a fake client (no network, no keys)."""

from types import SimpleNamespace

import pytest

from stores.llm import bedrock, client
from stores.llm.bedrock import BedrockClaude, split_messages

SETTINGS = SimpleNamespace(
    BEDROCK_MODEL="global.anthropic.claude-sonnet-4-6",
    BEDROCK_MAX_TOKENS=8192,
    LLM_PROVIDER="bedrock",
    OPENAI_MODEL="qwen2.5:7b-instruct",
)


def test_messages_become_a_system_text_and_alternating_turns():
    system, turns = split_messages(
        [
            ("system", "plan"),
            ("human", "move A-037"),
            ("ai", "{}"),
            ("human", "fix it"),
            ("human", "now"),
        ]
    )
    assert system == "plan"
    assert turns == [
        {"role": "user", "content": "move A-037"},
        {"role": "assistant", "content": "{}"},
        {"role": "user", "content": "fix it\n\nnow"},
    ]
    obj = SimpleNamespace(type="human", content="hi")
    assert split_messages([obj, {"role": "assistant", "content": "ok"}])[1][0] == {
        "role": "user",
        "content": "hi",
    }


class FakeMessages:
    def __init__(self):
        self.sent = None

    async def create(self, **request):
        self.sent = request
        blocks = [SimpleNamespace(type="text", text='{"steps": []}')]
        usage = SimpleNamespace(input_tokens=3000, output_tokens=150)
        return SimpleNamespace(content=blocks, usage=usage, stop_reason="end_turn")


@pytest.mark.asyncio
async def test_the_answer_carries_text_and_tokens_like_chat_openai():
    fake = SimpleNamespace(messages=FakeMessages())
    answer = await BedrockClaude(SETTINGS, client=fake).ainvoke(
        [("system", "plan"), ("human", "go")]
    )
    assert fake.messages.sent == {
        "model": "global.anthropic.claude-sonnet-4-6",
        "max_tokens": 8192,
        "messages": [{"role": "user", "content": "go"}],
        "extra_body": {"temperature": 0},
        "system": "plan",
    }
    assert answer.content == '{"steps": []}'
    assert answer.usage_metadata == {
        "input_tokens": 3000,
        "output_tokens": 150,
        "total_tokens": 3150,
    }


def test_the_provider_setting_picks_bedrock_and_names_its_model(monkeypatch):
    monkeypatch.setattr(client, "get_settings", lambda: SETTINGS)
    monkeypatch.setattr(bedrock.BedrockClaude, "__init__", lambda self, settings: None)
    assert isinstance(client.build_llm(), BedrockClaude)
    assert client.model_name(SETTINGS) == "global.anthropic.claude-sonnet-4-6"
    assert (
        client.model_name(SimpleNamespace(**{**vars(SETTINGS), "LLM_PROVIDER": ""}))
        == "qwen2.5:7b-instruct"
    )
