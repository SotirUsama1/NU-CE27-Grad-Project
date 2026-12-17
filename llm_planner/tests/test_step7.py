"""Step 7 tests: replanning loop, resume rule, relevance filter (fake LLM, mock robots, virtual clock)."""
import json
import time

import pytest

from benchmark.scenario import load_scenario, score_mission
from planner.config import check_plan, check_replan
from planner.dispatcher import Row
from planner.llm_client import LLMClient
from planner.messages import RobotEvent
from planner.mission import run_mission
from planner.relevance import relevance
from planner.schemas import MissionPlan
from planner.task_manager import TaskManager

REPLAN_SCENARIOS = ['S5A', 'S5B', 'S5C', 'S6', 'S5C2']


class Fake(LLMClient):
    def __init__(self, texts, delay_s=0.0):
        super().__init__(provider='groq', sleep=lambda s: None)
        self.texts, self.delay_s, self.bodies = list(texts), delay_s, []
        self._api_key = 'k'

    def send(self, body):
        self.bodies.append(body)
        if self.delay_s:
            time.sleep(self.delay_s)
        return 200, {}, {'choices': [{'message': {'content': self.texts.pop(0)}}],
                         'usage': {'prompt_tokens': 3000, 'completion_tokens': 400}}


def _mission(sid, answers, delay_s=0.0, **kw):
    sc = load_scenario(sid)
    fleet = sc.fleet_config()
    fake = Fake(answers, delay_s)
    tm = TaskManager(fleet, fake, extra_rules=sc.extra_rules)
    args = dict(faults=sc.faults, script=sc.script, initial_plan=sc.expected.reference_plans[0])
    args.update(kw)
    out = run_mission(fleet, tm, sc.command, sc.items, sc.states(fleet), **args)
    return sc, out, fake


@pytest.mark.parametrize('sid', REPLAN_SCENARIOS)
def test_reference_replans_pass(sid):
    sc = load_scenario(sid)
    sc_, out, _ = _mission(sid, [p.model_dump_json() for p in sc.reference_replans])
    assert score_mission(out, sc_) == []
    assert all(a.outcome == 'ok' for p in out.plans for a in p.attempts)


def test_local_recovery_costs_no_llm_call():
    sc, out, fake = _mission('S5A', [])
    assert out.status == 'COMPLETED' and out.replans == 0 and fake.bodies == []
    assert out.events_filtered_out == 2
    assert out.mission_time_s == pytest.approx(215.6 + 20.0, abs=0.5)    # S1 + one local recovery


def test_replan_prompt_has_task_table_world_and_command():
    sc = load_scenario('S5B')
    _, out, fake = _mission('S5B', [p.model_dump_json() for p in sc.reference_replans])
    user = fake.bodies[0]['messages'][1]['content']
    assert '| husky1 | INTERRUPTED |' in user and '| mir1 | IN_PROGRESS |' in user and '| COMPLETED |' in user
    assert 'box_a_004: 2 kg, 0.4x0.5x0.3 m, held by husky1' in user
    assert sc.command in user and 'EVENT to handle now' in user


def test_missing_resume_is_caught_and_retried():
    sc = load_scenario('S5B')
    good = sc.reference_replans[0].model_dump()
    bad = json.loads(json.dumps(good))
    bad['steps'][0]['resume'] = False                        # mir1 not resumed
    _, out, fake = _mission('S5B', [json.dumps(bad), json.dumps(good)])
    first = out.plans[0].attempts[0]
    assert first.outcome == 'content_error' and any('must continue that task' in e for e in first.errors)
    assert out.status == 'COMPLETED' and out.plans[0].retries == 1
    assert 'must continue that task' in fake.bodies[1]['messages'][-1]['content']


def test_resume_only_for_in_progress():
    snap = [Row(1, 'husky1', 'pick box one', 'independent', status='COMPLETED'),
            Row(2, 'mir1', 'pick box two', 'independent', status='IN_PROGRESS')]
    step = lambda i, robot, resume: {'id': i, 'mode': 'independent', 'robot': robot, 'task': 'do something',
                                     'skills': ['navigate'], 'location': 'home_mir1', 'resume': resume}
    both = MissionPlan(task_type='independent', singlerobot_list=['husky1', 'mir1'],
                       steps=[step(1, 'mir1', True), step(2, 'husky1', True)])
    errors = check_replan(both, snap, trigger_row=None, offline=[], trigger_kind='event')
    assert len(errors) == 1 and 'husky1' in errors[0] and 'only for a task that was IN_PROGRESS' in errors[0]
    home = MissionPlan(task_type='independent', singlerobot_list=['mir1'], steps=[step(1, 'mir1', False)])
    assert any('mir1 was IN_PROGRESS' in e for e in check_replan(home, snap, None, [], 'event'))
    assert check_replan(home, snap, None, [], 'command') == []          # a human may change its task
    assert check_replan(home, snap, None, ['mir1'], 'event') == []    # offline: nothing to resume
    assert check_replan(home, snap, 2, [], 'event') == []               # its step is the one that failed


def test_offline_robot_blocks_its_place():
    sc = load_scenario('S1')
    fleet = sc.fleet_config()
    states = sc.states(fleet)
    states['mir1'] = {**states['mir1'], 'location': 'shelf_box_d_006', 'online': False}
    plan = MissionPlan(task_type='independent', singlerobot_list=['husky1'], steps=[
        {'id': 1, 'mode': 'independent', 'robot': 'husky1', 'task': 'pick', 'skills': ['navigate', 'pick'],
         'location': 'shelf_box_d_006', 'item': 'box_d_006'}])
    errors = check_plan(plan, fleet, items=sc.items, states=states)
    assert any('stands OFFLINE' in e for e in errors), errors


def test_relevant_camera_event_and_no_action_continues():
    """A camera event at a place a remaining step uses triggers a replan; the LLM says no_action;
    the interrupted plan continues (mir1 resumed) and the mission completes."""
    script = [{'t': 60, 'kind': 'camera', 'event': 'obstacle_seen', 'location': 'receiving_dock',
               'text': 'a small cart near receiving_dock, not in the way of the drop spot'}]
    no_action = json.dumps({'task_type': 'no_action', 'steps': [], 'multirobot_list': [], 'singlerobot_list': [],
                            'infeasible_reason': None, 'note': 'the cart does not block the drop spot'})
    sc, out, fake = _mission('S1', [no_action], faults={}, script=script)
    assert out.replans == 1 and out.replan_triggers[0].startswith('event: event (camera)')
    assert out.status == 'COMPLETED'
    assert out.item_at == {'box_a_004': 'packing_station_1', 'box_d_006': 'receiving_dock'}
    second = out.runs[1]
    assert any(r.status == 'COMPLETED' for r in second.rows)
    assert any('[resume]' in t[4] for t in second.timeline if t[3] == 'SENT')


def test_gives_up_after_max_replans():
    """A route that stays blocked: every replan fails again."""
    sc = load_scenario('S1')
    retry = json.dumps({'task_type': 'independent', 'multirobot_list': [], 'singlerobot_list': ['husky1', 'mir1'],
                        'infeasible_reason': None, 'note': None, 'steps': [
                            {'id': 1, 'mode': 'independent', 'robot': 'husky1', 'task': 'continue the delivery',
                             'skills': ['navigate', 'carry', 'place'], 'location': 'packing_station_1',
                             'item': 'box_a_004', 'resume': True},
                            {'id': 2, 'mode': 'independent', 'robot': 'mir1', 'task': 'deliver again',
                             'skills': ['navigate', 'carry', 'place'], 'location': 'receiving_dock',
                             'item': 'box_d_006', 'resume': False}]})
    _, out, _ = _mission('S1', [retry], faults={'mir1': {'no_path_to': 'receiving_dock'}}, max_replans=1)
    assert all(p.first_outcome == 'ok' for p in out.plans)
    assert out.status == 'FAILED' and 'after 1 replans' in out.reason and out.replans == 1
    # the same plan after the second failure at the same place is rejected (Gazebo 2026-12-18: mir1 got its
    # unreachable shelf 4 times while husky1 stood idle)
    _, out, _ = _mission('S1', [retry] * 4, faults={'mir1': {'no_path_to': 'receiving_dock'}}, max_replans=3)
    second = out.plans[1]
    assert second.first_outcome == 'content_error'
    assert any('mir1 failed 2 times at receiving_dock' in e for a in second.attempts for e in a.errors)
    assert out.status == 'FAILED' and 'replanning failed' in out.reason


def test_llm_time_is_added_to_mission_time():
    sc = load_scenario('S5B')
    _, fast, _ = _mission('S5B', [p.model_dump_json() for p in sc.reference_replans])
    _, slow, _ = _mission('S5B', [p.model_dump_json() for p in sc.reference_replans], delay_s=0.3)
    assert slow.replan_llm_s[0] >= 0.3
    assert slow.mission_time_s - fast.mission_time_s == pytest.approx(slow.replan_llm_s[0] - fast.replan_llm_s[0], abs=0.05)


def test_relevance_rules():
    class S:
        def __init__(self, robot, location=None, item=None):
            self.robot, self.location, self.item = robot, location, item
    steps = [S('husky1', 'packing_station_1', 'box_a_004')]
    ev = lambda kind, **kw: RobotEvent(source=kw.pop('source', 'camera'), kind=kind, text=kw.pop('text', 'x'), **kw)
    assert relevance(ev('nav_recovered', robot='husky1'), steps)[0] is False
    assert relevance(ev('person_seen', location='zone_c'), steps)[0] is False
    assert relevance(ev('obstacle_seen', location='packing_station_1'), steps)[0] is True
    assert relevance(ev('obstacle_seen', text='box_a_004 fell off'), steps)[0] is True
    assert relevance(ev('nav_failed', source='robot', robot='husky1'), steps)[0] is True


def test_mission_record():
    sc = load_scenario('S5C')
    _, out, _ = _mission('S5C', [p.model_dump_json() for p in sc.reference_replans])
    rec = json.loads(json.dumps(out.record('S5C-x-r1', scenario='S5C', source='fake', faults=sc.faults)))
    assert rec['status'] == 'COMPLETED' and rec['replans'] == 1 and rec['offline'] == ['mir1']
    assert rec['replan_triggers'][0].startswith('event: step 3 (mir1): robot offline')


def test_failed_robot_gets_resume_false():
    """Groq S5B 2/3 first answers: resume true on the failed robot's own task (2026-12-08)."""
    snap = [Row(2, 'husky1', 'carry box one', 'independent', status='INTERRUPTED'),
            Row(3, 'mir1', 'pick box two', 'independent', status='IN_PROGRESS')]
    step = lambda i, robot, resume: {'id': i, 'mode': 'independent', 'robot': robot, 'task': 'do something',
                                     'skills': ['navigate'], 'location': 'home_' + robot, 'resume': resume}
    plan = MissionPlan(task_type='independent', singlerobot_list=['husky1', 'mir1'],
                       steps=[step(1, 'husky1', True), step(2, 'mir1', True)])
    errors = check_replan(plan, snap, trigger_row=2, offline=[], trigger_kind='event')
    assert len(errors) == 1 and 'task failed (INTERRUPTED)' in errors[0] and '"resume": false' in errors[0]


def test_robot_left_holding_a_box_is_caught():
    """Groq S6 run 3: the cancel command made it drop husky1's delivery; husky1 kept box_a_004 (2026-12-08)."""
    sc = load_scenario('S6')
    fleet = sc.fleet_config()
    items = {k: dict(v) for k, v in sc.items.items()}
    items['box_a_004']['on'] = 'husky1'
    home = {'id': 1, 'mode': 'independent', 'robot': 'mir1', 'task': 'Go to home_mir1.',
            'skills': ['navigate'], 'location': 'home_mir1', 'resume': False}
    plan = MissionPlan(task_type='independent', singlerobot_list=['mir1'], steps=[home])
    errors = check_plan(plan, fleet, items=items, states=sc.states(fleet))
    assert any('husky1 still holds box_a_004 at the end of the plan' in e for e in errors), errors
    deliver = {'id': 1, 'mode': 'independent', 'robot': 'husky1', 'task': 'Carry box_a_004 to the station.',
               'skills': ['navigate', 'carry', 'place'], 'location': 'packing_station_1', 'item': 'box_a_004',
               'resume': True}
    plan = MissionPlan(task_type='independent', singlerobot_list=['husky1', 'mir1'],
                       steps=[deliver, {**home, 'id': 2}])
    assert check_plan(plan, fleet, items=items, states=sc.states(fleet)) == []
    states = sc.states(fleet)                       # an offline robot cannot put it down: no error for it
    states['husky1'] = {**states['husky1'], 'online': False}
    plan = MissionPlan(task_type='independent', singlerobot_list=['mir1'], steps=[home])
    assert not any('still holds' in e for e in check_plan(plan, fleet, items=items, states=states))
