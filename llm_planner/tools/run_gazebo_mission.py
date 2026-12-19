#!/usr/bin/env python3
"""Step 9: plan a scenario with the LLM and carry it out with the robots in Gazebo.

Start Gazebo, the robots and their navigation first (a FRESH start: restart the launches, never Reset World),
then on the host, in llm-venv. Before anything is sent, Gazebo is checked (planner/preflight.py): each robot
launched once, its navigation up, standing at its start place, each mission box on its shelf.

    cd llm_planner
    python3 tools/run_gazebo_mission.py S1 --dry-run                      # print the commands only, no Gazebo
    python3 tools/run_gazebo_mission.py S1 --container admiring_volhard --provider groq
    python3 tools/run_gazebo_mission.py S1 --container NAME --robots husky1 mir1     # only these are running
    python3 tools/run_gazebo_mission.py S2 --container NAME --reference   # the scenario's plan, LLM only to replan

The container name changes at every start: `docker ps`, column NAMES.
--robots: the robots you launched. The others are told to the LLM as offline, so it plans without them.
Prints every script call as it starts and ends, then the timeline, the boxes and the grade.
Everything is logged to logs/<date>.jsonl (a 'mission' line with source 'gazebo', and every script's JSON).
"""
import argparse
import asyncio
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
from benchmark.scenario import load_scenario, score, score_mission  # noqa: E402
from planner.calllog import CallLog  # noqa: E402
from planner.gazebo_robot import DockerRunner, DryRunner, GazeboRobot, RealClock  # noqa: E402
from planner.llm_client import LLMClient, LLMError  # noqa: E402
from planner.mission import run_mission_async  # noqa: E402
from planner import gazebo_sync, preflight  # noqa: E402
from planner.task_manager import TaskManager  # noqa: E402

GAZEBO_TIMEOUT_S = 3 * 3600.0          # wall clock: Gazebo runs at about 0.28x real time on the test laptop


def show_plan(title, plan):
    print(f'  {title}: {plan.task_type}' + (f' - {plan.infeasible_reason}' if plan.infeasible_reason else '')
          + (f' (note: {plan.note})' if plan.note else ''))
    for s in plan.steps:
        print(f'    {s.id}. [{s.mode[:3]}] {s.robot:8s} {s.task}' + ('  [resume]' if s.resume else ''))


def main():
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('scenario')
    ap.add_argument('--container', help='docker container name (docker ps)')
    ap.add_argument('--dry-run', action='store_true', help='print the commands, answer success, no Gazebo')
    ap.add_argument('--robots', nargs='*', help='robots running in Gazebo (default: all of the scenario)')
    ap.add_argument('--provider')
    ap.add_argument('--model')
    ap.add_argument('--reference', action='store_true', help="start from the scenario's reference plan")
    ap.add_argument('--max-replans', type=int, default=3)
    ap.add_argument('--skip-check', action='store_true',
                    help='do not check Gazebo first (duplicate launches, robots at home, boxes on shelves)')
    ap.add_argument('--local-retries', type=int, default=1,
                    help='tries a robot makes by itself before a failure goes to the LLM (0 = as CoMuRoS)')
    ap.add_argument('--log', default=os.path.join(HERE, '..', 'logs', time.strftime('%Y-%m-%d') + '.jsonl'))
    a = ap.parse_args()
    if not a.dry_run and not a.container:
        ap.error('--container NAME is needed (docker ps), or use --dry-run')

    sc = load_scenario(a.scenario)
    fleet = sc.fleet_config()
    states = sc.states(fleet)
    running = a.robots or list(states)
    for r in states:
        if r not in running:
            states[r] = {**states[r], 'online': False}
    runner = DryRunner() if a.dry_run else DockerRunner(a.container)
    log = CallLog(a.log)
    run_tag = f"{sc.id}-gz-{time.strftime('%H%M%S')}"
    client = None if (a.reference and a.dry_run and not a.provider) else LLMClient(provider=a.provider, model=a.model)
    tm = TaskManager(fleet, client, log=log, extra_rules=sc.extra_rules, run_tag=run_tag) if client else None
    if tm is None and not a.reference:
        ap.error('no LLM: use --reference')

    print(f'=== {sc.id} in Gazebo' + (' (DRY RUN)' if a.dry_run else f' (container {a.container})')
          + f'; robots {", ".join(running)}')
    print(f'  command: {sc.command}')
    if not a.dry_run and not a.skip_check:
        print('  checking Gazebo (launches, robots at home, boxes on their shelves)...', flush=True)
        for attempt in range(3):           # one read can miss nodes that are still being discovered
            problems, _ = asyncio.run(preflight.run(runner, fleet, running, states, sc.items))
            if not problems:
                break
            if attempt < 2:
                print(f'  not ready yet ({len(problems)} problems), asking again in 5 s...', flush=True)
                time.sleep(5)
        if problems:
            print('  NOT READY, nothing was sent to the robots:')
            print('\n'.join(f'   - {p}' for p in problems))
            sys.exit(2)
        print('  ready.')
    if not a.dry_run:
        print('  Ctrl+C stops the mission.')

    def make_robot(name, spec, world, clock, bus, fault):
        return GazeboRobot(name, spec, world, clock, bus, fault, runner=runner, local_retries=a.local_retries)

    initial = sc.expected.reference_plans[0] if a.reference else None
    if initial is not None:
        show_plan('plan (reference)', initial)

    def live(label, res):                                # printed the moment the LLM answers
        print(f'  >>> {label}: first answer {res.first_outcome}, retries {res.retries}, '
              f'LLM {res.llm_latency_s:.1f} s', flush=True)
        if res.plan:
            show_plan(label.split(' (')[0], res.plan)
        elif res.attempts:
            print('      ' + '; '.join(res.attempts[-1].errors)[:300])

    async def resync(world):                             # the real world before every replan
        notes = await gazebo_sync.sync(runner, world, fleet, sc.items, running)
        for n in notes:
            print(f'  ... {n}', flush=True)
        return notes

    async def go():
        return await run_mission_async(fleet, tm, sc.command, sc.items, states, script=sc.script,
                                       initial_plan=initial, max_replans=a.max_replans, clock=RealClock(),
                                       make_robot=make_robot, mission_timeout=GAZEBO_TIMEOUT_S, on_plan=live,
                                       before_replan=None if a.dry_run else resync)
    out = asyncio.run(go())
    print(f'\n  RESULT: mission {out.status}' + (f' ({out.reason})' if out.reason else '')
          + f' after {out.mission_time_s:.0f} s wall clock, replans {out.replans}', flush=True)

    if not a.reference and out.plans:
        p0 = out.plans[0]
        problems = score(p0.plan, sc, fleet) if p0.plan else ['no plan']
        log.write(p0.run_record(run_tag, scenario=sc.id, passed=not problems, problems=problems))
        print(f'  plan: first answer {p0.first_outcome}, retries {p0.retries}, LLM {p0.llm_latency_s:.1f} s, '
              f'plan grade {"PASS" if not problems else "FAIL: " + "; ".join(problems)}')
        if p0.plan:
            show_plan('plan', p0.plan)
    for i, p in enumerate(out.plans[0 if a.reference else 1:], 1):
        rec = p.run_record(run_tag, scenario=sc.id)
        rec['replan'] = i
        log.write(rec)
        print(f'  replan {i} ({out.replan_triggers[i - 1][:90]}): first answer {p.first_outcome}, '
              f'LLM {p.llm_latency_s:.1f} s')
        if p.plan:
            show_plan(f'replan {i}', p.plan)
    print('  timeline (wall-clock seconds):')
    for t, robot, step, status, detail in out.timeline:
        step_s = f'step {step}' if step is not None else '      '
        print(f'  [{t:7.1f} s] {robot:8s} {step_s:7s} {status:16s} {detail}')
    sim = sum((c['result'] or {}).get('duration_s') or ((c['result'] or {}).get('time') or {}).get('sim_s') or 0
              for c in out.calls)
    print(f'  -> mission {out.status}' + (f' ({out.reason})' if out.reason else '')
          + f' after {out.mission_time_s:.0f} s wall clock; replans {out.replans}; '
          f'{len(out.calls)} script calls ({sim:.0f} sim s in all, summed over robots)')
    print(f'  boxes (booked): {out.item_at}' + (f', held: {out.held_by}' if out.held_by else ''))
    rec = out.record(run_tag, scenario=sc.id, source='gazebo-dry-run' if a.dry_run else 'gazebo')
    if sc.expected_mission:
        problems = score_mission(out, sc)
        rec['mission_pass'] = not problems
        print('  MISSION GRADE: PASS' if not problems else
              '  MISSION GRADE: FAIL\n' + '\n'.join(f'   - {p}' for p in problems))
    log.write(rec)


if __name__ == '__main__':
    try:
        main()
    except LLMError as e:
        sys.exit(f'LLM error: {e}')
    except KeyboardInterrupt:
        sys.exit('\nstopped (Ctrl+C). The robots may still be moving: stop them in Gazebo or restart the launches.')
