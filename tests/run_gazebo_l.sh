#!/usr/bin/env bash
# C6 T023: the backend drives the Gazebo fleet end to end on S1, S5 and S6 (benchmarks/scenarios/gazebo_l.py:
# L_S1_1, L_EASY_SEQUENTIAL, L_S6_1; husky1 held in MAINTENANCE), with real PICK / PLACE (ROBOT_CARGO=1, the pick
# bridge). Two planners: M0_PLUS (rules: a right plan every time, so a failure is the robots' or the system's)
# and LLM_COMPACT (qwen2.5:7b-instruct on Ollama, JSON mode). Headless.
#
#   bash tests/run_gazebo_l.sh                 both planners
#   ARMS=LLM_COMPACT bash tests/run_gazebo_l.sh
#   LLM=bedrock ARMS=LLM_COMPACT bash tests/run_gazebo_l.sh       the planner on Claude Sonnet 4.6 (Amazon Bedrock)
#   FLEET_MIR2=1 bash tests/run_gazebo_l.sh                       with the fourth robot, mir2
# A fresh fleet per case and planner (tests/run_robots.sh build, ready, smoke; KEEP=1): Gazebo keeps no reset.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
. "$ROOT/tests/lib/services.sh"
. "$ROOT/tests/lib/close_place.sh"
. "$ROOT/tests/lib/swing_gates.sh"
OUT=${OUT:-$ROOT/tests/runs/$(date +%Y%m%d-%H%M%S)-gazebo-l}
ARMS=${ARMS:-M0_PLUS LLM_COMPACT}
CASES=${CASES:-L_S1_1,L_EASY_SEQUENTIAL,L_S6_1}
EXEC_TIMEOUT=${EXEC_TIMEOUT:-900}
# LLM=ollama (default: qwen2.5:7b-instruct on the local c5-ollama) or LLM=bedrock (Claude on Amazon Bedrock:
# BEDROCK_MODEL, default global.anthropic.claude-sonnet-4-6; AWS keys and region from backend/.env)
if [ "${LLM:-ollama}" = bedrock ]; then
    LLM_ENV=(LLM_PROVIDER=bedrock BEDROCK_MODEL="${BEDROCK_MODEL:-global.anthropic.claude-sonnet-4-6}")
else
    LLM_ENV=(OPENAI_BASE_URL=http://127.0.0.1:11434/v1 OPENAI_MODEL=qwen2.5:7b-instruct OPENAI_API_KEY=ollama OPENAI_JSON_MODE=1)
fi
mkdir -p "$OUT"
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-42}"
FLEET_ROBOTS="husky1 mir1 jackal1"; FLEET_FILE=data/fleet_specs.json
[ "${FLEET_MIR2:-0}" = 1 ] && { FLEET_ROBOTS="$FLEET_ROBOTS mir2"; FLEET_FILE=data/fleet_specs_mir2.json; }

GO_TO='source /opt/ros/humble/setup.bash; source /opt/ros2_robots/install/setup.bash; source /main/ros_ws/install/setup.bash; timeout 300 ros2 run warehouse_navigation go_to.py'
fleet_up() {  # a fresh fleet for every case: robots at their spawn places, every box on its shelf
    KEEP=1 STAGES=build,ready,smoke bash "$ROOT/tests/run_robots.sh" > "$OUT/fleet-$1.txt" 2>&1
    grep -q "^FAIL" "$OUT/fleet-$1.txt" && return 1
    # husky1 is held in MAINTENANCE and never moves; the smoke drive leaves it at (-0.6, 2.0), on the aisle every
    # case uses (A-009, A-037, north to the dock): Nav2 then finds no path for husky2. Park it east on the open floor
    # of packing_station_1, off every route of these cases. (C7: jackal_drop_2, used before, stands in the y 9 aisle
    # that leads from the A block's west gap to the dock lane; husky2 got stuck behind it with A-037, twice.)
    # Up to 3 tries: after the smoke drive the three robots stand close together, and their traffic guards can
    # stop each other ("STOP jackal1 0.18 m away beside me"); a fresh goal gets husky1 out (scenarios 5 and 6, 2026-12-11)
    # jackal1 ends the smoke drive 0.9 m ahead of its start; send it back home (Peter's spawn (4.0, 7.5)) first
    docker exec cyberscape-fleet bash -c "$GO_TO --robot jackal1 home_jackal1" 2>&1 | grep '^{' | sed 's/^/jackal1 home: /' >> "$OUT/fleet-$1.txt"
    # LH_ cases: husky1 works, nothing to park. H28: the first robot breaks down; husky1 starts 0.3 m from A-037's
    # shelf, where it would block the box for the other robot too, so it starts from the packing station instead
    [[ $1 == L_* || $1 == H28-* ]] || return 0
    for try in 1 2 3; do
        docker exec cyberscape-fleet bash -c "$GO_TO --robot husky1 packing_station_1" 2>&1 | grep '^{' >> "$OUT/fleet-$1.txt"
        tail -1 "$OUT/fleet-$1.txt" | grep -q '"place": "packing_station_1".*"success": true\|"success": true.*"place": "packing_station_1"' && return 0
        echo "parking husky1: try $try failed" >> "$OUT/fleet-$1.txt"
    done
    return 1
}
# every 3 s: Gazebo's true pose (x y z roll pitch yaw) of each robot and of the boxes in POSE_BOXES, from
# /gazebo/model_states. `gz model -p` (used before) opens a connection to gzserver for each model, and gzserver died
# on 2026-12-15 (S10_sonnet_pickfix) with an assertion about a connection; whether those calls did it is not proven.
POSE_WATCH='
import math, time, rclpy
from gazebo_msgs.msg import ModelStates
rclpy.init(); node = rclpy.create_node("run_pose_watch"); last = {}
def got(msg):
    last.update(msg=msg, at=time.time())
node.create_subscription(ModelStates, "/gazebo/model_states", got, 1)
def text(p):
    x, y, z, w = p.orientation.x, p.orientation.y, p.orientation.z, p.orientation.w
    rpy = (math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y)), math.asin(max(-1, min(1, 2 * (w * y - z * x)))),
           math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)))
    return " ".join("%.6g" % v for v in (p.position.x, p.position.y, p.position.z, *rpy))
end = time.time() + 3
while rclpy.ok():
    rclpy.spin_once(node, timeout_sec=0.1)
    if time.time() < end:
        continue
    end = time.time() + 3; line = ""
    for m in MODELS.split():
        there = last and time.time() - last["at"] < 5 and m in last["msg"].name
        line += f" | {m} " + (text(last["msg"].pose[last["msg"].name.index(m)]) if there else "-")
    print(line, flush=True)
'
poses_up() {  # the POSE_WATCH above, inside the fleet container, into $OUT/poses-<case>.log with this machine's time
    ( docker exec cyberscape-fleet bash -c "source /opt/ros/humble/setup.bash; python3 -c \"\$0\"" \
        "MODELS = '$FLEET_ROBOTS ${POSE_BOXES:-}'${POSE_WATCH}" 2>&1 |
        while IFS= read -r line; do echo "$(date +%T)$line"; done > "$OUT/poses-$1.log" ) &
    POSES_PID=$!
}
# every 1 s, per robot: AMCL's map pose, the controller's command (cmd_vel_raw) and what the collision monitor lets
# through (cmd_vel_nav), each "vx wz" and the largest |wz| of that second: tells a robot that is not told to move from
# one that is told and does not, and the map pose from Gazebo's true one (poses-<case>.log)
NAV_WATCH='
import math, time, rclpy
from geometry_msgs.msg import PoseWithCovarianceStamped, Twist
from std_msgs.msg import String
TWISTS = {"cmd_vel_raw": "raw", "cmd_vel_nav": "nav", "cmd_vel": "key"}  # key: traffic_guard AWAY, keyboard
rclpy.init(); node = rclpy.create_node("run_nav_watch"); last = {}
def keep(key):
    def got(msg):
        if isinstance(msg, String):
            last[key] = msg.data[:48]
        elif isinstance(msg, Twist):
            old = last.get(key, (0, 0, 0)); last[key] = (msg.linear.x, msg.angular.z, max(old[2], abs(msg.angular.z)))
        else:
            p, q = msg.pose.pose.position, msg.pose.pose.orientation
            last[key] = (p.x, p.y, math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z)))
    return got
for r in ROBOTS.split():
    node.create_subscription(PoseWithCovarianceStamped, f"/{r}/amcl_pose", keep((r, "amcl")), 10)
    node.create_subscription(String, f"/{r}/traffic_state", keep((r, "tg")), 10)
    for t in TWISTS:
        node.create_subscription(Twist, f"/{r}/{t}", keep((r, t)), 10)
end = time.time() + 1
while rclpy.ok():
    rclpy.spin_once(node, timeout_sec=0.1)
    if time.time() < end:
        continue
    end += 1; line = time.strftime("%H:%M:%S")
    for r in ROBOTS.split():
        a = last.get((r, "amcl")); line += f" | {r} amcl " + ("%.2f %.2f %.2f" % a if a else "-")
        for t, name in TWISTS.items():
            v = last.get((r, t)); line += f" {name} " + ("%.2f %.2f max%.2f" % v if v else "-")
            if v: last[(r, t)] = (v[0], v[1], 0)
        tg = last.get((r, "tg"), "-"); line += f" tg {tg}"
    print(line, flush=True)
'
nav_up() {  # the NAV_WATCH above, inside the fleet container, into $OUT/nav-<case>.log
    docker exec cyberscape-fleet bash -c "source /opt/ros/humble/setup.bash; python3 -c \"\$0\"" \
        "ROBOTS = '${NAV_LOG_ROBOTS:-$FLEET_ROBOTS}'${NAV_WATCH}" > "$OUT/nav-$1.log" 2>&1 &
    NAV_PID=$!
}
fleet_down() {  # the container goes with --rm: wait until it is gone, or the next fleet finds the name taken
    [ -n "${POSES_PID:-}" ] && kill "$POSES_PID" 2>/dev/null; POSES_PID=
    [ -n "${NAV_PID:-}" ] && kill "$NAV_PID" 2>/dev/null; NAV_PID=
    [ -n "${CLOSE_PID:-}" ] && kill $CLOSE_PID 2>/dev/null; CLOSE_PID=
    docker logs cyberscape-fleet > "$OUT/fleet-$1.log" 2>&1; docker stop cyberscape-fleet >/dev/null 2>&1
    # every pick / put the backend asked for, with go_to.py's and pick.py's full results (pick_bridge.py record)
    grep -ao 'PICK_RESULT {.*' "$OUT/fleet-$1.log" | sed -e 's/^PICK_RESULT //' -e 's/\x1b\[[0-9;]*m//g' > "$OUT/pick-$1.jsonl"
    while docker ps -a --format '{{.Names}}' | grep -qx cyberscape-fleet; do sleep 2; done
}
start_services || exit 1
for case in ${CASES//,/ }; do
    for label in $ARMS; do
        case $label in
            M0_PLUS) args=(--configs M0_PLUS --planner-prompt compact) ;;
            LLM_COMPACT) args=(--configs M2_CYBERSCAPE_FULL --planner-prompt compact) ;;
            *) echo "unknown arm $label"; continue ;;
        esac
        echo "[gazebo-l] $case $label $(date +%T)"
        fleet_up "$case-$label" || { echo "  the fleet did not come up (fleet-$case-$label.txt)"; fleet_down "$case-$label"; continue; }
        poses_up "$case-$label"; nav_up "$case-$label"
        case $case in 
            # CLOSE_AT="x y size": the block somewhere else, e.g. on the way instead of on staging
            # GATES=1: instead, a fence with two gates that swing as husky1 comes (no-progress test, swing_gates.sh)
            LH_H26 | LH_H30) if [ "${GATES:-0}" = 1 ]; then swing_gates_after_picks "$case-$label" 1
                             else close_after_picks "$case-$label" 1 ${CLOSE_AT:-0.36 26.4 1.4}; fi ;;  # staging
            LH_H29) close_after_picks "$case-$label" 2 -0.66 2.3 0.9 ;;            # the aisle at A-037's spot
        esac
        # BLOCK_AT="x y size height": a block in any case once BLOCK_AFTER (1) boxes are on robots (Part C REROUTE)
        [ -n "${BLOCK_AT:-}" ] && close_after_picks "$case-$label" "${BLOCK_AFTER:-1}" $BLOCK_AT
        # BLOCK_AT2: a second block at the same time, on another robot's way (two robots stuck at once)
        [ -n "${BLOCK_AT2:-}" ] && close_after_picks "$case-$label-2" "${BLOCK_AFTER:-1}" $BLOCK_AT2 closed_place_2
        # PERSON_ANSWERS="maybe|yes": a person answers the robots' questions, one answer a question (Part E); needs
        # PERSON_QUESTION_S > 0, the seconds a question waits
        [ -n "${PERSON_ANSWERS:-}" ] && { in_backend env AUTH_API_KEY=test-person PERSON_ANSWERS="$PERSON_ANSWERS" \
            python3 "$ROOT/tests/lib/answer_person.py" > "$OUT/person-$case-$label.log" 2>&1 & CLOSE_PID="${CLOSE_PID:-} $!"; }
        # CAMERA_PICTURE_DIR: the front-camera pictures of drives that failed for good (tasks/obstacle_picture.py)
        in_backend env FLEET_SPECS_PATH="$FLEET_FILE" ROBOT_CARGO=1 NAV_KEEP_FREE_ROUTE=1 FIXED_BOXES_UNPICKABLE=1 BENCH_LOG_LEVEL=INFO ROSBRIDGE_WS_URL=ws://localhost:9090 \
            CAMERA_PICTURE_DIR="$OUT/camera-$case-$label" PERSON_QUESTION_S="${PERSON_QUESTION_S:-0}" \
            "${LLM_ENV[@]}" \
            python3 -m benchmarks.run_benchmark --mode gazebo --runs 1 --llm-timeout 240 \
            --execution-timeout "$EXEC_TIMEOUT" --scenarios "$case" --output "$OUT/$case-$label.json" "${args[@]}" \
            > "$OUT/$case-$label.log" 2>&1 || echo "  exit $? (see $case-$label.log)"
        grep -E "^1 " "$OUT/$case-$label.log" | tail -1
        fleet_down "$case-$label"
    done
done
stop_services
echo "[gazebo-l] done $(date +%T): $OUT"
