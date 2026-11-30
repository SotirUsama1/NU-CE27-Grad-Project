"""Load the fleet config and check plans and robot programs against it.

check_plan() is the second validation layer (after Pydantic). Each error it returns is a plan that
names something that does not exist or that a robot cannot do, so its count is what we log as the
hallucination rate (on the FIRST LLM answer, before any retry).
"""
from __future__ import annotations

import json
import os
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, model_validator

from .messages import RobotProgram
from .schemas import MissionPlan, Skill

CONFIG_DIR = os.path.join(os.path.dirname(__file__), '..', 'config')


class RobotSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')
    type: str
    mobile: bool
    fixed_location: Optional[str]
    skills: list[Skill]
    payload_kg: float
    max_pick_height_m: Optional[float]
    nav2_namespace: Optional[str]
    functions: list[str]


class FunctionSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')
    args: dict[str, str]
    doc: str


class FleetConfig(BaseModel):
    model_config = ConfigDict(extra='forbid')
    robot_names: list[str]
    robot_capabilities: dict[str, str]
    robot_morphology: dict[str, str]
    robot_states: dict[str, dict[str, Any]]
    task_specific_rules: list[str]
    task_replanning_rules: list[str]
    robot_specs: dict[str, RobotSpec]
    functions: dict[str, FunctionSpec]
    places_file: str        # the team's places (waypoints.yaml), path relative to this config file
    extra_places_file: str  # planner-only places not in waypoints.yaml yet
    boxes_file: str
    # filled by load_fleet()
    locations: dict[str, dict[str, Any]] = {}
    items: dict[str, dict[str, Any]] = {}

    @model_validator(mode='after')
    def _every_robot_everywhere(self) -> 'FleetConfig':
        names = set(self.robot_names)
        for block in ('robot_capabilities', 'robot_morphology', 'robot_states', 'robot_specs'):
            keys = set(getattr(self, block))
            if keys != names:
                raise ValueError(f'{block} robots {sorted(keys)} != robot_names {sorted(names)}')
        for name, spec in self.robot_specs.items():
            unknown = set(spec.functions) - set(self.functions)
            if unknown:
                raise ValueError(f'{name} lists unknown functions {sorted(unknown)}')
        return self


def load_fleet(path: str | None = None, robots: list[str] | None = None) -> FleetConfig:
    """Load warehouse_fleet.json, the places (waypoints.yaml + extra_places.json) and boxes.json.
    robots: keep only these robots (a scenario's fleet)."""
    path = path or os.path.join(CONFIG_DIR, 'warehouse_fleet.json')
    raw = json.load(open(path))
    raw.pop('_about', None)
    if robots is not None:
        missing = set(robots) - set(raw['robot_names'])
        if missing:
            raise ValueError(f'robots not in the config: {sorted(missing)}')
        raw['robot_names'] = [r for r in raw['robot_names'] if r in robots]
        for block in ('robot_capabilities', 'robot_morphology', 'robot_states', 'robot_specs'):
            raw[block] = {k: v for k, v in raw[block].items() if k in robots}
    folder = os.path.dirname(path)
    fleet = FleetConfig(**raw)
    fleet.locations = load_places(os.path.join(folder, fleet.places_file),
                                  os.path.join(folder, fleet.extra_places_file))
    fleet.items = json.load(open(os.path.join(folder, fleet.boxes_file)))
    return fleet


def load_places(places_path: str, extra_path: str) -> dict[str, dict[str, Any]]:
    """All named places: the team's waypoints.yaml (used by go_to.py) plus our extras.
    An extra place that waypoints.yaml now has too (same name, same pose within 0.1 m) is taken from
    waypoints.yaml, so the planner works before and after the team adds it. Same name with a
    different pose is an error, so the two lists can never disagree."""
    import math
    import yaml
    places = yaml.safe_load(open(places_path))['places']
    extra = json.load(open(extra_path))['places']
    for name in set(places) & set(extra):
        a, b = places[name], extra[name]
        if math.hypot(a['x'] - b['x'], a['y'] - b['y']) > 0.1:
            raise ValueError(f'place {name} differs: waypoints.yaml ({a["x"]}, {a["y"]}) vs '
                             f'extra_places.json ({b["x"]}, {b["y"]})')
    merged = {**extra, **places}
    for name in extra:                      # keep our kind/description if waypoints.yaml has none
        for key in ('kind', 'description'):
            merged[name].setdefault(key, extra[name][key])
    return merged


def check_plan(plan: MissionPlan, fleet: FleetConfig, items: dict[str, dict] | None = None,
               states: dict[str, dict] | None = None) -> list[str]:
    """Errors in a schema-valid plan, checked against the fleet. Empty list = OK.

    items:  the items of this mission (name -> {mass_kg, z_bottom_m, ...}); default: every box in the world.
    states: current robot states (default: the config's robot_states).
    Not checked here yet (added with the replanner, step 5): the resume rule, which needs the
    task-status table at the time of the event.
    """
    items = fleet.items if items is None else items
    states = fleet.robot_states if states is None else states
    errors = []
    for s in plan.steps:
        where = f'step {s.id} ({s.robot})'
        if s.robot not in fleet.robot_names:
            errors.append(f'{where}: unknown robot {s.robot!r}')
            continue
        spec = fleet.robot_specs[s.robot]
        if not states.get(s.robot, {}).get('online', True):
            errors.append(f'{where}: robot is offline')
        missing = [k for k in s.skills if k not in spec.skills]
        if missing:
            errors.append(f'{where}: robot cannot {", ".join(missing)} (skills: {", ".join(spec.skills)})')
        if s.location is not None and s.location not in fleet.locations:
            errors.append(f'{where}: unknown location {s.location!r}')
        if not spec.mobile and s.location not in (None, spec.fixed_location):
            errors.append(f'{where}: fixed robot sent to {s.location!r}, it stays at {spec.fixed_location!r}')
        if not spec.mobile and 'navigate' in s.skills:
            errors.append(f'{where}: fixed robot cannot navigate')
        if s.item is not None:
            if s.item not in items:
                errors.append(f'{where}: unknown item {s.item!r}')
                continue
            it = items[s.item]
            if {'pick', 'carry', 'place'} & set(s.skills) and it.get('mass_kg', 0) > spec.payload_kg:
                errors.append(f'{where}: item {s.item} is {it["mass_kg"]} kg, payload is {spec.payload_kg} kg')
            if ('pick' in s.skills and spec.max_pick_height_m is not None and it.get('rack')
                    and it.get('z_bottom_m', 0) > spec.max_pick_height_m):
                errors.append(f'{where}: item {s.item} is at {it["z_bottom_m"]} m, '
                              f'robot reaches {spec.max_pick_height_m} m')
    return errors


def check_program(program: RobotProgram, robot: str, fleet: FleetConfig) -> list[str]:
    """Errors in a robot brain's function calls. A call to a function the robot does not have is a
    hallucination too."""
    spec = fleet.robot_specs[robot]
    errors = []
    for i, call in enumerate(program.calls, 1):
        if call.fn not in spec.functions:
            errors.append(f'call {i}: {robot} has no function {call.fn!r}')
            continue
        want = fleet.functions[call.fn].args
        if set(call.args) != set(want):
            errors.append(f'call {i}: {call.fn} takes {sorted(want)}, got {sorted(call.args)}')
            continue
        for arg, kind in want.items():
            value = call.args[arg]
            if kind == 'location' and value not in fleet.locations:
                errors.append(f'call {i}: unknown location {value!r}')
            if kind == 'target' and value not in fleet.robot_names and value not in ('packing_table', 'floor'):
                errors.append(f'call {i}: unknown target {value!r}')
    return errors
