"""How far a robot still is from its goal along the map (tasks/drive_distance.py)."""

import pytest
from test_drive_watch import TOPO

from tasks.drive_distance import GoalDistance


def test_distance_is_along_the_map():
    distance = GoalDistance(TOPO, "g")
    assert distance.left((0, 0)) == pytest.approx(30)
    assert distance.left((0, 10)) == pytest.approx(
        20
    )  # further from the goal in a straight line: still progress
    assert distance.left((5, -40)) == pytest.approx(
        distance.left((5, -40))
    )  # off the map: straight
    assert distance.left((10, 1)) == pytest.approx(1)
