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
    assert all(b['pick_location'] in fleet.locations for b in fleet.items.values())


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
    ({'robot': 'jackal1', 'skills': ['navigate', 'pick']}, 'cannot pick'),
    ({'robot': 'jackal1', 'skills': ['navigate', 'place']}, 'cannot place'),
    ({'location': 'shelf_C2'}, 'unknown location'),
    ({'item': 'box_Z_999'}, 'unknown item'),
])
def test_check_plan_catches(step_change, expect):
    sc = load_scenario('S1')
    plan = _s1_plan()
    plan['steps'][0].update(step_change)
    plan['singlerobot_list'] = sorted({s['robot'] for s in plan['steps']})
    errors = check_plan(MissionPlan(**plan), sc.fleet_config(), items=sc.items, states=sc.states(sc.fleet_config()))
    assert any(expect in e for e in errors), errors


def test_check_plan_payload_reach_offline():
    sc = load_scenario('S4')
    fleet = sc.fleet_config()
    step = {'id': 1, 'mode': 'independent', 'robot': 'husky1', 'task': 'pick the toolbox',
            'skills': ['navigate', 'pick'], 'location': 'box_a_082', 'item': 'box_a_082'}
    plan = MissionPlan(task_type='independent', steps=[step], singlerobot_list=['husky1'])
    assert any('robot reaches 1.3 m' in e for e in check_plan(plan, fleet, items=sc.items))

    heavy = {'box_a_082': dict(sc.items['box_a_082'], mass_kg=30.0, z_bottom_m=0.1)}
    assert any('payload' in e for e in check_plan(plan, fleet, items=heavy))

    states = copy.deepcopy(fleet.robot_states)
    states['husky1']['online'] = False
    assert any('offline' in e for e in check_plan(plan, fleet, items=sc.items, states=states))


def test_score_catches_wrong_order():
    sc = load_scenario('S2')
    plan = sc.expected.reference_plans[0].model_dump()
    steps = plan['steps']
    steps[2], steps[3] = steps[3], steps[2]          # jackal leaves before it is loaded
    for i, s in enumerate(steps, 1):
        s['id'] = i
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
    good = RobotProgram(calls=[{'fn': 'navigate_to', 'args': {'location': 'box_c_012'}},
                               {'fn': 'pick', 'args': {'item': 'box_c_012'}}])
    assert check_program(good, 'husky1', fleet) == []
    assert any('has no function' in e for e in check_program(good, 'jackal1', fleet))   # jackal can't pick
    bad = RobotProgram(calls=[{'fn': 'navigate_to', 'args': {'goal': 'box_c_012'}},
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
