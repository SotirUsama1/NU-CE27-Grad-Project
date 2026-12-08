"""Step 4 tests: prompt versions, run records and the metrics table (fake LLM, no network)."""
import copy
import importlib.util
import json
import os

from benchmark.scenario import load_scenario, score
from planner.calllog import CallLog
from planner.llm_client import LLMClient
from planner.prompts import build_static_prompt, example_json_ok, prompt_version
from planner.task_manager import TaskManager

spec = importlib.util.spec_from_file_location(
    'metrics', os.path.join(os.path.dirname(__file__), '..', 'tools', 'metrics.py'))
metrics = importlib.util.module_from_spec(spec)
spec.loader.exec_module(metrics)


class Fake(LLMClient):
    def __init__(self, texts):
        super().__init__(provider='groq', sleep=lambda s: None)
        self.texts = list(texts)
        self._api_key = 'k'

    def send(self, body):
        return 200, {}, {'choices': [{'message': {'content': self.texts.pop(0)}}],
                         'usage': {'prompt_tokens': 3000, 'completion_tokens': 400,
                                   'prompt_tokens_details': {'cached_tokens': 1000}}}


def _s2_texts():
    sc = load_scenario('S2')
    good = sc.expected.reference_plans[0].model_dump()
    no_move = copy.deepcopy(good)
    no_move['steps'] = [s for s in no_move['steps'] if s['id'] != 3]
    for i, s in enumerate(no_move['steps'], 1):
        s['id'] = i
    return sc, json.dumps(good), json.dumps(no_move)


def test_example_sets_and_versions():
    fleet = load_scenario('S2').fleet_config()
    assert example_json_ok('v1') and example_json_ok('v2')
    v1, v2 = prompt_version(fleet), prompt_version(fleet, examples='v2')
    assert v1.startswith('v1-') and v2.startswith('v2-') and v1 != v2
    assert 'MOVES AWAY' in build_static_prompt(fleet, examples='v2')
    assert 'MOVES AWAY' not in build_static_prompt(fleet, examples='v1')
    assert prompt_version(fleet) == prompt_version(fleet)          # stable


def _run(sc, texts, log, tag, examples='v1'):
    fleet = sc.fleet_config()
    tm = TaskManager(fleet, Fake(texts), log=log, extra_rules=sc.extra_rules, run_tag=tag, examples=examples)
    res = tm.plan(sc.command, items=sc.items, states=sc.states(fleet))
    problems = score(res.plan, sc, fleet) if res.plan else ['no plan']
    log.write(res.run_record(tag, scenario=sc.id, passed=not problems, problems=problems))
    return res


def test_run_records_and_metrics(tmp_path):
    sc, good, no_move = _s2_texts()
    log = CallLog(str(tmp_path / 'a.jsonl'))
    _run(sc, [good], log, 'S2-1-r1')
    _run(sc, [no_move, good], log, 'S2-1-r2')
    _run(sc, [no_move, no_move, no_move], log, 'S2-1-r3')
    _run(sc, [good], log, 'S2-2-r1', examples='v2')
    recs = log.read()
    attempts = [r for r in recs if r['type'] == 'llm_attempt']
    assert all(r['prompt_version'].startswith(('v1-', 'v2-')) for r in attempts)

    rows = metrics.summarize(metrics.load_runs([str(tmp_path / 'a.jsonl')]))
    assert [r['prompt'][:2] for r in rows] == ['v1', 'v2']
    v1 = rows[0]
    assert v1['runs'] == 3 and v1['pass'] == '2/3' and v1['halluc'] == 2 and v1['first_ok'] == 1
    assert v1['retries_mean'] == 1.0
    assert ('no move-away (place occupied)', 2) in v1['top_errors']
    assert v1['tokens_mean'] == round((3400 + 6800 + 10200) / 3) and v1['cached_share'] == 0.33
    assert rows[1]['pass'] == '1/1'


def test_old_logs_without_run_lines(tmp_path):
    """Runs logged before step 4 have only attempt lines: rebuilt, ungraded, 'untagged'."""
    path = tmp_path / 'old.jsonl'
    old = [{'type': 'llm_attempt', 'run': 'S2-0900-r1', 'plan_id': 'p1', 'provider': 'groq', 'model': 'm',
            'n': 1, 'outcome': 'content_error', 'errors': ['step 3 (husky1): drives to x while jackal1 still stands there'],
            'latency_s': 2.0, 'rate_limit_wait_s': 5.0, 'prompt_tokens': 3000, 'completion_tokens': 500,
            'cached_tokens': None},
           {'type': 'llm_attempt', 'run': 'S2-0900-r1', 'plan_id': 'p1', 'provider': 'groq', 'model': 'm',
            'n': 2, 'outcome': 'ok', 'errors': [], 'latency_s': 1.0, 'rate_limit_wait_s': 0.0,
            'prompt_tokens': 3500, 'completion_tokens': 500, 'cached_tokens': None}]
    path.write_text('\n'.join(json.dumps(r) for r in old) + '\n')
    (row,) = metrics.summarize(metrics.load_runs([str(path)]))
    assert row['scenario'] == 'S2' and row['prompt'] == 'untagged' and row['pass'] == '-'
    assert row['halluc'] == 1 and row['retries_mean'] == 1 and row['llm_s_median'] == 3.0
    assert row['top_errors'] == [('no move-away (place occupied)', 1)]


def test_categories():
    assert metrics.categorize('step 1 (jackal1): one step picks or places, not both; split', 'content_error') \
        == 'pick+place in one step'
    assert metrics.categorize('step 2: picks box_a_009 at zone_a, but the box is at shelf_box_a_009',
                              'content_error') == 'pick at wrong place'
    assert metrics.categorize('no JSON object found in the answer', 'shape_error') == 'shape: no/broken JSON'
    assert metrics.categorize('steps.4.id: Field required', 'shape_error') == 'shape: schema'
