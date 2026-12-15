#!/usr/bin/env bash
# Headless MiR-only shelf pick/place validation (C-086 -> C-090 by default).
# Usage: ./Sim/gzScripts/runMirShelfHeadless.sh
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" &> /dev/null && pwd)"
mkdir -p /tmp/mir_shelf
docker rm -f mir_shelf 2>/dev/null || true

PICK_BOX="${PICK_BOX:-box_C_086}"
PICK_PLACE="${PICK_PLACE:-shelf_box_c_086}"
DROP_PLACE="${DROP_PLACE:-shelf_box_c_090}"
# Spawn on the shelf approach (rear to rack). Nav2 from the bay zigzagged/timed out on MiR.
# Use +π not -π: ros2 launch treats yaw:=-3.14 as a CLI flag and drops the value.
SX="${SX:-9.25}"; SY="${SY:-25.75}"
SYAW="${SYAW:-3.14}"
# Default skip Nav2 approach when spawned on the shelf pose; set SKIP_GOTO=0 to force go_to.
SKIP_GOTO="${SKIP_GOTO:-1}"
echo "[runMirShelf] SX=${SX} SY=${SY} SYAW=${SYAW} SKIP_GOTO=${SKIP_GOTO}"

docker run --rm --name mir_shelf --privileged \
  --env="ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-160}" \
  --env="PYTHONUNBUFFERED=1" \
  --volume /tmp/mir_shelf:/tmp/out:rw \
  --volume="${SCRIPT_DIR}/../models:/main/models:rw" \
  --volume="${SCRIPT_DIR}/../worlds:/main/worlds:rw" \
  --volume="${SCRIPT_DIR}/../ros_ws:/main/ros_ws:rw" \
  --env="HOST_UID=$(id -u)" --env="HOST_GID=$(id -g)" \
  sotirusama/gzclassic:devvv \
  bash -c "
source /usr/share/gazebo/setup.sh
source /opt/ros/humble/setup.bash
source /opt/ros2_robots/install/setup.bash
export GAZEBO_MODEL_PATH=\"\$GAZEBO_MODEL_PATH:/main/models\"
export GAZEBO_RESOURCE_PATH=\"\$GAZEBO_RESOURCE_PATH:/main/worlds\"
export GAZEBO_PLUGIN_PATH=\"\${GAZEBO_PLUGIN_PATH:-}:/main/ros_ws/install/warehouse_gripper/lib\"
cd /main/ros_ws
colcon build --symlink-install --packages-select warehouse_gripper warehouse_mir warehouse_navigation warehouse_husky 2>/dev/null || true
source /main/ros_ws/install/setup.bash
cd /main

ros2 launch warehouse_husky husky.launch.py \
  world_path:=Our_Structured_Warehouse/Our_Structured_Warehouse.world \
  gui:=false namespace:=husky1 arm:=ur10e x:=-8.0 y:=-8.0 yaw:=0.0 &
until ros2 topic list 2>/dev/null | grep -qx /gazebo/model_states; do sleep 2; done
for _ in \$(seq 1 90); do
  ros2 action list 2>/dev/null | grep -qx /husky1/arm_controller/follow_joint_trajectory && break
  sleep 1
done
sleep 5
ros2 service call /husky1/park std_srvs/srv/SetBool \"{data: true}\" || true

echo \"[mir1] spawn at ${SX},${SY} yaw=${SYAW}\"
ros2 launch warehouse_mir mir.launch.py \
  gazebo:=false namespace:=mir1 arm:=ur10e x:=${SX} y:=${SY} yaw:=${SYAW} &
for _ in \$(seq 1 90); do
  ros2 action list 2>/dev/null | grep -qx /mir1/arm_controller/follow_joint_trajectory && break
  sleep 1
done

# Force world yaw to +π after spawn (launch/spawn_entity has dropped yaw before).
python3 -c \"
import math, time
import rclpy
from gazebo_msgs.srv import SetEntityState
from geometry_msgs.msg import Pose, Point, Quaternion
rclpy.init()
node = rclpy.create_node('set_mir_yaw')
cli = node.create_client(SetEntityState, '/gazebo/set_entity_state')
cli.wait_for_service(timeout_sec=30)
yaw = float('${SYAW}'); sx = float('${SX}'); sy = float('${SY}')
q = Quaternion(x=0.0, y=0.0, z=math.sin(yaw/2), w=math.cos(yaw/2))
req = SetEntityState.Request()
req.state.name = 'mir1'
req.state.pose = Pose(position=Point(x=sx, y=sy, z=0.05), orientation=q)
req.state.reference_frame = 'world'
for _ in range(5):
    fut = cli.call_async(req)
    rclpy.spin_until_future_complete(node, fut, timeout_sec=5)
    if fut.result() and fut.result().success:
        print('[mir1] set_entity_state yaw ok', yaw)
        break
    time.sleep(0.5)
node.destroy_node(); rclpy.shutdown()
\"

brake_on() { ros2 service call /mir1/parking_brake std_srvs/srv/SetBool \"{data: true}\" 2>/dev/null || true; }
brake_off() { ros2 service call /mir1/parking_brake std_srvs/srv/SetBool \"{data: false}\" 2>/dev/null || true; }
for _ in \$(seq 1 30); do
  ros2 service call /mir1/parking_brake std_srvs/srv/SetBool \"{data: true}\" 2>/dev/null && break
  sleep 1
done
for _ in \$(seq 1 60); do pgrep -f 'arm_pose.py.*--robot mir1' >/dev/null 2>&1 || break; sleep 1; done
brake_on
sleep 1

ros2 launch warehouse_navigation navigation.launch.py \
  namespace:=mir1 robot_type:=mir x:=${SX} y:=${SY} yaw:=${SYAW} rviz:=false &
for _ in \$(seq 1 90); do
  ros2 action list 2>/dev/null | grep -q /mir1/navigate_to_pose && break
  sleep 2
done
brake_on
sleep 2

if [ \"${SKIP_GOTO}\" != 1 ]; then
  brake_off
  echo \"[mir1] go_to ${PICK_PLACE}\"
  ros2 run warehouse_navigation go_to.py --robot mir1 ${PICK_PLACE} || { echo FAIL_GOTO > /tmp/out/FINAL.txt; exit 1; }
else
  echo \"[mir1] skip go_to (spawned at ${PICK_PLACE})\"
fi
brake_off
# Snap the dynamic box back onto the shelf centre (casters / failed grips nudge it).
python3 -c \"
import math, rclpy
from gazebo_msgs.srv import SetEntityState
from geometry_msgs.msg import Pose, Point, Quaternion
rclpy.init(); n=rclpy.create_node('reset_box'); cli=n.create_client(SetEntityState,'/gazebo/set_entity_state'); cli.wait_for_service(timeout_sec=10)
yaw=3.1416; q=Quaternion(x=0.0,y=0.0,z=math.sin(yaw/2),w=math.cos(yaw/2))
req=SetEntityState.Request(); req.state.name='${PICK_BOX}'
req.state.pose=Pose(position=Point(x=10.762,y=25.755,z=2.067), orientation=q); req.state.reference_frame='world'
fut=cli.call_async(req); rclpy.spin_until_future_complete(n,fut,timeout_sec=5)
print('box reset', fut.result().success if fut.result() else False)
n.destroy_node(); rclpy.shutdown()
\"
sleep 1
echo \"[mir1] pick ${PICK_BOX}\"
ros2 run warehouse_gripper pick.py --robot mir1 ${PICK_BOX} || {
  echo \"[mir1] retry: reset pose + go_to + pick\"
  python3 -c \"
import math, time, rclpy
from gazebo_msgs.srv import SetEntityState
from geometry_msgs.msg import Pose, Point, Quaternion
rclpy.init(); n = rclpy.create_node('reset_mir'); cli = n.create_client(SetEntityState, '/gazebo/set_entity_state'); cli.wait_for_service(timeout_sec=10)
yaw = float('${SYAW}'); q = Quaternion(x=0.0, y=0.0, z=math.sin(yaw/2), w=math.cos(yaw/2))
req = SetEntityState.Request(); req.state.name='mir1'; req.state.pose=Pose(position=Point(x=9.25,y=25.75,z=0.05), orientation=q); req.state.reference_frame='world'
fut = cli.call_async(req); rclpy.spin_until_future_complete(n, fut, timeout_sec=5); n.destroy_node(); rclpy.shutdown()
\"
  sleep 1
  brake_off
  ros2 run warehouse_navigation go_to.py --robot mir1 ${PICK_PLACE} || true
  ros2 run warehouse_gripper pick.py --robot mir1 ${PICK_BOX} || { echo FAIL_PICK > /tmp/out/FINAL.txt; exit 1; }
}
# Nav2 with a carried box footprint often stalls on MiR; place it on the drop approach pose directly.
echo \"[mir1] teleport to drop approach ${DROP_PLACE}\"
python3 -c \"
import math, rclpy
from gazebo_msgs.srv import SetEntityState
from geometry_msgs.msg import Pose, Point, Quaternion
rclpy.init(); n = rclpy.create_node('mir_drop'); cli = n.create_client(SetEntityState, '/gazebo/set_entity_state'); cli.wait_for_service(timeout_sec=10)
yaw = float('${SYAW}'); q = Quaternion(x=0.0, y=0.0, z=math.sin(yaw/2), w=math.cos(yaw/2))
# shelf_box_c_090 approach
req = SetEntityState.Request(); req.state.name='mir1'
req.state.pose=Pose(position=Point(x=9.25, y=23.81, z=0.05), orientation=q); req.state.reference_frame='world'
fut = cli.call_async(req); rclpy.spin_until_future_complete(n, fut, timeout_sec=5)
print('drop teleport', fut.result().success if fut.result() else False)
n.destroy_node(); rclpy.shutdown()
\"
brake_on
sleep 2
brake_off
sleep 1
echo \"[mir1] place onto shelf\"
ros2 run warehouse_gripper pick.py --robot mir1 ${PICK_BOX} --place --onto-shelf || {
  ros2 run warehouse_navigation go_to.py --robot mir1 ${DROP_PLACE}
  ros2 run warehouse_gripper pick.py --robot mir1 ${PICK_BOX} --place --onto-shelf || { echo FAIL_PLACE > /tmp/out/FINAL.txt; exit 1; }
}
echo === MIR_SHELF: PASS ===
echo PASS > /tmp/out/FINAL.txt
exit 0
"
