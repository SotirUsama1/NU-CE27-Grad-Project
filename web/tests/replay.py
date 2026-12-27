#!/usr/bin/env python3
"""Plays a recorded run into the database of a THROWAWAY backend, so the live view can be tried without Gazebo.

    python3 web/tests/replay.py CONTAINER ask-a-person 20      container of the test Postgres, run, times faster

It takes the newest mission that is still SUBMITTED and writes tasks, robots and a question for it.
"""

import bisect
import json
import subprocess
import sys
import time
from pathlib import Path

container, name, fast = sys.argv[1], sys.argv[2], float(sys.argv[3])
run = json.loads((Path(__file__).resolve().parents[1] / f"public/data/runs/{name}.json").read_text())


def sql(text):
    done = subprocess.run(["docker", "exec", "-i", container, "psql", "-U", "cyberscape", "-qtA", "-v", "ON_ERROR_STOP=1"], input=text, text=True, capture_output=True)
    if done.returncode:
        raise SystemExit(done.stderr)
    return done.stdout.strip()


def q(value):
    if value is None:
        return "NULL"
    return "'" + (json.dumps(value) if isinstance(value, (dict, list)) else str(value)).replace("'", "''") + "'"


for _ in range(240):
    if mission := sql("SELECT id FROM missions WHERE status = 'SUBMITTED' ORDER BY created_at DESC LIMIT 1"):
        break
    time.sleep(0.25)
else:
    raise SystemExit("no mission came")

begin = time.monotonic()
clock = lambda: (time.monotonic() - begin) * fast  # noqa: E731
planned = next((a for a in run["attempts"] if a["ok"]), None)
shown, asked, number = {}, 0, 0
while (now := clock()) < run["duration"] + 5:
    out = []
    for robot, track in run["tracks"].items():
        i = max(0, bisect.bisect([p[0] for p in track], now) - 1)
        dead = robot in run["out"] and now >= run["out"][robot]
        out.append(f"UPDATE robots SET x={track[i][1]}, y={track[i][2]}, yaw={track[i][3]}, status='{'MAINTENANCE' if dead else 'BUSY'}', assigned_mission_id='{mission}' WHERE id='{robot}';")
    if planned and now >= planned["end"]:
        if not shown:
            out.append(f"UPDATE missions SET status='PLANNED', plan={q({'mission_summary': planned['summary']})} WHERE id='{mission}';")
        late = [d["t"] for d in run["decisions"] if d["kind"] == "PATCH_DAG"]
        steps = {s["id"] for s in planned["steps"]}
        for t in run["tasks"]:
            added = late and not any(t["key"].startswith(s) for s in steps)
            if added and now < late[-1]:
                continue
            end = t["end"] or (max(d["t"] for d in run["decisions"]) if t["status"] in ("FAILED", "CANCELED") else None)
            state = t["status"] if end and now >= end else "CLAIMED" if t["start"] and now >= t["start"] else "PENDING"
            if t["key"] not in shown:
                number += 1
                out.append(f"INSERT INTO tasks (id, mission_id, sequence_order, status, primitive_type, target_node, params, step_key, depends_on, affinity_group) VALUES (gen_random_uuid()::text, '{mission}', {number}, 'PENDING', '{t['type']}', {q(t['node'])}, {q({'item': t['item']} if t['item'] else {})}, {q(t['key'])}, {q(t['deps'])}, {q(t['group'])});")
            if shown.get(t["key"]) != state:
                times = {"CLAIMED": ", claimed_at=now()", "COMPLETED": ", completed_at=now()"}.get(state, "")
                out.append(f"UPDATE tasks SET status='{state}', assigned_robot_id={q(t['robot'] if state != 'PENDING' else None)}{times} WHERE mission_id='{mission}' AND step_key='{t['key']}';")
                shown[t["key"]] = state
    asks = [a for a in run["answers"] if a["kind"] == "QUESTION"]
    if asked < len(asks) and now >= asks[asked]["t"]:
        # the run stands still here until the person at the page answers
        key = next(t["key"] for t in run["tasks"] if t["start"] and t["start"] > asks[asked]["t"] - 400 and t["type"] == "NAVIGATE_TO" and "place" in t["key"])
        question = {"question": {"id": "q-1", "mission": run["text"], "robot": "husky1", "turns": [{"who": "llm", "text": asks[asked]["text"]}], "until": time.time() + 600}, "navigation_failure": {"event_id": "e-1"}}
        out.append(f"UPDATE tasks SET status='FAILED', params = params || {q(question)}::jsonb WHERE mission_id='{mission}' AND step_key='{key}';")
        sql("\n".join(out))
        print("asked:", asks[asked]["text"], flush=True)
        stop = time.monotonic()
        while time.monotonic() - stop < 25 and sql(f"SELECT jsonb_array_length(params->'question'->'turns') FROM tasks WHERE mission_id='{mission}' AND step_key='{key}'") == "1":
            time.sleep(0.4)
        print("answer:", sql(f"SELECT params->'question'->'turns'->-1 FROM tasks WHERE mission_id='{mission}' AND step_key='{key}'"), flush=True)
        sql(f"UPDATE tasks SET status='CLAIMED', claimed_at=now(), params = params - 'question' - 'navigation_failure' WHERE mission_id='{mission}' AND step_key='{key}'")
        begin += time.monotonic() - stop
        asked = len(asks)
        continue
    sql("\n".join(out))
    time.sleep(0.15)
sql(f"UPDATE missions SET status='{run['status']}' WHERE id='{mission}'; UPDATE robots SET status='IDLE', assigned_mission_id=NULL;")
print("finished", mission, run["status"], flush=True)
