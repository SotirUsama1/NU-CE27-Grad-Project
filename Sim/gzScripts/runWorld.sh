#!/usr/bin/env bash
# Open a Gazebo Classic world with no robots or demo running.
#
# Usage:
#   ./Sim/gzScripts/runWorld.sh [world_path_relative_to_Sim/worlds]
#
# Default:
#   Our_Structured_Warehouse/Our_Structured_Warehouse.world

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" &> /dev/null && pwd)"
WORLD="${1:-Our_Structured_Warehouse/Our_Structured_Warehouse.world}"

mkdir -p "${SCRIPT_DIR}/../models" "${SCRIPT_DIR}/../worlds"

if command -v xhost &> /dev/null; then
    xhost +local:docker > /dev/null
fi

GPU_ARGS=()
if command -v nvidia-smi &> /dev/null && nvidia-smi &> /dev/null; then
    GPU_ARGS+=(--gpus all --env="NVIDIA_DRIVER_CAPABILITIES=all")
elif [ -d /dev/dri ]; then
    GPU_ARGS+=(--device /dev/dri:/dev/dri)
fi

echo "[INFO] Opening world: ${WORLD}"

docker run -it --rm \
    --privileged \
    "${GPU_ARGS[@]}" \
    --env="DISPLAY=${DISPLAY}" \
    --env="QT_X11_NO_MITSHM=1" \
    --env="GAZEBO_IP=127.0.0.1" \
    --env="WORLD=${WORLD}" \
    --env="HOST_UID=$(id -u)" \
    --env="HOST_GID=$(id -g)" \
    --volume="/tmp/.X11-unix:/tmp/.X11-unix:rw" \
    --volume="${XAUTHORITY:-$HOME/.Xauthority}:/root/.Xauthority:rw" \
    --volume="${SCRIPT_DIR}/../models:/main/models:rw" \
    --volume="${SCRIPT_DIR}/../worlds:/main/worlds:rw" \
    --volume="${SCRIPT_DIR}/../ros_ws:/main/ros_ws:rw" \
    sotirusama/gzclassic:devvv \
    bash -c '
source /usr/share/gazebo/setup.sh
source /opt/ros/humble/setup.bash
export GAZEBO_MODEL_PATH="$GAZEBO_MODEL_PATH:/main/models"
export GAZEBO_RESOURCE_PATH="$GAZEBO_RESOURCE_PATH:/main/worlds"

if [ ! -f /main/ros_ws/install/warehouse_gui_fps/lib/libwarehouse_gui_fps.so ] || \
   [ /main/ros_ws/src/warehouse_gui_fps/src/SetRenderRatePlugin.cc -nt /main/ros_ws/install/warehouse_gui_fps/lib/libwarehouse_gui_fps.so ]; then
    echo "[INFO] Building warehouse_gui_fps plugin (400 FPS cap + shadow fix)..."
    (cd /main/ros_ws && colcon build --packages-select warehouse_gui_fps)
    chown -hR "$HOST_UID:$HOST_GID" /main/ros_ws/build /main/ros_ws/install /main/ros_ws/log 2>/dev/null || true
fi
export GAZEBO_PLUGIN_PATH="${GAZEBO_PLUGIN_PATH:-}:/main/ros_ws/install/warehouse_gui_fps/lib"

gzserver --verbose "/main/worlds/${WORLD}" &
SERVER_PID=$!
trap "kill ${SERVER_PID} 2>/dev/null || true" EXIT

sleep 5
gzclient --verbose
'
