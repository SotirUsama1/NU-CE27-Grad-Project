"""A sim_mock stand-in for the robots' pick bridge (stores.ros.pick_store.PickStore), for cases that need one:
every request succeeds after LOAD_UNLOAD_DELAY_S, as pick.py and unstick.py would report it (C7 US3 AC3)."""

from __future__ import annotations

import asyncio

from helpers.config import get_settings

DONE = {
    "pick": "CARRYING",
    "floor": "PLACED",
    "shelf": "PLACED",
    "conveyor": "PLACED_ON_CONVEYOR",
    "unstick": "RECOVERED",
}


class SimPicker:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []  # (robot, mode)

    async def run(self, robot: str, box: str, mode: str, spot: str | None = None) -> dict:
        self.calls.append((robot, mode))
        await asyncio.sleep(get_settings().LOAD_UNLOAD_DELAY_S)
        out = {"robot": robot, "box": box, "mode": mode, "status": DONE[mode], "error": ""}
        if mode == "unstick":  # unstick.py's own fields: it drove out of the keep-out zone
            out |= {"cleared": ["global_costmap", "local_costmap"], "escaped": True, "moved_m": 0.3}
        return out
