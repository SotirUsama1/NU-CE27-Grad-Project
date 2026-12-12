#!/usr/bin/env bash
# C6 T023: the backend drives the Gazebo fleet end to end on S1, S5 and S6 (benchmarks/scenarios/gazebo_l.py:
# L_S1_1, L_EASY_SEQUENTIAL, L_S6_1; husky1 held in MAINTENANCE), with real PICK / PLACE (ROBOT_CARGO=1, the pick
# bridge). Two planners: M0_PLUS (rules: a right plan every time, so a failure is the robots' or the system's)
# and LLM_COMPACT (qwen2.5:7b-instruct on Ollama, JSON mode). Headless.
#
#   bash tests/run_gazebo_l.sh                 both planners
#   ARMS=LLM_COMPACT bash tests/run_gazebo_l.sh
# A fresh fleet per case and planner (tests/run_robots.sh build, ready, smoke; KEEP=1): Gazebo keeps no reset.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
. "$ROOT/tests/lib/services.sh"
OUT=${OUT:-$ROOT/tests/runs/$(date +%Y%m%d-%H%M%S)-gazebo-l}
ARMS=${ARMS:-M0_PLUS LLM_COMPACT}
CASES=${CASES:-L_S1_1,L_EASY_SEQUENTIAL,L_S6_1}
EXEC_TIMEOUT=${EXEC_TIMEOUT:-900}
mkdir -p "$OUT"
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-42}"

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
    # jackal1 ends the smoke drive at (-1.6, 3.0), on husky1's way out; send it to its own home (-5.5, 4.0) first
    docker exec cyberscape-fleet bash -c "$GO_TO --robot jackal1 home_jackal1" 2>&1 | grep '^{' | sed 's/^/jackal1 home: /' >> "$OUT/fleet-$1.txt"
    for try in 1 2 3; do
        docker exec cyberscape-fleet bash -c "$GO_TO --robot husky1 packing_station_1" 2>&1 | grep '^{' >> "$OUT/fleet-$1.txt"
        tail -1 "$OUT/fleet-$1.txt" | grep -q '"place": "packing_station_1".*"success": true\|"success": true.*"place": "packing_station_1"' && return 0
        echo "parking husky1: try $try failed" >> "$OUT/fleet-$1.txt"
    done
    return 1
}
fleet_down() {  # the container goes with --rm: wait until it is gone, or the next fleet finds the name taken
    docker logs cyberscape-fleet > "$OUT/fleet-$1.log" 2>&1; docker stop cyberscape-fleet >/dev/null 2>&1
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
        in_backend env ROBOT_CARGO=1 ROSBRIDGE_WS_URL=ws://localhost:9090 OPENAI_BASE_URL=http://127.0.0.1:11434/v1 \
            OPENAI_MODEL=qwen2.5:7b-instruct OPENAI_API_KEY=ollama OPENAI_JSON_MODE=1 \
            python3 -m benchmarks.run_benchmark --mode gazebo --runs 1 --llm-timeout 240 \
            --execution-timeout "$EXEC_TIMEOUT" --scenarios "$case" --output "$OUT/$case-$label.json" "${args[@]}" \
            > "$OUT/$case-$label.log" 2>&1 || echo "  exit $? (see $case-$label.log)"
        grep -E "^1 " "$OUT/$case-$label.log" | tail -1
        fleet_down "$case-$label"
    done
done
stop_services
echo "[gazebo-l] done $(date +%T): $OUT"
