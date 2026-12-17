"""Mock robots for step 5: they behave like the devvv robots, without ROS or Gazebo.

A MockRobot receives TaskAssignment / StopCommand messages, turns the step into function calls with the
robot brain, "does" them on the virtual clock, and reports StatusUpdate, Heartbeat and RobotEvent
messages on the bus, the same messages that will go over ROS 2 topics in step 9. Every message is sent
as JSON and parsed back, so nothing works here that could not go over a String topic.

Timing model, fitted to the Gazebo handoff test of 2026-12-07 (sim time):
    drive      15 s + straight-line distance / 0.3 m/s   (husky1 18.5 m: 77 s model vs 75.5 s measured)
               half speed while a box hangs behind (jackal1 5.8 m: 54 s vs 60.7 s)
    shelf pick 70 s (65-80 s measured)   floor pick 35 s (31 s)   place 28 s (17-35 s)
Rules: the same as warehouse_gripper pick.py and check_plan (payload, easy shelf boxes per level,
tall boxes, one box at a time, jackal1 45 m per trip with a box), plus: two robots cannot stand on one
place (the Gazebo test, 2026-11-30).

Faults for tests and the replanning scenarios (step 7), per robot:
    {'offline_at': 60}      at sim t = 60 s: no more heartbeats, the robot freezes (scenario 5C)
    {'stuck_on_step': 3}    its drive in step 3 fails half-way: ABORTED, Nav2 gave up (scenario 5B)
    {'no_path_to': 'x'}     driving to place x fails at once: no valid path (scenario 5B)
    {'recover_on_step': 2}  its drive in step 2 meets an obstacle, Nav2 recovers by itself: a
                            nav_recovered event and RECOVERY_S more, then it carries on (scenario 5A)
stuck_on_step and recover_on_step fire once (the first plan's step with that id), so a replanned
mission does not fail again at the same step number.
A robot stopped while driving ends up at the nearer of its start and its goal (it has to be somewhere
with a name, for the next plan).
"""
from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass, field
from typing import Optional

from .config import FleetConfig, RobotSpec
from .messages import (HEARTBEAT_PERIOD_S, Heartbeat, Pose2D, RobotEvent, StatusUpdate, StopCommand,
                       TaskAssignment, parse_message)
from .robot_brain import BrainError, rule_program
from .simclock import VirtualClock

DRIVE_BASE_S = 15.0
DRIVE_SPEED_MPS = 0.3
CARRY_BEHIND_SLOWDOWN = 2.0
PICK_SHELF_S = 70.0
PICK_FLOOR_S = 35.0
PLACE_S = 28.0
RECOVERY_S = 20.0        # a local Nav2 recovery (back up, clear costmap, re-plan)
REFUSE_S = 3.0           # navigator refusing a too-long carry trip (TOO_FAR_WHILE_CARRYING: 2.8 s measured)


class ActionFailed(Exception):
    def __init__(self, code: str, detail: str, event_kind: str = 'other'):
        super().__init__(f'{code}: {detail}')
        self.code, self.detail, self.event_kind = code, detail, event_kind


@dataclass
class MockWorld:
    """Where every robot and box is. Shared by all mock robots of one mission."""
    fleet: FleetConfig
    items: dict[str, dict]
    robot_place: dict[str, Optional[str]]                   # None while driving
    item_at: dict[str, Optional[str]] = field(default_factory=dict)
    item_on_floor: set[str] = field(default_factory=set)
    held_by: dict[str, Optional[str]] = field(default_factory=dict)

    @classmethod
    def create(cls, fleet: FleetConfig, items: dict[str, dict], states: dict[str, dict]) -> 'MockWorld':
        w = cls(fleet=fleet, items=items, robot_place={r: st.get('location') for r, st in states.items()})
        for name, it in items.items():
            if it.get('on'):
                w.held_by[name] = it['on']
                w.item_at[name] = None
            elif it.get('spawn_at'):
                w.item_at[name] = it['spawn_at']
                w.item_on_floor.add(name)
            else:
                w.item_at[name] = it.get('pick_location')
                if not it.get('rack'):
                    w.item_on_floor.add(name)
        return w

    def distance(self, a: Optional[str], b: str) -> float:
        pa, pb = self.fleet.locations.get(a), self.fleet.locations.get(b)
        if pa is None or pb is None:
            return 0.0
        return math.hypot(pa['x'] - pb['x'], pa['y'] - pb['y'])

    def holding(self, robot: str) -> Optional[str]:
        return next((i for i, r in self.held_by.items() if r == robot), None)


class MockRobot:
    def __init__(self, name: str, spec: RobotSpec, world: MockWorld, clock: VirtualClock,
                 bus: asyncio.Queue, fault: dict | None = None):
        self.name, self.spec, self.world, self.clock, self.bus = name, spec, world, clock, bus
        self.fault = fault or {}
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.offline = False
        self.current: Optional[asyncio.Task] = None
        self.current_task: Optional[TaskAssignment] = None
        self._tasks: list[asyncio.Task] = []

    # ---- messages ---------------------------------------------------------------------------------
    async def send(self, msg) -> None:
        if not self.offline:
            await self.bus.put(parse_message(msg.model_dump_json()))     # as it would go over ROS

    async def deliver(self, msg) -> None:
        await self.inbox.put(parse_message(msg.model_dump_json()))

    # ---- life cycle -------------------------------------------------------------------------------
    def start(self) -> None:
        self._tasks = [asyncio.ensure_future(self._heartbeats()), asyncio.ensure_future(self._listen())]
        if 'offline_at' in self.fault:
            self._tasks.append(asyncio.ensure_future(self._go_offline(self.fault['offline_at'])))

    def shutdown(self) -> None:
        for t in self._tasks + ([self.current] if self.current else []):
            t.cancel()

    async def _go_offline(self, at: float) -> None:
        await self.clock.sleep(at - self.clock.now())
        self.offline = True                     # no heartbeats, no status; the current action never ends
        if self.current:
            self.current.cancel()

    async def _heartbeats(self) -> None:
        while True:
            place = self.world.robot_place.get(self.name)
            loc = self.world.fleet.locations.get(place) if place else None
            await self.send(Heartbeat(robot=self.name, stamp=self.clock.now(), location=place,
                                      pose=Pose2D(x=loc['x'], y=loc['y'], yaw=loc.get('yaw', 0.0)) if loc else None,
                                      carrying=[i for i in [self.world.holding(self.name)] if i],
                                      mobility_state='moving' if place is None else 'idle'))
            await self.clock.sleep(HEARTBEAT_PERIOD_S)

    async def _listen(self) -> None:
        while True:
            msg = await self.inbox.get()
            if self.offline:
                continue
            if isinstance(msg, StopCommand):
                if self.current and not self.current.done():
                    self.current.cancel()
            elif isinstance(msg, TaskAssignment):
                self.current_task = msg
                self.current = asyncio.ensure_future(self._do(msg))

    # ---- one task ---------------------------------------------------------------------------------
    async def _do(self, task: TaskAssignment) -> None:
        status = lambda st, detail='': StatusUpdate(robot=self.name, plan_id=task.plan_id, step_id=task.step_id,
                                                    status=st, detail=detail, stamp=self.clock.now())
        await self.send(status('IN_PROGRESS'))
        try:
            program = rule_program(task, self.world.fleet)
            for call in program.calls:
                if call.fn == 'navigate_to':
                    await self._navigate(call.args['location'], task)
                elif call.fn == 'pick':
                    await self._pick(call.args['item'])
                elif call.fn == 'place':
                    await self._place(call.args['item'])
        except asyncio.CancelledError:
            if not self.offline:                                   # stopped by the dispatcher
                await self.send(status('INTERRUPTED', 'STOPPED: stop command'))
            raise
        except BrainError as e:
            await self.send(status('INTERRUPTED', f'BRAIN: {e}'))
            return
        except ActionFailed as e:
            await self.send(RobotEvent(source='robot', robot=self.name, kind=e.event_kind, text=str(e),
                                       location=task.location, stamp=self.clock.now()))
            await self.send(status('INTERRUPTED', str(e)))
            return
        except Exception as e:                                     # a bug must never hang the mission
            await self.send(status('INTERRUPTED', f'INTERNAL: {type(e).__name__}: {e}'))
            return
        await self.send(status('COMPLETED'))

    async def _navigate(self, target: str, task: TaskAssignment) -> None:
        here = self.world.robot_place.get(self.name)
        if target == here:
            return
        held = self.world.holding(self.name)
        dist = self.world.distance(here, target)
        if held and self.spec.max_carry_trip_m is not None and dist > self.spec.max_carry_trip_m:
            await self.clock.sleep(REFUSE_S)
            raise ActionFailed('TOO_FAR_WHILE_CARRYING',
                               f'{dist:.1f} m to {target} with {held}; limit {self.spec.max_carry_trip_m:g} m',
                               'nav_failed')
        if self.fault.get('no_path_to') == target:
            await self.clock.sleep(2.0)
            raise ActionFailed('ABORTED', f'Planning algorithm failed to generate a valid path to {target}',
                               'no_path')
        speed = DRIVE_SPEED_MPS / (CARRY_BEHIND_SLOWDOWN if held and self.spec.max_carry_trip_m else 1.0)
        duration = DRIVE_BASE_S + dist / speed
        self.world.robot_place[self.name] = None                    # on the way
        started = self.clock.now()
        try:
            if self.fault.get('stuck_on_step') == task.step_id:
                del self.fault['stuck_on_step']
                await self.clock.sleep(duration / 2)
                self.world.robot_place[self.name] = here             # Nav2 gave up near where it started
                raise ActionFailed('ABORTED', f'Failed to make progress on the way to {target} '
                                   f'(Nav2 recoveries used up)', 'nav_failed')
            if self.fault.get('recover_on_step') == task.step_id:
                del self.fault['recover_on_step']
                await self.clock.sleep(duration / 2)
                await self.send(RobotEvent(source='robot', robot=self.name, kind='nav_recovered',
                                           location=target, stamp=self.clock.now(),
                                           text=f'obstacle on the way to {target}; Nav2 recovered locally (backup, re-plan)'))
                await self.clock.sleep(RECOVERY_S + duration / 2)
            else:
                await self.clock.sleep(duration)
        except asyncio.CancelledError:                                # stopped on the way
            done = (self.clock.now() - started) / duration if duration else 1.0
            self.world.robot_place[self.name] = target if done >= 0.5 else here
            raise
        other = next((r for r, p in self.world.robot_place.items() if r != self.name and p == target), None)
        if other:
            self.world.robot_place[self.name] = here                 # gave up near the start
            raise ActionFailed('BLOCKED', f'{target} is occupied by {other}', 'nav_failed')
        self.world.robot_place[self.name] = target

    async def _pick(self, item: str) -> None:
        w, it, here = self.world, self.world.items.get(item), self.world.robot_place.get(self.name)
        if it is None:
            raise ActionFailed('NO_BOX', f'unknown box {item}', 'item_problem')
        if w.holding(self.name):
            raise ActionFailed('HOLDING', f'already holds {w.holding(self.name)}', 'item_problem')
        if w.held_by.get(item) or w.item_at.get(item) != here:
            raise ActionFailed('NO_BOX', f'{item} is not at {here}', 'item_problem')
        if it['mass_kg'] > self.spec.payload_kg:
            raise ActionFailed('TOO_HEAVY', f'{item} {it["mass_kg"]} kg > {self.spec.payload_kg:g} kg', 'item_problem')
        if it.get('tall') and not self.spec.can_lift_tall:
            raise ActionFailed('TOO_HEAVY', f'{item} is a tall box (UR10e only)', 'item_problem')
        on_shelf = item not in w.item_on_floor and it.get('rack')
        if on_shelf and (it.get('tall') or self.spec.shelf_group not in it.get('easy_for', [])):
            raise ActionFailed('NOT_REACHABLE', f'{item} on {it["rack"]} level {it.get("level")}', 'item_problem')
        await self.clock.sleep(PICK_SHELF_S if on_shelf else PICK_FLOOR_S)
        w.held_by[item] = self.name
        w.item_at[item] = None

    async def _place(self, item: str) -> None:
        w = self.world
        if w.held_by.get(item) != self.name:
            raise ActionFailed('NOT_HOLDING', f'{self.name} does not hold {item}', 'item_problem')
        await self.clock.sleep(PLACE_S)
        w.held_by[item] = None
        w.item_at[item] = w.robot_place.get(self.name)
        w.item_on_floor.add(item)
