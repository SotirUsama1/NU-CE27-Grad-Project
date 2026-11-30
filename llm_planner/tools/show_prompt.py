#!/usr/bin/env python3
"""Print the exact prompt the Task Manager LLM gets for a scenario.

    cd llm_planner && python3 tools/show_prompt.py S2            # print it
    python3 tools/show_prompt.py S2 --out prompts/                 # also save prompts/S2.txt
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from benchmark.scenario import load_scenario, snapshot_for  # noqa: E402
from planner.prompts import build_messages, estimate_tokens  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('scenario')
    ap.add_argument('--out')
    a = ap.parse_args()
    sc = load_scenario(a.scenario)
    fleet = sc.fleet_config()
    msgs = build_messages(fleet, snapshot_for(sc, fleet), sc.extra_rules)
    text = ''
    for m in msgs:
        text += f"==================== {m['role'].upper()} ({estimate_tokens(m['content'])} tokens approx.) ====================\n"
        text += m['content'] + '\n\n'
    print(text)
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        open(os.path.join(a.out, f'{sc.id}.txt'), 'w').write(text)


if __name__ == '__main__':
    main()
