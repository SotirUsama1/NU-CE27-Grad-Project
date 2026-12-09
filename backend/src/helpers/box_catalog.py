"""The simulated boxes (data/box_catalog.json, made by scripts/build_box_catalog.py) and what a box asks of the
robot that picks and carries it: payload, shelf level, and box depth and width at the shelf (C2b)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Hashable
from copy import deepcopy
from functools import cache
from pathlib import Path
from typing import Any

from helpers.config import get_settings

BACKEND = Path(__file__).resolve().parents[2]
LOAD = "WAIT_FOR_LOAD"
SHELF_KEYS = ("required_shelf_levels", "shelf_box_depth_m", "shelf_box_width_m")
# What the planner itself asked of a derived step's payload (None: nothing), kept beside the effective
# min_payload_kg so recovery can tell the step's own constraint from its group's. Written only by
# derive_requirements: a planner-authored step loses it (planner_authored).
PLANNER_PAYLOAD = "planner_min_payload_kg"

Box = tuple[str, dict[str, Any]]


@cache
def _load(path: str) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    file = Path(path)
    if not file.is_absolute() and not file.exists():
        # relative to the working directory first (as TOPO_MAP_PATH: the image runs from /app with the package
        # in site-packages), else to the source tree's backend/ (host runs and tests from anywhere)
        file = BACKEND / file
    boxes = json.loads(file.read_text())["boxes"]
    names: dict[str, str] = {}
    for box_id, entry in boxes.items():
        for name in (box_id, entry["label"], f"box {entry['label']}"):
            names[name.lower()] = box_id
    return boxes, names


def box_catalog() -> dict[str, dict[str, Any]]:
    """box node id -> catalog entry; a copy, safe to change."""
    return deepcopy(_load(get_settings().BOX_CATALOG_PATH)[0])


def find_box(name: object) -> Box | None:
    """The box named exactly by its node id, label or "box <label>" (case-insensitive); never a partial match."""
    if not isinstance(name, str):
        return None
    boxes, names = _load(get_settings().BOX_CATALOG_PATH)
    box_id = names.get(name.strip().lower())
    return None if box_id is None else (box_id, deepcopy(boxes[box_id]))


def load_box(step: dict[str, Any]) -> Box | None:
    """The catalog box a WAIT_FOR_LOAD step loads: its target node, else its params.item; None otherwise."""
    boxes = load_boxes(step)
    return boxes[0] if boxes else None


def load_boxes(step: dict[str, Any]) -> list[Box]:
    """Every catalog box a WAIT_FOR_LOAD step may load: its target node and, when its params.item names exactly
    a different box, that box too, so the stricter one rules. New plans with two such boxes are rejected
    (box_conflicts); the union stays for rows stored before that check."""
    if step.get("primitive_type") != LOAD:
        return []
    boxes = _load(get_settings().BOX_CATALOG_PATH)[0]
    found: list[Box] = []
    target = step.get("target_node")
    if isinstance(target, str) and target in boxes:
        found.append((target, deepcopy(boxes[target])))
    named = find_box((step.get("params") or {}).get("item"))
    if named is not None and named[0] not in {box_id for box_id, _ in found}:
        found.append(named)
    return found


# A box named in mission text by label ("C-001", "box C-001") or node id ("box_c_001"); stricter than retrieval's
# mention pattern so that "a 3 kg box" names no box.
_NAMED_BOX = re.compile(r"\b(?:box[\s_]*)?([a-d])[-_](\d{3})\b", re.IGNORECASE)


def mentioned_box_facts(text: str) -> list[dict[str, Any]]:
    """Catalog facts for every box the text names, in order of first mention, for the planner prompt: id, label,
    mass (kg), whether it sits on a rack shelf and, if so, its level and its depth and width there (m). A name the
    catalog does not know stays explicit (``in_catalog`` false, values null)."""
    facts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for zone, number in _NAMED_BOX.findall(text or ""):
        label = f"{zone.upper()}-{number}"
        found = find_box(label)
        key = found[0] if found else label
        if key in seen:
            continue
        seen.add(key)
        box_id, entry = found if found else (None, {})
        shelf = entry.get("shelf")
        facts.append(
            {
                "label": entry.get("label", label),
                "id": box_id,
                "in_catalog": found is not None,
                "mass_kg": entry.get("mass_kg"),
                "on_rack_shelf": (shelf is not None) if found else None,
                "shelf_level": shelf["level"] if shelf else None,
                "shelf_box_depth_m": shelf["depth_m"] if shelf else None,
                "shelf_box_width_m": shelf["width_m"] if shelf else None,
            }
        )
    return facts


def box_conflicts(steps: list[dict[str, Any]]) -> list[str]:
    """One diagnostic per load step whose target node and params.item name two different catalog boxes (which
    box is meant is unknown, so the mission must not run). An alias of the same box, or an item or target that
    names no catalog box, is no conflict."""
    errors = []
    for step in steps:
        boxes = load_boxes(step)
        if len(boxes) < 2:
            continue
        (target, target_entry), (named, named_entry) = boxes[:2]
        where = f"Step {step['step_key']!r}" if step.get("step_key") else "The load step"
        errors.append(
            f"{where} (WAIT_FOR_LOAD) targets box {target} ({target_entry['label']}) but its item "
            f"{(step.get('params') or {}).get('item')!r} names box {named} ({named_entry['label']}); "
            "a load step must name one box."
        )
    return errors


def box_requirements(boxes: list[Box]) -> dict[str, Any]:
    """What a robot needs to pick and carry all of these boxes: the strictest of each attribute.

    Off-rack boxes add only their mass; shelf boxes also add their level, depth and width."""
    if not boxes:
        return {}
    shelves = [entry["shelf"] for _, entry in boxes if entry.get("shelf")]
    derived: dict[str, Any] = {"min_payload_kg": max(float(entry["mass_kg"]) for _, entry in boxes)}
    if shelves:
        derived["required_shelf_levels"] = sorted({int(shelf["level"]) for shelf in shelves})
        derived["shelf_box_depth_m"] = max(float(shelf["depth_m"]) for shelf in shelves)
        derived["shelf_box_width_m"] = max(float(shelf["width_m"]) for shelf in shelves)
    return derived


def grounding(box: Box) -> dict[str, Any]:
    """Where a box stands, recorded on its load step for rack coordination (C3/C4c); not a navigation target."""
    box_id, entry = box
    shelf = entry.get("shelf") or {}
    approach = entry.get("approach") or {}
    return {
        "id": box_id,
        "rack": shelf.get("rack"),
        "side": shelf.get("side"),
        "level": shelf.get("level"),
        "approach_id": approach.get("approach_id"),
    }


def describe(boxes: list[Box]) -> str:
    """Each box as "box_d_004 (D-004): 4 kg, shelf level 3, 0.4 m deep, 0.85 m wide"."""
    parts = []
    for box_id, entry in boxes:
        text = f"{box_id} ({entry['label']}): {entry['mass_kg']:g} kg"
        shelf = entry.get("shelf")
        if shelf:
            text += (
                f", shelf level {shelf['level']}, {shelf['depth_m']:g} m deep, "
                f"{shelf['width_m']:g} m wide"
            )
        else:
            text += ", on no rack shelf"
        parts.append(text)
    return "; ".join(parts)


def group_boxes(
    steps: list[dict[str, Any]], group_of: Callable[[dict[str, Any]], Hashable | None]
) -> dict[Hashable, list[Box]]:
    """group -> the catalog boxes its load steps load (each box once, in step order)."""
    groups: dict[Hashable, list[Box]] = {}
    for step in steps:
        group = group_of(step)
        found = load_boxes(step)
        if group is None or not found:
            continue
        loaded = groups.setdefault(group, [])
        for box in found:
            if box[0] not in {box_id for box_id, _ in loaded}:
                loaded.append(box)
    return groups


def _payload(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return None


def planner_payload(params: dict[str, Any]) -> tuple[bool, float | None]:
    """(known, value): the payload the planner itself wrote on a step. Known for a step derived since the
    planner's value is recorded (PLANNER_PAYLOAD); otherwise the step's min_payload_kg, which for a step
    derived before that (22117bd) may be its group's and so is treated as the planner's (never lower)."""
    if PLANNER_PAYLOAD in params:
        return True, _payload(params[PLANNER_PAYLOAD])
    return False, _payload(params.get("min_payload_kg"))


def planner_authored(step: dict[str, Any]) -> dict[str, Any]:
    """A step written by a planner (a fresh plan or a recovery patch), without the reserved PLANNER_PAYLOAD key:
    only derivation may say what the planner asked."""
    params = step.get("params") or {}
    if PLANNER_PAYLOAD not in params:
        return step
    return {**step, "params": {k: v for k, v in params.items() if k != PLANNER_PAYLOAD}}


def derive_requirements(
    steps: list[dict[str, Any]], group_of: Callable[[dict[str, Any]], Hashable | None]
) -> list[dict[str, Any]]:
    """Copies of the steps in which every step of a cargo group carries its boxes' requirements.

    A group is what ``group_of`` returns for a step (None: the step is in no group). The catalog replaces any
    planner-written shelf keys; a planner-written payload is kept only when it is larger than the box mass,
    and is recorded as PLANNER_PAYLOAD (deriving again reads it from there, so it never grows into the group's).
    Each load step of a catalog box also gets ``params.box``, the box's grounding."""
    boxes = group_boxes(steps, group_of)
    derived_steps = []
    for step in steps:
        group = group_of(step)
        loaded = boxes.get(group) if group is not None else None
        if not loaded:
            derived_steps.append(step)
            continue
        params = dict(step.get("params") or {})
        derived = box_requirements(loaded)
        _, planned = planner_payload(params)
        derived[PLANNER_PAYLOAD] = planned
        if planned is not None and planned > derived["min_payload_kg"]:
            derived["min_payload_kg"] = planned
        for key in SHELF_KEYS:
            params.pop(key, None)
        params.update(derived)
        box = load_box(step)
        if box is not None:
            params["box"] = grounding(box)
        derived_steps.append({**step, "params": params})
    return derived_steps
