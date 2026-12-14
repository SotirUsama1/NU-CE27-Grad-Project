#!/usr/bin/env bash
# Headless check: MiR park (no slide) + Husky/MiR pick and put the box back on the same shelf.
# Success: === VERIFY: PASS ===
# Usage: ./Sim/gzScripts/runShelfVerify.sh
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" &> /dev/null && pwd)"
LOGDIR="${LOGDIR:-/tmp/shelf_verify}"
mkdir -p "${LOGDIR}"
NAME="${CONTAINER_NAME:-shelf_verify}"
docker kill "${NAME}" 2>/dev/null || true
sleep 1

docker run --rm --name "${NAME}" \
  -e ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-122}" \
  -e GAZEBO_IP=127.0.0.1 \
  -v "${SCRIPT_DIR}/../models:/main/models:rw" \
  -v "${SCRIPT_DIR}/../worlds:/main/worlds:rw" \
  -v "${SCRIPT_DIR}/../ros_ws:/main/ros_ws:rw" \
  -v "${LOGDIR}:/tmp/out:rw" \
  sotirusama/gzclassic:devvv \
  bash -c '
set -eo pipefail
OUT=/tmp/out
source /usr/share/gazebo/setup.sh
source /opt/ros/humble/setup.bash
source /opt/ros2_robots/install/setup.bash
export GAZEBO_MODEL_PATH="${GAZEBO_MODEL_PATH:-}:/main/models"
export GAZEBO_RESOURCE_PATH="${GAZEBO_RESOURCE_PATH:-}:/main/worlds"
export GAZEBO_PLUGIN_PATH="${GAZEBO_PLUGIN_PATH:-}:/main/ros_ws/install/warehouse_gripper/lib"
cd /main/ros_ws
colcon build --symlink-install --packages-select warehouse_gripper warehouse_husky warehouse_navigation warehouse_mir >"$OUT/build.log" 2>&1
source /main/ros_ws/install/setup.bash
grep -E "Finished|Failed" "$OUT/build.log" || true

ros2 launch warehouse_husky husky.launch.py \
  world_path:=Our_Structured_Warehouse/Our_Structured_Warehouse.world \
  gui:=false physics_hz:=250 namespace:=husky1 arm:=ur10e x:=7.5 y:=14.06 yaw:=-3.14 >"$OUT/gz.log" 2>&1 &
until ros2 topic list 2>/dev/null | grep -qx "/gazebo/model_states"; do sleep 1; done
for _ in $(seq 1 60); do
  ros2 action list 2>/dev/null | grep -qx "/husky1/arm_controller/follow_joint_trajectory" && break
  sleep 1
done
for _ in $(seq 1 30); do pgrep -f "arm_pose.py.*--robot husky1" >/dev/null 2>&1 || break; sleep 1; done

ros2 launch warehouse_mir mir.launch.py \
  gazebo:=false namespace:=mir1 arm:=ur10e x:=7.5 y:=25.75 yaw:=-3.14 >"$OUT/mir.log" 2>&1 &
for _ in $(seq 1 60); do
  ros2 action list 2>/dev/null | grep -qx "/mir1/arm_controller/follow_joint_trajectory" && break
  sleep 1
done
for _ in $(seq 1 30); do pgrep -f "arm_pose.py.*--robot mir1" >/dev/null 2>&1 || break; sleep 1; done

ros2 launch warehouse_navigation navigation.launch.py \
  namespace:=husky1 robot_type:=husky other_namespace:=mir1 \
  x:=7.5 y:=14.06 yaw:=-3.14 rviz:=false >"$OUT/nav_h.log" 2>&1 &
ros2 launch warehouse_navigation navigation.launch.py \
  namespace:=mir1 robot_type:=mir other_namespace:=husky1 \
  x:=7.5 y:=25.75 yaw:=-3.14 rviz:=false >"$OUT/nav_m.log" 2>&1 &
for _ in $(seq 1 90); do
  ros2 action list 2>/dev/null | grep -q "/husky1/navigate_to_pose" && \
  ros2 action list 2>/dev/null | grep -q "/mir1/navigate_to_pose" && break
  sleep 1
done
sleep 5
echo "[READY]" | tee "$OUT/progress.log"

pose_xy() {
  local ns="$1"
  python3 - <<PY
import rclpy
from gazebo_msgs.msg import ModelStates
rclpy.init()
n=rclpy.create_node("pose_read")
pose=[None]
def cb(m):
  if "$ns" in m.name:
    i=m.name.index("$ns")
    pose[0]=(m.pose[i].position.x, m.pose[i].position.y)
n.create_subscription(ModelStates,"/gazebo/model_states",cb,10)
for _ in range(50):
  rclpy.spin_once(n,timeout_sec=0.2)
  if pose[0]: break
print(f"{pose[0][0]:.4f} {pose[0][1]:.4f}" if pose[0] else "NONE")
n.destroy_node(); rclpy.shutdown()
PY
}

{
  echo "=== MIR SLIDE CHECK ==="
  ros2 service call /mir1/park std_srvs/srv/SetBool "{data: true}" || true
  sleep 2
  P0=$(pose_xy mir1)
  echo "mir start $P0"
  sleep 20
  P1=$(pose_xy mir1)
  echo "mir after20s $P1"
  python3 - <<PY
p0="$P0".split(); p1="$P1".split()
if p0[0]=="NONE" or p1[0]=="NONE":
  print("MIR_SLIDE=FAIL no_pose"); raise SystemExit(1)
import math
d=math.hypot(float(p1[0])-float(p0[0]), float(p1[1])-float(p0[1]))
print(f"MIR_SLIDE_M={d:.4f}")
print("MIR_SLIDE=PASS" if d < 0.05 else "MIR_SLIDE=FAIL")
raise SystemExit(0 if d < 0.05 else 1)
PY
  MIR_RC=$?

  echo "=== HUSKY C-104 -> C-102 BAY ==="
  H_RC=1
  ros2 run warehouse_navigation go_to.py --robot husky1 shelf_box_c_104 || true
  if ros2 run warehouse_gripper pick.py --robot husky1 box_C_104; then
    ros2 run warehouse_navigation go_to.py --robot husky1 shelf_box_c_102 || true
    if ros2 run warehouse_gripper pick.py --robot husky1 box_C_104 --place --onto-shelf; then H_RC=0; fi
  fi

  echo "=== MIR C-086 -> C-090 BAY ==="
  M_RC=1
  ros2 run warehouse_navigation go_to.py --robot mir1 shelf_box_c_086 || true
  if ros2 run warehouse_gripper pick.py --robot mir1 box_C_086; then
    ros2 run warehouse_navigation go_to.py --robot mir1 shelf_box_c_090 || true
    if ros2 run warehouse_gripper pick.py --robot mir1 box_C_086 --place --onto-shelf; then M_RC=0; fi
  fi

  echo "HUSKY_RC=$H_RC MIR_PLACE_RC=$M_RC MIR_SLIDE_RC=$MIR_RC"
  if [ "$H_RC" = 0 ] && [ "$M_RC" = 0 ] && [ "$MIR_RC" = 0 ]; then
    echo "=== VERIFY: PASS ==="
    echo PASS > "$OUT/FINAL.txt"
    exit 0
  fi
  echo "=== VERIFY: FAIL ==="
  echo "FAIL H=$H_RC Mplace=$M_RC Mslide=$MIR_RC" > "$OUT/FINAL.txt"
  exit 1
} 2>&1 | tee "$OUT/mission.log"
'
echo "Log: ${LOGDIR}/mission.log  Final: ${LOGDIR}/FINAL.txt"
chmod +x "${SCRIPT_DIR}/runShelfVerify.sh"
