"""Summarize C6 F3 runs (T015): per arm and ladder kind, plan and run correctness, output tokens, latency.

    python3 scripts/f3_summary.py M0=m0.json LLM_OLD=old.json LLM_COMPACT=compact.json > summary.md

Plan correctness is judged on the first answer (plan_first) and on the plan the system accepted (plan_accepted,
the rules' own plan for M0). SC-002: on the four EASY cases the compact format halves the median output tokens
of the first planning call or better, with plan_first correctness no lower than the old format.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

from benchmarks.expectations import HELDOUT_CLAUDE_KINDS, KINDS

EASY = ("EASY_SIMPLE", "EASY_PARALLEL", "EASY_PARALLEL_TRUCK_GATE", "EASY_SEQUENTIAL")


def case(result: dict) -> dict:
    planning = result.get("planning") or {}
    calls = [
        c
        for c in (result.get("trace") or {}).get("llm_calls") or []
        if c.get("phase") == "planning"
    ]
    first = calls[0] if calls else {}
    return {
        "first": bool((planning.get("plan_first") or {}).get("ok")),
        "accepted": bool((planning.get("plan_accepted") or {}).get("ok")),
        "run": bool((planning.get("runtime") or {}).get("ok")),
        "out": (first.get("tokens") or {}).get("output"),
        "secs": first["latency_ms"] / 1000 if first.get("latency_ms") else None,
        "calls": len(calls),
    }


def load(path: str) -> dict[str, dict]:
    return {r["scenario"]: case(r) for r in json.loads(Path(path).read_text())["results"]}


def median(values: list) -> str:
    values = [v for v in values if v is not None]
    return f"{statistics.median(values):.0f}" if values else "-"


def cell(cases: list[dict]) -> str:
    n = len(cases)
    right = [sum(c[k] for c in cases) for k in ("first", "accepted", "run")]
    return f"{right[0]}/{right[1]}/{right[2]} of {n}; out {median([c['out'] for c in cases])}"


def table(arms: dict[str, dict[str, dict]], by_kind: dict[str, list[str]] = KINDS) -> list[str]:
    kinds = sorted(by_kind)
    lines = ["| arm | " + " | ".join(kinds) + " |", "|---" * (len(kinds) + 1) + "|"]
    for arm, cases in arms.items():
        cells = [cell([cases[c] for c in by_kind[k] if c in cases]) for k in kinds]
        lines.append(f"| {arm} | " + " | ".join(cells) + " |")
    return lines


def sc002(arms: dict[str, dict[str, dict]], old: str, compact: str) -> list[str]:
    def stats(arm: str) -> tuple[float | None, int]:
        cases = [arms[arm][c] for c in EASY if c in arms[arm]]
        outs = [c["out"] for c in cases if c["out"] is not None]
        return (statistics.median(outs) if outs else None), sum(c["first"] for c in cases)

    (old_out, old_ok), (new_out, new_ok) = stats(old), stats(compact)
    halves = old_out is not None and new_out is not None and new_out <= old_out / 2
    verdict = "PASS" if halves and new_ok >= old_ok else "FAIL"
    return [
        (
            f"SC-002 on {len(EASY)} EASY cases: median first-call output tokens {old}={old_out},"
            f" {compact}={new_out}; plan_first correct {old}={old_ok}, {compact}={new_ok} -> {verdict}"
        )
    ]


def main(argv: list[str]) -> None:
    arms = {label: load(path) for label, path in (arg.split("=", 1) for arg in argv)}
    print(
        "Cells: plan right on first answer / accepted plan right / run right, of n; median first-call output"
    )
    print("tokens.\n")
    print("\n".join(table(arms)))
    if any(case.startswith("HC_") for cases in arms.values() for case in cases):
        print("\nHeld-out set written by Claude (reported apart):\n")
        print("\n".join(table(arms, HELDOUT_CLAUDE_KINDS)))
    secs = {arm: median([c["secs"] for c in cases.values()]) for arm, cases in arms.items()}
    print(f"\nMedian first-call latency (s): {secs}")
    if {"LLM_OLD", "LLM_COMPACT"} <= arms.keys():
        print("\n" + "\n".join(sc002(arms, "LLM_OLD", "LLM_COMPACT")))


if __name__ == "__main__":
    main(sys.argv[1:])
