"""The Markdown report of a benchmark run (out of run_benchmark.py)."""

from __future__ import annotations

from .trace import FAILURE_STAGES

LEGEND = (
    "SR_feasible: success on missions expected to complete. RejR: missions expected to be rejected "
    "that were rejected. CRR: those rejected for the expected reason (SR counts only these). "
    "SR_std_runs: standard deviation of SR across runs."
)
PLANNING_LEGEND = (
    "first_try_semantic: the first model answer is a correct plan (or, for an infeasible case, a "
    "reasoned infeasible answer). accepted_semantic: the plan the system accepted. execution: both "
    "shipments completed correctly. three_way_overlap: three robots ran tasks over a common interval."
)


def _row(cells) -> str:
    return "| " + " | ".join(cells) + " |"


def markdown_report(mode, model, columns, table, configs, failures, planning) -> str:
    """Summary table, failure stages per configuration, then the planning verdicts when there are any."""
    markdown = [
        f"# Warehouse benchmark ({mode})",
        "",
        f"Model: {model or 'none'}",
        "",
        _row(columns),
        _row("---" for _ in columns),
        *[
            _row(
                f"{row[column]:.3f}" if isinstance(row[column], float) else str(row[column])
                for column in columns
            )
            for row in table
        ],
        "",
        LEGEND,
        "",
        "## Failure stages (cases per first cause)",
        "",
    ]
    stages = [
        stage
        for stage in (*FAILURE_STAGES, "untraced")
        if any(stage in counts for counts in failures.values())
    ]
    markdown += [
        _row(["config", *stages]),
        _row(["---"] * (len(stages) + 1)),
        *[_row([config, *(str(failures[config].get(s, 0)) for s in stages)]) for config in configs],
        "",
    ]
    if planning:
        names = [k for k in planning[0] if k not in ("first_failed",)]
        markdown += [
            "## C5 planning verdicts (n/N)",
            "",
            _row(names),
            _row("---" for _ in names),
            *[_row(str(row[k]) for k in names) for row in planning],
            "",
            PLANNING_LEGEND,
            "",
        ]
    return "\n".join(markdown)
