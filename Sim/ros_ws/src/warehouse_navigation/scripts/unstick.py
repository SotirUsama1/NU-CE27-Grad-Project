#!/usr/bin/env python3
"""Get a stuck robot going again, for the backend (C7 US3): clear its Nav2 costmaps, then, if it stands inside
the planner's keep-out zone near a wall or rack, drive it slowly to free space (RobotNavigator.escape_to_free_space,
the same move go_to.py makes between its tries). The backend then sends its drive again.

  ros2 run warehouse_navigation unstick.py --robot jackal1

Prints one JSON line: {"status": "RECOVERED" | "NOT_RECOVERED", "cleared": [...], "escaped": bool | null,
"moved_m": float, "error": str}. escaped is null when the robot was already in free space.
"""
import argparse
import json
import math

import rclpy
from nav2_msgs.srv import ClearEntireCostmap
from rclpy.node import Node

from warehouse_nav.navigator import RobotNavigator

COSTMAPS = ('global_costmap/clear_entirely_global_costmap', 'local_costmap/clear_entirely_local_costmap')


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
            return 2
        start = nav.pose(2.0)
        if start is not None and nav.in_keep_out(start):
            nav.brake(False)
            out['escaped'] = nav.escape_to_free_space(max_seconds=args.seconds)
            if nav.holding or nav.carrying_behind():
                nav.brake(True, park=True)
        end = nav.pose(2.0)
        if start is not None and end is not None:
            out['moved_m'] = round(math.dist(start[:2], end[:2]), 2)
        ok = bool(out['cleared']) and out['escaped'] is not False
        out['status'] = 'RECOVERED' if ok else 'NOT_RECOVERED'
        if not ok:
            out['error'] = 'still inside the keep-out zone' if out['escaped'] is False else 'no costmap answered'
        return 0 if ok else 1
    finally:
        print(json.dumps(out), flush=True)
        if nav is not None:
            nav.shutdown()
        rclpy.try_shutdown()


if __name__ == '__main__':
    raise SystemExit(main())
