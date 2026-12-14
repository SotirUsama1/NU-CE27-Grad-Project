"""C5 planning experiment, phase 1: frozen facts, the evaluator against mutations, the prompt, the controls."""

import copy
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from test_stress_failures import BACKEND
from test_stress_failures import services as postgres_redis_services

from benchmarks.expectations import EXPECTATIONS
from benchmarks.planning import (
    FIXTURE_FACTS,
    FIXTURE_NODES,
    control_dag,
    evaluate_parallelism,
    evaluate_plan,
    evaluate_rejection,
    evaluate_runtime,
    overlap,
)
from benchmarks.runtime import run_case
from benchmarks.scenarios import ALL_SCENARIOS, PLANNING_SCENARIOS, SCENARIOS
from helpers.box_catalog import derive_requirements, find_box, mentioned_box_facts
from helpers.config import get_settings
from helpers.fleet import fleet_catalog
from stores.agents.interpretation import (
    PlannedMissionDAG,
    TaskRequirements,
    build_grounding_index,
    ground_location,
    make_interpretation_node,
)
from stores.agents.prompts import build_interpretation_messages
from stores.agents.validator import cargo_group, robot_meets_requirements, validate_dag
from stores.topo import TopoGraphStore
from stores.topo.path_reservations import PathReservations

services = postgres_redis_services
TEXT = {case.id: case.text for case in PLANNING_SCENARIOS}


@pytest.fixture(scope="module")
def topo():
    return TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()


def fleet():
    return [
        {"id": robot_id, "status": "IDLE", "current_node": "home", **profile}
        for robot_id, profile in fleet_catalog().items()
    ]


def steps(case, *, sequential=False):
    return copy.deepcopy(control_dag(case, sequential=sequential)["steps"])


def by_key(dag):
    return {step["step_key"]: step for step in dag}


# --- frozen facts ----------------------------------------------------------------------------------------


def test_fixture_facts_match_the_checkout(topo):
    """If this fails, a later checkout changed a fact: version the fixture deliberately (planning.py)."""
    for box, fact in FIXTURE_FACTS.items():
        _, entry = find_box(box)  # type: ignore[misc]
        shelf = entry["shelf"]
        assert entry["mass_kg"] == fact["mass_kg"], box
        assert (shelf and shelf["level"]) == (fact["shelf_level"] or None), box
        assert (shelf and shelf["depth_m"]) == (fact["depth_m"] or None), box
        assert (shelf and shelf["width_m"]) == (fact["width_m"] or None), box
        cargo = derive_requirements(
            [
                {
                    "step_key": "load",
                    "primitive_type": "WAIT_FOR_LOAD",
                    "target_node": box,
                    "affinity_group": "g",
                    "params": {"item": box},
                }
            ],
            cargo_group,
        )
        need = TaskRequirements.model_validate(cargo[0]["params"])
        eligible = [r["id"] for r in fleet() if robot_meets_requirements(r, "CARRY", need)]
        assert eligible == fact["eligible"], box
    assert [r["id"] for r in fleet() if "INSPECT" in r["capabilities"]] == ["jackal1"]
    summary = topo.location_summary()
    index, labels = (
        build_grounding_index(summary),
        build_grounding_index(summary, include_ids=False),
    )
    for name, node in FIXTURE_NODES.items():
        assert ground_location(index, name, labels=labels)[0] == node  # type: ignore[index]


def test_planning_cases_are_opt_in_and_the_historical_twelve_are_unchanged():
    assert len(SCENARIOS) == 12 and not any(case.opt_in for case in SCENARIOS)
    assert [case.id for case in PLANNING_SCENARIOS] == [
        k for k in EXPECTATIONS if k.startswith("PLAN_")
    ]
    assert all(case.opt_in for case in PLANNING_SCENARIOS)
    assert ALL_SCENARIOS[:12] == SCENARIOS


# --- the evaluator: known-good and mutations ------------------------------------------------------------


@pytest.mark.parametrize("case", ["PLAN_SIMPLE", "PLAN_PARALLEL", "PLAN_PARALLEL_TRUCK_GATE"])
def test_known_good_dags_pass_and_validate(case, topo):
    verdict = evaluate_plan(steps(case), EXPECTATIONS[case])
    assert verdict["ok"], verdict
    plan = PlannedMissionDAG.model_validate(control_dag(case, sequential=False))
    grounded, errors = validate_dag(plan, topo, fleet(), [])
    assert errors == [] and grounded is not None
    assert evaluate_plan(grounded["steps"], EXPECTATIONS[case])["ok"]


def _rename(dag):
    """Equivalent DAG: other step names, reversed serialization, a redundant transitive edge."""
    names = {step["step_key"]: f"s{i}" for i, step in enumerate(dag)}
    out = []
    for step in reversed(dag):
        out.append(
            {
                **step,
                "step_key": names[step["step_key"]],
                "depends_on": [names[k] for k in step["depends_on"]],
            }
        )
    trip = next(s for s in out if s["step_key"] == names["dock_trip"])
    trip["depends_on"].append(names["dock_pickup"])  # implied by load already
    return out


def _unload_by_free_text(dag):
    rows = by_key(dag)
    rows["dock_load"]["params"]["item"] = rows["dock_unload"]["params"]["item"] = "the blue crate"
    return dag


def test_equivalent_dags_score_the_same():
    expectation = EXPECTATIONS["PLAN_PARALLEL"]
    assert evaluate_plan(_rename(steps("PLAN_PARALLEL")), expectation)["ok"]
    assert evaluate_plan(_unload_by_free_text(steps("PLAN_PARALLEL")), expectation)["ok"]


def _mutate(case, change):
    dag = steps(case)
    change(by_key(dag), dag)
    return dag


def _choose_c001(rows, dag):
    for key in ("truck_pickup", "truck_load"):
        rows[key]["target_node"] = "box_c_004"
    rows["truck_load"]["params"]["item"] = rows["truck_unload"]["params"]["item"] = "box_c_004"


def _drop_gate(rows, dag):
    rows["dock_trip"]["depends_on"] = ["dock_load"]


def _gate_wrong_shipment(rows, dag):
    rows["dock_trip"]["depends_on"] = ["dock_load"]
    rows["truck_trip"]["depends_on"].append("scout_inspect")


def _gate_both(rows, dag):
    rows["truck_trip"]["depends_on"].append("scout_inspect")


def _gate_pickup(rows, dag):
    rows["dock_pickup"]["depends_on"] = ["scout_inspect"]


def _serialize_cargo(rows, dag):
    rows["dock_pickup"]["depends_on"] = ["truck_unload"]


def _inspect_twice(rows, dag):
    dag.extend(
        [
            {
                **rows["scout_go"],
                "step_key": "go2",
                "target_node": "truck",
                "affinity_group": "scout2",
            },
            {
                **rows["scout_inspect"],
                "step_key": "check2",
                "target_node": "truck",
                "affinity_group": "scout2",
                "depends_on": ["go2"],
            },
        ]
    )


def _extra_delivery(rows, dag):
    rows["truck_unload"]["target_node"] = rows["truck_trip"]["target_node"] = "staging"


@pytest.mark.parametrize(
    ("change", "failed"),
    [
        (_choose_c001, "forbidden_untouched"),
        (_drop_gate, "inspection_before_loaded_trip"),
        (_gate_wrong_shipment, "inspection_before_loaded_trip"),
        (_gate_both, "other_shipment_not_gated"),
        (_gate_pickup, "pickup_not_gated"),
        (_serialize_cargo, "branches_independent"),
        (_inspect_twice, "one_inspection_at_node"),
        (_extra_delivery, "chain:box_c_107->dock"),
    ],
)
def test_each_mutation_fails_its_check(change, failed):
    verdict = evaluate_plan(_mutate("PLAN_PARALLEL", change), EXPECTATIONS["PLAN_PARALLEL"])
    assert not verdict["ok"]
    assert verdict["first_failed"] == failed, verdict


def test_swap_catches_a_copied_dock_dependency_and_the_sequential_control_is_no_plan_success():
    assert not evaluate_plan(steps("PLAN_PARALLEL"), EXPECTATIONS["PLAN_PARALLEL_TRUCK_GATE"])["ok"]
    serial = evaluate_plan(steps("PLAN_PARALLEL", sequential=True), EXPECTATIONS["PLAN_PARALLEL"])
    assert not serial["ok"] and not serial["checks"]["branches_independent"]


def test_simple_flags_unrequested_inspection_and_missing_plans():
    dag = steps("PLAN_PARALLEL")
    assert evaluate_plan(dag, EXPECTATIONS["PLAN_SIMPLE"])["first_failed"] == "exact_deliveries"
    assert evaluate_plan([], EXPECTATIONS["PLAN_SIMPLE"])["first_failed"] == "has_plan"
    cyclic = steps("PLAN_SIMPLE")
    cyclic[0]["depends_on"] = [cyclic[-1]["step_key"]]
    assert evaluate_plan(cyclic, EXPECTATIONS["PLAN_SIMPLE"])["first_failed"] == "dag"


# --- runtime and parallelism -------------------------------------------------------------------------


def _rows(dag, robots, windows):
    """Stored-task-like rows for a DAG: robot per group, (start, end) seconds per step."""
    at = datetime(2026, 12, 9)
    out = []
    for order, step in enumerate(dag, 1):
        start, end = windows[step["step_key"]]
        params = dict(step["params"])
        if step["primitive_type"] == "WAIT_FOR_UNLOAD":
            params["cargo_verified"] = True
        if step["primitive_type"] == "INSPECT_ZONE":
            params["inspection_result"] = "CLEAR"
        out.append(
            {
                **step,
                "params": params,
                "sequence_order": order,
                "status": "COMPLETED",
                "assigned_robot_id": robots[step["affinity_group"]],
                "claimed_at": at + timedelta(seconds=start),
                "completed_at": at + timedelta(seconds=end),
            }
        )
    return out


ROBOTS = {"scout": "jackal1", "truck_cargo": "husky1", "dock_cargo": "mir1"}
PARALLEL_WINDOWS = {
    "scout_go": (0, 2),
    "scout_inspect": (2, 3),
    "truck_pickup": (0, 2),
    "truck_load": (2, 3),
    "truck_trip": (3, 5),
    "truck_unload": (5, 6),
    "dock_pickup": (0, 2),
    "dock_load": (2, 3),
    "dock_trip": (3, 5),
    "dock_unload": (5, 6),
}


def test_runtime_and_overlap_of_a_concurrent_run():
    rows = _rows(steps("PLAN_PARALLEL"), ROBOTS, PARALLEL_WINDOWS)
    expectation = EXPECTATIONS["PLAN_PARALLEL"]
    runtime = evaluate_runtime(rows, expectation, status="COMPLETED", violations=0)
    assert runtime["ok"], runtime
    parallel = evaluate_parallelism(rows, expectation)
    assert parallel and parallel["ok"] and parallel["three_way_s"] == 2.0
    assert {t["robot"] for t in parallel["three_way_tasks"]} == {"jackal1", "husky1", "mir1"}
    assert parallel["peak_robots"] == 3


def test_correct_tasks_completed_one_after_another_are_no_parallelism():
    """A fake positive: right tasks, right robots, COMPLETED, but never three at once."""
    dag = steps("PLAN_PARALLEL")
    windows = {step["step_key"]: (t, t + 1) for t, step in enumerate(dag)}
    rows = _rows(dag, ROBOTS, windows)
    runtime = evaluate_runtime(
        rows, EXPECTATIONS["PLAN_PARALLEL"], status="COMPLETED", violations=0
    )
    assert runtime["ok"]
    parallel = evaluate_parallelism(rows, EXPECTATIONS["PLAN_PARALLEL"])
    assert parallel and not parallel["ok"] and parallel["three_way_s"] == 0


def test_runtime_catches_wrong_robot_late_inspection_and_violations():
    expectation = EXPECTATIONS["PLAN_PARALLEL"]
    wrong = _rows(steps("PLAN_PARALLEL"), {**ROBOTS, "truck_cargo": "jackal1"}, PARALLEL_WINDOWS)
    out = evaluate_runtime(wrong, expectation, status="COMPLETED", violations=4)
    assert not out["checks"]["no_capability_violations"]
    assert not out["checks"]["eligible_robot:box_c_107"]
    late = _rows(
        steps("PLAN_PARALLEL"), ROBOTS, {**PARALLEL_WINDOWS, "scout_inspect": (2, 4)}
    )  # inspection ends after the dock trip was claimed at 3 s
    out = evaluate_runtime(late, expectation, status="COMPLETED", violations=0)
    assert out["first_failed"] == "inspection_clear_before_loaded_trip"


def test_overlap_needs_three_distinct_robots():
    rows = _rows(steps("PLAN_PARALLEL"), {**ROBOTS, "dock_cargo": "husky1"}, PARALLEL_WINDOWS)
    assert overlap(rows)["three_way_s"] == 0


# --- the infeasible case ------------------------------------------------------------------------------


def _reject(**kwargs):
    base = {
        "status": "REJECTED",
        "task_count": 0,
        "reason": None,
        "attempts": [],
        "first": None,
        "rule_rejection": None,
    }
    return evaluate_rejection(EXPECTATIONS["PLAN_INFEASIBLE"], **{**base, **kwargs})


def test_infeasible_needs_a_reasoned_rejection():
    validator_error = (
        "No IDLE or BUSY robot satisfies step 'load' ... Box box_c_004 (C-004): 8 kg, shelf level 1, "
        "0.78 m deep, 0.6 m wide; no active robot meets min_payload_kg, required_shelf_levels."
    )
    ok = _reject(
        reason=validator_error,
        attempts=[{"stage": "validator", "errors": [validator_error]}],
        first={"steps": steps("PLAN_INFEASIBLE")},
    )
    assert ok["ok"] and ok["detection"] == "validator" and ok["first_plan_substitute"] is None
    timeout = _reject(
        attempts=[{"stage": "llm_request", "exception": "TimeoutError", "errors": ["x"]}]
    )
    assert not timeout["ok"] and timeout["first_failed"] == "reason_names_box_and_constraint"
    generic = _reject(reason="Could not read DAG JSON: no object")
    assert not generic["ok"]
    first = _reject(
        reason="box C-004 is 8 kg on shelf level 1, out of every robot's reach",
        attempts=[{"stage": "planner_infeasible", "errors": ["box C-004 is 8 kg on shelf level 1"]}],
        first={
            "infeasible_reason": "box C-004 is 8 kg on shelf level 1, out of every robot's reach",
            "steps": [],
        },
    )
    assert first["ok"] and first["detection"] == "first_response"
    substitute = steps("PLAN_PARALLEL")[2:6]  # the C-107 chain instead of C-004
    out = _reject(status="COMPLETED", task_count=4, first={"steps": substitute})
    assert not out["ok"] and out["first_plan_substitute"] == ["box_c_107"]


# --- the prompt -------------------------------------------------------------------------------------------


class Capture:
    def __init__(self):
        self.messages = []

    async def ainvoke(self, messages):
        self.messages.append(messages)
        return SimpleNamespace(content='{"mission_summary": "x", "steps": []}')


BANNED = (
    "PLAN_",
    "first_failed",
    "three_way",
    "expected",
    "Expectation",
    "husky1 on",
    "husky2 on",
    "branches_independent",
    "mutation",
)


@pytest.mark.parametrize("case", list(TEXT))
@pytest.mark.asyncio
async def test_planner_sees_every_named_box_and_no_answer(case, topo):
    capture = Capture()
    node = make_interpretation_node(topo, llm=capture)
    await node({"text": TEXT[case]})
    await node({"text": TEXT[case], "validation_errors": ["previous plan was wrong"]})  # a retry
    named = {fact["id"] for fact in mentioned_box_facts(TEXT[case])}
    assert (
        named
        == {
            "PLAN_SIMPLE": {"box_a_037"},
            "PLAN_PARALLEL": {"box_c_004", "box_c_107", "box_a_037"},
            "PLAN_PARALLEL_TRUCK_GATE": {"box_c_004", "box_c_107", "box_a_037"},
            "PLAN_INFEASIBLE": {"box_c_004"},
        }[case]
    )
    for messages in capture.messages:
        system, user = messages[0][1], messages[1][1]
        facts = system.split("Catalog facts for the boxes named in the mission", 1)[1]
        for box in named:
            assert f'"id": "{box}"' in facts
        assert facts.count('"id": ') == len(named)  # no other catalog rows
        for banned in BANNED:
            assert banned not in system and banned not in user, banned
    assert "previous plan was wrong" in capture.messages[1][1][1]
    # without facts the prompt is exactly today's
    baseline = Capture()
    await make_interpretation_node(topo, llm=baseline, box_facts=False)({"text": TEXT[case]})
    assert baseline.messages[0][0][1] == capture.messages[0][0][1].split("\n\nCatalog facts", 1)[0]
    assert "Catalog facts" not in baseline.messages[0][0][1]


def test_box_facts_keep_units_and_unknowns_explicit():
    c107, unknown = mentioned_box_facts("Move C-107 and box D-999.")
    assert (
        c107["on_rack_shelf"] is False
        and c107["shelf_box_depth_m"] is None
        and c107["mass_kg"] == 8.0
    )
    assert unknown == {
        "label": "D-999",
        "id": None,
        "in_catalog": False,
        "mass_kg": None,
        "on_rack_shelf": None,
        "shelf_level": None,
        "shelf_box_depth_m": None,
        "shelf_box_width_m": None,
    }
    assert mentioned_box_facts("Carry a 3 kg box from zone a 2.") == []
    message = build_interpretation_messages("x", {}, box_facts=[])[0][1]
    assert message.endswith("(none)")


# --- controls through the real validator, graph and sim_mock dispatcher ------------------------------------


async def _control(services, monkeypatch, case, config, *, box_facts=True):
    db, redis = services
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0.05)
    scenario = next(s for s in PLANNING_SCENARIOS if s.id == case)
    return await run_case(
        db,
        redis,
        topo,
        scenario,
        config,
        reservations=PathReservations(topo),
        execution_timeout_s=30,
        box_facts=box_facts,
    )


@pytest.mark.asyncio
async def test_parallel_controls_validate_and_complete(services, monkeypatch):
    for case in ("PLAN_PARALLEL", "PLAN_PARALLEL_TRUCK_GATE", "PLAN_SIMPLE"):
        result = await _control(services, monkeypatch, case, "CONTROL_PARALLEL")
        verdict = result["planning"]
        assert result["status"] == "COMPLETED", (case, result["trace"]["failure_stage"])
        assert verdict["plan_first"]["ok"] and verdict["plan_accepted"]["ok"], case
        assert verdict["runtime"]["checks"]["mission_completed"], case
        assert verdict["runtime"]["checks"]["no_capability_violations"], case
        assert verdict["runtime"]["checks"].get("capability_forced_robots", True), case
        # what the model would have seen: the facts, in the exact messages of the call
        [call] = result["artifact"]["llm_calls"]
        assert "Catalog facts for the boxes named in the mission" in call["messages"][0][1]
        assert json.loads(call["raw"])["steps"]


@pytest.mark.asyncio
async def test_sequential_control_completes_without_three_way_overlap(services, monkeypatch):
    result = await _control(
        services, monkeypatch, "PLAN_PARALLEL", "CONTROL_SEQUENTIAL", box_facts=False
    )
    assert result["status"] == "COMPLETED"
    verdict = result["planning"]
    assert not verdict["plan_first"]["ok"]  # serialized: not the requested plan
    assert verdict["parallelism"]["three_way_s"] == 0
    assert "Catalog facts" not in result["artifact"]["llm_calls"][0]["messages"][0][1]


@pytest.mark.asyncio
async def test_infeasible_control_is_rejected_before_any_claim(services, monkeypatch):
    result = await _control(services, monkeypatch, "PLAN_INFEASIBLE", "CONTROL_PARALLEL")
    assert result["status"] == "REJECTED"
    rejection = result["planning"]["rejection"]
    assert rejection["ok"] and rejection["detection"] == "validator", rejection
    assert result["artifact"]["task_rows"] == []
