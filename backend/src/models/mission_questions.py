"""The planner's question about a mission whose text is not clear (stores/agents/ask_unclear.py), kept in the mission's
``plan.question`` while its status is WAITING_FOR_ANSWER. The answer joins the text (helpers/asked.py) and the mission
is SUBMITTED again, so it is planned like a new one. No robot works on it yet, so it may wait for any time."""

from __future__ import annotations

from typing import Any

from helpers.asked import ANSWERED, ASKED, as_said, one_line, turns
from models.BaseDataModel import BaseDataModel

WAITING = "status = 'WAITING_FOR_ANSWER'"


class MissionQuestionModel(BaseDataModel):
    async def ask_about_mission(self, mission_id: str, text: str, question: str) -> bool:
        """Ask it, only while the mission still waits for a plan and has the ``text`` the question is about (one
        submission can be read twice, from Pub/Sub and by the sweep)."""
        return bool(
            await self._require_pool().fetchval(
                """
                UPDATE missions SET status = 'WAITING_FOR_ANSWER', plan = $3, updated_at = NOW()
                WHERE id = $1 AND status = 'SUBMITTED' AND text = $2 RETURNING TRUE
                """,
                mission_id,
                text,
                {"question": as_said(question)},
            )
        )

    async def list_mission_questions(self) -> list[dict[str, Any]]:
        """The questions that wait for an answer, oldest first. A question's id is its mission's."""
        rows = await self._require_pool().fetch(
            "SELECT id, text AS mission, plan->>'question' AS question FROM missions "
            f"WHERE {WAITING} ORDER BY updated_at, id"
        )
        return [
            {
                "id": row["id"],
                "mission_id": row["id"],
                "mission": row["mission"],
                "turns": [*turns(row["mission"]), {"who": "llm", "text": row["question"]}],
            }
            for row in rows
        ]

    async def answer_about_mission(self, question_id: str, answer: str) -> str | None:
        """Add the answer to the mission's text and plan it again; its id, or None when no such question waits."""
        return await self._require_pool().fetchval(
            f"""
            UPDATE missions SET status = 'SUBMITTED', plan = NULL, updated_at = NOW(),
                text = text || $2::text || (plan->>'question') || $3::text || $4::text
            WHERE id = $1 AND {WAITING} RETURNING id
            """,
            question_id,
            ASKED,
            ANSWERED,
            one_line(answer),
        )
