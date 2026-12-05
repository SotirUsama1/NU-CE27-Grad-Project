#!/usr/bin/env python3
"""Keep this robot from driving into another one (traffic coordination, level 1).

Why: Nav2 avoids other robots only as obstacles in its costmaps, and two robots that meet in an aisle or at a
start position can still touch. With arms on them, a touch can make Gazebo's physics blow up, so robots must not
touch at all.

How: every 0.1 s this node compares this robot's outline with the outline of every other robot (both from their
own costmap footprints, so a Jackal carrying a box behind it counts with the box) and decides:
  STOP   another robot is closer than STOP_DIST on the side this robot is driving to (or on any side while it
         turns on the spot: the arm sweeps round), or closer than SIDE_DIST on any side while it drives (no
         squeezing past): stop.
  YIELD  a robot of higher priority comes closer and is within YIELD_DIST: wait until it moves away.
  BACK   a robot of higher priority is stopped because of this one (its traffic_state says "STOP <this robot>")
         and has been for BACK_AFTER_S: back away from it slowly for BACK_S, if there is room behind; then not
         again for BACK_COOLDOWN_S. (A robot that just arrived also stands still, but does not wait for anyone.)
  GO     otherwise.
Stopping uses a lock of twist_mux (topic traffic_stop, priority 6, warehouse_husky / warehouse_jackal
config/twist_mux.yaml): while it is true, Nav2's commands (priority 5) do not reach the wheels; a person driving
with the keyboard (priority 7) still does. Backing away is published on that keyboard topic (cmd_vel).
Priority: by robot name, alphabetically first is highest (husky1 > husky2 > jackal1).
The decision is published on traffic_state (std_msgs/String) for tests and RViz, and logged when it changes.

Started by navigation.launch.py next to other_robots.py, in the robot's namespace:
  ros2 run warehouse_navigation traffic_guard.py --ros-args -r __ns:=/husky1 -r /tf:=tf -r /tf_static:=tf_static
"""
import math
import re
from collections import deque

import numpy as np
import rclpy
from geometry_msgs.msg import PolygonStamped, Twist
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import LaserScan
from std_msgs.msg import Bool, String
from tf2_ros import Buffer, TransformListener

from other_robots import OtherRobot, express_in, place, pose_2d

STOP_DIST = 0.5        # m between outlines: closer than this on the driving side, stop
SIDE_DIST = 0.35       # m between outlines: closer than this on any side while driving, stop
YIELD_DIST = 1.5       # m between outlines: a higher-priority robot coming closer than this, wait
BACK_AFTER_S = 5.0     # s a higher-priority robot must stand still (blocked by this one) before this one backs off
BACK_SPEED = 0.1       # m/s backing away
BACK_S = 2.0           # s backing away at a time
BACK_COOLDOWN_S = 15.0 # s before backing away again
DEBUG_S = 1.0          # s between debug lines about robots closer than 2 m
BACK_ROOM = 0.6        # m free behind (scan) needed to back away
MOVING = 0.05          # m in 1 s: a robot moving less than this stands still
CMD_STALE_S = 0.5      # s: Nav2 command older than this = not driving
PERIOD = 0.1           # s between decisions


def edge_points(poly, step=0.05):
    """Points along the edges of a polygon (N x 2), about `step` apart."""
    pts = []
    for a, b in zip(poly, np.roll(poly, -1, axis=0)):
        n = max(1, int(np.linalg.norm(b - a) / step))
        pts.append(a + (b - a) * np.linspace(0, 1, n, endpoint=False)[:, None])
    return np.vstack(pts)


class TrafficGuard(Node):
    def __init__(self):
        super().__init__('traffic_guard',
                         parameter_overrides=[rclpy.parameter.Parameter('use_sim_time', value=True)])
        self.me = self.get_namespace().strip('/')
        self.tf = Buffer()
        self.tf_listener = TransformListener(self.tf, self)
        self.others = {}
        self.history = {}               # name -> deque of (t, x, y, gap)
        self.own_outline = None
        self.cmd, self.cmd_t = Twist(), None
        self.scan = None
        self.state, self.reason = 'GO', ''
        self.back_until = None
        self.back_after = 0.0
        self.their_state = {}
        self.blocking_since = {}
        self.last_debug = 0.0
        self.last_report = {}
        self.create_subscription(PolygonStamped, 'local_costmap/published_footprint', self.on_footprint, 5)
        self.create_subscription(Twist, 'cmd_vel_nav', self.on_cmd, 10)
        self.create_subscription(LaserScan, 'scan_costmap', lambda m: setattr(self, 'scan', m), qos_profile_sensor_data)
        self.lock = self.create_publisher(Bool, 'traffic_stop', 10)
        self.manual = self.create_publisher(Twist, 'cmd_vel', 10)
        self.state_pub = self.create_publisher(String, 'traffic_state', 10)
        self.create_timer(2.0, self.discover)
        self.create_timer(PERIOD, self.step)
        self.discover()
        self.get_logger().info(f'{self.me}: traffic guard on (priority by name)')

    # ------------------------------------------------------------------ inputs
    def discover(self):
        for topic, _ in self.get_topic_names_and_types():
            m = re.fullmatch(r'/([A-Za-z0-9_]+)/tf', topic)
            if m and m.group(1) != self.me and m.group(1) not in self.others:
                name = m.group(1)
                self.others[name] = OtherRobot(self, name)
                self.history[name] = deque()
                self.their_state[name] = ('', 0.0)
                self.create_subscription(String, f'/{name}/traffic_state',
                                         lambda msg, n=name: self.their_state.__setitem__(n, (msg.data, self.now())), 10)

    def on_footprint(self, msg):
        try:
            t = self.tf.lookup_transform('base_link', msg.header.frame_id, Time.from_msg(msg.header.stamp))
        except Exception:
            return
        pts = np.array([[p.x, p.y] for p in msg.polygon.points])
        if len(pts) >= 3:
            self.own_outline = place(pts, *pose_2d(t.transform))

    def on_cmd(self, msg):
        self.cmd, self.cmd_t = msg, self.now()

    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    # ------------------------------------------------------------------ geometry
    def my_pose(self):
        try:
            return pose_2d(self.tf.lookup_transform('map', 'base_link', Time()).transform)
        except Exception:
            return None

    def room_behind(self, forward):
        """free distance in the scan straight ahead (forward) or straight behind (not forward), +-30 degrees"""
        if self.scan is None:
            return 0.0
        s = self.scan
        a = s.angle_min + np.arange(len(s.ranges)) * s.angle_increment
        want = 0.0 if forward else math.pi
        sector = np.abs(np.angle(np.exp(1j * (a - want)))) < math.radians(30)
        r = np.array(s.ranges)[sector]
        r = r[np.isfinite(r)]
        return float(r.min()) if len(r) else float('inf')

    # ------------------------------------------------------------------ decision
    def step(self):
        t = self.now()
        me = self.my_pose()
        if me is None or self.own_outline is None or t == 0.0:
            return self.publish(False)
        mine = edge_points(self.own_outline)                       # in my base_link
        driving = self.cmd_t is not None and t - self.cmd_t < CMD_STALE_S
        vx = self.cmd.linear.x if driving else 0.0
        wz = self.cmd.angular.z if driving else 0.0
        state, reason, back = 'GO', '', None
        debug_done = False
        for name, other in self.others.items():
            outline = other.outline_in_map()
            self.report(name, other, outline, t)
            if outline is None:
                continue
            theirs = edge_points(express_in(outline, *me))         # in my base_link
            d = np.linalg.norm(mine[:, None, :] - theirs[None, :, :], axis=2)
            i, j = np.unravel_index(np.argmin(d), d.shape)
            gap, closest = float(d[i, j]), theirs[j]
            centre = outline.mean(axis=0)
            hist = self.history[name]
            hist.append((t, centre[0], centre[1], gap))
            while hist and t - hist[0][0] > BACK_AFTER_S + 1.0:
                hist.popleft()
            ago1 = next((h for h in hist if t - h[0] <= 1.0), hist[0])
            moving = math.hypot(centre[0] - ago1[1], centre[1] - ago1[2]) > MOVING
            approaching = gap < ago1[3] - 0.02
            still_for = t - next((h[0] for h in reversed(hist)
                                  if math.hypot(centre[0] - h[1], centre[1] - h[2]) > MOVING), hist[0][0])
            higher = name < self.me
            ahead = closest[0] > 0.0
            # STOP: on the side I am driving to, or anywhere while I turn on the spot
            if gap < STOP_DIST and driving and (
                    (vx > 0.02 and ahead) or (vx < -0.02 and not ahead) or (abs(vx) <= 0.02 and abs(wz) > 0.05)):
                state, reason = 'STOP', f'{name} {gap:.2f} m away on my way'
            elif gap < SIDE_DIST and driving and (abs(vx) > 0.02 or abs(wz) > 0.05):
                state, reason = 'STOP', f'{name} {gap:.2f} m away beside me'
            # YIELD to a higher-priority robot coming closer
            if higher and gap < YIELD_DIST and moving and approaching and state == 'GO':
                state, reason = 'YIELD', f'letting {name} pass ({gap:.2f} m)'
            # BACK: it is stopped because of me (it says so), for a while
            said, said_t = self.their_state.get(name, ('', 0.0))
            blocks = said.startswith(f'STOP {self.me} ') and t - said_t < 1.0
            if not blocks:
                self.blocking_since.pop(name, None)
            elif name not in self.blocking_since:
                self.blocking_since[name] = t
            if higher and blocks and t - self.blocking_since[name] > BACK_AFTER_S and t >= self.back_after:
                back = not ahead      # it is ahead: back up (forward=False); behind: go forward
                state, reason = 'BACK', f'backing away from {name} ({gap:.2f} m), it waits for me'
            # only while something happens (one of us drives or moves, or I am not GO): parked robots stay quiet
            busy = driving or moving or state != 'GO'
            if gap < 2.0 and busy and t - self.last_debug >= DEBUG_S:
                self.get_logger().info(
                    f'{self.me} at ({me[0]:.2f}, {me[1]:.2f}) sees {name} at ({centre[0]:.2f}, {centre[1]:.2f}): gap '
                    f'{gap:.2f} m, {"moving" if moving else f"still {still_for:.0f} s"}, '
                    f'{"approaching" if approaching else "not approaching"}, it says "{said}"; me driving '
                    f'{driving} vx {vx:.2f} wz {wz:.2f}')
                debug_done = True
        if state == 'BACK':
            forward = back
            if self.back_until is None:
                self.back_until = t + BACK_S
            if t < self.back_until and self.room_behind(forward) > BACK_ROOM:
                cmd = Twist()
                cmd.linear.x = BACK_SPEED if forward else -BACK_SPEED
                self.manual.publish(cmd)
            elif t >= self.back_until:
                self.back_until = None
                self.back_after = t + BACK_COOLDOWN_S      # then wait (locked below) instead of backing again
        else:
            self.back_until = None
        if debug_done:
            self.last_debug = t
        if (state, reason.split(' (')[0]) != (self.state, self.reason.split(' (')[0]):
            self.get_logger().info(f'{self.me}: {state} {reason}'.strip())
        self.state, self.reason = state, reason
        self.publish(state in ('STOP', 'YIELD', 'BACK'))

    def report(self, name, other, outline, t):
        """every 5 s, what this guard knows about each other robot (for tests)"""
        if t - self.last_report.get(name, 0.0) < 5.0:
            return
        self.last_report[name] = t
        try:
            stamp = other.tf.lookup_transform('map', 'base_link', Time()).header.stamp
            age = f'position {(self.get_clock().now() - Time.from_msg(stamp)).nanoseconds / 1e9:.1f} s old'
        except Exception:
            age = 'no position'
        self.get_logger().info(f'{self.me}: {name}: {"visible" if outline is not None else "NOT visible"}, {age}, '
                               f'outline {"known" if other.outline is not None else "not yet"}')

    def publish(self, locked):
        self.lock.publish(Bool(data=locked))
        self.state_pub.publish(String(data=f'{self.state} {self.reason}'.strip()))


def main():
    rclpy.init()
    node = TrafficGuard()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == '__main__':
    main()
