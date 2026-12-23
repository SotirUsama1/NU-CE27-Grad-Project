#!/usr/bin/env python3
"""The operator console: type a sentence, the LLM splits it into tasks for the robots that can do them, you
confirm, the robots carry it out. While they work you can type again ("take it to the dock instead"): the
robots stop and the plan is redone. The world carries over from one command to the next.

    cd llm_planner
    python3 tools/operator_console.py --provider groq                          # mock robots, 20x faster than real time
    python3 tools/operator_console.py --provider groq --pace 0.2               # mock robots, 5x faster (time to type)
    python3 tools/operator_console.py --provider groq --container NAME --robots husky1 mir1 jackal1   # Gazebo

In the console:
    <a sentence>   plan it, show the plan, ask before running it
    status         where the robots and the boxes are now
    help           this text
    quit           end (Ctrl+C stops a running mission)
While a mission runs, any line you type goes to the planner as a human message, except status, help and quit
(quit then ends the console when the mission ends).

Boxes are found in the sentence by name ("box_a_117", "box C-107"), by rack ("shelf D1", "rack A5") or by zone
("zone C": its floor boxes). A sentence that names none of these gives the LLM no boxes to work with.
"""
import argparse
import asyncio
import copy
import os
import queue
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
from planner.calllog import CallLog  # noqa: E402
from planner.config import load_fleet  # noqa: E402
from planner.llm_client import LLMClient, LLMError  # noqa: E402
from planner.mission import run_mission_async  # noqa: E402
from planner.task_manager import TaskManager, find_items  # noqa: E402

GAZEBO_TIMEOUT_S = 3 * 3600.0


def show_plan(plan) -> str:
    if plan is None:
        return '  (no plan)'
    lines = [f'  {plan.task_type}' + (f': {plan.infeasible_reason}' if plan.infeasible_reason else '')
             + (f'  (note: {plan.note})' if plan.note else '')]
    for s in plan.steps:
        lines.append(f'    {s.id}. {s.robot:8s} {s.task}' + ('  [resume]' if s.resume else ''))
    return '\n'.join(lines)


class Session:
    """The world between commands: where every robot stands, where every box is (all boxes of the fleet)."""

    def __init__(self, fleet, robots=None):
        self.fleet = fleet
        self.items = copy.deepcopy(fleet.items)
        self.states = {r: dict(st) for r, st in fleet.robot_states.items()}
        for r in self.states:
            if robots and r not in robots:
                self.states[r]['online'] = False

    def mission_items(self, command: str) -> dict:
        names = find_items(command, self.fleet)
        # boxes a robot already holds, or that were put down in earlier missions, are part of the world too
        names = {**{n: None for n, it in self.items.items() if it.get('on') or it.get('spawn_at')}, **names}
        return {n: self.items[n] for n in names}

    def update(self, out, items: dict) -> None:
        for r, place in (out.robot_place or {}).items():
            if place and r in self.states:
                self.states[r]['location'] = place
        for r in out.offline or []:
            self.states[r]['online'] = False
        for name in items:
            it = {k: v for k, v in self.items[name].items() if k not in ('on', 'spawn_at')}
            holder = (out.held_by or {}).get(name)
            at = (out.item_at or {}).get(name)
            if holder:
                it['on'] = holder
            elif at and at != it.get('pick_location'):
                it['spawn_at'] = at
            self.items[name] = it

    def status(self) -> str:
        lines = ['  robots:']
        for r, st in self.states.items():
            held = next((n for n, it in self.items.items() if it.get('on') == r), None)
            lines.append(f'    {r:8s} at {st.get("location")}' + (f', holding {held}' if held else '')
                         + ('' if st.get('online', True) else '  (offline)'))
        moved = {n: it for n, it in self.items.items() if it.get('on') or it.get('spawn_at')}
        lines.append('  boxes moved so far: ' + (', '.join(f'{n} at {it.get("spawn_at") or "robot " + it["on"]}'
                                                          for n, it in moved.items()) or 'none'))
        return '\n'.join(lines)


class Console:
    def __init__(self, fleet, client, log, robots=None, pace=0.05, gazebo=None, ask=input, say=print,
                 on_start=None):
        self.fleet, self.client, self.log, self.on_start = fleet, client, log, on_start
        self.session = Session(fleet, robots)
        self.pace, self.gazebo, self.ask, self.say = pace, gazebo, ask, say
        self.lines: queue.Queue = queue.Queue()        # lines typed while a mission runs
        self.busy = False                               # a mission is running: typed lines go to the planner
        self.quit_after = False                         # 'quit' typed during a mission

    def plan(self, command: str):
        items = self.session.mission_items(command)
        tm = TaskManager(self.fleet, self.client, log=self.log, run_tag=f'op-{time.strftime("%H%M%S")}')
        res = tm.plan(command, items=items, states=self.session.states)
        return tm, items, res

    async def _run(self, tm, command, items, plan):
        inbox: asyncio.Queue = asyncio.Queue()
        stop = asyncio.Event()

        async def pump():                               # typed lines -> the mission's inbox
            while not stop.is_set():
                try:
                    text = self.lines.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.2)
                    continue
                word = text.strip().lower()
                if word in ('status', 'help'):        # console words are answered here, never sent to the LLM
                    self.say(self.session.status() + '\n  (as before this mission; it is still running)'
                             if word == 'status' else __doc__)
                    continue
                if word in ('quit', 'exit'):
                    self.quit_after = True
                    self.say('  the console ends when this mission ends (Ctrl+C stops it now)')
                    continue
                if not word:
                    continue
                self.say(f'  >>> to the planner: {text}')
                await inbox.put(text)

        def live(label, res):
            self.say(f'  >>> {label}: first answer {res.first_outcome}, LLM {res.llm_latency_s:.1f} s')
            if res.plan is not None and label != 'plan':
                self.say(show_plan(res.plan))

        kw = dict(initial_plan=plan, inbox=inbox, on_plan=live, on_start=self.on_start)
        if self.gazebo:
            kw.update(clock=self.gazebo['clock'](), make_robot=self.gazebo['make_robot'],
                      mission_timeout=GAZEBO_TIMEOUT_S, before_replan=self.gazebo['resync'])
        else:
            kw['pace'] = self.pace
        pumping = asyncio.ensure_future(pump())
        self.busy = True
        try:
            return await run_mission_async(self.fleet, tm, command, items, self.session.states, **kw)
        finally:
            self.busy = False
            stop.set()
            await pumping

    def handle(self, command: str) -> None:
        tm, items, res = self.plan(command)
        if res.plan is None:
            self.say(f'  no valid plan after {res.retries} retries: '
                     + ('; '.join(res.attempts[-1].errors)[:300] if res.attempts else ''))
            return
        self.say(f'  plan (LLM {res.llm_latency_s:.1f} s, first answer {res.first_outcome}):')
        self.say(show_plan(res.plan))
        if res.plan.task_type in ('infeasible', 'no_action'):
            return
        if self.ask('  run it? [Y/n] ').strip().lower() in ('n', 'no'):
            return
        self.say('  running (type a message any time to change the plan)...')
        out = asyncio.run(self._run(tm, command, items, res.plan))
        self.session.update(out, items)
        self.say(f'  -> mission {out.status}' + (f' ({out.reason})' if out.reason else '')
                 + f', {out.mission_time_s:.0f} s, replans {out.replans}')
        self.say(self.session.status())

    def loop(self) -> None:
        self.say(__doc__.split('\n\n')[0])
        self.say(self.session.status())
        while True:
            try:
                text = self.ask('\ncommand> ').strip()
            except EOFError:
                return
            if not text:
                continue
            if text in ('quit', 'exit'):
                return
            if text == 'status':
                self.say(self.session.status())
            elif text == 'help':
                self.say(__doc__)
            else:
                try:
                    self.handle(text)
                except LLMError as e:
                    self.say(f'  LLM error: {e}')
                if self.quit_after:
                    return


def gazebo_setup(fleet, container, robots):
    """Gazebo robots for the console (also used by tools/web_console.py); exits if the pre-mission check fails."""
    from planner import gazebo_sync, preflight
    from planner.gazebo_robot import DockerRunner, GazeboRobot, RealClock
    runner = DockerRunner(container)
    running = robots or list(fleet.robot_names)

    def make_robot(name, spec, world, clock, bus, fault):
        return GazeboRobot(name, spec, world, clock, bus, fault, runner=runner)

    async def resync(world):
        # only the mission's boxes (the world's booking): with all 575 boxes the notes made one replan
        # 18,374 tokens, over Groq's 8,000 per minute (Gazebo 2026-12-22)
        mission = {n: fleet.items[n] for n in world.item_at if n in fleet.items}
        notes = await gazebo_sync.sync(runner, world, fleet, mission, running)
        for n in notes:
            print(f'  ... {n}', flush=True)
        return notes
    print('checking Gazebo...')
    problems, _ = asyncio.run(preflight.run(runner, fleet, running, fleet.robot_states, {}))
    if problems:
        print('NOT READY:\n' + '\n'.join(f' - {p}' for p in problems))
        sys.exit(2)
    return {'clock': RealClock, 'make_robot': make_robot, 'resync': resync}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--provider')
    ap.add_argument('--model')
    ap.add_argument('--robots', nargs='*', help='robots that are running (the others count as offline)')
    ap.add_argument('--pace', type=float, default=0.05, help='mock robots: real s per sim s (0.05 = 20x fast)')
    ap.add_argument('--container', help='Gazebo: the docker container (docker ps); without it: mock robots')
    ap.add_argument('--log', default=os.path.join(HERE, '..', 'logs', 'operator-' + time.strftime('%Y-%m-%d') + '.jsonl'))
    a = ap.parse_args()
    fleet = load_fleet()
    client = LLMClient(provider=a.provider, model=a.model)
    gazebo = gazebo_setup(fleet, a.container, a.robots) if a.container else None

    lines_in: queue.Queue = queue.Queue()
    console = None

    def reader():                                   # one reader for stdin: the prompt and live messages share it
        for line in sys.stdin:
            target = console.lines if console.busy else lines_in
            target.put(line.rstrip('\n'))
        lines_in.put(None)

    def ask(prompt):
        print(prompt, end='', flush=True)
        text = lines_in.get()
        if text is None:
            raise EOFError
        return text

    console = Console(fleet, client, CallLog(a.log), robots=a.robots, pace=a.pace, gazebo=gazebo, ask=ask)
    threading.Thread(target=reader, daemon=True).start()
    try:
        console.loop()
    except KeyboardInterrupt:
        print('\nstopped. In Gazebo the robots may still move: restart the launches.')


if __name__ == '__main__':
    main()
