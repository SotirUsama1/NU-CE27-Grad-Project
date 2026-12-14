#!/usr/bin/env bash
# Launch Gazebo Classic + Husky (UR10e) + MiR-250 (UR10e) + Jackal (UR3e) + Nav2/RViz.
# Husky and MiR pick a shelf box and place it on a different bay of the same aisle.
# Jackal still carries a light box to the shipping-dock conveyor.
#
# Usage:
#   ./Sim/gzScripts/runFleetConveyorDemo.sh
#   HEADLESS=1 SCENARIO=husky_walk ./Sim/gzScripts/runFleetConveyorDemo.sh
#   HEADLESS=1 SCENARIO=mir_walk   ./Sim/gzScripts/runFleetConveyorDemo.sh
#
# Mostly easy 2 kg dynamics; C-086/C-104 stay dynamic for proven UR10e MiR/Husky mid-shelf picks.
#   husky_walk  Husky A-004 -> A-129 (long easy), MiR C-086 -> C-090 (short proven)
#   mir_walk    Husky A-134 -> A-129 (short easy), MiR C-086 -> C-102 (longer C-aisle)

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

echo "[INFO] Starting fleet demo scenario=${SCENARIO:-husky_walk} (easy 2 kg shelf boxes)"

HEADLESS="${HEADLESS:-0}"
DOCKER_IT=(-it)
GZ_GUI=true
RVIZ=true
LOG_VOL=()
if [ "${HEADLESS}" = 1 ]; then
    DOCKER_IT=()
    GZ_GUI=false
    RVIZ=false
    mkdir -p /tmp/fleet_headless
    LOG_VOL=(--volume /tmp/fleet_headless:/tmp/out:rw)
    GPU_ARGS=()
fi

docker run "${DOCKER_IT[@]}" --rm \
    --name "${CONTAINER_NAME:-fleet_demo}" \
    --privileged \
    "${GPU_ARGS[@]}" \
    "${LOG_VOL[@]}" \
    --env="DISPLAY=${DISPLAY}" \
    --env="QT_X11_NO_MITSHM=1" \
    --env="GAZEBO_IP=127.0.0.1" \
    --env="HEADLESS=${HEADLESS}" \
    --env="GZ_GUI=${GZ_GUI}" \
    --env="RVIZ=${RVIZ}" \
    --env="SCENARIO=${SCENARIO:-husky_walk}" \
    --env="ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-0}" \
    --env="PYTHONUNBUFFERED=1" \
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
export GAZEBO_PLUGIN_PATH="${GAZEBO_PLUGIN_PATH:-}:/main/ros_ws/install/warehouse_gripper/lib:/main/ros_ws/install/warehouse_gui_fps/lib"

cd /main/ros_ws
colcon build --symlink-install || echo "[WARNING] colcon build failed; using the last successful build"
chown -hR "$HOST_UID:$HOST_GID" build install log 2>/dev/null || true
source /main/ros_ws/install/setup.bash
cd /main

wait_action() {
    local ns="$1"
    echo "[INFO] Waiting for /${ns}/navigate_to_pose..."
    local i=0
    until ros2 action list 2>/dev/null | grep -q "/${ns}/navigate_to_pose"; do
        i=$((i + 1))
        if [ "$i" -gt 90 ]; then
            echo "[ERROR] ${ns} navigate_to_pose never appeared"
            return 1
        fi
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

run_shelf_move() {
    local robot="$1" box="$2" pick_place="$3" drop_place="$4"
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
        ros2 run warehouse_navigation go_to.py --robot "${robot}" "${drop_place}" || return 1;
    }
    echo "[${robot}] Placing ${box} onto the shelf at ${drop_place}..."
    ros2 run warehouse_gripper pick.py --robot "${robot}" "${box}" --place --onto-shelf || {
        echo "[WARN][${robot}] Retrying shelf place..."
        ros2 run warehouse_navigation go_to.py --robot "${robot}" "${drop_place}" &&
        ros2 run warehouse_gripper pick.py --robot "${robot}" "${box}" --place --onto-shelf || return 1;
    }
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

# Hard-place a model in Gazebo (pose + zero twist). Keep this free of apostrophes (docker bash -c).
# Args: name x y qz qw
seat_robot() {
    local name="$1" x="$2" y="$3" qz="$4" qw="$5"
    ros2 service call /gazebo/set_entity_state gazebo_msgs/srv/SetEntityState \
      "{state: {name: ${name}, pose: {position: {x: ${x}, y: ${y}, z: 0.15}, orientation: {x: 0.0, y: 0.0, z: ${qz}, w: ${qw}}}, twist: {linear: {x: 0.0, y: 0.0, z: 0.0}, angular: {x: 0.0, y: 0.0, z: 0.0}}, reference_frame: world}}" \
      >/dev/null || true
}

SCENARIO="${SCENARIO:-husky_walk}"
# Original open-floor spawns (same as husky.launch defaults / committed fleet demo).
# Parallel = start missions together, not relocate robots into racks/bays.
H_BOX=box_A_004; H_PICK=shelf_box_a_004; H_DROP=shelf_box_a_129
M_BOX=box_C_086; M_PICK=shelf_box_c_086; M_DROP=shelf_box_c_090
HX=-1.5; HY=2.0; HYAW=0.0
MX=-1.5; MY=4.0; MYAW=0.0
JX=4.0; JY=7.5; JYAW=0.0
if [ "${SCENARIO}" = "mir_walk" ]; then
    H_BOX=box_A_134; H_PICK=shelf_box_a_134; H_DROP=shelf_box_a_129
    M_BOX=box_C_086; M_PICK=shelf_box_c_086; M_DROP=shelf_box_c_102
fi

echo "[1/4] Launching Gazebo + Husky (husky1, UR10e)..."
ros2 launch warehouse_husky husky.launch.py \
    world_path:=Our_Structured_Warehouse/Our_Structured_Warehouse.world \
    gui:=${GZ_GUI} namespace:=husky1 arm:=ur10e x:=${HX} y:=${HY} yaw:=${HYAW} &

until ros2 topic list 2>/dev/null | grep -qx "/gazebo/model_states"; do
    sleep 2
done
wait_arm husky1

if [ "${HEADLESS}" = 1 ]; then
    # Husky first from open floor; then spawn MiR at its pick bay (dock Nav2 leaves yaw wrong for pick.py).
    echo "[2/4] Headless: Husky Nav2 only..."
    ros2 launch warehouse_navigation navigation.launch.py \
        namespace:=husky1 robot_type:=husky \
        x:=${HX} y:=${HY} yaw:=${HYAW} rviz:=false &
    wait_action husky1
    sleep 3
    echo "[3/4] scenario=${SCENARIO} Husky ${H_BOX} -> ${H_DROP}"
    export PYTHONUNBUFFERED=1
    H=0; run_shelf_move husky1 "${H_BOX}" "${H_PICK}" "${H_DROP}" || H=1

    # Use +π not -π: ros2 launch treats yaw:=-3.14 as a CLI flag and drops the value (MiR faces 0).
    MPX=7.5; MPY=25.75; MPYAW=3.14
    if [ "${SCENARIO}" = "mir_walk" ]; then
        # For mir_walk the long MiR trip is C-086->C-102; spawn at C-086 bay.
        MPX=7.5; MPY=25.75; MPYAW=3.14
    fi
    echo "[4/4] Spawning MiR at pick bay for ${M_BOX} -> ${M_DROP}..."
    ros2 launch warehouse_mir mir.launch.py \
        gazebo:=false namespace:=mir1 arm:=ur10e x:=${MPX} y:=${MPY} yaw:=${MPYAW} &
    wait_arm mir1
    ros2 launch warehouse_navigation navigation.launch.py \
        namespace:=mir1 robot_type:=mir other_namespace:=husky1 \
        x:=${MPX} y:=${MPY} yaw:=${MPYAW} rviz:=false &
    wait_action mir1
    sleep 3
    M=0; run_shelf_move mir1 "${M_BOX}" "${M_PICK}" "${M_DROP}" || M=1
    J=0
    echo "[DONE] husky=$H mir=$M jackal=$J"
    if [ "$H" = 0 ] && [ "$M" = 0 ]; then
        echo "=== FLEET: PASS ==="
        echo PASS > /tmp/out/FINAL.txt
        exit 0
    fi
    echo "=== FLEET: FAIL H=$H M=$M J=$J ==="
    echo "FAIL H=$H M=$M J=$J" > /tmp/out/FINAL.txt
    exit 1
fi

# Pin husky if Gazebo kicks it during multi-spawn (same open-floor pose, not a new spawn).
seat_robot husky1 ${HX} ${HY} 0.0 1.0

echo "[2/4] Spawning MiR and Jackal on open floor (original poses)..."
ros2 launch warehouse_mir mir.launch.py \
    gazebo:=false namespace:=mir1 arm:=ur10e x:=${MX} y:=${MY} yaw:=${MYAW} &
wait_arm mir1
seat_robot mir1 ${MX} ${MY} 0.0 1.0
seat_robot husky1 ${HX} ${HY} 0.0 1.0
ros2 launch warehouse_jackal jackal.launch.py \
    gazebo:=false namespace:=jackal1 arm:=ur3e x:=${JX} y:=${JY} yaw:=${JYAW} &
wait_arm jackal1
seat_robot husky1 ${HX} ${HY} 0.0 1.0
seat_robot mir1 ${MX} ${MY} 0.0 1.0
seat_robot jackal1 ${JX} ${JY} 0.0 1.0
sleep 1

echo "[3/4] Nav2 + missions in parallel (each robot starts as soon as it is ready)..."
export PYTHONUNBUFFERED=1
# Husky: start mission immediately after its Nav2 is up — do not wait for MiR/Jackal.
ros2 launch warehouse_navigation navigation.launch.py \
    namespace:=husky1 robot_type:=husky other_namespace:=mir1 third_namespace:=jackal1 \
    x:=${HX} y:=${HY} yaw:=${HYAW} rviz:=${RVIZ} &
wait_action husky1
echo "[4/4] START husky ${H_BOX} -> ${H_DROP} (parallel)"
run_shelf_move husky1 "${H_BOX}" "${H_PICK}" "${H_DROP}" &
PID_HUSKY=$!

ros2 launch warehouse_navigation navigation.launch.py \
    namespace:=mir1 robot_type:=mir other_namespace:=husky1 third_namespace:=jackal1 \
    x:=${MX} y:=${MY} yaw:=${MYAW} rviz:=false &
wait_action mir1
echo "[4/4] START mir ${M_BOX} -> ${M_DROP} (parallel)"
run_shelf_move mir1 "${M_BOX}" "${M_PICK}" "${M_DROP}" &
PID_MIR=$!

ros2 launch warehouse_navigation navigation.launch.py \
    namespace:=jackal1 robot_type:=jackal other_namespace:=husky1 third_namespace:=mir1 \
    x:=${JX} y:=${JY} yaw:=${JYAW} rviz:=false &
wait_action jackal1
echo "[4/4] START jackal box_A_117 -> conveyor (parallel)"
run_mission jackal1 box_A_117 shelf_box_a_117 conveyor_south conveyor_lineup_2 &
PID_JACKAL=$!

H=0; wait "${PID_HUSKY}" || H=1
M=0; wait "${PID_MIR}" || M=1
J=0; wait "${PID_JACKAL}" || J=1
echo "[DONE] husky=$H mir=$M jackal=$J"
echo "[DONE] Fleet demo finished! Gazebo & RViz stay open. Press Ctrl+C or exit to stop."
exec bash -i
'
