"""C2b follow-up (review of 22117bd): one box per load step, the planner's own payload kept across a split,
re-derived requirements persisted with a recovery patch, and the fleet catalog found in the packaged layout."""

import json
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fleet_with_ur5e import REAL
from test_stress_failures import BACKEND
from test_stress_failures import services as postgres_redis_services

from controllers.RobotController import RobotController
from helpers import fleet as fleet_module
from helpers.box_catalog import PLANNER_PAYLOAD, box_conflicts, derive_requirements
from helpers.config import get_settings
from helpers.fleet import fleet_catalog
from stores.agents.dag_recovery import (
    DAGPatch,
    _cargo_patch_errors,
    _own_constraints,
    validate_patch,
)
from stores.agents.interpretation import PlannedMissionDAG, TaskRequirements
from stores.agents.steps import plan_steps
from stores.agents.validator import (
    cargo_group,
    planner_plan,
    robot_meets_requirements,
    validate_dag,
)
from stores.agents.worker import MissionWorker
from stores.redis.RedisStore import CHANNEL_MISSION_NEW, CHANNEL_NAV2_FAILURE
from stores.ros.RosBridgeStore import GoalStatus, NavigationResult
from stores.topo import TopoGraphStore
from tasks.dispatcher import Dispatcher

services = postgres_redis_services


@pytest.fixture(scope="module")
def topo():
    return TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()


def real_fleet():
    return [
        {"id": robot_id, "status": "IDLE", "current_node": "home", **profile}
        for robot_id, profile in REAL.items()
    ]


def step(key, primitive, node, parents=(), *, group="g1", capability="CARRY", **params):
    return {
        "step_key": key,
        "primitive_type": primitive,
        "target_node": node,
        "required_capability": capability,
        "affinity_group": group,
        "depends_on": list(parents),
        "params": params,
    }


def cargo(box, destination="zone_a", *, group="g1", prefix="", after=(), item=None, **load):
    """pick -> load -> drive -> unload of one box; ``load`` params go on the load step only."""
    item = box if item is None else item
    return [
        step(prefix + "pick", "NAVIGATE_TO", box, after, group=group),
        step(
            prefix + "load", "WAIT_FOR_LOAD", box, [prefix + "pick"], group=group, item=item, **load
        ),
        step(prefix + "drive", "NAVIGATE_TO", destination, [prefix + "load"], group=group),
        step(
            prefix + "unload",
            "WAIT_FOR_UNLOAD",
            destination,
            [prefix + "drive"],
            group=group,
            item=item,
        ),
    ]


def plan(*steps):
    return PlannedMissionDAG.model_validate({"mission_summary": "Move boxes", "steps": list(steps)})


def eligible(params, capability="CARRY"):
    need = TaskRequirements.model_validate(params)
    return [r["id"] for r in real_fleet() if robot_meets_requirements(r, capability, need)]


class FixtureLLM:
    def __init__(self, *replies):
        self.replies = list(replies)

    async def ainvoke(self, messages):
        return SimpleNamespace(content=self.replies.pop(0))


class Navigation:
    def __init__(self, abort):
        self.abort = abort

    async def dispatch_navigate_to_node(self, namespace, node_id, **kwargs):
        reason = self.abort.get((namespace, node_id))
        return NavigationResult(
            goal_id=f"nav:{namespace}:{node_id}",
            status=GoalStatus.STATUS_ABORTED if reason else GoalStatus.STATUS_SUCCEEDED,
            success=not reason,
            action="navigate_to_pose",
            values={"reason": reason} if reason else {},
        )


async def register_real_fleet(db):
    await db.pool.execute("DELETE FROM missions; DELETE FROM robots")
    for robot_id, profile in REAL.items():
        await db.register_robot(
            robot_id, "home", profile["robot_type"], profile["capabilities"], profile["specs"]
        )


async def submit(services, monkeypatch, text, *, llm=None, abort=None):
    db, redis = services
    await register_real_fleet(db)
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0)
    worker = MissionWorker(db=db, topo=topo, redis_client=redis, llm=llm)
    result = await worker.handle_message({"channel": CHANNEL_MISSION_NEW, "data": {"text": text}})
    dispatcher = Dispatcher(db, redis, topo, rosbridge_client=Navigation(abort or {}))
    return result, worker, dispatcher


async def run_step(db, dispatcher, key, robot):
    task = await db.claim_next_task(robot)
    assert task and task["step_key"] == key, task
    await db.set_robot_status(robot, "BUSY")
    current = (await db.get_robot(robot))["current_node"]
    await dispatcher._execute_claimed_task(robot, task, [], None, current)


async def tasks_of(db, mission_id):
    return {row["step_key"]: row for row in await db.list_mission_tasks(mission_id)}


async def claimable(db, robot_id):
    """Whether ``robot_id`` can claim anything now; the claim is rolled back (nothing changes)."""
    async with db.pool.acquire() as conn:
        transaction = conn.transaction()
        await transaction.start()
        try:
            row = await db._claim_candidate(conn, robot_id, [])
        finally:
            await transaction.rollback()
    # a rule-path (legacy) task has no step_key: name it by its sequence order
    return None if row is None else row["step_key"] or f"#{row['sequence_order']}"


def patch_reply(cancel, add):
    return json.dumps(
        {
            "decision": "PATCH_DAG",
            "reason": "Recover the cargo",
            "patch": {"cancel_step_keys": cancel, "add_steps": add},
        }
    )


# --- 1. one box per load step ---------------------------------------------------------------------------


def test_a_load_step_naming_two_boxes_conflicts_but_an_alias_does_not():
    [error] = box_conflicts(cargo("box_a_032", item="box_a_037"))
    assert "box_a_032 (A-032)" in error and "box_a_037 (A-037)" in error
    for target, item in (
        ("box_a_037", "box_a_037"),
        ("box_a_037", "A-037"),
        ("box_a_037", " Box a-037 "),
        ("box_a_032", "crate one"),  # the item names no catalog box
        ("dock", "A-037"),  # the target is no box
    ):
        assert box_conflicts(cargo(target, item=item)) == [], (target, item)


def test_llm_path_rejects_a_load_step_naming_two_boxes(topo):
    grounded, errors = validate_dag(
        plan(*cargo("box A-032", item="box_a_037")), topo, real_fleet(), []
    )
    assert grounded is None
    assert any("box_a_032" in error and "box_a_037" in error for error in errors), errors
    # the same box by ID and by label is one box: accepted
    grounded, errors = validate_dag(plan(*cargo("box_a_037", item="A-037")), topo, real_fleet(), [])
    assert errors == [] and grounded is not None
    assert grounded["steps"][1]["params"]["box"]["id"] == "box_a_037"


@pytest.mark.asyncio
async def test_both_paths_reject_two_boxes_with_no_dispatchable_task(services, monkeypatch):
    db, _ = services
    conflicting = json.dumps(
        {"mission_summary": "Move A-037", "steps": cargo("box_a_032", "dock", item="box_a_037")}
    )
    llm = FixtureLLM(*[conflicting] * (get_settings().VALIDATOR_MAX_RETRIES + 1))
    rejected = {}
    for path, text, model in (
        ("llm", "Move box A-037 to the dock.", llm),
        ("rule", "move box A-037 from box A-032 to dock", None),
    ):
        result, _, _ = await submit(services, monkeypatch, text, llm=model)
        assert result is not None
        mission = await db.get_mission(result["mission_id"])
        rejected[path] = mission
        assert mission["status"] == "REJECTED", (path, mission)
        assert await db.list_mission_tasks(result["mission_id"]) == [], path
        for robot_id in REAL:
            assert await claimable(db, robot_id) is None, (path, robot_id)
    assert not llm.replies  # every retry saw the same conflict
    errors = rejected["llm"]["plan"]["validation_errors"]
    assert any("box_a_032" in e and "box_a_037" in e for e in errors), errors

    # a matching ID/label pair still plans (rule path: the source is the box the item names)
    result, _, _ = await submit(services, monkeypatch, "move box A-037 from box_a_037 to dock")
    assert result is not None and result["status"] == "PLANNED"
    load = next(t for t in result["tasks"] if t["primitive_type"] == "WAIT_FOR_LOAD")
    assert load["params"]["box"]["id"] == "box_a_037"


def test_rule_path_conflict_check_reads_the_steps_it_would_persist():
    """The rule path grounds "A-03" to box_a_030 by containment; an item naming box A-037 now conflicts."""
    steps = plan_steps(
        {
            "item": "box A-037",
            "source_node": "box_a_030",
            "destination_node": "dock",
            "mission_type": "TRANSPORT",
        }
    )
    [error] = box_conflicts(steps)
    assert "box_a_030 (A-030)" in error and "box_a_037 (A-037)" in error


# --- 2. the planner's own payload survives a split ----------------------------------------------------


def a037_with_c107(**load):
    """One group: A-037 (2 kg, the planner asks 7 kg on its load) then C-107 (8 kg, off rack)."""
    return cargo("box_a_037", prefix="a_", **load) + cargo(
        "box_c_107", prefix="c_", after=["a_unload"]
    )


def test_derivation_records_the_planners_payload_beside_the_groups():
    derived = {
        row["step_key"]: row["params"]
        for row in derive_requirements(a037_with_c107(min_payload_kg=7), cargo_group)
    }
    assert derived["a_load"]["min_payload_kg"] == 8.0  # the group's effective minimum
    assert derived["a_load"][PLANNER_PAYLOAD] == 7  # what the planner asked of this step
    assert derived["a_pick"][PLANNER_PAYLOAD] is None
    # deriving the stored rows again changes nothing (the group's 8 never becomes the planner's)
    again = derive_requirements(
        derive_requirements(a037_with_c107(min_payload_kg=7), cargo_group), cargo_group
    )
    assert {row["step_key"]: row["params"] for row in again} == derived


def test_a_split_keeps_the_planners_payload_and_frees_a_light_box():
    old = derive_requirements(a037_with_c107(min_payload_kg=7), cargo_group)
    by_key = {row["step_key"]: row for row in old}
    assert _own_constraints(by_key["a_load"], old)["params"]["min_payload_kg"] == 7
    assert _own_constraints(by_key["a_unload"], old)["params"]["min_payload_kg"] == 2.0
    removed = [row for row in old if row["primitive_type"] in ("WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD")]

    def split(**load):
        added = derive_requirements(
            cargo("box_a_037", group="g2", prefix="x_", **load)
            + cargo("box_c_107", group="g3", prefix="y_"),
            cargo_group,
        )
        return [
            row for row in added if row["primitive_type"] in ("WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD")
        ]

    assert _cargo_patch_errors(removed, [], split(), [], old[0])  # A-037 would drop to 2 kg
    kept_7 = split(min_payload_kg=7)
    assert _cargo_patch_errors(removed, [], kept_7, [], old[0]) == []
    assert eligible(kept_7[0]["params"]) == ["husky1", "mir1"]  # husky2 (5 kg) stays out
    # with no planner payload the light box returns to its own 2 kg
    plain = derive_requirements(
        cargo("box_a_037", prefix="a_") + cargo("box_c_107", prefix="c_", after=["a_unload"]),
        cargo_group,
    )
    removed = [
        row for row in plain if row["primitive_type"] in ("WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD")
    ]
    assert _cargo_patch_errors(removed, [], split(), [], plain[0]) == []
    assert eligible(split()[0]["params"]) == ["husky1", "mir1", "husky2"]


def test_a_row_stored_before_the_planners_payload_was_recorded_keeps_its_payload():
    """22117bd rows carry only the effective minimum: the replacement keeps it (conservative)."""
    legacy = derive_requirements(a037_with_c107(min_payload_kg=7), cargo_group)
    for row in legacy:
        row["params"].pop(PLANNER_PAYLOAD, None)
    load = next(row for row in legacy if row["step_key"] == "a_load")
    own = _own_constraints(load, legacy)["params"]
    assert own["min_payload_kg"] == 8.0
    assert own["required_shelf_levels"] == [2]  # shelf keys are the box's own: always recoverable


def test_a_planner_cannot_write_the_reserved_key(topo):
    forged = cargo("box_a_037", **{"min_payload_kg": 7, PLANNER_PAYLOAD: None})
    forged[0]["params"]["min_payload_kg"] = 7  # the entry carries it too (one robot does the group)
    # validate_dag trusts a stored key (kept rows): a forged one would drop the planner's 7 kg to 2 kg...
    trusted, _ = validate_dag(plan(*forged), topo, real_fleet(), [])
    assert trusted is not None and trusted["steps"][1]["params"]["min_payload_kg"] == 2.0
    # ...so the planner-facing entry points (validator node, recovery patch) strip it first
    grounded, errors = validate_dag(planner_plan(plan(*forged)), topo, real_fleet(), [])
    assert errors == [] and grounded is not None
    load = grounded["steps"][1]["params"]
    assert load[PLANNER_PAYLOAD] == 7 and load["min_payload_kg"] == 7


@pytest.mark.asyncio
async def test_split_through_the_database_keeps_7_kg_and_husky2_cannot_claim(services, monkeypatch):
    """PATCH_DAG on the live path: husky1 fails on the way to A-037; the group is split in two."""
    db, _ = services
    steps = a037_with_c107(min_payload_kg=7)
    split = cargo("box_a_037", group="g2", prefix="x_", min_payload_kg=7) + cargo(
        "box_c_107", group="g3", prefix="y_"
    )
    split[0]["params"]["min_payload_kg"] = 7  # the group's robot is chosen at its entry
    cancel = [s["step_key"] for s in steps if s["step_key"] != "a_pick"]
    weak = [
        dict(s, params={k: v for k, v in s["params"].items() if k != "min_payload_kg"})
        for s in split
    ]
    llm = FixtureLLM(
        json.dumps({"mission_summary": "Move two boxes", "steps": steps}),
        patch_reply(cancel, weak),  # A-037 would drop to 2 kg: refused, the supervisor retries
        patch_reply(cancel, split),
    )
    result, worker, dispatcher = await submit(
        services,
        monkeypatch,
        "Move box A-037 and box C-107 to zone A.",
        llm=llm,
        abort={("husky1", "box_a_037"): "Robot motor fault"},
    )
    assert result and result["status"] == "PLANNED"
    mission_id = result["mission_id"]
    before = await tasks_of(db, mission_id)
    assert before["a_load"]["params"]["min_payload_kg"] == 8.0
    assert before["a_load"]["params"][PLANNER_PAYLOAD] == 7
    assert await claimable(db, "husky2") is None  # 8 kg group: husky2 (5 kg) never could start it

    await run_step(db, dispatcher, "a_pick", "husky1")
    [event] = await db.list_pending_failures()
    outcome = await worker.handle_message({"channel": CHANNEL_NAV2_FAILURE, "data": event})
    assert outcome and outcome["decision"] == "PATCH_DAG"
    assert not llm.replies  # the weakened patch was refused first

    after = await tasks_of(db, mission_id)
    assert {after[k]["status"] for k in cancel} == {"CANCELED"}
    assert after["x_load"]["params"]["min_payload_kg"] == 7
    assert after["x_load"]["params"][PLANNER_PAYLOAD] == 7
    assert after["x_pick"]["params"]["min_payload_kg"] == 7
    assert after["x_unload"]["params"]["min_payload_kg"] == 2.0
    assert after["y_pick"]["params"]["min_payload_kg"] == 8.0
    assert await claimable(db, "husky2") is None  # 5 kg: neither replacement group
    assert await claimable(db, "husky1") == "x_pick"


# --- 3. a patch persists what it validated ------------------------------------------------------------


def scout_then_a037():
    """jackal1 scouts the dock (it will fail); group g1 carries A-037 (2 kg), still all PENDING."""
    return [
        step("scout", "NAVIGATE_TO", "dock", group="scout", capability="INSPECT"),
        *cargo("box_a_037", prefix="a_"),
    ]


def add_c107():
    """The patch: a fresh scout target and C-107 (8 kg) added to the pending group g1."""
    return [
        step("scout2", "NAVIGATE_TO", "zone_b", group="scout2", capability="INSPECT"),
        *cargo("box_c_107", prefix="c_", after=["a_unload"]),
    ]


async def failed_scout(services, monkeypatch, *replies):
    db, _ = services
    llm = FixtureLLM(
        json.dumps({"mission_summary": "Scout, move A-037", "steps": scout_then_a037()}), *replies
    )
    result, worker, dispatcher = await submit(
        services,
        monkeypatch,
        "Scout the dock and move box A-037 to zone A.",
        llm=llm,
        abort={("jackal1", "dock"): "Goal at dock unreachable"},
    )
    assert result and result["status"] == "PLANNED"
    await run_step(db, dispatcher, "scout", "jackal1")
    [event] = await db.list_pending_failures()
    return result["mission_id"], worker, event


@pytest.mark.asyncio
async def test_an_accepted_patch_raises_the_pending_group_it_extends(services, monkeypatch):
    db, _ = services
    mission_id, worker, event = await failed_scout(
        services, monkeypatch, patch_reply([], add_c107())
    )
    before = await tasks_of(db, mission_id)
    assert before["a_pick"]["params"]["min_payload_kg"] == 2.0
    assert await claimable(db, "husky2") == "a_pick"  # today's group: 2 kg

    outcome = await worker.handle_message({"channel": CHANNEL_NAV2_FAILURE, "data": event})
    assert outcome and outcome["decision"] == "PATCH_DAG"
    after = await tasks_of(db, mission_id)
    for key in ("a_pick", "a_load", "a_drive", "a_unload", "c_pick", "c_load"):
        assert after[key]["params"]["min_payload_kg"] == 8.0, key
        assert after[key]["status"] == "PENDING", key
    assert after["a_load"]["params"]["box"]["id"] == "box_a_037"  # the rest of the row is kept
    assert await claimable(db, "husky2") is None
    assert await claimable(db, "husky1") == "a_pick"
    [record] = (await db.get_mission(mission_id))["plan"]["supervisory_history"]
    assert set(record["updated_task_ids"]) == {
        before[k]["id"] for k in ("a_pick", "a_load", "a_drive", "a_unload")
    }


@pytest.mark.asyncio
async def test_a_patch_whose_rows_changed_since_validation_commits_nothing(services, monkeypatch):
    db, _ = services
    mission_id, _, event = await failed_scout(services, monkeypatch)
    mission = await db.get_mission(mission_id)
    tasks = await db.list_mission_tasks(mission_id)
    failure = {**event}
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    fleet = [
        {
            f: r.get(f)
            for f in ("id", "robot_type", "status", "current_node", "capabilities", "specs")
        }
        for r in await db.list_all_robots()
    ]
    validated, errors = validate_patch(
        DAGPatch.model_validate({"add_steps": add_c107()}, strict=False),
        mission,
        tasks,
        failure,
        topo,
        fleet,
        [],
    )
    assert errors == [] and validated is not None
    assert {change["params"]["min_payload_kg"] for change in validated["update_params"]} == {8.0}
    snapshot = await db.pool.fetch("SELECT id, status, params FROM tasks ORDER BY sequence_order")

    # a row changes between validation and commit (a concurrent attempt count): nothing is applied
    a_pick = next(t for t in tasks if t["step_key"] == "a_pick")
    await db.increment_task_attempts(a_pick["id"])
    rows = await db.apply_dag_patch(mission_id, failure, **validated, reason="stale")
    assert rows == []
    now = {r["id"]: r for r in await db.pool.fetch("SELECT id, status, params FROM tasks")}
    assert len(now) == len(snapshot)  # no inserted step
    for row in snapshot:
        params = dict(now[row["id"]]["params"])
        if row["id"] == a_pick["id"]:
            params.pop("attempts")
        assert (now[row["id"]]["status"], params) == (row["status"], row["params"])
    assert "supervisory_history" not in (await db.get_mission(mission_id))["plan"]
    [still] = await db.list_pending_failures()
    assert still["event_id"] == event["event_id"]  # the failure is still open for a fresh decision
    assert await claimable(db, "husky2") == "a_pick"


@pytest.mark.asyncio
async def test_a_claimed_group_entry_is_raised_too_and_stays_raised_when_released(
    services, monkeypatch
):
    """Review round 1: husky1 holds the group's entry (CLAIMED) when the patch lands; released later (unclaim,
    retry), the entry must not reopen at 2 kg for husky2, which could then start and deadlock the group."""
    db, _ = services
    mission_id, worker, event = await failed_scout(
        services, monkeypatch, patch_reply([], add_c107())
    )
    task = await db.claim_next_task("husky1")
    assert task and task["step_key"] == "a_pick"
    await db.set_robot_status("husky1", "BUSY")
    outcome = await worker.handle_message({"channel": CHANNEL_NAV2_FAILURE, "data": event})
    assert outcome and outcome["decision"] == "PATCH_DAG"
    after = await tasks_of(db, mission_id)
    assert after["a_pick"]["status"] == "CLAIMED"
    assert after["a_pick"]["assigned_robot_id"] == "husky1"
    assert after["a_pick"]["params"]["min_payload_kg"] == 8.0
    await db.unclaim_task(after["a_pick"]["id"])
    await db.set_robot_status("husky1", "IDLE")
    assert await claimable(db, "husky2") is None
    assert await claimable(db, "husky1") == "a_pick"


# --- 4. the fleet catalog in the packaged layout --------------------------------------------------------


def test_fleet_catalog_resolves_from_the_working_directory_first(tmp_path, monkeypatch):
    """The image runs from /app with data/ there and the package in site-packages."""
    (tmp_path / "data").mkdir()
    only = {"robots": {"husky7": REAL["husky1"]["parts"]}}
    (tmp_path / "data/fleet_specs.json").write_text(json.dumps(only))
    monkeypatch.chdir(tmp_path)
    fleet_module._load.cache_clear()
    try:
        assert list(fleet_catalog()) == ["husky7"]
    finally:
        fleet_module._load.cache_clear()
    monkeypatch.undo()
    assert list(fleet_catalog()) == ["husky1", "jackal1", "mir1"]


def test_fleet_specs_path_override_is_kept(tmp_path, monkeypatch):
    custom = tmp_path / "elsewhere.json"
    custom.write_text(json.dumps({"robots": {"lifter": REAL["husky2"]["parts"]}}))
    monkeypatch.setattr(get_settings(), "FLEET_SPECS_PATH", str(custom))
    fleet_module._load.cache_clear()
    try:
        assert list(fleet_catalog()) == ["lifter"]
    finally:
        fleet_module._load.cache_clear()


class _RecordingDB:
    def __init__(self):
        self.calls = []

    async def register_robot(self, *args, **kwargs):
        self.calls.append((args, kwargs))

    async def get_robot(self, robot_id):
        return {"id": robot_id, "status": "IDLE", "current_node": "home"}


@pytest.mark.asyncio
async def test_explicit_registration_never_reads_the_fleet_catalog(monkeypatch):
    def unreadable(robot_id):
        raise FileNotFoundError("data/fleet_specs.json")

    monkeypatch.setattr("controllers.RobotController.fleet_profile", unreadable)
    recorder = _RecordingDB()
    db = cast(Any, recorder)  # a stand-in for Database: only the calls matter
    specs = {"max_payload_kg": 25}
    await RobotController().register_robot(
        "husky1", "home", db, robot_type="husky", capabilities=["NAVIGATE"], specs=specs
    )
    assert recorder.calls == [(("husky1", "home", "husky", ["NAVIGATE"], specs), {})]
    with pytest.raises(FileNotFoundError):  # the catalog form still needs the catalog
        await RobotController().register_robot("husky1", "home", db)
