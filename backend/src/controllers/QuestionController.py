from __future__ import annotations

import logging
from typing import Any

from helpers.config import Settings
from models import Database
from models.enums import ResponseSignal
from stores.redis import RedisStore

from .BaseController import BaseController

logger = logging.getLogger(__name__)
MAX_ANSWER = 1000  # characters
SHOWN = ("id", "mission_id", "mission", "robot", "box", "goal", "place", "places", "turns", "until")


class QuestionController(BaseController):
    def __init__(self, app_settings: Settings) -> None:
        self.app_settings = app_settings

    async def list_questions(self, db: Database) -> list[dict[str, Any]]:
        rows = await db.list_questions()
        return [
            {"question": row["turns"][-1]["text"], **{key: row.get(key) for key in SHOWN}}
            for row in rows
        ]

    async def answer(
        self, question_id: str, text: str, admin_token: str, db: Database, redis: RedisStore
    ) -> dict[str, str]:
        if admin_token != self.app_settings.AUTH_API_KEY:
            raise self.error(ResponseSignal.FORBIDDEN, detail="Invalid admin token.")
        text = text.strip()
        if not text or len(text) > MAX_ANSWER:
            raise self.error(
                ResponseSignal.UNPROCESSABLE, detail=f"Answer with 1 to {MAX_ANSWER} characters."
            )
        failure = await db.answer_question(question_id, text)
        if failure is None:
            raise self.error(
                ResponseSignal.NOT_FOUND, detail=f"No question '{question_id}' waits for an answer."
            )
        try:  # wake the agent worker; its sweep reads the answer anyway
            await redis.publish_nav2_failure(failure)
        except Exception:  # noqa: BLE001
            logger.warning("Redis publish failed; the worker reads the answer on its next sweep.")
        return {"id": question_id, "status": "ANSWERED"}
