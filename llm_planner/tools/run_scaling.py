#!/usr/bin/env python3
"""Scenario 7, setup A (GP I report): plan the S1H mission with 2, 3, 5, 8 and 12 robots.

    cd llm_planner
    python3 tools/run_scaling.py --provider groq --runs 5                 # sizes 2 3 5 8 12, 5 runs each
    python3 tools/run_scaling.py --provider groq --runs 5 --sizes 8 12

Robots are added by configuration only (planner/scale.py); the planner code is the same for every size.
Measured per size: is the first answer right, is the final plan valid (the checker) and does it deliver all three
boxes, how many robots work in parallel, prompt tokens and LLM time. Resumable: results go to
logs/bench/s7a-<provider>-<model>-<prompt version>.jsonl, and a second run only does what is missing.
At the end the table is printed and saved next to the log (.md). No Gazebo: the clones exist only on paper.
"""
import argparse
import json
import os
import re
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
sys.path.insert(0, ROOT)
from benchmark.scenario import load_scenario  # noqa: E402
from planner.calllog import CallLog  # noqa: E402
from planner.config import check_plan  # noqa: E402
from planner.llm_client import LLMClient, LLMError  # noqa: E402
from planner.prompts import prompt_version  # noqa: E402
from planner.scale import SIZES, scale_fleet  # noqa: E402
from planner.task_manager import TaskManager  # noqa: E402

SCENARIO = 'S1H'
DELIVERIES = {'box_a_117': 'conveyor_south', 'box_c_107': 'packing_station_1', 'box_d_006': 'receiving_dock'}


def grade(plan, fleet, sc, states) -> list[str]:
    """Valid for this fleet (any capable robot may do a task) and all three boxes delivered."""
    if plan is None:
        return ['no plan']
    problems = check_plan(plan, fleet, items=sc.items, states=states)
    for box, dest in DELIVERIES.items():
        if not any(box == s.item and 'place' in s.skills and s.location == dest for s in plan.steps):
            problems.append(f'{box} is not put down at {dest}')
    return problems


def unanswered(rec) -> bool:
    """Every attempt an API error (a free-tier limit): not a result, done again next time."""
    outs = rec.get('attempt_outcomes') or []
    return not rec.get('ok') and bool(outs) and all(o == 'api_error' for o in outs)


def done(path):
    counts = {}
    if os.path.exists(path):
        for line in open(path, encoding='utf-8'):
            rec = json.loads(line) if line.strip() else {}
            if (rec.get('type') == 'run' and str(rec.get('scenario', '')).startswith('S7A-')
                    and not unanswered(rec)):
                counts[rec['scenario']] = counts.get(rec['scenario'], 0) + 1
    return counts


def table(path) -> str:
    rows = {}
    for line in open(path, encoding='utf-8'):
        rec = json.loads(line) if line.strip() else {}
        if rec.get('type') == 'run' and str(rec.get('scenario', '')).startswith('S7A-') and not unanswered(rec):
            rows.setdefault(int(rec['scenario'][4:]), []).append(rec)
    out = ['| robots | runs | 1st ok | final valid | robots used (median) | prompt tokens (median) | '
           'LLM s median (max) |', '|---|---|---|---|---|---|---|']
    for n in sorted(rows):
        rs = rows[n]
        lat = [r.get('llm_latency_s') or 0 for r in rs]
        out.append(f"| {n} | {len(rs)} | {sum(r.get('first_outcome') == 'ok' for r in rs)}/{len(rs)} | "
                   f"{sum(bool(r.get('passed')) for r in rs)}/{len(rs)} | "
                   f"{statistics.median([r.get('robots_used') or 0 for r in rs]):g} | "
                   f"{statistics.median([r.get('prompt_tokens') or 0 for r in rs]):.0f} | "
                   f"{statistics.median(lat):.2f} ({max(lat):.2f}) |")
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--provider')
    ap.add_argument('--model')
    ap.add_argument('--runs', type=int, default=5)
    ap.add_argument('--sizes', type=int, nargs='*', default=list(SIZES))
    a = ap.parse_args()

    sc = load_scenario(SCENARIO)
    base = sc.fleet_config()
    client = LLMClient(provider=a.provider, model=a.model)
    examples = client.cfg.get('prompt_examples', 'v1')
    pv = prompt_version(load_scenario('S1').fleet_config(), None, examples)
    name = re.sub(r'[^A-Za-z0-9._-]+', '_', f's7a-{client.provider}-{client.model}-{pv}')
    path = os.path.join(ROOT, 'logs', 'bench', name + '.jsonl')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    log = CallLog(path)
    have = done(path)
    print(f'scaling {name}: ' + ', '.join(f'{n} robots {have.get(f"S7A-{n}", 0)}/{a.runs}' for n in a.sizes))
    bad_in_row = 0
    for n in a.sizes:
        if bad_in_row >= 2:
            break
        fleet = scale_fleet(base, n)
        states = {r: dict(v) for r, v in fleet.robot_states.items()}
        for i in range(have.get(f'S7A-{n}', 0), a.runs):
            if bad_in_row >= 2:
                print('\nstopped: 2 runs in a row got no answer (daily limit?). Run the same command later; '
                      'finished runs are kept, unanswered ones are done again.')
                break
            tag = f'S7A-{n}-{time.strftime("%H%M%S")}-r{i + 1}'
            tm = TaskManager(fleet, client, log=log, extra_rules=sc.extra_rules, run_tag=tag, examples=examples)
            res = tm.plan(sc.command, items=sc.items, states=states)
            problems = grade(res.plan, fleet, sc, states)
            rec = res.run_record(tag, scenario=f'S7A-{n}', passed=not problems, problems=problems)
            rec['robots_used'] = len({s.robot for s in res.plan.steps}) if res.plan else 0
            rec['prompt_tokens'] = sum(x.prompt_tokens or 0 for x in res.attempts[:1])
            rec['fleet_size'] = n
            log.write(rec)
            bad_in_row = bad_in_row + 1 if unanswered(rec) else 0
            print(f'  {n:2d} robots run {i + 1}/{a.runs}: first answer {res.first_outcome}, '
                  f'{"valid" if not problems else "INVALID: " + "; ".join(problems)[:160]}, '
                  f'{rec["robots_used"]} robots used, {rec["prompt_tokens"]} prompt tokens, '
                  f'LLM {res.llm_latency_s:.1f} s', flush=True)
    if not os.path.exists(path):
        return
    t = table(path)
    print('\n' + t)
    md = path.replace('.jsonl', '.md')
    with open(md, 'w', encoding='utf-8') as f:
        f.write(f'# Scenario 7A, fleet scaling: {name}\n\n{t}\n')
    print(f'saved {md}')


if __name__ == '__main__':
    try:
        main()
    except LLMError as e:
        sys.exit(f'LLM error: {e} (finished runs are kept: run the same command again later)')
