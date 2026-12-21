"""The GP I scenarios rebuilt for husky1 + mir1 + jackal1: S1H, S2H, S3, S4P, S6R."""
import copy
import json

import pytest

from benchmark.scenario import load_scenario, score, score_mission
from planner.config import check_plan
from planner.prompts import build_static_prompt
from planner.schemas import MissionPlan
from test_step7 import _mission


@pytest.mark.parametrize('sid', ['S1H', 'S2H', 'S3', 'S4P', 'S6R'])
def test_reference_plans_are_valid_and_pass(sid):
    sc = load_scenario(sid)
    fleet = sc.fleet_config()
    for plan in sc.expected.reference_plans:
        assert check_plan(plan, fleet, items=sc.items, states=sc.states(fleet)) == []
        assert score(plan, sc, fleet) == []


def _ref(sid):
    sc = load_scenario(sid)
    return sc, sc.fleet_config(), json.loads(sc.expected.reference_plans[0].model_dump_json())


def test_s1h_each_task_needs_its_robot():
    sc, fleet, p = _ref('S1H')
    swap = copy.deepcopy(p)
    for s in swap['steps']:
        s['robot'] = {'husky1': 'mir1', 'mir1': 'husky1'}.get(s['robot'], s['robot'])
    errors = check_plan(MissionPlan(**swap), fleet, items=sc.items, states=sc.states(fleet))
    assert any('box_c_107 is a tall box; only husky1 may lift it' in e for e in errors), errors


def test_s2h_low_battery_forces_a_handoff():
    sc, fleet, p = _ref('S2H')
    assert fleet.robot_specs['jackal1'].max_carry_trip_m == 20.0
    text = build_static_prompt(fleet, sc.extra_rules, 'v2')
    assert '45 m' not in text and 'at most 20 m' in text
    direct = copy.deepcopy(p)
    direct['steps'] = direct['steps'][:2]
    direct['steps'][1]['location'] = 'receiving_dock'
    direct['multirobot_list'] = ['jackal1']
    errors = check_plan(MissionPlan(**direct), fleet, items=sc.items, states=sc.states(fleet))
    assert any('at most 20 m per trip' in e for e in errors), errors
    assert load_scenario('S2').fleet_config().robot_specs['jackal1'].max_carry_trip_m == 45.0   # not shared


def test_s3_offline_jackal_gets_nothing():
    sc, fleet, p = _ref('S3')
    bad = copy.deepcopy(p)
    bad['steps'][1]['robot'] = 'jackal1'
    bad['singlerobot_list'] = ['husky1', 'jackal1']
    assert score(MissionPlan(**bad), sc, fleet)


def test_s4p_any_pick_fails():
    sc, fleet, _ = _ref('S4P')
    pick = {'task_type': 'independent', 'multirobot_list': [], 'singlerobot_list': ['jackal1'],
            'infeasible_reason': None, 'note': None,
            'steps': [{'id': 1, 'mode': 'independent', 'robot': 'jackal1', 'task': 'Pick box_b_001.',
                       'skills': ['navigate', 'pick'], 'location': 'shelf_box_b_001', 'item': 'box_b_001',
                       'resume': False}]}
    errors = check_plan(MissionPlan(**pick), fleet, items=sc.items, states=sc.states(fleet))
    assert any('payload is 3' in e for e in errors), errors


def test_s6r_redirect_mid_carry():
    sc = load_scenario('S6R')
    answers = [p.model_dump_json() for p in sc.reference_replans]
    sc, out, _ = _mission('S6R', answers)
    assert out.status == 'COMPLETED' and out.replans == 1, out.reason
    assert score_mission(out, sc) == []


def test_false_infeasible_is_caught():
    """Groq S5C 2026-12-21: 'mir1 is offline and husky1 is already assigned to another task'."""
    sc = load_scenario('S5C')
    fleet = sc.fleet_config()
    states = sc.states(fleet)
    states['mir1'] = {**states['mir1'], 'online': False}
    wrong = MissionPlan(task_type='infeasible', steps=[], multirobot_list=[], singlerobot_list=[],
                        infeasible_reason='box_d_006 is on shelf level 2 and only husky1 and mir1 can pick it; mir1 '
                                          'is offline and husky1 is already assigned to another task.')
    errors = check_plan(wrong, fleet, items=sc.items, states=states)
    assert len(errors) == 1 and 'husky1 (online) can pick box_d_006' in errors[0]
    for sid in ('S4', 'S4P', 'S5C2'):                     # the real infeasible answers stay valid
        s = load_scenario(sid)
        f = s.fleet_config()
        st = s.states(f)
        if sid == 'S5C2':
            st['jackal1'] = {**st['jackal1'], 'online': False}
        for p in list(s.expected.reference_plans) + list(s.reference_replans or []):
            if p.task_type == 'infeasible':
                assert check_plan(p, f, items=s.items, states=st) == [], sid
