"""The robot that handed a box over (HANDOVER, ``params.handed_from``) does not take it back while another carrier
can. H12 handover run (2026-12-23): mir1 claimed the pick-up, but husky1's route out held mir1's route for 16 s;
mir1 unclaimed each time, and after PASS_OVER_S husky1, the robot that could not get the box to the dock, took the
task itself. So for that robot the pass-over has no time limit, and another carrier counts even when busy."""

from __future__ import annotations

from stores.agents.robot_match import robot_meets_requirements

OUT_OF_SERVICE = ("MAINTENANCE", "QUARANTINED", "UNRESPONSIVE")


def handed_from(robot: dict, task: dict) -> bool:
    return (task.get("params") or {}).get("handed_from") == robot["id"]


async def other_carrier(db, robot: dict, task: dict, need) -> str | None:
    """Another robot in service that meets the task's needs (idle or not); None: only this one can take it back."""
    for other in await db.list_all_robots():
        if (
            other["id"] != robot["id"]
            and other.get("status") not in OUT_OF_SERVICE
            and robot_meets_requirements(other, task.get("required_capability"), need)
        ):
            return other["id"]
    return None
