"""Run warehouse ablations and write JSON, Markdown, and CSV results.

Run from backend with the package on PYTHONPATH. Use a Redis instance reserved
for benchmarks. Gazebo mode connects to an existing, localized fleet at home.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import asyncpg

from helpers.config import get_settings
from models import Database
from stores.agents.prompts import PLANNER_PROMPT_VARIANTS
from stores.llm import build_llm, model_name
from stores.redis.RedisStore import RedisStore
from stores.topo import TopoGraphStore
from stores.topo.path_reservations import PathReservations

from .report import write_results
from .runtime import CONFIGS, run_case
from .scenarios import ALL_SCENARIOS, SCENARIOS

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
    parser.add_argument(
        "--scenarios",
        help="comma-separated scenario IDs (default is the historical twelve; the C5 PLAN_* cases run only "
        "when named)",
    )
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
    parser.add_argument(
        "--box-facts",
        choices=("on", "off"),
        default="on",
        help="give the planner the catalog facts of the boxes the mission names (C5 grounding arm)",
    )
    parser.add_argument(
        "--planner-prompt",
        choices=PLANNER_PROMPT_VARIANTS,
        default="default",
        help="planner prompt variant; c5_easy: easy-box examples, group and waiting guidance, retries that show "
        "the previous candidate (C5 iteration 2)",
    )
    args = parser.parse_args()
    if (
        args.runs < 1
        or args.llm_timeout <= 0
        or (args.execution_timeout is not None and args.execution_timeout <= 0)
    ):
        parser.error("runs and timeouts must be positive")
    args.configs = _parse(parser, args.configs, set(CONFIGS))
    if args.scenarios:
        args.scenarios = _parse(parser, args.scenarios, {case.id for case in ALL_SCENARIOS})
    return args


def _git(*command: str) -> str:
    try:
        return subprocess.run(
            ["git", *command], cwd=BACKEND, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def run_info(args, settings, model: str | None) -> dict:
    """What a result depends on (no secrets): commit, uncommitted files, model, endpoint, timeouts, arm."""
    return {
        "commit": _git("rev-parse", "--short", "HEAD"),
        "dirty_files": [line[3:] for line in _git("status", "--porcelain", "--", ".").splitlines()],
        "model": model,
        "base_url": settings.OPENAI_BASE_URL or None if model else None,
        "llm_timeout_s": args.llm_timeout,
        "execution_timeout_s": args.execution_timeout,
        "box_facts": args.box_facts == "on",
        "planner_prompt": args.planner_prompt,
        "configs": args.configs,
        "scenarios": args.scenarios or [case.id for case in SCENARIOS],
        "runs": args.runs,
        "mode": args.mode,
    }


async def run(args) -> None:
    settings = get_settings()
    needs_model = any(CONFIGS[key].use_llm and not CONFIGS[key].scripted for key in args.configs)
    llm = build_llm() if needs_model else None
    if llm is None and needs_model:
        raise SystemExit("Set OPENAI_API_KEY to run the LLM configurations.")
    topo = TopoGraphStore(str(BACKEND / "data" / "topo_graph.json")).ensure_loaded()
    reservations = PathReservations(topo)
    if args.mode == "sim_mock":
        settings.LOAD_UNLOAD_DELAY_S = 0.05
    execution_timeout = args.execution_timeout or (30.0 if args.mode == "sim_mock" else 600.0)
    model = model_name(settings) if llm is not None else None
    info = run_info(args, settings, model)
    calls_dir = args.output.with_suffix(".calls")
    rows = []
    async with benchmark_stores(settings.DATABASE_URL, settings.REDIS_URL) as (db, redis):
        for run_number in range(1, args.runs + 1):
            for config in args.configs:
                for scenario in ALL_SCENARIOS:
                    if (args.scenarios and scenario.id not in args.scenarios) or (
                        not args.scenarios and scenario.opt_in
                    ):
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
                        box_facts=args.box_facts == "on",
                        planner_prompt=args.planner_prompt,
                    )
                    artifact = result.pop("artifact")
                    calls_dir.mkdir(parents=True, exist_ok=True)
                    side = calls_dir / f"run{run_number}-{config}-{scenario.id}.json"
                    side.write_text(json.dumps(artifact, indent=2, default=str) + "\n")
                    rows.append({**result, "run": run_number, "artifact": str(side)})
                    verdict = result.get("planning") or {}
                    print(
                        f"{run_number} {config} {scenario.id} {result['status']}"
                        + (
                            f" first={verdict.get('first_response')}"
                            f" plan_first={(verdict.get('plan_first') or verdict.get('rejection') or {}).get('ok')}"
                            f" runtime={(verdict.get('runtime') or {}).get('ok')}"
                            f" three_way={(verdict.get('parallelism') or {}).get('three_way_s')}"
                            if verdict
                            else ""
                        ),
                        flush=True,
                    )
                    write_results(args.output, rows, args.mode, model, info)


def main() -> None:
    logging.basicConfig(level=get_settings().BENCH_LOG_LEVEL)
    asyncio.run(run(_arguments()))


if __name__ == "__main__":
    main()
