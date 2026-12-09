#!/usr/bin/env python3
"""Reviewer tool for one C1b run folder. Independent of the runner: it never imports backend code.

    python3 check_run.py <run_dir> [--commit SHA] [--repo ROOT]

Checks, in order:
  1. verdict.json validates against contracts/evidence.schema.json (shape, completeness, per-command ids).
  2. first_failure is the lowest failing rule of the command; BLOCKED/FAIL/PASS matches the rule class.
  3. every passed rule's evidence pointer names a file that exists in the run folder.
  4. run folders: V07, V08, V10, V12, V13 recomputed from the raw files agree with verdict.json;
     cancel-check folders: C02-C08 recomputed from the raw files agree with verdict.json.
  5. with --commit: every T031 file in manifest.json code_files has the same sha256 as the committed blob,
     so the committed code is the code that produced this verdict.
Exit 0 when every check holds, 1 otherwise. Prints one line per check.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA = HERE.parent / "contracts" / "evidence.schema.json"
ORDER = {
    "preflight": [f"V{i:02d}" for i in (1, 2)],
    "run": [f"V{i:02d}" for i in range(1, 15)],
    "cancel-check": [f"C{i:02d}" for i in range(1, 9)],
}
BLOCKING = {"V01", "V02", "V03", "V04", "C01"}
# The contract's thresholds (contracts/runner-cli.md). Recomputation uses these, never the manifest's copy;
# the manifest is only checked against them.
CONTRACT = {
    "min_travel_m": 0.55,
    "max_final_error_m": 0.55,
    "deadline_s": 900,
    "max_pair_sim_s": 1.0,
    "max_pair_wall_s": 2.0,
    "claim_tolerance_s": 1.0,
    "success_after_complete_s": 5.0,
    "cancel_min_drive_m": 0.5,
    "cancel_terminal_wall_s": 60.0,
    "cancel_stop_window_sim_s": 3.0,
    "cancel_stop_start_sim_s": 10.0,
    "cancel_stop_max_gap_sim_s": 0.5,
    "cancel_stop_speed_mps": 0.05,
}
T031_FILES = [
    "Sim/gzScripts/runFleetBridge",
    "Sim/ros_ws/src/warehouse_navigation/test/smoke_mixed_fleet.py",
    "backend/acceptance/__init__.py",
    "backend/acceptance/live_mission.py",
    "backend/regression_tests/test_live_mission_acceptance.py",
]


def jl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _strings(obj: object) -> set[str]:
    if isinstance(obj, dict):
        return set().union(*(_strings(v) for v in obj.values()))
    if isinstance(obj, list):
        return set().union(*(_strings(v) for v in obj))
    return {obj} if isinstance(obj, str) else set()


def cited_record(path: Path, field: str, at: str) -> bool:
    """The pointer and the time name one record (T039, T041): a .jsonl record whose at_wall is ``at``
    (for actions.jsonl also of goal ``field``), or a timestamp inside the cited .json document."""
    if path.suffix == ".jsonl":
        records = jl(path)
        if path.name == "actions.jsonl":
            records = [a for a in records if a.get("goal_id") == field]
        return any(rec.get("at_wall") == at for rec in records)
    return at in _strings(json.loads(path.read_text()))


def ts(value: str) -> dt.datetime:
    t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))  # noqa: FURB162 (Python 3.10 host)
    if t.tzinfo is None:
        raise ValueError(f"naive timestamp {value!r}")
    return t


def recompute(run: Path, manifest: dict) -> dict[str, tuple[bool, str]]:
    th = CONTRACT
    target = manifest["target"]
    events = manifest["events"]
    tj = json.loads((run / "tasks.json").read_text())
    tasks = sorted(tj["tasks"], key=lambda t: t["sequence_order"])
    out: dict[str, tuple[bool, str]] = {}

    seqs = [t["sequence_order"] for t in tasks]
    initial = [t for t in tasks if t["sequence_order"] in sorted(set(seqs))[:2]]
    keys = [t.get("step_key") for t in tasks if t.get("step_key")]
    added = {
        str(k) for h in tj.get("supervisory_history") or [] for k in (h.get("add_step_keys") or [])
    }
    unexplained = [
        t["id"] for t in tasks if t not in initial and (t.get("step_key") or None) not in added
    ]
    out["V07"] = (
        tj["mission_rows_for_key"] == 1
        and bool(seqs)
        and len(seqs) == len(set(seqs))
        and len(keys) == len(set(keys))
        and not unexplained,
        f"rows_for_key={tj['mission_rows_for_key']} sequence_orders={seqs} unexplained={unexplained}",
    )
    shape = [(t["primitive_type"], t.get("target_node")) for t in initial]
    out["V08"] = (
        len(initial) == 2
        and shape[0] == ("NAVIGATE_TO", manifest["target"]["node"])
        and shape[1][0] == "REPORT_STATUS",
        f"initial plan {shape}",
    )
    nav = initial[0] if initial else None
    robot = nav.get("assigned_robot_id") if nav else None
    motion = [m for m in jl(run / "motion.jsonl") if m["robot"] == robot]
    actions = [
        a for a in jl(run / "actions.jsonl") if a["robot"] == robot and a["action"] == "follow_path"
    ]
    baseline = set(
        json.loads((run / "actions_baseline.json").read_text())
        .get(robot or "", {})
        .get("follow_path", [])
    )

    def dist(m: dict) -> float:
        return math.hypot(m["x"] - target["x"], m["y"] - target["y"])

    v10, why = False, "no assigned robot or no claim/completion time"
    if nav and robot and nav.get("claimed_at") and nav.get("completed_at"):
        claimed, completed = ts(nav["claimed_at"]), ts(nav["completed_at"])
        why = "no new goal met every condition"
        first_seen: dict[str, dt.datetime] = {}
        for a in actions:
            first_seen.setdefault(a["goal_id"], ts(a["at_wall"]))
        for s in (a for a in actions if a["status"] == 4):
            g = s["goal_id"]
            if g in baseline:
                why = f"{g} is a baseline goal"
                continue
            if first_seen[g] < claimed - dt.timedelta(seconds=th["claim_tolerance_s"]):
                why = f"{g} first seen before the claim"
                continue
            if ts(s["at_wall"]) > completed + dt.timedelta(seconds=th["success_after_complete_s"]):
                why = f"{g} succeeded too long after completion"
                continue
            if not motion:
                why = "no motion samples"
                continue
            m = min(motion, key=lambda m: abs(m["sim_time"] - s["sim_rx"]))
            dsim = abs(m["sim_time"] - s["sim_rx"])
            dwall = abs((ts(m["at_wall"]) - ts(s["at_wall"])).total_seconds())
            if dsim > th["max_pair_sim_s"] or dwall > th["max_pair_wall_s"]:
                why = f"{g} stale pair dsim={dsim:.2f} dwall={dwall:.2f}"
                continue
            if dist(m) > th["max_final_error_m"]:
                why = f"{g} succeeded {dist(m):.2f} m from target"
                continue
            v10, why = True, f"{g} ok, paired {dist(m):.2f} m, dsim={dsim:.2f}, dwall={dwall:.2f}"
            break
    out["V10"] = (v10, why)

    before = [
        m
        for m in motion
        if events.get("submitted_at_wall") and ts(m["at_wall"]) <= ts(events["submitted_at_wall"])
    ]
    if before and motion:
        start, end = before[-1], motion[-1]
        disp = math.hypot(end["x"] - start["x"], end["y"] - start["y"])
        out["V12"] = (disp >= th["min_travel_m"], f"displacement {disp:.3f} m")
        out["V13"] = (dist(end) <= th["max_final_error_m"], f"final error {dist(end):.3f} m")
    else:
        out["V12"] = (False, "no motion before submission")
        out["V13"] = (False, "no motion")
    return out


def _obj(body: object) -> dict:
    """A response body as a dict; a plain-text or transport-error body (stored as a string) is empty."""
    return body if isinstance(body, dict) else {}


def recompute_cancel(run: Path, manifest: dict) -> dict[str, tuple[bool, str]]:
    """C02-C08 from the raw files only (contracts/runner-cli.md cancel-check rules)."""
    th = CONTRACT
    ev = manifest["events"]
    out: dict[str, tuple[bool, str]] = {}
    http = jl(run / "http.jsonl")
    submit = next((h for h in http if h["method"] == "POST" and h["path"] == "/missions"), None)
    sid = _obj((submit or {}).get("response_body"))
    out["C02"] = (
        bool(submit) and submit["status"] == 201 and bool(sid.get("id")),
        f"submit {submit and submit['status']}",
    )
    pre_path = run / "tasks_pre_cancel.json"
    task = json.loads(pre_path.read_text())["task"] if pre_path.exists() else None
    robot = (task or {}).get("assigned_robot_id")
    cancel_wall = ts(ev["cancel_sent_wall"]) if ev.get("cancel_sent_wall") else None
    cancel_sim = ev.get("cancel_sent_sim")
    baseline = set(
        json.loads((run / "actions_baseline.json").read_text())
        .get(robot or "", {})
        .get("follow_path", [])
        if (run / "actions_baseline.json").exists()
        else []
    )
    acts = sorted(
        (
            a
            for a in jl(run / "actions.jsonl")
            if a["robot"] == robot and a["action"] == "follow_path"
        ),
        key=lambda a: ts(a["at_wall"]),
    )
    firsts: dict[str, dt.datetime] = {}
    for a in acts:
        firsts.setdefault(a["goal_id"], ts(a["at_wall"]))
    goal, why = None, "no claimed task or no cancel"
    if task and task.get("claimed_at") and cancel_wall:
        floor = ts(task["claimed_at"]) - dt.timedelta(seconds=th["claim_tolerance_s"])
        latest = {a["goal_id"]: a for a in acts if ts(a["at_wall"]) < cancel_wall}
        cands = [
            g
            for g, a in latest.items()
            if a["status"] == 2 and g not in baseline and firsts[g] >= floor
        ]
        goal = max(cands, key=lambda g: firsts[g]) if cands else None
        why = (
            f"goal {goal}"
            if goal
            else f"no new goal executing (latest: { {g: a['status'] for g, a in latest.items()} })"
        )
    motion = sorted(
        (m for m in jl(run / "motion.jsonl") if m["robot"] == robot), key=lambda m: ts(m["at_wall"])
    )
    driven = None
    if motion and cancel_wall and ev.get("submitted_at_wall"):
        before = [m for m in motion if ts(m["at_wall"]) <= ts(ev["submitted_at_wall"])]
        upto = [m for m in motion if ts(m["at_wall"]) <= cancel_wall]
        if before and upto:
            driven = math.hypot(upto[-1]["x"] - before[-1]["x"], upto[-1]["y"] - before[-1]["y"])
    min_drive = th.get("cancel_min_drive_m")
    out["C03"] = (
        goal is not None and driven is not None and min_drive is not None and driven >= min_drive,
        f"{why}; driven before cancel {driven if driven is None else round(driven, 4)} m (min {min_drive})",
    )
    resp = next((h for h in http if h["method"] == "POST" and h["path"].endswith("/cancel")), None)
    body = _obj((resp or {}).get("response_body"))
    out["C04"] = (
        bool(resp)
        and (resp["status"], body.get("status")) in ((200, "CANCELED"), (202, "CANCELING")),
        f"cancel {resp and resp['status']} {body.get('status')}",
    )
    canceled = [
        ts(m["at_wall"]) for m in jl(run / "mission_status.jsonl") if m["status"] == "CANCELED"
    ]
    delay = (canceled[0] - cancel_wall).total_seconds() if canceled and cancel_wall else None
    out["C05"] = (
        delay is not None and delay <= th["cancel_terminal_wall_s"],
        f"CANCELED after {delay} s",
    )
    st5 = [
        a
        for a in acts
        if goal
        and a["goal_id"] == goal
        and a["status"] == 5
        and cancel_wall
        and ts(a["at_wall"]) >= cancel_wall
    ]
    out["C06"] = (bool(st5), f"status 5 for {goal}: {bool(st5)}")
    out["C07"] = stop_window(sorted(motion, key=lambda m: m["sim_time"]), cancel_sim, th)
    after = [
        r
        for r in jl(run / "robots.jsonl")
        if r.get("label") == "after_cancel"
        and r.get("source") == "api"
        and r.get("robot_id") == robot
    ]
    out["C08"] = (
        bool(after) and after[-1].get("status") == "IDLE",
        f"after_cancel {after and after[-1].get('status')}",
    )
    return out


def stop_window(motion: list[dict], cancel_sim: float | None, th: dict) -> tuple[bool, str]:
    """C07: a window of >= window_s sim, starting in [cancel, cancel + start_s], no sample gap above
    max_gap_s, with path length (sum of consecutive steps) <= speed x span."""
    if cancel_sim is None or not motion:
        return False, "no cancel sim time or no motion"
    win, start_s = th["cancel_stop_window_sim_s"], th["cancel_stop_start_sim_s"]
    gap_max, speed = th["cancel_stop_max_gap_sim_s"], th["cancel_stop_speed_mps"]
    for i, s in enumerate(motion):
        if s["sim_time"] < cancel_sim:
            continue
        if s["sim_time"] > cancel_sim + start_s:
            break
        path = 0.0
        for a, b in zip(motion[i:], motion[i + 1 :]):
            if b["sim_time"] - a["sim_time"] > gap_max:
                break
            path += math.hypot(b["x"] - a["x"], b["y"] - a["y"])
            span = b["sim_time"] - s["sim_time"]
            if span >= win:
                if path <= speed * span:
                    return True, f"window {s['sim_time']}+{span:.2f} s path {path:.4f} m"
                break
    return False, "no stopped window"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--commit")
    ap.add_argument("--repo", default=str(HERE.parents[3]))
    a = ap.parse_args()
    run = Path(a.run_dir)
    ok = True

    def report(good: bool, msg: str) -> None:
        nonlocal ok
        ok &= good
        print(("OK   " if good else "FAIL ") + msg)

    vpath = run / "verdict.json"
    if not vpath.exists():
        report((run / "error.txt").exists(), "no verdict.json: ERROR run with error.txt")
        return 0 if ok else 1
    v = json.loads(vpath.read_text())
    manifest = json.loads((run / "manifest.json").read_text())

    import jsonschema  # local import: only the reviewer machine needs it

    try:
        jsonschema.validate(v, json.loads(SCHEMA.read_text()))
        report(True, "schema")
    except jsonschema.ValidationError as e:
        report(False, f"schema: {e.message}")
        return 1

    order = ORDER[v["command"]]
    rules = {r["id"]: r for r in v["rules"]}
    failing = [i for i in order if not rules[i]["passed"]]
    want_first = failing[0] if failing else None
    report(
        v["first_failure"] == want_first,
        f"first_failure {v['first_failure']} (lowest failing: {want_first})",
    )
    want_verdict = "PASS" if not failing else ("BLOCKED" if want_first in BLOCKING else "FAIL")
    report(v["verdict"] == want_verdict, f"verdict {v['verdict']} (from rules: {want_verdict})")

    for i in order:
        r = rules[i]
        if r["passed"]:
            f, sep, field = r["evidence"].partition("#")
            report(
                (run / f).exists() and bool(sep and field) and bool(r.get("evidence_at")),
                f"{i} evidence {f} at {r.get('evidence_at')}",
            )
            if (run / f).exists() and r.get("evidence_at"):
                report(
                    cited_record(run / f, field, r["evidence_at"]),
                    f"{i} evidence_at is a record of {f}#{field}",
                )

    # Equal means the same keys and the same values: a missing key is not a match (T040).
    recorded = manifest.get("thresholds")
    recorded = recorded if isinstance(recorded, dict) else {}
    differ = {
        k: (recorded[k], want)
        for k, want in CONTRACT.items()
        if k in recorded and recorded[k] != want
    }
    missing = sorted(set(CONTRACT) - set(recorded))
    extra = sorted(set(recorded) - set(CONTRACT))
    detail = " ".join(
        f"{name}={val}"
        for name, val in (("differ", differ), ("missing", missing), ("extra", extra))
        if val
    )
    report(
        not (differ or missing or extra),
        f"manifest thresholds match the contract {detail}".rstrip(),
    )
    checks: dict[str, tuple[bool, str]] = {}
    if v["command"] == "run" and (run / "tasks.json").exists():
        checks = recompute(run, manifest)
    elif v["command"] == "cancel-check" and v["rules"][1]["observed"] is not None:
        checks = recompute_cancel(run, manifest)
    for rid, (good, why) in checks.items():
        report(
            good == rules[rid]["passed"],
            f"{rid} recomputed={good} verdict={rules[rid]['passed']}: {why}",
        )

    if a.commit:
        files = {c["path"]: c for c in manifest.get("code_files", [])}
        for p in T031_FILES:
            blob = subprocess.run(
                ["git", "-C", a.repo, "show", f"{a.commit}:{p}"], capture_output=True, check=False
            )
            got = hashlib.sha256(blob.stdout).hexdigest() if blob.returncode == 0 else "missing"
            rec = files.get(p, {}).get("sha256")
            report(rec == got, f"{p} run={str(rec)[:12]} commit={got[:12]}")
    print("ALL CHECKS PASS" if ok else "CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
