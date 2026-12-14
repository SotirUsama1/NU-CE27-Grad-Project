"""Generate backend/data/box_catalog.json from the simulation files (C2b).

Sources (all under Sim/):
- the warehouse world: each box's mass (<inertial><mass>)
- maps/semantic.json: label, size (box frame), pose, yaw, shelf bottom height
- config/racks.yaml through warehouse_nav/racks.py: rack, side and level of the shelf a box stands on
- config/waypoints.yaml: the shelf_<box> approach stand-off (pose, rack, level, side)

Depth and width are measured as pick.py does: along the rack normal and along the rack face.

Usage (from the repository root or backend/):
    python3 backend/scripts/build_box_catalog.py           # write the catalog
    python3 backend/scripts/build_box_catalog.py --check   # exit 1 if the committed catalog is stale
Exit 2 when the sources disagree (waypoint shelf facts differ from the rack model, or a box lacks data).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import yaml

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
CATALOG = BACKEND / "data" / "box_catalog.json"
NAV = "ros_ws/src/warehouse_navigation"
SOURCES = {
    "world": "worlds/Our_Structured_Warehouse/Our_Structured_Warehouse.world",
    "semantic": f"{NAV}/maps/semantic.json",
    "waypoints": f"{NAV}/config/waypoints.yaml",
    "racks": f"{NAV}/config/racks.yaml",
    "racks_model": f"{NAV}/warehouse_nav/racks.py",
}


class SourceError(Exception):
    """The simulation sources disagree or lack a fact the catalog needs."""


def _racks(sim: Path) -> Any:
    spec = importlib.util.spec_from_file_location("sim_racks", sim / SOURCES["racks_model"])
    if spec is None or spec.loader is None:
        raise SourceError(f"cannot load {SOURCES['racks_model']}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Racks(path=str(sim / SOURCES["racks"]))


def _r(value: float) -> float:
    return round(float(value), 4)


def build(sim: Path) -> dict[str, Any]:
    """The catalog as a JSON-ready dict (deterministic for the same sources)."""
    racks = _racks(sim)
    world = ET.parse(sim / SOURCES["world"]).getroot()
    masses: dict[str, float] = {}
    static: dict[str, bool] = {}
    for model in world.iter("model"):
        name = model.get("name", "")
        if not name.startswith("box_"):
            continue
        mass = model.find(".//inertial/mass")
        if mass is None or mass.text is None:
            raise SourceError(f"{name}: no <inertial><mass> in the world file")
        masses[name] = float(mass.text)
        # a static model never moves: the gripper cannot pick it in Gazebo
        flag = model.find("static")
        static[name] = flag is not None and (flag.text or "").strip().lower() in ("1", "true")
    semantic = json.loads((sim / SOURCES["semantic"]).read_text())
    places = yaml.safe_load((sim / SOURCES["waypoints"]).read_text())["places"]

    boxes: dict[str, Any] = {}
    for name, box in sorted(semantic.items()):
        if not name.startswith("box_"):
            continue
        if name not in masses:
            raise SourceError(f"{name}: in semantic.json but not in the world file")
        node = name.lower()
        try:
            position, size = box["position"], box["physical_dimensions"]
            width_x, length_y, height_z = size["width_x"], size["length_y"], size["height_z"]
            x, y = position["x"], position["y"]
            bottom = box["elevation"]["shelf_bottom_z"]
        except (KeyError, TypeError) as missing:
            raise SourceError(f"{name}: semantic.json lacks {missing}") from None
        yaw = float(box.get("rotation_yaw", 0.0))
        where = racks.shelf_of(x, y, bottom)
        shelf = approach = None
        if where is not None:
            rack = racks.racks[where["rack"]]
            rel = yaw - rack["yaw"]
            shelf = {
                "rack": where["rack"],
                "side": int(where["side"]),
                "level": int(where["level"]),
                "shelf_top_m": _r(where["shelf_top"]),
                "depth_m": _r(abs(math.cos(rel)) * width_x + abs(math.sin(rel)) * length_y),
                "width_m": _r(abs(math.sin(rel)) * width_x + abs(math.cos(rel)) * length_y),
            }
            stand = places.get(f"shelf_{node}")
            if stand is not None:
                facts = (stand.get("rack"), stand.get("level"), stand.get("side"))
                if facts != (shelf["rack"], shelf["level"], shelf["side"]):
                    raise SourceError(
                        f"{node}: waypoints.yaml says rack/level/side {facts}, the rack model says "
                        f"{(shelf['rack'], shelf['level'], shelf['side'])}"
                    )
                sign = "+" if shelf["side"] > 0 else "-"
                approach = {
                    "place": f"shelf_{node}",
                    "x": _r(stand["x"]),
                    "y": _r(stand["y"]),
                    "yaw": _r(stand["yaw"]),
                    "approach_id": f"{shelf['rack']}/{sign}/{stand['x']:.2f},{stand['y']:.2f}",
                }
        boxes[node] = {
            "label": box.get("label") or name,
            "world_model": name,
            "mass_kg": _r(masses[name]),
            "movable": not static[name],
            "size_m": [_r(width_x), _r(length_y), _r(height_z)],
            "pose": {
                "x": _r(x),
                "y": _r(y),
                "z": _r(position.get("z", 0.0)),
                "yaw": _r(yaw),
            },
            "shelf": shelf,
            "approach": approach,
        }
    missing = sorted(set(masses) - set(semantic))
    if missing:
        raise SourceError(f"boxes in the world file but not in semantic.json: {missing[:5]}")
    return {
        "_about": (
            "Generated by backend/scripts/build_box_catalog.py from the Sim sources below; do not edit. "
            "shelf is null for a box on no rack shelf; approach is null when waypoints.yaml has no "
            "shelf_<box> stand-off. depth_m/width_m are measured along the rack normal / face (pick.py). "
            "movable is false for a box static in the world (Gazebo cannot move it; FIXED_BOXES_UNPICKABLE). "
            "regression_tests/test_box_catalog.py fails when this file is stale."
        ),
        "generator": "backend/scripts/build_box_catalog.py",
        "sources": {
            f"Sim/{path}": hashlib.sha256((sim / path).read_bytes()).hexdigest()
            for path in SOURCES.values()
        },
        "boxes": boxes,
    }


def render(catalog: dict[str, Any]) -> str:
    return json.dumps(catalog, indent=1, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare with the committed catalog")
    parser.add_argument("--sim-root", type=Path, default=REPO / "Sim")
    parser.add_argument("--out", type=Path, default=CATALOG)
    args = parser.parse_args(argv)
    try:
        text = render(build(args.sim_root))
    except SourceError as error:
        print(f"source error: {error}", file=sys.stderr)
        return 2
    if args.check:
        current = args.out.read_text() if args.out.exists() else ""
        if current == text:
            print(f"{args.out}: up to date")
            return 0
        old, new = current.splitlines(), text.splitlines()
        line = next(
            (i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new))
        )
        print(f"{args.out}: stale from line {line + 1}; regenerate with {CATALOG.name}'s generator")
        return 1
    args.out.write_text(text)
    print(f"wrote {args.out} ({len(json.loads(text)['boxes'])} boxes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
