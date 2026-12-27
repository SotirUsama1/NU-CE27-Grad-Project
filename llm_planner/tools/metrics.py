#!/usr/bin/env python3
"""Step 4: result tables from the call logs.

    cd llm_planner
    python3 tools/metrics.py                         # all logs/*.jsonl
    python3 tools/metrics.py --scenario S2           # one scenario
    python3 tools/metrics.py --csv results.csv       # also save the table for the report

One row per (scenario, provider/model, prompt version). A second table (step 5) shows missions run on
mock robots by tools/run_mission.py: completed / interrupted, mission time and parallel work. Counts come from the 'run' lines that
tools/plan.py writes after each run. Runs logged before step 4 (no 'run' line) are rebuilt from their
attempts: they have no grade and their prompt version shows as 'untagged'.

Columns
  runs       number of runs
  pass       final plan passes the scenario's rules (score), after retries
  1st ok     first answer valid and no check_plan errors
  shape      first answer: no JSON / broken JSON / Pydantic rejects it      (shape error rate)
  halluc     first answer: valid shape, but check_plan finds errors        (hallucination rate)
  api        first call failed (key, overload, network)
  retries    mean number of retries
  llm s      LLM time per run, median (max), without rate-limit waits      (planning latency)
  wait s     mean time spent waiting on rate limits / overload
  tokens     mean prompt + completion tokens per run (cached share in brackets)
"""
import argparse
import csv
import glob
import json
import os
import re
import statistics
import sys
from collections import Counter, OrderedDict, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))

# first-answer error -> category (first match wins); messages come from planner/config.py check_plan
CATEGORIES = [
    ('pick+place in one step', r'picks or places, not both'),
    ('no move-away (place occupied)', r'still stands there'),
    ('pick at wrong place', r'but the box is at'),
    ('not an easy shelf box', r'not an easy shelf box'),
    ('jackal over its carry limit', r'per trip'),
    ('drop at a non-drop place', r'boxes go down only'),
    ('carry/place without holding', r'but holds'),
    ('two boxes at once', r'one box at a time'),
    ('over payload', r'payload is'),
    ('tall box', r'tall box'),
    ('unknown name', r'unknown (robot|location|item)'),
    ('missing skill', r'robot cannot'),
    ('false infeasible', r'Answer infeasible only when'),
    ('box left in gripper', r'at the end of the plan'),
    ('resume on a failed/new task', r'"resume": true only'),
    ('missing resume', r'must continue that task'),
    ('offline robot', r'offline'),
]


def categorize(error: str, outcome: str) -> str:
    if outcome == 'shape_error':
        return 'shape: ' + ('no/broken JSON' if re.search(r'JSON', error) else 'schema')
    if outcome == 'api_error':
        return 'api error'
    for name, pattern in CATEGORIES:
        if re.search(pattern, error):
            return name
    return 'other'


def load_runs(paths: list[str]) -> list[dict]:
    runs, attempts = [], defaultdict(list)
    for path in paths:
        for line in open(path, encoding='utf-8'):
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get('type') == 'run':
                runs.append(rec)
            elif rec.get('type') == 'llm_attempt':
                attempts[rec['plan_id']].append(rec)
    have = {r['plan_id'] for r in runs}
    for plan_id, atts in attempts.items():          # runs logged before step 4
        if plan_id in have:
            continue
        atts.sort(key=lambda a: a['n'])
        first, last = atts[0], atts[-1]

        def total(key):
            vals = [a.get(key) for a in atts if a.get(key) is not None]
            return sum(vals) if vals else None
        tag = first.get('run', '')
        runs.append({'type': 'run', 'run': tag, 'scenario': tag.split('-')[0] if tag and not tag.startswith('cmd') else None,
                     'plan_id': plan_id, 'provider': first['provider'], 'model': first['model'],
                     'prompt_version': first.get('prompt_version') or 'untagged',
                     'first_outcome': first['outcome'], 'ok': last['outcome'] == 'ok', 'passed': None,
                     'retries': len(atts) - 1, 'attempt_outcomes': [a['outcome'] for a in atts],
                     'first_errors': first['errors'], 'llm_latency_s': sum(a['latency_s'] for a in atts),
                     'wait_s': sum(a['rate_limit_wait_s'] for a in atts),
                     'tokens': {'prompt': total('prompt_tokens'), 'completion': total('completion_tokens'),
                                'cached': total('cached_tokens')}})
    return runs


def summarize(runs: list[dict]) -> list[dict]:
    groups: dict[tuple, list[dict]] = OrderedDict()
    for r in sorted(runs, key=lambda r: (r.get('scenario') or 'zz', r['provider'], r['model'], r['prompt_version'])):
        label = r.get('scenario') or 'command'
        if r.get('replan'):
            label += ' replan'                    # replans are counted apart from first plans
        key = (label, f"{r['provider']}/{r['model']}", r['prompt_version'])
        groups.setdefault(key, []).append(r)
    rows = []
    for (scenario, model, version), rs in groups.items():
        n = len(rs)
        graded = [r for r in rs if r.get('passed') is not None]
        firsts = Counter(r['first_outcome'] for r in rs)
        lat = [r['llm_latency_s'] for r in rs if r['first_outcome'] != 'api_error' or r['llm_latency_s']]
        toks = [(r['tokens'].get('prompt') or 0) + (r['tokens'].get('completion') or 0) for r in rs]
        cached = sum(r['tokens'].get('cached') or 0 for r in rs)
        prompt = sum(r['tokens'].get('prompt') or 0 for r in rs)
        errors = Counter()
        for r in rs:
            if r['first_outcome'] != 'ok':
                cats = {categorize(e, r['first_outcome']) for e in r.get('first_errors') or ['']}
                errors.update(cats)
        rows.append({
            'scenario': scenario, 'model': model, 'prompt': version, 'runs': n,
            'pass': f"{sum(r['passed'] for r in graded)}/{len(graded)}" if graded else '-',
            'pass_rate': round(sum(r['passed'] for r in graded) / len(graded), 3) if graded else None,
            'first_ok': firsts['ok'], 'shape': firsts['shape_error'], 'halluc': firsts['content_error'],
            'api': firsts['api_error'],
            'first_ok_rate': round(firsts['ok'] / n, 3), 'shape_rate': round(firsts['shape_error'] / n, 3),
            'halluc_rate': round(firsts['content_error'] / n, 3),
            'retries_mean': round(statistics.mean(r['retries'] for r in rs), 2),
            'llm_s_median': round(statistics.median(lat), 2) if lat else None,
            'llm_s_max': round(max(lat), 2) if lat else None,
            'wait_s_mean': round(statistics.mean(r['wait_s'] for r in rs), 1),
            'tokens_mean': round(statistics.mean(toks)) if toks else None,
            'cached_share': round(cached / prompt, 2) if prompt else None,
            'top_errors': errors.most_common(4),
        })
    return rows


def load_missions(paths: list[str]) -> list[dict]:
    out = []
    for path in paths:
        for line in open(path, encoding='utf-8'):
            if line.strip():
                rec = json.loads(line)
                if rec.get('type') == 'mission':
                    out.append(rec)
    return out


def summarize_missions(missions: list[dict]) -> list[dict]:
    """Execution on mock robots (step 5): one row per (scenario, plan source, faults)."""
    groups: dict[tuple, list[dict]] = OrderedDict()
    for m in sorted(missions, key=lambda m: (m.get('scenario') or '', m.get('source') or '', json.dumps(m.get('faults') or {}))):
        faults = ', '.join(f'{r}:{k}={v}' for r, f in (m.get('faults') or {}).items() for k, v in f.items()) or 'none'
        groups.setdefault((m.get('scenario') or 'command', m.get('source') or '?', faults), []).append(m)
    rows = []
    for (scenario, source, faults), ms in groups.items():
        done = [m for m in ms if m['status'] == 'COMPLETED']
        times = [m['mission_time_s'] for m in done]
        par = [m['parallelism'] for m in done if m.get('parallelism') is not None]
        graded = [m for m in ms if m.get('mission_pass') is not None]
        replan_s = [x for m in ms for x in m.get('replan_llm_s', [])]
        rows.append({'scenario': scenario, 'plan': source, 'faults': faults, 'runs': len(ms),
                     'pass': f"{sum(m['mission_pass'] for m in graded)}/{len(graded)}" if graded else '-',
                     'completed': f'{len(done)}/{len(ms)}',
                     'not_completed': len(ms) - len(done),
                     'replans_mean': round(statistics.mean(m.get('replans', 0) for m in ms), 2),
                     'replan_llm_s_median': round(statistics.median(replan_s), 2) if replan_s else None,
                     'filtered_mean': round(statistics.mean(m.get('events_filtered_out', 0) for m in ms), 1),
                     'mission_s_median': round(statistics.median(times), 1) if times else None,
                     'parallelism_mean': round(statistics.mean(par), 2) if par else None,
                     'steps_done': f"{sum(m['completed_steps'] for m in ms)}/{sum(m['steps'] for m in ms)}"})
    return rows


def print_missions(rows: list[dict]) -> None:
    if not rows:
        return
    head = ['scenario', 'plan', 'faults', 'runs', 'pass', 'completed', 'replans', 'replan llm s',
            'filtered', 'mission s (median)', 'parallel', 'steps done']
    dash = lambda v: '-' if v is None else str(v)
    body = [[r['scenario'], r['plan'], r['faults'], str(r['runs']), r['pass'], r['completed'],
             str(r['replans_mean']), dash(r['replan_llm_s_median']), str(r['filtered_mean']),
             dash(r['mission_s_median']), dash(r['parallelism_mean']), r['steps_done']] for r in rows]
    widths = [max(len(x) for x in col) for col in zip(head, *body)]
    line = lambda cells: '| ' + ' | '.join(c.ljust(w) for c, w in zip(cells, widths)) + ' |'
    print('\nMissions on mock robots (sim time; replans = cloud re-evaluations per mission, '
          'filtered = events dropped by the code filter):')
    print(line(head))
    print('|' + '|'.join('-' * (w + 2) for w in widths) + '|')
    for b in body:
        print(line(b))


def print_table(rows: list[dict]) -> None:
    head = ['scenario', 'model', 'prompt', 'runs', 'pass', '1st ok', 'shape', 'halluc', 'api',
            'retries', 'llm s med (max)', 'wait s', 'tokens (cached)']
    body = []
    for r in rows:
        body.append([r['scenario'], r['model'], r['prompt'], str(r['runs']), r['pass'],
                     f"{r['first_ok']}/{r['runs']}", f"{r['shape']}/{r['runs']}", f"{r['halluc']}/{r['runs']}",
                     f"{r['api']}/{r['runs']}", f"{r['retries_mean']:.2f}",
                     f"{r['llm_s_median']} ({r['llm_s_max']})" if r['llm_s_median'] is not None else '-',
                     f"{r['wait_s_mean']:.0f}",
                     f"{r['tokens_mean']} ({int(100 * r['cached_share'])}%)" if r['cached_share'] is not None
                     else str(r['tokens_mean'])])
    widths = [max(len(x) for x in col) for col in zip(head, *body)]
    line = lambda cells: '| ' + ' | '.join(c.ljust(w) for c, w in zip(cells, widths)) + ' |'
    print(line(head))
    print('|' + '|'.join('-' * (w + 2) for w in widths) + '|')
    for b in body:
        print(line(b))
    print('\nMost common first-answer mistakes (runs with that mistake):')
    for r in rows:
        if r['top_errors']:
            errs = ', '.join(f'{name} {k}' for name, k in r['top_errors'])
            print(f"  {r['scenario']} {r['model']} {r['prompt']}: {errs}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--logs', nargs='*', help='log files (default: logs/*.jsonl)')
    ap.add_argument('--scenario')
    ap.add_argument('--csv', help='also write the rows to this CSV file')
    a = ap.parse_args()
    paths = a.logs or sorted(glob.glob(os.path.join(HERE, '..', 'logs', '*.jsonl')))
    if not paths:
        sys.exit('no logs found: run tools/plan.py first')
    runs = load_runs(paths)
    missions = load_missions(paths)
    if a.scenario:
        runs = [r for r in runs if r.get('scenario') == a.scenario]
        missions = [m for m in missions if m.get('scenario') == a.scenario]
    if not runs and not missions:
        sys.exit('no runs match')
    rows = summarize(runs)
    if rows:
        print_table(rows)
    print_missions(summarize_missions(missions))
    if a.csv and rows:
        with open(a.csv, 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=[k for k in rows[0] if k != 'top_errors'] + ['top_errors'])
            w.writeheader()
            for r in rows:
                w.writerow({**r, 'top_errors': '; '.join(f'{n}: {k}' for n, k in r['top_errors'])})
        print(f'\nsaved {a.csv}')


if __name__ == '__main__':
    main()
