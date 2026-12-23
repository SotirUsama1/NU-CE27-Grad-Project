"""Part B: the planner and the supervisor get where a robot is now (x, y, nearest place), not only current_node."""

from helpers.nearest_place import live_position, nearest_place


def test_the_nearest_place_and_how_far_from_it():
    place = nearest_place(0.6, 26.4)
    assert (place["near"], place["off_m"]) == ("staging", 0.4)


def test_a_robot_on_its_way_is_named_by_where_it_is_not_where_it_last_arrived():
    robot = {"id": "husky1", "current_node": "home", "x": -0.83, "y": 4.3}
    assert live_position(robot) == {"x": -0.8, "y": 4.3, "near": "wait_mir1", "near_off_m": 0.3}


def test_no_position_yet_gives_none_not_a_made_up_place():
    assert nearest_place(None, 2.0) is None
    assert live_position({"id": "mir1", "current_node": "dock"}) == {}


def test_the_planner_line_says_where_the_robot_is_and_where_it_last_arrived():
    from helpers.live_state import replay
    from stores.agents.prompts.live import render_live

    driving = {
        "id": "husky1",
        "status": "BUSY",
        "current_node": "home",
        **live_position({"x": 0.6, "y": 26.4}),
    }
    there = {
        "id": "mir1",
        "status": "IDLE",
        "current_node": "wait_mir1",
        "x": -0.8,
        "y": 4.0,
        "near": "wait_mir1",
    }
    now = render_live(
        "Move A-037", [driving, there, {"id": "jackal1", "status": "IDLE"}], replay([]), [], [], []
    )
    assert "- husky1: BUSY near staging (0.6, 26.4), last arrived at home, holds nothing" in now
    assert "- mir1: IDLE at wait_mir1 (-0.8, 4.0), holds nothing" in now
    assert "- jackal1: IDLE at unknown, holds nothing" in now  # no position yet: as before


def test_benchmark_runs_write_the_robots_positions_as_the_backend_does():
    import asyncio

    from benchmarks.pose_bridge import pose_bridge

    class Db:
        def __init__(self):
            self.rows = []

        async def update_robot_telemetry(self, robot_id, **pose):
            self.rows.append((robot_id, pose))

    db = Db()
    asyncio.run(pose_bridge("ws://unused:9090", None, None, db).on_pose("husky1", 0.6, 26.4, 1.5))
    assert db.rows == [("husky1", {"x": 0.6, "y": 26.4, "yaw": 1.5})]


def test_a_benchmark_run_waits_for_each_robots_first_position_before_the_mission():
    import asyncio
    import time

    from benchmarks import pose_bridge as module

    async def run():
        bridge = module.pose_bridge(
            "ws://unused:9090", None, None, None
        )  # not connected: subscriptions wait
        asyncio.get_running_loop().call_later(
            0.3, bridge.poses.__setitem__, "husky1", (0.6, 26.4, 0.0)
        )
        start = time.monotonic()
        await bridge.subscribe_robot("husky1")
        return time.monotonic() - start

    took = asyncio.run(run())
    assert 0.25 < took < 1.0, (
        took
    )  # returns as soon as the position is there, not after FIRST_POSE_S
