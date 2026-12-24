"""One box per robot (C7 US1, plan D1 and D2): the claim refuses a task of a cargo group while the robot is busy
with another cargo group's trip.

A cargo group is an affinity group with a WAIT_FOR_LOAD or WAIT_FOR_UNLOAD. Robot $1 is busy with group G (of
an open mission) when the latest task of G it has CLAIMED or COMPLETED, by sequence_order, is not a completed
WAIT_FOR_UNLOAD and G still has a WAIT_FOR_UNLOAD from that task on that is not COMPLETED or CANCELED: the trip
it started (go, load, go, unload) is open. It is also busy when that unload was CANCELED but the box is loaded and not
put down yet: the box is still in the gripper (H01, 2026-12-16: husky1 was sent to pick a second one). A box parked on a free spot ends the trip, so the robot is free until
it takes the group's next task (D1). Tasks of the same group, inspection groups and legacy tasks pass.

Fragments of CLAIM_SQL: ``t`` is the candidate task, ``$1`` the robot.
"""

CARGO = "('WAIT_FOR_LOAD', 'WAIT_FOR_UNLOAD')"
CLOSED_MISSION = "('COMPLETED', 'REJECTED', 'CANCELING', 'CANCELED', 'ESCALATED')"

# The candidate belongs to a cargo group (or is a load or unload with no group).
CANDIDATE_IS_CARGO = f"""
    (t.primitive_type IN {CARGO}
     OR (t.affinity_group IS NOT NULL AND EXISTS (
         SELECT 1 FROM tasks tc
         WHERE tc.mission_id = t.mission_id AND tc.affinity_group = t.affinity_group
           AND tc.primitive_type IN {CARGO})))
"""

# Robot $1 has an open trip in a cargo group other than the candidate's.
ROBOT_BUSY_ELSEWHERE = f"""
    EXISTS (
        SELECT 1 FROM tasks bl JOIN missions bm ON bm.id = bl.mission_id
        WHERE bl.assigned_robot_id = $1
          AND bl.status IN ('CLAIMED', 'COMPLETED')
          AND bl.affinity_group IS NOT NULL
          AND bm.status NOT IN {CLOSED_MISSION}
          AND (bl.mission_id, bl.affinity_group) IS DISTINCT FROM (t.mission_id, t.affinity_group)
          AND NOT (bl.primitive_type = 'WAIT_FOR_UNLOAD' AND bl.status = 'COMPLETED')
          AND NOT EXISTS (
              SELECT 1 FROM tasks bn
              WHERE bn.mission_id = bl.mission_id AND bn.affinity_group = bl.affinity_group
                AND bn.assigned_robot_id = $1 AND bn.status IN ('CLAIMED', 'COMPLETED')
                AND bn.sequence_order > bl.sequence_order)
          AND (EXISTS (
              SELECT 1 FROM tasks bu
              WHERE bu.mission_id = bl.mission_id AND bu.affinity_group = bl.affinity_group
                AND bu.primitive_type = 'WAIT_FOR_UNLOAD'
                AND bu.sequence_order >= bl.sequence_order
                AND bu.status NOT IN ('COMPLETED', 'CANCELED'))
            OR EXISTS (
              SELECT 1 FROM tasks bh
              WHERE bh.mission_id = bl.mission_id AND bh.affinity_group = bl.affinity_group
                AND bh.primitive_type = 'WAIT_FOR_LOAD' AND bh.status = 'COMPLETED'
                AND bh.assigned_robot_id = $1 AND bh.sequence_order <= bl.sequence_order
                AND NOT EXISTS (
                    SELECT 1 FROM tasks bd
                    WHERE bd.mission_id = bh.mission_id AND bd.affinity_group = bh.affinity_group
                      AND bd.primitive_type = 'WAIT_FOR_UNLOAD' AND bd.status = 'COMPLETED'
                      AND bd.sequence_order BETWEEN bh.sequence_order AND bl.sequence_order)))
    )
"""

CARGO_BUSY_SQL = f"NOT ({CANDIDATE_IS_CARGO} AND {ROBOT_BUSY_ELSEWHERE})"
