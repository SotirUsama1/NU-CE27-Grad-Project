"""C6 D12 / US9 AC5: capabilities and flat specs are derived from a robot's parts."""

from helpers.fleet_parts import capabilities, flat_specs, profile

ARM = {
    "model": "ur5e",
    "payload_kg": 5.0,
    "shelf_levels": [2],
    "max_shelf_box_m": {"width": 0.6, "depth": 0.5},
    "shapes": ["box"],
}


def parts(cargo_kg=75.0, arm=ARM, sensors=("lidar",)):
    return {
        "robot_type": "husky",
        "platform": {"model": "husky", "cargo_kg": cargo_kg},
        "arm": arm,
        "sensors": list(sensors),
    }


def test_each_part_gives_its_capability():
    assert capabilities(parts()) == ["NAVIGATE", "CARRY", "ARM"]
    assert capabilities(parts(sensors=["lidar", "inspection_camera"])) == [
        "NAVIGATE",
        "CARRY",
        "ARM",
        "INSPECT",
    ]
    assert capabilities(parts(cargo_kg=0, arm=None, sensors=["inspection_camera"])) == [
        "NAVIGATE",
        "INSPECT",
    ]


def test_a_carrier_without_an_arm_is_representable():
    carrier = parts(cargo_kg=40.0, arm=None)
    assert capabilities(carrier) == ["NAVIGATE", "CARRY"]
    assert flat_specs(carrier) == {"arm": "none", "max_payload_kg": 40.0, "supported_shapes": []}


def test_the_lighter_of_arm_and_platform_limits_rules():
    assert flat_specs(parts())["max_payload_kg"] == 5.0
    assert flat_specs(parts(cargo_kg=3.0))["max_payload_kg"] == 3.0
    specs = flat_specs(parts())
    assert specs["shelf_levels"] == [2] and specs["max_shelf_box_m"] == {"width": 0.6, "depth": 0.5}


def test_the_profile_keeps_the_parts_for_the_capability_cards():
    assert profile(parts())["parts"]["arm"]["model"] == "ur5e"
