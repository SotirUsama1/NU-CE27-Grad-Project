"""Run benchmark cases through the worker, queue, dispatcher, and Nav2 boundary."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any, cast

from helpers.fleet import fleet_catalog
from models import Database
from stores.agents.graph import build_graph
from stores.agents.interpretation import extract_json
from stores.agents.worker import MissionWorker
from stores.redis.RedisStore import CHANNEL_MISSION_NEW, RedisStore
from stores.ros.RosBridgeStore import GoalStatus, NavigationResult, RosBridgeStore, build_goal_pose
from stores.topo import TopoGraphStore
from stores.topo.path_reservations import PathReservations
from tasks.dispatcher import Dispatcher

from .metrics import as_metrics, score
from .planning import (
    EXPECTATIONS,
    ScriptedPlanner,
    control_dag,
    evaluate_parallelism,
    evaluate_plan,
    evaluate_rejection,
    evaluate_runtime,
    first_plan,
    ground_steps,
    rows_as_steps,
)
from .scenarios import Fault, Scenario
from .trace import (
    RAW_LIMIT,
    build_trace,
    planning_outcome,
    rejection_reason,
    rejection_reason_ok,
    task_rows,
)

FLEET = ("husky1", "husky2", "jackal1")
TERMINAL = {"COMPLETED", "REJECTED", "ESCALATED", "CANCELED"}


@dataclass(frozen=True)
class Ablation:
    use_llm: bool
    retries: int = 0
    closed_loop: bool = False
    targeted_retrieval: bool = False
    # C5 harness controls: a scripted planner answers with the case's hand-authored DAG ("parallel" or
    # "sequential"), through the real validator, graph and dispatcher.
    scripted: str | None = None


CONFIGS = {
    "M0_RULE_BASED": Ablation(False),
    "M1_LLM_OPEN_LOOP": Ablation(True),
    "M2_CYBERSCAPE_FULL": Ablation(True, retries=2, closed_loop=True, targeted_retrieval=True),
    "CONTROL_PARALLEL": Ablation(True, targeted_retrieval=True, scripted="parallel"),
    "CONTROL_SEQUENTIAL": Ablation(True, targeted_retrieval=True, scripted="sequential"),
}


class MeasuredLLM:
    def __init__(self, llm: Any, timeout_s: float):
        self.llm = llm
        self.timeout_s = timeout_s
        self.planning = True
        self.calls = 0
        self.tokens = 0
        self.proposed_steps = 0
        self.errors: list[str] = []
        self.call_log: list[dict] = []
        # every call in full: the exact messages the model received and its whole answer (benchmark artifact)
        self.full_calls: list[dict] = []

    async def ainvoke(self, messages):
        self.calls += 1
        phase = "planning" if self.planning else "execution"
        start = time.perf_counter()
        try:
            response = await asyncio.wait_for(self.llm.ainvoke(messages), self.timeout_s)
        except Exception as exc:
            self.errors.append(type(exc).__name__)
            self.call_log.append(
                {
                    "phase": phase,
                    "outcome": type(exc).__name__,
                    "latency_ms": (time.perf_counter() - start) * 1000,
                }
            )
            self.full_calls.append(
                {"phase": phase, "outcome": type(exc).__name__, "messages": _messages(messages)}
            )
            if self.planning:
                self.proposed_steps += 1
            raise
        latency_ms = (time.perf_counter() - start) * 1000
        usage = getattr(response, "usage_metadata", None) or {}
        if not usage:
            usage = (getattr(response, "response_metadata", None) or {}).get("token_usage") or {}
        tokens = {
            "input": int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0),
            "output": int(usage.get("output_tokens") or usage.get("completion_tokens") or 0),
            "total": int(usage.get("total_tokens") or 0),
        }
        self.tokens += tokens["total"]
        raw = response.content if isinstance(response.content, str) else json.dumps(response.content)
        try:
            parsed = extract_json(response.content)
        except (TypeError, ValueError):
            parsed = None
        self.call_log.append(
            {
                "phase": phase,
                "outcome": "ok",
                "latency_ms": latency_ms,
                "tokens": tokens,
                "json_ok": parsed is not None,
                "raw": raw[:RAW_LIMIT],
                "raw_truncated": len(raw) > RAW_LIMIT,
            }
        )
        self.full_calls.append(
            {
                "phase": phase,
                "outcome": "ok",
                "latency_ms": latency_ms,
                "tokens": tokens,
                "messages": _messages(messages),
                "raw": raw,
            }
        )
        if self.planning:
            steps = parsed.get("steps", []) if parsed is not None else None
            self.proposed_steps += len(steps) if isinstance(steps, list) else 1
        return response


def _messages(messages: Any) -> list[list[str]]:
    """Chat messages as [role, content] pairs (tuples or LangChain message objects)."""
    out = []
    for message in messages or []:
        if isinstance(message, (tuple, list)) and len(message) == 2:
            out.append([str(message[0]), str(message[1])])
        else:
            out.append(
                [str(getattr(message, "type", "")), str(getattr(message, "content", message))]
            )
    return out


def capture_states(worker: MissionWorker) -> list[dict]:
    """Keep every final graph state the worker produces (planning and failure handling)."""
    states: list[dict] = []

    def wrap(handler):
        async def wrapped(data):
            result = await handler(data)
            if result:
                states.append(result)
            return result

        return wrapped

    worker._handle_mission = wrap(worker._handle_mission)  # type: ignore[method-assign]
    worker._handle_failure = wrap(worker._handle_failure)  # type: ignore[method-assign]
    return states


class PathSocket:
    """Respond to rosbridge action frames without bypassing path reservation."""

    def __init__(
        self, bridge: RosBridgeStore, topo: TopoGraphStore, fault: Fault | None, excluded: set[str]
    ):
        self.bridge = bridge
        self.topo = topo
        self.fault = fault
        self.excluded = excluded
        self.positions: dict[str, str] = {robot: "home" for robot in FLEET}
        self.controllers: dict[str, asyncio.Task] = {}
        self.nodes_by_xy = {
            (float(node["x"]), float(node["y"])): key for key, node in topo.nodes.items()
        }
        if fault and fault.node:
            node = topo.node(fault.node)
            self.nodes_by_xy[(float(node["x"]), float(node["y"]))] = fault.node

    def _finish(self, goal_id, status, **values):
        self.bridge._route(
            {
                "op": "action_result",
                "id": goal_id,
                "result": True,
                "status": status,
                "values": values,
            }
        )

    def _node(self, stamped_pose: dict) -> str:
        position = stamped_pose["pose"]["position"]
        return self.nodes_by_xy[(position["x"], position["y"])]

    async def _follow(self, goal_id: str, robot: str, node: str):
        try:
            await asyncio.sleep(0.035)
            reason = navigation_fault(self.fault, robot, node)
            if reason:
                self._finish(goal_id, GoalStatus.STATUS_ABORTED, reason=reason)
            else:
                self.positions[robot] = node
                self._finish(goal_id, GoalStatus.STATUS_SUCCEEDED)
        finally:
            self.controllers.pop(goal_id, None)

    async def send(self, payload: str):
        frame = json.loads(payload)
        if frame["op"] == "cancel_action_goal":
            task = self.controllers.pop(frame["id"], None)
            if task is not None:
                task.cancel()
                self._finish(frame["id"], GoalStatus.STATUS_CANCELED)
            return
        if frame["op"] != "send_action_goal":
            return
        robot, action = frame["action"].strip("/").split("/", 1)
        args = frame["args"]
        if action == "compute_path_to_pose":
            target = self._node(args["goal"])
            try:
                route = self.topo.shortest_path(self.positions[robot], target, self.excluded)
            except (ValueError, KeyError):
                self._finish(frame["id"], GoalStatus.STATUS_ABORTED, reason="No path")
                return
            self._finish(
                frame["id"],
                GoalStatus.STATUS_SUCCEEDED,
                path={
                    "header": {"frame_id": "map"},
                    "poses": [
                        build_goal_pose(self.topo.nodes[key]["x"], self.topo.nodes[key]["y"])
                        for key in route
                    ],
                },
            )
        elif action == "follow_path":
            target = self._node(args["path"]["poses"][-1])
            self.controllers[frame["id"]] = asyncio.create_task(
                self._follow(frame["id"], robot, target)
            )

    async def close(self):
        pending = list(self.controllers.values())
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)


def navigation_fault(fault: Fault | None, robot: str, target: str) -> str:
    if (
        fault
        and fault.kind == "nav2_abort"
        and fault.node == target
        and (fault.robot_id is None or robot == fault.robot_id)
    ):
        return fault.reason
    return ""


class FaultDispatcher(Dispatcher):
    def __init__(self, *args, fault: Fault | None, gazebo: bool, **kwargs):
        super().__init__(*args, **kwargs)
        self.fault = fault
        self.gazebo = gazebo

    async def _run_primitive(self, robot_id, task, lease, source_node, execution):
        fault = self.fault
        if fault and task["target_node"] == fault.node:
            if fault.kind == "block_inspection" and task["primitive_type"] == "INSPECT_ZONE":
                redis = self.redis.redis
                assert redis is not None
                await redis.set(f"sim:zone_blocked:{fault.node}", "1")
            if self.gazebo and task["primitive_type"] == "NAVIGATE_TO":
                reason = navigation_fault(fault, robot_id, task["target_node"])
                if reason:
                    return NavigationResult(
                        f"benchmark:{task['id']}",
                        "follow_path",
                        GoalStatus.STATUS_ABORTED,
                        False,
                        {"reason": reason},
                    )
        return await super()._run_primitive(robot_id, task, lease, source_node, execution)


async def _run_tasks(db, worker, dispatcher, mission_id, timeout_s) -> dict:
    deadline = time.monotonic() + timeout_s
    while True:
        mission = await db.get_mission(mission_id)
        if mission["status"] in TERMINAL:
            return mission
        if time.monotonic() >= deadline:
            return {**mission, "status": "TIMED_OUT"}
        await worker.sweep_pending_failures()
        await dispatcher.dispatch_once()
        await asyncio.sleep(0.02)


async def run_case(
    db: Database,
    redis: RedisStore,
    topo: TopoGraphStore,
    scenario: Scenario,
    config_id: str,
    *,
    llm: Any = None,
    mode: str = "sim_mock",
    rosbridge_url: str = "ws://localhost:9090",
    llm_timeout_s: float = 30.0,
    execution_timeout_s: float = 30.0,
    fleet_specs: bool = True,
    reservations: PathReservations | None = None,
    box_facts: bool = True,
    planner_prompt: str = "default",
) -> dict:
    """Run one case in a benchmark-owned database schema with a clean fleet.

    ``box_facts``: give the planner the catalog facts of the boxes the mission names (C5 grounding arm).
    ``planner_prompt``: planner prompt variant ("c5_easy": the C5 easy-box iteration)."""
    config = CONFIGS[config_id]
    if config.scripted:
        llm = ScriptedPlanner(control_dag(scenario.id, sequential=config.scripted == "sequential"))
    if config.use_llm and llm is None:
        raise ValueError(f"{config_id} requires an LLM")
    pool = db.pool
    client = redis.redis
    assert pool is not None and client is not None
    await pool.execute("DELETE FROM missions; DELETE FROM robots")
    catalog = fleet_catalog() if fleet_specs else {}
    for robot_id in FLEET:
        profile = catalog.get(robot_id)
        if profile is None:
            await db.register_robot(robot_id, "home")
        else:
            await db.register_robot(
                robot_id, "home", profile["robot_type"], profile["capabilities"], profile["specs"]
            )

    fault = scenario.fault
    excluded: set[str] = set()
    if fault and fault.kind == "maintenance" and fault.robot_id:
        await db.set_robot_status(fault.robot_id, "MAINTENANCE")
    if fault and fault.kind == "quarantine":
        excluded = {edge["key"] for edge in topo.neighbors(fault.node)}
        await redis.set_quarantine(fault.node, sorted(excluded))

    measured = MeasuredLLM(llm, llm_timeout_s) if config.use_llm else None
    graph = build_graph(
        db=db,
        topo=topo,
        llm=measured,
        redis_client=redis,
        enable_closed_loop_patch=config.closed_loop,
        validator_max_retries=config.retries,
        targeted_retrieval=config.targeted_retrieval,
        box_facts=box_facts,
        planner_prompt=planner_prompt,
    )
    worker = MissionWorker(db=db, topo=topo, redis_client=redis, graph=graph)
    states = capture_states(worker)
    bridge = RosBridgeStore(url=rosbridge_url, topo_graph=topo, redis_client=redis)
    dispatcher = FaultDispatcher(
        db,
        redis,
        topo,
        excluded_edges=excluded,
        rosbridge_client=bridge,
        fault=fault,
        gazebo=(mode == "gazebo"),
    )
    dispatcher._path_reservations = reservations
    try:
        if mode == "gazebo":
            await asyncio.wait_for(bridge.connect(), 10)
            for robot_id in FLEET:
                await bridge.subscribe_robot(robot_id)
        else:
            bridge.ws = cast(Any, PathSocket(bridge, topo, fault, excluded))
        mission_id = (await db.create_mission(scenario.text))["id"]
        start = time.perf_counter()
        await worker.handle_message(
            {"channel": CHANNEL_MISSION_NEW, "data": {"mission_id": mission_id}}
        )
        plan_latency = (time.perf_counter() - start) * 1000
        if measured is not None:
            measured.planning = False

        mission = await _run_tasks(db, worker, dispatcher, mission_id, execution_timeout_s)
        tasks = await db.list_mission_tasks(mission_id)
        robots = await db.list_all_robots()
        attempts, rule_rejection = planning_outcome(states)
        metrics = score(
            scenario,
            mission,
            tasks,
            robots,
            calls=measured.calls if measured else 0,
            tokens=measured.tokens if measured else 0,
            proposed=measured.proposed_steps if measured else 0,
            plan_latency_ms=plan_latency,
            rejection_reason_ok=rejection_reason_ok(
                scenario.rejection_terms, mission["status"], attempts, rule_rejection
            ),
        )
        full_calls = measured.full_calls if measured else []
        planning = (
            evaluate_case(
                scenario.id,
                topo=topo,
                status=mission["status"],
                mission=mission,
                tasks=tasks,
                violations=metrics.capability_violations,
                attempts=attempts,
                rule_rejection=rule_rejection,
                full_calls=full_calls,
            )
            if scenario.id in EXPECTATIONS
            else None
        )
        return {
            "scenario": scenario.id,
            "config": config_id,
            "box_facts": box_facts,
            "planner_prompt": planner_prompt,
            "expected": scenario.expected,
            "status": mission["status"],
            "metrics": as_metrics(metrics),
            **({"planning": planning} if planning is not None else {}),
            # written to a side file by run_benchmark (full model messages and answers, all task rows)
            "artifact": {
                "llm_calls": full_calls,
                "task_rows": task_rows(tasks),
                "plan": mission.get("plan"),
            },
            "llm_errors": measured.errors if measured else [],
            "trace": build_trace(
                expected=scenario.expected,
                status=mission["status"],
                success=metrics.SR == 1,
                states=states,
                tasks=tasks,
                mission=mission,
                llm_calls=measured.call_log if measured else [],
                rejection_terms=scenario.rejection_terms,
            ),
        }
    finally:
        # Stop any remaining controller goals before releasing the bridge.
        running = list(dispatcher._executions.values())
        for execution in running:
            execution.cancel_requested.set()
        await asyncio.gather(
            *(run.task for run in running if run.task is not None), return_exceptions=True
        )
        for execution in running:
            if execution.stopped:
                await dispatcher._release_stopped_execution(execution)
        await bridge.disconnect()
        if fault and fault.kind == "quarantine":
            await redis.clear_quarantine(fault.node, sorted(excluded))
        if fault and fault.kind == "block_inspection":
            await client.delete(f"sim:zone_blocked:{fault.node}")


def evaluate_case(
    case: str,
    *,
    topo: TopoGraphStore,
    status: str,
    mission: dict,
    tasks: list[dict],
    violations: int,
    attempts: list[dict],
    rule_rejection: str | None,
    full_calls: list[dict],
) -> dict:
    """The C5 verdicts of one planning case (benchmarks/planning.py); never fed back to the system."""
    expectation = EXPECTATIONS[case]
    first = first_plan(full_calls)
    first_steps = first.get("steps") if first else None
    timed_out = bool(attempts) and attempts[0].get("exception") == "TimeoutError"
    result: dict = {
        "first_response": (
            "timeout"
            if timed_out
            else "none"
            if first is None
            else "infeasible"
            if first.get("infeasible_reason") and not first_steps
            else "plan"
        ),
        "attempts": len(attempts),
        "validator_retries": max(0, len(attempts) - 1),
    }
    if expectation.reject_box:
        result["rejection"] = evaluate_rejection(
            expectation,
            status=status,
            task_count=len(tasks),
            reason=rejection_reason(attempts, rule_rejection) if status == "REJECTED" else None,
            attempts=attempts,
            first=first,
            rule_rejection=rule_rejection,
        )
        result["plan_ok"] = result["rejection"]["ok"]
        return result
    result["plan_first"] = (
        evaluate_plan(ground_steps(first_steps, topo), expectation)
        if isinstance(first_steps, list) and first_steps
        else {"ok": False, "first_failed": f"first_response_{result['first_response']}"}
    )
    accepted = (mission.get("plan") or {}).get("steps")
    if status != "REJECTED" and (accepted or tasks):
        result["plan_accepted"] = evaluate_plan(accepted or rows_as_steps(tasks), expectation)
    else:
        result["plan_accepted"] = {
            "ok": False,
            "first_failed": "rejected" if status == "REJECTED" else "no_plan",
        }
    result["runtime"] = evaluate_runtime(tasks, expectation, status=status, violations=violations)
    result["parallelism"] = evaluate_parallelism(tasks, expectation)
    return result
