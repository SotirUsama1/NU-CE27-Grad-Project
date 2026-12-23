#!/usr/bin/env python3
"""Localize the robot with its exact position from Gazebo instead of AMCL (localization:=ground_truth).

Why: with three robots running, AMCL (lidar scan matched against the map) let the Jackal drift by more than
1 m: it planned from the wrong place, hit pallets, got stuck, and the other robots' traffic guards compared
wrong positions. In simulation, every robot can know its exact position. AMCL stays available
(localization:=amcl), for showing realistic localization.

What it publishes, exactly as AMCL would, so nothing else changes:
  * the transform map -> odom on this robot's TF tree (/<namespace>/tf), so that map -> base_link is the
    robot's position from Gazebo. Gazebo's world frame is the map frame (the map was made from the world).
  * amcl_pose (geometry_msgs/PoseWithCovarianceStamped, frame map), for RViz, the LLM planner and the tests.
Input: ground_truth/odom (the Gazebo plugin libgazebo_ros_p3d, warehouse_husky urdf/husky_lidar.urdf.xacro and
warehouse_jackal urdf/jackal_gazebo.urdf.xacro), and odom -> base_link from this robot's EKF.

Started by localization.launch.py (localization:=ground_truth), in the robot's namespace:
  ros2 run warehouse_navigation ground_truth_localization.py --ros-args -r __ns:=/husky1 -r /tf:=tf -r /tf_static:=tf_static
"""
import numpy as np
import rclpy
from geometry_msgs.msg import PoseWithCovarianceStamped, TransformStamped
from nav_msgs.msg import Odometry
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.time import Time
from tf2_ros import Buffer, TransformBroadcaster, TransformListener

POST_DATE_S = 0.1      # like AMCL's transform_tolerance: map -> odom stays valid this much past its stamp
POSE_PERIOD_S = 0.2    # amcl_pose at most this often


def matrix(translation, rotation):
    """4x4 from a translation (x, y, z) and a quaternion (x, y, z, w)"""
    x, y, z, w = rotation
    m = np.eye(4)
    m[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                 [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                 [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    m[:3, 3] = translation
    return m


def quaternion(m):
    """(x, y, z, w) of the rotation of a 4x4 (yaw only: the robots drive on a flat floor)"""
    yaw = np.arctan2(m[1, 0], m[0, 0])
    return 0.0, 0.0, float(np.sin(yaw / 2)), float(np.cos(yaw / 2))


class GroundTruthLocalization(Node):
    def __init__(self):
        super().__init__('ground_truth_localization',
                         parameter_overrides=[rclpy.parameter.Parameter('use_sim_time', value=True)])
        self.tf = Buffer()
        self.tf_listener = TransformListener(self.tf, self)
        self.broadcaster = TransformBroadcaster(self)
        self.pose_pub = self.create_publisher(
            PoseWithCovarianceStamped, 'amcl_pose',
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE))
        self.last_pose_t = None
        self.create_subscription(Odometry, 'ground_truth/odom', self.on_truth, 10)
        self.get_logger().info(f'{self.get_namespace().strip("/")}: localizing with the exact position from Gazebo')

    def on_truth(self, msg):
        p, q = msg.pose.pose.position, msg.pose.pose.orientation
        # its yaw only, as published below: with the tilt of a robot lying on its side left in, map -> odom did not
        # undo odom -> base_link any more, and base_link came out 54 m from the robot (H12 handover run 5, 2026-12-23)
        map_base = matrix((p.x, p.y, 0.0), quaternion(matrix((0.0, 0.0, 0.0), (q.x, q.y, q.z, q.w))))
        stamp = Time.from_msg(msg.header.stamp)
        try:
            t = self.tf.lookup_transform('odom', 'base_link', stamp, timeout=Duration(seconds=0.0))
        except Exception:
            try:      # not yet at that time (the EKF runs at its own rate): its latest
                t = self.tf.lookup_transform('odom', 'base_link', Time())
            except Exception:
                return
        tr, rot = t.transform.translation, t.transform.rotation
        odom_base = matrix((tr.x, tr.y, 0.0), (rot.x, rot.y, rot.z, rot.w))
        map_odom = map_base @ np.linalg.inv(odom_base)

        out = TransformStamped()
        out.header.stamp = (stamp + Duration(seconds=POST_DATE_S)).to_msg()
        out.header.frame_id, out.child_frame_id = 'map', 'odom'
        out.transform.translation.x, out.transform.translation.y = float(map_odom[0, 3]), float(map_odom[1, 3])
        (out.transform.rotation.x, out.transform.rotation.y,
         out.transform.rotation.z, out.transform.rotation.w) = quaternion(map_odom)
        self.broadcaster.sendTransform(out)

        if self.last_pose_t is None or (stamp - self.last_pose_t).nanoseconds * 1e-9 >= POSE_PERIOD_S:
            self.last_pose_t = stamp
            pose = PoseWithCovarianceStamped()
            pose.header.stamp, pose.header.frame_id = msg.header.stamp, 'map'
            pose.pose.pose.position.x, pose.pose.pose.position.y = p.x, p.y
            (pose.pose.pose.orientation.x, pose.pose.pose.orientation.y,
             pose.pose.pose.orientation.z, pose.pose.pose.orientation.w) = quaternion(map_base)
            pose.pose.covariance[0] = pose.pose.covariance[7] = 1e-4      # exact (x, y)
            pose.pose.covariance[35] = 1e-4                               # exact yaw
            self.pose_pub.publish(pose)


def main():
    rclpy.init()
    node = GroundTruthLocalization()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == '__main__':
    main()
