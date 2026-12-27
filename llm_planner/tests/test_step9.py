"""Step 9: Gazebo robots, with a fake runner instead of docker (no Gazebo needed).

The fake answers are the JSON lines go_to.py and pick.py printed in Gazebo on 2026-12-12."""
import asyncio
import json

from benchmark.scenario import load_scenario, score_mission
from planner.gazebo_robot import (ROS_SETUP, DockerRunner, DryRunner, GazeboRobot, RealClock, gazebo_box,
                                  last_json, nav_event_kind)
from planner.mission import run_mission_async
from planner.task_manager import TaskManager
from test_step7 import Fake

STALLED = {"success": False, "status": "STALLED", "message": "robot made no progress", "place": "packing_station_1",
           "final_error_m": 17.37, "duration_s": 57.8, "distance_m": 15.7, "attempts": 3, "recoveries": 1}
PICK_ERROR = {"robot": "husky1", "box": "box_a_004", "action": "pick", "status": "ERROR",
              "error": "no box shape and mass of box_a_004 from Gazebo (asked 5 times)"}


class ScriptedRunner(DryRunner):
    """Success like DryRunner, except the answers given for (robot, script, target) the first time."""

    def __init__(self, special=None, hang=(), slow=None):
        super().__init__(echo=lambda s: None)
        self.special, self.hang, self.seen, self.interrupted = dict(special or {}), set(hang), [], []
        self.slow = dict(slow or {})              # key -> seconds, the first time only

    async def run(self, pkg, script, args):
        key = (args[1], script, args[2])
        self.seen.append(key)
        if key in self.slow:
            try:
                await asyncio.sleep(self.slow.pop(key))
            except asyncio.CancelledError:
                await self.interrupt(script, args)
                raise
        if key in self.hang:
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                await self.interrupt(script, args)
                raise
        if key in self.special:
            rec = self.special.pop(key)
            return (1, (json.dumps(rec) + '\n') if rec else 'Nav2 ... not available\n', '')
        return await super().run(pkg, script, args)

    async def interrupt(self, script, args):
        self.interrupted.append((script, args[1]))


def mission(sid, runner, tm=None, reference=True, retries=0, **kw):
    sc = load_scenario(sid)
    fleet = sc.fleet_config()

    def make_robot(name, spec, world, clock, bus, fault):
        return GazeboRobot(name, spec, world, clock, bus, fault, runner=runner, local_retries=retries)

    async def go():
        states = sc.states(fleet)
        for r in kw.get('offline', ()):                              # like --robots: not launched = offline
            states[r] = {**states[r], 'online': False}
        return await run_mission_async(fleet, tm, sc.command, sc.items, states, script=kw.get('script'),
                                       initial_plan=sc.expected.reference_plans[0] if reference else None,
                                       clock=RealClock(), make_robot=make_robot, mission_timeout=60)
    return sc, asyncio.run(asyncio.wait_for(go(), 30))


def test_names_and_parsing():
    assert gazebo_box('box_a_004') == 'box_A_004' and gazebo_box('box_d_006') == 'box_D_006'
    assert gazebo_box('box_A_004') == 'box_A_004'
    assert last_json('[WARN] pinned\n{"status": "CARRYING"}\n[ros2run]: done\n') == {'status': 'CARRYING'}
    assert last_json('Nav2, the map or the robot position is not available\n') is None
    assert nav_event_kind(STALLED) == 'stalled'
    assert nav_event_kind({'status': 'ABORTED', 'message': 'Failed to make a valid path'}) == 'no_path'
    assert nav_event_kind({'status': 'ABORTED', 'message': 'goal was rejected'}) == 'nav_failed'
    argv = DockerRunner('admiring_volhard').argv('warehouse_gripper', 'pick.py', ['--robot', 'husky1', 'box_A_004'])
    assert argv[:5] == ['docker', 'exec', 'admiring_volhard', 'bash', '-c']
    assert argv[5].startswith(ROS_SETUP) and argv[5].endswith('ros2 run warehouse_gripper pick.py --robot husky1 box_A_004')


def test_dry_run_s1_completes_with_the_right_calls():
    runner = ScriptedRunner()
    sc, out = mission('S1', runner)
    assert out.status == 'COMPLETED'
    assert out.item_at == {'box_a_004': 'packing_station_1', 'box_d_006': 'receiving_dock'}
    assert ('husky1', 'pick.py', 'box_A_004') in runner.seen and ('mir1', 'go_to.py', 'receiving_dock') in runner.seen
    assert len(out.calls) == 8 and all(c['result'] for c in out.calls)
    assert out.record()['calls'][0]['fn'] == 'navigate_to'


def test_stalled_drive_interrupts_and_is_booked_at_its_start():
    runner = ScriptedRunner({('husky1', 'go_to.py', 'packing_station_1'): STALLED})
    sc, out = mission('S1', runner)                      # no LLM: the mission stops at the first trigger
    assert out.status == 'FAILED' and 'no LLM' in out.reason
    ev = [e for e in out.runs[0].events if e.robot == 'husky1']
    assert ev and ev[0].kind == 'stalled' and 'robot made no progress' in ev[0].text
    row = next(r for r in out.runs[0].rows if r.robot == 'husky1' and r.status == 'INTERRUPTED')
    assert 'STALLED' in row.detail
    assert out.robot_place['husky1'] == 'shelf_box_a_004' and out.held_by == {'box_a_004': 'husky1'}
    assert ('go_to.py', 'mir1') in runner.interrupted or out.robot_place['mir1'] in (
        'shelf_box_d_006', 'receiving_dock', 'home_mir1')


def test_pick_error_and_missing_json_are_failures():
    runner = ScriptedRunner({('husky1', 'pick.py', 'box_A_004'): PICK_ERROR})
    sc, out = mission('S1', runner)
    ev = [e for e in out.runs[0].events if e.robot == 'husky1'][0]
    assert ev.kind == 'item_problem' and 'no box shape' in ev.text
    runner = ScriptedRunner({('mir1', 'go_to.py', 'shelf_box_d_006'): None})     # Nav2 down: no JSON line
    sc, out = mission('S1', runner)
    ev = [e for e in out.runs[0].events if e.robot == 'mir1'][0]
    assert ev.kind == 'nav_failed' and 'NO_RESULT' in ev.text


def test_stop_sends_sigint_to_the_running_script():
    runner = ScriptedRunner(hang={('mir1', 'go_to.py', 'shelf_box_d_006')})
    sc, out = mission('S1', runner, script=[{'t': 0.2, 'kind': 'human', 'text': 'stop everything'}])
    assert ('go_to.py', 'mir1') in runner.interrupted
    assert out.robot_place['mir1'] == 'home_mir1'           # stopped on the way: booked at its start


def test_replan_after_stall_in_real_time():
    """S5B in 'Gazebo': husky1's carry stalls, the (fake) LLM replans in a thread, the mission completes."""
    sc = load_scenario('S5B')
    fleet = sc.fleet_config()
    fake = Fake([p.model_dump_json() for p in sc.reference_replans])
    tm = TaskManager(fleet, fake, extra_rules=sc.extra_rules)
    runner = ScriptedRunner({('husky1', 'go_to.py', 'packing_station_1'): STALLED},
                            slow={('mir1', 'go_to.py', 'shelf_box_d_006'): 1.0})   # mir1 still on its way
    sc, out = mission('S5B', runner, tm=tm)
    assert out.status == 'COMPLETED' and out.replans == 1, out.reason
    assert score_mission(out, sc) == []
    assert runner.seen.count(('husky1', 'go_to.py', 'packing_station_1')) == 2      # tried again after the replan


NOT_REACHABLE = {"robot": "husky1", "box": "box_A_004", "action": "pick", "status": "NOT_REACHABLE",
                 "error": "no arm pose to grip box_A_004 on its front face from here (it is +0.05 m to the side: "
                          "drive to its shelf_ place again)"}


class TwiceRunner(ScriptedRunner):
    """Gives `rec` for the first `n` calls of `key`."""

    def __init__(self, key, rec, n):
        super().__init__()
        self.key, self.rec, self.n = key, rec, n

    async def run(self, pkg, script, args):
        if (args[1], script, args[2]) == self.key and self.n > 0:
            self.n -= 1
            self.seen.append(self.key)
            return 1, json.dumps(self.rec) + '\n', ''
        return await super().run(pkg, script, args)


def test_local_retry_after_a_stall_needs_no_llm_and_no_stop():
    """The first LLM-driven Gazebo mission (2026-12-12): husky1 stalled, every stall stopped mir1 and cost a
    replan. With one local retry a single stall is handled by the robot."""
    runner = TwiceRunner(('husky1', 'go_to.py', 'shelf_box_a_004'), STALLED, 1)
    sc, out = mission('S1', runner, retries=1)
    assert out.status == 'COMPLETED' and out.replans == 0
    assert not any(t[3] == 'STOP SENT' for t in out.timeline)
    assert any(f[1].startswith('go_to.py STALLED') and not f[2] for f in out.filtered)     # local, filtered
    assert runner.seen.count(('husky1', 'go_to.py', 'shelf_box_a_004')) == 2


def test_two_stalls_still_go_to_the_dispatcher():
    runner = TwiceRunner(('husky1', 'go_to.py', 'shelf_box_a_004'), STALLED, 2)
    sc, out = mission('S1', runner, retries=1)
    assert out.status == 'FAILED' and any(e.kind == 'stalled' for e in out.runs[0].events)


def test_not_reachable_pick_drives_again_and_picks_again():
    runner = TwiceRunner(('husky1', 'pick.py', 'box_A_004'), NOT_REACHABLE, 1)
    sc, out = mission('S1', runner, retries=1)
    assert out.status == 'COMPLETED' and out.replans == 0
    calls = [(c['robot'], c['fn'], c['args'][-1]) for c in out.calls if c['robot'] == 'husky1']
    assert calls[:4] == [('husky1', 'navigate_to', 'shelf_box_a_004'), ('husky1', 'pick', 'box_A_004'),
                         ('husky1', 'navigate_to', 'shelf_box_a_004'), ('husky1', 'pick', 'box_A_004')]


def test_conveyor_drop_is_a_success_and_offline_robots_stay_offline():
    """Gazebo S2, 2026-12-18: pick.py --on-conveyor answered PLACED_ON_CONVEYOR, which was taken as a failure;
    the replans then used mir1, which was not launched (--robots jackal1)."""
    class Belt(ScriptedRunner):
        async def run(self, pkg, script, args):
            if '--on-conveyor' in args:
                self.seen.append((args[1], script, args[2]))
                return 0, json.dumps({'robot': args[1], 'box': args[2], 'status': 'PLACED_ON_CONVEYOR',
                                      'box_on_conveyor': True}) + '\n', ''
            return await super().run(pkg, script, args)
    runner = Belt()
    sc, out = mission('S2', runner)
    assert out.status == 'COMPLETED' and out.item_at == {'box_a_117': 'conveyor_south'}
    assert ('jackal1', 'pick.py', 'box_A_117') in runner.seen
    from planner.mission import world_states
    from planner.mock_robot import MockWorld
    fleet = sc.fleet_config()
    base = sc.states(fleet)
    base['mir1'] = {**base['mir1'], 'online': False}
    w = MockWorld.create(fleet, sc.items, base)
    assert world_states(w, base, offline=[])['mir1']['online'] is False
    assert world_states(w, base, offline=[])['jackal1']['online'] is True


def test_planner_only_place_is_driven_under_its_waypoints_name():
    """go_to.py knows only waypoints.yaml names. This branch's waypoints.yaml has home_mir1, so it is driven to by
    that name; a place with go_to_as (extra_places.json) is driven to under that other name."""
    from planner.mock_robot import MockWorld
    sc = load_scenario('S1')
    fleet = sc.fleet_config()
    world = MockWorld.create(fleet, sc.items, sc.states(fleet))
    world.robot_place['mir1'] = 'receiving_dock'
    runner = ScriptedRunner()
    robot = GazeboRobot('mir1', fleet.robot_specs['mir1'], world, RealClock(), asyncio.Queue(), {}, runner=runner)
    asyncio.run(robot._navigate('home_mir1', None))
    assert ('mir1', 'go_to.py', 'home_mir1') in runner.seen and world.robot_place['mir1'] == 'home_mir1'
    world.robot_place['mir1'] = 'receiving_dock'
    fleet.locations['home_mir1'] = {**fleet.locations['home_mir1'], 'go_to_as': 'home'}
    asyncio.run(robot._navigate('home_mir1', None))
    assert ('mir1', 'go_to.py', 'home') in runner.seen and world.robot_place['mir1'] == 'home_mir1'


def test_no_result_waits_for_the_step_status_before_replanning():
    """Gazebo 2026-12-19: pick.py crashed without a result; the replan saw husky1 still IN_PROGRESS."""
    runner = ScriptedRunner({('husky1', 'pick.py', 'box_A_004'): None})
    sc, out = mission('S1', runner)
    run = out.runs[0]
    ev = [e for e in run.events if e.robot == 'husky1'][0]
    assert ev.kind == 'item_problem' and 'NO_RESULT' in ev.text
    assert run.trigger_row == 1                                   # the replan names the failed step
    row = next(r for r in run.snapshot if r.step_id == 1)
    assert row.status == 'INTERRUPTED'                            # not IN_PROGRESS: no "resume" asked for it
