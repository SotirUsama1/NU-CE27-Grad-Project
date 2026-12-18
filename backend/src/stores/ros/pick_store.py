"""PICK / PLACE on the robots (C6 T021): asks the fleet's pick_bridge node (Sim pick_bridge.py) over rosbridge
to run pick.py, and waits for its status. Its own WebSocket, apart from RosBridgeStore's. A request on /pick_request is sent again every RESEND_S until the
bridge answers STARTED (the first one after an advertise can be lost to ROS discovery); the result comes on
/pick_result with the request's id.
"""

from __future__ import annotations

import asyncio
import json
from uuid import uuid4

import websockets
from websockets.exceptions import WebSocketException

REQUEST, RESULT, TYPE = "/pick_request", "/pick_result", "std_msgs/msg/String"
RESEND_S, TRIES = 3.0, 5


class PickStore:
    def __init__(self, url: str, timeout_s: float = 1800.0) -> None:
        self.url, self.timeout_s = url, timeout_s
        self.ws = None
        self._lock = asyncio.Lock()
        self._started: dict[str, asyncio.Event] = {}
        self._results: dict[str, asyncio.Future] = {}
        self._recv_task: asyncio.Task | None = None

    async def _connect(self):
        async with self._lock:
            if self.ws is None:
                self.ws = ws = await websockets.connect(self.url)
                await ws.send(json.dumps({"op": "advertise", "topic": REQUEST, "type": TYPE}))
                await ws.send(json.dumps({"op": "subscribe", "topic": RESULT, "type": TYPE}))
                self._recv_task = asyncio.create_task(self._receive(ws))
            return self.ws

    async def _receive(self, ws) -> None:
        try:
            async for raw in ws:
                message = json.loads(raw)
                if message.get("op") == "publish" and message.get("topic") == RESULT:
                    self._on_result(json.loads((message.get("msg") or {}).get("data") or "{}"))
        except (OSError, WebSocketException, ValueError):
            pass
        finally:
            self.ws = None
            for future in self._results.values():
                if not future.done():
                    future.set_result({"status": "ERROR", "error": "rosbridge connection closed"})

    def _on_result(self, result: dict) -> None:
        request_id = str(result.get("id"))
        if result.get("status") == "STARTED":
            if request_id in self._started:
                self._started[request_id].set()
            return
        future = self._results.get(request_id)
        if future is not None and not future.done():
            future.set_result(result)

    async def run(self, robot: str, box: str, mode: str, spot: str | None = None) -> dict:
        """mode pick | floor | conveyor | shelf (onto the spot of box ``spot``); the bridge's result, status ERROR when
        nothing answers."""
        request = {"id": str(uuid4()), "robot": robot, "box": box, "mode": mode}
        if spot:
            request["spot"] = spot
        started = self._started[request["id"]] = asyncio.Event()
        future = self._results[request["id"]] = asyncio.get_running_loop().create_future()
        publish = json.dumps(
            {"op": "publish", "topic": REQUEST, "msg": {"data": json.dumps(request)}}
        )
        try:
            ws = await self._connect()
            for _ in range(TRIES):
                await ws.send(publish)
                waiter = asyncio.ensure_future(started.wait())
                await asyncio.wait(
                    [waiter, future], timeout=RESEND_S, return_when="FIRST_COMPLETED"
                )
                waiter.cancel()
                if started.is_set() or future.done():
                    return await asyncio.wait_for(future, self.timeout_s)
            return {**request, "status": "ERROR", "error": "the pick bridge does not answer"}
        except TimeoutError:
            return {
                **request,
                "status": "ERROR",
                "error": f"no result within {self.timeout_s:.0f} s",
            }
        except (OSError, WebSocketException) as exc:
            return {**request, "status": "ERROR", "error": f"rosbridge: {exc}"}
        finally:
            self._started.pop(request["id"], None)
            self._results.pop(request["id"], None)

    async def close(self) -> None:
        if self.ws is not None:
            await self.ws.close()
