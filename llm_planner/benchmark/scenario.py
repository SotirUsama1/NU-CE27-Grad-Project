"""Scenario files for the offline text benchmark (config + command + ground truth), like the
CoMuRoS dataset: the planner is run on the command and its plan is scored against `expected`.

A plan passes a scenario when:
  1. it is schema-valid (MissionPlan) and check_plan() finds no errors,
  2. its task_type is in expected.task_types,
  3. every `must` pattern matches at least one step,
  4. no step matches a `must_not` pattern,
  5. for every `order` pair, the first step matching `before` has a smaller id than the first
     step matching `after`, and both are sequential steps.
Patterns match on robot, skill, item and location; a field left out matches anything.
"""
from __future__ import annotations

import json
import os
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from planner.config import FleetConfig, check_plan, load_fleet
from planner.schemas import MissionPlan, Skill, Step, TaskType

SCENARIO_DIR = os.path.join(os.path.dirname(__file__), 'scenarios')


class StepPattern(BaseModel):
    model_config = ConfigDict(extra='forbid')
    robot: Optional[str] = None
    skill: Optional[Skill] = None
    item: Optional[str] = None
    location: Optional[str] = None

    def matches(self, step: Step) -> bool:
        return ((self.robot is None or step.robot == self.robot)
                and (self.skill is None or self.skill in step.skills)
                and (self.item is None or step.item == self.item)
                and (self.location is None or step.location == self.location))


class OrderRule(BaseModel):
    model_config = ConfigDict(extra='forbid')
    before: StepPattern
    after: StepPattern


class Expected(BaseModel):
    model_config = ConfigDict(extra='forbid')
    task_types: list[TaskType] = Field(min_length=1)
    must: list[StepPattern] = Field(default_factory=list)
    must_not: list[StepPattern] = Field(default_factory=list)
    order: list[OrderRule] = Field(default_factory=list)
    reference_plans: list[MissionPlan] = Field(min_length=1, description='one or more correct answers')


class ExpectedMission(BaseModel):
    """What a correct run of the whole mission (with replanning, step 7) must end with."""
    model_config = ConfigDict(extra='forbid')
    status: Literal['COMPLETED', 'FAILED']
    reason_contains: Optional[str] = None
    item_at: dict[str, Optional[str]] = Field(default_factory=dict)
    robot_place: dict[str, str] = Field(default_factory=dict)
    replans_min: int = 0
    replans_max: int = 0
    resumed: list[str] = Field(default_factory=list, description='robots whose first replanned step must have resume: true')
    no_steps_for: list[str] = Field(default_factory=list, description='robots that must get no step after the trigger')
    events_filtered_min: int = 0


class Scenario(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str
    title: str
    source: str
    deviations: list[str] = Field(default_factory=list)
    fleet: list[str]
    state_overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)
    spec_overrides: dict[str, dict[str, Any]] = Field(default_factory=dict, description='per robot, e.g. '
                                                      '{"jackal1": {"max_carry_trip_m": 20}} (a scenario condition)')
    extra_rules: list[str] = Field(default_factory=list, description='added to task_specific_rules for this scenario')
    items: dict[str, dict[str, Any]] = Field(description='items of this mission; may copy a world box')
    command: str
    pass_criteria: str
    expected: Expected
    # step 7: replanning scenarios
    faults: dict[str, dict[str, Any]] = Field(default_factory=dict)
    script: list[dict[str, Any]] = Field(default_factory=list)
    expected_mission: Optional[ExpectedMission] = None
    reference_replans: list[MissionPlan] = Field(default_factory=list)

    def fleet_config(self) -> FleetConfig:
        fleet = load_fleet(robots=self.fleet)
        for robot, over in self.spec_overrides.items():
            spec = fleet.robot_specs[robot]
            if 'max_carry_trip_m' in over:          # keep the robot's description and the rule in step with it
                old, new = f'{spec.max_carry_trip_m:g} m', f'{over["max_carry_trip_m"]:g} m'
                fleet.robot_capabilities[robot] = fleet.robot_capabilities[robot].replace(old, new)
                fleet.robot_morphology[robot] = fleet.robot_morphology[robot].replace(old, new)
                fleet.task_specific_rules = [r.replace(old, new) if r.startswith(robot) else r
                                             for r in fleet.task_specific_rules]
            for k, v in over.items():
                setattr(spec, k, v)
        return fleet

    def states(self, fleet: FleetConfig) -> dict[str, dict]:
        states = {k: dict(v) for k, v in fleet.robot_states.items()}
        for robot, override in self.state_overrides.items():
            states[robot].update(override)
        return states


def load_scenario(name: str) -> Scenario:
    path = name if os.path.isfile(name) else os.path.join(SCENARIO_DIR, f'{name}.json')
    return Scenario(**json.load(open(path)))


def score(plan: MissionPlan, sc: Scenario, fleet: FleetConfig | None = None) -> list[str]:
    """Why this plan fails the scenario. Empty list = pass."""
    fleet = fleet or sc.fleet_config()
    problems = check_plan(plan, fleet, items=sc.items, states=sc.states(fleet))
    exp = sc.expected
    if plan.task_type not in exp.task_types:
        problems.append(f'task_type {plan.task_type}, expected one of {exp.task_types}')
    for p in exp.must:
        if not any(p.matches(s) for s in plan.steps):
            problems.append(f'missing a step like {p.model_dump(exclude_none=True)}')
    for p in exp.must_not:
        bad = [s.id for s in plan.steps if p.matches(s)]
        if bad:
            problems.append(f'steps {bad} match forbidden {p.model_dump(exclude_none=True)}')
    for rule in exp.order:
        a = next((s for s in plan.steps if rule.before.matches(s)), None)
        b = next((s for s in plan.steps if rule.after.matches(s)), None)
        if a is None or b is None:
            continue  # already reported by `must`
        if not (a.mode == b.mode == 'sequential' and a.id < b.id):
            problems.append(f'step {a.id} {rule.before.model_dump(exclude_none=True)} must come before '
                            f'step {b.id} {rule.after.model_dump(exclude_none=True)} in a sequential plan')
    return problems


def snapshot_for(sc: Scenario, fleet: FleetConfig | None = None):
    """The prompt snapshot at the start of a scenario (no tasks yet, the command is the trigger)."""
    from planner.prompts import Snapshot
    fleet = fleet or sc.fleet_config()
    return Snapshot(time='08:00:00', robot_states=sc.states(fleet), items=sc.items,
                    chat=[], trigger=sc.command, trigger_kind='command')


def score_mission(outcome, sc: Scenario) -> list[str]:
    """Why a mission run (planner/mission.py MissionOutcome) fails the scenario's expected_mission."""
    exp = sc.expected_mission
    if exp is None:
        return ['scenario has no expected_mission']
    problems = []
    if outcome.status != exp.status:
        problems.append(f'mission {outcome.status} ({outcome.reason}), expected {exp.status}')
    if exp.reason_contains and exp.reason_contains not in (outcome.reason or ''):
        problems.append(f'reason {outcome.reason!r} does not mention {exp.reason_contains!r}')
    for item, where in exp.item_at.items():
        if outcome.item_at.get(item) != where:
            problems.append(f'{item} ended at {outcome.item_at.get(item)}, expected {where}')
    for robot, where in exp.robot_place.items():
        if outcome.robot_place.get(robot) != where:
            problems.append(f'{robot} ended at {outcome.robot_place.get(robot)}, expected {where}')
    if not exp.replans_min <= outcome.replans <= exp.replans_max:
        problems.append(f'{outcome.replans} replans, expected {exp.replans_min}-{exp.replans_max}')
    replans = [p for p in outcome.plans[-outcome.replans:]] if outcome.replans else []
    first_replan = next((p.plan for p in replans if p.plan is not None), None)
    for robot in exp.resumed:
        steps = sorted([st for st in (first_replan.steps if first_replan else []) if st.robot == robot],
                       key=lambda st: st.id)
        if not steps or not steps[0].resume:
            problems.append(f'{robot} did not resume its interrupted task in the replan')
    for robot in exp.no_steps_for:
        if any(st.robot == robot for p in replans if p.plan for st in p.plan.steps):
            problems.append(f'{robot} got a step after the trigger')
    filtered = sum(1 for f in outcome.filtered if not f[2])
    if filtered < exp.events_filtered_min:
        problems.append(f'{filtered} events filtered out, expected at least {exp.events_filtered_min}')
    return problems
