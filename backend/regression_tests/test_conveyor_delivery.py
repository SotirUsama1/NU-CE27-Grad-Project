"""A box delivered to the dock goes onto the conveyor, not onto the floor beside it (tasks/cargo.py)."""

import asyncio

import pytest
from test_robot_cargo import FakePicker, task

from tasks.cargo import handle_cargo


@pytest.mark.parametrize(
    ("status", "verified"),
    [("PLACED_ON_CONVEYOR", True), ("PLACED", False), ("PLACED_BADLY", False)],
)
def test_a_delivery_to_the_dock_counts_only_on_the_conveyor(status, verified):
    """PLACED: pick.py could not reach the belt and put the box on the floor beside it."""
    picker = FakePicker(status)
    failed, params = asyncio.run(handle_cargo(picker, "mir1", task("WAIT_FOR_UNLOAD", "dock")))
    assert failed is None and params["cargo_verified"] is verified
    assert picker.calls == [("mir1", "box_a_037", "conveyor", None)]
