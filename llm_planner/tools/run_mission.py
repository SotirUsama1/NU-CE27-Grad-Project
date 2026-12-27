#!/usr/bin/env python3
"""Run a whole mission on mock robots: plan with the LLM, dispatch, and replan on every trigger
(steps 5 and 7; no ROS, no Gazebo).

    cd llm_planner
    python3 tools/run_mission.py S1                       # LLM plan, mock run (replans if something fails)
    python3 tools/run_mission.py S5B --runs 3             # replanning scenario: its faults are built in
    python3 tools/run_mission.py S5B --reference          # start from the reference plan; replans still use the LLM
    python3 tools/run_mission.py S2 --reference --no-llm  # no LLM at all: stops at the first trigger
    python3 tools/run_mission.py S2 --fault jackal1:offline_at=60     # add a fault by hand
    python3 tools/run_mission.py S1 --reference --pace 0.02           # watch it: 50x faster than real time

Faults: robot:offline_at=<s> | robot:stuck_on_step=<n> | robot:recover_on_step=<n> | robot:no_path_to=<place>.
Prints the plans, the timeline in sim seconds and the grade. Each LLM plan adds a 'run' line, each
mission a 'mission' line to logs/<date>.jsonl (tools/metrics.py reads them).
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
from benchmark.scenario import load_scenario, score, score_mission  # noqa: E402
from planner.calllog import CallLog  # noqa: E402
from planner.llm_client import LLMClient, LLMError  # noqa: E402
from planner.mission import run_mission  # noqa: E402
from planner.task_manager import TaskManager  # noqa: E402


def parse_faults(items):
    faults = {}
    for item in items or []:
        robot, _, kv = item.partition(':')
        key, _, value = kv.partition('=')
        try:
            value = float(value) if key == 'offline_at' else int(value) if key.endswith('_step') else value
        except ValueError:
            sys.exit(f'bad --fault {item!r}')
        faults.setdefault(robot, {})[key] = value
    return faults


def show_plan(title, plan):
    print(f'  {title}: {plan.task_type}' + (f' - {plan.infeasible_reason}' if plan.infeasible_reason else '')
          + (f' (note: {plan.note})' if plan.note else ''))
    for s in plan.steps:
        print(f'    {s.id}. [{s.mode[:3]}] {s.robot:8s} {s.task}' + ('  [resume]' if s.resume else ''))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('scenario')
    ap.add_argument('--provider')
    ap.add_argument('--model')
    ap.add_argument('--runs', type=int, default=1)
    ap.add_argument('--reference', action='store_true', help="start from the scenario's reference plan")
    ap.add_argument('--no-llm', action='store_true', help='no LLM: no replanning (stops at the first trigger)')
    ap.add_argument('--fault', action='append', help='robot:key=value, e.g. jackal1:offline_at=60')
    ap.add_argument('--max-replans', type=int, default=3)
    ap.add_argument('--pace', type=float, default=0.0, help='real seconds per sim second (0 = instant)')
    ap.add_argument('--log', default=os.path.join(HERE, '..', 'logs', time.strftime('%Y-%m-%d') + '.jsonl'))
    a = ap.parse_args()
    if a.no_llm and not a.reference:
        ap.error('--no-llm needs --reference (something must make the first plan)')

    sc = load_scenario(a.scenario)
    fleet, states = sc.fleet_config(), None
    states = sc.states(fleet)
    faults = {r: dict(f) for r, f in sc.faults.items()}
    for robot, f in parse_faults(a.fault).items():
        faults.setdefault(robot, {}).update(f)
    log = CallLog(a.log)
    tag = f"{sc.id}-{time.strftime('%H%M%S')}"
    client = None if a.no_llm else LLMClient(provider=a.provider, model=a.model)
    source = 'reference' if a.reference else f'{client.provider}/{client.model}'
    if client is not None and a.reference:
        source += f' (replans: {client.provider}/{client.model})'
    passes = 0
    for run in range(1, a.runs + 1):
        run_tag = f'{tag}-r{run}'
        print(f'\n=== {sc.id} run {run}' + (f'  faults {faults}' if faults else '')
              + (f'  script {[(e["t"], e["kind"]) for e in sc.script]}' if sc.script else ''))
        tm = TaskManager(fleet, client, log=log, extra_rules=sc.extra_rules, run_tag=run_tag) if client else None
        out = run_mission(fleet, tm, sc.command, sc.items, states, faults=faults, script=sc.script,
                          initial_plan=sc.expected.reference_plans[0] if a.reference else None,
                          max_replans=a.max_replans, pace=a.pace)
        # plans and their grades
        replan_from = 0 if a.reference else 1
        if not a.reference and out.plans:
            p0 = out.plans[0]
            problems = score(p0.plan, sc, fleet) if p0.plan else ['no plan']
            log.write(p0.run_record(run_tag, scenario=sc.id, passed=not problems, problems=problems))
            print(f'  plan: {p0.provider}/{p0.model}, first answer {p0.first_outcome}, retries {p0.retries}, '
                  f'LLM {p0.llm_latency_s:.1f} s, grade {"PASS" if not problems else "FAIL"}')
            if p0.plan:
                show_plan('initial plan', p0.plan)
        else:
            show_plan('initial plan (reference)', sc.expected.reference_plans[0])
        for i, p in enumerate(out.plans[replan_from:], 1):
            rec = p.run_record(run_tag, scenario=sc.id)
            rec['replan'] = i
            log.write(rec)
            print(f'  replan {i} ({out.replan_triggers[i - 1][:90]}): first answer {p.first_outcome}, '
                  f'retries {p.retries}, LLM {p.llm_latency_s:.1f} s, waits {p.rate_limit_wait_s:.0f} s')
            for att in p.attempts:
                if att.errors:
                    print(f'    attempt {att.n} ({att.outcome}): ' + ' | '.join(att.errors[:3]))
            if p.plan:
                show_plan(f'replan {i}', p.plan)
        for t, robot, step, status, detail in out.timeline:
            step_s = f'step {step}' if step is not None else '      '
            print(f'  [{t:7.1f} s] {robot:8s} {step_s:7s} {status:16s} {detail}')
        print(f'  -> mission {out.status}' + (f' ({out.reason})' if out.reason else '')
              + f' after {out.mission_time_s:.1f} s sim time; replans {out.replans}; '
              f'events filtered out {out.events_filtered_out}')
        print(f'  boxes: {out.item_at}' + (f', held: {out.held_by}' if out.held_by else '')
              + (f'; offline: {out.offline}' if out.offline else ''))
        rec = out.record(run_tag, scenario=sc.id, source=source, faults=faults)
        if sc.expected_mission:
            problems = score_mission(out, sc)
            rec['mission_pass'] = not problems
            rec['mission_problems'] = problems
            passes += not problems
            print('  MISSION GRADE: PASS' if not problems else
                  '  MISSION GRADE: FAIL\n' + '\n'.join(f'   - {p}' for p in problems))
        log.write(rec)
    if sc.expected_mission:
        print(f'\nSUMMARY {sc.id}: mission passed {passes}/{a.runs}')


if __name__ == '__main__':
    try:
        main()
    except LLMError as e:
        sys.exit(f'LLM error: {e}')
