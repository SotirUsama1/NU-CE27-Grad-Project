"""Which boxes the twelve benchmark scenarios ask for, and whether the real fleet can pick them (C2b, FR-014).

The scenarios are not changed here (C4 owns them); this only reports their boxes against
data/box_catalog.json and data/fleet_specs.json, with the attribute that rules each robot out.

    cd backend && PYTHONPATH=src python3 -m benchmarks.box_feasibility [--json]
"""

from __future__ import annotations

import argparse
import json
import re

from helpers.box_catalog import box_requirements, find_box
from helpers.fleet import fleet_catalog
from stores.agents.interpretation import TaskRequirements
from stores.agents.validator import robot_meets_requirements

from .scenarios import SCENARIOS

CARRY = "TRANSPORT_HEAVY"
_LABEL = re.compile(r"\b([A-D]-\d{3})\b")


def scenario_boxes(scenario) -> list[str]:
    """Box node ids named by the scenario text or its ground-truth goals, in order of first mention."""
    names = _LABEL.findall(scenario.text) + [goal.item for goal in scenario.goals if goal.item]
    found: list[str] = []
    for name in names:
        box = find_box(name)
        if box is not None and box[0] not in found:
            found.append(box[0])
    return found


def limits(box_id: str, fleet: dict[str, dict]) -> dict[str, list[str]]:
    """robot id -> the requirement keys it fails for this box ([] = it can pick and carry it)."""
    box = find_box(box_id)
    assert box is not None, box_id
    derived = box_requirements([box])
    failing: dict[str, list[str]] = {}
    for robot_id, profile in sorted(fleet.items()):
        robot = {"id": robot_id, **profile}
        keys = [] if CARRY in profile["capabilities"] else ["capability TRANSPORT_HEAVY"]
        keys += [
            key
            for key, value in derived.items()
            if not robot_meets_requirements(
                robot, None, TaskRequirements.model_validate({key: value})
            )
        ]
        failing[robot_id] = keys
    return failing


def report() -> list[dict]:
    fleet = fleet_catalog()
    rows = []
    for scenario in SCENARIOS:
        for box_id in scenario_boxes(scenario):
            box = find_box(box_id)
            assert box is not None
            failing = limits(box_id, fleet)
            rows.append(
                {
                    "scenario": scenario.id,
                    "box": box_id,
                    "label": box[1]["label"],
                    "requirements": box_requirements([box]),
                    "pickable_by": [robot for robot, keys in failing.items() if not keys],
                    "ruled_out": {robot: keys for robot, keys in failing.items() if keys},
                }
            )
    return rows


def markdown(rows: list[dict]) -> str:
    lines = [
        "| Scenario | Box | kg | Level | Depth m | Width m | Pickable by | Limiting (per robot) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        need = row["requirements"]
        levels = ",".join(map(str, need.get("required_shelf_levels", []))) or "off-rack"
        ruled = "; ".join(f"{robot}: {', '.join(keys)}" for robot, keys in row["ruled_out"].items())
        lines.append(
            f"| {row['scenario']} | {row['label']} | {need['min_payload_kg']:g} | {levels} | "
            f"{need.get('shelf_box_depth_m', '-')} | {need.get('shelf_box_width_m', '-')} | "
            f"{', '.join(row['pickable_by']) or '**none**'} | {ruled} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    rows = report()
    print(json.dumps(rows, indent=1) if args.json else markdown(rows))


if __name__ == "__main__":
    main()
