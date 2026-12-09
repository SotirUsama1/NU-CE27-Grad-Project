"""Step 1 tests: config, schemas, message formats, ground truth. Run: cd llm_planner && python3 -m pytest -q"""
import copy
import json

import pytest
from pydantic import ValidationError

from benchmark.scenario import load_scenario, score
from planner.config import check_plan, check_program, load_fleet
from planner.messages import (Heartbeat, HumanCommand, RobotEvent, RobotProgram, StatusUpdate, StopCommand,
                              TaskAssignment, parse_message)
from planner.schemas import MissionPlan, plan_json_schema

SCENARIOS = ['S1', 'S2', 'S4']


# ---------- config ----------

def test_fleet_loads_and_is_complete():
    fleet = load_fleet()
    assert fleet.robot_names == ['husky1', 'husky2', 'jackal1']
    for name in ('packing_station_1', 'receiving_dock', 'box_c_012', 'box_a_082'):
        assert name in fleet.locations
    for name, state in fleet.robot_states.items():
        assert state['location'] in fleet.locations, name


def test_places_merge_and_extra_places_are_on_free_floor():
    import importlib.util, json, os
    fleet = load_fleet()
    assert len(fleet.locations) > 600                       # the team's waypoints.yaml + our extras
    assert all({'x', 'y', 'yaw', 'kind'} <= set(p) for p in fleet.locations.values())
    path = os.path.join(os.path.dirname(__file__), '..', 'tools', 'build_boxes.py')
    spec = importlib.util.spec_from_file_location('build_boxes', path)
    bb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bb)
    clearance = bb.clearance_fn()
    extra = json.load(open(os.path.join(os.path.dirname(__file__), '..', 'config', 'extra_places.json')))['places']
    tight = {n: round(clearance(p['x'], p['y']), 2) for n, p in extra.items() if clearance(p['x'], p['y']) < 0.6}
    assert not tight, tight


def test_every_box_has_its_pick_place():
    fleet = load_fleet()
    assert len(fleet.items) == 575
    with_place = [b for b in fleet.items.values() if b['pick_location']]
    assert len(with_place) >= 560 and all(b['pick_location'] in fleet.locations for b in with_place)
    easy = {n: b for n, b in fleet.items.items() if b['easy_for']}
    assert len(easy) == 15                                     # 9 for the Huskies, 6 for jackal1 (devvv 7480451)
    assert all(b['pick_location'] == 'shelf_' + n for n, b in easy.items())


def test_fleet_subset_for_a_scenario():
    fleet = load_fleet(robots=['husky1', 'jackal1'])
    assert fleet.robot_names == ['husky1', 'jackal1']
    with pytest.raises(ValueError):
        load_fleet(robots=['husky_9'])


# ---------- ground truth ----------

@pytest.mark.parametrize('name', SCENARIOS)
def test_reference_plans_pass_their_scenario(name):
    sc = load_scenario(name)
    for plan in sc.expected.reference_plans:
        assert score(plan, sc) == [], plan.model_dump_json(indent=1)


@pytest.mark.parametrize('name', SCENARIOS)
def test_scenario_items_and_fleet_exist(name):
    sc = load_scenario(name)
    fleet = sc.fleet_config()
    for item in sc.items.values():
        for key in ('pick_location', 'spawn_at'):
            if item.get(key):
                assert item[key] in fleet.locations
    for robot, override in sc.state_overrides.items():
        assert robot in sc.fleet
        if 'location' in override:
            assert override['location'] in fleet.locations


# ---------- schema: format errors the LLM can make ----------

def _s1_plan():
    return load_scenario('S1').expected.reference_plans[0].model_dump()


@pytest.mark.parametrize('break_it', [
    lambda p: p.update(task_type='sequential'),                         # modes don't match type
    lambda p: p.update(singlerobot_list=['husky1']),                    # list doesn't match steps
    lambda p: p['steps'][1].update(id=5),                                # ids not 1..n
    lambda p: p['steps'][0].update(skills=[]),                           # no skill
    lambda p: p['steps'][0].update(skills=['fly']),                      # not a skill
    lambda p: p['steps'][0].update(priority='high'),                     # extra field
    lambda p: p.update(infeasible_reason='because'),                     # reason on a feasible plan
    lambda p: p.update(task_type='infeasible'),                          # infeasible with steps
])
def test_schema_rejects(break_it):
    plan = _s1_plan()
    break_it(plan)
    with pytest.raises(ValidationError):
        MissionPlan(**plan)


def test_infeasible_needs_reason():
    with pytest.raises(ValidationError):
        MissionPlan(task_type='infeasible')
    MissionPlan(task_type='infeasible', infeasible_reason='no robot can reach level 5')
    MissionPlan(task_type='no_action')


def test_mixed_is_not_allowed():
    with pytest.raises(ValidationError):
        MissionPlan(**{
            'task_type': 'mixed',
            'steps': [
                {'id': 1, 'mode': 'sequential', 'robot': 'husky1', 'task': 'pick it', 'skills': ['pick']},
                {'id': 2, 'mode': 'independent', 'robot': 'jackal1', 'task': 'carry it', 'skills': ['carry']},
            ],
            'multirobot_list': ['husky1'], 'singlerobot_list': ['jackal1']})


def test_json_schema_exports():
    schema = plan_json_schema()
    assert set(schema['properties']) == {'task_type', 'steps', 'multirobot_list', 'singlerobot_list',
                                         'infeasible_reason', 'note'}


# ---------- fleet check: hallucinations the LLM can make ----------

@pytest.mark.parametrize('step_change, expect', [
    ({'robot': 'turtlebot_1'}, 'unknown robot'),
    ({'robot': 'jackal1'}, 'not an easy shelf box for jackal1'),      # box_a_004 is level 2: Huskies only
    ({'location': 'shelf_C2'}, 'unknown location'),
    ({'item': 'box_Z_999'}, 'unknown item'),
    ({'location': 'box_a_004'}, 'but the box is at shelf_box_a_004'),   # pick at the wrong place
    ({'skills': ['navigate', 'pick', 'place']}, 'not both'),
])
def test_check_plan_catches(step_change, expect):
    sc = load_scenario('S1')
    plan = _s1_plan()
    plan['steps'][0].update(step_change)
    plan['singlerobot_list'] = sorted({s['robot'] for s in plan['steps']})
    fleet = sc.fleet_config()
    errors = check_plan(MissionPlan(**plan), fleet, items=sc.items, states=sc.states(fleet))
    assert any(expect in e for e in errors), errors


def _seq(steps):
    for i, st in enumerate(steps, 1):
        st.update(id=i, mode='sequential', resume=False)
        st.setdefault('location', None)
        st.setdefault('item', None)
    return MissionPlan(task_type='sequential', steps=steps,
                       multirobot_list=sorted({st['robot'] for st in steps}))


def test_check_plan_pick_rules():
    sc = load_scenario('S4')
    fleet = sc.fleet_config()
    items = {**sc.items, 'box_c_012': fleet.items['box_c_012'], 'box_a_147': fleet.items['box_a_147']}

    def errs(*steps):      # pick-only plans: ignore the end-of-plan "still holds" rule (tested in step 7)
        return [e for e in check_plan(_seq(list(steps)), fleet, items=items, states=sc.states(fleet))
                if 'at the end of the plan' not in e]

    pick = lambda robot, item, loc: {'robot': robot, 'task': 'pick', 'skills': ['navigate', 'pick'],
                                     'location': loc, 'item': item}
    assert any('not an easy shelf box' in e for e in errs(pick('husky1', 'box_a_082', 'shelf_box_a_082')))
    assert any('tall box on a shelf' in e for e in errs(pick('husky1', 'box_c_012', 'shelf_box_c_012')))
    assert any('payload is 5' in e for e in errs(pick('husky2', 'box_c_012', 'shelf_box_c_012')))
    assert errs(pick('husky1', 'box_a_147', 'box_a_147')) == []                     # a floor box: fine
    assert errs(pick('jackal1', 'box_a_147', 'box_a_147')) == []                    # 2 kg floor box: jackal1 too
    two = errs(pick('husky1', 'box_a_147', 'box_a_147'), pick('husky1', 'box_c_012', 'shelf_box_c_012'))
    assert any('one box at a time' in e for e in two)
    put = {'robot': 'husky2', 'task': 'put it down', 'skills': ['place'], 'location': None, 'item': 'box_a_147'}
    assert any('holds nothing' in e for e in errs(put))
    states = copy.deepcopy(sc.states(fleet))
    states['husky1']['online'] = False
    assert any('offline' in e for e in check_plan(_seq([pick('husky1', 'box_a_147', 'box_a_147')]), fleet,
                                                    items=items, states=states))


def test_jackal_carry_limit_and_handoff_order():
    sc = load_scenario('S2')
    fleet = sc.fleet_config()
    ref = sc.expected.reference_plans[0].model_dump()
    # jackal1 carries the box straight to the station (15 m > 8 m)
    far = copy.deepcopy(ref)
    far['steps'][1]['location'] = 'packing_station_1'
    errors = check_plan(MissionPlan(**far), fleet, items=sc.items, states=sc.states(fleet))
    assert any('at most 8 m per trip' in e for e in errors), errors
    # husky1 picks at the drop place before jackal1 put the box there
    early = copy.deepcopy(ref)
    early['steps'] = [early['steps'][i] for i in (3, 4, 0, 1, 2)]
    for i, st in enumerate(early['steps'], 1):
        st['id'] = i
    errors = check_plan(MissionPlan(**early), fleet, items=sc.items, states=sc.states(fleet))
    assert any('but the box is at shelf_box_a_009' in e for e in errors), errors
    # Groq's first S2 plan (2026-12-07): no "jackal1 moves away" step before husky1 comes
    stay = copy.deepcopy(ref)
    stay['steps'] = [st for st in stay['steps'] if st['id'] != 3]
    for i, st in enumerate(stay['steps'], 1):
        st['id'] = i
    errors = check_plan(MissionPlan(**stay), fleet, items=sc.items, states=sc.states(fleet))
    assert any('while jackal1 still stands there' in e for e in errors), errors
    # drop at a zone centre (Groq did this once; Gazebo 2026-12-08: zone_a is on 74 of 171 routes)
    zone = copy.deepcopy(ref)
    for st in zone['steps']:
        if st['location'] == 'jackal_drop_1':
            st['location'] = 'zone_a'
    errors = check_plan(MissionPlan(**zone), fleet, items=sc.items, states=sc.states(fleet))
    assert any('boxes go down only at a drop place' in e for e in errors), errors


def test_score_catches_wrong_order():
    sc = load_scenario('S2')
    plan = sc.expected.reference_plans[0].model_dump()
    steps = plan['steps']
    plan['steps'] = [steps[i] for i in (3, 4, 0, 1, 2)]   # the Husky goes first
    for i, st in enumerate(plan['steps'], 1):
        st['id'] = i
    problems = score(MissionPlan(**plan), sc)
    assert any('must come before' in p for p in problems), problems


# ---------- messages ----------

def test_messages_round_trip():
    msgs = [
        TaskAssignment(plan_id='p1', step_id=1, robot='husky1', task='go', skills=['navigate'], location='box_c_012'),
        StopCommand(robot='jackal1', reason='replanning'),
        StatusUpdate(robot='husky1', plan_id='p1', step_id=1, status='INTERRUPTED', detail='Nav2 aborted'),
        RobotEvent(source='robot', robot='husky1', kind='nav_recovered', text='rerouted around a box'),
        Heartbeat(robot='jackal1', pose={'x': 1.0, 'y': 2.0}, carrying=['box_a_150']),
        HumanCommand(text='Actually, take it to the Receiving Dock instead.'),
    ]
    for m in msgs:
        back = parse_message(m.model_dump_json())
        assert back == m
        assert parse_message(json.loads(m.model_dump_json())) == m
    with pytest.raises(ValidationError):
        parse_message('{"msg": "status", "robot": "husky1", "plan_id": "p1", "step_id": 1, "status": "DONE"}')


def test_check_program():
    fleet = load_fleet()
    good = RobotProgram(calls=[{'fn': 'navigate_to', 'args': {'location': 'shelf_box_a_004'}},
                               {'fn': 'pick', 'args': {'item': 'box_a_004'}},
                               {'fn': 'place', 'args': {'item': 'box_a_004'}}])
    assert check_program(good, 'husky1', fleet) == []
    old = RobotProgram(calls=[{'fn': 'wait_until_loaded', 'args': {'item': 'box_a_004'}}])
    assert any('has no function' in e for e in check_program(old, 'jackal1', fleet))   # no robot-to-robot loading
    bad = RobotProgram(calls=[{'fn': 'navigate_to', 'args': {'goal': 'shelf_box_a_004'}},
                              {'fn': 'teleport', 'args': {}}])
    errors = check_program(bad, 'husky1', fleet)
    assert len(errors) == 2, errors


def test_extra_place_also_in_waypoints(tmp_path):
    """After the team adds our extra places to waypoints.yaml, loading must still work."""
    import json as _json
    import yaml
    from planner.config import load_places
    wp = tmp_path / 'waypoints.yaml'
    ex = tmp_path / 'extra.json'
    ex.write_text(_json.dumps({'places': {'receiving_dock': {'x': -3.74, 'y': 24.355, 'yaw': 1.57,
                                                             'kind': 'dock', 'description': 'receiving dock'}}}))
    wp.write_text(yaml.safe_dump({'places': {'receiving_dock': {'x': -3.74, 'y': 24.36, 'yaw': 1.57}}}))
    merged = load_places(str(wp), str(ex))
    assert merged['receiving_dock']['kind'] == 'dock' and merged['receiving_dock']['y'] == 24.36
    wp.write_text(yaml.safe_dump({'places': {'receiving_dock': {'x': 0.0, 'y': 0.0, 'yaw': 0.0}}}))
    with pytest.raises(ValueError, match='differs'):
        load_places(str(wp), str(ex))
