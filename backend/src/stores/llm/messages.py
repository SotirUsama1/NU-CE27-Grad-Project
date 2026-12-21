"""LangChain-style messages -> the Messages API's system text and user / assistant turns (used by bedrock.py).

A message's content is text, as everywhere in the workflow, or a list of parts: text, and pictures for Claude to look
at (the supervisor's camera picture of an obstacle). A picture part is the API's own image block, or LangChain's
``image_url`` with a ``data:`` URL. Text-only messages give exactly the request they gave before pictures existed."""

from __future__ import annotations

ROLES = {
    "system": "system",
    "human": "user",
    "user": "user",
    "ai": "assistant",
    "assistant": "assistant",
}
MEDIA_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}


def split_messages(messages) -> tuple[str, list[dict]]:
    """``(role, content)`` pairs, message objects or ``{role, content}`` dicts -> the system text and the
    alternating turns (same-role neighbours merged). A picture in a system message is refused."""
    system: list[str] = []
    turns: list[dict] = []
    for message in messages:
        if isinstance(message, (tuple, list)):
            role, content = message
        elif isinstance(message, dict):
            role, content = message["role"], message["content"]
        else:
            role, content = message.type, message.content
        role = ROLES[role]
        if role == "system":
            system.append(_text_only(content))
        elif turns and turns[-1]["role"] == role:
            turns[-1]["content"] = _merge(turns[-1]["content"], content)
        else:
            turns.append(
                {"role": role, "content": content if isinstance(content, str) else blocks(content)}
            )
    return "\n\n".join(system), turns


def blocks(content) -> list[dict]:
    """Text or a list of parts -> the API's content blocks."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [_block(part) for part in content]


def _block(part) -> dict:
    if isinstance(part, str):
        return {"type": "text", "text": part}
    kind = part.get("type")
    if kind == "text":
        return {"type": "text", "text": part["text"]}
    if kind == "image" and part.get("source", {}).get("type") == "base64":
        return _image(part["source"]["media_type"], part["source"]["data"])
    if kind == "image_url":
        url = part["image_url"]["url"] if isinstance(part["image_url"], dict) else part["image_url"]
        head, _, data = url.partition(",")
        if head.startswith("data:") and head.endswith(";base64"):
            return _image(head[5:-7], data)
    raise ValueError(f"unsupported message part {kind!r}: only text and base64 pictures")


def _image(media_type: str, data: str) -> dict:
    if media_type not in MEDIA_TYPES or not data:
        raise ValueError(f"unsupported picture {media_type!r}")
    return {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}}


def _merge(before, content):
    if isinstance(before, str) and isinstance(content, str):
        return before + "\n\n" + content
    return blocks(before) + blocks(content)


def _text_only(content) -> str:
    parts = blocks(content)
    if any(part["type"] != "text" for part in parts):
        raise ValueError("a system message can hold text only")
    return "\n\n".join(part["text"] for part in parts)
