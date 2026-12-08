"""Dispatcher (step 5): runs a checked plan on the robots.

    independent plan : each robot runs its own steps in order; robots run in parallel
    sequential plan  : step k is sent only after step k-1 reports COMPLETED
    infeasible / no_action : nothing is sent

It keeps the task table (PENDING / IN_PROGRESS / COMPLETED / INTERRUPTED), listens to status, heartbeat
and event messages, and marks a robot OFFLINE when its heartbeat is silent for HEARTBEAT_TIMEOUT_S (sim
time). On the first INTERRUPTED step (robot failure, or robot offline) it stops sending new steps, saves
the task table AS IT WAS at that moment (the replanner's input in step 7: IN_PROGRESS rows there are
the ones the resume rule talks about), sends StopCommand to the robots that are still working, and
returns. Replanning itself is step 7.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Optional

from .config import FleetConfig
from .messages import (HEARTBEAT_TIMEOUT_S, Heartbeat, RobotEvent, StatusUpdate, StopCommand, TaskAssignment)
from .mock_robot import MockRobot, MockWorld
from .prompts import TaskRow
from .schemas import MissionPlan
from .simclock import VirtualClock

WATCHDOG_PERIOD_S = 0.5
MISSION_TIMEOUT_S = 3600.0


@dataclass
class Row:
    step_id: int
    robot: str
    task: str
    mode: str
    status: str = 'PENDING'
    start: Optional[float] = None
    end: Optional[float] = None
    detail: str = ''

    def as_task_row(self) -> TaskRow:
        return TaskRow(step_id=self.step_id, robot=self.robot, task=self.task, status=self.status)


@dataclass
class MissionResult:
    plan_id: str
    status: str                                   # COMPLETED / INTERRUPTED / NO_ACTION / TIMEOUT
    mission_time_s: float
    rows: list[Row]
    timeline: list[tuple[float, str, Optional[int], str, str]] = field(default_factory=list)
    events: list[RobotEvent] = field(default_factory=list)
    trigger: Optional[str] = None                 # what interrupted the mission
    snapshot: list[TaskRow] = field(default_factory=list)   # task table at the moment of the interruption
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
        """Robot-seconds of work per second of mission: 1.0 = one robot at a time, 2.0 = two in parallel."""
        return round(sum(self.busy_s.values()) / self.mission_time_s, 2) if self.mission_time_s else 0.0

    def record(self, run: str = '', scenario: str | None = None, plan_ok: bool | None = None) -> dict:
        return {'type': 'mission', 'run': run, 'scenario': scenario, 'plan_id': self.plan_id,
                'status': self.status, 'mission_time_s': round(self.mission_time_s, 1),
                'steps': len(self.rows), 'completed_steps': sum(r.status == 'COMPLETED' for r in self.rows),
                'busy_s': {k: round(v, 1) for k, v in self.busy_s.items()}, 'parallelism': self.parallelism,
                'trigger': self.trigger, 'offline': self.offline, 'plan_ok': plan_ok}


class Dispatcher:
    def __init__(self, fleet: FleetConfig, clock: VirtualClock, bus: asyncio.Queue, robots: dict[str, MockRobot],
                 heartbeat_timeout: float = HEARTBEAT_TIMEOUT_S, mission_timeout: float = MISSION_TIMEOUT_S):
        self.fleet, self.clock, self.bus, self.robots = fleet, clock, bus, robots
        self.heartbeat_timeout, self.mission_timeout = heartbeat_timeout, mission_timeout
        self.rows: dict[int, Row] = {}
        self.final: dict[int, asyncio.Future] = {}
        self.last_seen: dict[str, float] = {r: 0.0 for r in robots}
        self.offline: list[str] = []
        self.timeline: list = []
        self.events: list[RobotEvent] = []
        self.interrupted: Optional[str] = None
        self.snapshot: list[TaskRow] = []
        self._stop = asyncio.Event()

    def _note(self, robot: str, step: Optional[int], status: str, detail: str = '') -> None:
        self.timeline.append((round(self.clock.now(), 1), robot, step, status, detail))

    # ---- incoming messages --------------------------------------------------------------------------
    async def _listen(self) -> None:
        while True:
            msg = await self.bus.get()
            if isinstance(msg, Heartbeat):
                self.last_seen[msg.robot] = self.clock.now()
            elif isinstance(msg, RobotEvent):
                self.events.append(msg)
                self._note(msg.robot or msg.source, None, f'EVENT {msg.kind}', msg.text)
            elif isinstance(msg, StatusUpdate):
                row = self.rows.get(msg.step_id)
                if row is None or row.robot != msg.robot or row.status in ('COMPLETED', 'INTERRUPTED'):
                    continue
                self._note(msg.robot, msg.step_id, msg.status, msg.detail)
                if msg.status == 'IN_PROGRESS':
                    row.status, row.start = 'IN_PROGRESS', self.clock.now()
                elif msg.status in ('COMPLETED', 'INTERRUPTED'):
                    self._finish(row, msg.status, msg.detail)

    def _finish(self, row: Row, status: str, detail: str) -> None:
        if status == 'INTERRUPTED' and self.interrupted is None:
            self.snapshot = [r.as_task_row() for r in self.rows.values()]     # before this row changes
            self.interrupted = f'step {row.step_id} ({row.robot}): {detail}'
            self._stop.set()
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
                    for row in self.rows.values():
                        if row.robot == robot and row.status == 'IN_PROGRESS':
                            self._finish(row, 'INTERRUPTED', 'robot offline (heartbeat timeout)')

    # ---- sending steps ------------------------------------------------------------------------------
    async def _run_step(self, plan_id: str, step) -> str:
        if self._stop.is_set():
            return 'SKIPPED'
        if step.robot in self.offline:
            self._finish(self.rows[step.id], 'INTERRUPTED', 'robot offline')
            return 'INTERRUPTED'
        self.final[step.id] = asyncio.get_running_loop().create_future()
        self._note(step.robot, step.id, 'SENT', step.task)
        await self.robots[step.robot].deliver(TaskAssignment(
            plan_id=plan_id, step_id=step.id, robot=step.robot, task=step.task, skills=step.skills,
            location=step.location, item=step.item, resume=step.resume, stamp=self.clock.now()))
        return await self.final[step.id]

    async def _chain(self, plan_id: str, steps) -> None:
        for step in steps:
            if await self._run_step(plan_id, step) != 'COMPLETED':
                return

    async def execute(self, plan: MissionPlan, plan_id: str) -> MissionResult:
        self.rows = {s.id: Row(s.id, s.robot, s.task, s.mode) for s in plan.steps}
        if plan.task_type in ('infeasible', 'no_action'):
            return self._result(plan_id, 'NO_ACTION')
        helpers = [asyncio.ensure_future(self._listen()), asyncio.ensure_future(self._watchdog())]
        if plan.task_type == 'sequential':
            work = self._chain(plan_id, sorted(plan.steps, key=lambda s: s.id))
        else:
            per_robot: dict[str, list] = {}
            for s in sorted(plan.steps, key=lambda s: s.id):
                per_robot.setdefault(s.robot, []).append(s)
            work = asyncio.gather(*(self._chain(plan_id, steps) for steps in per_robot.values()))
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
            await self.clock.sleep(1.0)                          # let them report
        elif not work_task.done():
            status = 'TIMEOUT'
        for t in (work_task, stop_task, timeout_task, *helpers):
            t.cancel()
        return self._result(plan_id, status)

    def _result(self, plan_id: str, status: str) -> MissionResult:
        world = next(iter(self.robots.values())).world if self.robots else None
        return MissionResult(plan_id=plan_id, status=status, mission_time_s=self.clock.now(),
                             rows=list(self.rows.values()), timeline=self.timeline, events=self.events,
                             trigger=self.interrupted, snapshot=self.snapshot, offline=self.offline,
                             item_at=dict(world.item_at) if world else {},
                             held_by={k: v for k, v in world.held_by.items() if v} if world else {})


async def _run(fleet, plan, items, states, faults, pace, plan_id) -> MissionResult:
    clock = VirtualClock(pace=pace)
    bus: asyncio.Queue = asyncio.Queue()
    world = MockWorld.create(fleet, items, states)
    robots = {r: MockRobot(r, fleet.robot_specs[r], world, clock, bus, (faults or {}).get(r))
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
        for robot in robots.values():
            robot.shutdown()
    return result


def run_plan(fleet: FleetConfig, plan: MissionPlan, items: dict, states: dict, faults: dict | None = None,
             pace: float = 0.0, plan_id: str = 'p1') -> MissionResult:
    """Run one plan on mock robots (virtual sim time). faults: {robot: {...}} as in mock_robot.py."""
    return asyncio.run(_run(fleet, plan, items, states, faults, pace, plan_id))
