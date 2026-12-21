"""Pictures in the messages sent to Claude on Bedrock (stores/llm/messages.py); text-only requests are unchanged."""

import asyncio
from types import SimpleNamespace

import pytest

from stores.llm.bedrock import BedrockClaude
from stores.llm.messages import split_messages

IMAGE = {
    "type": "image",
    "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw0K"},
}


def test_text_only_turns_stay_plain_strings():
    assert split_messages([("system", "s"), ("human", "a"), ("human", "b"), ("ai", "c")]) == (
        "s",
        [{"role": "user", "content": "a\n\nb"}, {"role": "assistant", "content": "c"}],
    )


def test_a_picture_goes_with_its_text():
    turns = split_messages([("human", ["what blocks husky1?", IMAGE])])[1]
    assert turns == [
        {"role": "user", "content": [{"type": "text", "text": "what blocks husky1?"}, IMAGE]}
    ]


def test_langchain_data_urls_become_image_blocks():
    part = {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0K"}}
    assert split_messages([("human", [part])])[1][0]["content"] == [IMAGE]


def test_text_merged_onto_a_turn_with_a_picture_keeps_both():
    turns = split_messages([("human", "failure"), ("human", [IMAGE]), ("human", "decide")])[1]
    assert turns[0]["content"] == [
        {"type": "text", "text": "failure"},
        IMAGE,
        {"type": "text", "text": "decide"},
    ]


@pytest.mark.parametrize(
    "part",
    [
        {"type": "image_url", "image_url": {"url": "https://example.com/a.png"}},
        {"type": "image", "source": {"type": "base64", "media_type": "image/tiff", "data": "x"}},
        {"type": "image", "source": {"type": "url", "url": "https://example.com/a.png"}},
        {"type": "audio"},
    ],
)
def test_other_parts_are_refused(part):
    with pytest.raises(ValueError):
        split_messages([("human", [part])])


def test_no_picture_in_the_system_text():
    assert split_messages([("system", [{"type": "text", "text": "rules"}])])[0] == "rules"
    with pytest.raises(ValueError):
        split_messages([("system", [IMAGE])])


def test_bedrock_sends_the_picture_block():
    sent = {}

    async def create(**request):
        sent.update(request)
        text = SimpleNamespace(type="text", text='{"action": "WAIT"}')
        usage = SimpleNamespace(input_tokens=900, output_tokens=20)
        return SimpleNamespace(content=[text], usage=usage, stop_reason="end_turn")

    settings = SimpleNamespace(BEDROCK_MODEL="m", BEDROCK_MAX_TOKENS=100)
    llm = BedrockClaude(settings, SimpleNamespace(messages=SimpleNamespace(create=create)))
    answer = asyncio.run(llm.ainvoke([("system", "s"), ("human", ["look", IMAGE])]))
    assert sent["messages"][0]["content"][1] == IMAGE and sent["system"] == "s"
    assert answer.content == '{"action": "WAIT"}' and answer.usage_metadata["input_tokens"] == 900
