"""Write a benchmark run's results: JSON, CSV and Markdown next to each other, with the C5 planning verdicts
(out of run_benchmark.py)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from statistics import mean

from .metrics import METRIC_NAMES, SUMMARY_NAMES, aggregate
from .report_markdown import markdown_report
from .trace import stage_counts


def planning_summary(rows: list[dict]) -> list[dict]:
    """n/N per C5 case and configuration: first-try and accepted semantic success, correct rejection,
    execution, three-way overlap; makespan of successful executions; latency, tokens, timeouts."""
    table = []
    keys = dict.fromkeys((row["config"], row["scenario"]) for row in rows if row.get("planning"))
    for config, scenario in keys:
        cases = [r for r in rows if (r["config"], r["scenario"]) == (config, scenario)]
        verdicts = [r["planning"] for r in cases]
        n = len(cases)

        def count(predicate, verdicts=verdicts, n=n) -> str:
            return f"{sum(bool(predicate(v)) for v in verdicts)}/{n}"

        rejection = all("rejection" in v for v in verdicts)
        executed = [
            r["metrics"]["Makespan_s"]
            for r in cases
            if (r["planning"].get("runtime") or {}).get("ok")
        ]
        entry = {
            "config": config,
            "scenario": scenario,
            "runs": n,
            "first_try_semantic": count(
                (lambda v: v["rejection"].get("detection") == "first_response")
                if rejection
                else (lambda v: v["plan_first"]["ok"])
            ),
            "accepted_semantic": "-" if rejection else count(lambda v: v["plan_accepted"]["ok"]),
            "correct_rejection": count(lambda v: v["rejection"]["ok"]) if rejection else "-",
            "execution": "-" if rejection else count(lambda v: v["runtime"]["ok"]),
            "three_way_overlap": "-"
            if rejection or verdicts[0].get("parallelism") is None
            else count(lambda v: (v.get("parallelism") or {}).get("ok")),
            "makespan_s_successful": [round(value, 3) for value in executed],
            "plan_latency_ms_mean": round(mean(r["metrics"]["Plan_Latency_ms"] for r in cases), 1),
            "tokens_mean": round(mean(r["metrics"]["Total_Tokens"] for r in cases), 1),
            "timeouts": sum(v.get("first_response") == "timeout" for v in verdicts),
            "first_failed": sorted(
                {
                    str((v.get("rejection") or v.get("plan_first") or {}).get("first_failed"))
                    for v in verdicts
                    if not (v.get("rejection") or v.get("plan_first") or {}).get("ok")
                }
            ),
        }
        table.append(entry)
    return table


def write_results(
    output: Path, rows: list[dict], mode: str, model: str | None, info: dict | None = None
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    table = aggregate(rows)
    planning = planning_summary(rows)
    configs = list(dict.fromkeys(row["config"] for row in rows))
    failures = {
        config: stage_counts([row for row in rows if row["config"] == config]) for config in configs
    }
    output.write_text(
        json.dumps(
            {
                "mode": mode,
                "model": model,
                **({"run_info": info} if info else {}),
                "summary": table,
                **({"planning_summary": planning} if planning else {}),
                "failure_stages": failures,
                "results": rows,
            },
            indent=2,
        )
        + "\n"
    )
    columns = ["config", "cases", *METRIC_NAMES, *SUMMARY_NAMES]
    with output.with_suffix(".csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(table)
    output.with_suffix(".md").write_text(
        markdown_report(mode, model, columns, table, configs, failures, planning)
    )
