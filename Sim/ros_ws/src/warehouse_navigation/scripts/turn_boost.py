#!/usr/bin/env python3
"""Jackal only: lift a slow turn on the spot to min_turn (navigation.launch.py puts this node between the controller
and behaviors, which publish cmd_vel_turn, and the collision monitor, which reads cmd_vel_raw).

In Gazebo the Jackal's skid-steer wheels do not turn it on the spot at 0.5 rad/s, and above that they turn it at
about 30 % of the command (2026-12-14, in open floor: 0.6 -> 0.14 rad/s, 0.8 -> 0.22, 1.2 -> 0.39). Nav2's MPPI
asks for about 0.5 rad/s to turn to the goal heading, so jackal1 stood 3 cm from its goal, facing 0.85 rad off,
until the progress checker aborted the drive (S9, S9b). Driving forward it turns fine: only commands with
|vx| < max_forward change, and only turns between min_command and min_turn (a near-zero turn stays zero).
"""
import math

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node


class TurnBoost(Node):
    def __init__(self):
        super().__init__('turn_boost')
        self.min_turn = self.declare_parameter('min_turn', 0.8).value
        self.min_command = self.declare_parameter('min_command', 0.1).value
        self.max_forward = self.declare_parameter('max_forward', 0.05).value
        self.pub = self.create_publisher(Twist, 'cmd_vel_raw', 10)
        self.create_subscription(Twist, 'cmd_vel_turn', self.relay, 10)

    def relay(self, msg):
        turn = msg.angular.z
        if abs(msg.linear.x) < self.max_forward and self.min_command <= abs(turn) < self.min_turn:
            msg.angular.z = math.copysign(self.min_turn, turn)
        self.pub.publish(msg)


def main():
    rclpy.init()
    rclpy.spin(TurnBoost())


if __name__ == '__main__':
    main()
