#!/usr/bin/env python3
"""Keep this robot from driving into another one (traffic coordination, level 1).

Why: Nav2 avoids other robots only as obstacles in its costmaps, and two robots that meet in an aisle or at a
start position can still touch. With arms on them, a touch can make Gazebo's physics blow up, so robots must not
touch at all.

How: every 0.1 s this node compares this robot's outline with the outline of every other robot (both from their
own costmap footprints, so a Jackal carrying a box behind it counts with the box) and decides:
  STOP   another robot is closer than STOP_DIST on the side this robot is driving to (or on any side while it
         turns on the spot, closer than TURN_MARGIN to the circle its outline sweeps), or closer than SIDE_DIST on any side while it drives (no
         squeezing past): stop. For a robot that stands still this is narrower: in front means in the strip this
         robot drives through (its width plus CORRIDOR_MARGIN on each side), and beside means SIDE_DIST_PARKED.
         A parked robot does not move into this one and Nav2 sees its whole outline, so passing it at the
         distance Nav2 plans with (about 0.28 m) is fine. Two robots that both move keep the wide rule: closing
         in at an angle, each was outside the other's strip until they touched.
  YIELD  a robot of higher priority comes closer and is within YIELD_DIST: wait until it moves away.
  AWAY   a robot of higher priority is stopped because of this one (its traffic_state says "STOP <this robot>")
         and has been for AWAY_AFTER_S (short GOs between its STOPs, up to BLOCK_GAP_S, do not restart that
         count), and this robot is not picking or putting a box (pick.py running in its namespace): get out of
         its way. This robot drives straight forward or backward (no turning, so its corners do not swing into
         a rack), to the nearest spot, AWAY_STEP apart and at most
         AWAY_MAX away, that leaves the other robot's planned route (/<name>/plan) clear by the other robot's
         half width plus AWAY_CLEAR, and only through a strip the scan shows free. If no spot clears the route,
         it moves straight away from the other robot as far as the scan allows (up to AWAY_FALLBACK). Then not
         again for AWAY_COOLDOWN_S. A parked robot holding a box moves too (its park brake lets drive commands
         through). (A robot that just arrived also stands still, but does not wait for anyone.)
  RETURN after getting out of the way, a robot that Nav2 is not driving goes straight back to where it stood,
         once every robot it made way for is more than RETURN_GAP away and its route no longer passes there
         (a parked robot may be waiting there to put down a box).
  GO     otherwise.
Stopping uses a lock of twist_mux (topic traffic_stop, priority 6, warehouse_husky / warehouse_jackal
config/twist_mux.yaml): while it is true, Nav2's commands (priority 5) do not reach the wheels; a person driving
with the keyboard (priority 7) still does. Getting out of the way is published on that keyboard topic (cmd_vel).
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
from nav_msgs.msg import Path
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import LaserScan
from std_msgs.msg import Bool, String
from tf2_ros import Buffer, TransformListener

from other_robots import OtherRobot, express_in, place, pose_2d

STOP_DIST = 0.5        # m between outlines: closer than this on the driving side, stop
SIDE_DIST = 0.35       # m between outlines: closer than this on any side while driving, stop
SIDE_DIST_PARKED = 0.2 # m: the same, for a robot that stands still
TURN_MARGIN = 0.15     # m: turning on the spot, another robot this close to the circle my corners sweep, stop
                       # (STOP_DIST all round kept two Huskies 1.25 m apart at a rack from turning at all)
CORRIDOR_MARGIN = 0.1  # m beside this robot's outline: the strip in front of it that counts as "on my way"
YIELD_DIST = 1.5       # m between outlines: a higher-priority robot coming closer than this, wait
AWAY_AFTER_S = 3.0     # s a higher-priority robot must be stopped by this one before this one gets out of its way
BLOCK_GAP_S = 1.5      # s: a GO this short between the other's STOPs is no break (it creeps 2 cm and stops
                       # again, every ~2.5 s: husky1 at A-037 in H12 of 2026-12-21 waited 120 s and mir1, idle
                       # 0.5 m away, never moved)
AWAY_SPEED = 0.15      # m/s getting out of the way
AWAY_STEP = 0.25       # m between the spots tried
AWAY_MAX = 1.5         # m: the furthest spot tried
AWAY_CLEAR = 0.45      # m between this robot and the other's route, beyond the other's half width (its side
                       # stop distance SIDE_DIST, and a margin)
AWAY_FALLBACK = 1.0    # m: no spot clears the route, move at most this far straight away from the other robot
AWAY_MARGIN = 0.15     # m kept free (scan) beyond the spot, and beside the strip driven through
AWAY_COOLDOWN_S = 10.0 # s before getting out of the way again
RETURN_GAP = 2.0       # m: every robot made way for is this far, go back to where this robot stood
DEBUG_S = 1.0          # s between debug lines about robots closer than 2 m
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


class BlockClock:
    """How long each other robot has said it is stopped because of me, a GO shorter than BLOCK_GAP_S not counting."""

    def __init__(self):
        self.since, self.last = {}, {}

    def update(self, name, blocks, t):
        """seconds `name` has been blocked by me at time t, counted through short GOs (0.0 while it is not)"""
        if blocks:
            self.last[name] = t
            self.since.setdefault(name, t)
        elif t - self.last.get(name, float('-inf')) > BLOCK_GAP_S:
            self.since.pop(name, None)
        return t - self.since[name] if blocks and name in self.since else 0.0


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
        self.away = None                # while moving: (start x, y, yaw, distance, deadline, for whom or 'return')
        self.home_spot = None           # where this robot stood before getting out of the way (x, y, yaw)
        self.made_way_for = set()
        self.away_after = 0.0
        self.plans = {}                 # name -> its planned route (N x 2, map), from /<name>/plan
        self.their_state = {}
        self.blocked = BlockClock()
        self.picking = False            # pick.py runs for this robot (arm at work): never drive away then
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
        self.picking = any(n == 'pick' and ns == f'/{self.me}'
                           for n, ns in self.get_node_names_and_namespaces())
        for topic, _ in self.get_topic_names_and_types():
            m = re.fullmatch(r'/([A-Za-z0-9_]+)/tf', topic)
            if m and m.group(1) != self.me and m.group(1) not in self.others:
                name = m.group(1)
                self.others[name] = OtherRobot(self, name)
                self.history[name] = deque()
                self.their_state[name] = ('', 0.0)
                self.create_subscription(String, f'/{name}/traffic_state',
                                         lambda msg, n=name: self.their_state.__setitem__(n, (msg.data, self.now())), 10)
                self.create_subscription(Path, f'/{name}/plan', lambda msg, n=name: self.on_plan(n, msg), 5)

    def on_footprint(self, msg):
        try:
            t = self.tf.lookup_transform('base_link', msg.header.frame_id, Time.from_msg(msg.header.stamp))
        except Exception:
            return
        pts = np.array([[p.x, p.y] for p in msg.polygon.points])
        if len(pts) >= 3:
            self.own_outline = place(pts, *pose_2d(t.transform))

    def on_plan(self, name, msg):
        if msg.poses and msg.header.frame_id in ('map', '/map', ''):
            self.plans[name] = np.array([[p.pose.position.x, p.pose.position.y] for p in msg.poses])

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

    def scan_points(self):
        """what the scan (with the other robots' outlines) sees, as points in base_link (K x 2), or None"""
        if self.scan is None:
            return None
        try:
            laser = pose_2d(self.tf.lookup_transform('base_link', self.scan.header.frame_id, Time()).transform)
        except Exception:
            return None
        s = self.scan
        r = np.array(s.ranges, dtype=float)
        a = s.angle_min + np.arange(len(r)) * s.angle_increment
        ok = np.isfinite(r) & (r > s.range_min)
        return place(np.stack([r[ok] * np.cos(a[ok]), r[ok] * np.sin(a[ok])], axis=1), *laser)

    def free_to(self, d, pts):
        """True if this robot can drive straight by d (m, + forward) without the scan seeing anything in the
        strip it sweeps (its outline's width plus AWAY_MARGIN on each side, AWAY_MARGIN beyond its end)"""
        x0, x1 = self.own_outline[:, 0].min(), self.own_outline[:, 0].max()
        half = np.abs(self.own_outline[:, 1]).max() + AWAY_MARGIN
        lo, hi = (x1, x1 + d + AWAY_MARGIN) if d > 0 else (x0 + d - AWAY_MARGIN, x0)
        inside = (pts[:, 0] > lo) & (pts[:, 0] < hi) & (np.abs(pts[:, 1]) < half)
        return not inside.any()

    def choose_away(self, name, other, me, ahead, pts):
        """How far to drive straight (m, + forward) to get out of the way of `name`, or 0.0 if not possible."""
        mine = edge_points(self.own_outline)
        c, s = math.cos(me[2]), math.sin(me[2])
        plan = self.plans.get(name)
        if plan is not None and other.outline is not None and len(plan) >= 2:
            # only the part of the route near me; points about 5 cm apart
            near = plan[np.linalg.norm(plan - me[:2], axis=1) < AWAY_MAX + 2.5]
            if len(near) >= 1:
                need = np.abs(other.outline[:, 1]).max() + AWAY_CLEAR      # its half width, plus
                for d in sorted(np.arange(-AWAY_MAX, AWAY_MAX + 1e-6, AWAY_STEP), key=abs):
                    if abs(d) < 1e-6:
                        continue
                    moved = place(mine + (d, 0.0), *me)                       # my outline there, in the map
                    clear = np.linalg.norm(moved[:, None, :] - near[None, :, :], axis=2).min()
                    if clear >= need and self.free_to(d, pts):
                        return float(d)
        # no route known, or no spot clears it: straight away from the other robot, as far as there is room
        sign = -1.0 if ahead else 1.0
        for d in np.arange(AWAY_FALLBACK, AWAY_STEP - 1e-6, -AWAY_STEP):
            if self.free_to(sign * d, pts):
                return float(sign * d)
        return 0.0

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
        state, reason = 'GO', ''
        debug_done = False
        x_front, x_back = self.own_outline[:, 0].max(), self.own_outline[:, 0].min()
        x_half = np.abs(self.own_outline[:, 1]).max()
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
            while hist and t - hist[0][0] > AWAY_AFTER_S + 1.0:
                hist.popleft()
            ago1 = next((h for h in hist if t - h[0] <= 1.0), hist[0])
            moving = math.hypot(centre[0] - ago1[1], centre[1] - ago1[2]) > MOVING
            approaching = gap < ago1[3] - 0.02
            still_for = t - next((h[0] for h in reversed(hist)
                                  if math.hypot(centre[0] - h[1], centre[1] - h[2]) > MOVING), hist[0][0])
            higher = name < self.me
            ahead = closest[0] > 0.0
            # STOP: in the strip I drive through, or anywhere while I turn on the spot; beside me, by how it moves
            in_strip = np.abs(theirs[:, 1]) < x_half + CORRIDOR_MARGIN
            if vx > 0.02:
                front = theirs[in_strip & (theirs[:, 0] > x_front - 0.05), 0] - x_front
            elif vx < -0.02:
                front = x_back - theirs[in_strip & (theirs[:, 0] < x_back + 0.05), 0]
            else:
                front = np.array([])
            way_gap = float(max(front.min(), 0.0)) if len(front) else float('inf')
            if moving and ((vx > 0.02 and ahead) or (vx < -0.02 and not ahead)):
                way_gap = gap                                    # it moves: the whole side I drive to counts
            turning = abs(vx) <= 0.02 and abs(wz) > 0.05
            side_limit = SIDE_DIST if moving else SIDE_DIST_PARKED
            swept = float(np.linalg.norm(theirs, axis=1).min()) - float(np.linalg.norm(mine, axis=1).max())
            if driving and (way_gap < STOP_DIST or (turning and swept < TURN_MARGIN)):
                state, reason = 'STOP', (f'{name} {swept:.2f} m from where my corners swing' if turning else
                                         f'{name} {min(gap, way_gap):.2f} m away on my way')
            elif gap < side_limit and driving and (abs(vx) > 0.02 or abs(wz) > 0.05):
                state, reason = 'STOP', f'{name} {gap:.2f} m away beside me'
            # YIELD to a higher-priority robot coming closer
            if higher and gap < YIELD_DIST and moving and approaching and state == 'GO':
                state, reason = 'YIELD', f'letting {name} pass ({gap:.2f} m)'
            # AWAY: it is stopped because of me (it says so), for a while: get out of its way
            said, said_t = self.their_state.get(name, ('', 0.0))
            blocks = said.startswith(f'STOP {self.me} ') and t - said_t < 1.0
            held = self.blocked.update(name, blocks, t)
            if (higher and blocks and held > AWAY_AFTER_S and t >= self.away_after and self.away is None
                    and not self.picking):
                pts = self.scan_points()
                d = self.choose_away(name, other, me, ahead, pts) if pts is not None else 0.0
                if d != 0.0:
                    self.away = (me[0], me[1], me[2], d, t + abs(d) / AWAY_SPEED * 2 + 3.0, name)
                    if self.home_spot is None:
                        self.home_spot = me
                    self.made_way_for.add(name)
                    self.get_logger().info(f'{self.me}: getting out of the way of {name}: '
                                           f'{abs(d):.2f} m {"forward" if d > 0 else "backward"}')
                else:
                    self.away_after = t + AWAY_COOLDOWN_S              # no room: try again later
            if self.away is not None and self.away[5] == name:
                state, reason = 'AWAY', f'getting out of the way of {name} ({gap:.2f} m), it waits for me'
            # only while something happens (one of us drives or moves, or I am not GO): parked robots stay quiet
            busy = driving or moving or state != 'GO'
            if gap < 2.0 and busy and t - self.last_debug >= DEBUG_S:
                self.get_logger().info(
                    f'{self.me} at ({me[0]:.2f}, {me[1]:.2f}) sees {name} at ({centre[0]:.2f}, {centre[1]:.2f}): gap '
                    f'{gap:.2f} m, {"moving" if moving else f"still {still_for:.0f} s"}, '
                    f'{"approaching" if approaching else "not approaching"}, it says "{said}"; me driving '
                    f'{driving} vx {vx:.2f} wz {wz:.2f}')
                debug_done = True
        if driving and self.away is None:
            self.home_spot = None                  # Nav2 drives me somewhere else: no going back
            self.made_way_for.clear()
        elif self.away is None and self.home_spot is not None and state == 'GO' and t >= self.away_after:
            self.maybe_return(me, t)
        if self.away is not None and self.away[5] == 'return':
            state, reason = 'RETURN', 'going back to where I stood'
        if self.away is not None:
            x0, y0, yaw0, d, deadline, whom = self.away
            done = (me[0] - x0) * math.cos(yaw0) + (me[1] - y0) * math.sin(yaw0)    # driven along my heading
            pts = self.scan_points()
            left = d - done
            blocked = pts is None or not self.free_to(math.copysign(min(abs(left), AWAY_STEP), d), pts)
            if abs(left) < 0.03 or done * d < 0 and abs(done) > 0.1 or t > deadline or blocked:
                self.away = None
                self.away_after = t + AWAY_COOLDOWN_S
                self.manual.publish(Twist())                     # stop
                if whom == 'return' and not blocked and t <= deadline:     # back (if not, try again later)
                    self.home_spot = None
                    self.made_way_for.clear()
                    self.away_after = t
                self.get_logger().info(f'{self.me}: {"back" if whom == "return" else "out of the way"} '
                                       f'({abs(done):.2f} m{", stopped: something in the way" if blocked else ""})')
            else:
                cmd = Twist()
                cmd.linear.x = math.copysign(AWAY_SPEED, d)
                self.manual.publish(cmd)
        if debug_done:
            self.last_debug = t
        if (state, reason.split(' (')[0]) != (self.state, self.reason.split(' (')[0]):
            self.get_logger().info(f'{self.me}: {state} {reason}'.strip())
        self.state, self.reason = state, reason
        self.publish(state in ('STOP', 'YIELD', 'AWAY', 'RETURN'))

    def maybe_return(self, me, t):
        """Start going back to home_spot if every robot made way for is far and its route no longer passes there."""
        hx, hy, hyaw = self.home_spot
        d = (hx - me[0]) * math.cos(me[2]) + (hy - me[1]) * math.sin(me[2])     # along my heading
        if abs(d) < 0.05:
            self.home_spot = None
            self.made_way_for.clear()
            return
        home = place(edge_points(self.own_outline), hx, hy, me[2])              # my outline back there
        for name in self.made_way_for:
            outline = self.others[name].outline_in_map() if name in self.others else None
            if outline is not None and np.linalg.norm(
                    home[:, None, :] - edge_points(outline)[None, :, :], axis=2).min() < RETURN_GAP:
                return
            plan, other = self.plans.get(name), self.others.get(name)
            if plan is not None and other is not None and other.outline is not None and len(plan):
                near = plan[np.linalg.norm(plan - (hx, hy), axis=1) < 3.0]
                if len(near) and np.linalg.norm(home[:, None, :] - near[None, :, :], axis=2).min() < \
                        np.abs(other.outline[:, 1]).max() + AWAY_CLEAR:
                    return
        pts = self.scan_points()
        if pts is None or not self.free_to(d, pts):
            self.away_after = t + AWAY_COOLDOWN_S
            return
        self.away = (me[0], me[1], me[2], d, t + abs(d) / AWAY_SPEED * 2 + 3.0, 'return')
        self.get_logger().info(f'{self.me}: going back to where I stood: {abs(d):.2f} m '
                               f'{"forward" if d > 0 else "backward"}')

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
