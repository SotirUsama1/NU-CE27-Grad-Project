"""Gazebo S1 of 2026-12-19: a STOP cut mir1's put-down short (box_d_006 dropped), the booking said mir1 still
held it, and the same failed place was planned again. Fake runners, no Gazebo."""
import asyncio
import json

from benchmark.scenario import load_scenario
from planner import gazebo_sync
from planner.mock_robot import MockWorld
from planner.task_manager import TaskManager
from test_step7 import Fake
from test_step9 import ScriptedRunner, mission

NO_SPOT = {"robot": "husky1", "box": "box_A_004", "action": "place", "status": "ERROR",
           "error": "no place on the floor next to the robot the box can be put down without hitting it"}


class Runner(ScriptedRunner):
    """husky1's place fails; mir1's place takes `slow` s (it is running when the STOP comes)."""

    def __init__(self, slow=1.0):
        super().__init__()
        self.slow_place, self.husky_place_fails = slow, True

    async def run(self, pkg, script, args):
        if script == 'pick.py' and '--place' in args and args[1] == 'husky1' and self.husky_place_fails:
            self.husky_place_fails = False
            self.seen.append(('husky1', 'place', args[2]))
            return 1, json.dumps(NO_SPOT) + '\n', ''
        if script == 'pick.py' and '--place' in args and args[1] == 'mir1':
            self.seen.append(('mir1', 'place start', args[2]))
            await asyncio.sleep(self.slow_place)                # NOT cancellable from outside: shielded
            self.seen.append(('mir1', 'place done', args[2]))
        return await super().run(pkg, script, args)


def test_stop_never_cuts_a_place_short():
    runner = Runner(slow=2.0)
    sc, out = mission('S1', runner)                              # no LLM: the mission stops at the failure
    seen = runner.seen
    assert ('mir1', 'place done', 'box_D_006') in seen          # finished although STOP came in the middle
    assert out.item_at['box_d_006'] == 'receiving_dock' and 'box_d_006' not in out.held_by
    assert ('pick.py', 'mir1') not in runner.interrupted        # no SIGINT to an arm script


def test_failed_place_is_not_planned_again_for_the_same_robot_and_place():
    sc = load_scenario('S1')
    fleet = sc.fleet_config()
    again = {'task_type': 'independent', 'multirobot_list': [], 'singlerobot_list': ['husky1'],
             'infeasible_reason': None, 'note': None,
             'steps': [{'id': 1, 'mode': 'independent', 'robot': 'husky1', 'task': 'Place box_a_004 at the station.',
                        'skills': ['place'], 'location': 'packing_station_1', 'item': 'box_a_004', 'resume': False}]}
    other = {**again, 'steps': [{**again['steps'][0], 'task': 'Carry box_a_004 to receiving_dock, put it down.',
                                 'skills': ['navigate', 'carry', 'place'], 'location': 'receiving_dock'}]}
    tm = TaskManager(fleet, Fake([json.dumps(again)] + [json.dumps(other)] * 8), extra_rules=sc.extra_rules)
    sc, out = mission('S1', Runner(slow=0.0), tm=tm)
    first = out.plans[0]
    assert first.first_outcome == 'content_error'               # the repeat is rejected at once
    assert any('husky1 already failed at packing_station_1' in e for e in first.attempts[0].errors)
    assert not any('already failed' in e for a in first.attempts[1:] for e in a.errors)


def _world():
    sc = load_scenario('S1')
    fleet = sc.fleet_config()
    return sc, fleet, MockWorld.create(fleet, sc.items, sc.states(fleet))


def test_resync_books_what_gazebo_shows():
    sc, fleet, w = _world()
    L = fleet.locations
    dock, d1 = L['receiving_dock'], L['shelf_box_d_006']
    a = sc.items['box_a_004']
    a1 = L[a['pick_location']]
    # the 2026-12-19 state: mir1 booked home but standing at D1; box_d_006 booked "held by mir1", on the floor
    w.held_by['box_d_006'], w.item_at['box_d_006'] = 'mir1', None
    models = {'mir1': (d1['x'] + 0.1, d1['y'], 0.1), 'husky1': (L['home_husky1']['x'], L['home_husky1']['y'], 0.1),
              'box_D_006': (dock['x'] + 0.8, dock['y'], 0.15),
              'box_A_004': (a1['x'] + 1.2, a1['y'], a['z_bottom_m'] + a['size_m'][2] / 2)}
    notes = gazebo_sync.apply(models, w, fleet, sc.items, ['husky1', 'mir1'])
    assert w.robot_place['mir1'] == 'shelf_box_d_006'
    assert w.held_by['box_d_006'] is None and 'box_d_006' in w.item_on_floor
    assert w.item_at['box_d_006'] == 'receiving_dock'
    assert any('box_d_006 is on the floor' in n and 'held by mir1' in n for n in notes)
    assert any(n.startswith('mir1 stands at shelf_box_d_006') for n in notes)
    assert not any('box_a_004' in n for n in notes)             # on its shelf, as booked: no change


def test_resync_keeps_a_box_that_is_still_held():
    sc, fleet, w = _world()
    L = fleet.locations
    w.held_by['box_a_004'], w.item_at['box_a_004'] = 'husky1', None
    w.robot_place['husky1'] = 'packing_station_1'
    p = L['packing_station_1']
    models = {'husky1': (p['x'], p['y'], 0.1), 'box_A_004': (p['x'] - 0.3, p['y'], 1.2)}
    assert gazebo_sync.apply(models, w, fleet, sc.items, ['husky1']) == []
    assert w.held_by['box_a_004'] == 'husky1'


def test_jackal_carry_height_is_held_not_floor():
    """Gazebo 2026-12-20: jackal1 carries box_a_117 (0.30 m high) at z 0.23; it was booked 'on the floor'."""
    sc = load_scenario('S2')
    fleet = sc.fleet_config()
    w = MockWorld.create(fleet, sc.items, sc.states(fleet))
    w.held_by['box_a_117'], w.item_at['box_a_117'] = 'jackal1', None
    p = fleet.locations['conveyor_south']
    w.robot_place['jackal1'] = 'conveyor_south'
    models = {'jackal1': (p['x'], p['y'], 0.06), 'box_A_117': (p['x'] - 0.5, p['y'], 0.23)}
    assert gazebo_sync.apply(models, w, fleet, sc.items, ['jackal1']) == []
    assert w.held_by['box_a_117'] == 'jackal1'
    models['box_A_117'] = (p['x'] - 0.5, p['y'], 0.15)                 # really on the floor
    assert any('on the floor' in n for n in gazebo_sync.apply(models, w, fleet, sc.items, ['jackal1']))


def test_only_robot_keeps_one_more_try_after_a_failed_place():
    """Gazebo 2026-12-20: with jackal1 alone, one failed place at conveyor_south banned it there: no valid plan."""
    sc = load_scenario('S2')
    fleet = sc.fleet_config()
    ref = sc.expected.reference_plans[0]
    again = json.loads(ref.model_dump_json())
    again['steps'] = [dict(again['steps'][1], id=1, task='Put box_a_117 onto the conveyor at conveyor_south.')]

    class BeltFails(ScriptedRunner):
        def __init__(self):
            super().__init__()
            self.left = 1

        async def run(self, pkg, script, args):
            if '--on-conveyor' in args and self.left:
                self.left -= 1
                self.seen.append(('jackal1', 'belt fail', args[2]))
                return 1, json.dumps({'status': 'ERROR', 'error': 'belt out of reach'}) + '\n', ''
            if '--on-conveyor' in args:
                return 0, json.dumps({'status': 'PLACED_ON_CONVEYOR'}) + '\n', ''
            return await super().run(pkg, script, args)
    tm = TaskManager(fleet, Fake([json.dumps(again)] * 3), extra_rules=sc.extra_rules)
    sc2, out = mission('S2', BeltFails(), tm=tm, offline=['husky1', 'mir1'])     # --robots jackal1
    assert out.status == 'COMPLETED', out.reason
    assert out.plans[0].first_outcome == 'ok'                     # the retry by jackal1 itself was allowed
    tm = TaskManager(fleet, Fake([json.dumps(again)] * 3), extra_rules=sc.extra_rules)
    sc2, out = mission('S2', BeltFails(), tm=tm)                  # husky1 and mir1 online: jackal1 is banned
    assert out.plans[0].first_outcome == 'content_error'


def test_conveyor_fallback_is_not_a_delivery():
    """pick.py puts the box on the floor and says PLACED + conveyor_fallback when it cannot reach the belt."""
    class Fallback(ScriptedRunner):
        async def run(self, pkg, script, args):
            if '--on-conveyor' in args:
                return 0, json.dumps({'status': 'PLACED', 'conveyor_fallback': 'belt out of reach'}) + '\n', ''
            return await super().run(pkg, script, args)
    sc, out = mission('S2', Fallback())                           # no LLM: the failure ends it
    ev = [e for e in out.runs[0].events if e.robot == 'jackal1'][0]
    assert ev.kind == 'item_problem' and 'CONVEYOR_FALLBACK' in ev.text
    assert out.item_at['box_a_117'] == 'conveyor_south' and 'box_a_117' not in out.held_by
    assert out.status == 'FAILED'


def test_picking_a_box_already_held_or_fixed_is_caught():
    """Gazebo S1H 2026-12-23: robots that held their boxes were sent to pick them again; box_C_107 is static."""
    from planner.config import check_plan, load_fleet
    from planner.schemas import MissionPlan
    sc = load_scenario('S1')
    fleet = sc.fleet_config()
    items = {k: dict(v) for k, v in sc.items.items()}
    items['box_a_004']['on'] = 'husky1'
    step = {'id': 1, 'mode': 'independent', 'robot': 'husky1', 'task': 'Pick box_a_004 again.',
            'skills': ['navigate', 'pick'], 'location': 'shelf_box_a_004', 'item': 'box_a_004', 'resume': False}
    plan = MissionPlan(task_type='independent', singlerobot_list=['husky1'], steps=[step])
    errors = check_plan(plan, fleet, items=items, states=sc.states(fleet))
    assert any('already holds box_a_004; carry it' in e for e in errors), errors
    world = load_fleet()
    assert world.items['box_c_108'].get('fixed') and not world.items['box_a_004'].get('fixed')
    tall = {'id': 1, 'mode': 'independent', 'robot': 'husky1', 'task': 'Pick box_c_108.',
            'skills': ['navigate', 'pick'], 'location': 'box_c_108', 'item': 'box_c_108', 'resume': False}
    plan = MissionPlan(task_type='independent', singlerobot_list=['husky1'], steps=[tall])
    errors = check_plan(plan, world, items={'box_c_108': world.items['box_c_108']})
    assert any('fixed in place' in e for e in errors), errors
