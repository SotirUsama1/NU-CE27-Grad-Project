"""What the planner reads about the fleet, the blocked places and the boxes right now."""

from __future__ import annotations

from helpers.live_state import LiveState, replay
from helpers.nearest_place import live_position


async def get_planning_world_state(db, redis_client) -> tuple[list[dict], list[str]]:
    """Read planner-relevant fields from the fleet and active Redis markers."""
    fields = ("id", "robot_type", "status", "current_node", "capabilities", "specs")
    robots = await db.list_all_robots() if db is not None else []
    # current_node is where the robot last arrived; x, y and near say where it is now (Part B)
    fleet = [
        {**{field: robot.get(field) for field in fields}, **live_position(robot)}
        for robot in robots
    ]

    blocked_nodes: set[str] = set()
    if redis_client is not None:
        redis = redis_client.redis
        if redis is None:
            raise RuntimeError("Redis is not connected for mission planning")
        # blocked:spot: a thing in the way a robot found (stores/redis/blocked_spots.py, Part C)
        for prefix in ("quarantine:node:", "sim:zone_blocked:", "blocked:spot:"):
            async for key in redis.scan_iter(match=f"{prefix}*"):
                blocked_nodes.add(key.removeprefix(prefix))
    return fleet, sorted(blocked_nodes)


async def get_robot_work(db) -> list[dict]:
    """Claimed tasks with their missions (models.robot_work); none when there is no database."""
    return await db.list_robot_work() if hasattr(db, "list_robot_work") else []


async def get_live_state(db) -> LiveState:
    """Held boxes, moved boxes and free spots (C6 US9 AC3); the catalog as it is when there is no database."""
    return replay(await db.list_box_moves() if hasattr(db, "list_box_moves") else [])
