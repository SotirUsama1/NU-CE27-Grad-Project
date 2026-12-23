"""A question to a person about a failed drive (Part E, stores/agents/ask_person.py), kept in the failed task's
``params.question``: {id, robot, box, place, places, why, until, turns: [{who: "llm" | "person", text}]}.

While it waits for an answer (``until``, epoch seconds) the worker's sweep leaves the failure alone; an answer, or the
time running out, sets the failure free and the supervisory node reads the question (person_answer.py)."""

from __future__ import annotations

from typing import Any

from models.BaseDataModel import BaseDataModel

OPEN = "status = 'FAILED' AND params ? 'navigation_failure' AND params ? 'question'"
WAITING = "COALESCE((params->'question'->>'until')::float, 0) > EXTRACT(EPOCH FROM NOW())"


class PersonQuestionModel(BaseDataModel):
    async def save_question(self, failure: dict[str, Any], question: dict, turns: int) -> bool:
        """Ask it, only while the failure is open and the talk still has ``turns`` turns (the same event can be read
        twice, from Pub/Sub and by the sweep)."""
        return bool(
            await self._require_pool().fetchval(
                """
                UPDATE tasks SET params = params || jsonb_build_object('question', $3::jsonb), updated_at = NOW()
                WHERE id = $1 AND status = 'FAILED' AND params->'navigation_failure'->>'event_id' = $2
                  AND COALESCE(jsonb_array_length(params->'question'->'turns'), 0) = $4
                RETURNING TRUE
                """,
                failure["task_id"],
                failure["event_id"],
                question,
                turns,
            )
        )

    async def list_questions(self) -> list[dict[str, Any]]:
        """The questions that wait for a person now, oldest first."""
        rows = await self._require_pool().fetch(
            f"SELECT mission_id, params->'question' AS question FROM tasks WHERE {OPEN} AND {WAITING} "
            "ORDER BY updated_at, id"
        )
        return [{**row["question"], "mission_id": row["mission_id"]} for row in rows]

    async def answer_question(self, question_id: str, text: str) -> dict[str, Any] | None:
        """Add a person's answer; the failure it belongs to, or None when no such question waits."""
        return await self._require_pool().fetchval(
            f"""
            UPDATE tasks SET updated_at = NOW(), params = jsonb_set(
                jsonb_set(params, '{{question,turns}}', (params->'question'->'turns') || $2::jsonb),
                '{{question,until}}', '0'::jsonb)
            WHERE params->'question'->>'id' = $1 AND {OPEN} AND {WAITING}
            RETURNING params->'navigation_failure'
            """,
            question_id,
            [{"who": "person", "text": text}],
        )

    async def use_new_place(
        self, failure: dict[str, Any], unload_id: str, place: str, levels: list[int]
    ) -> bool:
        """The failed drive and its unload go to ``place`` (approved); the drive is then set free by a RETRY."""
        async with self._require_pool().acquire() as conn, conn.transaction():
            moved = await conn.fetchval(
                """UPDATE tasks SET target_node = $3, updated_at = NOW(),
                       params = (params - 'question') || jsonb_build_object('asked_for', target_node)
                   WHERE id = $1 AND status = 'FAILED' AND params->'navigation_failure'->>'event_id' = $2
                   RETURNING TRUE""",
                failure["task_id"],
                failure["event_id"],
                place,
            )
            if moved:
                await conn.execute(
                    """UPDATE tasks SET target_node = $2, updated_at = NOW(),
                           params = COALESCE(params, '{}'::jsonb) || $3::jsonb
                       WHERE id = $1 AND status = 'PENDING'""",
                    unload_id,
                    place,
                    {"required_shelf_levels": levels} if levels else {},
                )
            return bool(moved)
