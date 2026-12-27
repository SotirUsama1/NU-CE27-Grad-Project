"""Track C2: data/fleet_specs.json matches what the simulation actually runs."""

import ast
from pathlib import Path

import pytest
from test_stress_failures import BACKEND
from test_stress_failures import services as postgres_redis_services

from controllers.RobotController import RobotController
from helpers.fleet import fleet_catalog

services = postgres_redis_services

SIM = BACKEND.parent / "Sim" / "ros_ws" / "src"
PICK = SIM / "warehouse_gripper" / "scripts" / "pick.py"
FLEET_LAUNCH = SIM / "warehouse_navigation" / "launch" / "multi_robot.launch.py"
# pick.py knows levels per arm; husky1's UR10e is mounted 0.4 m lower than mir1's, so it reaches less
LOWER_REACH = {"husky1": (2,)}


def constants(path: Path) -> dict:
    """Module-level NAME = <literal> assignments of a Python source file."""
    if not path.is_file():
        pytest.skip(f"{path} is not available (backend-only checkout)")
    values = {}
    for node in ast.parse(path.read_text()).body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            try:
                values[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                continue
    return values


def arms_by_robot() -> dict[str, str]:
    default = constants(FLEET_LAUNCH)["DEFAULT_ARMS"]
    return dict(entry.split(":") for entry in default.split(","))


def test_catalog_arms_are_the_ones_the_fleet_launch_mounts():
    catalog = fleet_catalog()
    assert {robot: profile["specs"]["arm"] for robot, profile in catalog.items()} == arms_by_robot()
    assert {
        robot: profile["parts"]["arm"]["model"] for robot, profile in catalog.items()
    } == arms_by_robot()


def test_catalog_payload_and_shelf_reach_match_pick():
    pick = constants(PICK)
    for robot, profile in fleet_catalog().items():
        specs, arm = profile["specs"], profile["specs"]["arm"]
        assert specs["max_payload_kg"] == pick["PAYLOAD_KG"][arm], robot
        reach = LOWER_REACH.get(robot, pick["SHELF_LEVELS"][arm])
        assert tuple(specs["shelf_levels"]) == tuple(reach), robot
        assert set(reach) <= set(pick["SHELF_LEVELS"][arm]), robot
        assert specs["max_shelf_box_m"]["depth"] == pick["SHELF_MAX_DEPTH"], robot


def test_catalog_shelf_box_width_matches_pick():
    pick = constants(PICK)
    if "SHELF_MAX_WIDTH" not in pick:
        pytest.skip("pick.py has no SHELF_MAX_WIDTH yet (origin/devvv c7f1f5a adds 0.6 m)")
    for robot, profile in fleet_catalog().items():
        assert profile["specs"]["max_shelf_box_m"]["width"] == pick["SHELF_MAX_WIDTH"], robot


def test_capabilities_come_from_the_parts():
    catalog = fleet_catalog()
    assert catalog["jackal1"]["capabilities"] == ["NAVIGATE", "CARRY", "ARM", "INSPECT"]
    assert all(
        catalog[robot]["capabilities"] == ["NAVIGATE", "CARRY", "ARM"]
        for robot in ("husky1", "mir1")
    )
    assert (
        catalog["mir1"]["robot_type"] == "mir"
        and catalog["mir1"]["specs"]["max_payload_kg"] == 10.0
    )


@pytest.mark.asyncio
async def test_fleet_robot_registers_with_its_real_profile_and_others_keep_defaults(services):
    db, _redis = services
    controller = RobotController()

    jackal1 = await controller.register_robot("jackal1", "home", db)
    stranger = await controller.register_robot("husky7", "home", db)

    saved = await db.get_robot("jackal1")
    assert saved is not None and saved["specs"] == fleet_catalog()["jackal1"]["specs"]
    assert saved["specs"]["max_payload_kg"] == 3.0
    other = await db.get_robot("husky7")
    assert other is not None and other["specs"]["max_payload_kg"] == 50
    assert jackal1 and stranger
