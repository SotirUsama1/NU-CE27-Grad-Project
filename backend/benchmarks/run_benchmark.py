"""Run warehouse ablations and write JSON, Markdown, and CSV results.

Run from backend with the package on PYTHONPATH. Use a Redis instance reserved
for benchmarks. Gazebo mode connects to an existing, localized fleet at home.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import asyncpg

from helpers.config import get_settings
from models import Database
from stores.agents.graph import build_llm
from stores.redis.RedisStore import RedisStore
from stores.topo import TopoGraphStore
from stores.topo.path_reservations import PathReservations

from .metrics import METRIC_NAMES, SUMMARY_NAMES, aggregate
from .trace import FAILURE_STAGES, stage_counts
from .runtime import CONFIGS, run_case
from .scenarios import SCENARIOS

BACKEND = Path(__file__).resolve().parents[1]


@asynccontextmanager
async def benchmark_stores(database_url: str, redis_url: str):
    """Keep benchmark rows separate from operational tables."""
    admin = await asyncpg.connect(database_url)
    schema = f"benchmark_{uuid4().hex}"
    database = Database()
    redis = RedisStore(redis_url)

    async def init(connection):
        await connection.set_type_codec(
            "jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads
        )

    try:
        await admin.execute(f"CREATE SCHEMA {schema}")
        database.pool = await asyncpg.create_pool(
            database_url,
            min_size=1,
            max_size=5,
            init=init,
            server_settings={"search_path": schema},
        )
        await database.pool.execute((BACKEND / "sql" / "schema.sql").read_text())
        await redis.connect()
        yield database, redis
    finally:
        await redis.disconnect()
        await database.disconnect()
        await admin.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        await admin.close()


def _parse(parser: argparse.ArgumentParser, values: str, allowed: set[str]) -> list[str]:
    chosen = [value.strip() for value in values.split(",")]
    unknown = set(chosen) - allowed
    if unknown or len(set(chosen)) != len(chosen):
        parser.error(f"invalid selection {values!r}; choose from {', '.join(sorted(allowed))}")
    return chosen


def _arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("sim_mock", "gazebo"), default="sim_mock")
    parser.add_argument("--configs", default="M0_RULE_BASED", help="comma-separated ablation IDs")
    parser.add_argument("--scenarios", help="comma-separated scenario IDs (default is all twelve)")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--output", type=Path, default=Path("benchmarks/results/ablation.json"))
    parser.add_argument("--llm-timeout", type=float, default=30.0, help="seconds per model call")
    parser.add_argument(
        "--legacy-fleet-specs",
        action="store_true",
        help="register robots with the generic Track B profiles (50/10 kg, no arm) instead of "
        "data/fleet_specs.json, to reproduce Track B results",
    )
    parser.add_argument("--execution-timeout", type=float, help="seconds after each plan")
    args = parser.parse_args()
    if (
        args.runs < 1
        or args.llm_timeout <= 0
        or (args.execution_timeout is not None and args.execution_timeout <= 0)
    ):
        parser.error("runs and timeouts must be positive")
    args.configs = _parse(parser, args.configs, set(CONFIGS))
    if args.scenarios:
        args.scenarios = _parse(parser, args.scenarios, {case.id for case in SCENARIOS})
    return args


def write_results(output: Path, rows: list[dict], mode: str, model: str | None) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    table = aggregate(rows)
    configs = list(dict.fromkeys(row["config"] for row in rows))
    failures = {
        config: stage_counts([row for row in rows if row["config"] == config]) for config in configs
    }
    output.write_text(
        json.dumps(
            {
                "mode": mode,
                "model": model,
                "summary": table,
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
    markdown = [
        f"# Warehouse benchmark ({mode})",
        "",
        f"Model: {model or 'none'}",
        "",
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
        *[
            "| "
            + " | ".join(
                f"{row[column]:.3f}" if isinstance(row[column], float) else str(row[column])
                for column in columns
            )
            + " |"
            for row in table
        ],
        "",
        "SR_feasible: success on missions expected to complete. RejR: missions expected to be rejected "
        "that were rejected. CRR: those rejected for the expected reason (SR counts only these). "
        "SR_std_runs: standard deviation of SR across runs.",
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
        "| config | " + " | ".join(stages) + " |",
        "| --- | " + " | ".join("---" for _ in stages) + " |",
        *[
            f"| {config} | " + " | ".join(str(failures[config].get(stage, 0)) for stage in stages) + " |"
            for config in configs
        ],
        "",
    ]
    output.with_suffix(".md").write_text("\n".join(markdown))


async def run(args) -> None:
    settings = get_settings()
    llm = build_llm() if any(CONFIGS[key].use_llm for key in args.configs) else None
    if llm is None and any(CONFIGS[key].use_llm for key in args.configs):
        raise SystemExit("Set OPENAI_API_KEY to run the LLM configurations.")
    topo = TopoGraphStore(str(BACKEND / "data" / "topo_graph.json")).ensure_loaded()
    reservations = PathReservations(topo)
    if args.mode == "sim_mock":
        settings.LOAD_UNLOAD_DELAY_S = 0.05
    execution_timeout = args.execution_timeout or (30.0 if args.mode == "sim_mock" else 600.0)
    model = settings.OPENAI_MODEL if llm is not None else None
    rows = []
    async with benchmark_stores(settings.DATABASE_URL, settings.REDIS_URL) as (db, redis):
        for run_number in range(1, args.runs + 1):
            for config in args.configs:
                for scenario in SCENARIOS:
                    if args.scenarios and scenario.id not in args.scenarios:
                        continue
                    result = await run_case(
                        db,
                        redis,
                        topo,
                        scenario,
                        config,
                        llm=llm,
                        mode=args.mode,
                        rosbridge_url=settings.ROSBRIDGE_WS_URL,
                        llm_timeout_s=args.llm_timeout,
                        execution_timeout_s=execution_timeout,
                        fleet_specs=not args.legacy_fleet_specs,
                        reservations=reservations,
                    )
                    rows.append({**result, "run": run_number})
                    print(f"{run_number} {config} {scenario.id} {result['status']}", flush=True)
                    write_results(args.output, rows, args.mode, model)


def main() -> None:
    logging.basicConfig(level=logging.ERROR)
    asyncio.run(run(_arguments()))


if __name__ == "__main__":
    main()
