"""C2b: a box's mass, shelf level and size at the shelf decide which robot may load and carry it."""

import json
from datetime import datetime, timedelta

import pytest
from test_stress_failures import BACKEND
from test_stress_failures import services as postgres_redis_services

from benchmarks import box_feasibility
from benchmarks.metrics import score
from benchmarks.runtime import run_case
from benchmarks.scenarios import SCENARIOS, Scenario, load, unload
from helpers import box_catalog as catalog_module
from helpers.box_catalog import (
    box_catalog,
    box_conflicts,
    box_requirements,
    derive_requirements,
    find_box,
)
from helpers.config import get_settings
from helpers.fleet import fleet_catalog
from models.eligible_sql import ROBOT_ELIGIBLE_SQL
from stores.agents.dag_recovery import _cargo_patch_errors, _preserves_constraints
from stores.agents.interpretation import PlannedMissionDAG, TaskRequirements
from stores.agents.steps import plan_steps
from stores.agents.validator import cargo_group, robot_meets_requirements, validate_dag
from stores.topo import TopoGraphStore
from stores.topo.path_reservations import PathReservations

services = postgres_redis_services
SCENARIO_BY_ID = {case.id: case for case in SCENARIOS}
SHELF = {"shelf_levels": [2], "max_shelf_box_m": {"width": 0.6, "depth": 0.5}}
A037 = {
    "min_payload_kg": 2.0,
    "required_shelf_levels": [2],
    "shelf_box_depth_m": 0.4,
    "shelf_box_width_m": 0.5,
}


@pytest.fixture(scope="module")
def topo():
    return TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()


def real_fleet(status="IDLE"):
    return [
        {"id": robot_id, "status": status, "current_node": "home", **profile}
        for robot_id, profile in fleet_catalog().items()
    ]


def step(key, primitive, node, parents=(), *, group="cargo", params=None):
    return {
        "step_key": key,
        "primitive_type": primitive,
        "target_node": node,
        "required_capability": "CARRY",
        "affinity_group": group,
        "depends_on": list(parents),
        "params": dict(params or {}),
    }


def cargo(box, destination="dock", *, group="cargo", prefix="", **params):
    item = {"item": box, **params}
    return [
        step(prefix + "pick", "NAVIGATE_TO", box, group=group, params=params),
        step(prefix + "load", "WAIT_FOR_LOAD", box, [prefix + "pick"], group=group, params=item),
        step(prefix + "drive", "NAVIGATE_TO", destination, [prefix + "load"], group=group),
        step(
            prefix + "unload",
            "WAIT_FOR_UNLOAD",
            destination,
            [prefix + "drive"],
            group=group,
            params={"item": box},
        ),
    ]


def plan(*steps):
    return PlannedMissionDAG.model_validate({"mission_summary": "Move a box", "steps": list(steps)})


# --- one rule: the Python predicate ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("specs", "need", "eligible"),
    [
        (SHELF, {"required_shelf_levels": [2]}, True),
        (SHELF, {"required_shelf_levels": [3]}, False),
        (SHELF, {"required_shelf_levels": [2, 3]}, False),
        ({"shelf_levels": [1, 2, 3]}, {"required_shelf_levels": [2, 3]}, True),
        (SHELF, {"shelf_box_depth_m": 0.5}, True),
        (SHELF, {"shelf_box_depth_m": 0.78}, False),
        (SHELF, {"shelf_box_width_m": 0.6}, True),
        (SHELF, {"shelf_box_width_m": 0.85}, False),
        # a profile that states no shelf limit is not constrained by it (generic profiles)
        ({}, {"required_shelf_levels": [5], "shelf_box_depth_m": 9, "shelf_box_width_m": 9}, True),
        ({"shelf_levels": [2]}, {"shelf_box_width_m": 9}, True),
        # a stated but malformed limit fails closed
        ({"shelf_levels": "2"}, {"required_shelf_levels": [2]}, False),
        ({"shelf_levels": None}, {"required_shelf_levels": [2]}, False),
        ({"shelf_levels": [True]}, {"required_shelf_levels": [1]}, False),
        ({"max_shelf_box_m": 0.6}, {"shelf_box_width_m": 0.1}, False),
        ({"max_shelf_box_m": {"width": "0.6"}}, {"shelf_box_width_m": 0.1}, False),
        ({"max_shelf_box_m": {"width": True}}, {"shelf_box_width_m": 0.1}, False),
        ({"max_shelf_box_m": {"width": 0.6}}, {"shelf_box_depth_m": 0.1}, False),
        # keys that are not asked for are not checked
        ({"shelf_levels": "bad", "max_shelf_box_m": "bad"}, {}, True),
    ],
)
def test_shelf_predicate(specs, need, eligible):
    robot = {"capabilities": ["CARRY"], "specs": specs}
    requirements = TaskRequirements.model_validate(need)
    assert robot_meets_requirements(robot, "CARRY", requirements) is eligible


@pytest.mark.parametrize(
    "params",
    [
        {"required_shelf_levels": [0]},
        {"required_shelf_levels": 2},
        {"required_shelf_levels": [True]},
        {"shelf_box_depth_m": -0.1},
        {"shelf_box_width_m": "0.5"},
    ],
)
def test_malformed_task_requirements_are_rejected(params):
    with pytest.raises(ValueError):
        TaskRequirements.model_validate(params)


# --- derivation ---------------------------------------------------------------------------------------


def test_lookup_is_exact():
    assert find_box("box_a_037")[0] == "box_a_037"  # type: ignore[index]
    assert find_box("A-037")[0] == "box_a_037"  # type: ignore[index]
    assert find_box(" Box a-037 ")[0] == "box_a_037"  # type: ignore[index]
    for name in ("A-03", "a037", "rack A2", "box", "zone_a", "", None, 37):
        assert find_box(name) is None


def test_every_step_of_the_group_gets_the_box_requirements():
    derived = derive_requirements(cargo("box_a_037"), cargo_group)
    for row in derived:
        assert {key: row["params"][key] for key in A037} == A037, row["step_key"]
    load = derived[1]["params"]
    assert load["item"] == "box_a_037"
    assert load["box"] == {
        "id": "box_a_037",
        "rack": "rack_a2_1",
        "side": -1,
        "level": 2,
        "approach_id": "rack_a2_1/-/-0.66,2.28",
    }
    assert "box" not in derived[0]["params"] and "box" not in derived[3]["params"]


def test_catalog_overrides_the_planner_but_never_lowers_its_weight():
    light = derive_requirements(
        cargo("box_a_037", min_payload_kg=1, required_shelf_levels=[4], shelf_box_width_m=0.1),
        cargo_group,
    )
    assert {key: light[1]["params"][key] for key in A037} == A037
    heavy = derive_requirements(cargo("box_a_037", min_payload_kg=18), cargo_group)
    assert heavy[1]["params"]["min_payload_kg"] == 18


def test_a_group_with_two_boxes_needs_the_strictest_of_each():
    steps = cargo("box_a_037") + [
        step("pick2", "NAVIGATE_TO", "box_d_004", ["unload"]),
        step("load2", "WAIT_FOR_LOAD", "box_d_004", ["pick2"], params={"item": "box_d_004"}),
    ]
    derived = derive_requirements(steps, cargo_group)
    assert {key: derived[0]["params"][key] for key in A037} == {
        "min_payload_kg": 4.0,
        "required_shelf_levels": [2, 3],
        "shelf_box_depth_m": 0.4,
        "shelf_box_width_m": 0.85,
    }


def test_other_groups_unknown_items_and_off_rack_boxes():
    scout = step("go", "NAVIGATE_TO", "dock", group="scout")
    unknown = cargo("dock", prefix="u_", group="other")
    derived = derive_requirements([scout, *cargo("box_a_037"), *unknown], cargo_group)
    assert derived[0]["params"] == {}
    assert all(row["params"] == source["params"] for row, source in zip(derived[5:], unknown))
    off_rack = derive_requirements(cargo("box_a_147"), cargo_group)
    assert off_rack[1]["params"]["min_payload_kg"] == 2.0
    assert not {"required_shelf_levels", "shelf_box_depth_m"} & off_rack[1]["params"].keys()
    assert off_rack[1]["params"]["box"]["rack"] is None
    # the load step's item names the box when its target is not a box node
    by_item = derive_requirements(
        [step("load", "WAIT_FOR_LOAD", "dock", params={"item": "A-037"})], cargo_group
    )
    assert by_item[0]["params"]["required_shelf_levels"] == [2]


# --- US1: the validator -------------------------------------------------------------------------------


def test_validator_grounds_a_pickable_box_for_the_huskies_only(topo):
    grounded, errors = validate_dag(plan(*cargo("box A-037")), topo, real_fleet(), [])
    assert errors == [] and grounded is not None
    for row in grounded["steps"]:
        assert {key: row["params"][key] for key in A037} == A037
    need = TaskRequirements.model_validate(grounded["steps"][1]["params"])
    assert [r["id"] for r in real_fleet() if robot_meets_requirements(r, "CARRY", need)] == [
        "husky1",
        "mir1",
    ]


@pytest.mark.parametrize(
    ("box", "named", "unmet"),
    [
        ("box_d_004", "0.85 m wide", "shelf_box_width_m."),  # the UR10e reaches level 3, not 0.85 m wide
        ("box_b_001", "0.85 m wide", "shelf_box_width_m"),  # the jackal reaches level 1
        ("box_b_042", "shelf level 5", "required_shelf_levels, shelf_box_width_m"),
    ],
)
def test_validator_rejects_a_box_no_robot_can_pick_and_names_it(topo, box, named, unmet):
    grounded, errors = validate_dag(plan(*cargo(box)), topo, real_fleet(), [])
    assert grounded is None
    label = box_catalog()[box]["label"]
    assert any(box in error and label in error and named in error for error in errors), errors
    assert any(f"no active robot meets {unmet}" in error for error in errors), errors


def test_validator_keeps_generic_profiles_unconstrained_by_shelf_keys(topo):
    generic = [
        {
            "id": "husky",
            "status": "IDLE",
            "capabilities": ["NAVIGATE", "CARRY"],
            "specs": {"max_payload_kg": 50, "supported_shapes": ["box"]},
        }
    ]
    grounded, errors = validate_dag(plan(*cargo("box_b_042")), topo, generic, [])
    assert errors == [] and grounded is not None
    light = [{**generic[0], "specs": {"max_payload_kg": 3}}]
    assert validate_dag(plan(*cargo("box_c_012")), topo, light, [])[0] is None


def test_rule_path_derives_what_the_llm_path_derives(topo):
    rule = plan_steps(
        {
            "item": "box A-001",
            "source_node": "box_a_001",
            "destination_node": "dock",
            "mission_type": "TRANSPORT",
        }
    )
    grounded, errors = validate_dag(plan(*cargo("box_a_001")), topo, real_fleet(), [])
    assert errors == [] and grounded is not None
    keys = [*A037, "box"]
    llm = [{k: row["params"][k] for k in keys if k in row["params"]} for row in grounded["steps"]]
    rows = [{k: row["params"][k] for k in keys if k in row["params"]} for row in rule[:4]]
    assert rows == llm
    assert (
        rule[4]["primitive_type"] == "REPORT_STATUS" and "min_payload_kg" not in rule[4]["params"]
    )
    assert plan_steps({"destination_node": "zone_b", "mission_type": "NAVIGATE"})[0]["params"] == {
        "purpose": "NAVIGATE"
    }


def test_recovery_may_not_weaken_shelf_requirements():
    old = {"required_capability": "CARRY", "params": dict(A037)}
    assert _preserves_constraints(old, {"required_capability": "CARRY", "params": A037})
    for weaker in (
        {"required_shelf_levels": []},
        {"shelf_box_depth_m": 0.3},
        {"shelf_box_width_m": 0.0},
    ):
        new = {"required_capability": "CARRY", "params": {**A037, **weaker}}
        assert not _preserves_constraints(old, new), weaker
    stricter = {**A037, "required_shelf_levels": [2, 3], "shelf_box_width_m": 0.6}
    assert _preserves_constraints(old, {"required_capability": "CARRY", "params": stricter})


# --- US3: metrics and the impact report -----------------------------------------------------------------


def _row(key, primitive, node, robot, params, at):
    return {
        "step_key": key,
        "primitive_type": primitive,
        "target_node": node,
        "required_capability": "CARRY",
        "affinity_group": "cargo",
        "assigned_robot_id": robot,
        "params": params,
        "status": "COMPLETED",
        "claimed_at": at,
        "completed_at": at + timedelta(seconds=1),
    }


@pytest.mark.parametrize(("box", "violations"), [("box_a_037", 0), ("box_d_004", 4)])
def test_metrics_derive_box_requirements_independently_of_the_task(box, violations):
    at = datetime(2026, 12, 8)
    rows = [  # stored without any requirement key: only the catalog can rule husky1 out
        _row("pick", "NAVIGATE_TO", box, "husky1", {}, at),
        _row("load", "WAIT_FOR_LOAD", box, "husky1", {"item": box, "cargo_verified": True}, at),
        _row("drive", "NAVIGATE_TO", "dock", "husky1", {}, at),
        _row(
            "unload", "WAIT_FOR_UNLOAD", "dock", "husky1", {"item": box, "cargo_verified": True}, at
        ),
    ]
    robots = [
        {
            "id": r["id"],
            "robot_type": r["robot_type"],
            "capabilities": r["capabilities"],
            "specs": r["specs"],
        }
        for r in real_fleet()
    ]
    scenario = Scenario("X", "move", (load(box), unload(box, "dock")))
    metrics = score(
        scenario,
        {"status": "COMPLETED", "plan": {}},
        rows,
        robots,
        calls=0,
        tokens=0,
        proposed=0,
        plan_latency_ms=0,
    )
    assert metrics.capability_violations == violations
    assert metrics.SR == float(not violations)


def test_impact_report_names_the_boxes_the_real_fleet_cannot_pick():
    rows = box_feasibility.report()
    by_case = {(row["scenario"], row["box"]): row for row in rows}
    assert by_case[("T1_02", "box_a_001")]["pickable_by"] == ["husky1", "mir1"]
    assert by_case[("T4_01", "box_a_037")]["pickable_by"] == ["husky1", "mir1"]
    assert by_case[("T3_02", "box_c_012")]["pickable_by"] == ["husky1", "mir1"]
    for case, key in (
        (("T2_03", "box_d_004"), "shelf_box_width_m"),
        (("T2_02", "box_b_001"), "shelf_box_width_m"),
        (("T4_02", "box_b_042"), "required_shelf_levels"),
    ):
        assert by_case[case]["pickable_by"] == [], case
        assert key in by_case[case]["ruled_out"]["husky1"], case
    assert {row["scenario"] for row in rows} == {s.id for s in SCENARIOS} - {"T1_01"}
    assert "**none**" in box_feasibility.markdown(rows)


# --- the claim (database) -------------------------------------------------------------------------------


async def _claimable(db, robot_id, params, *, capability="CARRY"):
    await db.pool.execute("DELETE FROM missions")
    mission = await db.create_mission("move a box", status="PLANNED")
    await db.create_tasks_batch(
        mission["id"],
        [
            {
                "sequence_order": 1,
                "primitive_type": "NAVIGATE_TO",
                "target_node": "dock",
                "required_capability": capability,
                "params": params,
            }
        ],
    )
    return await db.claim_next_task(robot_id) is not None


async def _register_real_fleet(db):
    await db.pool.execute("DELETE FROM missions; DELETE FROM robots")
    for robot_id, profile in fleet_catalog().items():
        await db.register_robot(
            robot_id, "home", profile["robot_type"], profile["capabilities"], profile["specs"]
        )


@pytest.mark.asyncio
async def test_claim_refuses_a_robot_that_cannot_pick_the_box(services):
    db, _ = services
    await _register_real_fleet(db)
    assert await _claimable(db, "husky1", A037)
    assert await _claimable(db, "mir1", {**A037, "required_shelf_levels": [3]})
    assert not await _claimable(db, "husky1", {**A037, "required_shelf_levels": [3]})
    assert not await _claimable(db, "husky1", {**A037, "shelf_box_depth_m": 0.9})
    assert not await _claimable(db, "husky1", {**A037, "shelf_box_width_m": 0.85})
    assert not await _claimable(db, "jackal1", A037, capability="NAVIGATE")
    await db.register_robot(
        "generic", "home", "husky", ["NAVIGATE", "CARRY"], {"max_payload_kg": 50}
    )
    assert await _claimable(db, "generic", {**A037, "required_shelf_levels": [5]})
    await db.register_robot(
        "broken",
        "home",
        "husky",
        ["NAVIGATE", "CARRY"],
        {"max_payload_kg": 50, "shelf_levels": "2", "max_shelf_box_m": [0.6]},
    )
    assert not await _claimable(db, "broken", {"required_shelf_levels": [2]})
    assert not await _claimable(db, "broken", {"shelf_box_width_m": 0.1})
    assert await _claimable(db, "broken", {"min_payload_kg": 2})


@pytest.mark.asyncio
async def test_validator_claim_and_metrics_agree_on_every_box(services, topo):
    """SC-001/SC-002: 575 boxes x 3 real robots, one decision in all three places."""
    db, _ = services
    await _register_real_fleet(db)
    boxes = box_catalog()
    assert len(boxes) == 575
    tasks = []
    for box_id in boxes:
        derived = derive_requirements(cargo(box_id), cargo_group)
        tasks.append({"box": box_id, "params": derived[1]["params"]})
    rows = await db.pool.fetch(
        f"""
        SELECT t.box, r.id, ({ROBOT_ELIGIBLE_SQL}) AS ok
        FROM jsonb_to_recordset($1::jsonb)
             AS t(box text, required_capability text, primitive_type text, params jsonb)
        CROSS JOIN robots r
        """,
        [
            {**task, "required_capability": "CARRY", "primitive_type": "WAIT_FOR_LOAD"}
            for task in tasks
        ],
    )
    claim = {(row["box"], row["id"]): row["ok"] for row in rows}
    assert len(claim) == 575 * 3
    fleet, at = real_fleet(), datetime(2026, 12, 8)
    pickable, disagreements = [], []
    for task in tasks:
        need = TaskRequirements.model_validate(task["params"])
        python = {r["id"]: robot_meets_requirements(r, "CARRY", need) for r in fleet}
        for robot in fleet:
            stored_free = [
                _row("load", "WAIT_FOR_LOAD", task["box"], robot["id"], {"item": task["box"]}, at)
            ]
            metrics = score(
                Scenario("X", "m", ()),
                {"status": "COMPLETED", "plan": {}},
                stored_free,
                fleet,
                calls=0,
                tokens=0,
                proposed=0,
                plan_latency_ms=0,
            )
            metric_ok = metrics.capability_violations == 0
            if not claim[(task["box"], robot["id"])] == python[robot["id"]] == metric_ok:
                disagreements.append((task["box"], robot["id"]))
        if any(python.values()):
            pickable.append(task["box"])
            huskies = [k for k, ok in python.items() if ok and k != "jackal1"]  # jackal: up to 3 kg
            assert huskies in ([], ["mir1"] if max(need.required_shelf_levels or [2]) > 2 else ["husky1", "mir1"])
    assert disagreements == []
    # shelf boxes at most 0.65 m wide: 83, 74 and 80 at levels 2-4 (husky1 level 2, mir1 all), 44 at level 1 (jackal,
    # up to 3 kg); and the 42 off-rack boxes (mass only)
    assert len(pickable) == 323
    assert sum(boxes[b]["shelf"] is not None for b in pickable) == 281
    # the validator: a plan validates exactly when some robot can pick the box (spot-checked per class)
    samples = {pickable[0], pickable[-1]} | {
        next(b for b in pickable if boxes[b]["shelf"] is None and boxes[b]["mass_kg"] == 8),
        "box_d_004",
        "box_c_012",
        "box_b_001",
        "box_c_031",
    }
    for box_id in sorted(samples):
        grounded, errors = validate_dag(plan(*cargo(box_id)), topo, fleet, [])
        assert (grounded is not None) == (box_id in pickable), (box_id, errors)


@pytest.mark.asyncio
async def test_rule_baseline_stores_box_requirements_and_assigns_a_husky(services, monkeypatch):
    """US1/AC5 end to end: M0 on T1_02 with the real fleet."""
    db, redis = services
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0.02)
    result = await run_case(
        db,
        redis,
        topo,
        SCENARIO_BY_ID["T1_02"],
        "M0_RULE_BASED",
        reservations=PathReservations(topo),
    )
    assert result["status"] == "COMPLETED" and result["metrics"]["SR"] == 1
    rows = await db.pool.fetch("SELECT primitive_type, params, assigned_robot_id FROM tasks")
    loads = [row for row in rows if row["primitive_type"] == "WAIT_FOR_LOAD"]
    assert len(loads) == 1
    params = loads[0]["params"]
    params = json.loads(params) if isinstance(params, str) else params
    assert {key: params[key] for key in A037} == A037
    assert params["box"]["approach_id"] == "rack_a1_0/+/-0.53,-5.45"
    assert {row["assigned_robot_id"] for row in rows} <= {"husky1", "husky2"}


def test_box_requirements_of_no_boxes_is_empty():
    assert box_requirements([]) == {}


# --- review fixes (review/analysis.md) ----------------------------------------------------------------


def test_catalog_path_resolves_from_the_working_directory_first(tmp_path, monkeypatch):
    """The image runs from /app with the package in site-packages: data/ is found from the working directory."""
    (tmp_path / "data").mkdir()
    entry = box_catalog()["box_a_037"]
    (tmp_path / "data/box_catalog.json").write_text(json.dumps({"boxes": {"box_only": entry}}))
    monkeypatch.chdir(tmp_path)
    catalog_module._load.cache_clear()
    try:
        assert list(box_catalog()) == ["box_only"]
    finally:
        catalog_module._load.cache_clear()
    monkeypatch.undo()
    assert len(box_catalog()) == 575


def test_rule_path_cargo_needs_a_carrier_even_for_an_off_rack_box():
    rule = plan_steps(
        {
            "item": "box A-147",
            "source_node": "box_a_147",
            "destination_node": "dock",
            "mission_type": "TRANSPORT",
        }
    )
    assert [row.get("required_capability") for row in rule] == ["CARRY"] * 4 + [None]
    need = TaskRequirements.model_validate(rule[1]["params"])
    eligible = [r["id"] for r in real_fleet() if robot_meets_requirements(r, "CARRY", need)]
    assert eligible == [
        "husky1",
        "jackal1",
        "mir1",
    ]  # a 2 kg box off the racks: every robot that carries
    # a mission without a catalog box keeps the rule path's old, capability-free tasks
    plain = plan_steps(
        {
            "item": "pallet",
            "source_node": "zone_a",
            "destination_node": "dock",
            "mission_type": "TRANSPORT",
        }
    )
    assert all(row.get("required_capability") is None for row in plain)


def test_a_source_grounded_by_partial_label_cannot_weaken_the_named_box():
    """The rule path grounds "A-03" to box_a_030 by containment while the item names box A-037: two different
    boxes, so the mission is rejected before any task exists (follow-up finding 1; end to end in
    test_c2b_followup.py). A row stored before that check still needs what both boxes need."""
    rule = plan_steps(
        {
            "item": "box A-037",
            "source_node": "box_a_030",
            "destination_node": "dock",
            "mission_type": "TRANSPORT",
        }
    )
    [conflict] = box_conflicts(rule)
    assert "box_a_030" in conflict and "box_a_037" in conflict
    levels = {box_catalog()[b]["shelf"]["level"] for b in ("box_a_030", "box_a_037")}
    assert rule[1]["params"]["required_shelf_levels"] == sorted(levels)


def test_recovery_may_split_a_group_into_one_robot_per_box():
    """A retired robot's two boxes go to two fresh groups: each replacement keeps its own box's needs."""
    old = derive_requirements(
        cargo("box_a_147", group="g1", prefix="a_") + cargo("box_a_001", group="g1", prefix="b_"),
        cargo_group,
    )
    removed = [row for row in old if row["primitive_type"] in ("WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD")]
    assert removed[0]["params"]["required_shelf_levels"] == [2]  # the group's, not box_a_147's own
    added = derive_requirements(
        cargo("box_a_147", group="g2", prefix="x_") + cargo("box_a_001", group="g3", prefix="y_"),
        cargo_group,
    )
    added = [row for row in added if row["primitive_type"] in ("WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD")]
    assert _cargo_patch_errors(removed, [], added, [], old[0]) == []

    # the same split when the cargo is named in free text: an unload finds its box through its group's load
    def named(item, group, prefix):
        steps = cargo(item, group=group, prefix=prefix)
        steps[0]["target_node"] = steps[1]["target_node"] = {"crate one": "box_a_147"}.get(
            item, "box_a_001"
        )
        return steps

    old = derive_requirements(
        named("crate one", "g1", "a_") + named("crate two", "g1", "b_"), cargo_group
    )
    removed = [row for row in old if row["primitive_type"] in ("WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD")]
    added = derive_requirements(
        named("crate one", "g2", "x_") + named("crate two", "g3", "y_"), cargo_group
    )
    added = [row for row in added if row["primitive_type"] in ("WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD")]
    assert _cargo_patch_errors(removed, [], added, [], old[0]) == []
    # a weight the planner wrote (above every box mass) must still be kept
    heavy = derive_requirements(cargo("box_a_147", group="g1", min_payload_kg=18), cargo_group)
    old_load = [row for row in heavy if row["primitive_type"] == "WAIT_FOR_LOAD"]
    new_load = [row for row in added if row["step_key"] == "x_load"]
    assert _cargo_patch_errors(old_load, [], new_load, [], heavy[0])
