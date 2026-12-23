"""values.front of a failed drive: front_m, the nearest thing the robot's lidar sees straight ahead
(stores/ros/scan_store.py). With no progress and front_m over 1 m, what blocks the robot is under or over the lidar;
the supervisor's rule for that is in stores/agents/prompts/drive_rules.py."""

from __future__ import annotations

from helpers.config import get_settings
from stores.ros.scan_store import AHEAD_DEG, front_distance


async def add_front(dispatcher, robot: str, task: dict, failure: dict) -> None:
    if task.get("primitive_type") != "NAVIGATE_TO" or failure.get("timed_out"):
        return
    url = getattr(dispatcher.rosbridge_client, "url", None) or get_settings().ROSBRIDGE_WS_URL
    front = await front_distance(url, robot)
    if front is not None:
        values = failure.get("values") or {}
        failure["values"] = {**values, "front": {"front_m": front, "within_deg": AHEAD_DEG}}
