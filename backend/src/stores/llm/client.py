"""Build the chat model, or None when no key is set (the workflow then stays deterministic)."""

from __future__ import annotations

import logging
from typing import Any

from helpers.config import get_settings

logger = logging.getLogger(__name__)


def build_llm():
    """Build the chat model for interpretation/triage, or ``None``.

    Returns a ``langchain-openai`` ``ChatOpenAI`` only when an API key is
    configured; an empty key (CI default) or a missing langchain-openai
    install keeps the whole workflow deterministic (regex parsing +
    heuristic triage).
    """
    settings = get_settings()
    if settings.LLM_PROVIDER == "bedrock":  # Claude on Amazon Bedrock (stores/llm/bedrock.py)
        from stores.llm.bedrock import BedrockClaude

        return BedrockClaude(settings)
    if not settings.OPENAI_API_KEY:
        return None
    try:
        from langchain_openai import ChatOpenAI
    except ImportError:  # pragma: no cover - depends on the local install
        logger.warning("OPENAI_API_KEY set but langchain-openai is not installed")
        return None
    kwargs: dict[str, Any] = {
        "model": settings.OPENAI_MODEL,
        "temperature": 0,
        "api_key": settings.OPENAI_API_KEY,
    }
    if settings.OPENAI_BASE_URL:
        kwargs["base_url"] = settings.OPENAI_BASE_URL
    if settings.OPENAI_JSON_MODE:
        kwargs["model_kwargs"] = {"response_format": {"type": "json_object"}}
    return ChatOpenAI(**kwargs)


def model_name(settings) -> str:
    """The model the workflow calls, for reports."""
    return settings.BEDROCK_MODEL if settings.LLM_PROVIDER == "bedrock" else settings.OPENAI_MODEL
