"""A robot a CLEAR_WAY names leaves for the nearest wait spot off the stuck robot's way, and a step's first
CLEAR_WAY is no retry (H13 with two robots, 2026-12-23: mir1's nearest spot lay down husky1's lane)."""

from types import SimpleNamespace

import pytest
from test_clear_way import FAILURE, answer

from stores.agents.clear_way import move_outcome
from stores.ros.RosBridgeStore import NavigationResult
from tasks import detour_registry
from tasks.parking.clear_spot import pick_spot

SPOTS = {
    "wait_on_lane": (-0.8, -1.0),
    "wait_south_west": (-3.0, -3.0),
    "wait_middle": (5.0, 4.0),
    "wait_round": (-3.5, 6.5),  # nearer in a line than wait_middle, a long way round the racks
}
LANE = [(-0.8, 4.2 - y) for y in range(13)]  # husky1's path: south down x -0.8
WAYS = {  # Nav2's path from mir1 at (-0.5, 4.0) to each spot
    "wait_south_west": [(-0.6, 4.0 - y) for y in range(7)] + [(-3.0, -3.0)],  # down husky1's lane
    "wait_middle": [(-0.5 + x, 4.0) for x in range(6)],
    "wait_round": [(-0.5 + x, 4.0) for x in range(4)] + [(3.0, 9.0), (-3.5, 9.0), (-3.5, 6.5)],
}


def parker(asked=None):
    detour_registry._paths["husky1"] = list(LANE)

    async def path_action(robot, name, kind, args, timeout, cancel):
        at = args["goal"]["pose"]["position"]
        spot = next(n for n, xy in SPOTS.items() if xy == (at["x"], at["y"]))
        poses = [{"pose": {"position": {"x": x, "y": y}}} for x, y in WAYS.get(spot, [])]
        return NavigationResult("g", name, 4, True, {"path": {"poses": poses}})

    async def clear_way_for():
        return {"mir1": "husky1"} if asked is None else asked

    bridge = SimpleNamespace(
        poses={"mir1": (-0.5, 4.0, 0.0), "husky1": (-1.9, 4.3, 0.0)},
        node_xy=SPOTS.get,
        path_action=path_action,
    )
    nodes = {n: {"type": "wait", "x": x, "y": y} for n, (x, y) in SPOTS.items()}
    graph = SimpleNamespace(nodes=nodes)
    d = SimpleNamespace(rosbridge_client=bridge, db=SimpleNamespace(clear_way_for=clear_way_for))
    return SimpleNamespace(d=d, poses=lambda: bridge.poses, taken=lambda robot: set()), graph


@pytest.mark.asyncio
async def test_the_shortest_drive_off_the_stuck_robots_way_is_chosen():
    p, graph = parker()
    assert await pick_spot(p, graph, "mir1", [], near=True) == "wait_middle"
    p, graph = parker(asked={})  # no stuck robot known: the nearest, as before
    assert await pick_spot(p, graph, "mir1", [], near=True) == "wait_round"  # nearest in a line
    detour_registry._paths.pop("husky1", None)


def test_a_steps_first_clear_way_is_no_retry():
    failure = {**FAILURE, "robot_id": "husky1", "attempts": 1}
    params = move_outcome(answer(decision="CLEAR_WAY", robot="jackal1"), failure, [])[0][
        "retry_params"
    ]
    assert params["attempts"] == 1 and params["clear_for"] == "husky1" and params["clear_ways"] == 1
    again = {**failure, "values": {**FAILURE["values"], "clear_ways": 1}}
    params = move_outcome(answer(decision="CLEAR_WAY", robot="jackal1"), again, [])[0][
        "retry_params"
    ]
    assert "attempts" not in params and params["clear_ways"] == 2  # counted from the second on
