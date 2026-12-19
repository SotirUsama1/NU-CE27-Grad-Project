"""Dispatcher (steps 5 and 7): runs checked plans on the robots, one plan at a time.

    independent plan : each robot runs its own steps in order; robots run in parallel
    sequential plan  : step k is sent only after step k-1 reports COMPLETED
    infeasible / no_action : nothing is sent

It keeps the task table (PENDING / IN_PROGRESS / COMPLETED / INTERRUPTED) of the current plan, listens
to status, heartbeat and event messages for the whole mission, and marks a robot OFFLINE when its
heartbeat is silent for HEARTBEAT_TIMEOUT_S (sim time).

A plan run ends early on the first trigger (step 7):
    INTERRUPTED step   (robot failure)                     kind 'event'
    robot OFFLINE      (heartbeat watchdog)                kind 'event'
    relevant event     (relevance filter, planner/relevance.py)  kind 'event'
    interrupt()        (a human command, from the mission runner) kind 'command'
It then stops sending steps, saves the task table AS IT WAS at that moment (the replanner's input: its
IN_PROGRESS rows are the ones the resume rule talks about), sends StopCommand to the robots still
working, and returns. The mission runner (planner/mission.py) replans and calls execute() again.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Callable, Optional

from .config import FleetConfig
from .messages import (HEARTBEAT_TIMEOUT_S, Heartbeat, RobotEvent, StatusUpdate, StopCommand, TaskAssignment)
from .mock_robot import MockRobot, MockWorld
from .prompts import TaskRow
from .relevance import relevance as default_relevance
from .schemas import MissionPlan
from .simclock import VirtualClock

WATCHDOG_PERIOD_S = 0.5
MISSION_TIMEOUT_S = 3600.0
STOP_SETTLE_S = 1.0
STOP_WAIT_S = 900.0        # longest wait for a stopped robot to finish its pick/place (wall s in Gazebo)


@dataclass
class Row:
    step_id: int
    robot: str
    task: str
    mode: str
    skills: list = field(default_factory=list)
    location: Optional[str] = None
    item: Optional[str] = None
    status: str = 'PENDING'
    start: Optional[float] = None
    end: Optional[float] = None
    detail: str = ''

    def as_task_row(self) -> TaskRow:
        return TaskRow(step_id=self.step_id, robot=self.robot, task=self.task, status=self.status)


@dataclass
class MissionResult:
    """The result of running ONE plan (one dispatch)."""
    plan_id: str
    status: str                                   # COMPLETED / INTERRUPTED / NO_ACTION / TIMEOUT
    mission_time_s: float                         # sim time at the end (since the mission started)
    rows: list[Row]
    start_s: float = 0.0
    timeline: list = field(default_factory=list)
    events: list[RobotEvent] = field(default_factory=list)
    trigger: Optional[str] = None                 # what interrupted it
    trigger_kind: Optional[str] = None            # 'event' or 'command'
    trigger_row: Optional[int] = None             # the step that failed, if a step failed
    snapshot: list[Row] = field(default_factory=list)   # task table at the moment of the trigger
    offline: list[str] = field(default_factory=list)
    item_at: dict = field(default_factory=dict)
    held_by: dict = field(default_factory=dict)

    @property
    def busy_s(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for r in self.rows:
            if r.start is not None:
                out[r.robot] = out.get(r.robot, 0.0) + ((r.end if r.end is not None else self.mission_time_s) - r.start)
        return out

    @property
    def parallelism(self) -> float:
        """Robot-seconds of work per second: 1.0 = one robot at a time, 2.0 = two in parallel."""
        span = self.mission_time_s - self.start_s
        return round(sum(self.busy_s.values()) / span, 2) if span > 0 else 0.0

    @property
    def snapshot_rows(self) -> list[TaskRow]:
        return [r.as_task_row() for r in self.snapshot]

    def record(self, run: str = '', scenario: str | None = None, plan_ok: bool | None = None) -> dict:
        return {'type': 'mission', 'run': run, 'scenario': scenario, 'plan_id': self.plan_id,
                'status': self.status, 'mission_time_s': round(self.mission_time_s, 1),
                'steps': len(self.rows), 'completed_steps': sum(r.status == 'COMPLETED' for r in self.rows),
                'busy_s': {k: round(v, 1) for k, v in self.busy_s.items()}, 'parallelism': self.parallelism,
                'trigger': self.trigger, 'offline': self.offline, 'plan_ok': plan_ok}


class Dispatcher:
    def __init__(self, fleet: FleetConfig, clock: VirtualClock, bus: asyncio.Queue, robots: dict[str, MockRobot],
                 heartbeat_timeout: float = HEARTBEAT_TIMEOUT_S, mission_timeout: float = MISSION_TIMEOUT_S,
                 relevance: Callable = default_relevance):
        self.fleet, self.clock, self.bus, self.robots = fleet, clock, bus, robots
        self.heartbeat_timeout, self.mission_timeout = heartbeat_timeout, mission_timeout
        self.relevance = relevance
        self.last_seen: dict[str, float] = {r: 0.0 for r in robots}
        self.offline: list[str] = []
        self.timeline: list = []
        self.events: list[RobotEvent] = []
        self.filtered: list[tuple[float, str, bool, str]] = []     # (t, event text, relevant, why)
        self._helpers: list[asyncio.Task] = []
        self._reset('')

    def _reset(self, plan_id: str) -> None:
        self.plan_id = plan_id
        self.rows: dict[int, Row] = {}
        self.final: dict[int, asyncio.Future] = {}
        self.interrupted: Optional[str] = None
        self.trigger_kind: Optional[str] = None
        self.trigger_row: Optional[int] = None
        self.snapshot: list[Row] = []
        self._stop = asyncio.Event()

    def start(self) -> None:
        if not self._helpers:
            self._helpers = [asyncio.ensure_future(self._listen()), asyncio.ensure_future(self._watchdog())]

    def shutdown(self) -> None:
        for t in self._helpers:
            t.cancel()
        self._helpers = []

    def _note(self, robot: str, step: Optional[int], status: str, detail: str = '') -> None:
        self.timeline.append((round(self.clock.now(), 1), robot, step, status, detail))

    # ---- triggers ------------------------------------------------------------------------------------
    def _trigger(self, reason: str, kind: str, row: Optional[Row] = None) -> None:
        if self.interrupted is not None or not self.rows:
            return
        self.snapshot = [Row(**{**r.__dict__}) for r in self.rows.values()]     # copies, before changes
        if row is not None:                                   # the step that failed shows as INTERRUPTED
            for r in self.snapshot:
                if r.step_id == row.step_id:
                    r.status = 'INTERRUPTED'
        self.interrupted, self.trigger_kind = reason, kind
        self.trigger_row = row.step_id if row else None
        self._stop.set()

    def interrupt(self, reason: str, kind: str = 'command') -> None:
        """Stop the current plan from outside (a human command)."""
        self._note('human' if kind == 'command' else 'system', None, 'INTERRUPT', reason)
        self._trigger(reason, kind)

    # ---- incoming messages ---------------------------------------------------------------------------
    async def _listen(self) -> None:
        while True:
            msg = await self.bus.get()
            if isinstance(msg, Heartbeat):
                self.last_seen[msg.robot] = self.clock.now()
            elif isinstance(msg, RobotEvent):
                self.events.append(msg)
                self._note(msg.robot or msg.source, None, f'EVENT {msg.kind}', msg.text)
                open_steps = [r for r in self.rows.values() if r.status in ('PENDING', 'IN_PROGRESS')]
                relevant, why = self.relevance(msg, open_steps)
                self.filtered.append((round(self.clock.now(), 1), msg.text, relevant, why))
                if relevant and msg.kind not in ('nav_failed', 'no_path', 'stalled', 'item_problem', 'robot_offline'):
                    self._trigger(f'event ({msg.source}): {msg.text}', 'event')
                elif not relevant:
                    self._note(msg.robot or msg.source, None, 'FILTERED', why)
            elif isinstance(msg, StatusUpdate):
                if msg.plan_id != self.plan_id:
                    continue                                  # late message from an earlier plan
                row = self.rows.get(msg.step_id)
                if row is None or row.robot != msg.robot or row.status in ('COMPLETED', 'INTERRUPTED'):
                    continue
                self._note(msg.robot, msg.step_id, msg.status, msg.detail)
                if msg.status == 'IN_PROGRESS':
                    row.status, row.start = 'IN_PROGRESS', self.clock.now()
                elif msg.status in ('COMPLETED', 'INTERRUPTED'):
                    self._finish(row, msg.status, msg.detail)

    def _finish(self, row: Row, status: str, detail: str) -> None:
        if status == 'INTERRUPTED':
            self._trigger(f'step {row.step_id} ({row.robot}): {detail}', 'event', row)
        row.status, row.end, row.detail = status, self.clock.now(), detail
        fut = self.final.get(row.step_id)
        if fut and not fut.done():
            fut.set_result(status)

    async def _watchdog(self) -> None:
        while True:
            await self.clock.sleep(WATCHDOG_PERIOD_S)
            for robot, seen in self.last_seen.items():
                if robot not in self.offline and self.clock.now() - seen > self.heartbeat_timeout:
                    self.offline.append(robot)
                    ev = RobotEvent(source='system', robot=robot, kind='robot_offline', stamp=self.clock.now(),
                                    text=f'{robot}: no heartbeat for {self.clock.now() - seen:.1f} s')
                    self.events.append(ev)
                    self._note(robot, None, 'OFFLINE', ev.text)
                    running = [r for r in self.rows.values() if r.robot == robot and r.status == 'IN_PROGRESS']
                    for row in running:
                        self._finish(row, 'INTERRUPTED', 'robot offline (heartbeat timeout)')
                    if not running and any(r.robot == robot and r.status == 'PENDING' for r in self.rows.values()):
                        self._trigger(f'{robot} went OFFLINE (no heartbeat) with steps still to do', 'event')

    # ---- sending steps -------------------------------------------------------------------------------
    async def _run_step(self, step) -> str:
        if self._stop.is_set():
            return 'SKIPPED'
        if step.robot in self.offline:
            self._finish(self.rows[step.id], 'INTERRUPTED', 'robot offline')
            return 'INTERRUPTED'
        self.final[step.id] = asyncio.get_running_loop().create_future()
        self._note(step.robot, step.id, 'SENT', step.task + (' [resume]' if step.resume else ''))
        await self.robots[step.robot].deliver(TaskAssignment(
            plan_id=self.plan_id, step_id=step.id, robot=step.robot, task=step.task, skills=step.skills,
            location=step.location, item=step.item, resume=step.resume, stamp=self.clock.now()))
        return await self.final[step.id]

    async def _chain(self, steps) -> None:
        for step in steps:
            if await self._run_step(step) != 'COMPLETED':
                return

    async def execute(self, plan: MissionPlan, plan_id: str) -> MissionResult:
        self.start()
        self._reset(plan_id)
        start = self.clock.now()
        self.rows = {s.id: Row(s.id, s.robot, s.task, s.mode, list(s.skills), s.location, s.item)
                     for s in plan.steps}
        if plan.task_type in ('infeasible', 'no_action'):
            return self._result(plan_id, 'NO_ACTION', start)
        if plan.task_type == 'sequential':
            work = self._chain(sorted(plan.steps, key=lambda s: s.id))
        else:
            per_robot: dict[str, list] = {}
            for s in sorted(plan.steps, key=lambda s: s.id):
                per_robot.setdefault(s.robot, []).append(s)
            work = asyncio.gather(*(self._chain(steps) for steps in per_robot.values()))
        work_task = asyncio.ensure_future(work)
        stop_task = asyncio.ensure_future(self._stop.wait())
        timeout_task = asyncio.ensure_future(self.clock.sleep(self.mission_timeout))
        await asyncio.wait({work_task, stop_task, timeout_task}, return_when=asyncio.FIRST_COMPLETED)
        status = 'COMPLETED'
        if self.interrupted:
            status = 'INTERRUPTED'
            for row in self.rows.values():                       # stop robots that are still working
                if row.status == 'IN_PROGRESS' and row.robot not in self.offline:
                    await self.robots[row.robot].deliver(StopCommand(robot=row.robot, reason='replanning',
                                                                     stamp=self.clock.now()))
                    self._note(row.robot, row.step_id, 'STOP SENT')
            await self.clock.sleep(STOP_SETTLE_S)               # let them report
            # a robot in the middle of a pick or place finishes it first (Gazebo 2026-12-19: a STOP 39 s into
            # mir1's put-down dropped box_d_006); wait until every stopped robot has reported, up to STOP_WAIT_S
            waited = 0.0
            while (any(r.status == 'IN_PROGRESS' and r.robot not in self.offline for r in self.rows.values())
                   and waited < STOP_WAIT_S):
                await self.clock.sleep(1.0)
                waited += 1.0
        elif not work_task.done():
            status = 'TIMEOUT'
        for t in (work_task, stop_task, timeout_task):
            t.cancel()
        return self._result(plan_id, status, start)

    def _result(self, plan_id: str, status: str, start: float) -> MissionResult:
        world = next(iter(self.robots.values())).world if self.robots else None
        return MissionResult(plan_id=plan_id, status=status, mission_time_s=self.clock.now(), start_s=start,
                             rows=list(self.rows.values()), timeline=list(self.timeline), events=list(self.events),
                             trigger=self.interrupted, trigger_kind=self.trigger_kind, trigger_row=self.trigger_row,
                             snapshot=self.snapshot, offline=list(self.offline),
                             item_at=dict(world.item_at) if world else {},
                             held_by={k: v for k, v in world.held_by.items() if v} if world else {})


async def _run(fleet, plan, items, states, faults, pace, plan_id) -> MissionResult:
    clock = VirtualClock(pace=pace)
    bus: asyncio.Queue = asyncio.Queue()
    world = MockWorld.create(fleet, items, states)
    robots = {r: MockRobot(r, fleet.robot_specs[r], world, clock, bus, dict((faults or {}).get(r) or {}))
              for r in fleet.robot_names}
    for robot in robots.values():
        robot.start()
    dispatcher = Dispatcher(fleet, clock, bus, robots)
    done = asyncio.Event()

    async def go():
        try:
            return await dispatcher.execute(plan, plan_id)
        finally:
            done.set()
    try:
        result, _ = await asyncio.gather(go(), clock.run(done))
    finally:
        dispatcher.shutdown()
        for robot in robots.values():
            robot.shutdown()
    return result


def run_plan(fleet: FleetConfig, plan: MissionPlan, items: dict, states: dict, faults: dict | None = None,
             pace: float = 0.0, plan_id: str = 'p1') -> MissionResult:
    """Run ONE plan on mock robots (virtual sim time), no replanning. faults: {robot: {...}}, see mock_robot.py."""
    return asyncio.run(_run(fleet, plan, items, states, faults, pace, plan_id))
