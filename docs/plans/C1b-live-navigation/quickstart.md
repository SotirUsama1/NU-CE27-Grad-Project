# Quickstart: run the C1b acceptance on this machine

Every step is a script in [qs/](qs/). Run them from any directory as `bash $FEAT/qs/stepN.sh`, where
`FEAT=/home/ubuntu/Documents/Grad/NU-CE27-Grad-Project/docs/plans/C1b-live-navigation`. Never point any of
this at `localhost:5432` or `localhost:6379`.

**Fresh shells**: the agent shell keeps no exports between calls. Step 0 writes `FEAT/sessions/CURRENT`;
every other script sources [qs/prelude.sh](qs/prelude.sh), which takes `SESSION` from the environment or from
`CURRENT` and stops with `STOP:` if neither names a session with a `lib.sh`.

**Fail-fast rule**: a script that fails prints a line starting `STOP:` and exits non-zero: `1` for a failed
step, `2` (`STOP: BLOCKED:`) for a missing or foreign prerequisite (port or container name in use, a process
that died, a service not ready). A `STOP:` means: do not run the next step. First copy the logs into the run
folder if one exists, then run step 8 (teardown) and include its output in the report. The only exception is a
production defect (D2) that needs the live state: say so in `defect.md` and leave the services running.

**Tool timeouts**: a foreground Bash call is limited to 10 minutes. Run steps 4, 5, 6 and 9 with the Bash
tool's `run_in_background: true` and read their output when they finish; the tool reports the script's exit
code. Steps 0-3 and 8 run in the foreground.

**Ownership**: teardown stops only what this session saved: `api.pid`, `worker.pid`, `fleet.pid` (each checked
against its command line), and `pg.id`, `redis.id`, `fleet.id` (container IDs). The fleet's ID comes from the
cidfile docker writes when it creates the container, so it is saved even if the bridge never comes up.

## 0. New session — [qs/step0.sh](qs/step0.sh)
Creates `FEAT/sessions/<UTC stamp>/` (or `$SESSION_NAME`) with `env.sh` (scratch URLs, `AUTH_API_KEY=c1b-local-key`,
`OPENAI_API_KEY=` empty, `DISPATCH_RETRY_COOLDOWN_S=1.0`; no real secret) and `lib.sh` (`die`, `blocked`,
`name_free`, `port_free`, `port_open`, `listener_pid`, `expect_exit`), and makes it CURRENT. Refuses an existing
session folder.

## 1. Live-trial Postgres and Redis — [qs/step1.sh](qs/step1.sh)
Blocked unless the names `c1b-live-pg`/`c1b-live-redis` and ports 55433/56380 are free. Starts both with the
schema, saves their IDs, waits up to 90 s for the `robots` table and PONG (logs saved on failure).

## 2. API and worker — [qs/step2.sh](qs/step2.sh)
Blocked if port 8000 is in use. Proves the effective settings are the scratch ones (environment beats
`backend/.env`), then starts the API (`setup_logging()` + `uvicorn.run`) and the worker, each `exec`ed so the
saved PID is the process itself. Ready only when, within 60 s: both PIDs are alive, **the port-8000 listener is
this session's API PID**, `/health` answers, the API log has both "background task(s) started" lines and the
worker log says "deterministic mode". An API that logs its startup lines and then fails to bind is caught by the
PID and listener checks (exit 2).

## 3. US2 live readiness failure (fleet NOT started) — [qs/step3.sh](qs/step3.sh)
Stops if anything listens on 9090. Runs `preflight`; requires exit 2 and `VERDICT=BLOCKED`, then checks in the
run folder that the first failed check is `rosbridge` and that no `/missions` request was sent.

## 4. Fleet (background; builds, then launches; several minutes) — [qs/step4.sh](qs/step4.sh)
Blocked unless the name `cyberscape-fleet` and port 9090 are free. Starts `Sim/gzScripts/runFleetBridge` with
`FLEET_CIDFILE=$SESSION/fleet.cid` and copies the ID to `fleet.id` as soon as docker writes it. Blocked if the
launcher exits or 9090 does not open within 900 s; stops unless `fleet.log` has the colcon summary and no
"colcon build failed". Do not run the C1 drive (`smoke_mixed_fleet.py` without `--checks-only`) in this session.

## 5. US1 live mission — [qs/step5.sh](qs/step5.sh)
Runs `run`; copies `api.log`, `worker.log`, `fleet.log` into the run folder, then requires exit 0. A `STOP:`
here means triage (plan.md), never step 6.

## 6. US3 cancel (only after step 5 passed, same fleet session) — [qs/step6.sh](qs/step6.sh)
Runs `cancel-check`; exit 0 or 1 is recorded (US3 FAIL does not block sign-off); exit 2 or 3 is a stop.

## 7. A new trial (after any terminal outcome)
Run step 8, then steps 0-2, 4 and 5 again. Step 0 always makes a **new** session. Never restart only Gazebo
under a running API (the heartbeat monitor would quarantine the robots). At most 3 trials in total.

## 8. Teardown — [qs/step8.sh](qs/step8.sh)
TERM to the saved PIDs whose command line matches (worker, API, the fleet's `docker run` client, whose signal
docker forwards to the container), `docker stop` of the saved container IDs, a 20 s wait for the PIDs, and a
WARNING for any session-named container still present. Never acts by name.

## 9. Gates (after teardown, on an idle machine) — [qs/step9.sh](qs/step9.sh)
Static gates: ruff check and format on `acceptance` and the new test; pyright on
`src acceptance benchmarks regression_tests/test_live_mission_acceptance.py` (not the whole `regression_tests/`:
it has 20 pre-existing errors, all in the protected `test_stress_failures.py`, research F25);
`py_compile` of the smoke script; `bash -n` of the launcher; ruff, pyright and the fixture tests of the reviewer
tool (`review/check_run.py`, `review/test_check_run.py`). The script exports `OPENAI_API_KEY=` first. Sim Python files keep their own style (single
quotes); do not run `ruff format` on them.

Full suite, **gate = production default** (`DISPATCH_RETRY_COOLDOWN_S` unset, i.e. 1.0): Ops handoff Phase 1
procedure with its own dynamic-port services, JUnit to `$SESSION/suite-1s.xml`; the gate requires 263 + N cases
(N = cases collected from `test_live_mission_acceptance.py`), 0 failures/errors, and exactly the skips
`test_goal_status_matches_action_msgs_if_ros_available` and `test_catalog_shelf_box_width_matches_pick`.
Only if that gate fails on `test_dispatch_skips_blocked_task_and_retries_on_release`, run
`DIAGNOSTIC_5S=1 bash $FEAT/qs/step9.sh` once (`suite-5s.xml`) and report both; the 1 s result stays the gate
result.

## Rehearsals (T021a; before the live session, no fleet needed)

**R1, port 8000 held by a foreign process**
```bash
FEAT=/home/ubuntu/Documents/Grad/NU-CE27-Grad-Project/docs/plans/C1b-live-navigation
SESSION_NAME=rehearsal-r1-$(date -u +%H%M%S) bash $FEAT/qs/step0.sh && bash $FEAT/qs/step1.sh
python3 -m http.server 8000 --bind 127.0.0.1 > /dev/null 2>&1 & echo $! > "$FEAT/sessions/foreign-8000.pid"
sleep 1; bash $FEAT/qs/step2.sh; echo "R1a exit=$? (want 2, STOP: BLOCKED: port 8000 already in use)"
REHEARSAL_SKIP_PORT_PRECHECK=1 bash $FEAT/qs/step2.sh; echo "R1b exit=$? (want 2, API process exited)"
bash $FEAT/qs/step8.sh
kill -0 "$(cat "$FEAT/sessions/foreign-8000.pid")" && echo "foreign server still alive (correct)"
docker ps -a --format '{{.Names}}' | grep -E '^c1b-live-' || echo "no session containers left (correct)"
kill "$(cat "$FEAT/sessions/foreign-8000.pid")"
```

**R2, a fleet container that starts but never opens 9090**
```bash
FEAT=/home/ubuntu/Documents/Grad/NU-CE27-Grad-Project/docs/plans/C1b-live-navigation
SESSION_NAME=rehearsal-r2-$(date -u +%H%M%S) bash $FEAT/qs/step0.sh
FLEET_LAUNCHER=$FEAT/qs/fake_fleet.sh FLEET_WAIT_S=20 bash $FEAT/qs/step4.sh; echo "R2 exit=$? (want 2, fleet.id saved)"
cat "$(cat $FEAT/sessions/CURRENT)/fleet.id"
bash $FEAT/qs/step8.sh
docker ps -a --format '{{.Names}}' | grep -x cyberscape-fleet || echo "fleet container gone (correct)"
```
