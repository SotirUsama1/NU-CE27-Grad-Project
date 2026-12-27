from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from helpers.asked import first_text
from models import Database
from models.enums import ResponseSignal
from stores.redis import RedisStore

from .BaseController import BaseController

if TYPE_CHECKING:  # only the type: controllers do not import tasks/ (C6 constitution §1)
    from tasks.dispatcher import Dispatcher

logger = logging.getLogger(__name__)
TASK_FIELDS = ("id", "sequence_order", "primitive_type", "target_node", "params", "status")


def _mission_summary(mission: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": mission["id"],
        "text": mission["text"],
        "status": mission["status"],
        "created_at": mission["created_at"],
    }


class MissionController(BaseController):
    async def submit_mission(
        self, text: str, db: Database, redis: RedisStore, idempotency_key: str | None = None
    ) -> dict[str, Any]:
        text = text.strip()
        if not text:
            raise self.error(ResponseSignal.UNPROCESSABLE, detail="Mission text must not be empty.")

        if idempotency_key is None:
            mission = await db.create_mission(text=text, status="SUBMITTED")
            created = True
        else:
            key = idempotency_key.strip()
            if not key:
                raise self.error(ResponseSignal.UNPROCESSABLE, detail="Idempotency-Key is empty.")
            mission, created = await db.create_mission_once(text, key)
            if first_text(mission["text"]) != text:
                raise self.error(
                    ResponseSignal.CONFLICT,
                    detail="Idempotency-Key is bound to different mission text.",
                )
        if created:
            await self._announce_mission(mission, redis)

        return _mission_summary(mission)

    @staticmethod
    async def _announce_mission(mission: dict, redis: RedisStore) -> None:
        text = mission["text"]
        logger.info("Mission %s SUBMITTED: %r", mission["id"], text[:80])

        # Notify the LangGraph agent worker; best-effort (worker has its own retry).
        try:
            await redis.publish_mission_new(mission["id"])
        except Exception:  # noqa: BLE001
            logger.warning(
                "Redis publish failed for mission %s; worker will pick it up on next sweep.",
                mission["id"],
            )

    async def cancel_mission(self, mission_id: str, dispatcher: Dispatcher) -> dict[str, str]:
        result = await dispatcher.cancel_mission(mission_id)
        if result is None:
            raise self.error(ResponseSignal.NOT_FOUND, detail=f"Mission '{mission_id}' not found.")
        if result not in ("CANCELED", "CANCELING"):
            raise self.error(
                ResponseSignal.CONFLICT, detail=f"Mission '{mission_id}' is already {result}."
            )
        return {"id": mission_id, "status": result}

    async def get_mission(self, mission_id: str, db: Database) -> dict[str, Any]:
        mission = await db.get_mission(mission_id)
        if mission is None:
            raise self.error(ResponseSignal.NOT_FOUND, detail=f"Mission '{mission_id}' not found.")
        tasks = await db.list_mission_tasks(mission_id)
        return {
            **_mission_summary(mission),
            "updated_at": mission["updated_at"],
            "tasks": [{key: t[key] for key in TASK_FIELDS} for t in tasks],
        }
