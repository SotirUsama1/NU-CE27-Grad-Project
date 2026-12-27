"""Step 5 tests: dispatcher + mock robots on the virtual clock (no ROS, no LLM)."""
import json

import pytest

from benchmark.scenario import load_scenario
from planner.dispatcher import run_plan
from planner.messages import TaskAssignment
from planner.robot_brain import BrainError, rule_program
from planner.schemas import MissionPlan


def _handoff():
    """The old S2 handoff (still valid on Feature/Hetro-World), on the new S2 box box_a_117."""
    from test_step1 import handoff_plan
    sc = load_scenario('S2')
    return sc, sc.fleet_config(), MissionPlan(**handoff_plan())


def _ref(name):
    sc = load_scenario(name)
    fleet = sc.fleet_config()
    return sc, fleet, sc.expected.reference_plans[0]


def _times(result, robot=None):
    """{step: (start, end)} from the rows."""
    return {r.step_id: (r.start, r.end) for r in result.rows if robot is None or r.robot == robot}


def test_s1_runs_in_parallel():
    sc, fleet, plan = _ref('S1')
    r = run_plan(fleet, plan, sc.items, sc.states(fleet))
    assert r.status == 'COMPLETED' and all(row.status == 'COMPLETED' for row in r.rows)
    assert r.item_at == {'box_a_004': 'packing_station_1', 'box_d_006': 'receiving_dock'}
    h1, h2 = r.busy_s['husky1'], r.busy_s['mir1']
    assert r.mission_time_s == pytest.approx(max(h1, h2), abs=0.5)      # the longest chain, not the sum
    assert r.parallelism > 1.8
    starts = {row.step_id: row.start for row in r.rows}
    assert starts[1] == starts[3] == 0.0                                  # both robots start at once


def test_s2_jackal_alone():
    sc, fleet, plan = _ref('S2')
    r = run_plan(fleet, plan, sc.items, sc.states(fleet))
    assert r.status == 'COMPLETED' and r.item_at == {'box_a_117': 'conveyor_south'}


def test_handoff_sequential_order_and_timing():
    sc, fleet, plan = _handoff()
    r = run_plan(fleet, plan, sc.items, sc.states(fleet))
    assert r.status == 'COMPLETED' and r.item_at == {'box_a_117': 'packing_station_1'}
    t = _times(r)
    for k in range(2, 6):
        assert t[k][0] >= t[k - 1][1]                     # each step starts after the previous one ended
    assert r.parallelism == 1.0
    assert 250 < r.mission_time_s < 600       # devvv handoff on box_a_009 took about 390 s of sim time


def test_s4_infeasible_sends_nothing():
    sc, fleet, plan = _ref('S4')
    r = run_plan(fleet, plan, sc.items, sc.states(fleet))
    assert r.status == 'NO_ACTION' and r.mission_time_s == 0 and r.timeline == []


def test_same_plan_same_timeline():
    sc, fleet, plan = _ref('S2')
    a = run_plan(fleet, plan, sc.items, sc.states(fleet))
    b = run_plan(fleet, plan, sc.items, sc.states(fleet))
    assert a.timeline == b.timeline


def test_robot_offline_is_detected():
    sc, fleet, plan = _handoff()
    r = run_plan(fleet, plan, sc.items, sc.states(fleet), faults={'jackal1': {'offline_at': 60}})
    assert r.status == 'INTERRUPTED' and r.offline == ['jackal1']
    assert 63.0 <= r.mission_time_s < 66.0                      # timeout 3 s + watchdog period
    assert any(e.kind == 'robot_offline' for e in r.events)
    snap = {t.step_id: t.status for t in r.snapshot}
    assert snap == {1: 'INTERRUPTED', 2: 'PENDING', 3: 'PENDING', 4: 'PENDING', 5: 'PENDING'}   # the failed step


def test_nav_failure_interrupts_and_keeps_completed_steps():
    sc, fleet, plan = _handoff()
    r = run_plan(fleet, plan, sc.items, sc.states(fleet), faults={'husky1': {'stuck_on_step': 5}})
    assert r.status == 'INTERRUPTED' and 'Failed to make progress' in r.trigger
    snap = {t.step_id: t.status for t in r.snapshot}
    assert [snap[k] for k in (1, 2, 3, 4)] == ['COMPLETED'] * 4 and snap[5] == 'INTERRUPTED'
    assert r.held_by == {'box_a_117': 'husky1'}                 # it still holds the box
    assert any(e.kind == 'nav_failed' for e in r.events)


def test_interruption_stops_the_other_robot():
    sc, fleet, plan = _ref('S1')
    r = run_plan(fleet, plan, sc.items, sc.states(fleet), faults={'mir1': {'stuck_on_step': 3}})
    assert r.status == 'INTERRUPTED'
    assert any(status == 'STOP SENT' and robot == 'husky1' for _, robot, _, status, _ in r.timeline)
    snap = {t.step_id: t.status for t in r.snapshot}
    assert snap[1] == 'IN_PROGRESS'                              # as it was when mir1 failed
    row1 = next(row for row in r.rows if row.step_id == 1)
    assert row1.status == 'INTERRUPTED' and 'STOPPED' in row1.detail


def test_mock_robots_enforce_the_real_rules():
    sc, fleet, plan = _handoff()
    too_far = plan.model_dump()
    too_far['steps'][1]['location'] = 'packing_station_1'        # jackal1 15.2 m with a box
    fleet.robot_specs['jackal1'].max_carry_trip_m = 10.0         # 45 m on Hetro-World: nothing is that far
    r = run_plan(fleet, MissionPlan(**too_far), sc.items, sc.states(fleet))
    fleet.robot_specs['jackal1'].max_carry_trip_m = 45.0
    assert r.status == 'INTERRUPTED' and 'TOO_FAR_WHILE_CARRYING' in r.trigger
    no_move = plan.model_dump()
    no_move['steps'] = [s for s in no_move['steps'] if s['id'] != 3]
    for i, s in enumerate(no_move['steps'], 1):
        s['id'] = i
    r = run_plan(fleet, MissionPlan(**no_move), sc.items, sc.states(fleet))
    assert r.status == 'INTERRUPTED' and 'occupied by jackal1' in r.trigger
    s4 = load_scenario('S4')
    f4 = s4.fleet_config()
    grab = MissionPlan(task_type='independent', singlerobot_list=['husky1'], steps=[
        {'id': 1, 'mode': 'independent', 'robot': 'husky1', 'task': 'pick it', 'skills': ['navigate', 'pick'],
         'location': 'shelf_box_a_082', 'item': 'box_a_082'}])
    r = run_plan(f4, grab, s4.items, s4.states(f4))
    assert r.status == 'INTERRUPTED' and 'NOT_REACHABLE' in r.trigger


def test_no_path_fault():
    sc, fleet, plan = _ref('S1')
    r = run_plan(fleet, plan, sc.items, sc.states(fleet), faults={'mir1': {'no_path_to': 'receiving_dock'}})
    assert r.status == 'INTERRUPTED' and 'valid path' in r.trigger
    assert any(e.kind == 'no_path' for e in r.events)


def test_rule_brain():
    fleet = load_scenario('S2').fleet_config()
    t = TaskAssignment(plan_id='p', step_id=2, robot='jackal1', task='x', skills=['navigate', 'carry', 'place'],
                       location='jackal_drop_1', item='box_a_117')
    assert [c.fn for c in rule_program(t, fleet).calls] == ['navigate_to', 'place']
    t2 = t.model_copy(update={'skills': ['sort'], 'location': None})
    with pytest.raises(BrainError):
        rule_program(t2, fleet)                                # nobody has sort_items


def test_mission_record_is_json():
    sc, fleet, plan = _ref('S1')
    rec = run_plan(fleet, plan, sc.items, sc.states(fleet)).record('S1-x-r1', scenario='S1', plan_ok=True)
    back = json.loads(json.dumps(rec))
    assert back['status'] == 'COMPLETED' and back['parallelism'] > 1.8 and back['completed_steps'] == 4


def test_robot_bug_does_not_hang_the_mission(monkeypatch):
    import planner.mock_robot as mr

    async def broken(self, item):
        raise KeyError('oops')
    monkeypatch.setattr(mr.MockRobot, '_pick', broken)
    sc, fleet, plan = _ref('S1')
    r = run_plan(fleet, plan, sc.items, sc.states(fleet))
    assert r.status == 'INTERRUPTED' and 'INTERNAL: KeyError' in r.trigger
