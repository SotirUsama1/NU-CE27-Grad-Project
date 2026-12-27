"""Step 9: robots in Gazebo. The same messages as the mock robots, but each function call runs the
navigation side's real scripts in the simulation container:

    navigate_to(place)  ->  ros2 run warehouse_navigation go_to.py --robot R <place>
    pick(box)           ->  ros2 run warehouse_gripper pick.py --robot R <Box>
    place(box)          ->  ros2 run warehouse_gripper pick.py --robot R <Box> --place
                            (+ --on-conveyor at conveyor_west / _east / _south, Feature/Hetro-World)

The planner runs on the host (llm-venv); every script is started with
    docker exec <container> bash -c "source <the 4 setup files> && ros2 run ..."
(the same setup files as Sim/gzScripts/runGzClassic-Robots; plain `docker exec ... ros2` finds no ros2,
tested 2026-12-12). Each script prints one JSON line with its result; that line decides the outcome:

    go_to.py   success true                          -> done (recoveries > 0: a nav_recovered event, local)
               status STALLED                        -> INTERRUPTED, event 'stalled'      (replanning)
               message about a path                  -> INTERRUPTED, event 'no_path'
               any other failure                     -> INTERRUPTED, event 'nav_failed'
    pick.py    CARRYING / PICKED / PLACED / PLACED_ON_CONVEYOR -> done
               TOO_HEAVY / NOT_REACHABLE / NOT_HELD / ERROR -> INTERRUPTED, event 'item_problem'
    no JSON line (a crash, Nav2 down, container gone) -> INTERRUPTED, event 'nav_failed' / 'item_problem'

Box names: Gazebo models have the rack letter in capitals (box_A_004, config/shelf_easy_boxes.yaml);
the planner's names are lowercase (box_a_004). Places stay lowercase (shelf_box_a_004).

Local retry (ours, not in CoMuRoS; first Gazebo mission 2026-12-12): before a failure goes to the dispatcher
(STOP all robots + LLM replan), the robot tries once more by itself, up to `local_retries` times (default 1):
    go_to.py STALLED / any nav failure except "no path"   -> the same go_to.py again
    pick.py NOT_REACHABLE "... drive to its shelf_ place again" -> go_to.py to the place it stands at, pick again
Each retry is a 'recovery_started' event: local, so the relevance filter drops it (no LLM call) and it shows
in the timeline. Only when the retry fails too does the step become INTERRUPTED.

STOP: the dispatcher's StopCommand cancels the step. A drive is cancelled at once: go_to.py gets SIGINT inside
the container (it cancels its Nav2 goal and stops the robot, like Ctrl+C). A pick or a place is NEVER cut
off: it finishes first (its result is booked), then the robot reports STOPPED (Gazebo 2026-12-19: a STOP 39 s
into mir1's put-down dropped box_d_006 on the floor).

Known limits of this first version
  * mission time is wall-clock time (Gazebo runs at about 0.28x real time on the test laptop); the sim
    seconds of every script are kept in `calls` (duration_s of go_to.py, time.sim_s of pick.py)
  * no offline detection: heartbeats come from this process, not from the robot's TF
  * after a failed drive the robot is booked at the place it started from (as the mock robots); Nav2 drives
    from wherever it really is, so only the 45 m Jackal carry check can be off
  * a box put down is booked at the robot's place name; pick.py puts it on the floor behind the robot
"""
from __future__ import annotations

import asyncio
import json
import re
import shlex
import time
from typing import Callable, Optional

from .mock_robot import ActionFailed, MockRobot

ROS_SETUP = ('source /usr/share/gazebo/setup.sh && source /opt/ros/humble/setup.bash && '
             'source /opt/ros2_robots/install/setup.bash && source /main/ros_ws/install/setup.bash')
PICK_OK = ('CARRYING', 'PICKED')
PLACE_OK = ('PLACED', 'PLACED_ON_CONVEYOR')      # the second: --on-conveyor (Gazebo 2026-12-18)


def gazebo_box(name: str) -> str:
    """box_a_004 -> box_A_004 (the Gazebo model name)."""
    return re.sub(r'^box_([a-z])_', lambda m: f'box_{m.group(1).upper()}_', name)


def last_json(text: str) -> Optional[dict]:
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith('{'):
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict):
                return rec
    return None


def nav_event_kind(rec: dict) -> str:
    msg = (rec.get('message') or '').lower()
    if rec.get('status') == 'STALLED':
        return 'stalled'
    if 'path' in msg:
        return 'no_path'
    return 'nav_failed'


class RealClock:
    """Wall-clock time from the start of the mission, with the VirtualClock's interface."""

    def __init__(self):
        self.t0 = time.monotonic()

    def now(self) -> float:
        return time.monotonic() - self.t0

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(max(0.0, seconds))

    async def run(self, done: asyncio.Event) -> None:
        await done.wait()


class DockerRunner:
    """Runs `ros2 run <pkg> <script> <args>` in the container and returns (exit code, stdout, stderr)."""

    def __init__(self, container: str, echo: Callable[[str], None] = print):
        self.container, self.echo = container, echo

    def argv(self, pkg: str, script: str, args: list[str]) -> list[str]:
        cmd = f'{ROS_SETUP} && ros2 run {pkg} {script} ' + ' '.join(shlex.quote(a) for a in args)
        return ['docker', 'exec', self.container, 'bash', '-c', cmd]

    async def run(self, pkg: str, script: str, args: list[str]) -> tuple[int, str, str]:
        proc = await asyncio.create_subprocess_exec(*self.argv(pkg, script, args), stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await proc.communicate()
        except asyncio.CancelledError:
            await self.interrupt(script, args)
            try:
                await asyncio.wait_for(proc.wait(), 15)
            except asyncio.TimeoutError:
                proc.kill()
            raise
        return proc.returncode, out.decode(errors='replace'), err.decode(errors='replace')

    async def interrupt(self, script: str, args: list[str]) -> None:
        """SIGINT to the script inside the container (killing `docker exec` alone leaves it running)."""
        pattern = f'{script} ' + ' '.join(args)
        p = await asyncio.create_subprocess_exec('docker', 'exec', self.container, 'pkill', '-INT', '-f', pattern,
                                                 stdout=asyncio.subprocess.DEVNULL,
                                                 stderr=asyncio.subprocess.DEVNULL)
        await p.wait()


class DryRunner(DockerRunner):
    """Prints the commands and answers success at once (no Gazebo, no Docker)."""

    def __init__(self, echo: Callable[[str], None] = print):
        super().__init__('<container>', echo)

    async def run(self, pkg, script, args):
        await asyncio.sleep(0)
        if script == 'go_to.py':
            rec = {'success': True, 'status': 'SUCCEEDED', 'message': 'arrived (dry run)', 'place': args[-1],
                   'duration_s': 0.0, 'distance_m': 0.0, 'recoveries': 0}
        else:
            status = ('CARRYING' if '--place' not in args else
                      'PLACED_ON_CONVEYOR' if '--on-conveyor' in args else 'PLACED')
            rec = {'robot': args[1], 'box': args[2], 'status': status, 'time': {'sim_s': 0.0}}
        return 0, json.dumps(rec) + '\n', ''


class GazeboRobot(MockRobot):
    """A MockRobot whose three actions run in Gazebo. The MockWorld is only its booking of where robots and
    boxes are (what the replanner is told); the truth is in Gazebo."""

    def __init__(self, *args, runner: DockerRunner, local_retries: int = 1, **kw):
        super().__init__(*args, **kw)
        self.runner, self.local_retries = runner, local_retries
        self.calls: list[dict] = []           # every script call: robot, fn, args, result, wall seconds

    async def _call(self, fn: str, pkg: str, script: str, args: list[str]) -> Optional[dict]:
        t0 = self.clock.now()
        self.runner.echo(f'  [{t0:7.1f} s] {self.name:8s} run   {script} {" ".join(args)}')
        code, out, err = await self.runner.run(pkg, script, args)
        rec = last_json(out)
        wall = self.clock.now() - t0
        self.calls.append({'robot': self.name, 'fn': fn, 'args': args, 'exit': code, 'wall_s': round(wall, 1),
                           'result': rec, 'stderr_tail': err.strip().splitlines()[-3:] if rec is None else []})
        brief = (rec or {}).get('status') or 'no result'
        extra = (rec or {}).get('message') or (rec or {}).get('error') or ''
        self.runner.echo(f'  [{self.clock.now():7.1f} s] {self.name:8s} done  {script}: {brief} {extra}'.rstrip()
                         + f'  ({wall:.0f} s)')
        if rec is None:
            tail = ' | '.join((err or out).strip().splitlines()[-2:])
            # a failure kind that comes with a status (relevance.WITH_STATUS): the dispatcher then waits for the
            # INTERRUPTED of this step before it replans. With 'other' it replanned at once, while the step was
            # still IN_PROGRESS, and the resume rule asked to "continue" the failed step (Gazebo 2026-12-19)
            raise ActionFailed('NO_RESULT', f'{script} printed no result (exit {code}): {tail}',
                               'nav_failed' if fn == 'navigate_to' else 'item_problem')
        return rec

    async def _retry_event(self, text: str, location: Optional[str]) -> None:
        from .messages import RobotEvent
        self.runner.echo(f'  [{self.clock.now():7.1f} s] {self.name:8s} retry {text}')
        await self.send(RobotEvent(source='robot', robot=self.name, kind='recovery_started', location=location,
                                   stamp=self.clock.now(), text=text))

    async def _drive(self, target: str) -> dict:
        """go_to.py, retried locally; raises ActionFailed when the last try fails."""
        tries = 0
        while True:
            name = (self.world.fleet.locations.get(target) or {}).get('go_to_as') or target   # home_mir1 -> home_husky2
            rec = await self._call('navigate_to', 'warehouse_navigation', 'go_to.py', ['--robot', self.name, name])
            if rec.get('success'):
                return rec
            kind = nav_event_kind(rec)
            if kind != 'no_path' and tries < self.local_retries:
                tries += 1
                await self._retry_event(f"go_to.py {rec.get('status')}: {rec.get('message')}; "
                                        f"local retry {tries}/{self.local_retries} to {target}", target)
                continue
            raise ActionFailed(rec.get('status') or 'FAILED', f"{rec.get('message')} (on the way to {target})", kind)

    async def _navigate(self, target: str, task) -> None:
        here = self.world.robot_place.get(self.name)
        if target == here:
            return
        self.world.robot_place[self.name] = None                       # on the way
        try:
            rec = await self._drive(target)
        except (asyncio.CancelledError, ActionFailed):
            self.world.robot_place[self.name] = here                   # stopped / failed: booked at the start
            raise
        self.world.robot_place[self.name] = target
        if rec.get('recoveries'):
            from .messages import RobotEvent
            await self.send(RobotEvent(source='robot', robot=self.name, kind='nav_recovered', location=target,
                                       stamp=self.clock.now(),
                                       text=f"{rec['recoveries']} Nav2 recoveries on the way to {target}; arrived"))

    async def _arm_call(self, fn: str, args: list[str]) -> tuple[dict, bool]:
        """pick.py, shielded from STOP: (result, stopped). A stop waits for the arm to finish."""
        job = asyncio.ensure_future(self._call(fn, 'warehouse_gripper', 'pick.py', args))
        try:
            return await asyncio.shield(job), False
        except asyncio.CancelledError:
            self.runner.echo(f'  [{self.clock.now():7.1f} s] {self.name:8s} stop  waits for {fn} to finish')
            try:
                return await job, True
            except ActionFailed as e:
                return {'status': e.code, 'error': str(e)}, True

    async def _pick(self, item: str) -> None:
        tries = 0
        while True:
            rec, stopped = await self._arm_call('pick', ['--robot', self.name, gazebo_box(item)])
            if stopped:
                if rec.get('status') in PICK_OK:
                    self.world.held_by[item], self.world.item_at[item] = self.name, None
                raise asyncio.CancelledError()
            text = rec.get('error') or rec.get('message') or ''
            here = self.world.robot_place.get(self.name)
            if (rec.get('status') == 'NOT_REACHABLE' and 'drive to its shelf_ place again' in text and here
                    and tries < self.local_retries):
                tries += 1
                await self._retry_event(f'pick.py NOT_REACHABLE ({text[:60]}...); local retry {tries}/'
                                        f'{self.local_retries}: drive to {here} again, pick again', here)
                await self._drive(here)
                continue
            break
        if rec.get('status') not in PICK_OK:
            raise ActionFailed(rec.get('status') or 'ERROR', rec.get('error') or rec.get('message') or str(rec),
                               'item_problem')
        self.world.held_by[item] = self.name
        self.world.item_at[item] = None

    async def _place(self, item: str) -> None:
        here = self.world.robot_place.get(self.name) or ''
        on_belt = here.startswith('conveyor_') and not here.startswith('conveyor_lineup')
        rec, stopped = await self._arm_call('place', ['--robot', self.name, gazebo_box(item), '--place']
                                            + (['--on-conveyor'] if on_belt else []))
        if stopped:
            if rec.get('status') in PLACE_OK:
                self.world.held_by[item] = None
                self.world.item_at[item] = here or None
                if not on_belt:
                    self.world.item_on_floor.add(item)
            raise asyncio.CancelledError()
        if rec.get('status') not in PLACE_OK:
            raise ActionFailed(rec.get('status') or 'ERROR', rec.get('error') or rec.get('message') or str(rec),
                               'item_problem')
        if on_belt and (rec.get('conveyor_fallback') or rec.get('status') != 'PLACED_ON_CONVEYOR'):
            # pick.py could not reach the belt and put the box on the floor instead (it says PLACED with a
            # conveyor_fallback field): the box is down, but not delivered
            self.world.held_by[item] = None
            self.world.item_at[item] = here
            self.world.item_on_floor.add(item)
            raise ActionFailed('CONVEYOR_FALLBACK', f'could not reach the belt at {here}; {item} was put down on '
                               f'the floor next to it instead ({rec.get("conveyor_fallback") or rec.get("status")})',
                               'item_problem')
        self.world.held_by[item] = None
        self.world.item_at[item] = self.world.robot_place.get(self.name)
        if not on_belt:
            self.world.item_on_floor.add(item)
