#!/usr/bin/env python3
"""Let this robot's costmaps see the whole body of every other robot.

Why: the lidar sits on top of the Husky, 0.36 m above the floor, and its beam passes over another Husky's
body (about 0.3 m high). It only hits the other robot's 10 cm lidar puck, so Nav2 took a 1 x 0.7 m robot for a
thin pole and drove close enough to touch it.

What: this node takes this robot's real scan (scan) and shortens every beam that would hit another robot's
outline, as if the lidar could see the other bodies, and publishes the result on scan_costmap. It also drops
every hit inside this robot's own outline: the base of its arm (warehouse_husky urdf/ur_arm.urdf.xacro) stands
behind the lidar, and Nav2 would otherwise take the robot for always touching an obstacle. The costmaps
use scan_costmap (warehouse_nav/nav2_launch.py).
It also publishes scan_localization, for AMCL: the real scan without this robot's own body, but without the
other robots either (they are not on the map). With an arm stretched out (carrying a box) the lidar saw its
own arm, AMCL took it for walls that are not on the map and put the Jackal 2.3 m away from where it was.

  * Other robots are found by their /<name>/tf topics, so a new robot (a second Husky, a Jackal) needs no setup.
  * A robot's outline is its own costmap footprint (/<name>/local_costmap/published_footprint), so every robot
    type gets its real size.
  * A robot's position is its map -> base_link from its own TF tree (/<name>/tf), fresh at the TF rate.
  * A robot whose position is older than STALE_S (navigation stopped long ago) is ignored; until then its last
    known position is used.

Started by navigation.launch.py, one per robot, in the robot's namespace:
  ros2 run warehouse_navigation other_robots.py --ros-args -r __ns:=/husky1 -r /tf:=tf -r /tf_static:=tf_static
"""
from copy import deepcopy
import math
import re

import numpy as np
import rclpy
from geometry_msgs.msg import PolygonStamped
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import LaserScan
from tf2_msgs.msg import TFMessage
from tf2_ros import Buffer, TransformListener
from visualization_msgs.msg import Marker, MarkerArray

STALE_S = 30.0         # ignore a robot whose map -> base_link is older than this (s, sim time). Long: a robot
                       # does not vanish when its position comes late (a busy simulation with three robots)
DISCOVER_S = 2.0       # look for new robots this often (s)
TF_QOS = QoSProfile(depth=100)
TF_STATIC_QOS = QoSProfile(depth=100, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                           reliability=ReliabilityPolicy.RELIABLE)


def pose_2d(transform):
    """(x, y, yaw) of a geometry_msgs Transform."""
    q = transform.rotation
    return (transform.translation.x, transform.translation.y,
            math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z)))


def place(points, x, y, yaw):
    """Points (N x 2) given in a frame at (x, y, yaw), expressed in the parent frame."""
    c, s = math.cos(yaw), math.sin(yaw)
    return points @ np.array([[c, s], [-s, c]]) + (x, y)


def express_in(points, x, y, yaw):
    """Points (N x 2) of the parent frame, expressed in a frame at (x, y, yaw)."""
    c, s = math.cos(yaw), math.sin(yaw)
    return (points - (x, y)) @ np.array([[c, -s], [s, c]])


class OtherRobot:
    """Another robot: its own TF tree and its outline."""

    def __init__(self, node, name):
        self.node = node
        self.name = name
        self.tf = Buffer(cache_time=Duration(seconds=10.0))
        self.outline = None   # N x 2, in its base_link
        node.create_subscription(TFMessage, f'/{name}/tf', lambda m: self._on_tf(m, False), TF_QOS)
        node.create_subscription(TFMessage, f'/{name}/tf_static', lambda m: self._on_tf(m, True), TF_STATIC_QOS)
        node.create_subscription(PolygonStamped, f'/{name}/local_costmap/published_footprint',
                                 self._on_footprint, 5)

    def _on_tf(self, msg, static):
        relay = getattr(self.node, 'relay_on', False)   # traffic_guard.py reuses this class: it never relays
        relayed = []
        for t in msg.transforms:
            if '/' in t.header.frame_id or '/' in t.child_frame_id:
                continue
            if static:
                self.tf.set_transform_static(t, 'other_robots')
            else:
                self.tf.set_transform(t, 'other_robots')
            if not relay:
                continue
            rt = deepcopy(t)
            if rt.header.frame_id != 'map':
                rt.header.frame_id = f'{self.name}/{rt.header.frame_id}'
            rt.child_frame_id = f'{self.name}/{rt.child_frame_id}'
            relayed.append(rt)
        if relayed:
            self.node.relay_tf(relayed, static)

    def _on_footprint(self, msg):
        # The footprint is published in that robot's odom frame; keep it in its base_link, where it does not move
        try:
            t = self.tf.lookup_transform('base_link', msg.header.frame_id, Time.from_msg(msg.header.stamp))
        except Exception:
            return
        pts = np.array([[p.x, p.y] for p in msg.polygon.points])
        if len(pts) >= 3:
            self.outline = place(pts, *pose_2d(t.transform))

    def outline_in_map(self):
        """Its outline in the map frame, or None if unknown or out of date."""
        if self.outline is None:
            return None
        try:
            t = self.tf.lookup_transform('map', 'base_link', Time())
        except Exception:
            return None
        age = (self.node.get_clock().now() - Time.from_msg(t.header.stamp)).nanoseconds / 1e9
        if age > STALE_S:
            return None
        return place(self.outline, *pose_2d(t.transform))


class OtherRobotsScan(Node):
    def __init__(self):
        super().__init__('other_robots',
                         parameter_overrides=[rclpy.parameter.Parameter('use_sim_time', value=True)])
        self.me = self.get_namespace().strip('/')
        # Relaying the other robots' TF into this robot's tree is only for RViz (it draws their models). Off by
        # default: it costs a lot, every robot's /<name>/tf then carries every other robot's frames too and each
        # other_robots and traffic_guard node decodes all of them (load 22 on 16 threads). The name labels
        # (other_robots_markers) still show. To draw the models, start the node with -p relay_tf:=true
        self.relay_on = bool(self.declare_parameter('relay_tf', False).value)
        self.tf = Buffer()
        self.tf_listener = TransformListener(self.tf, self)   # /tf, remapped by the launch file to this robot's tree
        self.others = {}
        self.own_outline = None   # N x 2, this robot's footprint in its base_link (from its own local costmap)
        self.create_subscription(PolygonStamped, 'local_costmap/published_footprint', self.on_own_footprint, 5)
        self.pub = self.create_publisher(LaserScan, 'scan_costmap', qos_profile_sensor_data)
        self.pub_localization = self.create_publisher(LaserScan, 'scan_localization', qos_profile_sensor_data)
        self.pub_markers = self.create_publisher(MarkerArray, 'other_robots_markers', 5)
        self.pub_tf = self.create_publisher(TFMessage, 'tf', TF_QOS)
        self.pub_tf_static = self.create_publisher(TFMessage, 'tf_static', TF_STATIC_QOS)
        self.relayed_static = {}
        self.create_subscription(LaserScan, 'scan', self.on_scan, qos_profile_sensor_data)
        self.create_timer(DISCOVER_S, self.discover)
        self.create_timer(0.2, self.publish_markers)
        self.discover()
        self.get_logger().info(f'{self.me}: publishing scan_costmap (scan plus the outlines of other robots)')

    def relay_tf(self, transforms, static):
        """Relay another robot's prefixed TF frames into this robot's TF tree so RViz can render its RobotModel."""
        if static:
            for t in transforms:
                self.relayed_static[(t.header.frame_id, t.child_frame_id)] = t
            self.pub_tf_static.publish(TFMessage(transforms=list(self.relayed_static.values())))
        else:
            self.pub_tf.publish(TFMessage(transforms=transforms))

    def discover(self):
        for topic, _ in self.get_topic_names_and_types():
            m = re.fullmatch(r'/([A-Za-z0-9_]+)/tf', topic)
            if m and m.group(1) != self.me and m.group(1) not in self.others:
                self.others[m.group(1)] = OtherRobot(self, m.group(1))
                self.get_logger().info(f'{self.me}: now seeing robot {m.group(1)}')

    def publish_markers(self):
        """Publish floating name labels for every other robot in the map frame for RViz."""
        ma = MarkerArray()
        stamp = self.get_clock().now().to_msg()
        for idx, (name, other) in enumerate(sorted(self.others.items())):
            try:
                t = other.tf.lookup_transform('map', 'base_link', Time())
            except Exception:
                continue
            x, y, _ = pose_2d(t.transform)
            label = Marker()
            label.header.frame_id, label.header.stamp = 'map', stamp
            label.ns, label.id = 'other_robots_label', idx
            label.type, label.action = Marker.TEXT_VIEW_FACING, Marker.ADD
            label.pose.position.x, label.pose.position.y, label.pose.position.z = x, y, 1.35
            label.scale.z = 0.35
            label.color.r, label.color.g, label.color.b, label.color.a = 1.0, 1.0, 1.0, 1.0
            label.text = name
            ma.markers.append(label)
        if ma.markers:
            self.pub_markers.publish(ma)

    def on_own_footprint(self, msg):
        # published in odom; keep it in base_link, where it does not move
        try:
            t = self.tf.lookup_transform('base_link', msg.header.frame_id, Time.from_msg(msg.header.stamp))
        except Exception:
            return
        pts = np.array([[p.x, p.y] for p in msg.polygon.points])
        if len(pts) >= 3:
            self.own_outline = place(pts, *pose_2d(t.transform))

    def drop_own_body(self, scan, ranges):
        """Set to inf (nothing seen) every beam whose hit lies inside this robot's own outline."""
        if self.own_outline is None:
            return ranges
        try:
            laser = pose_2d(self.tf.lookup_transform('base_link', scan.header.frame_id, Time()).transform)
        except Exception:
            return ranges
        angles = scan.angle_min + np.arange(len(ranges)) * scan.angle_increment
        finite = np.isfinite(ranges)
        hits = np.stack([np.where(finite, ranges, 0) * np.cos(angles), np.where(finite, ranges, 0) * np.sin(angles)], axis=1)
        hits = place(hits, *laser)                       # in base_link
        mine = finite & inside_points(self.own_outline, hits)
        return np.where(mine, np.inf, ranges)

    def on_scan(self, scan):
        ranges = self.drop_own_body(scan, np.array(scan.ranges, dtype=float))
        self.pub_localization.publish(self.scan_like(scan, ranges))
        outlines = [o for o in (r.outline_in_map() for r in self.others.values()) if o is not None]
        if outlines:
            try:
                laser = pose_2d(self.tf.lookup_transform('map', scan.header.frame_id, Time()).transform)
            except Exception:
                laser = None
            if laser is not None:
                hit = self.ray_cast(scan, [express_in(o, *laser) for o in outlines])
                ranges = np.minimum(ranges, np.maximum(hit, scan.range_min))
        self.pub.publish(self.scan_like(scan, ranges))

    @staticmethod
    def scan_like(scan, ranges):
        """a copy of `scan` with other ranges"""
        out = LaserScan()
        out.header, out.angle_min, out.angle_max = scan.header, scan.angle_min, scan.angle_max
        out.angle_increment, out.time_increment, out.scan_time = scan.angle_increment, scan.time_increment, scan.scan_time
        out.range_min, out.range_max, out.intensities = scan.range_min, scan.range_max, scan.intensities
        out.ranges = ranges.astype(np.float32).tolist()
        return out

    @staticmethod
    def ray_cast(scan, outlines):
        """Distance along each beam to the nearest outline edge (inf where a beam hits none). Outlines in the
        laser frame. An outline the laser is inside of (robots overlapping) is skipped."""
        n = len(scan.ranges)
        angles = scan.angle_min + np.arange(n) * scan.angle_increment
        d = np.stack([np.cos(angles), np.sin(angles)], axis=1)                    # B x 2 beam directions
        best = np.full(n, np.inf)
        for poly in outlines:
            if inside(poly):
                continue
            p, e = poly, np.roll(poly, -1, axis=0) - poly                          # M edges: p + u * e
            cross = lambda a, b: a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]     # noqa: E731
            denom = cross(d[:, None, :], e[None, :, :])                             # B x M
            with np.errstate(divide='ignore', invalid='ignore'):
                t = cross(p[None, :, :], e[None, :, :]) / denom                     # distance along the beam
                u = cross(p[None, :, :], d[:, None, :]) / denom                     # position along the edge
            ok = (np.abs(denom) > 1e-9) & (t > 0) & (u >= 0) & (u <= 1)
            best = np.minimum(best, np.where(ok, t, np.inf).min(axis=1))
        return best


def inside_points(poly, pts):
    """For each point (K x 2), True if it is inside the polygon (N x 2)."""
    x, y = poly[:, 0], poly[:, 1]
    xn, yn = np.roll(x, -1), np.roll(y, -1)
    px, py = pts[:, 0:1], pts[:, 1:2]                                        # K x 1, against N edges
    crosses = ((y > py) != (yn > py)) & (px < (xn - x) * (py - y) / np.where(yn == y, 1e-12, yn - y) + x)
    return np.count_nonzero(crosses, axis=1) % 2 == 1


def inside(poly):
    """True if the origin is inside the polygon (N x 2)."""
    x, y = poly[:, 0], poly[:, 1]
    xn, yn = np.roll(x, -1), np.roll(y, -1)
    crosses = ((y > 0) != (yn > 0)) & (0 < (xn - x) * (0 - y) / np.where(yn == y, 1e-12, yn - y) + x)
    return bool(np.count_nonzero(crosses) % 2)


def main():
    rclpy.init()
    node = OtherRobotsScan()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == '__main__':
    main()
