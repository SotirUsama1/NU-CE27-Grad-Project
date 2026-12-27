#!/usr/bin/env python3
"""Run pick.py for the backend (C6 T021): requests on /pick_request, results on /pick_result (std_msgs/String,
JSON), so the backend reaches the arm over rosbridge.

Request:  {"id": "...", "robot": "husky2", "box": "box_a_037", "mode": "pick" | "floor" | "shelf" | "conveyor" | "unstick", "spot": "..."}
          unstick (C7 US3, box ""): warehouse_navigation unstick.py, costmaps cleared and out of the keep-out zone;
          pick: from its own shelf spot, or (with `spot`, the place an earlier mission put it) where the robot is;
          floor: put the carried box down on the floor behind the robot; shelf: onto the shelf behind the robot,
          at the spot of box `spot` when given (pick.py --spot), else at the nearest free spot;
          conveyor: onto the belt of the shipping dock (pick.py --on-conveyor), from Peter's place conveyor_south, as
          in his runFleetConveyorDemo.sh. Status PLACED_ON_CONVEYOR; PLACED when pick.py could not reach the belt and
          put the box on the floor. Then unstick.py drives the robot out: it stands 9 cm from the belt, where Nav2
          refuses pick.py's 0.3 m away and finds no path (S10_sonnet_belt: mir1 held the dock until it was driven out).
Before a pick or a shelf put the robot drives the last metres to the shelf_ place in front of the box (or of
`spot`) with go_to.py, as tests/run_robots.sh does: the backend's topo node of a box is the aisle point beside it.
Result:   {"id", "robot", "box", "mode", "status", "error"}: first STARTED (the request arrived; the backend
          sends it again until then), then the status as pick.py prints it (CARRYING, PLACED, PLACED_BADLY,
          TOO_HEAVY, NOT_REACHABLE, DROPPED, NOT_HELD, ERROR; unstick: RECOVERED, NOT_RECOVERED), NOT_REACHABLE when the drive to the shelf_ place
          fails, or BUSY / ERROR from here; an unstick's also has "escaped" and "moved_m", as unstick.py prints them.
          One request at a time per robot: another one meanwhile gets BUSY.
Parking brake (Peter's warehouse_gripper parking_brake plugin, service /<robot>/park): the robot is parked after each
request, whatever pick.py left the brake at. The backend releases it before its drives and parks idle robots
(backend tasks/parking/brake.py), as Peter's navigator.py does around a trip. Parked, a robot is held while no drive
command comes (the MiR circles by itself otherwise: 1 m loops at ~5 cm/s on dd6b88b); one parked while it drives
freezes when Nav2 pauses its commands. Parking also replaces a hard brake pick.py left on.
"""
import json
import os
import re
import subprocess
import threading

import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from std_srvs.srv import SetBool

TIMEOUT_S = 1500.0   # wall seconds; pick.py waits up to 900 s (simulated) for a busy rack
LEAVE_S = 120.0      # wall seconds for unstick.py after a put on the belt or a pick
CONVEYOR_PLACE = 'conveyor_south'   # go_to.py place: the south end of the belt, the robot's rear to it


def gazebo_name(box):
    """box_a_037 (backend, topo graph) -> box_A_037 (Gazebo model name)"""
    parts = str(box).split('_')
    return '_'.join([parts[0], parts[1].upper(), *parts[2:]]) if len(parts) >= 3 else str(box)


def approach(request):
    """go_to.py to the shelf_ place of the box (a pick from its own spot) or of the spot (shelf put), else None:
    a box an earlier mission put down elsewhere (pick with `spot` = that place) is picked where the robot is"""
    mode = request.get('mode', 'pick')
    if mode == 'conveyor':
        return ['ros2', 'run', 'warehouse_navigation', 'go_to.py', '--robot', request['robot'], CONVEYOR_PLACE]
    if mode == 'pick':
        target = request['box'] if request.get('spot') in (None, request['box']) else None
    else:
        target = request.get('spot') if mode == 'shelf' else None
    if not target:
        return None
    return ['ros2', 'run', 'warehouse_navigation', 'go_to.py', '--robot', request['robot'], f'shelf_{target}']


def too_near(result):
    """True when pick.py's last move ended inside the planner's keep-out zone: Nav2 finds no way from there. 5 of
    husky1's 131 picks up to 2026-12-26, none of the others'; H12 lost 45 s. Never an error: the box is picked."""
    at = re.findall(r'\(at (-?[\d.]+) (-?[\d.]+) ', ' '.join(result.get('moves') or []))
    if not at:
        return False
    try:    # as in pick.py, not a package dependency
        from ament_index_python.packages import get_package_share_directory
        from warehouse_nav.grid import GridMap
        from warehouse_nav.navigator import PASS_CLEARANCE
        maps = os.path.join(get_package_share_directory('warehouse_navigation'), 'maps')
        grid = GridMap.from_yaml(os.path.join(maps, 'warehouse.yaml'))
        return not grid.clear_of_obstacles(PASS_CLEARANCE)[grid.cell(*map(float, at[-1]))]
    except (ImportError, LookupError, OSError):
        return False


def leave(request, result):
    """unstick.py after a put on the belt (nothing to do for it when the robot stands in free space) and after a pick
    that ended too near a rack, else None"""
    mode = request.get('mode', 'pick')
    picked = mode == 'pick' and result.get('status') == 'CARRYING' and too_near(result)
    return command({**request, 'mode': 'unstick'}) if mode == 'conveyor' or picked else None


def command(request):
    if request.get('mode') == 'unstick':
        return ['ros2', 'run', 'warehouse_navigation', 'unstick.py', '--robot', request['robot']]
    # --trace: pick.py also reports the box and the cup after its main moves (kept by record(), PICK_RESULT)
    cmd = ['ros2', 'run', 'warehouse_gripper', 'pick.py', gazebo_name(request['box']), '--robot', request['robot'],
           '--trace']
    mode = request.get('mode', 'pick')
    if mode == 'floor':
        cmd.append('--place')
    elif mode == 'conveyor':
        cmd += ['--place', '--on-conveyor']
    elif mode == 'shelf':
        cmd += ['--place', '--onto-shelf'] + (['--spot', gazebo_name(request['spot'])] if request.get('spot') else [])
    return cmd


def last_json(text):
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith('{'):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return {}


class PickBridge(Node):
    def __init__(self):
        super().__init__('pick_bridge')
        self.busy = set()
        self.seen = set()   # request ids already taken (the backend resends until STARTED)
        self.lock = threading.Lock()
        self.pub = self.create_publisher(String, '/pick_result', 10)
        self.create_subscription(String, '/pick_request', self.on_request, 10)
        self.park_clients = {}

    def park(self, robot, done=None):
        """Peter's park brake on for this robot (no wait: the answer is logged)"""
        cli = self.park_clients.setdefault(robot, self.create_client(SetBool, f'/{robot}/park'))
        if not cli.service_is_ready():
            return False
        future = cli.call_async(SetBool.Request(data=True))
        future.add_done_callback(lambda f: (done or (lambda: None))() if f.result() and f.result().success else
                                 self.get_logger().warning(f'could not park {robot}'))
        return True


    def reply(self, request, status, error='', result=None):
        out = {k: request.get(k) for k in ('id', 'robot', 'box', 'mode')}
        if request.get('mode') == 'unstick':    # whether it got the robot out (backend tasks/drive_failure.py)
            out.update({k: result[k] for k in ('escaped', 'moved_m') if k in (result or {})})
        self.pub.publish(String(data=json.dumps({**out, 'status': status, 'error': error})))

    def record(self, request, drive, result, stderr=''):
        """The full go_to.py and pick.py results, one launch-log line (tests/run_gazebo_l.sh keeps these lines as
        pick-<case>.jsonl in the run folder): the backend gets only the status and the error"""
        line = {'request': request, 'drive': drive, 'result': result, 'stderr': (stderr or '').strip()[-500:]}
        self.get_logger().info('PICK_RESULT ' + json.dumps(line))

    def on_request(self, msg):
        try:
            request = json.loads(msg.data)
            robot, _ = request['robot'], request['box']
        except (ValueError, KeyError, TypeError) as e:
            self.get_logger().warning(f'bad pick request {msg.data!r}: {e}')
            return
        with self.lock:
            if request.get('id') in self.seen:
                return None
            self.seen.add(request.get('id'))
            if robot in self.busy:
                return self.reply(request, 'BUSY', f'{robot} is already running pick.py')
            self.busy.add(robot)
        self.reply(request, 'STARTED')
        threading.Thread(target=self.run, args=(request,), daemon=True).start()

    def run(self, request):
        try:
            drive, went_json = approach(request), None
            if drive is not None:
                went = subprocess.run(drive, capture_output=True, text=True, timeout=TIMEOUT_S)
                went_json = last_json(went.stdout)
                # at the belt pick.py turns and creeps into place itself: a drive that ends a little off is no failure
                if went.returncode != 0 and request.get('mode') != 'conveyor':
                    self.record(request, went_json, {}, went.stderr)
                    error = (went_json.get('message') or went.stdout or went.stderr).strip()[-300:]
                    return self.reply(request, 'NOT_REACHABLE', f'could not drive to {drive[-1]}: {error}')
            done = subprocess.run(command(request), capture_output=True, text=True, timeout=TIMEOUT_S)
            result = last_json(done.stdout)
            out_of_it = leave(request, result) if result.get('status') else None
            if out_of_it:                                    # before the reply: then the backend drives it
                left = 'left_belt' if request.get('mode') == 'conveyor' else 'left_rack'
                try:
                    out = subprocess.run(out_of_it, capture_output=True, text=True, timeout=LEAVE_S)
                    result[left] = last_json(out.stdout)
                except subprocess.TimeoutExpired:            # the box is down (or picked) all the same
                    result[left] = {'status': 'NOT_RECOVERED', 'error': f'longer than {LEAVE_S:.0f} s'}
            self.record(request, went_json, result, done.stderr)
            error = result.get('error') or ('' if result else (done.stderr or '').strip()[-300:])
            self.reply(request, result.get('status', 'ERROR'), error, result)
        except subprocess.TimeoutExpired:
            self.reply(request, 'ERROR', f'pick.py took longer than {TIMEOUT_S:.0f} s')
        finally:
            self.park(request['robot'])     # held again where it stands, whatever pick.py left the brake at
            with self.lock:
                self.busy.discard(request['robot'])


def main():
    rclpy.init()
    node = PickBridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == '__main__':
    main()
