"""Fixture tests for review/check_run.py (constitution IV: new verdict logic ships with tests).

    python3 -m pytest -q docs/plans/C1b-live-navigation/review/test_check_run.py

Each test writes a small run folder and asserts check_run's exit code. No ROS, database or backend import.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE / "check_run.py"
REPO = HERE.parents[3]
_SPEC = importlib.util.spec_from_file_location("check_run", TOOL)
assert _SPEC and _SPEC.loader
_TOOL = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_TOOL)
CONTRACT: dict = _TOOL.CONTRACT
T = "2026-12-08T12:00:{:02d}+00:00"
OLD, NEW = "0" * 32, "a" * 32


def rule(rule_id: str, passed: bool = True, evidence: str = "motion.jsonl#husky1") -> dict:
    return {
        "id": rule_id,
        "requirement": "FR-001",
        "passed": passed,
        "observed": 1 if passed else None,
        "expected": 1,
        "evidence": evidence if passed else "not reached",
        "evidence_at": T.format(1) if passed else None,
    }


def write_run(tmp: Path, *, verdict: dict | None = None, motion_end_sim: float = 101.0) -> Path:
    run = tmp / "c1b-20261208T120000Z-7f4a4eb"
    run.mkdir()
    rules = [rule(f"V{i:02d}") for i in range(1, 15)]
    data = verdict or {
        "run_id": run.name,
        "command": "run",
        "verdict": "PASS",
        "first_failure": None,
        "mission_id": "m1",
        "assigned_robot": "husky1",
        "rules": rules,
    }
    (run / "verdict.json").write_text(json.dumps(data))
    manifest = {
        "target": {"node": "zone_b", "x": 20.06, "y": -0.40},
        "events": {"submitted_at_wall": T.format(5)},
        "thresholds": dict(CONTRACT),
        "code_files": [],
    }
    (run / "manifest.json").write_text(json.dumps(manifest))
    tasks = [
        {"id": "t1", "sequence_order": 0, "primitive_type": "NAVIGATE_TO", "target_node": "zone_b",
         "status": "COMPLETED", "assigned_robot_id": "husky1", "claimed_at": T.format(10),
         "completed_at": T.format(40)},
        {"id": "t2", "sequence_order": 1, "primitive_type": "REPORT_STATUS", "target_node": None,
         "status": "COMPLETED", "assigned_robot_id": "husky1", "claimed_at": T.format(41),
         "completed_at": T.format(42)},
    ]  # fmt: skip
    (run / "tasks.json").write_text(json.dumps({"tasks": tasks, "mission_rows_for_key": 1}))
    (run / "actions_baseline.json").write_text(json.dumps({"husky1": {"follow_path": [OLD]}}))
    actions = [
        {"at_wall": T.format(11), "sim_rx": 90.0, "robot": "husky1", "action": "follow_path", "goal_id": NEW,
         "status": 2},
        {"at_wall": T.format(39), "sim_rx": 101.0, "robot": "husky1", "action": "follow_path", "goal_id": NEW,
         "status": 4},
    ]  # fmt: skip
    (run / "actions.jsonl").write_text("\n".join(json.dumps(a) for a in actions))
    motion = [
        {"at_wall": T.format(1), "sim_rx": 79.0, "robot": "husky1", "sim_time": 79.0, "x": -1.5, "y": 2.0},
        {"at_wall": T.format(4), "sim_rx": 80.0, "robot": "husky1", "sim_time": 80.0, "x": -1.5, "y": 2.0},
        {"at_wall": T.format(39), "sim_rx": 101.0, "robot": "husky1", "sim_time": motion_end_sim, "x": 20.0,
         "y": -0.4},
    ]  # fmt: skip
    (run / "motion.jsonl").write_text("\n".join(json.dumps(m) for m in motion))
    return run


def check(run: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(TOOL), str(run), *extra], capture_output=True, text=True, check=False
    )


def jsonschema_available() -> bool:
    return importlib.util.find_spec("jsonschema") is not None


def test_valid_pass_folder(tmp_path):
    out = check(write_run(tmp_path))
    assert out.returncode == 0, out.stdout


def test_stale_pair_disagrees_with_a_passed_v10(tmp_path):
    out = check(write_run(tmp_path, motion_end_sim=110.0))
    assert out.returncode == 1 and "stale pair" in out.stdout, out.stdout


def test_wrong_first_failure_is_rejected(tmp_path):
    base = json.loads((write_run(tmp_path) / "verdict.json").read_text())
    (tmp_path / base["run_id"]).rename(tmp_path / "first")
    data = copy.deepcopy(base)
    data["rules"][4] = rule("V05", passed=False)
    data["rules"][9] = rule("V10", passed=False)
    data.update(verdict="FAIL", first_failure="V10")
    run = write_run(tmp_path, verdict=data)
    out = check(run)
    assert out.returncode == 1 and "first_failure" in out.stdout, out.stdout


def test_passed_rule_without_timestamp_is_rejected(tmp_path):
    run = write_run(tmp_path)
    data = json.loads((run / "verdict.json").read_text())
    data["rules"][2]["evidence_at"] = None
    (run / "verdict.json").write_text(json.dumps(data))
    assert check(run).returncode == 1


def test_passed_rule_with_file_only_pointer_is_rejected(tmp_path):
    run = write_run(tmp_path)
    data = json.loads((run / "verdict.json").read_text())
    data["rules"][5]["evidence"] = "http.jsonl"
    (run / "verdict.json").write_text(json.dumps(data))
    assert check(run).returncode == 1


def test_provenance_mismatch_is_reported(tmp_path):
    run = write_run(tmp_path)
    manifest = json.loads((run / "manifest.json").read_text())
    manifest["code_files"] = [
        {"path": "Sim/gzScripts/runFleetBridge", "sha256": hashlib.sha256(b"x").hexdigest()}
    ]
    (run / "manifest.json").write_text(json.dumps(manifest))
    head = subprocess.run(
        ["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout
    out = check(run, "--commit", head.strip())
    assert out.returncode == 1 and "runFleetBridge" in out.stdout, out.stdout


def write_cancel_run(
    tmp: Path, *, motion_xy=None, drive: bool = True, thresholds: dict | None = None
) -> Path:
    """A valid cancel-check folder: submit at 05 s, claim 10 s, executing 12 s, cancel 20 s (sim 110)."""
    run = tmp / "c1b-20261208T130000Z-7f4a4eb"
    run.mkdir()
    rules = [rule(f"C{i:02d}") for i in range(1, 9)]
    verdict = {"run_id": run.name, "command": "cancel-check", "verdict": "PASS", "first_failure": None,
               "mission_id": "m9", "assigned_robot": "husky1", "rules": rules}  # fmt: skip
    (run / "verdict.json").write_text(json.dumps(verdict))
    manifest = {
        "target": {"node": "zone_a", "x": 0.0, "y": 0.0},
        "events": {"submitted_at_wall": T.format(5), "submitted_sim": 100.0,
                   "cancel_sent_wall": T.format(20), "cancel_sent_sim": 110.0},
        "thresholds": dict(CONTRACT) if thresholds is None else thresholds,
        "code_files": [],
    }  # fmt: skip
    (run / "manifest.json").write_text(json.dumps(manifest))
    http = [
        {"at_wall": T.format(5), "method": "POST", "path": "/missions", "status": 201,
         "response_body": {"id": "m9"}},
        {"at_wall": T.format(20), "method": "POST", "path": "/missions/m9/cancel", "status": 200,
         "response_body": {"id": "m9", "status": "CANCELED"}},
    ]  # fmt: skip
    (run / "http.jsonl").write_text("\n".join(json.dumps(h) for h in http))
    task = {"id": "t1", "sequence_order": 1, "primitive_type": "NAVIGATE_TO", "target_node": "zone_a",
            "status": "CLAIMED", "assigned_robot_id": "husky1", "claimed_at": T.format(10)}  # fmt: skip
    (run / "tasks_pre_cancel.json").write_text(json.dumps({"mission_id": "m9", "task": task}))
    (run / "actions_baseline.json").write_text(json.dumps({"husky1": {"follow_path": [OLD]}}))
    actions = [
        {
            "at_wall": T.format(12),
            "robot": "husky1",
            "action": "follow_path",
            "goal_id": NEW,
            "status": 2,
        },
        {
            "at_wall": T.format(21),
            "robot": "husky1",
            "action": "follow_path",
            "goal_id": NEW,
            "status": 5,
        },
    ]
    (run / "actions.jsonl").write_text("\n".join(json.dumps(a) for a in actions))
    (run / "mission_status.jsonl").write_text(
        json.dumps({"at_wall": T.format(21), "status": "CANCELED"})
    )
    robots = {"at_wall": T.format(50), "label": "after_cancel", "source": "api", "robot_id": "husky1",
              "status": "IDLE"}  # fmt: skip
    (run / "robots.jsonl").write_text(json.dumps(robots))
    samples = []
    for k in range(
        300
    ):  # sim 100.0 .. 129.9 every 0.1 s; wall seconds 00..59 (two samples per second)
        sim = round(100.0 + k * 0.1, 3)
        x = 2.0 if drive and sim >= 108.0 else (0.25 * max(0.0, sim - 100.0) if drive else 0.0)
        if motion_xy and sim >= 110.0:
            x = motion_xy(sim)
        samples.append(
            {
                "at_wall": T.format(min(59, k // 5)),
                "robot": "husky1",
                "sim_time": sim,
                "x": x,
                "y": 0.0,
            }
        )
    (run / "motion.jsonl").write_text("\n".join(json.dumps(m) for m in samples))
    return run


def test_valid_cancel_folder(tmp_path):
    out = check(write_cancel_run(tmp_path))
    assert out.returncode == 0, out.stdout


def _cite_c03(run: Path, at_wall: str) -> Path:
    data = json.loads((run / "verdict.json").read_text())
    data["rules"][2].update(evidence=f"actions.jsonl#{NEW}", evidence_at=at_wall)
    (run / "verdict.json").write_text(json.dumps(data))
    return run


def test_c03_citing_its_executing_record_passes(tmp_path):
    out = check(_cite_c03(write_cancel_run(tmp_path), T.format(12)))
    assert out.returncode == 0 and "C03 evidence_at is a record" in out.stdout, out.stdout


def test_c03_timestamp_from_another_record_is_reported(tmp_path):
    # The pointer names goal NEW in actions.jsonl, but no record of it has this time.
    out = check(_cite_c03(write_cancel_run(tmp_path), T.format(11)))
    assert out.returncode == 1 and "C03 evidence_at is a record" in out.stdout, out.stdout


def test_trial_4_c03_shape_is_reported(tmp_path):
    # Trial 4 (earlier revision): C03 cited tasks_pre_cancel.json#task with the FollowPath executing time,
    # a time that is not in that file (T039, T041).
    run = write_cancel_run(tmp_path)
    data = json.loads((run / "verdict.json").read_text())
    data["rules"][2].update(evidence="tasks_pre_cancel.json#task", evidence_at=T.format(12))
    (run / "verdict.json").write_text(json.dumps(data))
    out = check(run)
    assert out.returncode == 1, out.stdout
    assert "FAIL C03 evidence_at is a record of tasks_pre_cancel.json#task" in out.stdout, (
        out.stdout
    )


def test_c08_listing_time_not_in_robots_jsonl_is_reported(tmp_path):
    # Trial 4's C08 shape (T042): the time of the GET /robots call, not of the after_cancel record.
    run = write_cancel_run(tmp_path)
    data = json.loads((run / "verdict.json").read_text())
    data["rules"][7].update(evidence="robots.jsonl#after_cancel", evidence_at=T.format(49))
    (run / "verdict.json").write_text(json.dumps(data))
    out = check(run)
    assert out.returncode == 1 and "FAIL C08 evidence_at" in out.stdout, out.stdout


def test_oscillating_robot_contradicts_a_passed_c07(tmp_path):
    # 1 m/s back and forth inside 10 cm after the cancel; the verdict says C07 passed.
    def osc(sim: float) -> float:
        return 2.0 + (0.1 if round((sim - 110.0) * 10) % 2 else 0.0)

    out = check(write_cancel_run(tmp_path, motion_xy=osc))
    assert out.returncode == 1 and "C07 recomputed=False" in out.stdout, out.stdout


def test_cancel_before_the_robot_drove_contradicts_a_passed_c03(tmp_path):
    out = check(write_cancel_run(tmp_path, drive=False))
    assert out.returncode == 1 and "C03 recomputed=False" in out.stdout, out.stdout


def test_lax_manifest_thresholds_are_reported(tmp_path):
    out = check(write_cancel_run(tmp_path, thresholds={**CONTRACT, "cancel_stop_speed_mps": 0.5}))
    assert out.returncode == 1 and "thresholds" in out.stdout, out.stdout


def test_manifest_missing_threshold_keys_is_reported(tmp_path):
    """Trial 1's cancel manifest has none of the cancel_* keys: that is not equal to the contract."""
    partial = {k: v for k, v in CONTRACT.items() if not k.startswith("cancel_")}
    out = check(write_cancel_run(tmp_path, thresholds=partial))
    assert out.returncode == 1 and "missing" in out.stdout, out.stdout


def test_manifest_without_thresholds_is_reported(tmp_path):
    out = check(write_cancel_run(tmp_path, thresholds={}))
    assert out.returncode == 1 and "missing" in out.stdout, out.stdout


def test_manifest_with_an_unknown_threshold_is_reported(tmp_path):
    out = check(write_cancel_run(tmp_path, thresholds={**CONTRACT, "stop_speed_fudge": 1.0}))
    assert out.returncode == 1 and "extra" in out.stdout, out.stdout


def test_plain_text_cancel_body_does_not_crash_the_tool(tmp_path):
    run = write_cancel_run(tmp_path)
    http = [json.loads(line) for line in (run / "http.jsonl").read_text().splitlines()]
    http[1].update(status=500, response_body="Internal Server Error")
    (run / "http.jsonl").write_text("\n".join(json.dumps(h) for h in http))
    out = check(run)
    assert "Traceback" not in out.stderr, out.stderr
    assert out.returncode == 1 and "C04 recomputed=False" in out.stdout, out.stdout
