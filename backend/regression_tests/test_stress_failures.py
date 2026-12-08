"""Regression coverage for the failures observed in the mixed-fleet stress run."""

import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import asyncpg
import httpx
import pytest
import pytest_asyncio

from helpers.config import get_settings
from helpers.dependencies import get_db, get_redis
from main import app
from models import Database
from stores.agents.graph import build_graph
from stores.agents.worker import MissionWorker
from stores.redis.RedisStore import (
    CHANNEL_MISSION_NEW,
    CHANNEL_NAV2_FAILURE,
    CHANNEL_SEGMENT_RELEASED,
    RedisStore,
)
from stores.ros.RosBridgeStore import GoalStatus, RosBridgeStore
from stores.topo import TopoGraphStore
from tasks.dispatcher import Dispatcher

BACKEND = Path(__file__).resolve().parents[1]


@pytest_asyncio.fixture
async def services():
    """Use a scratch PostgreSQL schema and an explicitly configured Redis instance."""
    database_url = os.environ.get("DATABASE_URL")
    redis_url = os.environ.get("REDIS_URL")
    if not database_url or not redis_url:
        pytest.skip("Set DATABASE_URL and REDIS_URL for the backend integration regressions")

    schema = f"stress_{uuid4().hex}"
    admin = await asyncpg.connect(database_url)
    db = Database()
    redis = RedisStore(redis_url)

    async def init(connection):
        await connection.set_type_codec(
            "jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads
        )

    try:
        await admin.execute(f"CREATE SCHEMA {schema}")
        db.pool = await asyncpg.create_pool(
            database_url, min_size=1, max_size=4, init=init, server_settings={"search_path": schema}
        )
        await db.pool.execute((BACKEND / "sql/schema.sql").read_text())
        await redis.connect()
        yield db, redis
    finally:
        await redis.disconnect()
        await db.disconnect()
        await admin.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        await admin.close()


class SilentNavigationSocket:
    def __init__(self):
        self.frames = []

    async def send(self, message):
        self.frames.append(json.loads(message))


class ExpiringBridge(RosBridgeStore):
    async def dispatch_navigate_to_node(self, namespace, node_id, **kwargs):
        return await super().dispatch_navigate_to_node(namespace, node_id, timeout=0.01, **kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("existing_tasks", [False, True])
async def test_pubsub_and_sweep_claim_parsed_mission_once(
    services, monkeypatch, caplog, existing_tasks
):
    db, redis = services
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    worker = MissionWorker(db=db, topo=topo, redis_client=redis)
    mission = await db.create_mission("Go to centre of zone B")
    mission_id = mission["id"]
    assert await db.record_mission_interpretation(
        mission_id, {"destination": "centre of zone B", "destination_node": "zone_b"}
    )
    earlier = []
    if existing_tasks:
        earlier = await db.create_tasks_batch(
            mission_id,
            [
                {"sequence_order": 1, "primitive_type": "NAVIGATE_TO", "target_node": "zone_b"},
                {"sequence_order": 2, "primitive_type": "REPORT_STATUS", "target_node": "zone_b"},
            ],
        )

    assert await worker.sweep_submitted_missions() == []
    assert (await db.get_mission(mission_id))["status"] == "PARSED"
    assert db.pool is not None
    await db.pool.execute(
        "UPDATE missions SET updated_at = NOW() - INTERVAL '1 minute' WHERE id = $1",
        mission_id,
    )

    create_tasks_batch = db.create_tasks_batch
    both_ready = asyncio.Event()
    calls = 0

    async def racing_batch(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            both_ready.set()
        await both_ready.wait()
        return await create_tasks_batch(*args, **kwargs)

    monkeypatch.setattr(db, "create_tasks_batch", racing_batch)
    listener_result, sweep_results = await asyncio.wait_for(
        asyncio.gather(
            worker.handle_message(
                {"channel": CHANNEL_MISSION_NEW, "data": {"mission_id": mission_id}}
            ),
            worker.sweep_submitted_missions(),
        ),
        timeout=5,
    )

    results = [*sweep_results, *([listener_result] if listener_result is not None else [])]
    assert calls == 2
    assert "Failed to process orphaned mission" not in caplog.text
    assert [result["status"] for result in results] == ["PLANNED"]
    assert (await db.get_mission(mission_id))["status"] == "PLANNED"
    tasks = await db.list_mission_tasks(mission_id)
    assert [(task["sequence_order"], task["primitive_type"]) for task in tasks] == [
        (1, "NAVIGATE_TO"),
        (2, "REPORT_STATUS"),
    ]
    if earlier:
        assert [task["id"] for task in tasks] == [task["id"] for task in earlier]
    assert await worker.sweep_submitted_missions() == []


@pytest.mark.asyncio
async def test_late_interpretation_cannot_overwrite_committed_plan(services, monkeypatch, caplog):
    db, redis = services
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    worker = MissionWorker(db=db, topo=topo, redis_client=redis)
    mission = await db.create_mission("Go to open floor near the start")
    mission_id = mission["id"]
    write_interpretation = db.record_mission_interpretation
    sweep_reached_write = asyncio.Event()
    release_sweep = asyncio.Event()
    calls = 0

    async def delay_first_interpretation(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            sweep_reached_write.set()
            await release_sweep.wait()
        return await write_interpretation(*args, **kwargs)

    monkeypatch.setattr(db, "record_mission_interpretation", delay_first_interpretation)
    sweep = asyncio.create_task(worker.sweep_submitted_missions())
    try:
        await asyncio.wait_for(sweep_reached_write.wait(), timeout=5)
        result = await worker.handle_message(
            {"channel": CHANNEL_MISSION_NEW, "data": {"mission_id": mission_id}}
        )
        assert result is not None and result["status"] == "PLANNED"
    finally:
        release_sweep.set()
        sweep_results = await sweep

    assert sweep_results == []
    assert "Failed to process orphaned mission" not in caplog.text
    current = await db.get_mission(mission_id)
    assert current is not None
    assert current["status"] == "PLANNED"
    assert current["plan"]["destination_node"] == "home"
    assert len(await db.list_mission_tasks(mission_id)) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("deliver_notification", [True, False])
async def test_timeout_escalates_and_closes_dependents(services, deliver_notification):
    db, redis = services
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    bridge = ExpiringBridge(url="ws://localhost", topo_graph=topo, redis_client=redis)
    socket = SilentNavigationSocket()
    bridge.ws = socket
    dispatcher = Dispatcher(db, redis, topo_graph=topo, rosbridge_client=bridge)
    worker = MissionWorker(db=db, topo=topo)
    robot = f"jackal_{uuid4().hex}"
    await db.register_robot(robot, current_node="dock")
    mission = await db.create_mission("Go to home", status="PLANNED")
    previous, failed, dependent = await db.create_tasks_batch(
        mission["id"],
        [
            {"sequence_order": 1, "primitive_type": "WAIT_FOR_LOAD", "target_node": "dock"},
            {"sequence_order": 2, "primitive_type": "NAVIGATE_TO", "target_node": "home"},
            {"sequence_order": 3, "primitive_type": "REPORT_STATUS", "target_node": "home"},
        ],
    )
    assert (await db.claim_next_task(robot))["id"] == previous["id"]
    await db.update_task_status(previous["id"], "COMPLETED", robot_id=robot)
    claimed = await db.claim_next_task(robot)
    assert claimed["id"] == failed["id"]
    await db.set_robot_status(robot, "BUSY")
    edge = f"lock:edge:stress:{uuid4().hex}"
    junction = f"stress:{uuid4().hex}"
    assert await redis.acquire_segment_lock(robot, [edge], junction, ttl=5)

    async with redis.redis.pubsub() as subscriber:
        await subscriber.subscribe(CHANNEL_NAV2_FAILURE)
        await subscriber.get_message(timeout=2)
        await dispatcher._execute_claimed_task(robot, claimed, [edge], junction, "dock")
        assert [frame["op"] for frame in socket.frames] == [
            "send_action_goal",
            "cancel_action_goal",
        ]
        assert socket.frames[0]["id"] == socket.frames[1]["id"]
        assert not await redis.redis.exists(edge, f"lock:junction:{junction}")
        message = await subscriber.get_message(ignore_subscribe_messages=True, timeout=2)
        assert message
        payload = json.loads(message["data"])
        assert payload["status"] == GoalStatus.STATUS_UNKNOWN and payload["timed_out"] is True
        assert (await db.get_mission(mission["id"]))["status"] == "PLANNED"

        if deliver_notification:
            result = await worker.handle_message(message)
            assert result["decision"] == "ESCALATE"
        else:
            await worker.sweep_pending_failures()
        assert await worker.handle_message(message) is None

    assert (await db.get_mission(mission["id"]))["status"] == "ESCALATED"
    assert (await db.get_robot(robot))["status"] == "MAINTENANCE"
    rows = await db.pool.fetch(
        "SELECT id, status, assigned_robot_id FROM tasks WHERE mission_id = $1 ORDER BY sequence_order",
        mission["id"],
    )
    assert [tuple(row.values()) for row in rows] == [
        (previous["id"], "COMPLETED", robot),
        (failed["id"], "FAILED", None),
        (dependent["id"], "CANCELED", None),
    ]
    assert not await db.list_pending_failures()


@pytest.mark.asyncio
async def test_dispatch_skips_blocked_task_and_retries_on_release(services, tmp_path):
    db, redis = services
    prefix = uuid4().hex
    source, blocked, free = (f"{prefix}_{name}" for name in ("source", "blocked", "free"))
    blocked_edge = f"lock:edge:{blocked}_{source}"
    free_edge = f"lock:edge:{free}_{source}"
    topo_file = tmp_path / "corridors.json"
    topo_file.write_text(
        json.dumps(
            {
                "nodes": {node: {"capacity": 1} for node in (source, blocked, free)},
                "edges": [
                    {"from": source, "to": target, "key": key, "weight": 1, "single_lane": True}
                    for target, key in ((blocked, blocked_edge), (free, free_edge))
                ],
            }
        )
    )
    topo = TopoGraphStore(str(topo_file)).ensure_loaded()
    dispatcher = Dispatcher(db, redis, topo, sweep_interval=60)
    await db.register_robot("husky", current_node=source)
    first = await db.create_mission("blocked", status="PLANNED")
    second = await db.create_mission("free", status="PLANNED")
    blocked_task = await db.create_task(first["id"], 1, "NAVIGATE_TO", blocked)
    dependent = await db.create_task(first["id"], 2, "REPORT_STATUS", blocked)
    free_task = await db.create_task(second["id"], 1, "NAVIGATE_TO", free)
    assert await redis.acquire_segment_lock("other", [blocked_edge], blocked, ttl=5)
    try:
        assert await dispatcher.dispatch_once() == 1
        assert (await db.get_task(blocked_task["id"]))["status"] == "PENDING"
        assert (await db.get_task(dependent["id"]))["status"] == "PENDING"
        assert (await db.get_task(free_task["id"]))["status"] == "CLAIMED"
        assert await redis.redis.get(free_edge) == "husky"
        assert dispatcher.stats["blocked"] == 1

        await db.update_task_status(free_task["id"], "COMPLETED", robot_id="husky")
        await db.release_busy_robot("husky")
        await redis.release_segment_lock("husky", [free_edge], free)
        await redis.release_segment_lock("other", [blocked_edge], blocked)
        assert await dispatcher.dispatch_once() == 0

        await dispatcher.start()
        for _ in range(100):
            if (await redis.redis.pubsub_numsub(CHANNEL_SEGMENT_RELEASED))[0][1]:
                break
            await asyncio.sleep(0.01)
        await redis.publish_segment_released(blocked)
        for _ in range(100):
            if (await db.get_task(blocked_task["id"]))["status"] == "CLAIMED":
                break
            await asyncio.sleep(0.01)
        assert (await db.get_task(blocked_task["id"]))["status"] == "CLAIMED"
        assert (await db.get_task(dependent["id"]))["status"] == "PENDING"
    finally:
        await dispatcher.stop()
        await redis.release_segment_lock("other", [blocked_edge], blocked)
        await redis.release_segment_lock("husky", [blocked_edge], blocked)
        await redis.release_segment_lock("husky", [free_edge], free)


@pytest.mark.asyncio
async def test_api_missions_ground_canonical_ids(services, monkeypatch):
    db, redis = services
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    worker = MissionWorker(db=db, topo=topo, redis_client=redis, llm=None)
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    monkeypatch.setitem(app.dependency_overrides, get_redis, lambda: redis)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"X-API-Key": get_settings().AUTH_API_KEY},
    ) as client:
        ids = {}
        for alias in (
            "home",
            "zone_a",
            "zone_b",
            "zone_c",
            "Zone-B",
            " ZONE C ",
            "centre of zone B",
            "box_a_037",
            "unknown floor 77",
        ):
            result = await client.post("/missions", json={"text": f"Go to {alias}"})
            assert result.status_code == 201
            ids[alias] = result.json()["id"]
        await worker.sweep_submitted_missions()
        expected = ["home", "zone_a", "zone_b", "zone_c", "zone_b", "zone_c", "zone_b", "box_a_037"]
        for mission_id, target in zip(ids.values(), expected):
            result = (await client.get(f"/missions/{mission_id}")).json()
            assert result["status"] == "PLANNED"
            assert result["tasks"][0]["primitive_type"] == "NAVIGATE_TO"
            assert result["tasks"][0]["target_node"] == target
        rejection = (await client.get(f"/missions/{ids['unknown floor 77']}")).json()
        assert rejection["status"] == "REJECTED"
        assert rejection["tasks"] == []


@pytest.mark.asyncio
async def test_replan_carries_retry_budget(services):
    db, _ = services
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    worker = MissionWorker(db=db, topo=topo)
    worker.graph = build_graph(db=db, topo=topo, max_retries=1)
    await db.register_robot("husky", current_node="dock")
    mission = await db.create_mission("Go to home", status="PLANNED")
    mission_id = mission["id"]
    await db.set_mission_plan(mission_id, {"mission_type": "NAVIGATE", "destination_node": "home"})
    await db.create_tasks_batch(
        mission_id,
        [
            {"sequence_order": 1, "primitive_type": "NAVIGATE_TO", "target_node": "home"},
            {"sequence_order": 2, "primitive_type": "REPORT_STATUS", "target_node": "home"},
        ],
    )

    for attempts, expected in enumerate(("REPLAN", "ESCALATE")):
        claimed = await db.claim_next_task("husky")
        assert (claimed["params"] or {}).get("attempts", 0) == attempts
        await db.set_robot_status("husky", "BUSY")
        failure = {
            "event_id": uuid4().hex,
            "mission_id": mission_id,
            "task_id": claimed["id"],
            "robot_id": "husky",
            "status": GoalStatus.STATUS_ABORTED,
            "reason": "Path blocked by obstacle",
            "attempts": attempts,
        }
        assert await db.record_task_failure(failure)
        message = {"channel": CHANNEL_NAV2_FAILURE, "data": json.dumps(failure)}
        assert (await worker.handle_message(message))["decision"] == expected
        assert await worker.handle_message(message) is None

    assert (await db.get_mission(mission_id))["status"] == "ESCALATED"
    assert [task["status"] for task in await db.list_mission_tasks(mission_id)] == [
        "FAILED",
        "CANCELED",
    ]


def map_path(*points):
    from stores.ros.RosBridgeStore import build_goal_pose

    return {"header": {"frame_id": "map"}, "poses": [build_goal_pose(x, y) for x, y in points]}


def test_physical_route_includes_crossings_and_unmapped_floor():
    from types import SimpleNamespace

    from stores.topo.path_reservations import PathReservations

    graph = SimpleNamespace(
        nodes={"a": {"x": 0, "y": -2}, "b": {"x": 0, "y": 2}},
        edges=[{"from": "a", "to": "b", "key": "lock:edge:a_b"}],
    )
    mapping = PathReservations(graph)
    crossing = mapping.segments(map_path((-5, 0), (5, 0)), (5, 0))[0]
    detour = mapping.segments(map_path((-5, 7), (5, 7)), (5, 7))[0]
    assert "lock:edge:a_b" in crossing
    assert "lock:edge:a_b" not in detour
    assert set(detour).isdisjoint(crossing)
    assert set(detour) & set(mapping.segments(map_path((3, 5), (3, 9)), (3, 9))[0])
    with pytest.raises(ValueError):
        mapping.segments(map_path((2, 2)), (4, 4))
    with pytest.raises(ValueError):
        mapping.segments({"header": {"frame_id": "odom"}, "poses": []}, (2, 2))


class PathSocket:
    """A controllable Nav2 action server at the rosbridge frame boundary."""

    def __init__(self, bridge):
        self.bridge = bridge
        self.frames = asyncio.Queue()

    async def send(self, message):
        await self.frames.put(json.loads(message))

    async def next(self, name):
        msg = await asyncio.wait_for(self.frames.get(), 3)
        assert msg.get("action", msg.get("service", "")).endswith("/" + name), msg
        return msg

    def finish(self, msg, status=GoalStatus.STATUS_SUCCEEDED, **values):
        self.bridge._route(
            {
                "op": "action_result",
                "id": msg["id"],
                "result": True,
                "status": status,
                "values": values,
            }
        )


@pytest.mark.asyncio
async def test_changed_nav2_path_rechecks_locks_and_dispatches_fallback(
    services, monkeypatch, record_property
):
    from helpers.dependencies import get_dispatcher
    from stores.topo.path_reservations import PathReservations

    db, redis = services
    topo = TopoGraphStore().ensure_loaded()
    bridge = RosBridgeStore(topo_graph=topo, redis_client=redis)
    socket = PathSocket(bridge)
    bridge.ws = socket
    dispatcher = Dispatcher(db, redis, topo, sweep_interval=60, rosbridge_client=bridge)
    # Prime the static index, just as the first route does in production.
    dispatcher._path_reservations = PathReservations(topo)
    monkeypatch.setitem(app.dependency_overrides, get_dispatcher, lambda: dispatcher)
    robot = "test_husky"
    await db.register_robot(robot, current_node="dock")
    first = await db.create_mission("home", status="PLANNED")
    nav = await db.create_task(first["id"], 1, "NAVIGATE_TO", "home")
    report = await db.create_task(first["id"], 2, "REPORT_STATUS", "home")
    other = await db.create_mission("zone_a", status="PLANNED")
    await db.create_task(other["id"], 1, "NAVIGATE_TO", "zone_a")
    home, zone = (bridge.node_xy(n) for n in ("home", "zone_a"))
    old = map_path((home[0] - 3, home[1]), home)
    alternate = map_path((home[0] - 3, home[1]), (home[0] + 8, home[1] + 8), home)
    old_keys = set(dispatcher._path_reservations.segments(old, home)[0])
    new_keys = set(dispatcher._path_reservations.segments(alternate, home)[0])
    foreign = next(k for k in new_keys - old_keys if k.startswith("lock:cell:"))
    commit_allowed = asyncio.Event()
    handoff = db.replace_blocked_task

    @asynccontextmanager
    async def hold_commit(*args):
        async with handoff(*args) as candidate:
            yield candidate
            await commit_allowed.wait()

    monkeypatch.setattr(db, "replace_blocked_task", hold_commit)
    acquire = redis.acquire_segment_lock
    rejected_at = None

    async def timed_acquire(*args, **kwargs):
        nonlocal rejected_at
        ok = await acquire(*args, **kwargs)
        if not ok:
            rejected_at = asyncio.get_running_loop().time()
        return ok

    monkeypatch.setattr(redis, "acquire_segment_lock", timed_acquire)
    await dispatcher.start()
    try:
        await redis.acquire_segment_lock("peer", [foreign], "peer_node", ttl=30)
        await dispatcher.dispatch_once()
        compute = await socket.next("compute_path_to_pose")
        socket.finish(compute, path=old)
        follow = await socket.next("follow_path")
        assert follow["args"]["path"] == old
        assert all(v == robot for v in await redis.redis.mget(sorted(old_keys)))
        probe = await socket.next("compute_path_to_pose")
        socket.finish(probe, path=alternate)
        stop = await socket.next("follow_path")
        assert stop["op"] == "cancel_action_goal" and stop["id"] == follow["id"]
        assert await redis.redis.exists(*old_keys) == len(old_keys)
        socket.finish(stop, GoalStatus.STATUS_CANCELED)
        replacement = await socket.next("compute_path_to_pose")
        assert not await redis.redis.exists(*old_keys)
        assert not await db.list_pending_failures()
        socket.finish(replacement, path=alternate)
        # A conflicting replacement must never reach FollowPath.
        fallback = await socket.next("compute_path_to_pose")
        assert rejected_at is not None
        fallback_ms = 1000 * (asyncio.get_running_loop().time() - rejected_at)
        record_property("fallback_ms", round(fallback_ms, 2))
        assert fallback_ms < 100
        assert fallback["args"]["goal"]["pose"]["position"]["x"] == zone[0]
        free_path = map_path(zone)
        socket.finish(fallback, path=free_path)
        assert (await db.get_task(nav["id"]))["status"] == "CLAIMED"
        assert socket.frames.empty()
        assert not await redis.redis.exists("lock:junction:zone_a")
        commit_allowed.set()
        active = await socket.next("follow_path")
        assert (await db.get_task(nav["id"]))["status"] == "PENDING"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"X-API-Key": get_settings().AUTH_API_KEY},
        ) as client:
            request = asyncio.create_task(client.post(f"/missions/{other['id']}/cancel"))
            stop = await socket.next("follow_path")
            assert stop["id"] == active["id"] and stop["op"] == "cancel_action_goal"
            assert await redis.redis.exists("lock:junction:zone_a")
            socket.finish(stop, GoalStatus.STATUS_CANCELED)
            response = await request
            assert response.status_code == 200 and response.json()["status"] == "CANCELED"
        assert not await redis.redis.exists(
            "lock:junction:zone_a", *dispatcher._path_reservations.segments(free_path, zone)[0]
        )
        assert await redis.redis.get(foreign) == "peer"
        assert (await db.get_task(report["id"]))["status"] == "PENDING"
    finally:
        commit_allowed.set()
        await dispatcher.stop()
        # A release wakes the still-eligible first mission.
        for execution in list(dispatcher._executions.values()):
            if execution.task and not execution.task.done():
                execution.task.cancel()
                await asyncio.gather(execution.task, return_exceptions=True)
        await redis.release_segment_lock("peer", [foreign], "peer_node")


@pytest.mark.asyncio
async def test_keyed_requests_queued_cancellation_and_report_without_lease(services, monkeypatch):
    from helpers.dependencies import get_dispatcher

    db, redis = services
    dispatcher = Dispatcher(db, redis, TopoGraphStore().ensure_loaded())
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    monkeypatch.setitem(app.dependency_overrides, get_redis, lambda: redis)
    monkeypatch.setitem(app.dependency_overrides, get_dispatcher, lambda: dispatcher)
    headers = {"X-API-Key": get_settings().AUTH_API_KEY, "Idempotency-Key": uuid4().hex}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", headers=headers
    ) as client:
        responses = await asyncio.gather(
            *(client.post("/missions", json={"text": "Go to dock"}) for _ in range(6))
        )
        assert all(r.status_code == 201 for r in responses)
        (mission,) = {r.json()["id"] for r in responses}
        assert (await client.post("/missions", json={"text": "Go to home"})).status_code == 409
        for status in ("SUBMITTED", "PARSED", "PLANNED"):
            mid = (
                mission
                if status == "SUBMITTED"
                else (await db.create_mission("queued", status=status))["id"]
            )
            if status == "PLANNED":
                await db.create_task(mid, 1, "NAVIGATE_TO", "dock")
            assert (await client.post(f"/missions/{mid}/cancel")).json()["status"] == "CANCELED"
            assert (await client.post(f"/missions/{mid}/cancel")).status_code == 200
            assert all(t["status"] == "CANCELED" for t in await db.list_mission_tasks(mid))
        await db.register_robot("reporter", "dock")
        mid = (await db.create_mission("report", status="PLANNED"))["id"]
        await db.create_task(mid, 1, "REPORT_STATUS", "dock")
        assert await redis.acquire_segment_lock("arriving", [], "dock", 10, 1)
        try:
            assert await dispatcher.dispatch_once() == 1
            await asyncio.gather(*(r.task for r in dispatcher._executions.values()))
            assert (await db.get_mission(mid))["status"] == "COMPLETED"
            assert await redis.redis.hexists("lock:junction:dock", "arriving")
            assert (await client.post(f"/missions/{mid}/cancel")).status_code == 409
        finally:
            await redis.release_segment_lock("arriving", [], "dock")


@pytest.mark.asyncio
async def test_startup_registration_reconnect_persists_telemetry(services, monkeypatch):
    from unittest.mock import AsyncMock

    import websockets

    from stores.ros.RosBridgeStore import build_goal_pose

    db, _ = services
    await db.register_robot("first")
    monkeypatch.setattr(Database, "create_instance", AsyncMock(return_value=db))
    for method in ("connect", "disconnect"):
        monkeypatch.setattr(db, method, AsyncMock())

    class SubscriptionSocket(SilentNavigationSocket):
        def __init__(self):
            super().__init__()
            self.messages = asyncio.Queue()

        async def close(self):
            await self.messages.put(None)

        async def __aiter__(self):
            while (msg := await self.messages.get()) is not None:
                yield json.dumps(msg)

    first, second = SubscriptionSocket(), SubscriptionSocket()
    monkeypatch.setattr(websockets, "connect", AsyncMock(side_effect=[first, second]))

    async def until(predicate):
        for _ in range(300):
            if await predicate():
                return
            await asyncio.sleep(0.01)
        pytest.fail("Telemetry or subscription did not arrive")

    async def subscribed(socket):
        return {f["topic"] for f in socket.frames} == {
            f"/{r}/{t}" for r in ("first", "second") for t in ("amcl_pose", "heartbeat")
        }

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"X-API-Key": get_settings().AUTH_API_KEY},
        ) as client:
            assert (await client.post("/robots", json={"robot_id": "second"})).status_code == 201
        for socket, value in ((first, 1), (second, 2)):
            await until(lambda socket=socket: subscribed(socket))
            for r in ("first", "second"):
                await socket.messages.put(
                    {
                        "op": "publish",
                        "topic": f"/{r}/amcl_pose",
                        "msg": {"pose": {"pose": build_goal_pose(value, 3)["pose"]}},
                    }
                )
                await socket.messages.put(
                    {
                        "op": "publish",
                        "topic": f"/{r}/heartbeat",
                        "msg": {"stamp": {"sec": value}, "frame_id": "home"},
                    }
                )

            async def persisted(value=value):
                robots = await db.list_all_robots()
                return all(
                    (r["x"], r["y"], r["sim_time_last_seen"]) == (value, 3, value) for r in robots
                )

            await until(persisted)
            if socket is first:
                await first.close()


@pytest.mark.asyncio
async def test_physical_watchdog_confirms_stop_before_releasing_route(services, monkeypatch):
    import tasks.dispatcher as dispatch_module
    from stores.topo.path_reservations import PathReservations

    db, redis = services
    graph = TopoGraphStore().ensure_loaded()
    bridge = RosBridgeStore(topo_graph=graph, redis_client=redis)
    socket = PathSocket(bridge)
    bridge.ws = socket
    dispatcher = Dispatcher(db, redis, graph, rosbridge_client=bridge)
    dispatcher._path_reservations = PathReservations(graph)
    monkeypatch.setattr(dispatch_module, "NAVIGATION_TIMEOUT_S", 0.25)
    await db.register_robot("jackal", "home")
    m = (await db.create_mission("go to dock", status="PLANNED"))["id"]
    t = await db.create_task(m, 1, "NAVIGATE_TO", "dock")
    await db.create_task(m, 2, "REPORT_STATUS", "dock")
    await dispatcher.dispatch_once()
    execution = dispatcher._executions[t["id"]]
    socket.finish(await socket.next("compute_path_to_pose"), path=map_path(bridge.node_xy("dock")))
    follow = await socket.next("follow_path")
    cancel = await socket.next("follow_path")
    assert cancel["op"] == "cancel_action_goal" and cancel["id"] == follow["id"]
    keys = [*execution.lease.edge_keys, "lock:junction:dock"]
    assert await redis.redis.exists(*keys) == len(keys)
    socket.finish(cancel, GoalStatus.STATUS_CANCELED)
    await execution.task
    [failure] = await db.list_pending_failures()
    assert failure["timed_out"] and failure["status"] == GoalStatus.STATUS_UNKNOWN
    assert not await redis.redis.exists(*keys)
    await MissionWorker(db=db, topo=graph).sweep_pending_failures()
    assert (await db.get_mission(m))["status"] == "ESCALATED"


@pytest.mark.asyncio
async def test_intermediate_junction_capacity_is_atomic_and_released(services):
    _, redis = services
    via = {"crossing": 1}
    route = ["lock:cell:3:7"]
    assert await redis.acquire_segment_lock("peer", [], "crossing", 5, 1)
    try:
        assert not await redis.acquire_segment_lock("owner", route, "end", 5, via_junctions=via)
        assert not await redis.redis.exists(*route, "lock:junction:end")
        await redis.release_segment_lock("peer", [], "crossing")
        assert await redis.acquire_segment_lock("owner", route, "end", 5, via_junctions=via)
        assert await redis.renew_segment_lease("owner", route, 5, "end", tuple(via))
    finally:
        await redis.release_segment_lock("owner", route, "end", tuple(via))
        await redis.release_segment_lock("peer", [], "crossing")
    assert not await redis.redis.exists(*route, "lock:junction:end", "lock:junction:crossing")
