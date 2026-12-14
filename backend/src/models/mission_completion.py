"""Close a mission once its work is done (split out of MissionModel, C6)."""

from __future__ import annotations

from .BaseDataModel import BaseDataModel


class MissionCompletionModel(BaseDataModel):
    async def complete_mission_if_finished(self, mission_id: str) -> None:
        """Close an active mission once every task is complete or canceled: ESCALATED when a task of it was
        escalated while the rest went on (failure_scope.py), COMPLETED_PARTIAL when its plan left boxes out on
        purpose (plan.rejected, C6 US6), else COMPLETED."""
        async with self._require_pool().acquire() as conn:
            await conn.execute(
                """
                UPDATE missions m SET updated_at = NOW(), status = CASE
                    WHEN EXISTS (SELECT 1 FROM tasks t WHERE t.mission_id = m.id AND t.status = 'FAILED'
                                 AND COALESCE((t.params->>'escalated')::boolean, false)) THEN 'ESCALATED'
                    WHEN COALESCE(m.plan->'rejected', '[]'::jsonb) = '[]'::jsonb THEN 'COMPLETED'
                    ELSE 'COMPLETED_PARTIAL' END
                WHERE m.id = $1
                  AND m.status NOT IN
                    ('COMPLETED', 'COMPLETED_PARTIAL', 'REJECTED', 'CANCELING', 'CANCELED', 'ESCALATED')
                  AND EXISTS (
                      SELECT 1 FROM tasks t WHERE t.mission_id = m.id AND t.status = 'COMPLETED'
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM tasks t
                      WHERE t.mission_id = m.id AND t.status NOT IN ('COMPLETED', 'CANCELED')
                        AND NOT (t.status = 'FAILED' AND COALESCE((t.params->>'escalated')::boolean, false))
                        AND NOT (
                            t.status = 'FAILED'
                            AND NOT COALESCE(t.params ? 'navigation_failure', false)
                            AND EXISTS (
                                SELECT 1
                                FROM jsonb_array_elements(COALESCE(
                                    m.plan->'supervisory_history', '[]'::jsonb
                                )) AS recovery
                                WHERE recovery->>'task_id' = t.id
                                  AND recovery->>'decision' = 'PATCH_DAG'
                            )
                        )
                  )
                """,
                mission_id,
            )
