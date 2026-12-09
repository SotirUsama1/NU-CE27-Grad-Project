#!/usr/bin/env bash
# Step 6 (US3): cancel-check, only after step 5 passed, same fleet session. Exit 0 or 1 is recorded.
. /home/ubuntu/Documents/Grad/NU-CE27-Grad-Project/docs/plans/C1b-live-navigation/qs/prelude.sh || exit 1
cd "$ROOT/backend" || die "no backend dir"
( . "$SESSION/env.sh" && PYTHONPATH=src python3 -m acceptance.live_mission cancel-check ) | tee "$SESSION/cancel.out"
code=${PIPESTATUS[0]}; echo "exit=$code"
RUN_DIR=$(sed -n 's/^RUN_DIR=//p' "$SESSION/cancel.out" | tail -1)
[ -n "$RUN_DIR" ] && [ -d "$RUN_DIR" ] || die "runner printed no RUN_DIR (exit $code)"
cp "$SESSION"/api.log "$SESSION"/worker.log "$SESSION"/fleet.log "$RUN_DIR"/
case "$code" in 0|1) echo "US3 verdict recorded (exit $code)";; *) die "cancel-check exit $code";; esac
