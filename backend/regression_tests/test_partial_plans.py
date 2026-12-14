"""C6 US6 (T018): a plan may leave out boxes no robot can carry, naming them; the mission ends COMPLETED_PARTIAL."""

import pytest
from test_stress_failures import services as postgres_redis_services

from stores.agents.compact import CompactPlan, compact_errors, expand_plan

services = postgres_redis_services
PICK_A = [
    {"id": "a", "do": "PICK", "box": "box_a_037"},
    {"id": "ap", "do": "PLACE", "box": "box_a_037", "at": "dock"},
]


def plan(*rejected: str) -> CompactPlan:
    items = [{"item": box, "reason": "on level 1, out of every arm's reach for its 8 kg"} for box in rejected]
    return CompactPlan.model_validate({"summary": "s", "rejected": items, "steps": PICK_A})


def test_a_box_no_robot_can_carry_may_be_rejected_and_stays_in_the_plan() -> None:
    assert compact_errors(plan("box_c_004")) == []
    assert expand_plan(plan("box_c_004"))["rejected"] == [
        {"item": "box_c_004", "reason": "on level 1, out of every arm's reach for its 8 kg"}
    ]


def test_a_rejection_the_fleet_does_not_support_is_itself_rejected() -> None:
    assert compact_errors(plan("box_d_006")) == [
        "box_d_006 is rejected, but husky1, mir1 can carry it; plan it instead."
    ]
    assert "not a box id" in compact_errors(plan("box_z_999"))[0]
    assert "both rejected and planned" in compact_errors(plan("box_a_037"))[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rejected", "status"), [([], "COMPLETED"), ([{"item": "x"}], "COMPLETED_PARTIAL")]
)
async def test_a_mission_with_rejected_boxes_ends_partial(services, rejected, status) -> None:
    db, _ = services
    await db.register_robot("husky1")
    mission = await db.create_mission("Send A-037 and C-004 to the truck.")
    await db.set_mission_plan(
        mission["id"], {"mission_summary": "s", "rejected": rejected, "steps": []}
    )
    await db.pool.execute(
        """INSERT INTO tasks (id, mission_id, sequence_order, status, primitive_type, target_node, params)
           VALUES ('t1', $1, 1, 'COMPLETED', 'WAIT_FOR_UNLOAD', 'dock', '{}')""",
        mission["id"],
    )
    await db.update_mission_status(mission["id"], "PLANNED")
    await db.complete_mission_if_finished(mission["id"])
    assert (await db.get_mission(mission["id"]))["status"] == status
