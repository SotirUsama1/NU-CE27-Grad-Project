"""The operator console (tools/operator_console.py): sentence -> plan -> confirm -> mock robots; the world
carries over; a line typed during a mission replans. Fake LLM, no network."""
import importlib.util
import json
import os
import threading
import time

from benchmark.scenario import load_scenario
from planner.config import load_fleet
from planner.task_manager import find_items
from test_step7 import Fake

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('operator_console',
                                              os.path.join(HERE, '..', 'tools', 'operator_console.py'))
oc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oc)


def console(answers, replies, pace=0.0):
    out = []
    asks = iter(replies)
    c = oc.Console(load_fleet(), Fake(answers), log=None, robots=['husky1', 'mir1'], pace=pace,
                   ask=lambda prompt: next(asks), say=out.append)
    return c, out


def test_find_items_names_racks_zones():
    f = load_fleet()
    assert 'box_c_107' in find_items('the big box C-107 from zone C', f)
    both = find_items('the box from shelf A1 to the station and the box from shelf D1 to the dock', f)
    assert 'box_a_004' in both and 'box_d_006' in both                 # two racks share the cap
    assert 'box_a_117' in find_items('the small box from the bottom shelf of rack A5', f)  # easy boxes first


def test_sentence_to_robots_and_the_world_carries_over():
    s1 = load_scenario('S1').expected.reference_plans[0].model_dump_json()
    c, out = console([s1], ['y'])
    c.handle(load_scenario('S1').command)
    text = '\n'.join(out)
    assert 'mission COMPLETED' in text and 'run it?' not in text      # asked through `ask`, not printed
    assert c.session.items['box_a_004']['spawn_at'] == 'packing_station_1'
    assert c.session.states['husky1']['location'] == 'packing_station_1'
    assert c.session.states['jackal1']['online'] is False             # not in --robots
    # the next command starts from there: the moved boxes are part of the world the LLM sees
    items = c.session.mission_items('Bring the box from shelf C2 to the dock')
    assert items['box_a_004']['spawn_at'] == 'packing_station_1'


def test_declined_and_infeasible_plans_do_not_run():
    s4 = load_scenario('S4').expected.reference_plans[0].model_dump_json()
    c, out = console([s4], [])
    c.handle(load_scenario('S4').command)
    assert 'infeasible' in '\n'.join(out) and 'mission' not in '\n'.join(out)
    s1 = load_scenario('S1').expected.reference_plans[0].model_dump_json()
    c, out = console([s1], ['n'])
    c.handle(load_scenario('S1').command)
    assert not any('mission' in o for o in out)


def test_a_line_typed_during_the_mission_replans():
    sc = load_scenario('S6')
    answers = [sc.expected.reference_plans[0].model_dump_json()] + [p.model_dump_json() for p in sc.reference_replans]
    c, out = console(answers, ['y'], pace=0.02)                      # 50x real time: about 5 s
    # typed at about 130 s of mission time: husky1 carries box_a_004 then (S6's prepared replan expects that)
    threading.Thread(target=lambda: (time.sleep(2.6), c.lines.put(sc.script[0]['text'])), daemon=True).start()
    c.handle(sc.command)
    text = '\n'.join(out)
    assert '>>> to the planner: Cancel the delivery' in text
    assert 'replans 1' in text, text
    assert c.session.items['box_a_004']['spawn_at'] == 'packing_station_1'
    assert 'spawn_at' not in c.session.items['box_d_006']             # cancelled: still on its shelf


def test_console_words_during_a_mission_stay_in_the_console():
    """Gazebo test 2026-12-22: 'status' and 'quit' typed during a mission went to the LLM as human messages."""
    s1 = load_scenario('S1').expected.reference_plans[0].model_dump_json()
    c, out = console([s1], ['y'], pace=0.01)
    for word in ('status', 'quit'):
        c.lines.put(word)
    c.handle(load_scenario('S1').command)
    text = '\n'.join(out)
    assert 'to the planner' not in text and 'replans 0' in text
    assert 'it is still running' in text and c.quit_after
