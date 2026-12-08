"""Unit tests for the C1b acceptance verdicts (acceptance.live_mission): no ROS, Gazebo or database.

Each false-pass case changes one field of complete, valid evidence and asserts the exact verdict and first
failing rule (contracts/runner-cli.md, US2). The evidence mirrors a real run: husky1 drives from its spawn
point to zone_b; Nav2's goal acceptance stamp is the start time, the success is observed at arrival.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import datetime as dt
from pathlib import Path

import pytest

from acceptance.live_mission import (
    CANCEL_RULES,
    PREFLIGHT_CHECKS,
    RUN_RULES,
    ActionSample,
    CancelEvidence,
    Evidence,
    HttpExchange,
    MotionSample,
    PreflightCheck,
    RobotTelemetry,
    TaskRow,
    check_complete,
    clock_advances,
    evaluate,
    evaluate_cancel,
    goal_id_hex,
    redact,
    settings_guard,
    verdict_to_dict,
)
from acceptance.live_mission import Context as RealContext

T0 = dt.datetime(2026, 12, 8, 12, 0, 0, tzinfo=dt.timezone.utc)  # noqa: UP017 - Python 3.10 host
ROBOTS = ("husky1", "husky2", "jackal1")
TARGET = (20.06, -0.40)
OLD = "0" * 32
NEW = "a" * 32
OTHER = "b" * 32


def at(seconds: float) -> dt.datetime:
    return T0 + dt.timedelta(seconds=seconds)


def http(
    path: str, status: int, body: object, t: float = 0.0, method: str = "POST"
) -> HttpExchange:
    return HttpExchange(at(t), method, path, status, {"X-API-Key": "<redacted>"}, None, body, 5.0)


def act(
    t: float, goal: str, status: int, robot: str = "husky1", sim: float | None = None
) -> ActionSample:
    return ActionSample(
        at(t), 100.0 + t / 4 if sim is None else sim, robot, "follow_path", goal, status, 110.0
    )


def motion(robot: str, t0: float, t1: float, start: tuple[float, float], end: tuple[float, float]):
    """Samples every 2 s wall (0.5 s sim, RTF 0.25) moving linearly from start (at t0) to end (at t1)."""
    out = []
    t = 0.0
    while t <= 400.0:
        f = min(max((t - t0) / (t1 - t0), 0.0), 1.0)
        x, y = start[0] + f * (end[0] - start[0]), start[1] + f * (end[1] - start[1])
        out.append(MotionSample(at(t), 100.0 + t / 4, robot, 100.0 + t / 4, x, y, 0.0, "map"))
        t += 2.0
    return tuple(out)


def make_evidence(**overrides) -> Evidence:
    """A complete, valid run: claimed at 20 s, driving 30-300 s, Nav2 success at 302 s, completed at 304 s."""
    checks = tuple(PreflightCheck(name, True, "ok", "", at(0)) for name in PREFLIGHT_CHECKS)
    registrations = tuple(
        http("/robots", 201, {"id": r, "robot_type": "husky", "specs": {"arm": "ur10e"}})
        for r in ROBOTS
    )
    telemetry = tuple(RobotTelemetry(r, 50.0, 51.0, 2.5, at(9), 0.0, 0.0, "IDLE") for r in ROBOTS)
    tasks = (
        TaskRow("t1", 0, "NAVIGATE_TO", "zone_b", "COMPLETED", "husky1", at(20), at(304)),
        TaskRow("t2", 1, "REPORT_STATUS", None, "COMPLETED", "husky1", at(305), at(306)),
    )
    actions = (
        act(1, OLD, 4),  # an old success of husky1, seen before submission
        act(21, NEW, 1),
        act(22, NEW, 2),
        act(302, NEW, 4, sim=100.0 + 302 / 4),
    )
    samples = (
        motion("husky1", 30, 300, (-1.5, 2.0), (19.9, -0.3))
        + motion("husky2", 0, 1, (-1.5, 4.0), (-1.5, 4.0))
        + motion("jackal1", 0, 1, (-2.5, 3.0), (-2.5, 3.0))
    )
    values = {
        "run_id": "c1b-20261208T120000Z-7f4a4eb", "command": "run", "robots": ROBOTS, "target_node": "zone_b",
        "target_xy": TARGET, "settings_problems": (), "started_at_wall": at(0), "preflight": checks, "registrations": registrations,
        "telemetry": telemetry, "submit": http("/missions", 201, {"id": "m1", "status": "SUBMITTED"}, 10),
        "replay": http("/missions", 201, {"id": "m1", "status": "SUBMITTED"}, 10.5), "submitted_at_wall": at(10),
        "terminal_status": "COMPLETED", "terminal_at_wall": at(308), "deadline_hit": False, "mission_rows_for_key": 1,
        "tasks": tasks, "tasks_read_at": at(309), "baseline_goal_ids": {"husky1": {"follow_path": (OLD,)}}, "actions": actions, "motion": samples,
    }  # fmt: skip
    values.update(overrides)
    return Evidence(**values)


def _field(name: str) -> tuple:
    value = getattr(make_evidence(), name)
    assert value is not None
    return value


def base_tasks() -> tuple[TaskRow, ...]:
    return _field("tasks")


def base_preflight() -> tuple[PreflightCheck, ...]:
    return _field("preflight")


def base_telemetry() -> tuple[RobotTelemetry, ...]:
    return _field("telemetry")


def base_registrations() -> tuple[HttpExchange, ...]:
    return _field("registrations")


def verdict_of(evidence: Evidence) -> tuple[str, str | None]:
    v = evaluate(evidence)
    check_complete(verdict_to_dict(v))
    return v.verdict, v.first_failure


# ---------------------------------------------------------------------------------------------------------
# US1: complete evidence passes
# ---------------------------------------------------------------------------------------------------------


def test_complete_evidence_passes():
    v = evaluate(make_evidence())
    assert v.verdict == "PASS", [(r.id, r.observed) for r in v.rules if not r.passed]
    assert v.first_failure is None
    assert [r.id for r in v.rules] == list(RUN_RULES)
    assert all(r.passed and r.observed is not None for r in v.rules)
    assert v.assigned_robot == "husky1"
    assert v.mission_id == "m1"
    data = verdict_to_dict(v)
    assert set(data) == {
        "run_id",
        "command",
        "verdict",
        "first_failure",
        "rules",
        "mission_id",
        "assigned_robot",
    }
    check_complete(data)
    v10 = next(r for r in v.rules if r.id == "V10")
    assert v10.observed["goal_id"] == NEW and v10.observed["task_id"] == "t1"


# ---------------------------------------------------------------------------------------------------------
# US2: every false-pass case is not PASS, with the exact first failing rule
# ---------------------------------------------------------------------------------------------------------


def _without_status4_for(robot: str):
    return tuple(
        a
        for a in make_evidence().actions
        if not (a.robot == robot and a.goal_id == NEW and a.status == 4)
    )


FALSE_PASS_CASES = {
    "only_http_201_no_terminal": ({"terminal_status": None, "terminal_at_wall": None, "deadline_hit": True}, "FAIL", "V11"),
    "mission_rejected": ({"terminal_status": "REJECTED"}, "FAIL", "V11"),
    "completed_after_deadline_from_submission": ({"deadline_s": 200.0}, "FAIL", "V11"),
    "displacement_0_30_m": (
        {"motion": motion("husky1", 30, 300, (19.6, -0.4), (19.9, -0.4))}, "FAIL", "V12"),
    "final_error_0_80_m": ({"motion": motion("husky1", 30, 300, (-1.5, 2.0), (19.26, -0.4))}, "FAIL", "V10"),
    "status4_only_for_other_robot": (
        {"actions": _without_status4_for("husky1") + (act(302, NEW, 4, robot="husky2"),)}, "FAIL", "V10"),
    "status4_for_r_before_submission": (
        {"actions": (act(5, NEW, 4),), "baseline_goal_ids": {"husky1": {"follow_path": (NEW,)}}}, "FAIL", "V10"),
    "old_success_republished_after_submission": (
        {"actions": (act(1, OLD, 4), act(302, OLD, 4))}, "FAIL", "V10"),
    "new_uuid_first_seen_before_claim": (
        {"actions": (act(1, OLD, 4), act(12, NEW, 1), act(302, NEW, 4))}, "FAIL", "V10"),
    "new_uuid_succeeds_long_after_completion": (
        {"actions": (act(21, NEW, 2), act(310, NEW, 4))}, "FAIL", "V10"),
    "replay_other_id": ({"replay": http("/missions", 201, {"id": "m2"}, 10.5)}, "FAIL", "V06"),
    "two_rows_for_key": ({"mission_rows_for_key": 2}, "FAIL", "V07"),
    "navigate_to_zone_a": (
        {"tasks": (dataclasses.replace(base_tasks()[0], target_node="zone_a"),) + base_tasks()[1:]},
        "FAIL", "V08"),
    "assigned_robot_not_registered": (
        {"tasks": (dataclasses.replace(base_tasks()[0], assigned_robot_id="ghost"),)
             + base_tasks()[1:]}, "FAIL", "V09"),
    "failed_preflight_check": (
        {"preflight": base_preflight()[:4] + (PreflightCheck("rosbridge", False, "refused", "", at(0)),)},
        "BLOCKED", "V02"),
    "telemetry_not_advancing": (
        {"telemetry": (RobotTelemetry("husky1", 50.0, 50.0, 2.5, at(9), 0.0, 0.0, "IDLE"),)
             + base_telemetry()[1:]}, "BLOCKED", "V04"),
    "robot_registration_422": (
        {"registrations": base_registrations()[:2] + (http("/robots", 422, {"detail": "x"}),)},
        "BLOCKED", "V03"),
    "first_submission_500": ({"submit": http("/missions", 500, {"detail": "boom"}, 10)}, "FAIL", "V05"),
    "settings_point_at_operational_db": ({"settings_problems": ("DATABASE_URL port 5432",)}, "BLOCKED", "V01"),
}  # fmt: skip


@pytest.mark.parametrize("name", sorted(FALSE_PASS_CASES))
def test_false_pass_case_is_not_pass(name):
    overrides, verdict, first = FALSE_PASS_CASES[name]
    assert verdict_of(make_evidence(**overrides)) == (verdict, first)


def test_final_error_measured_at_the_end_fails_v13():
    # V10 still passes (success observed at the target), but the robot drifted away afterwards.
    samples = motion("husky1", 30, 300, (-1.5, 2.0), (19.9, -0.3))
    drift = tuple(dataclasses.replace(m, x=19.26) if m.at_wall > at(320) else m for m in samples)
    assert verdict_of(make_evidence(motion=drift)) == ("FAIL", "V13")


def test_success_two_metres_from_target_fails_v10():
    early = (act(1, OLD, 4), act(21, NEW, 2), act(275, NEW, 4))  # husky1 is 2.1 m short then
    v = evaluate(make_evidence(actions=early))
    assert (v.verdict, v.first_failure) == ("FAIL", "V10")
    assert "m from the target" in " ".join(v.rules[9].observed["rejected"])


def test_stale_position_fails_v10():
    # Correct new UUID and a real success, but husky1's telemetry stopped 30 s sim before it: the nearest sample
    # sits at the target yet lies outside the 1.0 s sim / 2.0 s wall pairing bounds.
    samples = tuple(
        m for m in make_evidence().motion if m.robot != "husky1" or m.at_wall <= at(182)
    )
    arrived = tuple(
        dataclasses.replace(m, x=TARGET[0], y=TARGET[1])
        if m.robot == "husky1" and m.at_wall > at(160)
        else m
        for m in samples
    )
    v = evaluate(make_evidence(motion=arrived))
    assert (v.verdict, v.first_failure) == ("FAIL", "V10")
    assert "stale pair" in " ".join(v.rules[9].observed["rejected"])


def test_goal_acceptance_stamp_is_never_used_for_matching():
    # goal_accepted_sim points at the spawn time (110.0, robot at the start); V10 still passes on arrival.
    v = evaluate(make_evidence())
    assert v.rules[9].passed and all(a.goal_accepted_sim == 110.0 for a in make_evidence().actions)


def test_replanned_goal_before_success_still_passes():
    actions = (
        act(1, OLD, 4),
        act(21, OTHER, 2),
        act(60, OTHER, 5),
        act(61, NEW, 2),
        act(302, NEW, 4),
    )
    v = evaluate(make_evidence(actions=actions))
    assert v.verdict == "PASS" and v.rules[9].observed["goal_id"] == NEW


def test_new_uuid_first_seen_half_a_second_before_claim_still_passes():
    # Clock tolerance boundary (CLAIM_TOLERANCE_S = 1.0): claimed at 20 s, first seen at 19.5 s.
    actions = (act(1, OLD, 4), act(19.5, NEW, 1), act(22, NEW, 2), act(302, NEW, 4))
    assert verdict_of(make_evidence(actions=actions)) == ("PASS", None)


def test_duplicated_sequence_fails_v07():
    tasks = base_tasks()
    dup = (tasks[0], dataclasses.replace(tasks[0], id="t9"), tasks[1])
    assert verdict_of(make_evidence(tasks=dup))[1] == "V07"


def test_recovery_task_after_initial_plan_still_passes():
    # A task outside the initial plan is fine when a recorded recovery (PATCH_DAG) added its step key.
    extra = TaskRow(
        "t3", 2, "NAVIGATE_TO", "zone_b", "COMPLETED", "husky1", at(30), at(304), None, "detour_1"
    )
    history = ({"decision": "PATCH_DAG", "add_step_keys": ["detour_1"]},)
    evidence = make_evidence(tasks=base_tasks() + (extra,), supervisory_history=history)
    assert verdict_of(evidence) == ("PASS", None)


def test_duplicated_plan_with_new_sequence_numbers_fails_v07():
    # The plan inserted a second time (for example by a replayed request), with fresh sequence numbers and
    # no recovery record: every id differs and no sequence_order repeats, yet it must not pass.
    copies = tuple(
        dataclasses.replace(t, id=f"{t.id}-copy", sequence_order=t.sequence_order + 10)
        for t in base_tasks()
    )
    v = evaluate(make_evidence(tasks=base_tasks() + copies))
    assert (v.verdict, v.first_failure) == ("FAIL", "V07")
    v07 = next(r for r in v.rules if r.id == "V07")
    assert v07.observed["extra_tasks_repeat_initial_plan"] is True
    assert sorted(v07.observed["unexplained_task_ids"]) == ["t1-copy", "t2-copy"]


def test_extra_task_not_added_by_a_recorded_recovery_fails_v07():
    extra = TaskRow(
        "t3", 2, "NAVIGATE_TO", "zone_a", "COMPLETED", "husky1", at(30), at(304), None, "detour_1"
    )
    history = ({"decision": "PATCH_DAG", "add_step_keys": ["something_else"]},)
    evidence = make_evidence(tasks=base_tasks() + (extra,), supervisory_history=history)
    assert verdict_of(evidence) == ("FAIL", "V07")


def test_duplicated_step_key_fails_v07():
    tasks = tuple(dataclasses.replace(t, step_key="same") for t in base_tasks())
    assert verdict_of(make_evidence(tasks=tasks))[1] == "V07"


# ---------------------------------------------------------------------------------------------------------
# Completeness: every rule of the command, exactly once, consistent first failure and class
# ---------------------------------------------------------------------------------------------------------


def test_preflight_emits_exactly_v01_v02():
    v = evaluate(make_evidence(command="preflight"))
    assert [r.id for r in v.rules] == ["V01", "V02"] and v.verdict == "PASS"


def test_blocked_preflight_run_emits_every_rule_with_unreached_marked():
    blocked = make_evidence(
        preflight=(
            PreflightCheck("settings_isolation", True, "ok", "", at(0)),
            PreflightCheck("postgres", False, "x", "", at(0)),
        ),
        registrations=None,
        telemetry=None,
        submit=None,
        replay=None,
    )
    v = evaluate(blocked)
    assert [r.id for r in v.rules] == list(RUN_RULES)
    assert (v.verdict, v.first_failure) == ("BLOCKED", "V02")
    unreached = [r for r in v.rules if r.evidence == "not reached"]
    assert {r.id for r in unreached} == set(RUN_RULES) - {"V01", "V02"}
    assert all(not r.passed and r.observed is None for r in unreached)
    check_complete(verdict_to_dict(v))


def _valid_dict() -> dict:
    return verdict_to_dict(evaluate(make_evidence()))


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda d: d.update(rules=d["rules"][:1]), id="pass_with_only_v01"),
        pytest.param(lambda d: d["rules"].append(dict(d["rules"][-1])), id="duplicated_rule"),
        pytest.param(lambda d: d["rules"].append({**d["rules"][0], "id": "V15"}), id="extra_rule"),
        pytest.param(
            lambda d: d.update(verdict="BLOCKED", first_failure="V02"), id="blocked_with_all_passed"
        ),
        pytest.param(lambda d: d.update(verdict="BLOCKED", first_failure="C99"), id="blocked_c99"),
        pytest.param(
            lambda d: (
                d["rules"][4].update(passed=False),
                d["rules"][9].update(passed=False),
                d.update(verdict="FAIL", first_failure="V10"),
            ),
            id="first_failure_not_lowest",
        ),
        pytest.param(
            lambda d: [r.update(observed=None, evidence="not reached") for r in d["rules"]],
            id="pass_with_unreached_rules",
        ),
    ],
)
def test_check_complete_rejects(mutate):
    data = _valid_dict()
    mutate(data)
    with pytest.raises(ValueError):
        check_complete(data)


# ---------------------------------------------------------------------------------------------------------
# Guards and decoding
# ---------------------------------------------------------------------------------------------------------

CLEAN = {
    "DATABASE_URL": "postgresql://c1b:c1b@127.0.0.1:55433/c1b",
    "REDIS_URL": "redis://127.0.0.1:56380/0",
    "OPENAI_API_KEY": "",
}


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"DATABASE_URL": "postgresql://c:c@localhost:5432/c"}, "DATABASE_URL port"),
        ({"REDIS_URL": "redis://127.0.0.1:6379/0"}, "REDIS_URL port"),
        ({"DATABASE_URL": "postgresql://c:c@10.0.0.5:55433/c"}, "not loopback"),
        ({"OPENAI_API_KEY": "sk-test"}, "OPENAI_API_KEY"),
        ({"DATABASE_URL": "postgresql://c:c@127.0.0.1/c"}, "DATABASE_URL port None is missing"),
        ({"REDIS_URL": "redis://localhost/0"}, "REDIS_URL port None is missing"),
    ],
)
def test_settings_guard_rejects(change, problem):
    assert any(problem in p for p in settings_guard({**CLEAN, **change}))


def test_settings_guard_accepts_clean_settings():
    assert settings_guard(CLEAN) == []


def test_redact():
    data = {
        "X-API-Key": "secret",
        "AUTH_API_KEY": "c1b",
        "OPENAI_API_KEY": "",
        "nested": {"TOKEN": "t"},
        "n": 1,
    }
    assert redact(data) == {
        "X-API-Key": "<redacted>", "AUTH_API_KEY": "<redacted>", "OPENAI_API_KEY": "", "nested": {"TOKEN": "<redacted>"},
        "n": 1,
    }  # fmt: skip


def test_goal_id_hex_decodes_both_wire_forms():
    raw = bytes(range(16))
    assert goal_id_hex(base64.b64encode(raw).decode()) == raw.hex()
    assert goal_id_hex(list(raw)) == raw.hex()


@pytest.mark.parametrize(
    "bad", [base64.b64encode(bytes(15)).decode(), list(range(17)), 7, "not base64!"]
)
def test_goal_id_hex_rejects_wrong_sizes_and_types(bad):
    with pytest.raises((ValueError, TypeError)):
        goal_id_hex(bad)


# ---------------------------------------------------------------------------------------------------------
# US3: cancel-check
# ---------------------------------------------------------------------------------------------------------


def make_cancel_evidence(**overrides) -> CancelEvidence:
    """Claimed at 20 s, executing from 22 s, cancel at 40 s (sim 110), CANCELED at 50 s, stopped from sim 111."""
    driving = motion("husky1", 22, 40, (19.9, -0.3), (15.0, 1.0))
    stopped = tuple(
        dataclasses.replace(m, x=15.0, y=1.0) if m.at_wall >= at(40) else m
        for m in driving
        if m.at_wall <= at(200)
    )
    values = {
        "run_id": "c1b-20261208T130000Z-7f4a4eb", "robots": ROBOTS, "settings_problems": (), "api_auth_ok": True,
        "telemetry": tuple(RobotTelemetry(r, 50.0, 51.0, 2.5, at(9), 0.0, 0.0, "IDLE") for r in ROBOTS),
        "submit": http("/missions", 201, {"id": "m9"}, 10), "submitted_at_wall": at(10),
        "pre_cancel_task": TaskRow("t1", 0, "NAVIGATE_TO", "zone_a", "CLAIMED", "husky1", at(20), None),
        "baseline_goal_ids": {"husky1": {"follow_path": (OLD,)}},
        "actions": (act(1, OLD, 4), act(21, NEW, 1), act(22, NEW, 2), act(42, NEW, 5)),
        "motion": stopped, "cancel_response": http("/missions/m9/cancel", 202, {"id": "m9", "status": "CANCELING"}, 40),
        "cancel_sent_wall": at(40), "cancel_sent_sim": 110.0, "canceled_at_wall": at(50), "robot_status_after": "IDLE",
        "robot_status_at": at(80),
    }  # fmt: skip
    values.update(overrides)
    return CancelEvidence(**values)


def cancel_verdict(evidence: CancelEvidence) -> tuple[str, str | None]:
    v = evaluate_cancel(evidence)
    check_complete(verdict_to_dict(v))
    return v.verdict, v.first_failure


def test_cancel_valid_evidence_passes():
    v = evaluate_cancel(make_cancel_evidence())
    assert v.verdict == "PASS", [(r.id, r.observed) for r in v.rules if not r.passed]
    assert [r.id for r in v.rules] == list(CANCEL_RULES)


def test_cancel_blocked_emits_every_rule():
    v = evaluate_cancel(make_cancel_evidence(api_auth_ok=False))
    assert (v.verdict, v.first_failure) == ("BLOCKED", "C01")
    assert [r.id for r in v.rules] == list(CANCEL_RULES)
    check_complete(verdict_to_dict(v))


CANCEL_CASES = {
    "submission_not_201": ({"submit": http("/missions", 500, {"detail": "x"}, 10)}, "C02"),
    "never_executing": ({"actions": (act(1, OLD, 4), act(21, NEW, 1), act(42, NEW, 5))}, "C03"),
    "only_baseline_goal_executing": ({"actions": (act(1, OLD, 2), act(42, OLD, 5))}, "C03"),
    "cancel_409": ({"cancel_response": http("/missions/m9/cancel", 409, {"detail": "terminal"}, 40)}, "C04"),
    "never_canceled": ({"canceled_at_wall": None}, "C05"),
    "canceled_too_late": ({"canceled_at_wall": at(101)}, "C05"),
    "goal_never_canceled": ({"actions": (act(1, OLD, 4), act(21, NEW, 1), act(22, NEW, 2))}, "C06"),
    "other_goal_canceled": ({"actions": (act(22, NEW, 2), act(42, OTHER, 5))}, "C06"),
    "canceled_only_before_cancel": ({"actions": (act(22, NEW, 2), act(39, NEW, 5))}, "C03"),
    "robot_kept_moving": ({"motion": motion("husky1", 22, 200, (19.9, -0.3), (5.0, 1.0))}, "C07"),
    "robot_not_idle": ({"robot_status_after": "BUSY"}, "C08"),
}  # fmt: skip


@pytest.mark.parametrize("name", sorted(CANCEL_CASES))
def test_cancel_case_fails(name):
    overrides, first = CANCEL_CASES[name]
    assert cancel_verdict(make_cancel_evidence(**overrides)) == ("FAIL", first)


def test_cancel_uses_pre_cancel_snapshot_not_nulled_post_cancel_row():
    # Cancellation nulls assigned_robot_id/claimed_at in the DB; C03 reads the pre-cancel snapshot.
    assert cancel_verdict(make_cancel_evidence()) == ("PASS", None)


def _stopped_with(robot_motion) -> CancelEvidence:
    """The valid cancel evidence with R's samples after the cancel (sim >= 110) replaced."""
    kept = tuple(m for m in make_cancel_evidence().motion if m.sim_time < 110.0)
    return make_cancel_evidence(motion=kept + tuple(robot_motion))


def _samples(sim0: float, sim1: float, step: float, xy):
    out, sim = [], sim0
    while sim <= sim1 + 1e-9:
        x, y = xy(sim)
        wall = (sim - 100.0) * 4
        out.append(MotionSample(at(wall), sim, "husky1", sim, x, y, 0.0, "map"))
        sim = round(sim + step, 6)
    return out


def test_robot_oscillating_inside_10_cm_fails_c07():
    # 1 m/s back and forth inside 10 cm: the largest displacement stays <= 0.1 m, the path does not.
    def xy(sim):
        phase = ((sim - 110.0) * 10) % 2  # one 0.1 m leg every 0.1 s sim
        return 15.0 + (0.1 * phase if phase <= 1 else 0.1 * (2 - phase)), 1.0

    assert cancel_verdict(_stopped_with(_samples(110.0, 130.0, 0.05, xy))) == ("FAIL", "C07")


def test_window_shorter_than_three_seconds_fails_c07():
    # Stationary, but the samples after the cancel cover only 2.75 s of sim time.
    samples = _samples(110.0, 112.75, 0.25, lambda _sim: (15.0, 1.0))
    assert cancel_verdict(_stopped_with(samples)) == ("FAIL", "C07")


def test_sample_gap_inside_the_window_fails_c07():
    # Stationary samples, but with a 2 s sim hole every 3 s: no 3 s window is free of gaps above 0.5 s.
    samples = [
        m
        for m in _samples(110.0, 130.0, 0.25, lambda _sim: (15.0, 1.0))
        if (m.sim_time - 110.0) % 3 < 1
    ]
    assert cancel_verdict(_stopped_with(samples)) == ("FAIL", "C07")


def test_slow_creep_after_the_cancel_still_passes_c07():
    # The live trial showed a ~0.004 m/s creep after the stop: well under 0.05 m/s mean path speed.
    samples = _samples(110.0, 130.0, 0.1, lambda sim: (15.0 - 0.004 * (sim - 110.0), 1.0))
    assert cancel_verdict(_stopped_with(samples)) == ("PASS", None)


def test_cancel_before_the_robot_drives_fails_c03():
    # Trial 1's situation: the cancel went out the moment the goal was accepted, before R had moved.
    still = tuple(dataclasses.replace(m, x=19.9, y=-0.3) for m in make_cancel_evidence().motion)
    v = evaluate_cancel(make_cancel_evidence(motion=still))
    assert (v.verdict, v.first_failure) == ("FAIL", "C03")
    assert v.rules[2].observed["drive"]["driven_m"] == 0.0


def test_cancel_uses_newest_executing_goal_after_a_replan():
    actions = (act(21, OTHER, 2), act(30, OTHER, 5), act(31, NEW, 2), act(42, NEW, 5))
    v = evaluate_cancel(make_cancel_evidence(actions=actions))
    assert v.verdict == "PASS" and v.rules[2].observed["goal_id"] == NEW


def test_failing_guard_blocks_run_before_any_connection(tmp_path, monkeypatch):
    import json

    import acceptance.live_mission as lm
    import helpers.config

    class OperationalSettings:
        DATABASE_URL = "postgresql://c:c@localhost/c"  # no port: the default 5432
        REDIS_URL = "redis://127.0.0.1:56380/0"
        ROSBRIDGE_WS_URL = "ws://127.0.0.1:9090"
        OPENAI_API_KEY = ""
        AUTH_API_KEY = "k"

        def model_dump(self):
            return {
                k: getattr(self, k)
                for k in ("DATABASE_URL", "REDIS_URL", "OPENAI_API_KEY", "AUTH_API_KEY")
            }

    def refuse(*_args, **_kwargs):
        raise AssertionError("a connection was attempted after the guard failed")

    monkeypatch.setattr(helpers.config, "get_settings", OperationalSettings)
    monkeypatch.setattr(lm.Context, "connect_db", refuse)
    monkeypatch.setattr(lm.Observer, "connect", refuse)
    monkeypatch.setattr(lm, "container_image_id", lambda _name: None)
    code = lm.main(
        ["run", "--api-log", "a.log", "--worker-log", "w.log", "--out-root", str(tmp_path)]
    )
    run = next(tmp_path.iterdir())
    verdict = json.loads((run / "verdict.json").read_text())
    assert code == lm.BLOCKED
    assert (verdict["verdict"], verdict["first_failure"]) == ("BLOCKED", "V01")
    assert not (run / "http.jsonl").exists()
    checks = json.loads((run / "preflight.json").read_text())
    assert [(c["name"], c["passed"]) for c in checks] == [("settings_isolation", False)]
    assert {"manifest.json", "preflight.json", "verdict.json"} <= {f.name for f in run.iterdir()}
    check_complete(verdict)


class _FakeClockObserver:
    """Stands in for Observer: /clock arrives only after the loop runs, like the real reader task."""

    def __init__(self, advancing: bool = True) -> None:
        self.clock: float | None = None
        self._advancing = advancing
        self._task = asyncio.get_running_loop().create_task(self._feed())

    async def _feed(self) -> None:
        sim = 100.0
        while True:
            await asyncio.sleep(0.05)
            self.clock = sim
            sim += 0.05 if self._advancing else 0.0

    async def wait_clock(self, after: float, timeout: float) -> bool:
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            if self.clock is not None and self.clock >= after:
                return True
            await asyncio.sleep(0.01)
        return False


def test_sim_clock_check_waits_for_the_first_sample():
    async def scenario() -> tuple[bool, dict]:
        observer = _FakeClockObserver()
        try:
            return await clock_advances(observer, first_wait_s=2.0, gap_s=0.3)
        finally:
            observer._task.cancel()

    ok, observed = asyncio.run(scenario())
    assert ok, observed
    assert observed["first"] is not None and observed["later"] > observed["first"]


def test_sim_clock_check_fails_when_clock_is_frozen():
    async def scenario() -> tuple[bool, dict]:
        observer = _FakeClockObserver(advancing=False)
        try:
            return await clock_advances(observer, first_wait_s=2.0, gap_s=0.3)
        finally:
            observer._task.cancel()

    assert asyncio.run(scenario())[0] is False


def test_idempotency_key_stays_visible_in_evidence():
    headers = {"X-API-Key": "c1b-local-key", "Idempotency-Key": "c1b-20261208T120000Z-7f4a4eb"}
    assert redact(headers) == {
        "X-API-Key": "<redacted>",
        "Idempotency-Key": "c1b-20261208T120000Z-7f4a4eb",
    }


# ---------------------------------------------------------------------------------------------------------
# Flow tests through main() with a scripted fleet (T037-T039): files on disk, not only the verdict
# ---------------------------------------------------------------------------------------------------------


class _CleanSettings:
    DATABASE_URL = "postgresql://c:c@127.0.0.1:55432/c"
    REDIS_URL = "redis://127.0.0.1:56380/0"
    ROSBRIDGE_WS_URL = "ws://127.0.0.1:9090"
    OPENAI_API_KEY = ""
    AUTH_API_KEY = "k"

    def model_dump(self):
        keys = ("DATABASE_URL", "REDIS_URL", "ROSBRIDGE_WS_URL", "OPENAI_API_KEY", "AUTH_API_KEY")
        return {k: getattr(self, k) for k in keys}


GOOD_REGISTRATION = {"robot_type": "husky", "specs": {"arm": "ur10e"}}


class _World:
    """One scripted fleet: husky1 claims the mission, drives 1 m, stops at once when canceled."""

    def __init__(self, registration=None, fail_tasks: str | None = None) -> None:
        self.registration = registration or {}
        self.fail_tasks = fail_tasks  # "always" or "after_cancel": the DB read that raises
        self.calls: list[tuple[str, str]] = []
        self.telemetry_reads = 0
        self.claimed_at: dt.datetime | None = None
        self.canceled = False
        self.observer: _FakeObserver | None = None


class _FakeObserver:
    def __init__(self, world: _World, robots, folder) -> None:
        world.observer = self
        self.folder = folder
        self.robots = tuple(robots)
        self.clock: float = 100.0
        self.record_motion = False
        self.heartbeats = {r: [(100.0, f"dock_{r}")] for r in self.robots}
        self.statuses: dict = {}
        self.actions: list = []
        self.motion: list = []
        self.poses: dict = {}
        for r in self.robots:
            self.pose(r, 0.0, 0.0)

    def pose(self, robot: str, x: float, y: float) -> None:
        from acceptance.live_mission import utcnow

        sample = MotionSample(utcnow(), self.clock, robot, self.clock, x, y, 0.0, "map")
        self.poses[robot] = sample
        if self.record_motion:
            self.motion.append(sample)
            self.folder.append("motion.jsonl", sample)

    def goal(self, status: int) -> None:
        from acceptance.live_mission import utcnow

        self.statuses[("husky1", "follow_path", NEW)] = status
        sample = ActionSample(utcnow(), self.clock, "husky1", "follow_path", NEW, status, 100.0)
        self.actions.append(sample)
        self.folder.append("actions.jsonl", sample)

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    def freeze_baseline(self):
        return {r: {"follow_path": (), "compute_path_to_pose": ()} for r in self.robots}

    def real_time_factor(self):
        return None

    async def wait_clock(self, after: float, timeout: float) -> bool:
        while self.clock < after:  # stationary ground truth every 0.25 s sim
            self.clock = round(self.clock + 0.25, 6)
            self.pose("husky1", 1.0, 0.0)
        return True


class _FakeContext:
    def __init__(self, world: _World, args, settings, folder) -> None:
        self.world = world
        self.folder = folder
        self.settings = settings
        self.robots = tuple(r for r in args.robots.split(",") if r)
        self.db = None

    async def close(self) -> None:
        return None

    async def connect_db(self) -> None:
        return None

    async def call(self, method, path, *, body=None, headers=None, auth=True):
        from acceptance.live_mission import utcnow

        w, obs = self.world, self.world.observer
        assert obs is not None
        w.calls.append((method, path))
        if (method, path) == ("POST", "/robots"):
            assert body is not None
            robot = body["robot_id"]
            status, answer = 201, {"id": robot, **w.registration.get(robot, GOOD_REGISTRATION)}
        elif (method, path) == ("GET", "/robots"):
            listing = [
                {"id": r, "status": "IDLE", "current_node": f"dock_{r}"} for r in self.robots
            ]
            status, answer = (200, listing) if auth else (401, {"detail": "no key"})
        elif (method, path) == ("POST", "/missions"):
            status, answer = 201, {"id": "m1", "status": "SUBMITTED"}
            w.claimed_at = utcnow()
            obs.clock += 1.0
            obs.goal(1)
            obs.goal(2)
            obs.pose("husky1", 1.0, 0.0)  # drove 1 m (C03 needs 0.5 m)
        elif (method, path) == ("POST", "/missions/m1/cancel"):
            status, answer = 202, {"id": "m1", "status": "CANCELING"}
            w.canceled = True
            obs.clock += 0.25
            obs.goal(5)
            obs.pose("husky1", 1.0, 0.0)
        elif (method, path) == ("GET", "/missions/m1"):
            status, answer = 200, {"id": "m1", "status": "CANCELED" if w.canceled else "COMPLETED"}
        else:
            raise AssertionError(f"unexpected call {method} {path}")
        exchange = HttpExchange(utcnow(), method, path, status, {}, body, answer, 1.0)
        self.folder.append("http.jsonl", exchange)
        return exchange

    async def telemetry(self, timeout: float = 60.0):
        from acceptance.live_mission import utcnow

        self.world.telemetry_reads += 1
        assert self.world.observer is not None
        self.world.observer.pose("husky1", 0.0, 0.0)  # R's last sample before submission
        return tuple(
            RobotTelemetry(r, 50.0, 51.0, 2.5, utcnow(), 0.0, 0.0, "IDLE") for r in self.robots
        )

    async def robot_rows(self):
        return {r: {"id": r, "status": "IDLE", "x": 1.0, "y": 0.0} for r in self.robots}

    async def snapshot(self, label: str):
        return await RealContext.snapshot(self, label)  # type: ignore[arg-type]  # the real records on disk

    async def tasks(self, mission_id: str):
        w = self.world
        if w.fail_tasks == "always" or (w.fail_tasks == "after_cancel" and w.canceled):
            raise RuntimeError("database connection lost")
        return (TaskRow("t1", 0, "NAVIGATE_TO", "zone_a", "CLAIMED", "husky1", w.claimed_at, None),)


def _install(monkeypatch, world: _World) -> None:
    import acceptance.live_mission as lm
    import helpers.config

    async def all_pass(_ctx, _observer, _problems):
        return tuple(PreflightCheck(n, True, "ok", "", lm.utcnow()) for n in PREFLIGHT_CHECKS)

    monkeypatch.setattr(helpers.config, "get_settings", _CleanSettings)
    monkeypatch.setattr(
        lm, "Context", lambda args, settings, folder: _FakeContext(world, args, settings, folder)
    )
    monkeypatch.setattr(
        lm, "Observer", lambda _url, robots, folder: _FakeObserver(world, robots, folder)
    )
    monkeypatch.setattr(lm, "preflight", all_pass)
    monkeypatch.setattr(lm, "container_image_id", lambda _name: None)


RUN_ARGV = ["run", "--api-log", "a.log", "--worker-log", "w.log"]


def _main(tmp_path, argv) -> tuple[int, Path, dict]:
    import json

    import acceptance.live_mission as lm

    code = lm.main([*argv, "--out-root", str(tmp_path)])
    run = next(tmp_path.iterdir())
    files = {f.name for f in run.iterdir()}
    return code, run, {"files": files, "manifest": json.loads((run / "manifest.json").read_text())}


def _http_lines(run) -> list[dict]:
    import json

    path = run / "http.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@pytest.mark.parametrize(
    "body",
    [
        {"robot_type": "husky", "specs": {}},  # 201, empty specs: the catalog profile did not apply
        {"specs": {"arm": "ur10e"}},  # 201, robot_type missing
    ],
    ids=["empty_specs", "missing_robot_type"],
)
def test_registration_without_profile_blocks_before_any_mission(tmp_path, monkeypatch, body):
    import json

    import acceptance.live_mission as lm

    world = _World(registration={"husky2": body})
    _install(monkeypatch, world)
    code, run, out = _main(tmp_path, RUN_ARGV)
    verdict = json.loads((run / "verdict.json").read_text())
    assert code == lm.BLOCKED
    assert (verdict["verdict"], verdict["first_failure"]) == ("BLOCKED", "V03")
    # The defect: a 201 alone let the mission through.
    assert ("POST", "/missions") not in world.calls
    assert not [h for h in _http_lines(run) if h["path"] == "/missions"]
    assert world.telemetry_reads == 0 and out["manifest"]["events"]["submitted_at_wall"] is None
    v03 = {o["body"]: o for o in verdict["rules"][2]["observed"]}
    assert (v03["husky2"]["robot_type"], v03["husky2"]["specs"]) == (
        body.get("robot_type"),
        body.get("specs"),
    )
    assert (
        v03["husky1"]["specs"] == GOOD_REGISTRATION["specs"]
    )  # T043: the inputs are in the verdict
    check_complete(verdict)


def test_full_registration_still_reaches_submission(tmp_path, monkeypatch):
    # Control for the gate above: with every profile present the run goes on and submits once (+ replay).
    world = _World(fail_tasks="always")
    _install(monkeypatch, world)
    _main(tmp_path, RUN_ARGV)
    assert world.calls.count(("POST", "/missions")) == 2


def _times(manifest: dict) -> tuple[dt.datetime, dt.datetime]:
    started = dt.datetime.fromisoformat(manifest["started_at_wall"])
    finished = dt.datetime.fromisoformat(manifest["finished_at_wall"])
    assert started <= finished
    return started, finished


def test_early_settings_failure_exits_3_with_times_and_no_verdict(tmp_path, monkeypatch):
    import acceptance.live_mission as lm
    import helpers.config

    def broken():
        raise RuntimeError("bad environment")

    monkeypatch.setattr(helpers.config, "get_settings", broken)
    code, run, out = _main(tmp_path, RUN_ARGV)
    assert code == lm.ERROR
    assert "bad environment" in (run / "error.txt").read_text()
    assert {"verdict.json", "summary.md"}.isdisjoint(out["files"])
    m = out["manifest"]
    _times(m)
    assert (m["run_id"], m["command"]) == (run.name, "run") and m["argv"]
    assert m["events"] == dict.fromkeys(
        ("submitted_at_wall", "submitted_sim", "cancel_sent_wall", "cancel_sent_sim")
    )


def test_failure_after_submission_keeps_the_submission_time(tmp_path, monkeypatch):
    import acceptance.live_mission as lm

    world = _World(fail_tasks="always")  # the tasks read after COMPLETED raises
    _install(monkeypatch, world)
    code, run, out = _main(tmp_path, RUN_ARGV)
    assert code == lm.ERROR and "database connection lost" in (run / "error.txt").read_text()
    assert {"verdict.json", "summary.md"}.isdisjoint(out["files"])
    started, finished = _times(out["manifest"])
    events = out["manifest"]["events"]
    submitted = dt.datetime.fromisoformat(events["submitted_at_wall"])
    first_post = next(h for h in _http_lines(run) if h["path"] == "/missions")
    assert started <= submitted <= dt.datetime.fromisoformat(first_post["at_wall"]) <= finished
    assert events["submitted_sim"] == 100.0


def test_failure_after_the_cancel_keeps_submission_and_cancel_times(tmp_path, monkeypatch):
    import acceptance.live_mission as lm

    world = _World(fail_tasks="after_cancel")
    _install(monkeypatch, world)
    code, run, out = _main(tmp_path, ["cancel-check"])
    assert code == lm.ERROR
    assert {"verdict.json", "summary.md"}.isdisjoint(out["files"])
    started, finished = _times(out["manifest"])
    events = out["manifest"]["events"]
    cancel_post = next(h for h in _http_lines(run) if h["path"] == "/missions/m1/cancel")
    sent = dt.datetime.fromisoformat(events["cancel_sent_wall"])
    assert started <= dt.datetime.fromisoformat(events["submitted_at_wall"]) <= sent
    assert sent <= dt.datetime.fromisoformat(cancel_post["at_wall"]) <= finished
    assert events["cancel_sent_sim"] is not None


def test_failure_writing_the_summary_leaves_no_verdict(tmp_path, monkeypatch):
    import acceptance.live_mission as lm

    def broken(*_args):
        raise OSError("disk full")

    _install(monkeypatch, _World(registration={"husky2": {"specs": {}}}))
    monkeypatch.setattr(lm, "write_summary", broken)  # runs after verdict.json is written
    code, run, out = _main(tmp_path, RUN_ARGV)
    assert code == lm.ERROR and "disk full" in (run / "error.txt").read_text()
    assert {"verdict.json", "summary.md"}.isdisjoint(out["files"])
    _times(out["manifest"])


def test_failure_writing_the_manifest_falls_back_with_times(tmp_path, monkeypatch):
    import acceptance.live_mission as lm

    def broken():
        raise OSError("cannot hash files")

    _install(monkeypatch, _World(registration={"husky2": {"specs": {}}}))
    # The full manifest then raises inside execute's finally.
    monkeypatch.setattr(lm, "code_files", broken)
    code, run, out = _main(tmp_path, RUN_ARGV)
    assert code == lm.ERROR and "cannot hash files" in (run / "error.txt").read_text()
    assert {"verdict.json", "summary.md"}.isdisjoint(out["files"])
    m = out["manifest"]
    _times(m)
    assert set(m) == {"run_id", "command", "argv", "started_at_wall", "finished_at_wall", "events"}


def test_c03_cites_the_followpath_record_it_judged():
    pre_read = at(21)
    v = evaluate_cancel(make_cancel_evidence(pre_cancel_read_at=pre_read))
    c03 = v.rules[2]
    executing = next(
        a for a in make_cancel_evidence().actions if a.goal_id == NEW and a.status == 2
    )
    assert (c03.evidence, c03.evidence_at) == (f"actions.jsonl#{NEW}", executing.at_wall)
    assert c03.observed["pre_cancel_snapshot"] == "tasks_pre_cancel.json#task"
    assert c03.observed["pre_cancel_read_at"] == pre_read


def test_cancel_flow_c03_pointer_resolves_to_the_record_on_disk(tmp_path, monkeypatch):
    import json

    import acceptance.live_mission as lm

    _install(monkeypatch, _World())
    code, run, _ = _main(tmp_path, ["cancel-check"])
    verdict = json.loads((run / "verdict.json").read_text())
    assert code == lm.PASS, [(r["id"], r["observed"]) for r in verdict["rules"] if not r["passed"]]
    c03 = verdict["rules"][2]
    file, _, goal = c03["evidence"].partition("#")
    records = [json.loads(line) for line in (run / file).read_text().splitlines()]
    cited = [r for r in records if r["goal_id"] == goal and r["at_wall"] == c03["evidence_at"]]
    assert file == "actions.jsonl" and len(cited) == 1 and cited[0]["status"] == 2
    snapshot = json.loads((run / "tasks_pre_cancel.json").read_text())
    assert c03["observed"]["pre_cancel_read_at"] == snapshot["read_at"]
    c08 = verdict["rules"][7]  # T042: C08 cites the after_cancel API record at its own time
    robots = [json.loads(line) for line in (run / "robots.jsonl").read_text().splitlines()]
    after = [r for r in robots if r.get("label") == "after_cancel" and r.get("source") == "api"]
    assert c08["evidence"] == "robots.jsonl#after_cancel"
    assert [r["at_wall"] for r in after if r["robot_id"] == "husky1"] == [c08["evidence_at"]]


REVIEWER = (
    Path(__file__).resolve().parents[2] / "docs/plans/C1b-live-navigation/review/check_run.py"
)


@pytest.mark.skipif(
    not REVIEWER.exists(), reason="the reviewer tool lives in the local-only docs/ folder"
)
def test_cancel_flow_folder_passes_the_independent_reviewer(tmp_path, monkeypatch):
    # Every passed rule's pointer and time must name a record the runner wrote (T039, T041, T042).
    import subprocess
    import sys

    _install(monkeypatch, _World())
    code, run, _ = _main(tmp_path, ["cancel-check"])
    out = subprocess.run(
        [sys.executable, str(REVIEWER), str(run)], capture_output=True, text=True, check=False
    )
    assert code == 0 and out.returncode == 0, out.stdout + out.stderr


def _last_lines(capsys) -> list[str]:
    return capsys.readouterr().out.strip().splitlines()[-2:]


def test_usage_error_exits_3_without_a_folder(tmp_path, capsys):
    import acceptance.live_mission as lm

    code = lm.main(["run", "--out-root", str(tmp_path)])  # --api-log and --worker-log missing
    assert code == lm.ERROR and _last_lines(capsys) == ["RUN_DIR=", "VERDICT=ERROR"]
    assert not list(tmp_path.iterdir())


def test_existing_run_folder_is_left_untouched(tmp_path, monkeypatch, capsys):
    import acceptance.live_mission as lm

    monkeypatch.setattr(lm, "new_run_id", lambda: "c1b-20261208T120000Z-7f4a4eb")
    other = tmp_path / "c1b-20261208T120000Z-7f4a4eb"
    other.mkdir()
    (other / "verdict.json").write_text("another run's verdict")
    code = lm.main([*RUN_ARGV, "--out-root", str(tmp_path)])
    # An empty RUN_DIR: printing the other folder would make step5/step6 copy logs into it.
    assert code == lm.ERROR and _last_lines(capsys) == ["RUN_DIR=", "VERDICT=ERROR"]
    assert [f.name for f in other.iterdir()] == ["verdict.json"]
    assert (other / "verdict.json").read_text() == "another run's verdict"


def test_run_id_failure_exits_3(tmp_path, monkeypatch, capsys):
    import acceptance.live_mission as lm

    def broken():
        raise FileNotFoundError("git")

    monkeypatch.setattr(lm, "new_run_id", broken)
    code = lm.main([*RUN_ARGV, "--out-root", str(tmp_path)])
    assert code == lm.ERROR and _last_lines(capsys) == ["RUN_DIR=", "VERDICT=ERROR"]


def test_relative_out_root_prints_an_absolute_run_dir(tmp_path, monkeypatch, capsys):
    import acceptance.live_mission as lm
    import helpers.config

    def broken():
        raise RuntimeError("bad environment")

    monkeypatch.setattr(helpers.config, "get_settings", broken)
    monkeypatch.chdir(tmp_path)
    assert lm.main([*RUN_ARGV, "--out-root", "runs"]) == lm.ERROR
    run_dir = _last_lines(capsys)[0].removeprefix("RUN_DIR=")
    assert Path(run_dir).is_absolute() and Path(run_dir).is_dir()
