#!/usr/bin/env bash
# Launch Gazebo Classic + Husky (UR10e) + Nav2/RViz in Docker, then run a
# shelf pick-and-place sequence automatically.
#
# Usage:
#   ./Sim/gzScripts/runHuskyShelfDemo.sh [box_name] [pick_place] [drop_place]
#
# Defaults:
#   box_name   = box_A_004
#   pick_place = shelf_box_a_004
#   drop_place = shelf_box_a_010
#
# If a step fails, Gazebo and RViz keep running and you get a shell in the container
# to continue by hand. A failed pick or place is retried once after driving back to its shelf.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" &> /dev/null && pwd)"
BOX_NAME="${1:-box_A_004}"
PICK_PLACE="${2:-shelf_box_a_004}"
DROP_PLACE="${3:-shelf_box_a_010}"

mkdir -p "${SCRIPT_DIR}/../models" "${SCRIPT_DIR}/../worlds" "${SCRIPT_DIR}/../ros_ws/src"

if command -v xhost &> /dev/null; then
    echo "[INFO] Granting X11 local display permissions..."
    xhost +local:docker > /dev/null
fi

GPU_ARGS=()
if command -v nvidia-smi &> /dev/null && nvidia-smi &> /dev/null; then
    echo "[INFO] NVIDIA GPU detected; using --gpus all"
    GPU_ARGS+=(--gpus all --env="NVIDIA_DRIVER_CAPABILITIES=all")
elif [ -d /dev/dri ]; then
    echo "[WARNING] NVIDIA driver not active; falling back to /dev/dri"
    GPU_ARGS+=(--device /dev/dri:/dev/dri)
else
    echo "[WARNING] No GPU device found; running with software rendering"
fi

echo "[INFO] Starting Husky shelf pick-and-place demo:"
echo "       box        = ${BOX_NAME}"
echo "       pick_place = ${PICK_PLACE}"
echo "       drop_place = ${DROP_PLACE}"

docker run -it --rm \
    --net=host \
    --privileged \
    "${GPU_ARGS[@]}" \
    --env="DISPLAY=${DISPLAY}" \
    --env="QT_X11_NO_MITSHM=1" \
    --volume="/tmp/.X11-unix:/tmp/.X11-unix:rw" \
    --volume="${XAUTHORITY:-$HOME/.Xauthority}:/root/.Xauthority:rw" \
    --volume="${SCRIPT_DIR}/../models:/main/models:rw" \
    --volume="${SCRIPT_DIR}/../worlds:/main/worlds:rw" \
    --volume="${SCRIPT_DIR}/../ros_ws:/main/ros_ws:rw" \
    --env="HOST_UID=$(id -u)" \
    --env="HOST_GID=$(id -g)" \
    --env="BOX_NAME=${BOX_NAME}" \
    --env="PICK_PLACE=${PICK_PLACE}" \
    --env="DROP_PLACE=${DROP_PLACE}" \
    sotirusama/gzclassic:devvv \
    bash -c '
source /usr/share/gazebo/setup.sh
source /opt/ros/humble/setup.bash
source /opt/ros2_robots/install/setup.bash
export GAZEBO_MODEL_PATH="$GAZEBO_MODEL_PATH:/main/models"
export GAZEBO_RESOURCE_PATH="$GAZEBO_RESOURCE_PATH:/main/worlds"
export GAZEBO_PLUGIN_PATH="${GAZEBO_PLUGIN_PATH:-}:/main/ros_ws/install/warehouse_gui_fps/lib"

cd /main/ros_ws
colcon build --symlink-install || echo "[WARNING] colcon build failed; using the last successful build"
chown -hR "$HOST_UID:$HOST_GID" build install log 2>/dev/null || true
source /main/ros_ws/install/setup.bash
cd /main

# Stop the script at a failed step, but keep Gazebo and RViz running and give a shell to continue by hand.
fail() {
    echo "[ERROR] $1"
    echo "[INFO] Gazebo and RViz are still running. Continue from this shell; exit stops the container."
    exec bash -i
}

# Run a command; if it fails, drive back to the shelf and run it once more.
# pick.py answers NOT_REACHABLE when the robot stopped too far to the side of the box.
with_retry() {
    local place="$1"
    shift
    "$@" && return 0
    echo "[WARN] Failed; driving back to ${place} and trying once more"
    ros2 run warehouse_navigation go_to.py "${place}" && "$@"
}

echo "[1/5] Launching Gazebo + Husky (UR10e)..."
ros2 launch warehouse_husky husky.launch.py \
    world_path:=Our_Structured_Warehouse/Our_Structured_Warehouse.world \
    arm:=ur10e &

echo "[INFO] Waiting for /gazebo/model_states..."
until ros2 topic list 2>/dev/null | grep -qx "/gazebo/model_states"; do
    sleep 2
done
sleep 5

echo "[2/5] Launching Nav2 + RViz..."
ros2 launch warehouse_navigation navigation.launch.py &

echo "[INFO] Waiting for Nav2 navigate_to_pose action server..."
until ros2 action list 2>/dev/null | grep -q "navigate_to_pose"; do
    sleep 2
done
sleep 5

echo "[3/5] Driving to pick shelf: ${PICK_PLACE}"
ros2 run warehouse_navigation go_to.py "${PICK_PLACE}" || fail "driving to ${PICK_PLACE} failed"

echo "[4/5] Picking ${BOX_NAME}..."
with_retry "${PICK_PLACE}" ros2 run warehouse_gripper pick.py "${BOX_NAME}" || fail "picking ${BOX_NAME} failed"

echo "[5/5] Driving to drop shelf: ${DROP_PLACE} and placing ${BOX_NAME}..."
ros2 run warehouse_navigation go_to.py "${DROP_PLACE}" || fail "driving to ${DROP_PLACE} failed"
with_retry "${DROP_PLACE}" ros2 run warehouse_gripper pick.py "${BOX_NAME}" --place --onto-shelf || fail "placing ${BOX_NAME} failed"

echo "[DONE] Demo complete! Gazebo & RViz are still running. Press Ctrl+C or exit to stop."
exec bash -i
'
