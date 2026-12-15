"""C5 iteration 2 (easy boxes): fixture cross-check, evaluator mutations, the c5_easy prompt, controls in sim_mock."""

import copy
import re
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
import yaml
from test_stress_failures import BACKEND
from test_stress_failures import services as postgres_redis_services

from benchmarks.expectations import EXPECTATIONS
from benchmarks.planning import (
    EASY_FIXTURE_FACTS,
    EASY_YAML,
    control_dag,
    evaluate_parallelism,
    evaluate_plan,
    evaluate_runtime,
)
from benchmarks.runtime import run_case
from benchmarks.scenarios import ALL_SCENARIOS, EASY_SCENARIOS, SCENARIOS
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
from stores.agents.prompts import build_interpretation_messages, compact_candidate
from stores.agents.validator import cargo_group, robot_meets_requirements, validate_dag
from stores.topo import TopoGraphStore
from stores.topo.path_reservations import PathReservations

services = postgres_redis_services
TEXT = {case.id: case.text for case in EASY_SCENARIOS}
EVALUATION_BOXES = {"box_a_037", "box_d_006", "box_a_009"}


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


# --- the boxes: Mohamed's Sim list AND the backend ---------------------------------------------------------


def test_easy_boxes_agree_with_the_sim_list_catalog_fleet_and_map(topo):
    listed = yaml.safe_load((BACKEND.parent / EASY_YAML).read_text())
    by_box = {
        entry["box"].lower(): (group, entry)
        for group, entries in listed.items()
        for entry in entries
    }
    summary = topo.location_summary()
    index = build_grounding_index(summary)
    for box, fact in EASY_FIXTURE_FACTS.items():
        group, entry = by_box[box] if fact["yaml_list"] else (None, None)  # None: only inspected
        assert entry is None or (group == fact["yaml_list"] and entry["rack"] == fact["rack"]), box
        assert entry is None or entry["mass_kg"] == fact["mass_kg"], box
        assert entry is None or entry["size_m"][:2] == [fact["depth_m"], fact["width_m"]], box
        _, catalog = find_box(box)  # type: ignore[misc]
        shelf = catalog["shelf"]
        assert catalog["mass_kg"] == fact["mass_kg"], box
        assert (shelf["level"], shelf["depth_m"], shelf["width_m"]) == (
            fact["shelf_level"],
            fact["depth_m"],
            fact["width_m"],
        ), box
        assert (shelf["level"] == 2) == (group == "huskies_level_2"), box
        load = derive_requirements(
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
        )[0]
        need = TaskRequirements.model_validate(load["params"])
        eligible = [r["id"] for r in fleet() if robot_meets_requirements(r, "CARRY", need)]
        assert eligible == fact["eligible"], box
        assert ground_location(index, box)[0] == box  # type: ignore[index]
    jackal = fleet_catalog()["jackal1"]
    assert {"INSPECT", "CARRY", "ARM"} <= set(jackal["capabilities"]) and jackal["specs"][
        "shelf_levels"
    ] == [1]


def test_easy_missions_name_only_fixture_boxes_and_examples_use_others():
    named = {
        fact["id"] for text in TEXT.values() for fact in mentioned_box_facts(text) if fact["id"]
    }
    assert named == EVALUATION_BOXES
    system = build_interpretation_messages("x", {}, variant="c5_easy")[0][1]
    section = system.split("Examples of the output:", 1)[1].split("Warehouse landmark index:", 1)[0]
    examples = set(re.findall(r"box_[a-d]_\d{3}", section))
    assert examples == {"box_a_004", "box_d_038"}
    assert examples <= set(EASY_FIXTURE_FACTS) and not examples & EVALUATION_BOXES
    assert all(EASY_FIXTURE_FACTS[box]["eligible"] for box in examples)


def test_easy_cases_are_opt_in_and_selected_by_id_only():
    assert [case.id for case in EASY_SCENARIOS] == [
        "EASY_SIMPLE",
        "EASY_PARALLEL",
        "EASY_PARALLEL_TRUCK_GATE",
        "EASY_SEQUENTIAL",
    ]
    assert all(case.opt_in for case in EASY_SCENARIOS)
    assert ALL_SCENARIOS[:12] == SCENARIOS and len(SCENARIOS) == 12
    swap, parallel = TEXT["EASY_PARALLEL_TRUCK_GATE"], TEXT["EASY_PARALLEL"]
    assert swap.split(". ")[0] == parallel.split(". ")[0]  # same cargo and destinations


# --- the evaluator: known-good and mutations --------------------------------------------------------------


@pytest.mark.parametrize("case", list(TEXT))
def test_known_good_easy_dags_pass_and_validate(case, topo):
    assert evaluate_plan(steps(case), EXPECTATIONS[case])["ok"]
    plan = PlannedMissionDAG.model_validate(control_dag(case, sequential=False))
    grounded, errors = validate_dag(plan, topo, fleet(), [])
    assert errors == [] and grounded is not None
    assert evaluate_plan(grounded["steps"], EXPECTATIONS[case])["ok"]


def _mutate(case, change):
    dag = steps(case)
    change(by_key(dag), dag)
    return dag


def _no_sequence_dependency(rows, dag):
    rows["dock_pickup"]["depends_on"] = []


def _gate_only_loading(rows, dag):
    rows["dock_pickup"]["depends_on"] = []
    rows["dock_load"]["depends_on"].append("scout_inspect")


def _gate_only_loaded_trip(rows, dag):
    rows["dock_pickup"]["depends_on"] = []
    rows["dock_trip"]["depends_on"].append("scout_inspect")


def _early_staging_step(rows, dag):
    """A first move of the cargo robot outside the box chain, not gated: the robot starts work early."""
    dag.append(
        {**rows["dock_pickup"], "step_key": "dock_stage", "target_node": "zone_a", "depends_on": []}
    )
    rows["dock_pickup"]["depends_on"] = ["dock_stage", "scout_inspect"]


def _inspect_with_cargo_robot(rows, dag):
    for key in ("scout_go", "scout_inspect"):
        rows[key]["affinity_group"] = "dock_cargo"


@pytest.mark.parametrize(
    ("case", "change", "failed"),
    [
        ("EASY_SEQUENTIAL", _no_sequence_dependency, "first_navigation_waits"),
        ("EASY_SEQUENTIAL", _gate_only_loading, "first_navigation_waits"),
        ("EASY_SEQUENTIAL", _gate_only_loaded_trip, "first_navigation_waits"),
        ("EASY_SEQUENTIAL", _inspect_with_cargo_robot, "inspection_on_scout_group"),
        ("EASY_SEQUENTIAL", _early_staging_step, "first_navigation_waits"),
    ],
)
def test_sequential_mutations_fail_their_check(case, change, failed):
    verdict = evaluate_plan(_mutate(case, change), EXPECTATIONS[case])
    assert not verdict["ok"] and verdict["first_failed"] == failed, verdict


def test_a_swap_that_still_gates_the_dock_fails():
    verdict = evaluate_plan(steps("EASY_PARALLEL"), EXPECTATIONS["EASY_PARALLEL_TRUCK_GATE"])
    assert not verdict["ok"]
    assert verdict["first_failed"] == "inspection_before_loaded_trip"
    moved = steps("EASY_PARALLEL_TRUCK_GATE")  # inspected at the truck; the dock trip waits
    rows = by_key(moved)
    rows["truck_trip"]["depends_on"] = ["truck_load"]
    rows["dock_trip"]["depends_on"].append("scout_inspect")
    verdict = evaluate_plan(moved, EXPECTATIONS["EASY_PARALLEL_TRUCK_GATE"])
    assert verdict["first_failed"] == "inspection_before_loaded_trip"
    assert not verdict["checks"]["other_shipment_not_gated"]


def test_unnecessarily_serialized_or_merged_shipments_fail():
    serial = evaluate_plan(steps("EASY_PARALLEL", sequential=True), EXPECTATIONS["EASY_PARALLEL"])
    assert not serial["ok"] and not serial["checks"]["branches_independent"]
    merged = steps("EASY_PARALLEL")
    for step in merged:
        if step["affinity_group"] in ("dock_cargo", "truck_cargo"):
            step["affinity_group"] = "cargo"
    by_key(merged)["dock_pickup"]["depends_on"] = ["truck_unload"]
    verdict = evaluate_plan(merged, EXPECTATIONS["EASY_PARALLEL"])
    assert verdict["first_failed"] == "separate_cargo_groups"


# --- runtime: the sequential evidence -------------------------------------------------------------------


def _rows(dag, robots, windows):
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
                "id": f"task-{order}",
                "params": params,
                "sequence_order": order,
                "status": "COMPLETED",
                "assigned_robot_id": robots[step["affinity_group"]],
                "claimed_at": at + timedelta(seconds=start),
                "completed_at": at + timedelta(seconds=end),
            }
        )
    return out


SEQUENTIAL_WINDOWS = {
    "scout_go": (0, 2),
    "scout_inspect": (2, 3),
    "dock_pickup": (3, 5),
    "dock_load": (5, 6),
    "dock_trip": (6, 8),
    "dock_unload": (8, 9),
}
SEQUENTIAL_ROBOTS = {"scout": "jackal1", "dock_cargo": "husky1"}


def test_sequential_runtime_names_both_tasks_and_their_times():
    rows = _rows(steps("EASY_SEQUENTIAL"), SEQUENTIAL_ROBOTS, SEQUENTIAL_WINDOWS)
    out = evaluate_runtime(rows, EXPECTATIONS["EASY_SEQUENTIAL"], status="COMPLETED", violations=0)
    assert out["ok"], out
    sequence = out["sequence"]
    assert (
        sequence["inspection"]["task_id"] == "task-2"
        and sequence["inspection"]["robot"] == "jackal1"
    )
    assert sequence["first_cargo_task"]["task_id"] == "task-3"
    assert sequence["first_cargo_task"]["robot"] == "husky1"
    assert sequence["first_is_pickup_navigation"] and sequence["gap_s"] == 0.0


def test_correct_looking_sequential_run_without_the_dependency_fails():
    """The clock agrees (maybe the aisle was busy), but the plan never said the husky must wait."""
    dag = _mutate("EASY_SEQUENTIAL", _no_sequence_dependency)
    rows = _rows(dag, SEQUENTIAL_ROBOTS, SEQUENTIAL_WINDOWS)
    out = evaluate_runtime(rows, EXPECTATIONS["EASY_SEQUENTIAL"], status="COMPLETED", violations=0)
    assert out["sequence"]["pickup_after_inspection"]
    assert out["first_failed"] == "stored_dependency_path"


def test_sequential_runtime_rejects_an_early_start_and_one_robot():
    early = _rows(
        steps("EASY_SEQUENTIAL"), SEQUENTIAL_ROBOTS, {**SEQUENTIAL_WINDOWS, "dock_pickup": (2.5, 5)}
    )
    out = evaluate_runtime(early, EXPECTATIONS["EASY_SEQUENTIAL"], status="COMPLETED", violations=0)
    assert out["first_failed"] == "first_pickup_after_inspection_completed"
    same = _rows(
        steps("EASY_SEQUENTIAL"), {"scout": "husky1", "dock_cargo": "husky1"}, SEQUENTIAL_WINDOWS
    )
    out = evaluate_runtime(same, EXPECTATIONS["EASY_SEQUENTIAL"], status="COMPLETED", violations=0)
    assert not out["checks"]["different_robots"]
    assert not out["checks"]["capability_forced_robots"]


def test_parallelism_is_not_measured_when_nothing_ran():
    out = evaluate_parallelism([], EXPECTATIONS["EASY_PARALLEL"])
    assert out == {
        "ok": False,
        "measured": False,
        "three_way_s": None,
        "three_way_tasks": [],
        "peak_robots": 0,
        "makespan_s": None,
    }


# --- the c5_easy prompt ---------------------------------------------------------------------------------


class Capture:
    def __init__(self):
        self.messages = []

    async def ainvoke(self, messages):
        self.messages.append(messages)
        return SimpleNamespace(content='{"mission_summary": "x", "steps": []}')


BANNED = (
    "EASY_",
    "PLAN_",
    "first_failed",
    "three_way",
    "Expectation",
    "husky1 carries",
    "jackal1 inspects",
)


@pytest.mark.parametrize("case", list(TEXT))
@pytest.mark.asyncio
async def test_c5_easy_prompt_has_facts_guidance_and_no_answers(case, topo):
    capture = Capture()
    node = make_interpretation_node(topo, llm=capture, planner_prompt="c5_easy")
    candidate = {
        "steps": [{"step_key": "p", "primitive_type": "NAVIGATE_TO", "target_node": "dock"}]
    }
    await node({"text": TEXT[case]})
    errors = ["Step 'p' is wrong.", "Step 'p' is wrong.", "Other error."]
    await node({"text": TEXT[case], "validation_errors": errors, "dag_candidate": candidate})
    first, retry = capture.messages
    for system, user in (first, retry):
        assert system[1] == first[0][1]  # the same system prompt on every attempt
        examples = (
            system[1]
            .split("Examples of the output:", 1)[1]
            .split("Warehouse landmark index:", 1)[0]
        )
        assert set(re.findall(r"box_[a-d]_\d{3}", examples)) == {"box_a_004", "box_d_038"}
        assert "Two different kinds of waiting" in system[1]
        assert "max_shelf_box_m gives the largest box depth and" in system[1]
        facts = system[1].split("Catalog facts for the boxes named in the mission", 1)[1]
        for fact in mentioned_box_facts(TEXT[case]):
            assert (
                f'"id": "{fact["id"]}"' in facts
                and f'"shelf_level": {fact["shelf_level"]}' in facts
            )
        for banned in BANNED:
            assert banned not in system[1] and banned not in user[1], banned
        assert user[1].startswith(f"Mission: {TEXT[case]}")
    assert "p NAVIGATE_TO dock group=None" in retry[1][1]
    assert retry[1][1].count("Step 'p' is wrong.") == 1 and "Other error." in retry[1][1]


@pytest.mark.asyncio
async def test_default_prompt_is_untouched_by_the_variant(topo):
    default, explicit = Capture(), Capture()
    await make_interpretation_node(topo, llm=default)({"text": TEXT["EASY_SIMPLE"]})
    await make_interpretation_node(topo, llm=explicit, planner_prompt="default")(
        {"text": TEXT["EASY_SIMPLE"], "dag_candidate": {"steps": []}}
    )
    assert default.messages == explicit.messages
    assert (
        "box_b_003" in default.messages[0][0][1]
        and "kinds of waiting" not in default.messages[0][0][1]
    )
    retry = build_interpretation_messages("x", {}, validation_feedback=["e", "e"])[1][1]
    assert retry.endswith("Correct the previous plan using these validation errors:\n- e\n- e")


def test_compact_candidate_handles_bad_answers():
    assert compact_candidate(None) == "(your previous answer could not be read as a plan)"
    assert (
        compact_candidate({"steps": [], "infeasible_reason": "no"})
        == "(no steps; infeasible_reason: 'no')"
    )
    with pytest.raises(ValueError):
        build_interpretation_messages("x", {}, variant="other")


# --- controls through the real validator and sim_mock dispatcher ------------------------------------------


async def _control(services, monkeypatch, case, config):
    db, redis = services
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0.05)
    scenario = next(s for s in EASY_SCENARIOS if s.id == case)
    return await run_case(
        db,
        redis,
        topo,
        scenario,
        config,
        reservations=PathReservations(topo),
        execution_timeout_s=30,
        planner_prompt="c5_easy",
    )


@pytest.mark.asyncio
async def test_easy_controls_validate_and_execute(services, monkeypatch):
    for case in ("EASY_SIMPLE", "EASY_PARALLEL", "EASY_PARALLEL_TRUCK_GATE", "EASY_SEQUENTIAL"):
        result = await _control(services, monkeypatch, case, "CONTROL_PARALLEL")
        verdict = result["planning"]
        assert result["status"] == "COMPLETED", (case, result["trace"]["failure_stage"])
        assert verdict["plan_first"]["ok"] and verdict["plan_accepted"]["ok"], case
        assert verdict["runtime"]["ok"], (case, verdict["runtime"])
        assert all(row["task_id"] for row in result["artifact"]["task_rows"])
        if case == "EASY_SEQUENTIAL":
            sequence = verdict["runtime"]["sequence"]
            assert sequence["inspection"]["robot"] == "jackal1"
            assert sequence["first_cargo_task"]["robot"] in ("husky1", "mir1")
            assert sequence["first_is_pickup_navigation"]
        if case in ("EASY_PARALLEL", "EASY_PARALLEL_TRUCK_GATE"):
            assert verdict["parallelism"]["measured"]


@pytest.mark.asyncio
async def test_easy_sequential_control_serializes_the_shipments(services, monkeypatch):
    result = await _control(services, monkeypatch, "EASY_PARALLEL", "CONTROL_SEQUENTIAL")
    assert result["status"] == "COMPLETED"
    verdict = result["planning"]
    assert not verdict["plan_first"]["ok"]
    assert verdict["parallelism"]["measured"] and verdict["parallelism"]["three_way_s"] == 0
