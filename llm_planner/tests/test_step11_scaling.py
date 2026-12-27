"""Scenario 7: fleet scaling by configuration only (planner/scale.py) and the five phrasings (S7B1-5)."""
import importlib.util
import json
import os

import pytest

from benchmark.scenario import load_scenario, score
from planner.config import check_plan
from planner.prompts import build_static_prompt, prompt_version
from planner.scale import SIZES, scale_fleet
from planner.schemas import MissionPlan

HERE = os.path.dirname(os.path.abspath(__file__))


def base():
    return load_scenario('S1H').fleet_config()


@pytest.mark.parametrize('n', SIZES)
def test_every_size_is_a_valid_fleet(n):
    f = scale_fleet(base(), n)
    assert len(f.robot_names) == n
    for block in ('robot_capabilities', 'robot_morphology', 'robot_states', 'robot_specs'):
        assert set(getattr(f, block)) == set(f.robot_names)
    for r in f.robot_names:
        assert f.robot_states[r]['location'] in f.locations
    homes = [f.robot_states[r]['location'] for r in f.robot_names]
    assert len(set(homes)) == n                                   # no two robots start on one place
    text = build_static_prompt(f, [], 'v2')
    assert all(f'- {r}:' in text for r in f.robot_names)


def test_rules_name_every_robot_of_a_type():
    f = scale_fleet(base(), 12)
    rules = ' '.join(f.task_specific_rules)
    assert 'husky1, husky2, husky3 or husky4' in rules
    assert 'jackal1, jackal2, jackal3 and jackal4 can each drive at most 45 m' in rules
    assert 'husky1, mir1, husky2, mir2, husky3, mir3, husky4 and mir4 from level 2' in rules


def test_base_fleet_and_prompt_version_unchanged():
    f = scale_fleet(base(), 3)
    assert f.robot_names == ['husky1', 'jackal1', 'mir1']
    assert prompt_version(load_scenario('S1').fleet_config(), None, 'v2') == 'v2-2a8bcf2c'


def test_a_clone_can_do_its_types_work():
    sc = load_scenario('S1H')
    f = scale_fleet(base(), 5)
    p = json.loads(sc.expected.reference_plans[0].model_dump_json())
    for s in p['steps']:
        if s['item'] == 'box_c_107':
            s['robot'] = 'husky2'                                 # the clone lifts the tall box
    p['singlerobot_list'] = list(dict.fromkeys(s['robot'] for s in p['steps']))
    plan = MissionPlan(**p)
    states = {r: dict(v) for r, v in f.robot_states.items()}
    assert check_plan(plan, f, items=sc.items, states=states) == []
    spec = importlib.util.spec_from_file_location('run_scaling', os.path.join(HERE, '..', 'tools', 'run_scaling.py'))
    rs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rs)
    assert rs.grade(plan, f, sc, states) == []
    two = scale_fleet(base(), 2)                                 # mir1 is not in the 2-robot fleet
    assert any('mir1' in e for e in rs.grade(plan, two, sc, {r: dict(v) for r, v in two.robot_states.items()}))


@pytest.mark.parametrize('i', range(1, 6))
def test_phrasings_share_the_s1h_answer(i):
    sc = load_scenario(f'S7B{i}')
    s1h = load_scenario('S1H')
    assert sc.command != s1h.command and sc.items == s1h.items
    fleet = sc.fleet_config()
    assert score(s1h.expected.reference_plans[0], sc, fleet) == []


def test_scaling_redoes_unanswered_runs(tmp_path):
    spec = importlib.util.spec_from_file_location('run_scaling', os.path.join(HERE, '..', 'tools', 'run_scaling.py'))
    rs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rs)
    p = tmp_path / 's7a.jsonl'
    p.write_text('\n'.join(json.dumps(r) for r in [
        {'type': 'run', 'scenario': 'S7A-2', 'ok': True, 'attempt_outcomes': ['ok'], 'passed': True},
        {'type': 'run', 'scenario': 'S7A-2', 'ok': False, 'attempt_outcomes': ['api_error']},
        {'type': 'run', 'scenario': 'S7A-3', 'ok': False, 'attempt_outcomes': ['api_error', 'api_error']}]) + '\n')
    assert rs.done(str(p)) == {'S7A-2': 1}
