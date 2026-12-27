"""The browser console (tools/web_console.py): the page is served, a sentence becomes a plan, Run carries it
out on mock robots, the state the page polls shows robots, steps and the moved boxes. Fake LLM, no network."""
import importlib.util
import json
import os
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

from benchmark.scenario import load_scenario
from planner.config import load_fleet
from test_step7 import Fake

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('web_console', os.path.join(HERE, '..', 'tools', 'web_console.py'))
wc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wc)


def serve(answers):
    app = wc.WebConsole(load_fleet(), Fake(answers), log=None, robots=['husky1', 'mir1'], pace=0.0)
    srv = ThreadingHTTPServer(('127.0.0.1', 0), wc.make_handler(app))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{srv.server_address[1]}'

    def get(path):
        with urllib.request.urlopen(base + path, timeout=5) as r:
            return r.read()

    def post(path, body=None):
        req = urllib.request.Request(base + path, data=json.dumps(body or {}).encode(), method='POST',
                                     headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    return app, srv, get, post


def wait(get, phase, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        s = json.loads(get('/api/state'))
        if s['phase'] == phase:
            return s
        time.sleep(0.05)
    raise AssertionError(f'never reached {phase}: {s["phase"]}')


def test_page_plan_run_and_state():
    sc = load_scenario('S1')
    app, srv, get, post = serve([sc.expected.reference_plans[0].model_dump_json()])
    try:
        assert b'Warehouse mission console' in get('/')
        assert post('/api/run')['ok'] is False                         # nothing to run yet
        assert post('/api/command', {'text': sc.command})['ok']
        s = wait(get, 'confirm')
        assert s['plan']['steps'] and all(x['status'] == 'PENDING' and x['mode'] for x in s['plan']['steps'])
        assert s['plan']['type'] in ('independent', 'sequential')
        assert post('/api/run')['ok']
        s = wait(get, 'idle')
        assert s['result']['status'] == 'COMPLETED'
        assert all(x['status'] == 'COMPLETED' for x in s['plan']['steps'])
        assert any(m['box'] == 'A-004' and m['at'] == 'Packing Station 1' for m in s['moved'])
        rb = {r['name']: r for r in s['robots']}
        assert rb['jackal1']['online'] is False and rb['husky1']['arm'] == 'UR10E'
        assert rb['husky1']['steps'] and rb['husky1']['steps_done'] == rb['husky1']['steps']
        texts = [e['kind'] for e in s['log']]
        assert 'you' in texts and 'done' in texts
        later = json.loads(get(f"/api/state?since={s['log'][-1]['n']}"))
        assert later['log'] == []                                       # only new log lines are sent
    finally:
        srv.shutdown()


def test_infeasible_and_cancel():
    s4 = load_scenario('S4')
    s1 = load_scenario('S1')
    app, srv, get, post = serve([s4.expected.reference_plans[0].model_dump_json(),
                                 s1.expected.reference_plans[0].model_dump_json()])
    try:
        post('/api/command', {'text': s4.command})
        s = wait(get, 'idle')
        assert s['plan']['type'] == 'infeasible' and s['result'] is None
        post('/api/command', {'text': s1.command})
        wait(get, 'confirm')
        assert post('/api/cancel')['ok']
        s = wait(get, 'idle')
        assert s['plan'] is None and s['moved'] == []
    finally:
        srv.shutdown()


def test_nice_names():
    assert wc.nice('box_c_107') == 'C-107' and wc.nice('packing_station_1') == 'Packing Station 1'


def test_a_change_sent_during_the_mission_replans():
    sc = load_scenario('S6')
    answers = [sc.expected.reference_plans[0].model_dump_json()] + [p.model_dump_json() for p in sc.reference_replans]
    app, srv, get, post = serve(answers)
    app.c.pace = 0.02
    try:
        post('/api/command', {'text': sc.command})
        wait(get, 'confirm')
        post('/api/run')
        s = wait(get, 'running')
        busy = [r for r in s['robots'] if r['online']]
        assert busy                                                    # the cards are filled while it runs
        time.sleep(2.6)                                                # about 130 s of mission time, as in step 15
        assert post('/api/command', {'text': sc.script[0]['text']})['ok']
        s = wait(get, 'idle', timeout=60)
        assert s['result']['status'] == 'COMPLETED' and s['result']['replans'] == 1, s['result']
        assert any(m['box'] == 'A-004' for m in s['moved']) and not any(m['box'] == 'D-006' for m in s['moved'])
    finally:
        srv.shutdown()


def test_a_sentence_naming_racks_stays_small():
    """Web console, Gazebo 2026-12-23: "rack A5" found 30 boxes and Groq refused the request (9,937 tokens over
    its 8,000 a minute). Now: the pickable boxes of each rack named (3 at most) and 1 or 2 others."""
    from planner.task_manager import find_items
    f = load_fleet()
    a5 = find_items('Bring the small box from the bottom shelf of rack A5 to the south conveyor', f)
    assert 'box_a_117' in a5 and len(a5) <= 4
    c1 = find_items('Bring the box from shelf C1 to Packing Station 1', f)
    assert 1 <= len(c1) <= 2                                           # enough for the LLM to explain "cannot"
    three = find_items('Bring the big box C-107 to Packing Station 1, the box from shelf D1 to the Receiving Dock '
                       'and the small box from the bottom shelf of rack A5 to the south conveyor', f)
    assert {'box_c_107', 'box_a_117'} <= set(three) and len(three) <= 10
