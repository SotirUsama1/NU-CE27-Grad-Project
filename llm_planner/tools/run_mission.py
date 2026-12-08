#!/usr/bin/env python3
"""Plan a scenario with the LLM, then run the plan on mock robots (step 5; no ROS, no Gazebo).

    cd llm_planner
    python3 tools/run_mission.py S2                           # LLM plan (default provider), then mock run
    python3 tools/run_mission.py S2 --provider groq --runs 3
    python3 tools/run_mission.py S2 --reference               # the scenario's reference plan, no LLM call
    python3 tools/run_mission.py S2 --reference --fault jackal1:offline_at=60
    python3 tools/run_mission.py S2 --reference --fault husky1:stuck_on_step=5
    python3 tools/run_mission.py S1 --reference --pace 0.02   # watch it: 50x faster than real time

Prints the timeline in sim seconds. Each run adds a 'run' line (planning) and a 'mission' line
(execution) to logs/<date>.jsonl, which tools/metrics.py reads.
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
from benchmark.scenario import load_scenario, score  # noqa: E402
from planner.calllog import CallLog  # noqa: E402
from planner.dispatcher import run_plan  # noqa: E402
from planner.llm_client import LLMClient, LLMError  # noqa: E402
from planner.task_manager import TaskManager  # noqa: E402


def parse_faults(items):
    faults = {}
    for item in items or []:
        robot, _, kv = item.partition(':')
        key, _, value = kv.partition('=')
        try:
            value = float(value) if key == 'offline_at' else int(value) if key == 'stuck_on_step' else value
        except ValueError:
            sys.exit(f'bad --fault {item!r}')
        faults.setdefault(robot, {})[key] = value
    return faults


def show(result):
    for t, robot, step, status, detail in result.timeline:
        step_s = f'step {step}' if step is not None else '      '
        print(f'  [{t:7.1f} s] {robot:8s} {step_s:7s} {status:12s} {detail}')
    print(f'  -> {result.status} after {result.mission_time_s:.1f} s sim time; '
          f'parallel work {result.parallelism}x; busy: '
          + ', '.join(f'{r} {s:.0f} s' for r, s in result.busy_s.items()))
    if result.trigger:
        print(f'  trigger: {result.trigger}')
        print('  task table at that moment: '
              + ', '.join(f'{r.step_id}:{r.robot}:{r.status}' for r in result.snapshot))
    print(f'  boxes: {result.item_at}' + (f', held: {result.held_by}' if result.held_by else ''))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('scenario')
    ap.add_argument('--provider')
    ap.add_argument('--model')
    ap.add_argument('--runs', type=int, default=1)
    ap.add_argument('--reference', action='store_true', help="use the scenario's reference plan (no LLM)")
    ap.add_argument('--fault', action='append', help='robot:key=value, e.g. jackal1:offline_at=60')
    ap.add_argument('--pace', type=float, default=0.0, help='real seconds per sim second (0 = instant)')
    ap.add_argument('--log', default=os.path.join(HERE, '..', 'logs', time.strftime('%Y-%m-%d') + '.jsonl'))
    a = ap.parse_args()

    sc = load_scenario(a.scenario)
    fleet, states = sc.fleet_config(), None
    states = sc.states(fleet)
    faults = parse_faults(a.fault)
    log = CallLog(a.log)
    tag = f"{sc.id}-{time.strftime('%H%M%S')}"
    client = None if a.reference else LLMClient(provider=a.provider, model=a.model)
    for run in range(1, a.runs + 1):
        run_tag = f'{tag}-r{run}'
        print(f'\n=== {sc.id} run {run}' + (f'  faults {faults}' if faults else ''))
        if a.reference:
            plan, plan_id, plan_ok = sc.expected.reference_plans[0], f'{run_tag}-ref', True
            print('  plan: reference plan (no LLM)')
        else:
            tm = TaskManager(fleet, client, log=log, extra_rules=sc.extra_rules, run_tag=run_tag)
            res = tm.plan(sc.command, items=sc.items, states=states)
            problems = score(res.plan, sc, fleet) if res.plan else ['no plan']
            log.write(res.run_record(run_tag, scenario=sc.id, passed=not problems, problems=problems))
            print(f'  plan: {res.provider}/{res.model}, first answer {res.first_outcome}, retries {res.retries}, '
                  f'LLM {res.llm_latency_s:.1f} s, grade {"PASS" if not problems else "FAIL"}')
            if res.plan is None:
                print('  no plan, nothing to run')
                continue
            plan, plan_id, plan_ok = res.plan, res.plan_id, not problems
        for s in plan.steps:
            print(f'    {s.id}. [{s.mode[:3]}] {s.robot:8s} {s.task}')
        result = run_plan(fleet, plan, sc.items, states, faults=faults, pace=a.pace, plan_id=plan_id)
        show(result)
        rec = result.record(run_tag, scenario=sc.id, plan_ok=plan_ok)
        rec['faults'] = faults
        rec['source'] = 'reference' if a.reference else f'{client.provider}/{client.model}'
        log.write(rec)


if __name__ == '__main__':
    try:
        main()
    except LLMError as e:
        sys.exit(f'LLM error: {e}')
