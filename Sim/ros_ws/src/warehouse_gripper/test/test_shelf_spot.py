"""A box for a named shelf place goes to that rack, not to the nearest one. In a 2 m aisle mir1 put A-042 onto the rack
across it 5 times out of 6 (2026-12-24) and said PLACED. Run with python3 in the ROS image (warehouse_navigation built)."""
import math
import os
import sys
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, os.environ.get('PICK_DIR') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
import pick  # noqa: E402

LEVELS = pick.SHELF_LEVELS['ur10e']


def robot(x, y, yaw):
    base = np.eye(4)
    base[:2, :2] = [[math.cos(yaw), -math.sin(yaw)], [math.sin(yaw), math.cos(yaw)]]
    base[:2, 3] = x, y
    return SimpleNamespace(world_base=base, hx=0.40)


def refused(task, spot):
    try:
        pick.shelf_of_spot(task, spot, LEVELS)
    except pick.NotReachable as error:
        return str(error)
    raise AssertionError(f'{spot} was accepted')


def test_the_rack_asked_for_and_not_the_nearest_one():
    for x, yaw in ((2.27, 0.0), (2.37, 1.6), (2.52, 0.1), (2.27, 3.1)):     # the arrival poses of the runs
        _, where = pick.shelf_of_spot(robot(x, 4.25, yaw), 'box_A_042', LEVELS)
        assert (where['rack'], where['side'], where['level']) == ('rack_a2_1', 1, 2)
    assert pick.shelf_behind(robot(2.37, 4.25, 1.6), 2)[1]['rack'] == 'rack_a3_1'      # what happened


def test_a_robot_that_is_not_there_is_told_to_drive():
    assert 'drive to shelf_box_A_042' in refused(robot(-0.66, 4.2, 3.14), 'box_A_042')     # the rack's other side
    assert 'drive to shelf_box_A_042' in refused(robot(2.27, 0.4, 0.0), 'box_A_042')       # far along the aisle
    assert 'no shelf place' in refused(robot(2.27, 4.2, 0.0), 'box_A_999')


if __name__ == '__main__':
    for name, test in list(globals().items()):
        if name.startswith('test_'):
            test()
            print('ok', name)
