#!/usr/bin/env python3
"""Get a stuck robot going again, for the backend (C7 US3): clear its Nav2 costmaps, then, if it stands inside
the planner's keep-out zone near a wall or rack, drive it slowly to free space (RobotNavigator.escape_to_free_space,
the same move go_to.py makes between its tries). The backend then sends its drive again.

  ros2 run warehouse_navigation unstick.py --robot jackal1

Prints one JSON line: {"status": "RECOVERED" | "NOT_RECOVERED", "cleared": [...], "escaped": bool | null,
"moved_m": float, "error": str}. escaped is null when the robot was already in free space.

The keep-out zone knows the map only. Something that is not on the map (hard-40 H26: a block on the staging place) is
seen by the lidar alone: with it closer than TOUCH_M to the body, Nav2's controller finds no motion free of collision,
so the robot first drives straight for up to STEP_M, forwards or backwards, whichever leaves more room.
"""
import argparse
import gc
import json
import math
import os
import sys
import threading

import numpy as np
import rclpy
from nav2_msgs.srv import ClearEntireCostmap
from rclpy.node import Node

from warehouse_nav.navigator import RobotNavigator

COSTMAPS = ('global_costmap/clear_entirely_global_costmap', 'local_costmap/clear_entirely_local_costmap')

TOUCH_M, STEP_M, SPEED = 0.20, 0.6, 0.15


def room(points, ahead, half_length, half_width):
    """Distance (m) from the robot's body to the nearest lidar point, once it has driven `ahead` m straight on."""
    dx = np.maximum(np.abs(points[:, 0] - ahead) - half_length, 0.0)
    dy = np.maximum(np.abs(points[:, 1]) - half_width, 0.0)
    return float(np.min(np.hypot(dx, dy))) if len(points) else math.inf


def scan_points(nav):
    """The lidar's points in base_link, without those well inside the body: its own arm or box
    (navigator._clear_along finds laser_x)."""
    nav._clear_ahead()
    s = nav.scan
    if s is None:
        return np.empty((0, 2))
    r = np.array(s.ranges)
    ang = s.angle_min + np.arange(len(r)) * s.angle_increment
    good = np.isfinite(r) & (r > s.range_min)
    x, y = (nav.laser_x or 0.0) + r * np.cos(ang), r * np.sin(ang)
    own = (np.abs(x) < nav.half_length - 0.05) & (np.abs(y) < nav.half_width - 0.05)
    return np.column_stack((x, y))[good & ~own]


def step_away(nav):
    """Drives straight away from what the lidar sees closer than TOUCH_M; False when nothing is that close."""
    points, body = scan_points(nav), (nav.half_length, nav.half_width)
    if room(points, 0.0, *body) >= TOUCH_M:
        return False
    ways = {1.0: nav._clear_ahead(), -1.0: nav._clear_behind()}
    sign = max(ways, key=lambda way: (round(room(points, way * STEP_M, *body), 1), ways[way]))
    nav.brake(False)
    nav._drive(sign * SPEED, STEP_M)
    return True


def clear_costmaps(robot):
    """Both costmaps cleared through their services, on a node of its own (the navigator's executor must not get
    new clients once it runs). Returns the ones that answered."""
    node = Node('unstick_costmaps', namespace=robot)
    cleared = []
    for name in COSTMAPS:
        client = node.create_client(ClearEntireCostmap, name)
        if not client.wait_for_service(timeout_sec=5.0):
            continue
        future = client.call_async(ClearEntireCostmap.Request())
        rclpy.spin_until_future_complete(node, future, timeout_sec=10.0)
        if future.done():
            cleared.append(name.split('/')[0])
    node.destroy_node()
    return cleared


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--robot', default='husky1')
    ap.add_argument('--seconds', type=float, default=40.0, help='longest drive to free space')
    args = ap.parse_args()
    rclpy.init()
    out = {'status': 'NOT_RECOVERED', 'cleared': [], 'escaped': None, 'moved_m': 0.0, 'error': ''}
    nav = None
    try:
        out['cleared'] = clear_costmaps(args.robot)
        nav = RobotNavigator(namespace=args.robot)
        if not nav.wait_until_ready(timeout=60.0):
            out['error'] = 'Nav2, the map or the robot position is not available'
            return nav, 2
        start = nav.pose(2.0)
        if start is not None and nav.in_keep_out(start):
            nav.brake(False)
            out['escaped'] = nav.escape_to_free_space(max_seconds=args.seconds)
            if nav.holding or nav.carrying_behind():
                nav.brake(True, park=True)
        elif start is not None and step_away(nav) and (nav.holding or nav.carrying_behind()):
            nav.brake(True, park=True)
        end = nav.pose(2.0)
        if start is not None and end is not None:
            out['moved_m'] = round(math.dist(start[:2], end[:2]), 2)
        ok = bool(out['cleared']) and out['escaped'] is not False
        out['status'] = 'RECOVERED' if ok else 'NOT_RECOVERED'
        if not ok:
            out['error'] = 'still inside the keep-out zone' if out['escaped'] is False else 'no costmap answered'
        return nav, 0 if ok else 1
    finally:
        print(json.dumps(out), flush=True)


def leave(nav, code):
    """Leave ROS as go_to.py does (M8): its spin thread joined, node and context gone, then os._exit. A plain exit
    printed "terminate called without an active exception" (H12, 2026-12-22), and after it /gazebo/model_states
    and the camera went silent for every new listener (no picture, the pose log empty for the rest of the run)."""
    sys.stdout.flush()
    sys.stderr.flush()
    late = threading.Timer(5.0, os._exit, (code,))      # never hang here
    late.daemon = True
    late.start()
    context = rclpy.get_default_context()
    if nav is not None:
        nav.executor.shutdown()
        nav._spin_thread.join(3.0)
        nav.node.destroy_node()
    rclpy.try_shutdown()
    del nav
    gc.collect()                                        # the last handles, or the context stays open
    context.destroy()
    os._exit(code)


if __name__ == '__main__':
    leave(*main())
