#!/usr/bin/env bash
# Step 5 (US1): the live mission. Logs are copied into the run folder before the exit code is judged.
# Run with the Bash tool's run_in_background (preflight + up to 900 s deadline).
. /home/ubuntu/Documents/Grad/NU-CE27-Grad-Project/docs/plans/C1b-live-navigation/qs/prelude.sh || exit 1
cd "$ROOT/backend" || die "no backend dir"
( . "$SESSION/env.sh" && PYTHONPATH=src python3 -m acceptance.live_mission run \
    --api-log "$SESSION/api.log" --worker-log "$SESSION/worker.log" ) | tee "$SESSION/run.out"
code=${PIPESTATUS[0]}; echo "exit=$code"
RUN_DIR=$(sed -n 's/^RUN_DIR=//p' "$SESSION/run.out" | tail -1)
[ -n "$RUN_DIR" ] && [ -d "$RUN_DIR" ] || die "runner printed no RUN_DIR (exit $code)"
cp "$SESSION"/api.log "$SESSION"/worker.log "$SESSION"/fleet.log "$RUN_DIR"/
expect_exit "$code" 0 "US1 run ($RUN_DIR)"
