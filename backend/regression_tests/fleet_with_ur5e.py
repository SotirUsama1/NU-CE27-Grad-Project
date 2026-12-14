"""Peter's fleet (data/fleet_specs.json) plus a test-only husky2 with a UR5e (5 kg), for the payload-split tests
that need a carrier lighter than the UR10e robots."""

from helpers.fleet import fleet_catalog
from helpers.fleet_parts import profile

UR5E_HUSKY = {
    "robot_type": "husky",
    "platform": {"model": "husky", "cargo_kg": 75.0},
    "arm": {
        "model": "ur5e",
        "payload_kg": 5.0,
        "shelf_levels": [2],
        "max_shelf_box_m": {"width": 0.65, "depth": 0.85},
        "shapes": ["box"],
    },
    "sensors": ["lidar"],
}
REAL = {**fleet_catalog(), "husky2": profile(UR5E_HUSKY)}
