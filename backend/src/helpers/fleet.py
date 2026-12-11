"""The simulated fleet's real profiles (data/fleet_specs.json), one source for registration and benchmarks."""

from __future__ import annotations

import json
from copy import deepcopy
from functools import cache
from pathlib import Path
from typing import Any

from helpers.config import get_settings
from helpers.fleet_parts import profile

BACKEND = Path(__file__).resolve().parents[2]


@cache
def _load(path: str) -> dict[str, dict[str, Any]]:
    file = Path(path)
    if not file.is_absolute() and not file.exists():
        # relative to the working directory first (the image runs from /app, where data/ is, with the package in
        # site-packages), else to the source tree's backend/ (host runs and tests from anywhere); as box_catalog
        file = BACKEND / file
    robots = json.loads(file.read_text())["robots"]
    for robot_id, parts in robots.items():
        missing = {"robot_type", "platform", "arm", "sensors"} - parts.keys()
        if missing:
            raise ValueError(f"{file}: {robot_id} lacks {sorted(missing)}")
    return {robot_id: profile(parts) for robot_id, parts in robots.items()}


def fleet_catalog() -> dict[str, dict[str, Any]]:
    """robot_id -> {robot_type, capabilities, specs, parts}, derived from the parts (helpers.fleet_parts); a copy,
    safe to change."""
    return deepcopy(_load(get_settings().FLEET_SPECS_PATH))


def fleet_profile(robot_id: str) -> dict[str, Any] | None:
    """The catalog profile of one robot, or None for a robot outside the simulated fleet."""
    return fleet_catalog().get(robot_id)
