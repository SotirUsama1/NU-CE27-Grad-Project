"""The claim query of TaskModel._claim_candidate, moved out of TaskModel (C7 T003); C7 T004 adds
CARGO_BUSY_SQL (one box per robot) to the DAG branch.

$1 robot id, $2 excluded task ids. LOCK_SQL and CONFLICT_SQL: $1 mission, $2 affinity group (CONFLICT_SQL:
$3 robot). CLAIM_UPDATE_SQL: $1 robot, $2 task.
"""

from .cargo_busy_sql import CARGO_BUSY_SQL
from .eligible_sql import ROBOT_ELIGIBLE_SQL

CLAIM_SQL = (
    """
                SELECT t.id, t.mission_id, t.sequence_order, t.step_key, t.depends_on,
                       t.required_capability, t.affinity_group,
                       t.primitive_type, t.target_node, t.params
                FROM tasks t JOIN missions m ON m.id = t.mission_id
                WHERE t.status = 'PENDING'
                  AND t.assigned_robot_id IS NULL
                  AND NOT (t.id = ANY($2::text[]))
                  AND COALESCE((t.params->>'wait_until')::float8, 0) <= EXTRACT(EPOCH FROM clock_timestamp())
                  AND m.status NOT IN ('COMPLETED', 'REJECTED', 'CANCELING', 'CANCELED', 'ESCALATED')
                  AND EXISTS (
                      SELECT 1 FROM robots r WHERE r.id = $1 AND """
    + ROBOT_ELIGIBLE_SQL
    + """
                  )
                  AND (
                      (t.step_key IS NULL AND (
                          t.sequence_order = 1
                          OR EXISTS (
                              SELECT 1 FROM tasks t2
                              WHERE t2.mission_id = t.mission_id
                                AND t2.sequence_order = t.sequence_order - 1
                                AND t2.status = 'COMPLETED'
                                AND t2.assigned_robot_id = $1
                          )
                      ))
                      OR (t.step_key IS NOT NULL
                          AND NOT EXISTS (
                              SELECT 1 FROM jsonb_array_elements_text(t.depends_on) AS dep(key)
                              WHERE NOT EXISTS (
                                  SELECT 1 FROM tasks td
                                  WHERE td.mission_id = t.mission_id AND td.step_key = dep.key
                                    AND td.status = 'COMPLETED'
                              )
                          )
                          AND (t.affinity_group IS NULL OR NOT EXISTS (
                              SELECT 1 FROM tasks ta
                              WHERE ta.mission_id = t.mission_id AND ta.affinity_group = t.affinity_group
                                AND ta.status IN ('CLAIMED', 'COMPLETED')
                                AND ta.assigned_robot_id IS DISTINCT FROM $1
                          ))
                          AND """
    + CARGO_BUSY_SQL
    + """
                      )
                  )
                ORDER BY t.created_at ASC, t.sequence_order ASC
                FOR UPDATE OF t SKIP LOCKED
                FOR SHARE OF m SKIP LOCKED
                LIMIT 1
                """
)

LOCK_SQL = """
                SELECT pg_try_advisory_xact_lock(
                    hashtextextended(jsonb_build_array($1::text, $2::text)::text, 0)
                )
                """

CONFLICT_SQL = """
                SELECT EXISTS (
                    SELECT 1 FROM tasks
                    WHERE mission_id = $1 AND affinity_group = $2
                      AND status IN ('CLAIMED', 'COMPLETED')
                      AND assigned_robot_id IS DISTINCT FROM $3
                )
                """

CLAIM_UPDATE_SQL = """
                UPDATE tasks
                SET status = 'CLAIMED',
                    assigned_robot_id = $1,
                    claimed_at = NOW(),
                    updated_at = NOW()
                WHERE id = $2
                """
