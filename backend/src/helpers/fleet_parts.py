"""A robot's capabilities and flat specs, derived from its parts (C6 D12, US9 AC5).

The database, the dispatcher's SQL and the validator keep reading the flat profile (capabilities and specs); a
new robot model is a new entry of parts in data/fleet_specs.json, not new code.
"""

from __future__ import annotations

from typing import Any

NAVIGATE, CARRY, ARM, INSPECT = "NAVIGATE", "CARRY", "ARM", "INSPECT"
INSPECTION_SENSORS = frozenset({"inspection_camera"})


def capabilities(parts: dict[str, Any]) -> list[str]:
    """NAVIGATE for every platform; CARRY when the platform holds cargo; ARM when an arm is mounted; INSPECT when
    an inspection sensor is."""
    found = [NAVIGATE]
    if (parts["platform"].get("cargo_kg") or 0) > 0:
        found.append(CARRY)
    if parts.get("arm"):
        found.append(ARM)
    if INSPECTION_SENSORS & set(parts.get("sensors") or []):
        found.append(INSPECT)
    return found


def flat_specs(parts: dict[str, Any]) -> dict[str, Any]:
    """The specs the dispatcher filters on. A box is lifted by the arm and then held by the platform, so the
    lighter of the two limits rules; without an arm only the platform's limit is left."""
    arm = parts.get("arm") or {}
    cargo = parts["platform"].get("cargo_kg") or 0.0
    specs: dict[str, Any] = {
        "arm": arm.get("model", "none"),
        "max_payload_kg": min(cargo, arm["payload_kg"]) if arm else cargo,
        "supported_shapes": list(arm.get("shapes") or []),
    }
    if arm:
        specs["shelf_levels"] = list(arm["shelf_levels"])
        specs["max_shelf_box_m"] = dict(arm["max_shelf_box_m"])
    return specs


def profile(parts: dict[str, Any]) -> dict[str, Any]:
    """{robot_type, capabilities, specs} plus its data/fleet_specs.json entry as "parts", for the capability
    cards."""
    return {
        "robot_type": parts["robot_type"],
        "capabilities": capabilities(parts),
        "specs": flat_specs(parts),
        "parts": {key: parts.get(key) for key in ("robot_type", "platform", "arm", "sensors")},
    }
