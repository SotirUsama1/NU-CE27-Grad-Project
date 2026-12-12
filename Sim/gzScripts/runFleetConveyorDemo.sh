#!/usr/bin/env bash
# Launch Gazebo Classic + Husky (UR10e) + MiR-250 (UR10e) + Jackal (UR5e) + Nav2/RViz,
# then run all three robots together in Zone A to pick boxes and carry them to the
# shipping dock conveyor.
#
# Usage:
#   ./Sim/gzScripts/runFleetConveyorDemo.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" &> /dev/null && pwd)"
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

echo "[INFO] Starting 3-robot fleet demo (Husky UR10e + MiR UR10e + Jackal UR3e) -> Zone A -> Shipping Dock"

docker run -it --rm \
    --privileged \
    "${GPU_ARGS[@]}" \
    --env="DISPLAY=${DISPLAY}" \
    --env="QT_X11_NO_MITSHM=1" \
    --env="GAZEBO_IP=127.0.0.1" \
    --volume="/tmp/.X11-unix:/tmp/.X11-unix:rw" \
    --volume="${XAUTHORITY:-$HOME/.Xauthority}:/root/.Xauthority:rw" \
    --volume="${SCRIPT_DIR}/../models:/main/models:rw" \
    --volume="${SCRIPT_DIR}/../worlds:/main/worlds:rw" \
    --volume="${SCRIPT_DIR}/../ros_ws:/main/ros_ws:rw" \
    --env="HOST_UID=$(id -u)" \
    --env="HOST_GID=$(id -g)" \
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

wait_action() {
    local ns="$1"
    echo "[INFO] Waiting for /${ns}/navigate_to_pose..."
    until ros2 action list 2>/dev/null | grep -q "/${ns}/navigate_to_pose"; do
        sleep 2
    done
}

run_mission() {
    local robot="$1" box="$2" pick_place="$3" drop_place="$4" park_place="$5"
    echo "[${robot}] Driving to ${pick_place}..."
    ros2 run warehouse_navigation go_to.py --robot "${robot}" "${pick_place}" || {
        echo "[WARN][${robot}] Failed driving to ${pick_place}"; return 1;
    }
    echo "[${robot}] Picking ${box}..."
    ros2 run warehouse_gripper pick.py --robot "${robot}" "${box}" || {
        echo "[WARN][${robot}] Retrying pick after re-driving to ${pick_place}..."
        ros2 run warehouse_navigation go_to.py --robot "${robot}" "${pick_place}" &&
        ros2 run warehouse_gripper pick.py --robot "${robot}" "${box}" || return 1;
    }
    echo "[${robot}] Carrying ${box} to ${drop_place}..."
    ros2 run warehouse_navigation go_to.py --robot "${robot}" "${drop_place}" || {
        echo "[WARN][${robot}] Retrying drive to ${drop_place}..."
        sleep 3
        ros2 run warehouse_navigation go_to.py --robot "${robot}" "${drop_place}" || {
            echo "[WARN][${robot}] Failed driving to ${drop_place}"; return 1;
        }
    }
    echo "[${robot}] Placing ${box} on conveyor at ${drop_place}..."
    ros2 run warehouse_gripper pick.py --robot "${robot}" "${box}" --place --on-conveyor || return 1
    if [ -n "${park_place}" ]; then
        echo "[${robot}] Lining up at ${park_place}..."
        ros2 run warehouse_navigation go_to.py --robot "${robot}" "${park_place}" || {
            echo "[WARN][${robot}] Retrying lineup to ${park_place}..."
            sleep 3
            ros2 run warehouse_navigation go_to.py --robot "${robot}" "${park_place}" || return 1;
        }
    fi
    echo "[${robot}] Mission complete!"
}

wait_arm() {
    local ns="$1"
    echo "[INFO] Waiting for /${ns}/arm_controller/follow_joint_trajectory..."
    until ros2 action list 2>/dev/null | grep -qx "/${ns}/arm_controller/follow_joint_trajectory"; do
        sleep 1
    done
    sleep 2
    # Wait until the initial arm_pose.py fold finishes so gazebo_ros2_control is idle before spawning the next robot
    for _ in $(seq 1 60); do
        pgrep -f "arm_pose.py.*--robot ${ns}" >/dev/null 2>&1 || break
        sleep 1
    done
    sleep 2
}

echo "[1/4] Launching Gazebo + Husky (husky1, UR10e)..."
ros2 launch warehouse_husky husky.launch.py \
    world_path:=Our_Structured_Warehouse/Our_Structured_Warehouse.world \
    gui:=true namespace:=husky1 arm:=ur10e x:=-1.5 y:=2.0 yaw:=0.0 &

until ros2 topic list 2>/dev/null | grep -qx "/gazebo/model_states"; do
    sleep 2
done
wait_arm husky1

echo "[2/4] Spawning MiR-250 (mir1, UR10e) and Jackal (jackal1, UR3e)..."
ros2 launch warehouse_mir mir.launch.py \
    gazebo:=false namespace:=mir1 arm:=ur10e x:=-1.5 y:=4.0 yaw:=0.0 &
wait_arm mir1
ros2 launch warehouse_jackal jackal.launch.py \
    gazebo:=false namespace:=jackal1 arm:=ur3e x:=4.0 y:=7.5 yaw:=0.0 &
wait_arm jackal1
sleep 2

echo "[3/4] Launching Nav2 + Fleet Coordination (other_robots + traffic_guard) for all 3 robots..."
ros2 launch warehouse_navigation navigation.launch.py \
    namespace:=husky1 robot_type:=husky other_namespace:=mir1 third_namespace:=jackal1 \
    x:=-1.5 y:=2.0 yaw:=0.0 rviz:=true &
ros2 launch warehouse_navigation navigation.launch.py \
    namespace:=mir1 robot_type:=mir other_namespace:=husky1 third_namespace:=jackal1 \
    x:=-1.5 y:=4.0 yaw:=0.0 rviz:=false &
ros2 launch warehouse_navigation navigation.launch.py \
    namespace:=jackal1 robot_type:=jackal other_namespace:=husky1 third_namespace:=mir1 \
    x:=4.0 y:=7.5 yaw:=0.0 rviz:=false &

wait_action husky1
wait_action mir1
wait_action jackal1
sleep 5

echo "[4/4] Running all 3 robots in parallel (8kg mid/top shelves + 2kg bottom shelf -> Shipping Dock Conveyor -> Lineup)..."
run_mission husky1  box_C_104 shelf_box_c_104 conveyor_west  conveyor_lineup_1 &
PID_HUSKY=$!
sleep 3
run_mission mir1    box_C_086 shelf_box_c_086 conveyor_east  conveyor_lineup_3 &
PID_MIR=$!
sleep 3
run_mission jackal1 box_A_117 shelf_box_a_117 conveyor_south conveyor_lineup_2 &
PID_JACKAL=$!

wait "${PID_HUSKY}" || echo "[WARN] husky1 mission ended with an error"
wait "${PID_MIR}"   || echo "[WARN] mir1 mission ended with an error"
wait "${PID_JACKAL}" || echo "[WARN] jackal1 mission ended with an error"

echo "[DONE] Fleet demo finished! Gazebo & RViz stay open. Press Ctrl+C or exit to stop."
exec bash -i
'
