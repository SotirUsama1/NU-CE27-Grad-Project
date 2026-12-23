"""values.front: the nearest lidar hit straight ahead, and values.detours.tried after a REROUTE (2026-12-22)."""

import math

import pytest
from test_reroute import TASK, fleet
from test_stress_failures import services as postgres_redis_services

from stores.redis.blocked_spots import clear_spot
from stores.ros.scan_store import nearest_ahead
from tasks import detour_offer, front_scan

services = postgres_redis_services


def scan(**hits):  # 360 rays from -pi, every ray 8 m but the ones given (degrees: metres)
    ranges = [8.0] * 360
    for degrees, metres in hits.items():
        ranges[int(degrees.strip("d")) % 360] = metres
    step = 2 * math.pi / 360
    angles = {"angle_min": -math.pi, "angle_increment": step}
    return {"ranges": ranges, "range_min": 0.3, "range_max": 25.0, **angles}


def test_only_rays_ahead_count():
    # index 180 is straight ahead (angle 0); 170 = -10 degrees, 0 = behind
    assert nearest_ahead(scan(d170=1.2, d0=0.5)) == 1.2
    assert nearest_ahead(scan(d90=0.4)) == 8.0  # to the side
    assert nearest_ahead(scan(d180=None, d181=0.1)) == 8.0  # no echo, and under range_min


@pytest.mark.asyncio
async def test_a_failed_drive_gets_the_front_and_a_rerouted_one_the_way_it_tried(
    services, monkeypatch
):
    _, redis = services

    async def lidar(url, robot):
        return 2.4

    monkeypatch.setattr(front_scan, "front_distance", lidar)
    failure = {"values": {}}
    await front_scan.add_front(fleet(redis), "husky1", TASK, failure)
    assert failure["values"]["front"] == {"front_m": 2.4, "within_deg": 20.0}
    rerouted = {**TASK, "params": {"detour": {"label": "A", "spot": "spine_x", "via": [[1, 2]]}}}
    await detour_offer.add_detours(fleet(redis), "husky1", rerouted, failure)
    try:
        assert failure["values"]["detours"]["tried"] == {"label": "A", "spot": "spine_x"}
    finally:
        await clear_spot(redis, failure["values"]["detours"]["spot"]["near"])
