"""The camera picture of a drive that failed for good: when it is taken and where it is kept
(tasks/obstacle_picture.py). How the supervisor sees it: test_picture_prompt.py."""

import json
from types import SimpleNamespace

import pytest

from stores.ros.RosBridgeStore import GoalStatus
from tasks import obstacle_picture

NAV = {"primitive_type": "NAVIGATE_TO", "target_node": "dock_a", "params": {}}
ABORTED = SimpleNamespace(action="follow_path", status=GoalStatus.STATUS_ABORTED)


def failure(**values):
    return {"robot_id": "husky1", "values": values}


class FakeRedis:
    def __init__(self, fail=False):
        self.data, self.fail = {}, fail

    async def set(self, key, value, ex):
        if self.fail:
            raise ConnectionError("redis down")
        self.data[key] = value

    async def get(self, key):
        return self.data.get(key)


@pytest.mark.parametrize(
    ("task", "values", "expected"),
    [
        (
            NAV,
            {"recovery": {"ran": True, "success": True}},
            False,
        ),  # the unstick helped: retry first
        (NAV, {"recovery": {"ran": True, "success": False}}, True),
        (NAV, {"recovery": {"ran": False}}, True),  # no unstick available
        (
            NAV,
            {"recovery": {"success": True}, "closed": True},
            True,
        ),  # something stands on the goal
        (
            {**NAV, "params": {"attempts": 1}},
            {"recovery": {"success": True}},
            True,
        ),  # failed before
        ({"primitive_type": "WAIT_FOR_LOAD", "params": {}}, {}, False),  # not a drive
    ],
)
def test_when_a_picture_is_taken(task, values, expected):
    assert obstacle_picture.last_resort(task, ABORTED, failure(**values)) is expected


def dispatcher(redis):
    return SimpleNamespace(
        rosbridge_client=SimpleNamespace(url="ws://fleet:9090"), redis=SimpleNamespace(redis=redis)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("png", "fail", "stored"),
    [(b"\x89PNG-1", False, True), (None, False, False), (b"x", True, False)],
)
async def test_the_picture_goes_to_redis_and_the_failure_names_it(
    monkeypatch, tmp_path, png, fail, stored
):
    monkeypatch.setattr(obstacle_picture.get_settings(), "CAMERA_PICTURE_DIR", str(tmp_path))
    asked = []

    async def take(url, robot, timeout_s):
        asked.append((url, robot, timeout_s))
        return png

    monkeypatch.setattr(obstacle_picture, "take_picture", take)
    redis, lost = FakeRedis(fail), failure(recovery={"success": False})
    await obstacle_picture.add_picture(dispatcher(redis), "husky1", NAV, ABORTED, lost)
    camera = lost["values"]["camera"]
    assert (
        asked == [("ws://fleet:9090", "husky1", 20.0)]
        and camera["seconds"] >= 0
        and camera["robot"] == "husky1"
    )
    assert (camera["picture"] is not None) is stored
    if stored:  # only the id is in the failure; the picture itself is in Redis
        assert redis.data == {f"camera:picture:{camera['picture']}": "iVBORy0x"}
        assert "iVBOR" not in json.dumps(lost)
