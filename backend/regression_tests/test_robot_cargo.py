"""C6 T021: WAIT_FOR_LOAD / WAIT_FOR_UNLOAD through the pick bridge (tasks/cargo.py, stores/ros/pick_store.py),
without robots: a fake picker and a fake rosbridge socket."""

import asyncio
import json

import pytest

from stores.ros import pick_store
from tasks.cargo import handle_cargo, pick_request


class FakePicker:
    def __init__(self, status, error=""):
        self.status, self.error, self.calls = status, error, []

    async def run(self, robot, box, mode, spot=None):
        self.calls.append((robot, box, mode, spot))
        return {"status": self.status, "error": self.error}


def task(primitive, target, item="box_a_037"):
    return {
        "id": "t1",
        "primitive_type": primitive,
        "target_node": target,
        "params": {"item": item},
    }


def test_pick_request_modes():
    assert pick_request("WAIT_FOR_LOAD", "box_a_037", "box_a_037") == ("pick", None)
    assert pick_request("WAIT_FOR_LOAD", "dock", "box_a_037") == ("pick", "dock")
    assert pick_request("WAIT_FOR_UNLOAD", "dock", "box_a_037") == ("conveyor", None)
    assert pick_request("WAIT_FOR_UNLOAD", "staging", "box_a_037") == ("floor", None)
    assert pick_request("WAIT_FOR_UNLOAD", "box_d_006", "box_a_037") == ("shelf", "box_d_006")


def test_a_pick_that_carries_completes_the_task():
    picker = FakePicker("CARRYING")
    failed, params = asyncio.run(handle_cargo(picker, "husky2", task("WAIT_FOR_LOAD", "box_a_037")))
    assert failed is None and params["pick_status"] == "CARRYING" and params["cargo_verified"]
    assert picker.calls == [("husky2", "box_a_037", "pick", None)]


def test_a_badly_placed_box_completes_but_is_not_verified():
    failed, params = asyncio.run(
        handle_cargo(FakePicker("PLACED_BADLY"), "husky2", task("WAIT_FOR_UNLOAD", "box_d_006"))
    )
    assert failed is None and not params["cargo_verified"]


@pytest.mark.parametrize("status", ["NOT_REACHABLE", "TOO_HEAVY", "DROPPED", "ERROR", "BUSY"])
def test_a_failed_pick_comes_back_as_a_pick_failure_with_its_reason(status):
    picker = FakePicker(status, "the arm could not reach the box")
    failed, _ = asyncio.run(handle_cargo(picker, "husky2", task("WAIT_FOR_LOAD", "box_a_037")))
    assert failed is not None and not failed.success and failed.action == "pick"
    assert failed.values["pick_status"] == status and failed.values["reason"].startswith(status)


class FakeSocket:
    """rosbridge: drops the first request (discovery), then answers STARTED and the result."""

    def __init__(self, status):
        self.status, self.sent, self.inbox = status, [], asyncio.Queue()

    async def send(self, raw):
        message = json.loads(raw)
        self.sent.append(message)
        requests = [m for m in self.sent if m["op"] == "publish"]
        if message["op"] == "publish" and len(requests) == 2:
            request = json.loads(message["msg"]["data"])
            for status in ("STARTED", self.status):
                data = json.dumps({**request, "status": status, "error": ""})
                await self.inbox.put(
                    json.dumps({"op": "publish", "topic": "/pick_result", "msg": {"data": data}})
                )

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await self.inbox.get()

    async def close(self):
        pass


def test_the_store_resends_until_started_and_returns_the_result(monkeypatch):
    socket = FakeSocket("CARRYING")

    async def connect(url):
        return socket

    monkeypatch.setattr(pick_store.websockets, "connect", connect)
    monkeypatch.setattr(pick_store, "RESEND_S", 0.05)
    result = asyncio.run(pick_store.PickStore("ws://x").run("husky2", "box_a_037", "pick"))
    assert result["status"] == "CARRYING"
    assert [m["op"] for m in socket.sent] == ["advertise", "subscribe", "publish", "publish"]
