"""Stable digest of a test or benchmark run, for the C6 refactor gates (docs/plans/C6-planning-v2).

    python3 scripts/baseline_digest.py pytest <junit.xml>          one line per test: outcome and node id
    python3 scripts/baseline_digest.py bench <result.json> [...]   one line per case: verdicts and task rows

Only what a refactor must not change is kept. Timing and scheduling (IDs, timestamps, latencies, overlap
seconds, which robot claimed a task, robot utilisation) vary between identical runs and are left out.
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET

# No RU (robot utilisation): it depends on which robot claimed a task.
METRICS = ("SR", "GCR", "DSR", "Exe", "VCR", "EscR", "LLM_Calls", "Total_Tokens")
METRICS += ("capability_violations",)
TASK_FIELDS = ("sequence_order", "step_key", "primitive_type", "target_node", "item")
TASK_FIELDS += ("affinity_group", "depends_on", "required_capability", "status")
TASK_FIELDS += ("inspection_result", "cargo_verified")


def pytest_lines(path: str) -> list[str]:
    lines = []
    for case in ET.parse(path).getroot().iter("testcase"):
        outcome = "passed"
        for child in case:
            if child.tag in ("failure", "error", "skipped"):
                outcome = child.tag
        lines.append(f"{outcome} {case.get('classname')}::{case.get('name')}")
    return sorted(lines)


def checks(verdict: dict | None) -> dict | None:
    return None if verdict is None else verdict.get("checks")


def planning(block: dict | None) -> dict | None:
    if not block:
        return None
    return {
        "first_response": block.get("first_response"),
        "attempts": block.get("attempts"),
        "validator_retries": block.get("validator_retries"),
        "plan_first": checks(block.get("plan_first")),
        "plan_accepted": checks(block.get("plan_accepted")),
        "runtime": checks(block.get("runtime")),
    }


def task_row(row: dict) -> dict:
    return {field: row.get(field) for field in TASK_FIELDS}


def case_line(result: dict) -> str:
    trace = result.get("trace") or {}
    rows = [task_row(row) for row in trace.get("task_rows") or []]
    digest = {
        "arm": result.get("config"),
        "case": result.get("scenario"),
        "expected": result.get("expected"),
        "status": result.get("status"),
        "failure_stage": trace.get("failure_stage"),
        "rejection_reason": trace.get("rejection_reason"),
        "rule_rejection": trace.get("rule_rejection"),
        "metrics": {name: (result.get("metrics") or {}).get(name) for name in METRICS},
        "planning": planning(result.get("planning")),
        "tasks": sorted(rows, key=lambda row: json.dumps(row, sort_keys=True)),
    }
    return json.dumps(digest, sort_keys=True)


def bench_lines(paths: list[str]) -> list[str]:
    lines = []
    for path in paths:
        with open(path, encoding="utf-8") as file:
            lines += [case_line(result) for result in json.load(file)["results"]]
    return sorted(lines)


def main() -> None:
    kind, *paths = sys.argv[1:]
    lines = pytest_lines(paths[0]) if kind == "pytest" else bench_lines(paths)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
