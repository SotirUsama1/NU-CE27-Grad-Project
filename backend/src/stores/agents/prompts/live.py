"""The live state section of the compact prompt, the part that changes on every call (C6 US9 AC2, T012c).

Robots (status, place, the boxes they hold, the mission and racks they work on), where the boxes the mission
names are now, the free spots on the racks it names, and the blocked places. Kept short (US9 AC4).
"""

from __future__ import annotations

from typing import Any

from helpers.box_catalog import box_catalog
from helpers.live_state import LiveState
from helpers.rack_lookup import named_racks, rack_of

MISSION_CHARS = 60  # a busy robot's mission, cut to this length


def _work(rows: list[dict[str, Any]]) -> dict[str, tuple[str, list[str]]]:
    """robot -> (its first mission's text, the racks its claimed tasks are at)."""
    found: dict[str, tuple[str, list[str]]] = {}
    for row in rows:
        _, racks = found.setdefault(row["robot"], (row["mission_text"] or "", []))
        rack = rack_of(row["target_node"])
        if rack and rack not in racks:
            racks.append(rack)
    return found


def _where(robot: dict[str, Any]) -> str:
    """Where the robot is now (Part B): current_node is only the last place it arrived at."""
    last, near = robot.get("current_node") or "unknown", robot.get("near")
    if near is None:
        return f"at {last}"
    xy = f"({robot.get('x')}, {robot.get('y')})"
    return f"at {last} {xy}" if near == last else f"near {near} {xy}, last arrived at {last}"


def _robot_line(robot: dict[str, Any], live: LiveState, work: dict) -> str:
    name = str(robot.get("id"))
    holds = ", ".join(live.held.get(name, [])) or "nothing"
    line = f"- {name}: {robot.get('status')} {_where(robot)}, holds {holds}"
    if name in work:
        text, racks = work[name]
        cut = text if len(text) <= MISSION_CHARS else text[: MISSION_CHARS - 3] + "..."
        line += f'; busy with "{cut}"' + (f" at {', '.join(racks)}" if racks else "")
    return line


def _box_line(box: str, live: LiveState, catalog: dict) -> str:
    holder = live.holder(box)
    if holder:
        return f"- {box}: held by {holder}"
    node = live.moved.get(box, box)
    level = (catalog.get(node, {}).get("shelf") or {}).get("level")
    where = "on its own spot" if node == box else f"at {node}"
    return f"- {box}: {where}" + (f" (shelf level {level})" if level else "")


def _free_line(spot: str, catalog: dict) -> str:
    shelf = catalog[spot]["shelf"]
    return f"- slot:{spot} ({shelf['rack']}, level {shelf['level']})"


def render_live(
    text: str,
    fleet: list[dict] | None,
    live: LiveState,
    work_rows: list[dict[str, Any]],
    box_facts: list[dict] | None,
    blocked: list[str] | None,
) -> str:
    catalog, work = box_catalog(), _work(work_rows)
    robots = sorted(fleet or [], key=lambda r: str(r.get("id")))
    boxes = [fact["id"] for fact in box_facts or [] if fact.get("id")]
    racks = {rack for rack, _ in named_racks(text)}
    free = [spot for spot in live.free_spots if rack_of(spot) in racks]
    lines = ["Robots:", *([_robot_line(robot, live, work) for robot in robots] or ["- (none)"])]
    if boxes:
        lines += ["Where the boxes above are now:", *(_box_line(b, live, catalog) for b in boxes)]
    if racks:
        lines += ['Free spots on the racks the mission names (use as "at"; no PICK needed):']
        lines += [_free_line(spot, catalog) for spot in free] or ["- (none)"]
    return "\n".join([*lines, f"Blocked places: {', '.join(blocked or []) or '(none)'}"])
