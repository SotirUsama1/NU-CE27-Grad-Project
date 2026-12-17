"""Step 3 tests: LLM client + Task Manager, with a fake LLM (no network, no API key)."""
import json
import os

import pytest

from benchmark.scenario import load_scenario, score
from planner.calllog import CallLog
from planner.llm_client import LLMClient, LLMError, _parse_seconds, load_env
from planner.task_manager import TaskManager, extract_json, find_items


class FakeClient(LLMClient):
    """Replays scripted HTTP answers: each item is (status, headers, body) or a plain string (= 200 with that text)."""

    def __init__(self, script, provider='gemini'):
        super().__init__(provider=provider, sleep=self._sleep)
        self.script = list(script)
        self.bodies = []
        self.slept = []
        self._api_key = 'test-key'

    def _sleep(self, s):
        self.slept.append(s)

    def send(self, body):
        self.bodies.append(json.loads(json.dumps(body)))
        item = self.script.pop(0)
        if isinstance(item, str):
            return 200, {}, {'model': self.model, 'choices': [{'message': {'content': item}, 'finish_reason': 'stop'}],
                             'usage': {'prompt_tokens': 2700, 'completion_tokens': 300,
                                       'prompt_tokens_details': {'cached_tokens': 2000}}}
        return item


def _s2():
    sc = load_scenario('S2')
    good = sc.expected.reference_plans[0].model_dump_json()
    return sc, sc.fleet_config(), good


def _tm(sc, fleet, client, tmp_path=None):
    log = CallLog(str(tmp_path / 'calls.jsonl')) if tmp_path else None
    return TaskManager(fleet, client, log=log, extra_rules=sc.extra_rules)


def test_good_first_answer(tmp_path):
    sc, fleet, good = _s2()
    client = FakeClient([good])
    res = _tm(sc, fleet, client, tmp_path).plan(sc.command, items=sc.items, states=sc.states(fleet))
    assert res.ok and res.first_outcome == 'ok' and res.retries == 0
    assert score(res.plan, sc, fleet) == []
    assert res.tokens == {'prompt': 2700, 'completion': 300, 'reasoning': None, 'cached': 2000}
    lines = CallLog(str(tmp_path / 'calls.jsonl')).read()
    assert len(lines) == 1 and lines[0]['outcome'] == 'ok' and lines[0]['n'] == 1


def test_request_body():
    client = FakeClient([])
    body = client.body([{'role': 'user', 'content': 'x'}])
    assert body['temperature'] == 0
    assert body['response_format'] == {'type': 'json_object'}
    assert body['model'] == client.model and body['reasoning_effort'] == 'low'


def test_code_fence_is_accepted_but_marked():
    sc, fleet, good = _s2()
    res = _tm(sc, fleet, FakeClient(['Here you go:\n```json\n' + good + '\n```'])).plan(
        sc.command, items=sc.items, states=sc.states(fleet))
    assert res.ok and res.attempts[0].extracted


def test_shape_error_then_fixed():
    sc, fleet, good = _s2()
    client = FakeClient(['Sure! I would send husky1 first.', good])
    res = _tm(sc, fleet, client).plan(sc.command, items=sc.items, states=sc.states(fleet))
    assert res.ok and res.first_outcome == 'shape_error' and res.retries == 1
    retry_msgs = client.bodies[1]['messages']
    assert retry_msgs[-2]['role'] == 'assistant' and 'Sure!' in retry_msgs[-2]['content']
    assert 'no JSON object' in retry_msgs[-1]['content']


def test_pydantic_error_is_shape_error():
    sc, fleet, good = _s2()
    bad = json.loads(good)
    bad['task_type'] = 'parallel'
    res = _tm(sc, fleet, FakeClient([json.dumps(bad), good])).plan(sc.command, items=sc.items,
                                                                    states=sc.states(fleet))
    assert res.first_outcome == 'shape_error' and any('task_type' in e for e in res.attempts[0].errors)


def test_hallucination_then_fixed():
    sc, fleet, good = _s2()
    bad = json.loads(good)
    bad['steps'][0]['robot'] = 'husky1'                  # husky1 cannot reach level 1 (jackal1's easy box)
    bad['multirobot_list'] = ['husky1', 'jackal1']
    client = FakeClient([json.dumps(bad), good])
    res = _tm(sc, fleet, client).plan(sc.command, items=sc.items, states=sc.states(fleet))
    assert res.ok and res.first_outcome == 'content_error'
    assert 'not an easy shelf box' in client.bodies[1]['messages'][-1]['content']


def test_gives_up_after_two_retries(tmp_path):
    sc, fleet, _ = _s2()
    client = FakeClient(['nope', 'still nope', 'no'])
    res = _tm(sc, fleet, client, tmp_path).plan(sc.command, items=sc.items, states=sc.states(fleet))
    assert not res.ok and res.plan is None and len(res.attempts) == 3
    assert [r['n'] for r in CallLog(str(tmp_path / 'calls.jsonl')).read()] == [1, 2, 3]


def test_rate_limit_wait_is_counted_apart():
    sc, fleet, good = _s2()
    client = FakeClient([(429, {'retry-after': '2'}, {'error': {'message': 'rate limit'}}), good])
    res = _tm(sc, fleet, client).plan(sc.command, items=sc.items, states=sc.states(fleet))
    assert res.ok and client.slept == [2.5] and res.attempts[0].rate_limit_wait_s == 2.5
    assert res.llm_latency_s < 1.0


def test_bad_key_is_api_error():
    sc, fleet, _ = _s2()
    client = FakeClient([(401, {}, {'error': {'message': 'invalid api key'}})])
    res = _tm(sc, fleet, client).plan(sc.command, items=sc.items, states=sc.states(fleet))
    assert not res.ok and res.first_outcome == 'api_error' and 'API key rejected' in res.attempts[0].errors[0]


def test_unknown_model_message():
    client = FakeClient([(404, {}, {'error': {'message': 'models/x is not found'}})])
    with pytest.raises(LLMError, match='not found'):
        client.chat([{'role': 'user', 'content': 'x'}])


def test_missing_key(monkeypatch, tmp_path):
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    monkeypatch.setattr('planner.llm_client.ENV_FILE', str(tmp_path / 'none.env'))
    with pytest.raises(LLMError, match='GEMINI_API_KEY'):
        LLMClient(provider='gemini').api_key


def test_mission_chat_history():
    sc, fleet, good = _s2()
    client = FakeClient([good, good])
    tm = _tm(sc, fleet, client)
    tm.plan(sc.command, items=sc.items, states=sc.states(fleet))
    tm.plan('Actually, use husky1 for everything.', items=sc.items, states=sc.states(fleet))
    second_user = client.bodies[1]['messages'][1]['content']
    assert sc.command in second_user and 'task_manager: plan' in second_user
    tm.new_mission()
    assert tm.chat == []


def test_extract_json():
    assert extract_json('{"a": 1}') == ({'a': 1}, False, '')
    assert extract_json('text {"a": 1} text')[0] == {'a': 1}
    assert extract_json('[1, 2]')[0] is None
    assert 'broken JSON' in extract_json('{"a": }')[2]


def test_parse_seconds():
    assert _parse_seconds('2') == 2
    assert _parse_seconds('7.66s') == pytest.approx(7.66)
    assert _parse_seconds('2m59.56s') == pytest.approx(179.56)
    assert _parse_seconds('120ms') == pytest.approx(0.12)


def test_load_env(tmp_path, monkeypatch):
    env = tmp_path / '.env'
    env.write_text('# keys\nGROQ_API_KEY="abc"\nGEMINI_API_KEY=from_file\n')
    monkeypatch.delenv('GROQ_API_KEY', raising=False)
    monkeypatch.setenv('GEMINI_API_KEY', 'from_shell')
    load_env(str(env))
    assert os.environ['GROQ_API_KEY'] == 'abc' and os.environ['GEMINI_API_KEY'] == 'from_shell'


def test_find_items():
    fleet = load_scenario('S1').fleet_config()
    assert set(find_items('move box_a_147 and BOX_C_012', fleet)) == {'box_a_147', 'box_c_012'}
    c2 = find_items('bring a small part from shelf C2', fleet)
    assert c2 and all(it['rack'].startswith('rack_c2_') for it in c2.values())
    assert all(it['rack'] == 'rack_a4_0' for it in find_items('rack_a4_0 top shelf', fleet).values())
    assert find_items('go home', fleet) == {}


def test_overload_backoff_and_wait_is_recorded_on_failure():
    sc, fleet, _ = _s2()
    busy = (503, {}, {'error': {'message': 'This model is currently experiencing high demand.'}})
    client = FakeClient([busy] * 5)
    res = _tm(sc, fleet, client).plan(sc.command, items=sc.items, states=sc.states(fleet))
    assert client.slept == [5.0, 15.0, 30.0, 60.0]
    assert res.first_outcome == 'api_error' and res.attempts[0].rate_limit_wait_s == 110.0
    assert '110 s of waiting' in res.attempts[0].errors[0]


def test_reasoning_tokens_are_read():
    sc, fleet, good = _s2()
    client = FakeClient([(200, {}, {'choices': [{'message': {'content': good}}],
                                    'usage': {'prompt_tokens': 3446, 'completion_tokens': 93,
                                              'completion_tokens_details': {'reasoning_tokens': 850}}})])
    res = _tm(sc, fleet, client).plan(sc.command, items=sc.items, states=sc.states(fleet))
    assert res.tokens['reasoning'] == 850 and res.tokens['prompt'] == 3446


def test_requests_name_themselves_and_1010_message(monkeypatch):
    """Groq's firewall blocks Python's default user agent (HTTP 403, error code 1010)."""
    import io
    import urllib.error
    import planner.llm_client as lc
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen['ua'] = req.get_header('User-agent')
        raise urllib.error.HTTPError(req.full_url, 403, 'Forbidden', {}, io.BytesIO(b'error code: 1010'))

    monkeypatch.setattr(lc.urllib.request, 'urlopen', fake_urlopen)
    client = LLMClient(provider='groq', sleep=lambda s: None)
    client._api_key = 'k'
    with pytest.raises(LLMError, match='firewall'):
        client.chat([{'role': 'user', 'content': 'x'}])
    assert seen['ua'] == lc.USER_AGENT and 'urllib/3' not in seen['ua'].lower()
