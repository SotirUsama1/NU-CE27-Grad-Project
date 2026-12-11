"""C6 US9 AC3 (T012b): the backend knows what each robot holds, where each box is and which spots are free."""

import pytest
from test_stress_failures import services as postgres_redis_services

from helpers.live_state import replay
from stores.agents.interpretation.world_state import get_live_state

services = postgres_redis_services
A, D = "box_a_037", "box_d_006"


def load(robot, box, item=None):
    return {
        "robot": robot,
        "primitive_type": "WAIT_FOR_LOAD",
        "target_node": box,
        "params": {"item": item or box},
    }


def unload(robot, node, item=None):
    return {
        "robot": robot,
        "primitive_type": "WAIT_FOR_UNLOAD",
        "target_node": node,
        "params": {"item": item},
    }


def test_untouched_catalog_has_no_held_or_moved_box_and_no_free_spot():
    state = replay([])
    assert (state.held, state.moved, state.free_spots) == ({}, {}, [])


def test_a_loaded_box_is_on_the_robot_and_its_spot_is_free_until_it_is_put_down():
    state = replay([load("husky1", A)])
    assert state.held == {"husky1": [A]} and state.holder(A) == "husky1"
    assert state.moved == {} and state.free_spots == [A]
    state = replay([load("husky1", A), unload("husky1", "dock", A)])
    assert state.held == {} and state.moved == {A: "dock"} and state.free_spots == [A]


def test_a_swap_fills_both_spots_again():
    moves = [load("husky1", A), load("husky2", D), unload("husky1", D, A), unload("husky2", A, D)]
    state = replay(moves)
    assert state.moved == {A: D, D: A} and state.free_spots == [] and state.held == {}


def test_an_unload_without_item_puts_down_the_last_box_loaded_and_one_with_nothing_held_is_ignored():
    state = replay(
        [unload("husky1", "dock"), load("husky1", A), load("husky1", D), unload("husky1", "dock")]
    )
    assert state.held == {"husky1": [A]} and state.moved == {D: "dock"}


def test_a_box_taken_over_by_another_robot_leaves_the_first():
    state = replay([load("husky1", A), load("husky2", A)])
    assert state.held == {"husky2": [A]}


@pytest.mark.asyncio
async def test_only_completed_moves_count_in_the_order_they_were_completed(services):
    db, _ = services
    await db.register_robot("husky1")
    mission = await db.create_mission("move A-037 and D-006")
    rows = [
        (1, "WAIT_FOR_LOAD", A, A, "COMPLETED", 1),
        (2, "WAIT_FOR_UNLOAD", "dock", A, "COMPLETED", 3),
        (3, "WAIT_FOR_LOAD", D, D, "COMPLETED", 2),
        (4, "WAIT_FOR_UNLOAD", "truck", D, "FAILED", None),
    ]
    for order, kind, node, item, status, minute in rows:
        await db.pool.execute(
            """INSERT INTO tasks (id, mission_id, sequence_order, status, primitive_type, target_node, params,
                   assigned_robot_id, completed_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, 'husky1',
                   CASE WHEN $8::int IS NULL THEN NULL ELSE NOW() + make_interval(mins => $8::int) END)""",
            f"t{order}",
            mission["id"],
            order,
            status,
            kind,
            node,
            {"item": item},
            minute,
        )
    state = await get_live_state(db)
    assert (
        state.held == {"husky1": [D]} and state.moved == {A: "dock"} and state.free_spots == [A, D]
    )
    assert (await get_live_state(None)).free_spots == []
