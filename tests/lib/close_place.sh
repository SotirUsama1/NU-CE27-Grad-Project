# Closes a place in Gazebo for real: once <n> boxes are on robots and no robot is within 4 m of (x, y), a block <size>
# m wide and 1.4 m high appears there. The robots' lidars see it and Nav2 finds no path. Source it; needs OUT.
# close_after_picks <run name> <n> <x> <y> <size> [height, 1.4 m; 0.25 m is under husky1's lidar, Part C] [model name]; CLOSE_PID is
# its process, its log is $OUT/close-<run name>.log.
CLOSE_PY='
import math, sys, rclpy
from gazebo_msgs.msg import ModelStates
from gazebo_msgs.srv import SpawnEntity
x, y, size, high = map(float, sys.argv[1:5])
name = sys.argv[5] if len(sys.argv) > 5 else "closed_place"
shape = f"<geometry><box><size>{size} {size} {high}</size></box></geometry>"
xml = (f"<sdf version=\"1.6\"><model name=\"{name}\"><static>true</static><link name=\"l\"><collision name=\"c\">"
       f"{shape}</collision><visual name=\"v\">{shape}</visual></link></model></sdf>")
rclpy.init(); node = rclpy.create_node("close_place"); seen = {}
node.create_subscription(ModelStates, "/gazebo/model_states", lambda m: seen.update(m=m), 1)
client = node.create_client(SpawnEntity, "/spawn_entity"); client.wait_for_service(timeout_sec=30)
def near():
    m = seen.pop("m", None)
    if m is None:
        return True
    at = {n: p.position for n, p in zip(m.name, m.pose)}
    return any(math.hypot(at[r].x - x, at[r].y - y) < 4.0 for r in ("husky1", "mir1", "jackal1", "mir2") if r in at)
while near():
    rclpy.spin_once(node, timeout_sec=1.0)
request = SpawnEntity.Request(name=name, xml=xml)
p = request.initial_pose.position
p.x, p.y, p.z = x, y, high / 2
future = client.call_async(request); rclpy.spin_until_future_complete(node, future, timeout_sec=60)
print(future.result())
'
close_after_picks() {
    (
        until [ "$(docker logs cyberscape-fleet 2>&1 | grep -a 'PICK_RESULT {' | grep -c '"status": "CARRYING"')" -ge "$2" ]; do
            docker ps --format '{{.Names}}' | grep -qx cyberscape-fleet || exit 0
            sleep 2
        done
        echo "$(date +%T) $2 box(es) on robots: closing ($3, $4) when no robot is near it"
        docker exec cyberscape-fleet bash -c 'source /opt/ros/humble/setup.bash; python3 -c "$0" "$@"' "$CLOSE_PY" "$3" "$4" "$5" "${6:-1.4}" "${7:-closed_place}"
        echo "$(date +%T) closed"
    ) > "$OUT/close-$1.log" 2>&1 &
    CLOSE_PID="${CLOSE_PID:-} $!"  # a second block (BLOCK_AT2) adds its process
}
