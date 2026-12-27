#!/usr/bin/env python3
"""Step 8: the offline benchmark. Runs every scenario N times and writes the result tables.

    cd llm_planner
    python3 tools/run_benchmark.py --provider groq --runs 20            # all scenarios, 20 runs each
    python3 tools/run_benchmark.py --provider groq --runs 20 --max-runs 40   # stop after 40 new runs (daily token limit)
    python3 tools/run_benchmark.py --provider groq --runs 20 --scenarios S2 S5B
    python3 tools/run_benchmark.py --provider groq --runs 20 --dry-run  # only show what is left to do

What it does
  * plan scenarios (S1, S2, S4): the LLM makes the plan from the command; graded by the scenario's rules.
  * mission scenarios (S5A, S5B, S5C, S5C2, S6): start from the reference plan, inject the fault or the
    human message, and the LLM does the replanning; graded by the final state of the mock-robot mission.
  * RESUMABLE: results go to logs/bench/<provider>-<model>-<prompt version>.jsonl. Run it again and it only
    does the runs that are missing, so a daily token limit or a closed laptop costs nothing.
    A changed prompt gets a new file (new prompt version), so old and new results never mix.
  * stops by itself after 2 runs in a row with API errors (limit reached) and tells you to run it again later.
  * at the end: logs/bench/<name>.md (tables for the report) and .csv.
The normal logs/*.jsonl and `tools/metrics.py` are not touched; to look at a benchmark file yourself:
    python3 tools/metrics.py --logs logs/bench/<name>.jsonl
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
sys.path.insert(0, ROOT)
from benchmark.scenario import load_scenario  # noqa: E402
from planner.llm_client import LLMClient  # noqa: E402
from planner.prompts import prompt_version  # noqa: E402

PLAN_SCENARIOS = ['S1', 'S2', 'S4', 'S1H', 'S2H', 'S3', 'S4P']   # the LLM makes the first plan
MISSION_SCENARIOS = ['S5A', 'S5B', 'S5C', 'S5C2', 'S6', 'S6R']   # reference plan + fault, the LLM replans
PHRASINGS = ['S7B1', 'S7B2', 'S7B3', 'S7B4', 'S7B5']   # Scenario 7B: only with --scenarios (not in the default set)
ALL = PLAN_SCENARIOS + MISSION_SCENARIOS


def done_counts(path: str) -> dict[str, int]:
    """Finished runs per scenario in a benchmark log (plan scenarios: 'run' lines; missions: 'mission' lines)."""
    counts: dict[str, int] = {}
    if not os.path.exists(path):
        return counts
    recs = [json.loads(line) for line in open(path, encoding='utf-8') if line.strip()]
    # a run the API never answered (every attempt an api_error: a free-tier limit) is not a result: it is done
    # again on the next start (2026-12-21: Gemini's S5B counted 3 runs with no answer at all)
    unanswered = {r.get('run') for r in recs if r.get('type') == 'run' and not r.get('ok')
                  and r.get('attempt_outcomes') and all(o == 'api_error' for o in r['attempt_outcomes'])}
    for rec in recs:
        sid = rec.get('scenario')
        kind = 'run' if sid in PLAN_SCENARIOS + PHRASINGS else 'mission'
        if rec.get('type') == kind and not rec.get('replan') and rec.get('run') not in unanswered:
            counts[sid] = counts.get(sid, 0) + 1
    return counts


def api_errors_since(path: str, offset: int) -> int:
    n = 0
    with open(path, encoding='utf-8') as f:
        f.seek(offset)
        for line in f:
            if line.strip() and '"api_error"' in line and '"llm_attempt"' in line:
                n += 1
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--provider')
    ap.add_argument('--model')
    ap.add_argument('--runs', type=int, default=20, help='runs per scenario (default 20)')
    ap.add_argument('--scenarios', nargs='*', default=ALL)
    ap.add_argument('--max-runs', type=int, help='stop after this many new runs in this session')
    ap.add_argument('--examples', choices=['v1', 'v2'], help='prompt example set (default: llm.json)')
    ap.add_argument('--tag', help='extra name for the log file (e.g. an experiment name)')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()

    client = LLMClient(provider=a.provider, model=a.model)
    examples = a.examples or client.cfg.get('prompt_examples', 'v1')
    pv = prompt_version(load_scenario('S1').fleet_config(), None, examples)
    name = re.sub(r'[^A-Za-z0-9._-]+', '_', f'{client.provider}-{client.model}-{pv}' + (f'-{a.tag}' if a.tag else ''))
    path = os.path.join(ROOT, 'logs', 'bench', name + '.jsonl')
    os.makedirs(os.path.dirname(path), exist_ok=True)

    have = done_counts(path)
    todo = [(s, max(0, a.runs - have.get(s, 0))) for s in a.scenarios]
    total = sum(n for _, n in todo)
    print(f'benchmark {name}')
    print('  ' + ', '.join(f'{s}: {have.get(s, 0)}/{a.runs}' for s in a.scenarios))
    print(f'  runs left: {total}  (about {total} LLM calls, more with retries)')
    if a.dry_run or total == 0:
        if total == 0:
            print('  nothing left to do')
        write_report(path, name)
        return

    py = sys.executable
    new, bad_in_row, start = 0, 0, time.time()
    for sid, n in todo:
        for i in range(n):
            if a.max_runs is not None and new >= a.max_runs:
                print(f'\nstopped after {new} runs (--max-runs). Run the same command again to continue.')
                return finish(path, name)
            size = os.path.getsize(path) if os.path.exists(path) else 0
            if sid in PLAN_SCENARIOS + PHRASINGS:
                cmd = [py, os.path.join(HERE, 'plan.py'), sid, '--runs', '1']
            else:
                cmd = [py, os.path.join(HERE, 'run_mission.py'), sid, '--reference', '--runs', '1']
            cmd += ['--log', path]
            if a.provider:
                cmd += ['--provider', a.provider]
            if a.model:
                cmd += ['--model', a.model]
            if a.examples and sid in PLAN_SCENARIOS + PHRASINGS:
                cmd += ['--examples', a.examples]
            t0 = time.time()
            res = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
            new += 1
            errs = api_errors_since(path, size) if os.path.exists(path) else 0
            status = 'ok' if res.returncode == 0 else f'exit {res.returncode}'
            if errs or res.returncode:
                status += f', {errs} API errors'
                bad_in_row += 1
            else:
                bad_in_row = 0
            print(f'  {sid} {have.get(sid, 0) + i + 1}/{a.runs}  {time.time() - t0:5.1f} s  {status}')
            if bad_in_row >= 2:
                tail = (res.stdout + res.stderr).strip().splitlines()[-3:]
                print('\nstopped: 2 runs in a row failed (daily limit or API down?). Last lines:')
                print('\n'.join('  ' + t for t in tail))
                print('Run the same command again later; finished runs are kept.')
                return finish(path, name)
    print(f'\nfinished {new} runs in {(time.time() - start) / 60:.1f} min')
    finish(path, name)


def write_report(path: str, name: str):
    if not os.path.exists(path):
        return
    out = subprocess.run([sys.executable, os.path.join(HERE, 'metrics.py'), '--logs', path,
                          '--csv', path.replace('.jsonl', '.csv')], capture_output=True, text=True, cwd=ROOT)
    md = path.replace('.jsonl', '.md')
    with open(md, 'w', encoding='utf-8') as f:
        f.write(f'# Benchmark {name}\n\n```\n{out.stdout}\n```\n')
    print(out.stdout)
    print(f'saved {md}')


def finish(path: str, name: str):
    write_report(path, name)


if __name__ == '__main__':
    main()
