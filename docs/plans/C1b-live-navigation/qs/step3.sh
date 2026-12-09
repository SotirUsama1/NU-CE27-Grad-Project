#!/usr/bin/env bash
# Step 3 (US2 live): preflight with the fleet NOT running must be BLOCKED (exit 2) naming rosbridge.
. /home/ubuntu/Documents/Grad/NU-CE27-Grad-Project/docs/plans/C1b-live-navigation/qs/prelude.sh || exit 1
cd "$ROOT/backend" || die "no backend dir"
port_open 9090 && die "something listens on 9090: the fleet must not be running for this step"
( . "$SESSION/env.sh" && PYTHONPATH=src python3 -m acceptance.live_mission preflight \
    --api-log "$SESSION/api.log" --worker-log "$SESSION/worker.log" ) | tee "$SESSION/preflight-negative.out"
code=${PIPESTATUS[0]}; echo "exit=$code"
expect_exit "$code" 2 "negative preflight"
grep -qx "VERDICT=BLOCKED" "$SESSION/preflight-negative.out" || die "verdict is not BLOCKED"
RUN_DIR=$(sed -n 's/^RUN_DIR=//p' "$SESSION/preflight-negative.out" | tail -1)
python3 - "$RUN_DIR" <<'PY' || die "negative preflight evidence is wrong"
import json, sys, pathlib
d = pathlib.Path(sys.argv[1])
checks = json.loads((d / "preflight.json").read_text())
first = next(c["name"] for c in checks if not c["passed"])
assert first == "rosbridge", first
http = (d / "http.jsonl").read_text() if (d / "http.jsonl").exists() else ""
assert "/missions" not in http, "a mission request was sent"
m = json.loads((d / "manifest.json").read_text())
import datetime as dt
took = (dt.datetime.fromisoformat(m["finished_at_wall"]) - dt.datetime.fromisoformat(m["started_at_wall"])).total_seconds()
assert took <= 120, f"BLOCKED took {took:.1f} s, more than 120 s (SC-004)"
print(f"first failed check: rosbridge; no mission request; {took:.1f} s")
PY
