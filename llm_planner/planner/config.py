"""Load the fleet config and check plans and robot programs against it.

check_plan() is the second validation layer (after Pydantic). Each error it returns is a plan that
names something that does not exist or that a robot cannot do, so its count is what we log as the
hallucination rate (on the FIRST LLM answer, before any retry).
"""
from __future__ import annotations

import json
import math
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
    arm: Optional[str]                    # ur10e / ur5e / ur3e (pick.py PAYLOAD_KG)
    payload_kg: float
    shelf_group: Optional[str]            # group in shelf_easy_boxes.yaml this robot may pick from
    can_lift_tall: bool                   # pick.py: only the UR10e lifts the tall 8 kg boxes (floor only)
    max_carry_trip_m: Optional[float]     # navigator.py MAX_CARRY_BEHIND_M (Jackal: 45 m on Feature/Hetro-World); None = no limit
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


DROP_KINDS = ('drop', 'station', 'dock')     # where a box may be put down on the floor


def can_pick(spec, it: dict, on_floor: bool) -> bool:
    """The pick rules of check_plan for one robot and one box (payload, tall boxes, easy shelf boxes)."""
    if it.get('fixed') or it.get('mass_kg', 0) > spec.payload_kg:
        return False
    if it.get('tall'):
        return bool(spec.can_lift_tall) and (on_floor or not it.get('rack'))
    if it.get('rack') and not on_floor:
        return spec.shelf_group in (it.get('easy_for') or [])
    return True


def check_plan(plan: MissionPlan, fleet: FleetConfig, items: dict[str, dict] | None = None,
               states: dict[str, dict] | None = None) -> list[str]:
    """Errors in a schema-valid plan, checked against the fleet. Empty list = OK.

    items:  the items of this mission (name -> boxes.json entry, plus optional spawn_at / on);
            default: every box in the world.
    states: current robot states (default: the config's robot_states).

    Besides per-step checks (robot, skills, names), the plan is replayed in step order, tracking where
    each robot stands and which box it holds, with the rules of warehouse_gripper pick.py:
      - a pick happens at the box's current place (shelf_box_... / box_... / where it was put down)
      - shelf boxes: only easy boxes of the robot's group (husky1 and mir1 level 2, Jackal level 1)
      - payload; tall (8 kg) boxes only by a robot that can lift them, and only from the floor
      - one box at a time; place / carry only a box the robot holds; a step does not pick and place
      - a robot with max_carry_trip_m (jackal1, 45 m) drives at most that far per step while holding a box
      - a box is put down only at a place of kind drop, station or dock (zone centres are on busy
        routes and lidars cannot see a box on the floor: Gazebo test 2026-12-08)
      - no robot drives to a place where an OFFLINE robot stands (it never moves away)
      - in a sequential plan, a robot does not drive to a place where another robot still stands
        (two robots on one pose collide: Gazebo test 2026-11-30, jackal1 into husky1 at receiving_dock)
      - at the end of the plan no online robot still holds a box
    The resume rule is checked by check_replan (step 7).
    """
    items = fleet.items if items is None else items
    states = fleet.robot_states if states is None else states
    errors: list[str] = []

    # replay state
    robot_at = {r: st.get('location') for r, st in states.items()}
    holding: dict[str, Optional[str]] = {r: None for r in states}
    item_at: dict[str, Optional[str]] = {}
    on_floor: set[str] = set()
    for name, it in items.items():
        if it.get('on'):
            holding[it['on']] = name
            item_at[name] = None
        elif it.get('spawn_at'):
            item_at[name] = it['spawn_at']
            on_floor.add(name)
        else:
            item_at[name] = it.get('pick_location')
            if not it.get('rack'):
                on_floor.add(name)

    def dist(a: Optional[str], b: Optional[str]) -> Optional[float]:
        if a in fleet.locations and b in fleet.locations:
            pa, pb = fleet.locations[a], fleet.locations[b]
            return math.hypot(pa['x'] - pb['x'], pa['y'] - pb['y'])
        return None

    for s in sorted(plan.steps, key=lambda x: x.id):
        where = f'step {s.id} ({s.robot})'
        if s.robot not in fleet.robot_names:
            errors.append(f'{where}: unknown robot {s.robot!r}')
            continue
        spec = fleet.robot_specs[s.robot]
        skills = set(s.skills)
        if not states.get(s.robot, {}).get('online', True):
            errors.append(f'{where}: robot is offline')
        missing = [k for k in s.skills if k not in spec.skills]
        if missing:
            errors.append(f'{where}: robot cannot {", ".join(missing)} (skills: {", ".join(spec.skills)})')
        if s.location is not None and s.location not in fleet.locations:
            errors.append(f'{where}: unknown location {s.location!r}')
        if not spec.mobile and s.location not in (None, spec.fixed_location):
            errors.append(f'{where}: fixed robot sent to {s.location!r}, it stays at {spec.fixed_location!r}')
        if not spec.mobile and 'navigate' in skills:
            errors.append(f'{where}: fixed robot cannot navigate')
        if s.item is not None and s.item not in items:
            errors.append(f'{where}: unknown item {s.item!r}')
            continue
        if {'pick', 'place'} <= skills:
            errors.append(f'{where}: one step picks or places, not both; split it into steps at their own places')
        if skills & {'pick', 'place', 'carry'} and s.item is None:
            errors.append(f'{where}: {"/".join(sorted(skills & {"pick", "place", "carry"}))} needs an item')
            continue

        here = robot_at.get(s.robot)
        target = s.location or here
        # 1. move (navigate / carry) to the step's place
        if skills & {'navigate', 'carry'} and target != here:
            held = holding.get(s.robot)
            if 'carry' in skills and held != s.item:
                errors.append(f'{where}: carries {s.item} but holds {held or "nothing"}')
            d = dist(here, target)
            if held and spec.max_carry_trip_m is not None and d is not None and d > spec.max_carry_trip_m:
                errors.append(f'{where}: drives {d:.1f} m from {here} to {target} holding {held}; '
                              f'{s.robot} may carry a box at most {spec.max_carry_trip_m:g} m per trip')
            dead = [r for r, at in robot_at.items()
                    if r != s.robot and at == target and not states.get(r, {}).get('online', True)]
            if dead:
                errors.append(f'{where}: drives to {target}, where {dead[0]} stands OFFLINE; it will not move away')
            elif s.mode == 'sequential' and target is not None:
                blocking = [r for r, at in robot_at.items() if r != s.robot and at == target]
                if blocking:
                    errors.append(f'{where}: drives to {target} while {", ".join(blocking)} still stands there; '
                                  f'move {blocking[0]} away first')
            robot_at[s.robot] = target
        elif 'carry' in skills and holding.get(s.robot) != s.item:
            errors.append(f'{where}: carries {s.item} but holds {holding.get(s.robot) or "nothing"}')

        # 2. pick
        if 'pick' in skills:
            it = items[s.item]
            held_by = next((r for r, h in holding.items() if h == s.item), None)
            if holding.get(s.robot) not in (None, s.item):
                errors.append(f'{where}: already holds {holding[s.robot]}; a robot holds one box at a time')
            if held_by and held_by != s.robot:
                errors.append(f'{where}: {s.item} is held by {held_by}')
            box_at = item_at.get(s.item)
            if held_by is None and box_at and target != box_at:
                errors.append(f'{where}: picks {s.item} at {target}, but the box is at {box_at}')
            if it.get('fixed'):
                errors.append(f'{where}: {s.item} is fixed in place in the world; no robot can pick it')
            if held_by == s.robot:
                # Gazebo S1H 2026-12-23: a replan sent robots that held their boxes to pick them again
                errors.append(f'{where}: {s.robot} already holds {s.item}; carry it (skills navigate + carry + '
                              f'place), do not pick it again')
            if it.get('mass_kg', 0) > spec.payload_kg:
                errors.append(f'{where}: {s.item} is {it["mass_kg"]} kg, payload is {spec.payload_kg:g} kg')
            if it.get('tall') and not spec.can_lift_tall:
                lifters = [r for r, sp in fleet.robot_specs.items() if getattr(sp, 'can_lift_tall', False)]
                errors.append(f'{where}: {s.item} is a tall box; only {" or ".join(lifters) or "no robot"} may lift it')
            if s.item not in on_floor and it.get('rack'):
                if it.get('tall'):
                    errors.append(f'{where}: {s.item} is a tall box on a shelf; tall boxes are lifted from the floor only')
                elif spec.shelf_group not in it.get('easy_for', []):
                    errors.append(f'{where}: {s.item} (on {it["rack"]} level {it.get("level")}) is not an easy '
                                  f'shelf box for {s.robot}')
            if held_by in (None, s.robot):
                holding[s.robot] = s.item
                item_at[s.item] = None

        # 3. place: on the floor behind the robot, at its current place
        if 'place' in skills:
            spot = robot_at.get(s.robot)
            kind = fleet.locations.get(spot, {}).get('kind') if spot else None
            if spot and (kind not in DROP_KINDS or spot.startswith('conveyor_lineup')):
                errors.append(f'{where}: puts {s.item} down at {spot} ({kind}); boxes go down only at a drop place, '
                              f'station or dock')
            if holding.get(s.robot) != s.item:
                errors.append(f'{where}: places {s.item} but holds {holding.get(s.robot) or "nothing"}')
            else:
                holding[s.robot] = None
                item_at[s.item] = robot_at.get(s.robot)
                if not (spot or '').startswith('conveyor_'):
                    on_floor.add(s.item)          # on a conveyor belt: not a floor box any more
    # 3. end of plan: no online robot is left with a box in its gripper (S6 run 3, Groq 2026-12-08)
    # 4. a false "infeasible" (Groq S5C, 2026-12-21: "mir1 is offline and husky1 is already assigned to another
    #    task" - but husky1 can take that box after its own): a box the reason names, which an online robot
    #    could pick and carry any distance, is not a reason
    if plan.task_type == 'infeasible' and plan.infeasible_reason:
        import re
        for name in dict.fromkeys(re.findall(r'box_[a-z]_\d{3}', plan.infeasible_reason.lower())):
            it = items.get(name)
            if not it:
                continue
            able = [r for r in fleet.robot_names if states.get(r, {}).get('online', True)
                    and fleet.robot_specs[r].max_carry_trip_m is None and can_pick(fleet.robot_specs[r], it, name in on_floor)]
            if able:
                errors.append(f'infeasible, but {" and ".join(able)} (online) can pick {name} and carry it any '
                              f'distance; a robot that is busy can do more work after its current task. Answer '
                              f'infeasible only when no online robot can ever do it')
    if plan.task_type in ('independent', 'sequential'):
        for r, held in holding.items():
            if held and states.get(r, {}).get('online', True):
                errors.append(f'{r} still holds {held} at the end of the plan; add steps that carry it to a drop '
                              f'place, station or dock and put it down')
    return errors


def check_replan(plan: MissionPlan, snapshot: list, trigger_row: Optional[int], offline: list[str],
                 trigger_kind: str) -> list[str]:
    """The CoMuRoS resume rule, checked on a replanned plan (step 7).

    snapshot: the task table rows (step_id, robot, task, status) at the moment of the trigger.
      - event trigger: every robot that was IN_PROGRESS (and is online, and is not the robot whose step
        failed) must get that work back as its FIRST step, with resume: true.
      - any trigger: resume: true only for a robot that had a task IN_PROGRESS.
    A human command may change what a robot was doing, so the first rule is not enforced for commands.
    COMPLETED work is not checked here: check_plan replays from the current world (a delivered box is no
    longer at its pick place, so re-doing a completed pick fails there).
    """
    if plan.task_type in ('infeasible', 'no_action'):
        return []
    errors = []
    in_progress = {r.robot: r for r in snapshot if r.status == 'IN_PROGRESS'}
    steps = sorted(plan.steps, key=lambda s: s.id)
    if trigger_kind == 'event':
        for robot, row in in_progress.items():
            if robot in offline or row.step_id == trigger_row:
                continue
            first = next((s for s in steps if s.robot == robot), None)
            if first is None or not first.resume:
                errors.append(f'{robot} was IN_PROGRESS on "{row.task}" when the event happened; its first step '
                              f'must continue that task with "resume": true')
    failed = next((r.robot for r in snapshot if r.step_id == trigger_row), None)
    for s in steps:
        if s.resume and s.robot not in in_progress:
            if s.robot == failed:
                errors.append(f'step {s.id} ({s.robot}): {s.robot}\'s task failed (INTERRUPTED); give it again '
                              f'with "resume": false. "resume": true only for a task that was IN_PROGRESS')
            else:
                errors.append(f'step {s.id} ({s.robot}): "resume": true only for a task that was IN_PROGRESS')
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
