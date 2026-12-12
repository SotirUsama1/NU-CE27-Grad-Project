"""Shared by the C7 US1 claim tests: a box trip (go, load, go, unload) as DAG task rows, and claim-and-complete."""

NAV, LOAD, UNLOAD = "NAVIGATE_TO", "WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD"


def step(order, key, kind, node, group, after=(), capability: str | None = "CARRY"):
    return {
        "sequence_order": order,
        "primitive_type": kind,
        "target_node": node,
        "params": {"item": node} if kind in (LOAD, UNLOAD) else {},
        "step_key": key,
        "depends_on": list(after),
        "required_capability": capability,
        "affinity_group": group,
    }


def trip(box, orders, start=(), spot=None):
    """go, load, go, unload of one box; orders: four sequence numbers."""
    g = f"cargo_{box}"
    return [
        step(orders[0], f"{box}_go", NAV, box, g, start),
        step(orders[1], f"{box}_load", LOAD, box, g, [f"{box}_go"]),
        step(orders[2], f"{box}_go2", NAV, spot or "dock", g, [f"{box}_load"]),
        step(orders[3], f"{box}_unload", UNLOAD, spot or "dock", g, [f"{box}_go2"]),
    ]


async def mission(db, steps):
    mission_id = (await db.create_mission("C7 US1", status="PLANNED"))["id"]
    rows = await db.create_tasks_batch(mission_id, steps)
    return mission_id, {row["step_key"]: row for row in rows}


async def run(db, robot):
    """Claim the next task for ``robot`` and complete it; return its step_key (None: nothing to claim)."""
    task = await db.claim_next_task(robot)
    if task is None:
        return None
    await db.complete_task_with_params(task["id"], robot, {})
    return task["step_key"]


def interleaved(a, b):
    """Two trips numbered as the validator's sort numbers two independent groups: a go, b go, a load, ..."""
    return trip(a, (1, 3, 5, 7)) + trip(b, (2, 4, 6, 8))
