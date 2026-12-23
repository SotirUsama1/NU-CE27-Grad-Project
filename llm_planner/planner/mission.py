"""Mission runner (step 7): plan -> dispatch -> trigger -> replan -> dispatch ... until done.

    command -> TaskManager plan -> Dispatcher.execute
                                        |
          COMPLETED  -> mission COMPLETED
          trigger    -> robots stopped, task table saved (dispatcher)
                        -> current world (robots: place, box held, online; boxes: where they are now)
                        -> TaskManager.plan(trigger, kind='event' | 'command', task table, events)
                           checked by check_plan (replayed from the current world) + check_replan (resume rule)
                        -> the robots wait while the LLM answers (its time is added as sim time)
                        -> infeasible  -> mission FAILED (with the reason)
                           no_action   -> continue the interrupted plan (IN_PROGRESS resumed, PENDING kept)
                           a plan      -> execute it
          at most MAX_REPLANS replans, then FAILED

The four replanning triggers (GP I report, CoMuRoS): INTERRUPTED step, relevant event (after the code
filter in relevance.py), heartbeat timeout (robot OFFLINE), human command. A script can inject timed
human commands and camera events: [{"t": 120, "kind": "human", "text": "..."},
{"t": 40, "kind": "camera", "event": "obstacle_seen", "text": "...", "location": "..."}].
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Optional

from .config import FleetConfig, check_replan
from .dispatcher import Dispatcher, MissionResult, Row
from .messages import RobotEvent
from .mock_robot import MockRobot, MockWorld
from .schemas import MissionPlan
from .simclock import VirtualClock
from .task_manager import PlanResult, TaskManager

MAX_REPLANS = 3


@dataclass
class MissionOutcome:
    status: str                                   # COMPLETED / FAILED / TIMEOUT
    reason: str = ''
    plans: list[PlanResult] = field(default_factory=list)     # LLM plans: initial (if any) + replans
    runs: list[MissionResult] = field(default_factory=list)   # one per dispatched plan
    replans: int = 0
    replan_triggers: list[str] = field(default_factory=list)
    replan_llm_s: list[float] = field(default_factory=list)    # LLM time per replan (planning latency)
    replan_wait_s: list[float] = field(default_factory=list)   # rate-limit waits per replan
    mission_time_s: float = 0.0
    item_at: dict = field(default_factory=dict)
    held_by: dict = field(default_factory=dict)
    robot_place: dict = field(default_factory=dict)
    offline: list[str] = field(default_factory=list)
    filtered: list = field(default_factory=list)              # (t, event, relevant, why)
    timeline: list = field(default_factory=list)
    calls: list = field(default_factory=list)          # step 9: every Gazebo script call and its JSON result

    @property
    def events_filtered_out(self) -> int:
        return sum(1 for f in self.filtered if not f[2])

    def record(self, run: str = '', scenario: str | None = None, source: str = '', faults=None) -> dict:
        return {'type': 'mission', 'run': run, 'scenario': scenario, 'status': self.status, 'reason': self.reason,
                'mission_time_s': round(self.mission_time_s, 1), 'replans': self.replans,
                'replan_triggers': self.replan_triggers, 'replan_llm_s': [round(x, 2) for x in self.replan_llm_s],
                'replan_wait_s': [round(x, 1) for x in self.replan_wait_s],
                'replan_first_ok': [p.first_outcome == 'ok' for p in self.plans[1:]] if self.plans else [],
                'events_filtered_out': self.events_filtered_out,
                'events_relevant': sum(1 for f in self.filtered if f[2]),
                'steps': sum(len(r.rows) for r in self.runs),
                'completed_steps': sum(sum(x.status == 'COMPLETED' for x in r.rows) for r in self.runs),
                'parallelism': self.runs[0].parallelism if len(self.runs) == 1 else None,
                'item_at': self.item_at, 'offline': self.offline, 'source': source, 'faults': faults or {},
                **({'calls': self.calls} if self.calls else {})}


def world_items(world: MockWorld, items: dict[str, dict]) -> dict[str, dict]:
    """The mission's boxes as they are NOW (held by a robot, or on the floor where they were put down)."""
    out = {}
    for name, it in items.items():
        d = {k: v for k, v in it.items() if k not in ('on', 'spawn_at')}
        holder = world.held_by.get(name)
        if holder:
            d['on'] = holder
        elif name in world.item_on_floor and world.item_at.get(name):
            d['spawn_at'] = world.item_at[name]
        out[name] = d
    return out


def world_states(world: MockWorld, base: dict[str, dict], offline: list[str]) -> dict[str, dict]:
    out = {}
    for robot, st in base.items():
        held = world.holding(robot)
        out[robot] = {**st, 'location': world.robot_place.get(robot) or st.get('location'),
                      'mobility_state': 'stopped', 'carry_state': f'holding {held}' if held else 'empty',
                      'online': robot not in offline and st.get('online', True)}   # --robots: not launched = offline
    return out


def continuation(result: MissionResult, plan: MissionPlan) -> MissionPlan:
    """After a no_action answer: the interrupted plan's open steps, IN_PROGRESS ones resumed."""
    status = {r.step_id: r.status for r in result.snapshot}
    keep = [s for s in sorted(plan.steps, key=lambda s: s.id) if status.get(s.id) in ('IN_PROGRESS', 'PENDING')]
    steps = []
    for i, s in enumerate(keep, 1):
        steps.append(s.model_copy(update={'id': i, 'resume': status.get(s.id) == 'IN_PROGRESS'}))
    if not steps:
        return MissionPlan(task_type='no_action', note='nothing left to do')
    robots = sorted({s.robot for s in steps})
    seq = plan.task_type == 'sequential'
    return MissionPlan(task_type=plan.task_type, steps=steps,
                       multirobot_list=robots if seq else [], singlerobot_list=[] if seq else robots)


BAN_AFTER_FAILURES = 2      # first Gazebo mission on Hetro-World (2026-12-18): the LLM gave mir1 the same
                            # unreachable shelf 4 times (80 min) while husky1 stood idle


def check_banned(plan: MissionPlan, banned: dict) -> list[str]:
    """No step for a robot at a place where its task failed BAN_AFTER_FAILURES times."""
    errors = []
    for s in plan.steps:
        n = banned.get((s.robot, s.location))
        if n:
            errors.append(f'step {s.id} ({s.robot}): {s.robot} already failed at {s.location}; give that work to '
                          f'another capable robot or another place, or answer infeasible')
    return errors


async def run_mission_async(fleet: FleetConfig, tm: Optional[TaskManager], command: str, items: dict,
                            states: dict, faults: dict | None = None, script: list | None = None,
                            initial_plan: MissionPlan | None = None, max_replans: int = MAX_REPLANS,
                            pace: float = 0.0, extra_rules: list | None = None, clock=None,
                            make_robot=None, mission_timeout: float | None = None,
                            on_plan=None, before_replan=None, inbox=None, on_start=None) -> MissionOutcome:
    """clock / make_robot: step 9 passes a RealClock and GazeboRobots (planner/gazebo_robot.py). With a real
    clock the LLM call runs in a thread (heartbeats go on) and its time is already real, so it is not added."""
    real_time = clock is not None
    clock = clock or VirtualClock(pace=pace)
    bus: asyncio.Queue = asyncio.Queue()
    world = MockWorld.create(fleet, items, states)
    make_robot = make_robot or (lambda r, spec, world, clock, bus, fault: MockRobot(r, spec, world, clock, bus, fault))
    robots = {r: make_robot(r, fleet.robot_specs[r], world, clock, bus, dict((faults or {}).get(r) or {}))
              for r in fleet.robot_names}
    dispatcher = Dispatcher(fleet, clock, bus, robots,
                            **({'mission_timeout': mission_timeout} if mission_timeout else {}))
    out = MissionOutcome(status='FAILED')
    if on_start:                                     # the web console watches the live rows and the world
        on_start(dispatcher, world, clock)
    done = asyncio.Event()
    humans: list[str] = []

    async def inject(entry: dict) -> None:
        await clock.sleep(entry['t'])
        if done.is_set():
            return
        if entry['kind'] == 'human':
            humans.append(entry['text'])
            dispatcher.interrupt(f"human: {entry['text']}", 'command')
        else:
            await bus.put(RobotEvent(source='camera', kind=entry.get('event', 'obstacle_seen'), text=entry['text'],
                                     location=entry.get('location'), robot=entry.get('robot'), stamp=clock.now()))

    async def listen() -> None:                      # live human messages (the operator console)
        while not done.is_set():
            text = await inbox.get()
            if done.is_set() or not text:
                return
            humans.append(text)
            dispatcher.interrupt(f'human: {text}', 'command')

    async def mission() -> None:
        try:
            if initial_plan is not None:
                plan, plan_id = initial_plan, 'reference'
                if tm is not None:                       # the replanner must still see the mission's command
                    from .prompts import ChatLine
                    from .task_manager import PlanResult as _PR, summarize
                    tm.chat.append(ChatLine(time='0 s (sim)', sender='human', text=command))
                    tm.chat.append(ChatLine(time='0 s (sim)', sender='task_manager', text=summarize(
                        _PR(plan_id='reference', ok=True, plan=plan))))
            else:
                res = tm.plan(command, items=items, states=states)
                out.plans.append(res)
                if not res.ok:
                    out.reason = 'no valid initial plan'
                    return
                plan, plan_id = res.plan, res.plan_id
                if on_plan:
                    on_plan('plan', res)
            for robot in robots.values():
                robot.start()
            dispatcher.start()
            injectors = [asyncio.ensure_future(inject(e)) for e in (script or [])]
            if inbox is not None:
                injectors.append(asyncio.ensure_future(listen()))
            event_mark = 0
            failures: dict[tuple[str, str], int] = {}      # (robot, place) -> failed tasks there
            while True:
                result = await dispatcher.execute(plan, plan_id)
                out.runs.append(result)
                if result.status == 'COMPLETED':
                    out.status = 'COMPLETED'
                    break
                if result.status == 'NO_ACTION':
                    if plan.task_type == 'infeasible':
                        out.reason = f'infeasible: {plan.infeasible_reason}'
                    else:
                        out.status, out.reason = 'COMPLETED', 'nothing (left) to do'
                    break
                if result.status == 'TIMEOUT':
                    out.status, out.reason = 'TIMEOUT', 'mission timeout'
                    break
                # ---- INTERRUPTED: replan ----
                if out.replans >= max_replans:
                    out.reason = f'still failing after {max_replans} replans'
                    break
                if tm is None:
                    out.reason = f'interrupted ({result.trigger}) and no LLM to replan'
                    break
                if result.trigger_kind == 'command' and humans:
                    trigger, kind = humans.pop(0), 'command'
                else:
                    trigger, kind = result.trigger, 'event'
                new_events = dispatcher.events[event_mark:]
                events = [e.text for e in new_events]
                event_mark = len(dispatcher.events)
                if before_replan is not None:
                    events += await before_replan(world)
                failed = next((r for r in result.rows if r.step_id == result.trigger_row), None)
                if kind == 'event' and failed is not None and failed.location:
                    key = (failed.robot, failed.location)
                    last = next((e for e in reversed(new_events) if e.robot == failed.robot), None)
                    # a failed pick or place is not tried again by the same robot at the same place: the arm
                    # gives the same answer from the same spot (Gazebo 2026-12-19: "place at packing_station_1"
                    # failed twice the same way); a failed drive gets one more try (stalls are often chance)
                    # ... but only when another online robot could take over: with jackal1 alone, banning it from
                    # conveyor_south after one failed place left no valid plan (Gazebo 2026-12-20); it gets one
                    # more try, like a drive
                    online = world_states(world, states, dispatcher.offline)
                    others = [r for r in fleet.robot_names if r != failed.robot and online[r].get('online', True)]
                    failures[key] = failures.get(key, 0) + (
                        BAN_AFTER_FAILURES if last is not None and last.kind == 'item_problem' and others else 1)
                banned = {k: n for k, n in failures.items() if n >= BAN_AFTER_FAILURES}
                events += [f'{r} failed at {loc}: do not give {r} any step at {loc} again'
                           for (r, loc), n in banned.items()]
                cur_states = world_states(world, states, dispatcher.offline)
                snapshot, trigger_row, offline = result.snapshot, result.trigger_row, list(dispatcher.offline)
                plan_kw = dict(kind=kind, items=world_items(world, items), states=cur_states,
                               task_table=result.snapshot_rows, events=events,
                               time_str=f'{clock.now():.0f} s' + ('' if real_time else ' (sim)'),
                               extra_check=lambda p, banned=dict(banned): (
                                   check_replan(p, snapshot, trigger_row, offline, kind) + check_banned(p, banned)))
                if real_time:
                    res = await asyncio.to_thread(tm.plan, trigger, **plan_kw)
                else:
                    res = tm.plan(trigger, **plan_kw)
                out.replans += 1
                out.plans.append(res)
                if on_plan:
                    on_plan(f'replan {out.replans} ({kind}: {trigger[:90]})', res)
                out.replan_triggers.append(f'{kind}: {trigger}')
                out.replan_llm_s.append(res.llm_latency_s)
                out.replan_wait_s.append(res.rate_limit_wait_s)
                if not real_time:
                    await clock.sleep(res.llm_latency_s + res.rate_limit_wait_s)   # robots wait for the new plan
                if not res.ok:
                    out.reason = 'replanning failed (no valid plan after retries)'
                    break
                previous = plan
                plan, plan_id = res.plan, res.plan_id
                if plan.task_type == 'no_action':                   # event not relevant: carry on
                    plan, plan_id = continuation(result, previous), res.plan_id + '-cont'
            for t in injectors:
                t.cancel()
        finally:
            done.set()

    try:
        await asyncio.gather(mission(), clock.run(done))
    finally:
        dispatcher.shutdown()
        for robot in robots.values():
            robot.shutdown()
    out.mission_time_s = clock.now()
    out.item_at = dict(world.item_at)
    out.held_by = {k: v for k, v in world.held_by.items() if v}
    out.robot_place = dict(world.robot_place)
    out.offline = list(dispatcher.offline)
    out.filtered = list(dispatcher.filtered)
    out.timeline = list(dispatcher.timeline)
    out.calls = [c for r in robots.values() for c in getattr(r, 'calls', [])]
    return out


def run_mission(fleet: FleetConfig, tm: Optional[TaskManager], command: str, items: dict, states: dict,
                faults: dict | None = None, script: list | None = None, initial_plan: MissionPlan | None = None,
                max_replans: int = MAX_REPLANS, pace: float = 0.0) -> MissionOutcome:
    return asyncio.run(run_mission_async(fleet, tm, command, items, states, faults, script, initial_plan,
                                         max_replans, pace))
