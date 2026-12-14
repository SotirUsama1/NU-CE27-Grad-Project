#!/usr/bin/env bash
# One tiny call to Claude on Amazon Bedrock through the backend's own LLM client (stores/llm/bedrock.py), in the
# backend test image, with the AWS keys and region from backend/.env. Prints the answer and the tokens it used.
#
#   bash tests/check_bedrock.sh                                   Claude Sonnet 4.6
#   BEDROCK_MODEL=global.anthropic.claude-opus-4-6-v1 bash tests/check_bedrock.sh
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DATABASE_URL=${DATABASE_URL:-} REDIS_URL=${REDIS_URL:-}  # no database needed for this call
. "$ROOT/tests/lib/services.sh"
in_backend env LLM_PROVIDER=bedrock BEDROCK_MODEL="${BEDROCK_MODEL:-global.anthropic.claude-sonnet-4-6}" python3 -c '
import asyncio
from helpers.config import get_settings
from stores.llm import build_llm, model_name

async def main():
    settings = get_settings()
    print("model :", model_name(settings), "| region:", settings.AWS_REGION,
          "| keys from backend/.env:", "yes" if settings.AWS_ACCESS_KEY_ID else "no (AWS default chain)")
    answer = await build_llm().ainvoke([("system", "Answer with one word."), ("human", "Say OK")])
    print("answer:", answer.content)
    print("tokens:", answer.usage_metadata)

asyncio.run(main())
'
