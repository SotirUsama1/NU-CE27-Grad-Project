"""C1b acceptance runner: one API navigation mission on the live fleet, judged by independent evidence.

Contract: docs/plans/C1b-live-navigation/contracts/runner-cli.md (commands, exit codes, run folder, rules
V01-V14 and C01-C08). Run from ``backend/``::

    PYTHONPATH=src python3 -m acceptance.live_mission {preflight,run,cancel-check} [options]

``evaluate`` and ``evaluate_cancel`` are pure: every I/O step only gathers evidence for them. A PASS needs a
new FollowPath goal of the assigned robot that Nav2 reported SUCCEEDED while Gazebo ground truth put that robot
at the target; HTTP and mission status alone never pass.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import dataclasses
import datetime as dt
import hashlib
import importlib.metadata
import json
import math
import subprocess
import sys
import time
import traceback
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import urlsplit

# ---------------------------------------------------------------------------------------------------------
# Constants (contracts/runner-cli.md, data-model.md Run.thresholds)
# ---------------------------------------------------------------------------------------------------------

MIN_TRAVEL_M = 0.55
MAX_FINAL_ERROR_M = 0.55
DEADLINE_S = 900
MAX_PAIR_SIM_S = 1.0
MAX_PAIR_WALL_S = 2.0
CLAIM_TOLERANCE_S = 1.0
SUCCESS_AFTER_COMPLETE_S = 5.0
CANCEL_STOP_SPEED_MPS = 0.05
CANCEL_STOP_WINDOW_SIM_S = 3.0
CANCEL_STOP_START_SIM_S = 10.0
CANCEL_STOP_MAX_GAP_SIM_S = 0.5  # largest sim gap between two samples inside a C07 window
CANCEL_MIN_DRIVE_M = (
    0.5  # C03: R must have driven this far from its pre-submission pose when the cancel is sent
)
CANCEL_TERMINAL_WALL_S = 60.0
PINNED_FLEET_IMAGE = "sha256:35942cf17db31d3a49f2bf46eb47350061148a437bcac1fcb255f11c6a6099cb"
FLEET_CONTAINER = "cyberscape-fleet"

PASS, FAIL, BLOCKED, ERROR = 0, 1, 2, 3
EXIT_CODES = {"PASS": PASS, "FAIL": FAIL, "BLOCKED": BLOCKED}

RUN_RULES = tuple(f"V{i:02d}" for i in range(1, 15))
PREFLIGHT_RULES = ("V01", "V02")
CANCEL_RULES = tuple(f"C{i:02d}" for i in range(1, 9))
RULES_BY_COMMAND = {"preflight": PREFLIGHT_RULES, "run": RUN_RULES, "cancel-check": CANCEL_RULES}
BLOCKING_RULES = frozenset({"V01", "V02", "V03", "V04", "C01"})
REQUIREMENT = {
    "V01": "FR-007", "V02": "FR-001", "V03": "FR-002", "V04": "FR-002", "V05": "FR-003",
    "V06": "FR-003", "V07": "FR-003", "V08": "FR-004", "V09": "FR-004", "V10": "FR-004",
    "V11": "FR-005", "V12": "FR-005", "V13": "FR-005", "V14": "FR-005",
    **{rule: "FR-010" for rule in CANCEL_RULES},
}  # fmt: skip
NOT_REACHED = "not reached"
TERMINAL_MISSION = frozenset({"COMPLETED", "REJECTED", "ESCALATED", "CANCELED"})
GOAL_EXECUTING, GOAL_SUCCEEDED, GOAL_CANCELED = 2, 4, 5

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
FEAT = REPO / "docs" / "plans" / "C1b-live-navigation"
PROVENANCE_PATHS = (
    "Sim/gzScripts/runFleetBridge",
    "Sim/ros_ws/src/warehouse_navigation/test/smoke_mixed_fleet.py",
    "backend/acceptance/__init__.py",
    "backend/acceptance/live_mission.py",
    "backend/regression_tests/test_live_mission_acceptance.py",
    "docs/plans/C1b-live-navigation/spec.md",
    "docs/plans/C1b-live-navigation/contracts/runner-cli.md",
    "docs/plans/C1b-live-navigation/contracts/http-api.md",
    "docs/plans/C1b-live-navigation/contracts/evidence.schema.json",
    *sorted(
        f"docs/plans/C1b-live-navigation/qs/{p.name}"
        for p in (Path(__file__).resolve().parents[2] / "docs/plans/C1b-live-navigation/qs").glob(
            "*.sh"
        )
    ),
)
UNITS = {"distance": "m", "angle": "rad", "time": "s"}
SERVICE_CONTAINERS = {"postgres": "c1b-live-pg", "redis": "c1b-live-redis"}
PREFLIGHT_CHECKS = (
    "settings_isolation", "postgres", "postgres_empty", "redis", "rosbridge", "sim_clock",
    "c1_fleet_checks", "ground_truth", "heartbeats", "api_health", "api_auth", "api_services_started",
    "worker_deterministic", "action_status_parse", "fleet_image",
)  # fmt: skip
API_STARTED_LINES = (
    "Dispatcher background tasks started",
    "HeartbeatMonitor background task started",
)
WORKER_DETERMINISTIC_LINE = "deterministic mode"


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)  # noqa: UP017 - host runtime is Python 3.10


# ---------------------------------------------------------------------------------------------------------
# Evidence records (data-model.md)
# ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PreflightCheck:
    """One preflight check (data-model.md "Preflight check")."""

    name: str
    passed: bool
    observed: Any
    detail: str
    at_wall: dt.datetime
    required: bool = True


@dataclass(frozen=True)
class HttpExchange:
    """One API call (data-model.md "Mission trace", http.jsonl)."""

    at_wall: dt.datetime
    method: str
    path: str
    status: int | None
    request_headers: Mapping[str, str]
    request_body: Any
    response_body: Any
    elapsed_ms: float


@dataclass(frozen=True)
class MotionSample:
    """Ground-truth pose of one robot (data-model.md MotionSample)."""

    at_wall: dt.datetime
    sim_rx: float | None
    robot: str
    sim_time: float
    x: float
    y: float
    yaw: float
    frame_id: str


@dataclass(frozen=True)
class ActionSample:
    """First observation of one goal in one status (data-model.md ActionSample)."""

    at_wall: dt.datetime
    sim_rx: float | None
    robot: str
    action: str
    goal_id: str
    status: int
    goal_accepted_sim: float | None


@dataclass(frozen=True)
class TaskRow:
    """One row of the read-only tasks query (data-model.md TaskRow)."""

    id: str
    sequence_order: int
    primitive_type: str
    target_node: str | None
    status: str
    assigned_robot_id: str | None
    claimed_at: dt.datetime | None
    completed_at: dt.datetime | None
    params: Any = None
    step_key: str | None = None


@dataclass(frozen=True)
class RobotTelemetry:
    """Two DB reads of one robot at least 2 s apart (V04, C01)."""

    robot: str
    first_sim: float | None
    second_sim: float | None
    gap_s: float
    at_wall: dt.datetime
    x: float | None
    y: float | None
    status: str | None

    @property
    def ok(self) -> bool:
        return (
            self.first_sim is not None
            and self.second_sim is not None
            and self.second_sim > self.first_sim
            and self.gap_s >= 2.0
            and self.x is not None
            and self.y is not None
            and self.status == "IDLE"
        )


@dataclass(frozen=True)
class Evidence:
    """Everything ``evaluate`` judges. ``None`` means the step was not reached."""

    run_id: str
    command: str
    robots: tuple[str, ...]
    target_node: str
    target_xy: tuple[float, float]
    settings_problems: tuple[str, ...]
    started_at_wall: dt.datetime
    preflight: tuple[PreflightCheck, ...] | None = None
    registrations: tuple[HttpExchange, ...] | None = None
    telemetry: tuple[RobotTelemetry, ...] | None = None
    submit: HttpExchange | None = None
    replay: HttpExchange | None = None
    submitted_at_wall: dt.datetime | None = None
    terminal_status: str | None = None
    terminal_at_wall: dt.datetime | None = None
    deadline_hit: bool = False
    deadline_s: float = DEADLINE_S
    mission_rows_for_key: int | None = None
    tasks: tuple[TaskRow, ...] | None = None
    tasks_read_at: dt.datetime | None = None
    supervisory_history: tuple[Mapping[str, Any], ...] = ()
    baseline_goal_ids: Mapping[str, Mapping[str, tuple[str, ...]]] = field(default_factory=dict)
    actions: tuple[ActionSample, ...] = ()
    motion: tuple[MotionSample, ...] = ()


@dataclass(frozen=True)
class CancelEvidence:
    """Everything ``evaluate_cancel`` judges. ``None`` means the step was not reached."""

    run_id: str
    robots: tuple[str, ...]
    settings_problems: tuple[str, ...]
    api_auth_ok: bool | None = None
    telemetry: tuple[RobotTelemetry, ...] | None = None
    submit: HttpExchange | None = None
    submitted_at_wall: dt.datetime | None = None
    pre_cancel_task: TaskRow | None = None
    pre_cancel_read_at: dt.datetime | None = None
    baseline_goal_ids: Mapping[str, Mapping[str, tuple[str, ...]]] = field(default_factory=dict)
    actions: tuple[ActionSample, ...] = ()
    motion: tuple[MotionSample, ...] = ()
    cancel_response: HttpExchange | None = None
    cancel_sent_wall: dt.datetime | None = None
    cancel_sent_sim: float | None = None
    canceled_at_wall: dt.datetime | None = None
    robot_status_after: str | None = None
    robot_status_at: dt.datetime | None = None


@dataclass(frozen=True)
class Rule:
    id: str
    requirement: str
    passed: bool
    observed: Any
    expected: Any
    evidence: str
    evidence_at: dt.datetime | None


@dataclass(frozen=True)
class Verdict:
    run_id: str
    command: str
    verdict: str
    first_failure: str | None
    rules: tuple[Rule, ...]
    mission_id: str | None
    assigned_robot: str | None


# ---------------------------------------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------------------------------------


def goal_id_hex(uuid: Any) -> str:
    """32-char hex of a ``unique_identifier_msgs/UUID`` as rosbridge sends it (base64 str, or 16 ints)."""
    if isinstance(uuid, str):
        raw = base64.b64decode(uuid, validate=True)
    elif isinstance(uuid, list | tuple):
        raw = bytes(uuid)
    else:
        raise TypeError(f"goal uuid has unexpected type {type(uuid).__name__}")
    if len(raw) != 16:
        raise ValueError(f"goal uuid has {len(raw)} bytes, expected 16")
    return raw.hex()


def settings_guard(settings: Mapping[str, Any]) -> list[str]:
    """Problems that make a run unsafe (V01): operational ports, non-loopback hosts, an LLM key."""
    problems = []
    for key, forbidden_port in (("DATABASE_URL", 5432), ("REDIS_URL", 6379)):
        parts = urlsplit(str(settings.get(key) or ""))
        if parts.hostname not in ("127.0.0.1", "localhost"):
            problems.append(f"{key} host {parts.hostname!r} is not loopback")
        try:
            port = parts.port
        except ValueError:
            port = None
        if port is None or port == forbidden_port:
            problems.append(
                f"{key} port {port} is missing (scheme default {forbidden_port}) or operational"
            )
    if settings.get("OPENAI_API_KEY"):
        problems.append("OPENAI_API_KEY is not empty")
    return problems


def _secret_key(key: str) -> bool:
    upper = key.upper()
    if (
        upper == "IDEMPOTENCY-KEY"
    ):  # the run id, not a secret: V06 evidence must show the replay reused it
        return False
    return upper == "X-API-KEY" or "KEY" in upper or "TOKEN" in upper


def redact(obj: Any) -> Any:
    """Copy of ``obj`` with non-empty secret values replaced by ``<redacted>`` (empty stays ``""``)."""
    if isinstance(obj, Mapping):
        return {
            k: ("<redacted>" if _secret_key(str(k)) and v not in ("", None) else redact(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list | tuple):
        return [redact(v) for v in obj]
    return obj


def plan_integrity(
    tasks: Sequence[TaskRow], rows_for_key: int | None, history: Sequence[Mapping[str, Any]]
) -> tuple[bool, dict[str, Any]]:
    """V07: one mission for the key and no duplicated plan.

    The deterministic recovery paths never add tasks (RETRY updates the failed task; REPLAN deletes the
    unfinished tasks and re-inserts them at the same sequence positions). The only path that adds tasks is
    PATCH_DAG, which records the added step keys in ``supervisory_history[*].add_step_keys``. So every task
    outside the initial plan must carry a step key that a recorded recovery added; anything else (for example
    the plan inserted a second time by a replayed request) is unexplained and fails.
    """
    seqs = [t.sequence_order for t in tasks]
    keys = [t.step_key for t in tasks if t.step_key]
    plan = initial_plan(tasks)
    extras = [t for t in tasks if t not in plan]
    added = {str(k) for entry in history for k in (entry.get("add_step_keys") or [])}
    unexplained = [t for t in extras if not t.step_key or t.step_key not in added]
    shape = [(t.primitive_type, t.target_node) for t in plan]
    extra_shape = [
        (t.primitive_type, t.target_node) for t in sorted(extras, key=lambda t: t.sequence_order)
    ]
    copies_plan = bool(shape) and any(
        extra_shape[i : i + len(shape)] == shape for i in range(len(extra_shape) - len(shape) + 1)
    )
    ok = (
        rows_for_key == 1
        and bool(seqs)
        and len(seqs) == len(set(seqs))
        and len(keys) == len(set(keys))
        and not unexplained
    )
    observed = {
        "mission_rows_for_key": rows_for_key,
        "sequence_orders": seqs,
        "initial_plan_ids": [t.id for t in plan],
        "extra_tasks": [
            {"id": t.id, "sequence_order": t.sequence_order, "primitive_type": t.primitive_type,
             "target_node": t.target_node, "step_key": t.step_key}
            for t in extras
        ],
        "recovery_added_step_keys": sorted(added),
        "unexplained_task_ids": [t.id for t in unexplained],
        "extra_tasks_repeat_initial_plan": copies_plan,
    }  # fmt: skip
    return ok, observed


def registration_ok(registrations: Sequence[HttpExchange], robots: Sequence[str]) -> bool:
    """V03 and the run flow's gate (T037): every robot answered 201 with a non-empty robot_type and specs."""
    return len(registrations) == len(robots) and all(
        x.status == 201 and bool(_body(x).get("robot_type")) and bool(_body(x).get("specs"))
        for x in registrations
    )


def initial_plan(tasks: Sequence[TaskRow]) -> list[TaskRow]:
    """Tasks of the two lowest distinct sequence positions (data-model.md "Initial plan")."""
    positions = sorted({t.sequence_order for t in tasks})[:2]
    return sorted(
        (t for t in tasks if t.sequence_order in positions), key=lambda t: t.sequence_order
    )


def first_seen(actions: Iterable[ActionSample]) -> dict[tuple[str, str, str], ActionSample]:
    seen: dict[tuple[str, str, str], ActionSample] = {}
    for a in sorted(actions, key=lambda a: a.at_wall):
        seen.setdefault((a.robot, a.action, a.goal_id), a)
    return seen


def pair_motion(
    sample: ActionSample, motion: Sequence[MotionSample]
) -> tuple[MotionSample | None, str]:
    """The robot's motion sample paired with an action sample, within the pairing bounds, or why not."""
    own = [m for m in motion if m.robot == sample.robot]
    if sample.sim_rx is None:
        return None, "action sample has no sim time"
    if not own:
        return None, "no motion samples"
    best = min(own, key=lambda m: abs(m.sim_time - sample.sim_rx))  # type: ignore[operator]
    dsim = abs(best.sim_time - sample.sim_rx)
    dwall = abs((best.at_wall - sample.at_wall).total_seconds())
    if dsim > MAX_PAIR_SIM_S or dwall > MAX_PAIR_WALL_S:
        return None, f"stale pair: dsim={dsim:.2f} s, dwall={dwall:.2f} s"
    return best, f"dsim={dsim:.2f} s, dwall={dwall:.2f} s"


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _body(exchange: HttpExchange | None) -> Mapping[str, Any]:
    body = exchange.response_body if exchange else None
    return body if isinstance(body, Mapping) else {}


def _rule(
    rule_id: str,
    passed: bool,
    observed: Any,
    expected: Any,
    evidence: str,
    at: dt.datetime | None = None,
) -> Rule:
    """One evaluated rule; ``at`` is the cited record's wall time (constitution I: file, field, timestamp)."""
    return Rule(rule_id, REQUIREMENT[rule_id], bool(passed), observed, expected, evidence, at)


def _not_reached(rule_id: str, expected: Any) -> Rule:
    return Rule(rule_id, REQUIREMENT[rule_id], False, None, expected, NOT_REACHED, None)


def assemble(
    run_id: str,
    command: str,
    rules: Mapping[str, Rule],
    mission_id: str | None,
    robot: str | None,
) -> Verdict:
    ordered = tuple(rules[r] for r in RULES_BY_COMMAND[command])
    failing = [r.id for r in ordered if not r.passed]
    first = failing[0] if failing else None
    verdict = "PASS" if first is None else ("BLOCKED" if first in BLOCKING_RULES else "FAIL")
    return Verdict(run_id, command, verdict, first, ordered, mission_id, robot)


# ---------------------------------------------------------------------------------------------------------
# evaluate(): rules V01-V14 (contracts/runner-cli.md)
# ---------------------------------------------------------------------------------------------------------


def _v10(e: Evidence, nav: TaskRow) -> Rule:
    expected = (
        f"new follow_path goal of {nav.assigned_robot_id}: not in baseline, first seen >= claimed_at - "
        f"{CLAIM_TOLERANCE_S} s, status 4 <= completed_at + {SUCCESS_AFTER_COMPLETE_S} s, paired sample "
        f"(<= {MAX_PAIR_SIM_S} s sim, <= {MAX_PAIR_WALL_S} s wall) <= {MAX_FINAL_ERROR_M} m from target"
    )
    robot = nav.assigned_robot_id
    if robot is None or nav.claimed_at is None or nav.completed_at is None:
        return _rule(
            "V10", False, "task has no robot, claim or completion time", expected, "tasks.json"
        )
    baseline = set(e.baseline_goal_ids.get(robot, {}).get("follow_path", ()))
    firsts = first_seen(e.actions)
    reasons = []
    for s in sorted(e.actions, key=lambda a: a.at_wall):
        if s.robot != robot or s.action != "follow_path" or s.status != GOAL_SUCCEEDED:
            continue
        seen = firsts[(s.robot, s.action, s.goal_id)].at_wall
        if s.goal_id in baseline:
            reasons.append(f"{s.goal_id}: in the pre-submission baseline")
        elif seen < nav.claimed_at - dt.timedelta(seconds=CLAIM_TOLERANCE_S):
            reasons.append(f"{s.goal_id}: first seen {seen.isoformat()} before the claim")
        elif s.at_wall > nav.completed_at + dt.timedelta(seconds=SUCCESS_AFTER_COMPLETE_S):
            reasons.append(f"{s.goal_id}: succeeded {s.at_wall.isoformat()} after completion")
        else:
            paired, why = pair_motion(s, e.motion)
            if paired is None:
                reasons.append(f"{s.goal_id}: {why}")
                continue
            error = _dist((paired.x, paired.y), e.target_xy)
            if error > MAX_FINAL_ERROR_M:
                reasons.append(f"{s.goal_id}: succeeded {error:.2f} m from the target ({why})")
                continue
            observed = {
                "goal_id": s.goal_id,
                "task_id": nav.id,
                "robot": robot,
                "first_seen_wall": seen,
                "claimed_at": nav.claimed_at,
                "succeeded_wall": s.at_wall,
                "succeeded_sim_rx": s.sim_rx,
                "completed_at": nav.completed_at,
                "paired_sample": {"at_wall": paired.at_wall, "sim_time": paired.sim_time, "x": paired.x,
                                  "y": paired.y},
                "paired_error_m": round(error, 3),
                "pairing": why,
            }  # fmt: skip
            return _rule("V10", True, observed, expected, f"actions.jsonl#{s.goal_id}", s.at_wall)
    observed = {"robot": robot, "rejected": reasons or ["no follow_path status 4 for this robot"]}
    return _rule("V10", False, observed, expected, "actions.jsonl")


def _unreached(rules: dict[str, Rule], ids: Iterable[str]) -> None:
    for rule_id in ids:
        rules.setdefault(
            rule_id, _not_reached(rule_id, "a later step; an earlier rule stopped the run")
        )


def evaluate(e: Evidence) -> Verdict:
    """Pure verdict for ``preflight`` and ``run`` evidence. Every rule of the command is emitted once."""
    rules: dict[str, Rule] = {}
    rules["V01"] = _rule(
        "V01", not e.settings_problems, list(e.settings_problems) or "loopback scratch services, no LLM key",
        "loopback hosts, explicit ports not 5432/6379, empty OPENAI_API_KEY", "manifest.json#settings",
        e.started_at_wall,
    )  # fmt: skip
    if e.preflight is not None:
        failed = [c.name for c in e.preflight if not c.passed]
        names = [c.name for c in e.preflight]
        complete = names == list(PREFLIGHT_CHECKS)
        rules["V02"] = _rule(
            "V02", not failed and complete,
            failed[0] if failed else (names if complete else f"preflight incomplete: {names}"),
            list(PREFLIGHT_CHECKS), f"preflight.json#{failed[0] if failed else 'all'}",
            e.preflight[-1].at_wall if e.preflight else None,
        )  # fmt: skip
    if (
        e.command == "preflight"
        or e.preflight is None
        or "V02" in rules
        and not rules["V02"].passed
    ):
        _unreached(rules, RULES_BY_COMMAND[e.command])
        return assemble(e.run_id, e.command, rules, None, None)

    if e.registrations is not None:
        rules["V03"] = _rule(
            "V03", registration_ok(e.registrations, e.robots),
            [{"path": x.path, "status": x.status, "body": _body(x).get("id"), "robot_type": _body(x).get("robot_type"),
              "specs": _body(x).get("specs")} for x in e.registrations],
            "201 with non-empty robot_type and specs for every robot", "http.jsonl#POST /robots",
            e.registrations[-1].at_wall if e.registrations else None,
        )  # fmt: skip
    if e.telemetry is not None:
        ok = {t.robot for t in e.telemetry if t.ok} == set(e.robots)
        rules["V04"] = _rule(
            "V04", ok, [dataclasses.asdict(t) for t in e.telemetry],
            "advancing sim_time_last_seen over >= 2 s, x/y set, IDLE, for every robot", "robots.jsonl#telemetry",
            max((t.at_wall for t in e.telemetry), default=None),
        )  # fmt: skip
    if e.submit is None or any(r in rules and not rules[r].passed for r in ("V03", "V04")):
        _unreached(rules, RUN_RULES)
        return assemble(e.run_id, e.command, rules, None, None)

    mission_id = _body(e.submit).get("id")
    rules["V05"] = _rule(
        "V05", e.submit.status == 201 and bool(mission_id), {"status": e.submit.status, "id": mission_id},
        "201 with an id", "http.jsonl#POST /missions", e.submit.at_wall,
    )  # fmt: skip
    replay_id = _body(e.replay).get("id")
    rules["V06"] = _rule(
        "V06", e.replay is not None and e.replay.status == 201 and bool(mission_id) and replay_id == mission_id,
        {"status": e.replay.status if e.replay else None, "id": replay_id}, f"201 with id {mission_id}",
        "http.jsonl#POST /missions (replay)", e.replay.at_wall if e.replay else None,
    )  # fmt: skip
    tasks = e.tasks or ()
    plan = initial_plan(tasks)
    v07_ok, v07_observed = plan_integrity(tasks, e.mission_rows_for_key, e.supervisory_history)
    rules["V07"] = _rule(
        "V07", v07_ok, v07_observed,
        "mission_rows_for_key == 1, unique sequence_order and step_key, and every task outside the initial plan "
        "added by a recorded recovery (supervisory_history add_step_keys); no unexplained copy of the plan",
        "tasks.json#tasks", e.tasks_read_at,
    )  # fmt: skip
    shape = [[t.primitive_type, t.target_node] for t in plan]
    rules["V08"] = _rule(
        "V08",
        len(plan) == 2 and shape[0] == ["NAVIGATE_TO", e.target_node] and shape[1][0] == "REPORT_STATUS",
        shape, [["NAVIGATE_TO", e.target_node], ["REPORT_STATUS", "any"]], "tasks.json#tasks", e.tasks_read_at,
    )  # fmt: skip
    nav = plan[0] if plan and plan[0].primitive_type == "NAVIGATE_TO" else None
    robot = nav.assigned_robot_id if nav else None
    rules["V09"] = _rule(
        "V09", robot in e.robots, {"task_id": nav.id if nav else None, "assigned_robot_id": robot},
        list(e.robots), "tasks.json#assigned_robot_id", e.tasks_read_at,
    )  # fmt: skip
    rules["V10"] = (
        _v10(e, nav)
        if nav
        else _rule("V10", False, "no NAVIGATE_TO task", "new FollowPath success", "tasks.json")
    )
    deadline_at = (
        e.submitted_at_wall + dt.timedelta(seconds=e.deadline_s) if e.submitted_at_wall else None
    )
    in_time = (
        e.terminal_status == "COMPLETED"
        and not e.deadline_hit
        and e.terminal_at_wall is not None
        and deadline_at is not None
        and e.terminal_at_wall <= deadline_at
    )
    plan_done = len(plan) == 2 and all(t.status == "COMPLETED" for t in plan)
    rules["V11"] = _rule(
        "V11", in_time and plan_done,
        {"terminal_status": e.terminal_status, "deadline_hit": e.deadline_hit,
         "deadline_at_wall": deadline_at, "terminal_at_wall": e.terminal_at_wall,
         "initial_plan_status": [t.status for t in plan]},
        "COMPLETED before the deadline, both initial-plan tasks COMPLETED", "mission_status.jsonl#terminal",
        e.terminal_at_wall,
    )  # fmt: skip
    own = sorted((m for m in e.motion if m.robot == robot), key=lambda m: m.at_wall)
    before = [m for m in own if e.submitted_at_wall and m.at_wall <= e.submitted_at_wall]
    after = [m for m in own if e.terminal_at_wall and m.at_wall >= e.terminal_at_wall]
    if before and own:
        start, end = before[-1], own[-1]
        travel = _dist((end.x, end.y), (start.x, start.y))
        error = _dist((end.x, end.y), e.target_xy)
        rules["V12"] = _rule(
            "V12", travel >= MIN_TRAVEL_M,
            {"start": {"x": start.x, "y": start.y, "sim_time": start.sim_time, "at_wall": start.at_wall},
             "end": {"x": end.x, "y": end.y, "sim_time": end.sim_time, "at_wall": end.at_wall},
             "displacement_m": round(travel, 3)},
            f">= {MIN_TRAVEL_M} m", f"motion.jsonl#{robot}", end.at_wall,
        )  # fmt: skip
        rules["V13"] = _rule(
            "V13", error <= MAX_FINAL_ERROR_M,
            {"end": {"x": end.x, "y": end.y, "frame_id": end.frame_id}, "target": list(e.target_xy),
             "final_error_m": round(error, 3)},
            f"<= {MAX_FINAL_ERROR_M} m", f"motion.jsonl#{robot}", end.at_wall,
        )  # fmt: skip
    else:
        rules["V12"] = _rule(
            "V12",
            False,
            "no motion sample before submission",
            f">= {MIN_TRAVEL_M} m",
            "motion.jsonl",
        )
        rules["V13"] = _rule(
            "V13", False, "no motion sample", f"<= {MAX_FINAL_ERROR_M} m", "motion.jsonl"
        )
    frames = sorted({m.frame_id for m in before + after})
    rules["V14"] = _rule(
        "V14", bool(before) and bool(after) and all(frames),
        {"before": len(before), "after": len(after), "frame_ids": frames},
        "samples before submission and after the terminal state, non-empty frame id", f"motion.jsonl#{robot}",
        after[-1].at_wall if after else None,
    )  # fmt: skip
    return assemble(e.run_id, e.command, rules, mission_id, robot)


# ---------------------------------------------------------------------------------------------------------
# evaluate_cancel(): rules C01-C08
# ---------------------------------------------------------------------------------------------------------


def cancel_goal(e: CancelEvidence) -> tuple[ActionSample | None, str]:
    """C03's goal: the robot's newest new follow_path goal whose latest status before the cancel is 2."""
    task = e.pre_cancel_task
    if task is None or task.assigned_robot_id is None or task.claimed_at is None:
        return None, "no claimed task in the pre-cancel snapshot"
    if e.cancel_sent_wall is None:
        return None, "cancel not sent"
    robot = task.assigned_robot_id
    baseline = set(e.baseline_goal_ids.get(robot, {}).get("follow_path", ()))
    firsts = first_seen(e.actions)
    latest: dict[str, ActionSample] = {}
    for a in sorted(e.actions, key=lambda a: a.at_wall):
        if a.robot == robot and a.action == "follow_path" and a.at_wall < e.cancel_sent_wall:
            latest[a.goal_id] = a
    floor = task.claimed_at - dt.timedelta(seconds=CLAIM_TOLERANCE_S)
    candidates = [
        a
        for g, a in latest.items()
        if a.status == GOAL_EXECUTING
        and g not in baseline
        and firsts[(robot, "follow_path", g)].at_wall >= floor
    ]
    if not candidates:
        last = {g: a.status for g, a in latest.items()}
        return None, f"no new goal of {robot} executing at the cancel (latest statuses: {last})"
    newest = max(candidates, key=lambda a: firsts[(robot, "follow_path", a.goal_id)].at_wall)
    return newest, f"{robot} goal {newest.goal_id} executing at the cancel"


def driven_before_cancel(e: CancelEvidence, robot: str | None) -> dict[str, Any] | None:
    """Distance from R's last sample at or before submission to its last sample before the cancel (C03)."""
    if robot is None or e.submitted_at_wall is None or e.cancel_sent_wall is None:
        return None
    own = sorted((m for m in e.motion if m.robot == robot), key=lambda m: m.at_wall)
    before = [m for m in own if m.at_wall <= e.submitted_at_wall]
    at_cancel = [m for m in own if m.at_wall <= e.cancel_sent_wall]
    if not before or not at_cancel:
        return None
    start, last = before[-1], at_cancel[-1]
    return {
        "driven_m": round(_dist((last.x, last.y), (start.x, start.y)), 4),
        "start_sim": start.sim_time, "at_cancel_sim": last.sim_time,
    }  # fmt: skip


def evaluate_cancel(e: CancelEvidence) -> Verdict:
    """Pure verdict for ``cancel-check`` evidence. Every rule C01-C08 is emitted once."""
    rules: dict[str, Rule] = {}
    ready = (
        not e.settings_problems
        and e.api_auth_ok is True
        and e.telemetry is not None
        and {t.robot for t in e.telemetry if t.ok} == set(e.robots)
    )
    rules["C01"] = _rule(
        "C01", ready,
        {"settings_problems": list(e.settings_problems), "api_auth_ok": e.api_auth_ok,
         "telemetry": [dataclasses.asdict(t) for t in e.telemetry or ()]},
        "settings guard passes, API auth works, all robots IDLE with advancing telemetry", "robots.jsonl#telemetry",
        max((t.at_wall for t in e.telemetry or ()), default=None),
    )  # fmt: skip
    if not ready or e.submit is None:
        _unreached(rules, CANCEL_RULES)
        return assemble(e.run_id, "cancel-check", rules, None, None)
    task = e.pre_cancel_task
    robot = task.assigned_robot_id if task else None
    mission_id = _body(e.submit).get("id")
    rules["C02"] = _rule(
        "C02", e.submit.status == 201 and bool(mission_id), {"status": e.submit.status, "id": mission_id},
        "201 with an id", "http.jsonl#POST /missions", e.submit.at_wall,
    )  # fmt: skip
    goal, why = cancel_goal(e)
    drive = driven_before_cancel(e, robot)
    rules["C03"] = _rule(
        "C03", goal is not None and drive is not None and drive["driven_m"] >= CANCEL_MIN_DRIVE_M,
        {"goal_id": goal.goal_id if goal else None, "detail": why, "robot": robot,
         "claimed_at": task.claimed_at if task else None, "executing_wall": goal.at_wall if goal else None,
         "pre_cancel_snapshot": "tasks_pre_cancel.json#task", "pre_cancel_read_at": e.pre_cancel_read_at,
         "drive": drive},
        f"a new follow_path goal of R executing (status 2) when the cancel was sent, and R driven >= "
        f"{CANCEL_MIN_DRIVE_M} m from its pre-submission pose by then",
        f"actions.jsonl#{goal.goal_id if goal else 'follow_path'}", goal.at_wall if goal else None,
    )  # fmt: skip
    status = e.cancel_response.status if e.cancel_response else None
    answer = _body(e.cancel_response).get("status")
    rules["C04"] = _rule(
        "C04", (status, answer) in ((200, "CANCELED"), (202, "CANCELING")), {"status": status, "body": answer},
        "200 CANCELED or 202 CANCELING", "http.jsonl#POST /missions/{id}/cancel",
        e.cancel_response.at_wall if e.cancel_response else None,
    )  # fmt: skip
    delay = (
        (e.canceled_at_wall - e.cancel_sent_wall).total_seconds()
        if e.canceled_at_wall and e.cancel_sent_wall
        else None
    )
    rules["C05"] = _rule(
        "C05", delay is not None and delay <= CANCEL_TERMINAL_WALL_S, {"seconds": delay},
        f"CANCELED within {CANCEL_TERMINAL_WALL_S} s wall", "mission_status.jsonl#CANCELED", e.canceled_at_wall,
    )  # fmt: skip
    canceled = [
        a
        for a in sorted(e.actions, key=lambda a: a.at_wall)
        if goal is not None
        and a.goal_id == goal.goal_id
        and a.status == GOAL_CANCELED
        and e.cancel_sent_wall is not None
        and a.at_wall >= e.cancel_sent_wall
    ]
    rules["C06"] = _rule(
        "C06", bool(canceled),
        {"goal_id": goal.goal_id if goal else None, "status5_wall": canceled[0].at_wall if canceled else None},
        "the C03 goal reaches status 5 after the cancel", f"actions.jsonl#{goal.goal_id if goal else ''}",
        canceled[0].at_wall if canceled else None,
    )  # fmt: skip
    rules["C07"] = _c07(e, robot)
    rules["C08"] = _rule(
        "C08", e.robot_status_after == "IDLE", {"robot": robot, "status": e.robot_status_after},
        "IDLE", "robots.jsonl#after_cancel", e.robot_status_at,
    )  # fmt: skip
    return assemble(e.run_id, "cancel-check", rules, mission_id, robot)


def stop_window(samples: Sequence[MotionSample], cancel_sim: float) -> tuple[bool, dict[str, Any]]:
    """C07: R stopped after the cancel.

    Looks for a window of consecutive ground-truth samples that starts between ``cancel_sim`` and
    ``cancel_sim + CANCEL_STOP_START_SIM_S``, spans at least ``CANCEL_STOP_WINDOW_SIM_S`` of sim time, has no
    gap between samples larger than ``CANCEL_STOP_MAX_GAP_SIM_S``, and whose travelled path (the sum of the
    distances between consecutive samples, not the distance from the first sample) is at most
    ``CANCEL_STOP_SPEED_MPS`` x the window's span. Path length catches a robot that moves back and forth
    inside a small area, which a largest-displacement test would miss.
    """
    own = sorted(samples, key=lambda m: m.sim_time)
    latest_start = cancel_sim + CANCEL_STOP_START_SIM_S
    best: dict[str, Any] | None = None
    for i, start in enumerate(own):
        if start.sim_time < cancel_sim:
            continue
        if start.sim_time > latest_start:
            break
        path, gap_max, end = 0.0, 0.0, None
        for prev, cur in zip(own[i:], own[i + 1 :], strict=False):
            gap = cur.sim_time - prev.sim_time
            gap_max = max(gap_max, gap)
            if gap > CANCEL_STOP_MAX_GAP_SIM_S:
                break
            path += _dist((cur.x, cur.y), (prev.x, prev.y))
            if cur.sim_time - start.sim_time >= CANCEL_STOP_WINDOW_SIM_S:
                end = cur
                break
        if end is None:
            continue
        span = end.sim_time - start.sim_time
        window = {
            "window_start_sim": start.sim_time, "window_end_sim": end.sim_time, "span_s": round(span, 3),
            "path_m": round(path, 4), "mean_speed_mps": round(path / span, 4), "max_gap_sim_s": round(gap_max, 3),
            "net_displacement_m": round(_dist((end.x, end.y), (start.x, start.y)), 4),
            "cancel_sent_sim": cancel_sim, "start_at_wall": start.at_wall,
        }  # fmt: skip
        if path <= CANCEL_STOP_SPEED_MPS * span:
            return True, window
        best = best or window
    return False, best or {
        "cancel_sent_sim": cancel_sim,
        "samples": len(own),
        "detail": "no complete window",
    }


def _c07(e: CancelEvidence, robot: str | None) -> Rule:
    """C07 per contract: see ``stop_window``."""
    expected = (
        f"window >= {CANCEL_STOP_WINDOW_SIM_S} s sim starting within {CANCEL_STOP_START_SIM_S} s sim after the "
        f"cancel, sample gaps <= {CANCEL_STOP_MAX_GAP_SIM_S} s sim, path length <= {CANCEL_STOP_SPEED_MPS} m/s "
        "x span"
    )
    if robot is None or e.cancel_sent_sim is None:
        return _rule("C07", False, "no robot or no cancel sim time", expected, "motion.jsonl")
    ok, observed = stop_window([m for m in e.motion if m.robot == robot], e.cancel_sent_sim)
    at = observed.pop("start_at_wall", None)
    if ok:
        return _rule("C07", True, observed, expected, f"motion.jsonl#{robot}", at)
    return _rule("C07", False, observed, expected, "motion.jsonl")


# ---------------------------------------------------------------------------------------------------------
# Verdict output
# ---------------------------------------------------------------------------------------------------------


def _jsonable(value: Any) -> Any:
    if isinstance(value, dt.datetime):
        return value.isoformat()
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {k: _jsonable(v) for k, v in dataclasses.asdict(value).items()}
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [_jsonable(v) for v in value]
    return value


def verdict_to_dict(v: Verdict) -> dict[str, Any]:
    return {
        "run_id": v.run_id,
        "command": v.command,
        "verdict": v.verdict,
        "first_failure": v.first_failure,
        "rules": [_jsonable(dataclasses.asdict(r)) for r in v.rules],
        "mission_id": v.mission_id,
        "assigned_robot": v.assigned_robot,
    }


def check_complete(verdict: Mapping[str, Any]) -> None:
    """Raise ValueError unless the verdict dict is complete and internally consistent."""
    command = verdict.get("command")
    if command not in RULES_BY_COMMAND:
        raise ValueError(f"unknown command {command!r}")
    order = RULES_BY_COMMAND[command]
    ids = [r.get("id") for r in verdict.get("rules", [])]
    if sorted(ids) != sorted(order) or len(ids) != len(set(ids)):
        raise ValueError(f"rules {ids} are not exactly {list(order)}")
    by_id = {r["id"]: r for r in verdict["rules"]}
    failing = [i for i in order if not by_id[i]["passed"]]
    first = failing[0] if failing else None
    if verdict.get("first_failure") != first:
        raise ValueError(
            f"first_failure {verdict.get('first_failure')!r} is not the lowest failing rule {first!r}"
        )
    want = "PASS" if first is None else ("BLOCKED" if first in BLOCKING_RULES else "FAIL")
    if verdict.get("verdict") != want:
        raise ValueError(f"verdict {verdict.get('verdict')!r} does not match its rules ({want})")
    for rule in verdict["rules"]:
        if rule["passed"] and (
            rule["observed"] is None or "#" not in rule["evidence"] or not rule.get("evidence_at")
        ):
            raise ValueError(
                f"{rule['id']} passed without observed value, evidence pointer or timestamp"
            )


def write_verdict(run_dir: Path, verdict: Verdict) -> dict[str, Any]:
    data = verdict_to_dict(verdict)
    check_complete(data)
    (run_dir / "verdict.json").write_text(json.dumps(data, indent=2) + "\n")
    return data


# ---------------------------------------------------------------------------------------------------------
# Run folder writer
# ---------------------------------------------------------------------------------------------------------


class RunFolder:
    """Append-only evidence files of one run (contracts/runner-cli.md "Run folder")."""

    def __init__(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=False)
        self.path = path
        self._files: dict[str, TextIO] = {}
        # Run.events, filled in place as requests go out, so a crash after a send still records it (T038).
        self.events: dict[str, Any] = {}

    def append(self, name: str, record: Any) -> None:
        handle = self._files.get(name)
        if handle is None:
            handle = self._files[name] = (self.path / name).open("a", encoding="utf-8")
        handle.write(json.dumps(_jsonable(record)) + "\n")
        handle.flush()

    def write_json(self, name: str, data: Any) -> None:
        (self.path / name).write_text(json.dumps(_jsonable(data), indent=2) + "\n")

    def close(self) -> None:
        for handle in self._files.values():
            handle.close()
        self._files.clear()


# ---------------------------------------------------------------------------------------------------------
# Observer: one rosbridge socket for /clock, ground truth, heartbeats and Nav2 action status
# ---------------------------------------------------------------------------------------------------------


class Observer:
    """Reads rosbridge and records MotionSample and ActionSample evidence with both clocks."""

    ACTIONS = ("follow_path", "compute_path_to_pose")

    def __init__(self, url: str, robots: Sequence[str], folder: RunFolder) -> None:
        self.url = url
        self.robots = tuple(robots)
        self.folder = folder
        self.socket: Any = None
        self.reader: asyncio.Task[None] | None = None
        self.clock: float | None = None
        self.clock_samples: list[tuple[float, float]] = []  # (monotonic wall, sim)
        self.poses: dict[str, MotionSample] = {}
        self.heartbeats: dict[str, list[tuple[float, str]]] = {r: [] for r in self.robots}
        self.statuses: dict[tuple[str, str, str], int] = {}
        self.goal_ids: dict[str, dict[str, set[str]]] = {
            r: {a: set() for a in self.ACTIONS} for r in self.robots
        }
        self.actions: list[ActionSample] = []
        self.motion: list[MotionSample] = []
        self.status_messages: dict[str, int] = {r: 0 for r in self.robots}
        self.raw_status: dict[str, Any] = {}
        self.parse_errors: list[str] = []
        self.record_motion = False

    async def connect(self, timeout: float = 10.0) -> None:
        import websockets

        self.socket = await asyncio.wait_for(websockets.connect(self.url, max_size=None), timeout)
        from stores.ros.RosBridgeStore import build_subscribe

        subscriptions = [build_subscribe("/clock", "rosgraph_msgs/msg/Clock")]
        subscriptions[0]["throttle_rate"] = 200
        for robot in self.robots:
            odom = build_subscribe(f"/{robot}/ground_truth/odom", "nav_msgs/msg/Odometry")
            odom["throttle_rate"] = 200
            subscriptions += [odom, build_subscribe(f"/{robot}/heartbeat", "std_msgs/msg/Header")]
            subscriptions += [
                build_subscribe(
                    f"/{robot}/{action}/_action/status", "action_msgs/msg/GoalStatusArray"
                )
                for action in self.ACTIONS
            ]
        for op in subscriptions:
            await self.socket.send(json.dumps(op))
        self.reader = asyncio.create_task(self._read())

    async def close(self) -> None:
        if self.reader:
            self.reader.cancel()
            await asyncio.gather(self.reader, return_exceptions=True)
        if self.socket is not None:
            with contextlib.suppress(Exception):
                await self.socket.close()

    async def _read(self) -> None:
        assert self.socket is not None
        async for message in self.socket:
            event = json.loads(message)
            if event.get("op") == "publish":
                try:
                    self.handle(event["topic"], event["msg"], utcnow())
                except (KeyError, TypeError, ValueError) as exc:
                    self.parse_errors.append(f"{event.get('topic')}: {exc!r}")

    @staticmethod
    def _stamp(stamp: Mapping[str, Any] | None) -> float | None:
        if not stamp:
            return None
        return float(stamp.get("sec", 0)) + float(stamp.get("nanosec", 0)) / 1e9

    def handle(self, topic: str, msg: Mapping[str, Any], at_wall: dt.datetime) -> None:
        if topic == "/clock":
            self.clock = self._stamp(msg["clock"])
            if self.clock is not None:
                self.clock_samples.append((time.monotonic(), self.clock))
            return
        parts = topic.split("/")
        robot, rest = parts[1], "/".join(parts[2:])
        if rest == "ground_truth/odom":
            p = msg["pose"]["pose"]
            q = p["orientation"]
            yaw = math.atan2(
                2 * (q["w"] * q["z"] + q["x"] * q["y"]), 1 - 2 * (q["y"] ** 2 + q["z"] ** 2)
            )
            sample = MotionSample(
                at_wall, self.clock, robot, self._stamp(msg["header"]["stamp"]) or 0.0,
                float(p["position"]["x"]), float(p["position"]["y"]), yaw, str(msg["header"].get("frame_id", "")),
            )  # fmt: skip
            self.poses[robot] = sample
            if self.record_motion:
                self.motion.append(sample)
                self.folder.append("motion.jsonl", sample)
        elif rest == "heartbeat":
            self.heartbeats[robot].append(
                (self._stamp(msg.get("stamp")) or 0.0, str(msg.get("frame_id", "")))
            )
            del self.heartbeats[robot][:-5]
        elif rest.endswith("/_action/status"):
            action = rest.split("/")[0]
            self.status_messages[robot] += 1
            self.raw_status.setdefault(f"{robot}/{action}", msg)
            for row in msg.get("status_list", []):
                info = row["goal_info"]
                goal = goal_id_hex(info["goal_id"]["uuid"])
                status = int(row["status"])
                self.goal_ids[robot][action].add(goal)
                key = (robot, action, goal)
                if self.statuses.get(key) == status:
                    continue
                self.statuses[key] = status
                sample = ActionSample(
                    at_wall, self.clock, robot, action, goal, status, self._stamp(info.get("stamp"))
                )
                self.actions.append(sample)
                self.folder.append("actions.jsonl", sample)

    def freeze_baseline(self) -> dict[str, dict[str, tuple[str, ...]]]:
        """Every goal UUID seen so far per robot and action (data-model.md ActionSample.baseline_goal_ids)."""
        return {
            r: {a: tuple(sorted(ids)) for a, ids in per.items()} for r, per in self.goal_ids.items()
        }

    def real_time_factor(self) -> float | None:
        if len(self.clock_samples) < 2:
            return None
        (w0, s0), (w1, s1) = self.clock_samples[0], self.clock_samples[-1]
        return round((s1 - s0) / (w1 - w0), 4) if w1 > w0 else None

    async def wait_clock(self, after: float, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.clock is not None and self.clock >= after:
                return True
            await asyncio.sleep(0.2)
        return False


# ---------------------------------------------------------------------------------------------------------
# I/O context: settings, HTTP, database
# ---------------------------------------------------------------------------------------------------------


class Context:
    """Live resources of one command. Created after the settings guard passed."""

    def __init__(self, args: argparse.Namespace, settings: Any, folder: RunFolder) -> None:
        import httpx

        self.args = args
        self.settings = settings
        self.folder = folder
        self.robots = tuple(r for r in args.robots.split(",") if r)
        self.http = httpx.AsyncClient(base_url=args.api_url, timeout=10.0)
        self.db: Any = None
        self.exchanges: list[HttpExchange] = []

    async def close(self) -> None:
        await self.http.aclose()
        if self.db is not None:
            await self.db.close()

    async def call(
        self, method: str, path: str, *, body: Any = None, headers: Mapping[str, str] | None = None,
        auth: bool = True,
    ) -> HttpExchange:  # fmt: skip
        sent = dict(headers or {})
        if auth:
            sent["X-API-Key"] = self.settings.AUTH_API_KEY
        start, at_wall = time.monotonic(), utcnow()
        status: int | None
        try:
            response = await self.http.request(method, path, json=body, headers=sent)
            status = response.status_code
            try:
                payload: Any = response.json()
            except ValueError:
                payload = response.text
        except Exception as exc:  # noqa: BLE001 - a transport failure is evidence, not a crash
            status, payload = None, f"transport error: {exc!r}"
        exchange = HttpExchange(
            at_wall, method, path, status, redact(sent), body, redact(payload), round((time.monotonic() - start) * 1000, 1)
        )  # fmt: skip
        self.exchanges.append(exchange)
        self.folder.append("http.jsonl", exchange)
        return exchange

    async def connect_db(self) -> None:
        import asyncpg

        self.db = await asyncio.wait_for(asyncpg.connect(self.settings.DATABASE_URL), 10)

    async def robot_rows(self) -> dict[str, Mapping[str, Any]]:
        rows = await self.db.fetch(
            "SELECT id, status, current_node, x, y, yaw, sim_time_last_seen FROM robots WHERE id = ANY($1)",
            list(self.robots),
        )
        return {row["id"]: dict(row) for row in rows}

    async def tasks(self, mission_id: str) -> tuple[TaskRow, ...]:
        rows = await self.db.fetch(
            "SELECT id, sequence_order, primitive_type, target_node, status, assigned_robot_id, claimed_at, "
            "completed_at, params, step_key FROM tasks WHERE mission_id = $1 ORDER BY sequence_order",
            mission_id,
        )
        return tuple(
            TaskRow(
                r["id"],
                r["sequence_order"],
                r["primitive_type"],
                r["target_node"],
                r["status"],
                r["assigned_robot_id"],
                r["claimed_at"],
                r["completed_at"],
                json.loads(r["params"]) if isinstance(r["params"], str) else r["params"],
                r["step_key"],
            )
            for r in rows
        )

    async def telemetry(self, timeout: float = 60.0) -> tuple[RobotTelemetry, ...]:
        """Two DB reads >= 2 s apart until every robot advances, IDLE, with x/y (V04, C01)."""
        deadline = time.monotonic() + timeout
        result: tuple[RobotTelemetry, ...] = ()
        while True:
            first, t0 = await self.robot_rows(), time.monotonic()
            await asyncio.sleep(2.5)
            second, t1, at_wall = await self.robot_rows(), time.monotonic(), utcnow()
            result = tuple(
                RobotTelemetry(
                    r,
                    (first.get(r) or {}).get("sim_time_last_seen"),
                    (second.get(r) or {}).get("sim_time_last_seen"),
                    round(t1 - t0, 3),
                    at_wall,
                    (second.get(r) or {}).get("x"),
                    (second.get(r) or {}).get("y"),
                    (second.get(r) or {}).get("status"),
                )
                for r in self.robots
            )
            if all(t.ok for t in result) or time.monotonic() > deadline:
                return result

    async def snapshot(self, label: str) -> dict[str, Mapping[str, Any]]:
        """RobotSnapshot records (api and db) for every robot; returns the API rows by robot id."""
        listing = await self.call("GET", "/robots")
        rows = await self.robot_rows()
        db_at = utcnow()
        api_rows: dict[str, Mapping[str, Any]] = {}
        for robot in self.robots:
            api = next(
                (
                    r
                    for r in listing.response_body or []
                    if isinstance(r, Mapping) and r.get("id") == robot
                ),
                {},
            )
            db = rows.get(robot, {})
            api_rows[robot] = {**api, "_at_wall": listing.at_wall}
            # Each record carries its own observation time: the API row the listing's, the DB row its read
            # (T042: C08 cites the API record with the listing's at_wall).
            for source, row, seen in (("api", api, listing.at_wall), ("db", db, db_at)):
                self.folder.append("robots.jsonl", {
                    "at_wall": seen, "label": label, "source": source, "robot_id": robot,
                    "status": row.get("status"), "current_node": row.get("current_node"), "x": row.get("x"),
                    "y": row.get("y"), "yaw": row.get("yaw"), "sim_time_last_seen": row.get("sim_time_last_seen"),
                })  # fmt: skip
        return api_rows


# ---------------------------------------------------------------------------------------------------------
# Preflight (data-model.md "Preflight check")
# ---------------------------------------------------------------------------------------------------------


def topo_graph() -> dict[str, Any]:
    return json.loads((BACKEND / "data" / "topo_graph.json").read_text())


def container_image_id(name: str) -> str | None:
    """Full image ID of a running container (read-only ``docker inspect``), or None."""
    try:
        out = subprocess.run(
            ["docker", "inspect", name, "--format", "{{.Image}}"],
            capture_output=True, text=True, check=False, timeout=30,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def fleet_image_id() -> str | None:
    return container_image_id(FLEET_CONTAINER)


async def preflight(
    ctx: Context, observer: Observer, problems: Sequence[str]
) -> tuple[PreflightCheck, ...]:
    checks: list[PreflightCheck] = []
    nodes = topo_graph()["nodes"]

    def add(name: str, passed: bool, observed: Any, detail: str = "") -> bool:
        checks.append(PreflightCheck(name, bool(passed), observed, detail, utcnow()))
        return bool(passed)

    async def probe() -> bool:
        if not add("settings_isolation", not problems, list(problems) or "ok"):
            return False
        try:
            await ctx.connect_db()
            tables = await ctx.db.fetchval(
                "SELECT count(*) FROM unnest(ARRAY['robots','missions','tasks']) t WHERE to_regclass(t) IS NOT NULL"
            )
        except Exception as exc:  # noqa: BLE001
            return add("postgres", False, repr(exc))
        if not add("postgres", tables == 3, {"tables": tables}):
            return False
        counts = {
            t: await ctx.db.fetchval(f"SELECT count(*) FROM {t}")
            for t in ("robots", "missions", "tasks")
        }
        if not add("postgres_empty", not any(counts.values()), counts):
            return False
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(ctx.settings.REDIS_URL)
            pong = await asyncio.wait_for(client.ping(), 5)
            await client.aclose()
        except Exception as exc:  # noqa: BLE001
            return add("redis", False, repr(exc))
        if not add("redis", pong is True, pong):
            return False
        try:
            await observer.connect()
        except Exception as exc:  # noqa: BLE001
            return add("rosbridge", False, repr(exc), ctx.args.rosbridge_url)
        add("rosbridge", True, ctx.args.rosbridge_url)
        if not add("sim_clock", *await clock_advances(observer)):
            return False
        smoke = await asyncio.to_thread(
            run_smoke_checks, ctx.args, ctx.folder.path / "smoke_checks.log"
        )
        if not add("c1_fleet_checks", smoke[0], smoke[1]):
            return False
        recent = {r: observer.poses.get(r) for r in ctx.robots}
        fresh = {
            r: p is not None and (utcnow() - p.at_wall).total_seconds() < 5
            for r, p in recent.items()
        }
        if not add("ground_truth", all(fresh.values()),
                   {r: (p.x, p.y, p.frame_id) if p else None for r, p in recent.items()}):  # fmt: skip
            return False
        beats = {r: observer.heartbeats.get(r, []) for r in ctx.robots}
        beat_ok = {
            r: len(b) >= 2 and b[-1][0] > b[0][0] and b[-1][1] in nodes for r, b in beats.items()
        }
        if not add(
            "heartbeats", all(beat_ok.values()), {r: b[-1] if b else None for r, b in beats.items()}
        ):
            return False
        health = await ctx.call("GET", "/health", auth=False)
        if not add("api_health", health.status == 200, health.status):
            return False
        authed = await ctx.call("GET", "/robots")
        anonymous = await ctx.call("GET", "/robots", auth=False)
        if not add("api_auth", authed.status == 200 and anonymous.status == 401,
                   {"with_key": authed.status, "without_key": anonymous.status}):  # fmt: skip
            return False
        api_log = _read_log(ctx.args.api_log)
        if not add("api_services_started", all(line in api_log for line in API_STARTED_LINES),
                   [line for line in API_STARTED_LINES if line in api_log]):  # fmt: skip
            return False
        worker_log = _read_log(ctx.args.worker_log)
        if not add(
            "worker_deterministic",
            WORKER_DETERMINISTIC_LINE in worker_log,
            WORKER_DETERMINISTIC_LINE in worker_log,
        ):
            return False
        ctx.folder.write_json("action_status_raw.json", observer.raw_status)
        if not add("action_status_parse", not observer.parse_errors,
                   {"messages": observer.status_messages, "errors": observer.parse_errors[:5]},
                   "no goal yet means no status message; every received message decoded"):  # fmt: skip
            return False
        image = await asyncio.to_thread(fleet_image_id)
        return add("fleet_image", image == PINNED_FLEET_IMAGE, image, PINNED_FLEET_IMAGE)

    await probe()
    ctx.folder.write_json("preflight.json", checks)
    return tuple(checks)


def run_smoke_checks(args: argparse.Namespace, log: Path) -> tuple[bool, str]:
    try:
        out = subprocess.run(
            [sys.executable, args.smoke_script, "--url", args.rosbridge_url, "--checks-only"],
            capture_output=True, text=True, timeout=300, check=False,
            env={**_clean_env(), "PYTHONPATH": str(BACKEND / "src")},
        )  # fmt: skip
    except subprocess.TimeoutExpired as exc:
        log.write_text(f"timeout after 300 s\n{exc.stdout or ''}{exc.stderr or ''}")
        return False, "timeout after 300 s"
    log.write_text(f"$ exit {out.returncode}\n{out.stdout}{out.stderr}")
    passed = out.returncode == 0 and "PASS: fleet ready" in out.stdout
    return passed, f"exit {out.returncode}" + (
        "" if passed else f": {(out.stdout + out.stderr)[-300:]}"
    )


def _clean_env() -> dict[str, str]:
    import os

    return {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}


# ---------------------------------------------------------------------------------------------------------
# Manifest (data-model.md Run)
# ---------------------------------------------------------------------------------------------------------


def _git(*args: str) -> str:
    out = subprocess.run(
        ["git", "-C", str(REPO), *args], capture_output=True, check=False, timeout=30
    )
    return out.stdout.decode(errors="replace")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def code_files() -> list[dict[str, str]]:
    """data-model.md Run.code_files: content hash and git state of every provenance path."""
    status = {
        line[3:]: line[:2]
        for line in _git("status", "--porcelain=v1", "--untracked-files=all").splitlines()
    }
    files = []
    for path in PROVENANCE_PATHS:
        full = REPO / path
        if not full.exists():
            files.append({"path": path, "sha256": "missing", "git_state": "missing"})
            continue
        code = status.get(path, "")
        state = "untracked" if code == "??" else ("modified" if code.strip() else "clean")
        if path.startswith("docs/") and not code:
            state = "ignored"
        files.append({"path": path, "sha256": _sha256(full.read_bytes()), "git_state": state})
    return files


def manifest(
    run_id: str, command: str, args: argparse.Namespace, settings: Any, started: dt.datetime,
    observer: Observer | None, events: Mapping[str, Any], target: Mapping[str, Any] | None,
) -> dict[str, Any]:  # fmt: skip
    versions = {}
    for package in ("fastapi", "uvicorn", "asyncpg", "websockets", "redis", "httpx"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    versions["python"] = sys.version.split()[0]
    return {
        "run_id": run_id,
        "command": command,
        "started_at_wall": started,
        "finished_at_wall": utcnow(),
        "git_sha": _git("rev-parse", "HEAD").strip(),
        "git_dirty_diff_sha256": _sha256(_git("diff", "HEAD").encode()),
        "git_untracked": [
            line
            for line in _git("status", "--porcelain=v1", "--untracked-files=all").splitlines()
            if line.startswith("??")
        ],
        "code_files": code_files(),
        "service_image_ids": {k: container_image_id(v) for k, v in SERVICE_CONTAINERS.items()},
        "fleet_image_id": fleet_image_id(),
        "topo_graph_sha256": _sha256((BACKEND / "data" / "topo_graph.json").read_bytes()),
        "versions": versions,
        "settings": redact(settings.model_dump()) if settings is not None else None,
        "argv": sys.argv,
        "units": UNITS,
        "target": target,
        "thresholds": {
            "min_travel_m": MIN_TRAVEL_M,
            "max_final_error_m": MAX_FINAL_ERROR_M,
            "deadline_s": args.deadline_s,
            "max_pair_sim_s": MAX_PAIR_SIM_S,
            "max_pair_wall_s": MAX_PAIR_WALL_S,
            "claim_tolerance_s": CLAIM_TOLERANCE_S,
            "success_after_complete_s": SUCCESS_AFTER_COMPLETE_S,
            "cancel_min_drive_m": CANCEL_MIN_DRIVE_M,
            "cancel_terminal_wall_s": CANCEL_TERMINAL_WALL_S,
            "cancel_stop_window_sim_s": CANCEL_STOP_WINDOW_SIM_S,
            "cancel_stop_start_sim_s": CANCEL_STOP_START_SIM_S,
            "cancel_stop_max_gap_sim_s": CANCEL_STOP_MAX_GAP_SIM_S,
            "cancel_stop_speed_mps": CANCEL_STOP_SPEED_MPS,
        },
        "events": {
            "submitted_at_wall": None,
            "submitted_sim": None,
            "cancel_sent_wall": None,
            "cancel_sent_sim": None,
            **events,
        },
        "real_time_factor": observer.real_time_factor() if observer else None,
    }


# ---------------------------------------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------------------------------------


@dataclass
class Outcome:
    verdict: Verdict
    target: dict[str, Any] | None = None
    summary: list[str] = field(default_factory=list)


def _target(node: str) -> dict[str, Any]:
    spec = topo_graph()["nodes"][node]
    return {"node": node, "x": float(spec["x"]), "y": float(spec["y"])}


async def clock_advances(
    observer: Any, first_wait_s: float = 10.0, gap_s: float = 3.0
) -> tuple[bool, dict[str, Any]]:
    """FR-001 (e): /clock advances. Waits for the first sample (the reader task needs the loop to run)."""
    got_first = await observer.wait_clock(float("-inf"), timeout=first_wait_s)
    first = observer.clock
    await asyncio.sleep(gap_s)
    later = observer.clock
    ok = got_first and first is not None and later is not None and later > first
    return ok, {"first": first, "later": later, "gap_wall_s": gap_s}


def _read_log(path: str | None) -> str:
    """A log the runner cannot read counts as missing lines (a failed check), never a crash."""
    try:
        return Path(path).read_text(errors="replace") if path else ""
    except OSError:
        return ""


async def command_run(
    args: argparse.Namespace, ctx: Context | None, observer: Observer | None, problems: Sequence[str],
    run_id: str, started: dt.datetime,
) -> Outcome:  # fmt: skip
    """``preflight`` and ``run``: gather evidence step by step; every step can end the run (BLOCKED/FAIL)."""
    target = _target(args.target_node)
    robots = tuple(r for r in args.robots.split(",") if r)
    base: dict[str, Any] = {
        "run_id": run_id, "command": args.command, "robots": robots, "target_node": target["node"],
        "target_xy": (target["x"], target["y"]), "settings_problems": tuple(problems), "started_at_wall": started,
    }  # fmt: skip
    if ctx is None or observer is None:
        return Outcome(evaluate(Evidence(**base)), target=target)
    checks = await preflight(ctx, observer, problems)
    base["preflight"] = checks
    if (
        args.command == "preflight"
        or not all(c.passed for c in checks)
        or len(checks) != len(PREFLIGHT_CHECKS)
    ):
        return Outcome(evaluate(Evidence(**base)), target=target)

    observer.record_motion = True
    nodes = {r: observer.heartbeats[r][-1][1] for r in robots}
    registrations = []
    for robot in robots:
        body = {"robot_id": robot, "current_node": nodes[robot]}
        registrations.append(await ctx.call("POST", "/robots", body=body))
    base["registrations"] = tuple(registrations)
    await ctx.snapshot("after_registration")
    # The same condition as V03 (T037): a failing V03 never submits a mission.
    if not registration_ok(registrations, robots):
        return Outcome(evaluate(Evidence(**base)), target=target)
    telemetry = await ctx.telemetry()
    base["telemetry"] = telemetry
    for t in telemetry:
        ctx.folder.append("robots.jsonl", {"label": "telemetry", **dataclasses.asdict(t)})
    if not all(t.ok for t in telemetry):
        return Outcome(evaluate(Evidence(**base)), target=target)
    await ctx.snapshot("before_submission")

    baseline = observer.freeze_baseline()
    ctx.folder.write_json("actions_baseline.json", baseline)
    events = ctx.folder.events
    events.update(submitted_at_wall=utcnow(), submitted_sim=observer.clock)
    key = {"Idempotency-Key": run_id}
    submit = await ctx.call("POST", "/missions", body={"text": args.text}, headers=key)
    replay = await ctx.call("POST", "/missions", body={"text": args.text}, headers=key)
    base.update(
        submit=submit,
        replay=replay,
        submitted_at_wall=events["submitted_at_wall"],
        baseline_goal_ids=baseline,
    )
    mission_id = _body(submit).get("id")
    summary = ["happy_path: not reached"]
    if submit.status == 201 and mission_id:
        deadline_at = events["submitted_at_wall"] + dt.timedelta(seconds=args.deadline_s)
        terminal, terminal_at, deadline_hit = await _poll_terminal(ctx, mission_id, deadline_at)
        base.update(
            terminal_status=terminal,
            terminal_at_wall=terminal_at,
            deadline_hit=deadline_hit,
            deadline_s=args.deadline_s,
        )
        await asyncio.sleep(
            3
        )  # settle: the robot's last ground-truth samples after the terminal state
        tasks = await ctx.tasks(mission_id)
        base["tasks_read_at"] = utcnow()
        rows_for_key = await ctx.db.fetchval(
            "SELECT count(*) FROM missions WHERE idempotency_key = $1", key["Idempotency-Key"]
        )
        history = await ctx.db.fetchval(
            "SELECT plan->'supervisory_history' FROM missions WHERE id = $1", mission_id
        )
        history = json.loads(history) if isinstance(history, str) else (history or [])
        ctx.folder.write_json("tasks.json", {
            "mission_id": mission_id, "read_at": base["tasks_read_at"], "tasks": tasks,
            "mission_rows_for_key": rows_for_key, "supervisory_history": history,
        })  # fmt: skip
        plan = initial_plan(tasks)
        happy = not history and len(tasks) == 2
        ctx.folder.write_json("recovery.json", {
            "happy_path": happy, "supervisory_history": history, "extra_tasks": [t for t in tasks if t not in plan],
            "retried_task_ids": [t.id for t in tasks if isinstance(t.params, Mapping) and int(t.params.get("attempts") or 0) > 0],
        })  # fmt: skip
        summary = [f"happy_path: {happy} (recovery events: {len(history)}, tasks: {len(tasks)})"]
        base.update(
            tasks=tasks,
            mission_rows_for_key=rows_for_key,
            supervisory_history=tuple(h for h in history if isinstance(h, Mapping)),
        )
        await ctx.snapshot("after_terminal")
    base.update(actions=tuple(observer.actions), motion=tuple(observer.motion))
    return Outcome(evaluate(Evidence(**base)), target, summary)


async def _poll_terminal(
    ctx: Context, mission_id: str, deadline_at: dt.datetime
) -> tuple[str | None, dt.datetime | None, bool]:
    """Poll GET /missions/{id} every 2 s until ``deadline_at`` (submission + deadline_s, wall clock).

    MissionStatus records on every change. Returns (status, at, deadline_hit).
    """
    last = None
    while True:
        reading = await ctx.call("GET", f"/missions/{mission_id}")
        status = _body(reading).get("status")
        if status != last:
            ctx.folder.append(
                "mission_status.jsonl", {"at_wall": reading.at_wall, "status": status}
            )
            last = status
        if status in TERMINAL_MISSION:
            return status, reading.at_wall, False
        if reading.at_wall > deadline_at:
            return None, None, True
        await asyncio.sleep(2)


async def command_cancel(
    args: argparse.Namespace, ctx: Context | None, observer: Observer | None, problems: Sequence[str],
    run_id: str, started: dt.datetime,
) -> Outcome:  # fmt: skip
    """``cancel-check`` (US3): cancel a fresh mission while its robot drives; confirm the stop."""
    del started  # the cancel verdict cites its own records
    target = _target(args.target_node)
    robots = tuple(r for r in args.robots.split(",") if r)
    base: dict[str, Any] = {
        "run_id": run_id,
        "robots": robots,
        "settings_problems": tuple(problems),
    }
    if ctx is None or observer is None:
        return Outcome(evaluate_cancel(CancelEvidence(**base)), target=target)
    try:
        await ctx.connect_db()
        await observer.connect()
    except Exception as exc:  # noqa: BLE001 - a missing prerequisite is C01 BLOCKED, not a crash
        ctx.folder.append(
            "robots.jsonl", {"at_wall": utcnow(), "label": "connect_failed", "error": repr(exc)}
        )
        return Outcome(evaluate_cancel(CancelEvidence(**base)), target=target)
    observer.record_motion = True
    authed = await ctx.call("GET", "/robots")
    anonymous = await ctx.call("GET", "/robots", auth=False)
    base["api_auth_ok"] = authed.status == 200 and anonymous.status == 401
    telemetry = await ctx.telemetry()
    base["telemetry"] = telemetry
    for t in telemetry:
        ctx.folder.append("robots.jsonl", {"label": "telemetry", **dataclasses.asdict(t)})
    if not base["api_auth_ok"] or not all(t.ok for t in telemetry):
        return Outcome(evaluate_cancel(CancelEvidence(**base)), target=target)
    await ctx.snapshot("before_submission")

    baseline = observer.freeze_baseline()
    ctx.folder.write_json("actions_baseline.json", baseline)
    start_poses = dict(observer.poses)
    events = ctx.folder.events
    events.update(submitted_at_wall=utcnow(), submitted_sim=observer.clock)
    submit = await ctx.call(
        "POST", "/missions", body={"text": args.text}, headers={"Idempotency-Key": run_id}
    )
    base.update(
        submit=submit, baseline_goal_ids=baseline, submitted_at_wall=events["submitted_at_wall"]
    )
    mission_id = _body(submit).get("id")
    if submit.status == 201 and mission_id:
        task = await _wait_claim(ctx, mission_id, timeout=180)
        if task is not None:
            base["pre_cancel_read_at"] = utcnow()
            ctx.folder.write_json(
                "tasks_pre_cancel.json",
                {"mission_id": mission_id, "read_at": base["pre_cancel_read_at"], "task": task},
            )
            base["pre_cancel_task"] = task
            await _wait_executing(observer, task, baseline, timeout=180)
            await _wait_driving(observer, task.assigned_robot_id, start_poses, timeout=180)
        events.update(cancel_sent_wall=utcnow(), cancel_sent_sim=observer.clock)
        response = await ctx.call("POST", f"/missions/{mission_id}/cancel")
        base.update(cancel_response=response, cancel_sent_wall=events["cancel_sent_wall"],
                    cancel_sent_sim=events["cancel_sent_sim"])  # fmt: skip
        status, canceled_at, _ = await _poll_terminal(
            ctx,
            mission_id,
            events["cancel_sent_wall"] + dt.timedelta(seconds=CANCEL_TERMINAL_WALL_S),
        )
        base["canceled_at_wall"] = canceled_at if status == "CANCELED" else None
        if events["cancel_sent_sim"] is not None:
            settle = events["cancel_sent_sim"] + CANCEL_STOP_START_SIM_S + CANCEL_STOP_WINDOW_SIM_S
            await observer.wait_clock(settle, timeout=180)
        ctx.folder.write_json("tasks.json", {"mission_id": mission_id, "read_at": utcnow(),
                                             "tasks": await ctx.tasks(mission_id)})  # fmt: skip
        after = await ctx.snapshot("after_cancel")
        robot = task.assigned_robot_id if task else None
        if robot:
            base["robot_status_after"] = (after.get(robot) or {}).get("status")
            base["robot_status_at"] = (after.get(robot) or {}).get("_at_wall")
    base.update(actions=tuple(observer.actions), motion=tuple(observer.motion))
    return Outcome(evaluate_cancel(CancelEvidence(**base)), target)


async def _wait_claim(ctx: Context, mission_id: str, timeout: float) -> TaskRow | None:
    """Poll the tasks query every 1 s until the NAVIGATE_TO task is CLAIMED (the cancel later nulls R)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for task in await ctx.tasks(mission_id):
            if (
                task.primitive_type == "NAVIGATE_TO"
                and task.status == "CLAIMED"
                and task.assigned_robot_id
            ):
                return task
        await asyncio.sleep(1)
    return None


async def _wait_executing(
    observer: Observer,
    task: TaskRow,
    baseline: Mapping[str, Mapping[str, tuple[str, ...]]],
    timeout: float,
) -> bool:
    """Wait until a new follow_path goal of the claimed robot is EXECUTING (status 2)."""
    robot = task.assigned_robot_id or ""
    old = set(baseline.get(robot, {}).get("follow_path", ()))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if any(
            status == GOAL_EXECUTING and r == robot and a == "follow_path" and g not in old
            for (r, a, g), status in observer.statuses.items()
        ):
            return True
        await asyncio.sleep(0.2)
    return False


async def _wait_driving(
    observer: Observer, robot: str | None, start: Mapping[str, MotionSample], timeout: float
) -> bool:
    """Wait until R is CANCEL_MIN_DRIVE_M from its pose at submission, so the cancel stops a moving robot."""
    origin = start.get(robot or "")
    deadline = time.monotonic() + timeout
    while origin is not None and time.monotonic() < deadline:
        now = observer.poses.get(robot or "")
        if now is not None and _dist((now.x, now.y), (origin.x, origin.y)) >= CANCEL_MIN_DRIVE_M:
            return True
        await asyncio.sleep(0.1)
    return False


# ---------------------------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------------------------


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="acceptance.live_mission", description=(__doc__ or "").split("\n\n")[0]
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("preflight", "run", "cancel-check"):
        p = sub.add_parser(name)
        p.add_argument("--api-url", default="http://127.0.0.1:8000")
        p.add_argument("--rosbridge-url", default=None, help="default: effective ROSBRIDGE_WS_URL")
        p.add_argument("--robots", default="husky1,husky2,jackal1")
        p.add_argument("--out-root", default=str(FEAT / "runs"))
        p.add_argument("--deadline-s", type=float, default=DEADLINE_S)
        if name in ("preflight", "run"):
            p.add_argument("--api-log", required=True)
            p.add_argument("--worker-log", required=True)
            p.add_argument("--smoke-script", default=str(REPO / PROVENANCE_PATHS[1]))
        if name == "run":
            p.add_argument("--text", default="Go to centre of zone B.")
            p.add_argument("--target-node", default="zone_b")
        if name == "cancel-check":
            p.add_argument("--text", default="Go to centre of zone A.")
            p.add_argument("--target-node", default="zone_a")
        if name == "preflight":
            p.set_defaults(target_node="zone_b", text=None)
    return parser.parse_args(argv)


def new_run_id() -> str:
    sha = _git("rev-parse", "--short=7", "HEAD").strip() or "nogit00"
    return f"c1b-{utcnow().strftime('%Y%m%dT%H%M%SZ')}-{sha}"


async def execute(
    args: argparse.Namespace, run_id: str, folder: RunFolder, started: dt.datetime
) -> Outcome:
    from helpers.config import get_settings

    settings = get_settings()
    args.rosbridge_url = args.rosbridge_url or settings.ROSBRIDGE_WS_URL
    problems = settings_guard(settings.model_dump())
    ctx = observer = None
    if not problems:
        ctx = Context(args, settings, folder)
        observer = Observer(args.rosbridge_url, ctx.robots, folder)
    else:  # V01 BLOCKED: no connection is opened, but the run folder still shows the failed first check
        folder.write_json(
            "preflight.json",
            [PreflightCheck("settings_isolation", False, list(problems), "", started)],
        )
    outcome: Outcome | None = None
    try:
        handler: Callable[..., Any] = (
            command_cancel if args.command == "cancel-check" else command_run
        )
        result: Outcome = await handler(args, ctx, observer, problems, run_id, started)
        outcome = result
        return result
    finally:
        if observer is not None:
            await observer.close()
        if ctx is not None:
            await ctx.close()
        folder.write_json(
            "manifest.json",
            manifest(run_id, args.command, args, settings, started, observer,
                     folder.events, outcome.target if outcome else None),
        )  # fmt: skip


def write_summary(folder: RunFolder, verdict: Verdict, outcome: Outcome) -> None:
    lines = [f"# {verdict.run_id} ({verdict.command})", "", f"**Verdict: {verdict.verdict}**"]
    if verdict.first_failure:
        lines.append(f"First failure: {verdict.first_failure}")
    lines += [
        f"Mission: {verdict.mission_id}  Robot: {verdict.assigned_robot}",
        *outcome.summary,
        "",
    ]
    lines += ["| Rule | FR | Passed | Observed |", "|---|---|---|---|"]
    for r in verdict.rules:
        observed = json.dumps(_jsonable(r.observed))
        lines.append(f"| {r.id} | {r.requirement} | {r.passed} | {observed[:160]} |")
    (folder.path / "summary.md").write_text("\n".join(lines) + "\n")


def error_manifest(
    run_id: str, args: argparse.Namespace, started: dt.datetime, events: Mapping[str, Any]
) -> dict[str, Any]:
    """The exit-3 manifest when the full one could not be written (T016, T038)."""
    return {
        "run_id": run_id, "command": args.command, "argv": sys.argv, "started_at_wall": started,
        "finished_at_wall": utcnow(),
        "events": {"submitted_at_wall": None, "submitted_sim": None, "cancel_sent_wall": None,
                   "cancel_sent_sim": None, **events},
    }  # fmt: skip


def _no_folder(reason: str) -> int:
    """Exit 3 before this run created a folder: RUN_DIR is empty, so no step script writes into another run."""
    print(reason, file=sys.stderr)
    print("RUN_DIR=\nVERDICT=ERROR")
    return ERROR


def main(argv: Sequence[str] | None = None) -> int:
    started = utcnow()  # before anything that can raise, so every exit 3 has Run.started_at_wall
    try:
        args = parse_args(argv)
    except SystemExit as exc:
        if exc.code in (0, None):  # --help
            raise
        return _no_folder(f"usage error (argparse exit {exc.code})")
    try:
        run_id = new_run_id()
        run_dir = (Path(args.out_root) / run_id).resolve()
        if run_dir.exists():
            return _no_folder(f"run folder {run_dir} already exists; it is left untouched")
        folder = RunFolder(run_dir)
    except Exception:  # noqa: BLE001 - no run folder yet: exit 3 with the traceback on stderr
        return _no_folder(traceback.format_exc())
    try:
        outcome = asyncio.run(execute(args, run_id, folder, started))
        verdict = outcome.verdict
        write_verdict(run_dir, verdict)
        write_summary(folder, verdict, outcome)
        code, label = EXIT_CODES[verdict.verdict], verdict.verdict
    except Exception:  # noqa: BLE001 - exit 3 with the traceback, never a verdict
        (run_dir / "error.txt").write_text(traceback.format_exc())
        for name in ("verdict.json", "summary.md"):  # exit 3 never leaves a verdict behind (T038)
            with contextlib.suppress(OSError):
                (run_dir / name).unlink(missing_ok=True)
        with contextlib.suppress(Exception):
            if not (run_dir / "manifest.json").exists():
                folder.write_json(
                    "manifest.json", error_manifest(run_id, args, started, folder.events)
                )
        code, label = ERROR, "ERROR"
    finally:
        folder.close()
    print(f"RUN_DIR={run_dir}")
    print(f"VERDICT={label}")
    return code


if __name__ == "__main__":
    sys.exit(main())
