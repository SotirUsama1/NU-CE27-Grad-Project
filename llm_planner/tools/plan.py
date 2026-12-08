#!/usr/bin/env python3
"""Ask the LLM for a plan and grade it.

    cd llm_planner
    python3 tools/plan.py S2                          # scenario 2, default provider (llm.json)
    python3 tools/plan.py S2 --provider groq --runs 5 # 5 runs on Groq, with a summary
    python3 tools/plan.py --command "Bring box_a_147 to packing_station_1"   # free command, whole fleet
    python3 tools/plan.py S2 --dry-run                # show the request, send nothing
    python3 tools/plan.py --list-models --provider gemini   # model IDs your key can use

Every attempt is logged to logs/<date>.jsonl (one JSON line each).
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
from benchmark.scenario import load_scenario, score  # noqa: E402
from planner.calllog import CallLog  # noqa: E402
from planner.config import load_fleet  # noqa: E402
from planner.llm_client import LLMClient, LLMError  # noqa: E402
from planner.prompts import build_messages, estimate_tokens  # noqa: E402
from planner.task_manager import TaskManager, find_items  # noqa: E402


def show_plan(plan):
    if plan is None:
        return '  (no plan)'
    out = [f'  task_type: {plan.task_type}']
    for s in plan.steps:
        extra = ', '.join(x for x in (s.location and f'@{s.location}', s.item and f'item {s.item}',
                                      s.resume and 'RESUME') if x)
        out.append(f'  {s.id}. [{s.mode[:3]}] {s.robot:8s} {s.task}  ({", ".join(s.skills)}; {extra})')
    if plan.infeasible_reason:
        out.append(f'  reason: {plan.infeasible_reason}')
    if plan.note:
        out.append(f'  note: {plan.note}')
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('scenario', nargs='?', help='S1, S2, S4 ... (or use --command)')
    ap.add_argument('--command', help='free-text command for the whole fleet')
    ap.add_argument('--provider')
    ap.add_argument('--model')
    ap.add_argument('--runs', type=int, default=1)
    ap.add_argument('--log', default=os.path.join(HERE, '..', 'logs', time.strftime('%Y-%m-%d') + '.jsonl'))
    ap.add_argument('--examples', choices=['v1', 'v2'], help='prompt example set (default: llm.json prompt_examples)')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--list-models', action='store_true', help='list the model IDs your key can use')
    a = ap.parse_args()
    if a.list_models:
        for m in LLMClient(provider=a.provider).list_models():
            print(m)
        return
    if not a.scenario and not a.command:
        ap.error('give a scenario (e.g. S2) or --command "..."')

    if a.scenario:
        sc = load_scenario(a.scenario)
        fleet, command, items, rules = sc.fleet_config(), sc.command, sc.items, sc.extra_rules
    else:
        sc, fleet = None, load_fleet()
        command, items, rules = a.command, find_items(a.command, fleet), []
    states = sc.states(fleet) if sc else None

    client = LLMClient(provider=a.provider, model=a.model)
    if a.dry_run:
        from planner.prompts import Snapshot
        snap = Snapshot(time='08:00:00', robot_states=states or fleet.robot_states, items=items,
                        trigger=command)
        body = client.body(build_messages(fleet, snap, rules, a.examples or client.cfg.get('prompt_examples', 'v1')))
        print(json.dumps({k: v for k, v in body.items() if k != 'messages'}, indent=1))
        for m in body['messages']:
            print(f"--- {m['role']} ({estimate_tokens(m['content'])} tokens approx.)\n{m['content'][:600]}...\n")
        return

    log = CallLog(a.log)
    tag = f"{a.scenario or 'cmd'}-{time.strftime('%H%M%S')}"
    examples = a.examples or client.cfg.get('prompt_examples', 'v1')
    print(f'provider {client.provider}, model {client.model}, examples {examples}, {a.runs} run(s); '
          f'log: {os.path.relpath(a.log)}')
    passed = shape = content = api = 0
    latencies = []
    for run in range(1, a.runs + 1):
        tm = TaskManager(fleet, client, log=log, extra_rules=rules, run_tag=f'{tag}-r{run}', examples=examples)
        res = tm.plan(command, items=items, states=states)
        first = res.first_outcome
        shape += first == 'shape_error'
        content += first == 'content_error'
        api += first == 'api_error'
        latencies.append(res.llm_latency_s)
        print(f'\n=== run {run}: first answer {first}, retries {res.retries}, '
              f'LLM time {res.llm_latency_s:.1f} s, waits {sum(x.rate_limit_wait_s for x in res.attempts):.0f} s, '
              f'tokens {res.tokens}')
        for att in res.attempts:
            if att.errors:
                print(f'  attempt {att.n} ({att.outcome}): ' + ' | '.join(att.errors[:4]))
        print(show_plan(res.plan))
        problems, ok_grade = [], None
        if sc:
            problems = score(res.plan, sc, fleet) if res.plan is not None else ['no plan']
            ok_grade = not problems
            passed += ok_grade
            print('  GRADE: PASS' if ok_grade else '  GRADE: FAIL\n' + '\n'.join(f'   - {p}' for p in problems))
        log.write(res.run_record(f'{tag}-r{run}', scenario=sc.id if sc else None, passed=ok_grade, problems=problems))
        if first == 'api_error' and res.attempts and any(
                k in res.attempts[0].errors[0] for k in ('API key', 'firewall', 'not found')):
            break

    n = a.runs
    print(f'\nSUMMARY {a.scenario or "command"}: '
          + (f'passed {passed}/{n}, ' if sc else '')
          + f'first-answer shape errors {shape}/{n}, hallucinations {content}/{n}, API errors {api}/{n}, '
          f'mean LLM time {sum(latencies) / max(1, len(latencies)):.1f} s')


if __name__ == '__main__':
    try:
        main()
    except LLMError as e:
        sys.exit(f'LLM error: {e}')
