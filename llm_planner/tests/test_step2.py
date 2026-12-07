"""Step 2 tests: static + dynamic prompt. Run: cd llm_planner && python3 -m pytest -q"""
import re

import pytest

from benchmark.scenario import load_scenario, snapshot_for
from planner.prompts import (ChatLine, Snapshot, TaskRow, build_dynamic_prompt, build_messages,
                             build_static_prompt, estimate_tokens, example_json_ok)

SCENARIOS = ['S1', 'S2', 'S4']


def _messages(name):
    sc = load_scenario(name)
    fleet = sc.fleet_config()
    return sc, fleet, build_messages(fleet, snapshot_for(sc, fleet), sc.extra_rules)


@pytest.mark.parametrize('name', SCENARIOS)
def test_prompt_mentions_only_this_fleet(name):
    sc, fleet, msgs = _messages(name)
    text = msgs[0]['content'] + msgs[1]['content']
    for robot in sc.fleet:
        assert robot in msgs[0]['content']
    for robot in ['husky1', 'husky2', 'jackal1', 'ur_arm_1', 'operator']:
        if robot not in sc.fleet:
            assert robot not in text, f'{robot} is not in {name} but appears in the prompt'


@pytest.mark.parametrize('name', SCENARIOS)
def test_items_and_command_in_dynamic_part(name):
    sc, fleet, msgs = _messages(name)
    user = msgs[1]['content']
    for item in sc.items:
        assert item in user
    assert sc.command in user
    assert user.count(sc.command) == 1


@pytest.mark.parametrize('name', SCENARIOS)
def test_every_place_in_prompt_exists_and_reference_places_are_listed(name):
    sc, fleet, msgs = _messages(name)
    places = re.search(r'## Places\n(.*?)\n\n', msgs[1]['content'], re.S).group(1)
    listed = {line[2:].split(':')[0] for line in places.splitlines()}
    assert listed <= set(fleet.locations)
    item_places = {it.get('pick_location') for it in sc.items.values()}
    for plan in sc.expected.reference_plans:
        for step in plan.steps:
            if step.location:
                assert step.location in listed or step.location in item_places, \
                    f'{step.location} is needed but not shown to the LLM'


def test_static_part_does_not_change_with_state():
    sc = load_scenario('S1')
    fleet = sc.fleet_config()
    a = build_messages(fleet, snapshot_for(sc, fleet))[0]['content']
    snap = snapshot_for(sc, fleet)
    snap.task_table = [TaskRow(step_id=1, robot='husky1', task='x', status='IN_PROGRESS')]
    snap.events = ['husky1: path blocked']
    b = build_messages(fleet, snap)[0]['content']
    assert a == b == build_static_prompt(fleet)


def test_removed_features_are_not_offered():
    sc, fleet, msgs = _messages('S2')
    static = msgs[0]['content']
    assert '"mixed"' not in static
    assert 'Team' not in static and 'coordinat' not in static.lower()
    assert '"reasoning"' not in static
    assert 'Do not add STOP steps' in static


def test_examples_in_prompt_are_valid_plans():
    assert example_json_ok()


def test_replanning_snapshot_renders_table_events_and_chat():
    sc = load_scenario('S2')
    fleet = sc.fleet_config()
    snap = Snapshot(
        time='08:03:10', robot_states=sc.states(fleet), items=sc.items,
        task_table=[TaskRow(step_id=1, robot='husky1', task='Go to receiving_dock and pick box_A_147.', status='COMPLETED'),
                    TaskRow(step_id=2, robot='jackal1', task='Go to receiving_dock.', status='INTERRUPTED')],
        events=['jackal1: Nav2 aborted after recoveries near aisle_C1_entry'],
        chat=[ChatLine(time=f'08:{i // 60:02d}:{i % 60:02d}', sender='human', text=f'line {i}') for i in range(55)],
        trigger='jackal1 reported INTERRUPTED on step 2.', trigger_kind='event')
    user = build_dynamic_prompt(fleet, snap)
    assert '| COMPLETED |' in user and '| INTERRUPTED |' in user
    assert 'EVENT to handle now' in user
    assert 'line 4]' not in user and 'line 4\n' not in user          # cap: last 50 lines of a very long mission
    assert 'line 5\n' in user and 'line 54\n' in user


def test_offline_robot_is_marked():
    sc = load_scenario('S4')
    fleet = sc.fleet_config()
    snap = snapshot_for(sc, fleet)
    snap.robot_states['husky2']['online'] = False
    assert 'husky2 (OFFLINE)' in build_dynamic_prompt(fleet, snap)


@pytest.mark.parametrize('name', SCENARIOS)
def test_prompt_size(name):
    _, _, msgs = _messages(name)
    total = sum(estimate_tokens(m['content']) for m in msgs)
    assert total < 4500, total     # real S4 prompt: 3,446 tokens (Gemini, 2026-11-30)


def test_racks_are_not_listed_as_places():
    sc, fleet, msgs = _messages('S2')
    places = msgs[1]['content'].split('## Places')[1].split('## Items')[0]
    assert 'rack_' not in places and 'jackal_drop_1' in places and 'packing_station_1' in places
