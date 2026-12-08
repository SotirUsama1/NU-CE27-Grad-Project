#!/usr/bin/env python3
"""Start ROSBridge with Nav2 action types loaded before its goal threads run."""

from pathlib import Path
from runpy import run_path

from ament_index_python.packages import get_package_prefix
from nav2_msgs.action import ComputePathToPose, FollowPath, NavigateToPose
from rclpy.type_support import check_for_type_support

if __name__ == '__main__':
    # Humble loads the action's request and response types lazily. Concurrent
    # first goals can see the parent type before its nested types are ready.
    for action in (NavigateToPose, ComputePathToPose, FollowPath):
        check_for_type_support(action)
    executable = Path(get_package_prefix('rosbridge_server')) / 'lib/rosbridge_server/rosbridge_websocket'
    run_path(str(executable), run_name='__main__')
