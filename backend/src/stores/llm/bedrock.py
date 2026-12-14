"""Claude on Amazon Bedrock (``bedrock-runtime``) behind the same ``ainvoke(messages)`` the workflow uses with
ChatOpenAI: the answer's ``.content`` is its text, ``.usage_metadata`` its tokens (benchmarks/runtime.py reads them).

Claude Sonnet 4.6 and the other 4.6-and-older models are served on ``bedrock-runtime`` only, called through a
cross-Region inference profile (``global.`` / ``us.`` prefix). The ``anthropic`` SDK stays below 2.0.0
(pyproject.toml): 2.0.0 sends API version 2026-10-21, which Bedrock accepts only for Claude 4.7 and later."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

ROLES = {
    "system": "system",
    "human": "user",
    "user": "user",
    "ai": "assistant",
    "assistant": "assistant",
}


def split_messages(messages) -> tuple[str, list[dict]]:
    """LangChain-style messages (``(role, text)`` pairs, message objects or ``{role, content}`` dicts) -> the
    system text and the alternating user / assistant turns of the Messages API (same-role neighbours merged)."""
    system: list[str] = []
    turns: list[dict] = []
    for message in messages:
        if isinstance(message, (tuple, list)):
            role, text = message
        elif isinstance(message, dict):
            role, text = message["role"], message["content"]
        else:
            role, text = message.type, message.content
        role = ROLES[role]
        if role == "system":
            system.append(text)
        elif turns and turns[-1]["role"] == role:
            turns[-1]["content"] += "\n\n" + text
        else:
            turns.append({"role": role, "content": text})
    return "\n\n".join(system), turns


class BedrockClaude:
    """The workflow's chat model on Bedrock: temperature 0, no thinking, text answers (the prompts ask for JSON)."""

    def __init__(self, settings, client: Any = None):
        if client is None:
            from anthropic import AsyncAnthropicBedrock

            keys = {}
            if settings.AWS_ACCESS_KEY_ID:  # else the AWS SDK's own credential chain
                keys = {
                    "aws_access_key": settings.AWS_ACCESS_KEY_ID,
                    "aws_secret_key": settings.AWS_SECRET_ACCESS_KEY,
                    "aws_session_token": settings.AWS_SESSION_TOKEN or None,
                }
            client = AsyncAnthropicBedrock(aws_region=settings.AWS_REGION, **keys)
        self.client = client
        self.model = settings.BEDROCK_MODEL
        self.max_tokens = settings.BEDROCK_MAX_TOKENS

    async def ainvoke(self, messages):
        system, turns = split_messages(messages)
        request: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": turns,
            # temperature 0 like the OpenAI path, for repeatable plans: the 1.x SDK takes sampling parameters only
            # through extra_body; Claude 4.6 and older accept it, Opus 4.7 and later reject it (pick none of those)
            "extra_body": {"temperature": 0},
        }
        if system:
            request["system"] = system
        answer = await self.client.messages.create(**request)
        text = "".join(block.text for block in answer.content if block.type == "text")
        used = answer.usage
        return SimpleNamespace(
            content=text,
            usage_metadata={
                "input_tokens": used.input_tokens,
                "output_tokens": used.output_tokens,
                "total_tokens": used.input_tokens + used.output_tokens,
            },
            response_metadata={"model": self.model, "stop_reason": answer.stop_reason},
        )
