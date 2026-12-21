# Test fixture for the no-progress check (backend/src/tasks/drive_progress.py): a robot keeps driving but never gets
# closer to its goal. Once <n> boxes are on robots, a fence closes the open floor in front of staging from the south
# (y 22.9, the west wall to the east wall) with two gates: west (x 1.5, 3.75 m from staging) and east (x 7.5).
# One gate is shut at a time. When husky1 comes within NEAR_M (2.5 m) of the open gate, from the south, that gate
# shuts and the other opens, so husky1 drives back and forth between them and stays more than 3 m
# from staging (route_losses.py only looks within 3 m). After each swing both costmaps are cleared, as a robot that
# saw the other gate open would; otherwise the old mark of the reopened gate leaves Nav2 no path. The way east at
# y 21 (zone C) stays open. Source it; needs OUT.
# swing_gates_after_picks <run name> <n>; CLOSE_PID is its process, its log is $OUT/close-<run name>.log.
GATES_PY='
import math, sys, time, rclpy
from gazebo_msgs.msg import ModelStates
from gazebo_msgs.srv import DeleteEntity, SpawnEntity
from nav2_msgs.srv import ClearEntireCostmap
FENCE_Y, HEIGHT, THICK = 22.9, 1.4, 0.3
WALLS = [(-6.7, 0.5), (2.5, 6.5), (8.5, 10.1)]           # x from, to: the gates are the gaps
GATES = {"gate_west": 1.5, "gate_east": 7.5}               # x of each gap centre, 2.0 m wide
NEAR_M, CLEAR_M, STAGING = 2.5, 1.4, (0.16, 26.4)
def box(name, x0, x1):
    shape = f"<geometry><box><size>{x1 - x0} {THICK} {HEIGHT}</size></box></geometry>"
    return (f"<link name=\"{name}\"><pose>{(x0 + x1) / 2} 0 0 0 0 0</pose><collision name=\"c\">{shape}</collision>"
            f"<visual name=\"v\">{shape}</visual></link>")
def model(name, links):
    return f"<sdf version=\"1.6\"><model name=\"{name}\"><static>true</static>{links}</model></sdf>"
rclpy.init(); node = rclpy.create_node("swing_gates"); seen = {}
node.create_subscription(ModelStates, "/gazebo/model_states", lambda m: seen.update(m=m), 1)
spawn = node.create_client(SpawnEntity, "/spawn_entity"); delete = node.create_client(DeleteEntity, "/delete_entity")
clears = [node.create_client(ClearEntireCostmap, f"/husky1/{c}_costmap/clear_entirely_{c}_costmap") for c in ("global", "local")]
spawn.wait_for_service(timeout_sec=30); delete.wait_for_service(timeout_sec=30)
def call(client, request):
    future = client.call_async(request); rclpy.spin_until_future_complete(node, future, timeout_sec=30)
    return future.result()
def put(name, xml):
    request = SpawnEntity.Request(name=name, xml=xml)
    request.initial_pose.position.y, request.initial_pose.position.z = FENCE_Y, HEIGHT / 2
    return call(spawn, request)
def say(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)
def robots():
    m = seen.get("m")
    return {n: (p.position.x, p.position.y) for n, p in zip(m.name, m.pose) if n in ("husky1", "mir1", "jackal1")} if m else {}
put("fence", model("fence", "".join(box(f"w{i}", *w) for i, w in enumerate(WALLS))))
shut = "gate_west"
put(shut, model(shut, box("g", GATES[shut] - 1.0, GATES[shut] + 1.0)))
say(f"fence up at y {FENCE_Y}, {shut} shut")
swings = 0
while rclpy.ok():
    rclpy.spin_once(node, timeout_sec=0.2)
    xy = robots().get("husky1")
    if xy is None:
        continue
    gate = next(g for g in GATES if g != shut)               # the open one
    d = math.dist(xy, (GATES[gate], FENCE_Y))
    others_clear = all(math.dist(p, (GATES[gate], FENCE_Y)) > CLEAR_M for p in robots().values())
    if d < NEAR_M and xy[1] < FENCE_Y - 0.7 and others_clear:
        call(delete, DeleteEntity.Request(name=shut))
        put(gate, model(gate, box("g", GATES[gate] - 1.0, GATES[gate] + 1.0)))
        for c in clears:
            if c.service_is_ready():
                call(c, ClearEntireCostmap.Request())
        swings += 1
        say(f"swing {swings}: husky1 at ({xy[0]:.1f}, {xy[1]:.1f}), {math.dist(xy, STAGING):.1f} m from staging: "
            f"{gate} shut, {shut} open")
        shut = gate
'
swing_gates_after_picks() {
    (
        until [ "$(docker logs cyberscape-fleet 2>&1 | grep -a 'PICK_RESULT {' | grep -c '"status": "CARRYING"')" -ge "$2" ]; do
            docker ps --format '{{.Names}}' | grep -qx cyberscape-fleet || exit 0
            sleep 2
        done
        echo "$(date +%T) $2 box(es) on robots: fence and gates"
        docker exec cyberscape-fleet bash -c 'source /opt/ros/humble/setup.bash; python3 -c "$0"' "$GATES_PY"
    ) > "$OUT/close-$1.log" 2>&1 &
    CLOSE_PID=$!
}
