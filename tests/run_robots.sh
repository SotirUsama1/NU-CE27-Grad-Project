#!/usr/bin/env bash
# Robot test suite in Gazebo, on this checkout's code. Stages, each must pass before the next:
#   1. build  - Sim/ros_ws builds and the fleet (multi_robot.launch.py: husky1, mir1, jackal1 + rosbridge) starts
#   2. ready  - Nav2 active on every robot (bt_navigator lifecycle state)
#   3. smoke  - Mahmoud's smoke_mixed_fleet.py through rosbridge: right arm on each robot, controllers active,
#               arms folded, then one short Nav2 drive per robot at the same time
#   4. cases  - every robot at once, each in its own zone, easy boxes only (config/shelf_easy_boxes.yaml):
#               drive to the box's shelf, pick it, carry it to an open place, drive to a free shelf spot, put it down
# Writes tests/runs/<time>/ (logs, summary.txt, summary.json); exit 0 only if everything passed.
#
#   bash tests/run_robots.sh              headless (fastest)
#   GUI=1 bash tests/run_robots.sh        with the Gazebo window
#   KEEP=1 bash tests/run_robots.sh       leave the fleet running afterwards (docker stop cyberscape-fleet)
#   FLEET_MIR2=1 bash tests/run_robots.sh with the fourth robot, mir2 (stages build, ready and smoke)
#   STAGES=build,ready,smoke ...          stop after the stages named (default: all four)
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN="$ROOT/tests/runs/$(date +%Y%m%d-%H%M%S)-robots"; mkdir -p "$RUN"
FLEET=cyberscape-fleet
TEST_IMAGE=cyberscape/backend-tests
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-42}"          # own DDS domain: no cross-talk with another simulation
STAGES="${STAGES:-build,ready,smoke,cases}"
SUMMARY="$RUN/summary.txt"; : > "$SUMMARY"
result() { printf '%-6s %-8s %s\n' "$1" "$2" "$3" | tee -a "$SUMMARY"; }   # PASS|FAIL stage detail
want() { [[ ",$STAGES," == *",$1,"* ]]; }
in_fleet() { docker exec "$FLEET" bash -c "source /opt/ros/humble/setup.bash; source /opt/ros2_robots/install/setup.bash; source /main/ros_ws/install/setup.bash; $1"; }
finish() {
    docker logs "$FLEET" > "$RUN/fleet.log" 2>&1 || true
    [ "${KEEP:-0}" = 1 ] || docker stop "$FLEET" >/dev/null 2>&1 || true
    python3 - "$SUMMARY" "$RUN/summary.json" <<'PY'
import json, sys
rows = [l.split(None, 2) for l in open(sys.argv[1]) if l.strip()]
json.dump([{'result': r[0], 'stage': r[1], 'detail': r[2].strip() if len(r) > 2 else ''} for r in rows],
          open(sys.argv[2], 'w'), indent=1)
PY
    echo; cat "$SUMMARY"; echo "== $(grep -c '^PASS' "$SUMMARY") passed, $(grep -c '^FAIL' "$SUMMARY") failed  ($RUN)"
    grep -q '^FAIL' "$SUMMARY" && exit 1 || exit 0
}
trap finish EXIT

# ---- 0. preconditions
docker image inspect cyberscape/ros-humble:bridge >/dev/null 2>&1 || { result FAIL setup "no image cyberscape/ros-humble:bridge"; exit 1; }
docker ps -a --format '{{.Names}}' | grep -qx "$FLEET" && { result FAIL setup "a container named $FLEET already exists"; exit 1; }
ss -ltn | grep -q ':9090 ' && { result FAIL setup "port 9090 is in use (another fleet or rosbridge?)"; exit 1; }
free_gb=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
[ "$free_gb" -ge 1 ] || { result FAIL setup "less than 1 GB free on /"; exit 1; }
echo "[robots] $(git -C "$ROOT" rev-parse --abbrev-ref HEAD) $(git -C "$ROOT" rev-parse --short HEAD), ROS_DOMAIN_ID=$ROS_DOMAIN_ID, run folder $RUN"
git -C "$ROOT" rev-parse HEAD > "$RUN/commit.txt"; git -C "$ROOT" status --short >> "$RUN/commit.txt"

# ---- 1. build + launch
gui=false; [ "${GUI:-0}" = 1 ] && gui=true
FLEET_IMAGE_ALLOW_OTHER=1 "$ROOT/Sim/gzScripts/runFleetBridge" gui:=$gui < /dev/null > "$RUN/launch.log" 2>&1 &
launcher=$!
t0=$(date +%s)
until ss -ltn | grep -q ':9090 '; do
    if ! kill -0 $launcher 2>/dev/null; then
        result FAIL build "the fleet stopped before rosbridge came up (see launch.log: $(grep -m1 -E 'ERROR|Failed|failed' "$RUN/launch.log" | cut -c1-120))"
        exit 1
    fi
    [ $(( $(date +%s) - t0 )) -gt 900 ] && { result FAIL build "rosbridge not up within 900 s"; exit 1; }
    sleep 5
done
built=$(grep -m1 -E '^Summary: [0-9]+ packages finished' "$RUN/launch.log" || true)
result PASS build "${built:-colcon build ok}; rosbridge up after $(( $(date +%s) - t0 )) s"

# ---- 2. Nav2 active on every robot
if want ready; then
    for r in husky1 mir1 jackal1 $([ "${FLEET_MIR2:-0}" = 1 ] && echo mir2); do
        ok=0; t0=$(date +%s)
        while [ $(( $(date +%s) - t0 )) -lt 420 ]; do
            in_fleet "ros2 lifecycle get /$r/bt_navigator 2>/dev/null" | grep -q '^active' && { ok=1; break; }
            sleep 10
        done
        if [ $ok = 1 ]; then result PASS ready "$r: Nav2 active after $(( $(date +%s) - t0 )) s more"
        else result FAIL ready "$r: Nav2 not active within 420 s"; exit 1; fi
    done
fi

# ---- 3. Mahmoud's fleet smoke test through rosbridge
if want smoke; then
    docker run --rm --network host -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT:$ROOT" -w "$ROOT" \
        -e PYTHONPATH="$ROOT/backend/src" "$TEST_IMAGE" \
        timeout 900 python3 Sim/ros_ws/src/warehouse_navigation/test/smoke_mixed_fleet.py \
        $([ "${FLEET_MIR2:-0}" = 1 ] && echo --mir2) > "$RUN/smoke.log" 2>&1
    code=$?
    last=$(grep -E 'PASS|FAIL' "$RUN/smoke.log" | tail -1 | cut -c1-150)
    if [ $code = 0 ]; then result PASS smoke "${last:-exit 0}"; else result FAIL smoke "exit $code: ${last:-see smoke.log}"; exit 1; fi
fi

# ---- 4. pick / carry / put, all robots at once
if want cases; then
    # robot  box  shelf_place  carry_place  put_place  put_mode(shelf|floor)
    CASES=(
        "husky1  box_A_134 shelf_box_a_134 packing_station_1 shelf_box_a_129 shelf"
        "mir1    box_A_004 shelf_box_a_004 zone_a            shelf_box_a_002 shelf"
        "jackal1 box_D_129 shelf_box_d_129 zone_d            zone_d          floor"   # (D-036 is fixed in the world)
    )
    pids=()
    for c in "${CASES[@]}"; do
        read -r r box shelf carry put mode <<< "$c"
        place_args="--place"; [ "$mode" = shelf ] && place_args="--place --onto-shelf"
        # each step prints one JSON result line; a step passes only with an expected status (go_to.py exits 0
        # even when Nav2 gave up), and this robot stops at its first failed step
        in_fleet "
            step() {
                local name=\$1 okset=\$2; shift 2; echo \"### \$name\"
                local out; out=\$(\"\$@\" 2>&1); echo \"\$out\"
                local st; st=\$(echo \"\$out\" | grep '^{' | tail -1 | python3 -c 'import sys, json; t = sys.stdin.read().strip(); print(json.loads(t).get(\"status\", \"\") if t else \"\")' 2>/dev/null)
                [[ \" \$okset \" == *\" \$st \"* ]]
            }
            step drive_to_shelf SUCCEEDED timeout 900 ros2 run warehouse_navigation go_to.py --robot $r $shelf || exit 0
            step pick CARRYING timeout 1200 ros2 run warehouse_gripper pick.py $box --robot $r --trace || exit 0
            step carry SUCCEEDED timeout 900 ros2 run warehouse_navigation go_to.py --robot $r $carry || exit 0
            if [ $put != $carry ]; then
                step drive_to_put SUCCEEDED timeout 900 ros2 run warehouse_navigation go_to.py --robot $r $put || exit 0
            fi
            step put PLACED timeout 1200 ros2 run warehouse_gripper pick.py $box --robot $r $place_args --trace
        " > "$RUN/case_$r.log" 2>&1 &
        pids+=($!)
    done
    wait "${pids[@]}"
    for c in "${CASES[@]}"; do
        read -r r box shelf carry put mode <<< "$c"
        python3 - "$RUN/case_$r.log" "$r" "$box" "$mode" "$carry" "$put" >> "$SUMMARY" <<'PY'
import json, sys
log, robot, box, mode, carry, put = sys.argv[1:]
want = [('drive_to_shelf', {'SUCCEEDED'}), ('pick', {'CARRYING'}), ('carry', {'SUCCEEDED'})]
if put != carry:
    want.append(('drive_to_put', {'SUCCEEDED'}))
want.append(('put', {'PLACED'}))
got, step = {}, None
for line in open(log, errors='replace'):
    if line.startswith('### '):
        step = line[4:].strip()
    elif line.startswith('{') and step:
        try:
            got[step] = json.loads(line)
        except ValueError:
            pass
failed = False
for name, ok in want:
    d = got.get(name)
    if failed:
        print(f'SKIP   case     {robot} {name}: not run (an earlier step failed)')
        continue
    if d is None:
        print(f'FAIL   case     {robot} {name}: no result (crashed or timed out; see case_{robot}.log)')
        failed = True
        continue
    status = d.get('status')
    extra = ', '.join(f'{k} {d[k]}' for k in ('duration_s', 'recoveries', 'collisions', 'message', 'error') if d.get(k) not in (None, '', 0, []))
    tag = 'PASS' if status in ok else 'FAIL'
    failed = failed or tag == 'FAIL'
    print(f'{tag:6s} case     {robot} {name} ({box}, put {mode}): {status}' + (f'  [{extra}]' if extra else ''))
PY
    done
fi
