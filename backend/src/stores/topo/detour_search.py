"""The detour search of Part C (helpers in detours.py): the spot ahead of a robot and up to 3 ways round it."""

from __future__ import annotations

from stores.topo.detours import (
    LABELS,
    LONGER,
    LONGER_M,
    PENALTY,
    SAME_SHARE,
    route_heading,
    shortest,
    start_node,
    via_points,
)
from stores.topo.spot_lines import spot_ahead

ZONES = ("A", "B", "C", "D")
NAMED = ("junction", "wait", "dock", "zone", "home", "rack")  # places a detour's summary names


def find_detours(
    topo, x: float, y: float, target: str, closed: set[str], ahead: bool = True, heading=None
) -> dict:
    """{spot, start, direct_m, ways, why}: the spot ahead of a robot at (x, y) on its way to ``target``, and the
    ways round it and every line in ``closed`` (saved spots, quarantines). ``why`` says why there are none.
    ahead False: no spot ahead, only round ``closed`` (a drive that is not blocked but whose path crosses one).
    heading: which way the robot was going (its Nav2 path); else towards its direct route on the map."""
    topo.ensure_loaded()
    first = start_node(topo, x, y)
    direct = shortest(topo, first, target, closed)
    if direct is None:
        return {"spot": None, "ways": [], "why": f"no way at all to {target} on the map"}
    heading = heading if heading is not None else route_heading(topo, x, y, direct[1], target)
    if heading is None:
        return {"spot": None, "ways": [], "why": f"the robot is already at {target}"}
    spot = spot_ahead(topo, x, y, heading)
    start = start_node(topo, x, y, heading)
    direct = shortest(topo, start, target, closed) or direct  # from where the detours start
    shut = closed | set(spot["lines"] if ahead else ())
    limit = max(LONGER * direct[0], direct[0] + LONGER_M)
    ways: list[dict] = []
    dearer: dict[str, float] = {}
    for _ in LABELS:
        found = shortest(topo, start, target, shut, dearer)
        if found is None:
            break
        length, edges = found
        keys = {edge["key"] for edge in edges}
        dearer.update({key: PENALTY for key in keys})
        same = any(_shared(edges, way["keys"]) > SAME_SHARE * length for way in ways)
        if length > limit or same:
            continue
        ways.append({"keys": keys, "length": length, "edges": edges})
    offered = [_describe(topo, x, y, way, LABELS[i], direct[0]) for i, way in enumerate(ways)]
    why = "" if offered else f"no way round {spot['name']} within {limit:.0f} m"
    return {
        "spot": spot,
        "start": start,
        "direct_m": round(direct[0], 1),
        "ways": offered,
        "why": why,
    }


def _shared(edges: list[dict], keys: set[str]) -> float:
    return sum(edge["weight"] for edge in edges if edge["key"] in keys)


def _describe(topo, x: float, y: float, way: dict, label: str, direct: float) -> dict:
    nodes, edges = topo.nodes, way["edges"]
    names = [edge["to"] for edge in edges if nodes[edge["to"]].get("type") in NAMED]
    passes = list(dict.fromkeys(names))
    return {
        "label": label,
        "length_m": round(way["length"], 1),
        "extra_m": round(way["length"] - direct, 1),
        "passes": passes[:4] + (["..."] if len(passes) > 4 else []),
        "zones": sorted(
            {nodes[e["to"]]["zone"] for e in edges if nodes[e["to"]].get("zone") in ZONES}
        ),
        "keys": sorted(way["keys"]),  # kept in Redis with the offer, not shown to the supervisor
        "via": via_points(topo, x, y, edges),
        "path": [[round(nodes[e["to"]]["x"], 2), round(nodes[e["to"]]["y"], 2)] for e in edges],
    }
