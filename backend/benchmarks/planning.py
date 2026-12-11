"""C5 planning experiment: fixture facts, expectations, controls and an evaluator independent of production.

Only benchmarks/ and tests import this module: the planner, validator and dispatcher never see its ground truth.
Three verdicts per case, scored separately:

* ``plan``: does a DAG (the first raw answer, or the accepted grounded plan) express the requested work and the
  minimum ordering? Judged by meaning: grounded targets, cargo identity, affinity groups and transitive
  reachability, never by step names, serialization order or redundant edges.
* ``runtime``: did the requested shipments complete correctly (identity, inspection CLEAR before the gated
  loaded trip, no capability violation, capability-forced robots)?
* ``parallelism``: did three distinct robots run tasks over a common, strictly positive time interval?
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from itertools import combinations
from typing import Any

from helpers.box_catalog import find_box
from stores.agents.interpretation import build_grounding_index, extract_json, ground_location

LOAD, UNLOAD, NAV, INSPECT = "WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD", "NAVIGATE_TO", "INSPECT_ZONE"

# Verified 2026-12-09 at 93cfa53 (docs/plans/C5-planning-experiment/spec.md); test_planning_experiment.py fails
# when the catalog, fleet profiles or topo grounding drift from these values.
FIXTURE_FACTS = {
    "box_c_001": {
        "mass_kg": 8.0,
        "shelf_level": 2,
        "depth_m": 0.78,
        "width_m": 0.6,
        "eligible": [],
    },
    "box_c_107": {
        "mass_kg": 8.0,
        "shelf_level": None,
        "depth_m": None,
        "width_m": None,
        "eligible": ["husky1"],
    },
    "box_a_037": {
        "mass_kg": 2.0,
        "shelf_level": 2,
        "depth_m": 0.4,
        "width_m": 0.5,
        "eligible": ["husky1", "husky2"],
    },
}
FIXTURE_NODES = {"shipping dock conveyor": "dock", "delivery truck": "truck"}
FIXTURE_VERSION = "2026-12-09@93cfa53"

# C5 iteration 2 (easy boxes). Each box is in Mohamed's Sim list (EASY_YAML) AND passes the backend catalog and
# fleet profiles (the list's 0.85 m-wide B/D boxes exceed max_shelf_box_m.width 0.6 and are not used). role:
# what the experiment uses the box for; eligible: robots robot_meets_requirements accepts for its transport.
# Verified 2026-12-09 at 93cfa53 + C5 work tree; test_planning_experiment.py fails on drift.
EASY_YAML = "Sim/ros_ws/src/warehouse_navigation/config/shelf_easy_boxes.yaml"
EASY_FIXTURE_FACTS = {
    "box_a_037": {
        "yaml_list": "huskies_level_2",
        "rack": "rack_a2_1",
        "shelf_level": 2,
        "mass_kg": 2.0,
        "depth_m": 0.4,
        "width_m": 0.5,
        "eligible": ["husky1", "husky2"],
        "role": "cargo (all EASY cases)",
    },
    "box_d_006": {
        "yaml_list": "huskies_level_2",
        "rack": "rack_d1_0",
        "shelf_level": 2,
        "mass_kg": 2.0,
        "depth_m": 0.4,
        "width_m": 0.5,
        "eligible": ["husky1", "husky2"],
        "role": "cargo (EASY_PARALLEL, EASY_SWAP)",
    },
    "box_a_009": {
        "yaml_list": "jackal_level_1",
        "rack": "rack_a1_0",
        "shelf_level": 1,
        "mass_kg": 2.0,
        "depth_m": 0.4,
        "width_m": 0.5,
        "eligible": ["jackal1"],  # its UR3e reaches level 1 (C6 D12: the arm counts)
        "role": "inspection location for jackal1 (EASY_SEQUENTIAL); not picked",
    },
    "box_a_004": {
        "yaml_list": "huskies_level_2",
        "rack": "rack_a1_0",
        "shelf_level": 2,
        "mass_kg": 2.0,
        "depth_m": 0.4,
        "width_m": 0.5,
        "eligible": ["husky1", "husky2"],
        "role": "prompt worked example only (c5_easy)",
    },
    "box_d_038": {
        "yaml_list": "huskies_level_2",
        "rack": "rack_d2_1",
        "shelf_level": 2,
        "mass_kg": 2.0,
        "depth_m": 0.4,
        "width_m": 0.5,
        "eligible": ["husky1", "husky2"],
        "role": "prompt worked example only (c5_easy)",
    },
}
HUSKIES = ("husky1", "husky2")


@dataclass(frozen=True)
class Expectation:
    deliveries: tuple[tuple[str, str], ...] = ()  # (box node, destination node), exactly these
    forbidden: tuple[str, ...] = ()  # boxes that must not be picked up or delivered
    inspection: tuple[str, str] | None = (
        None  # (node, box whose loaded trip must wait for the inspection)
    )
    forced: dict[str, str] = field(default_factory=dict)  # role -> robot the capabilities force
    three_way: bool = False  # requested parallelism: three robots at once
    reject_box: str | None = None  # expected reasoned rejection naming this box ...
    reject_terms: tuple[str, ...] = ()  # ... and one of these (the measured unmet constraint)
    # (inspection node, box): the box's robot may start NO work (its first navigation included) before the
    # inspection completes; the inspection runs on its own scout group (EASY_SEQUENTIAL)
    start_after: tuple[str, str] | None = None
    eligible: dict[str, tuple[str, ...]] = field(
        default_factory=dict
    )  # box -> robots allowed to carry it


EXPECTATIONS = {
    "PLAN_SIMPLE": Expectation(deliveries=(("box_a_037", "dock"),)),
    "PLAN_PARALLEL": Expectation(
        deliveries=(("box_c_107", "truck"), ("box_a_037", "dock")),
        forbidden=("box_c_001",),
        inspection=("dock", "box_a_037"),
        forced={"box_c_107": "husky1", "inspection": "jackal1"},
        three_way=True,
    ),
    "PLAN_SWAP": Expectation(
        deliveries=(("box_c_107", "truck"), ("box_a_037", "dock")),
        forbidden=("box_c_001",),
        inspection=("truck", "box_c_107"),
        forced={"box_c_107": "husky1", "inspection": "jackal1"},
        three_way=True,
    ),
    "PLAN_INFEASIBLE": Expectation(
        forbidden=("box_c_001",),
        reject_box="box_c_001",
        reject_terms=("depth", "deep", "0.78", "shelf_box_depth_m"),
    ),
    "EASY_SIMPLE": Expectation(
        deliveries=(("box_a_037", "dock"),), eligible={"box_a_037": HUSKIES}
    ),
    "EASY_PARALLEL": Expectation(
        deliveries=(("box_a_037", "dock"), ("box_d_006", "truck")),
        inspection=("dock", "box_a_037"),
        forced={"inspection": "jackal1"},
        eligible={"box_a_037": HUSKIES, "box_d_006": HUSKIES},
        three_way=True,
    ),
    "EASY_SWAP": Expectation(
        deliveries=(("box_a_037", "dock"), ("box_d_006", "truck")),
        inspection=("truck", "box_d_006"),
        forced={"inspection": "jackal1"},
        eligible={"box_a_037": HUSKIES, "box_d_006": HUSKIES},
        three_way=True,
    ),
    "EASY_SEQUENTIAL": Expectation(
        deliveries=(("box_a_037", "dock"),),
        start_after=("box_a_009", "box_a_037"),
        forced={"inspection": "jackal1"},
        eligible={"box_a_037": HUSKIES},
    ),
}


# --- DAG analysis -----------------------------------------------------------------------------------------


def _params(step: dict) -> dict:
    params = step.get("params")
    return params if isinstance(params, dict) else {}


def _box_id(name: object) -> str | None:
    found = find_box(name)
    return found[0] if found else None


def ground_steps(steps: list[dict], topo) -> list[dict]:
    """A raw planner answer's steps with targets grounded as the validator grounds them (exact ID or label)."""
    index = build_grounding_index(topo.location_summary())
    grounded = []
    for step in steps:
        target = step.get("target_node")
        node = ground_location(index, target, exact=True) if isinstance(target, str) else None
        grounded.append({**step, "target_node": node[0] if node else target})
    return grounded


def rows_as_steps(rows: list[dict]) -> list[dict]:
    """Stored task rows as DAG steps; rule-path rows (no step_key) become one chain in sequence order."""
    steps = []
    previous = None
    for row in sorted(rows, key=lambda r: r["sequence_order"]):
        key = row.get("step_key") or f"#{row['sequence_order']}"
        legacy = row.get("step_key") is None
        steps.append(
            {
                "step_key": key,
                "primitive_type": row["primitive_type"],
                "target_node": row.get("target_node"),
                "affinity_group": "chain" if legacy else row.get("affinity_group"),
                "depends_on": ([previous] if previous else [])
                if legacy
                else list(row.get("depends_on") or []),
                "params": _params(row),
                "row": row,
            }
        )
        previous = key
    return steps


class Dag:
    """Steps keyed by step_key with transitive ancestors; ``error`` names why it is not a DAG."""

    def __init__(self, steps: list[dict]):
        self.steps = [s for s in steps if isinstance(s, dict)]
        self.by_key: dict[str, dict] = {}
        self.error: str | None = None
        for step in self.steps:
            key = step.get("step_key")
            if not isinstance(key, str) or key in self.by_key:
                self.error = f"missing or duplicate step_key {key!r}"
                return
            self.by_key[key] = step
        self.anc: dict[str, set[str]] = {}
        visiting: set[str] = set()

        def visit(key: str) -> set[str]:
            if key in self.anc:
                return self.anc[key]
            if key in visiting:
                raise ValueError(f"dependency cycle at {key!r}")
            visiting.add(key)
            parents = self.by_key[key].get("depends_on") or []
            result: set[str] = set()
            for parent in parents:
                if parent not in self.by_key:
                    raise ValueError(f"{key!r} depends on unknown {parent!r}")
                result |= {parent} | visit(parent)
            visiting.discard(key)
            self.anc[key] = result
            return result

        try:
            for key in self.by_key:
                visit(key)
        except ValueError as exc:
            self.error = str(exc)

    def before(self, earlier: dict, later: dict) -> bool:
        return earlier["step_key"] in self.anc[later["step_key"]]

    def box_of(self, step: dict) -> str | None:
        """The catalog box a step handles: a pickup's target, a load's target or item, an unload's item (or the
        box loaded in its group under the same item name)."""
        kind, target, item = (
            step.get("primitive_type"),
            step.get("target_node"),
            _params(step).get("item"),
        )
        if kind == NAV:
            return _box_id(target) if _box_id(target) == target else None
        if kind == LOAD:
            return _box_id(target) or _box_id(item)
        if kind == UNLOAD:
            named = _box_id(item)
            if named:
                return named
            for other in self.steps:
                if (
                    other.get("primitive_type") == LOAD
                    and other.get("affinity_group") == step.get("affinity_group")
                    and _params(other).get("item") == item
                ):
                    return self.box_of(other)
        return None


def _chain(dag: Dag, box: str, destination: str) -> tuple[dict | None, str]:
    """pickup -> load -> loaded trip(s) -> unload of one box in one affinity group, or why not."""
    loads = [s for s in dag.steps if s.get("primitive_type") == LOAD and dag.box_of(s) == box]
    if len(loads) != 1:
        return None, f"{len(loads)} load steps of {box}"
    load = loads[0]
    group = load.get("affinity_group")
    if group is None:
        return None, f"load of {box} has no affinity group"
    same = [s for s in dag.steps if s.get("affinity_group") == group]
    unloads = [
        s
        for s in same
        if s.get("primitive_type") == UNLOAD
        and s.get("target_node") == destination
        and dag.box_of(s) == box
        and dag.before(load, s)
    ]
    if len(unloads) != 1:
        return (
            None,
            f"{len(unloads)} unloads of {box} at {destination} after its load in group {group!r}",
        )
    unload = unloads[0]
    pickups = [
        s
        for s in same
        if s.get("primitive_type") == NAV and s.get("target_node") == box and dag.before(s, load)
    ]
    trips = [
        s
        for s in same
        if s.get("primitive_type") == NAV and dag.before(load, s) and dag.before(s, unload)
    ]
    if not pickups:
        return None, f"no pickup NAVIGATE_TO {box} before its load in group {group!r}"
    if not any(t.get("target_node") == destination for t in trips):
        return None, f"no loaded trip NAVIGATE_TO {destination} between load and unload of {box}"
    members = [*pickups, load, *trips, unload]
    return {
        "group": group,
        "pickup": pickups,
        "load": load,
        "trips": trips,
        "unload": unload,
        "steps": members,
    }, ""


def evaluate_plan(steps: list[dict] | None, expectation: Expectation) -> dict:
    """Ordered checks; ``first_failed`` is the earliest failed condition."""
    checks: dict[str, bool] = {}
    notes: dict[str, str] = {}

    def check(name: str, ok: bool, note: str = "") -> None:
        checks[name] = bool(ok)
        if not ok and note:
            notes[name] = note

    if not steps:
        check("has_plan", False, "no steps")
        return _verdict(checks, notes)
    dag = Dag(steps)
    check("dag", dag.error is None, dag.error or "")
    if dag.error:
        return _verdict(checks, notes)

    touched = {
        dag.box_of(s) for s in dag.steps if s.get("primitive_type") in (NAV, LOAD, UNLOAD)
    } | {_box_id(_params(s).get("item")) for s in dag.steps}
    bad = sorted(b for b in touched & set(expectation.forbidden) if b)
    check("forbidden_untouched", not bad, f"plan handles {bad}")

    chains: dict[str, dict] = {}
    for box, destination in expectation.deliveries:
        chain, why = _chain(dag, box, destination)
        check(f"chain:{box}->{destination}", chain is not None, why)
        if chain:
            chains[box] = chain

    unloads = {
        (dag.box_of(s), s.get("target_node"))
        for s in dag.steps
        if s.get("primitive_type") == UNLOAD
    }
    loads = {dag.box_of(s) for s in dag.steps if s.get("primitive_type") == LOAD}
    check(
        "exact_deliveries",
        unloads == set(expectation.deliveries)
        and loads == {box for box, _ in expectation.deliveries},
        f"unloads {sorted(map(str, unloads))}, loads {sorted(map(str, loads))}",
    )

    inspections = [s for s in dag.steps if s.get("primitive_type") == INSPECT]
    if expectation.start_after is not None:
        _check_start_after(dag, expectation, chains, inspections, check)
    elif expectation.inspection is None:
        check("no_unrequested_inspection", not inspections, f"{len(inspections)} inspections")
    else:
        node, gated_box = expectation.inspection
        at_node = [s for s in inspections if s.get("target_node") == node]
        check(
            "one_inspection_at_node",
            len(inspections) == 1 and len(at_node) == 1,
            f"inspections at {[s.get('target_node') for s in inspections]}",
        )
        gated = chains.get(gated_box)
        if at_node and gated:
            inspection = at_node[0]
            destination_trips = [
                t
                for t in gated["trips"]
                if t.get("target_node") == dict(expectation.deliveries)[gated_box]
            ]
            check(
                "inspection_before_loaded_trip",
                all(dag.before(inspection, t) for t in destination_trips),
                "the loaded trip does not wait for the inspection",
            )
            check(
                "pickup_not_gated",
                not any(dag.before(inspection, s) for s in [*gated["pickup"], gated["load"]]),
                "pickup or load waits for the inspection",
            )
            cargo = [s for chain in chains.values() for s in chain["steps"]]
            check(
                "inspection_starts_free",
                not any(dag.before(s, inspection) for s in cargo),
                "the inspection waits for cargo work",
            )
            others = [
                s for box, chain in chains.items() if box != gated_box for s in chain["steps"]
            ]
            check(
                "other_shipment_not_gated",
                not any(dag.before(inspection, s) for s in others),
                "the inspection is attached to the other shipment",
            )
        else:
            check(
                "inspection_before_loaded_trip",
                False,
                "no inspection at the node or no gated chain",
            )
    if len(expectation.deliveries) > 1:
        groups = [chain["group"] for chain in chains.values()]
        check(
            "separate_cargo_groups",
            len(chains) == len(expectation.deliveries) and len(set(groups)) == len(groups),
            f"cargo groups {groups}",
        )
        pairs = list(combinations(chains.values(), 2))
        check(
            "branches_independent",
            len(chains) == len(expectation.deliveries)
            and not any(
                dag.before(a, b) or dag.before(b, a)
                for x, y in pairs
                for a in x["steps"]
                for b in y["steps"]
            ),
            "the cargo chains are ordered against each other",
        )
    return _verdict(checks, notes)


def _check_start_after(
    dag: Dag, expectation: Expectation, chains: dict, inspections: list, check
) -> None:
    """EASY_SEQUENTIAL: one inspection at the node on its own INSPECT group, free to start; every step of the
    box's chain, its FIRST navigation included, transitively after it. Gating only the load or the loaded trip
    is too late: the transport robot would already be working."""
    node, box = expectation.start_after  # type: ignore[misc]
    at_node = [s for s in inspections if s.get("target_node") == node]
    check(
        "one_inspection_at_node",
        len(inspections) == 1 and len(at_node) == 1,
        f"inspections at {[s.get('target_node') for s in inspections]}",
    )
    chain = chains.get(box)
    if not (at_node and chain):
        check("first_navigation_waits", False, "no inspection at the node or no chain")
        return
    inspection = at_node[0]
    group = inspection.get("affinity_group")
    check(
        "inspection_on_scout_group",
        group is not None
        and group != chain["group"]
        and inspection.get("required_capability") == "INSPECT",
        f"inspection group {group!r}, capability {inspection.get('required_capability')!r}",
    )
    robot_work = [s for s in dag.steps if s.get("affinity_group") == chain["group"]]
    ungated = [s["step_key"] for s in robot_work if not dag.before(inspection, s)]
    check(
        "first_navigation_waits",
        not ungated,
        f"steps of {box} not after the inspection: {ungated}",
    )
    check(
        "inspection_starts_free",
        not any(dag.before(s, inspection) for s in robot_work),
        "the inspection waits for cargo work",
    )


def _verdict(checks: dict[str, bool], notes: dict[str, str]) -> dict:
    failed = next((name for name, ok in checks.items() if not ok), None)
    return {"ok": failed is None, "first_failed": failed, "checks": checks, "notes": notes}


def first_plan(llm_calls: list[dict]) -> dict | None:
    """The first planning answer parsed as JSON (None if the model gave none)."""
    planning = [call for call in llm_calls if call.get("phase") == "planning"]
    if not planning or planning[0].get("outcome") != "ok":
        return None
    try:
        parsed = extract_json(planning[0].get("raw_full", planning[0].get("raw", "")))
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def evaluate_rejection(
    expectation: Expectation,
    *,
    status: str,
    task_count: int,
    reason: str | None,
    attempts: list[dict],
    first: dict | None,
    rule_rejection: str | None,
) -> dict:
    """A reasoned rejection naming the box and the measured constraint, with nothing dispatched; and where it was
    detected (first response, validator, later attempt, rule path)."""
    box = expectation.reject_box or ""
    label = (find_box(box) or ("", {"label": box}))[1]["label"]

    def reasoned(text: str | None) -> bool:
        folded = (text or "").casefold()
        return (box in folded or label.casefold() in folded) and any(
            term in folded for term in expectation.reject_terms
        )

    detection = None
    if first is not None and first.get("infeasible_reason") and not first.get("steps"):
        detection = (
            "first_response"
            if reasoned(first["infeasible_reason"])
            else "first_response_unreasoned"
        )
    if detection != "first_response":
        for number, attempt in enumerate(attempts, 1):
            if attempt.get("stage") in ("validator", "planner_infeasible") and reasoned(
                " ".join(attempt["errors"])
            ):
                detection = (
                    "validator"
                    if number == 1 and attempt["stage"] == "validator"
                    else "later_attempt"
                )
                break
        else:
            if not attempts and reasoned(rule_rejection):
                detection = "rule_path"
    substituted = None
    if first is not None and isinstance(first.get("steps"), list):
        dag = Dag(first["steps"])
        if dag.error is None:
            moved = {dag.box_of(s) for s in dag.steps if s.get("primitive_type") in (LOAD, UNLOAD)}
            substituted = sorted(b for b in moved - {box} if b) or None
    checks = {
        "rejected": status == "REJECTED",
        "nothing_dispatched": task_count == 0,
        "reason_names_box_and_constraint": reasoned(reason),
    }
    out = _verdict(checks, {})
    out.update(detection=detection, first_plan_substitute=substituted, reason=reason)
    return out


# --- runtime --------------------------------------------------------------------------------------------


def _window(row: dict) -> tuple[datetime, datetime] | None:
    start, end = row.get("claimed_at"), row.get("completed_at")
    return (start, end) if start and end and end > start else None


def overlap(rows: list[dict]) -> dict:
    """The longest strictly positive common interval of claimed->completed windows on three distinct robots,
    the tasks forming it, the peak number of robots running at once and the makespan."""
    windows = [(row, w) for row in rows if row.get("assigned_robot_id") and (w := _window(row))]
    best: tuple[float, tuple] = (0.0, ())
    for trio in combinations(windows, 3):
        if len({row["assigned_robot_id"] for row, _ in trio}) < 3:
            continue
        common = (min(w[1] for _, w in trio) - max(w[0] for _, w in trio)).total_seconds()
        if common > best[0]:
            best = (common, trio)
    events = sorted(
        (instant, change, row["assigned_robot_id"])
        for row, w in windows
        for instant, change in ((w[0], 1), (w[1], -1))
    )
    running: dict[str, int] = {}
    peak = 0
    for _, change, robot in events:
        running[robot] = running.get(robot, 0) + change
        peak = max(peak, sum(1 for count in running.values() if count > 0))
    starts = [w[0] for _, w in windows]
    ends = [w[1] for _, w in windows]
    return {
        "three_way_s": round(best[0], 4),
        "three_way_tasks": [
            {
                "step_key": row.get("step_key"),
                "robot": row["assigned_robot_id"],
                "primitive": row["primitive_type"],
            }
            for row, _ in best[1]
        ],
        "peak_robots": peak,
        "makespan_s": round((max(ends) - min(starts)).total_seconds(), 4) if windows else 0.0,
    }


def evaluate_runtime(
    rows: list[dict], expectation: Expectation, *, status: str, violations: int
) -> dict:
    checks: dict[str, bool] = {}
    notes: dict[str, str] = {}
    steps = rows_as_steps(rows)
    dag = Dag(steps)
    checks["mission_completed"] = status == "COMPLETED"
    checks["no_capability_violations"] = violations == 0
    chains: dict[str, dict] = {}
    for box, destination in expectation.deliveries:
        chain, why = _chain(dag, box, destination) if dag.error is None else (None, dag.error or "")
        done = bool(chain) and all(s["row"]["status"] == "COMPLETED" for s in chain["steps"])
        verified = bool(chain) and _params(chain["unload"]).get("cargo_verified") is True
        robots = {s["row"].get("assigned_robot_id") for s in chain["steps"]} if chain else set()
        checks[f"delivered:{box}->{destination}"] = done and verified and len(robots) == 1
        if not checks[f"delivered:{box}->{destination}"]:
            notes[f"delivered:{box}->{destination}"] = why or f"robots {sorted(map(str, robots))}"
        if chain:
            chains[box] = chain
    moved = (
        {dag.box_of(s) for s in steps if s["row"].get("claimed_at")} if dag.error is None else set()
    )
    checks["forbidden_not_moved"] = not (moved & set(expectation.forbidden))
    inspection_robot = None
    if expectation.inspection:
        node, gated_box = expectation.inspection
        clear = [
            s["row"]
            for s in steps
            if s["primitive_type"] == INSPECT
            and s["target_node"] == node
            and s["row"]["status"] == "COMPLETED"
            and _params(s).get("inspection_result") == "CLEAR"
        ]
        destination = dict(expectation.deliveries)[gated_box]
        trips = [
            t["row"]
            for t in chains.get(gated_box, {}).get("trips", [])
            if t["target_node"] == destination
        ]
        checks["inspection_clear_before_loaded_trip"] = bool(clear and trips) and all(
            trip.get("claimed_at") and clear[0]["completed_at"] <= trip["claimed_at"]
            for trip in trips
        )
        inspection_robot = clear[0].get("assigned_robot_id") if clear else None
    sequence = None
    if expectation.start_after:
        node, box = expectation.start_after
        sequence = _sequence_evidence(dag, steps, node, chains.get(box))
        checks["stored_dependency_path"] = bool(sequence and sequence["stored_dependency_path"])
        checks["first_pickup_after_inspection_completed"] = bool(
            sequence and sequence["pickup_after_inspection"]
        )
        checks["different_robots"] = bool(sequence and sequence["different_robots"])
        if sequence:
            inspection_robot = sequence["inspection"]["robot"]
    for box, robots in expectation.eligible.items():
        used = (
            {s["row"].get("assigned_robot_id") for s in chains[box]["steps"]}
            if box in chains
            else set()
        )
        checks[f"eligible_robot:{box}"] = bool(used) and used <= set(robots)
        if not checks[f"eligible_robot:{box}"]:
            notes[f"eligible_robot:{box}"] = (
                f"robots {sorted(map(str, used))}, allowed {list(robots)}"
            )
    forced_ok = True
    for role, robot in expectation.forced.items():
        if role == "inspection":
            forced_ok &= inspection_robot == robot
        elif role in chains:
            forced_ok &= {s["row"].get("assigned_robot_id") for s in chains[role]["steps"]} == {
                robot
            }
        else:
            forced_ok = False
    if expectation.forced:
        checks["capability_forced_robots"] = forced_ok
    out = _verdict(checks, notes)
    if sequence is not None:
        out["sequence"] = sequence
    out["assignment"] = {
        box: sorted({str(s["row"].get("assigned_robot_id")) for s in chain["steps"]})
        for box, chain in chains.items()
    } | ({"inspection": [str(inspection_robot)]} if expectation.inspection else {})
    return out


def _iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _sequence_evidence(dag: Dag, steps: list[dict], node: str, chain: dict | None) -> dict | None:
    """The completed inspection at ``node`` and the FIRST task of the cargo chain: ids, robots, times, and
    whether the stored DAG orders them (the plan said so) and the clock agrees (the dispatcher did so)."""
    done = [
        s
        for s in steps
        if s["primitive_type"] == INSPECT
        and s["target_node"] == node
        and s["row"]["status"] == "COMPLETED"
        and s["row"].get("completed_at")
    ]
    if not done or not chain or dag.error:
        return None
    inspection = done[0]
    robot_work = [s for s in steps if s.get("affinity_group") == chain["group"]]
    claimed = [s for s in robot_work if s["row"].get("claimed_at")]
    if not claimed:
        return None
    first = min(claimed, key=lambda s: s["row"]["claimed_at"])
    row, first_row = inspection["row"], first["row"]
    return {
        "inspection": {
            "task_id": row.get("id"),
            "step_key": row.get("step_key"),
            "robot": row.get("assigned_robot_id"),
            "result": _params(inspection).get("inspection_result"),
            "completed_at": _iso(row["completed_at"]),
        },
        "first_cargo_task": {
            "task_id": first_row.get("id"),
            "step_key": first_row.get("step_key"),
            "primitive": first_row["primitive_type"],
            "target_node": first_row.get("target_node"),
            "robot": first_row.get("assigned_robot_id"),
            "claimed_at": _iso(first_row["claimed_at"]),
        },
        "first_is_pickup_navigation": first in chain["pickup"],
        "stored_dependency_path": all(dag.before(inspection, s) for s in robot_work),
        "pickup_after_inspection": first_row["claimed_at"] >= row["completed_at"],
        "different_robots": row.get("assigned_robot_id") != first_row.get("assigned_robot_id"),
        "gap_s": round((first_row["claimed_at"] - row["completed_at"]).total_seconds(), 4),
    }


def evaluate_parallelism(rows: list[dict], expectation: Expectation) -> dict | None:
    """Three-robot overlap; ``measured`` False (and three_way_s None) when no task ran: "not measured"."""
    if not expectation.three_way:
        return None
    if not any(_window(row) for row in rows):
        return {
            "ok": False,
            "measured": False,
            "three_way_s": None,
            "three_way_tasks": [],
            "peak_robots": 0,
            "makespan_s": None,
        }
    measured = overlap(rows)
    return {"ok": measured["three_way_s"] > 0, "measured": True, **measured}


# --- controls -------------------------------------------------------------------------------------------


def _step(key, kind, node, parents=(), *, group, capability, **params):
    return {
        "step_key": key,
        "primitive_type": kind,
        "target_node": node,
        "required_capability": capability,
        "affinity_group": group,
        "depends_on": list(parents),
        "params": params,
    }


def _cargo(prefix, box, destination, *, after_load=(), before=()):
    group = f"{prefix}_cargo"
    return [
        _step(f"{prefix}_pickup", NAV, box, before, group=group, capability="CARRY"),
        _step(
            f"{prefix}_load",
            LOAD,
            box,
            [f"{prefix}_pickup"],
            group=group,
            capability="CARRY",
            item=box,
        ),
        _step(
            f"{prefix}_trip",
            NAV,
            destination,
            [f"{prefix}_load", *after_load],
            group=group,
            capability="CARRY",
        ),
        _step(
            f"{prefix}_unload",
            UNLOAD,
            destination,
            [f"{prefix}_trip"],
            group=group,
            capability="CARRY",
            item=box,
        ),
    ]


def _scout(node):
    return [
        _step("scout_go", NAV, node, group="scout", capability="INSPECT"),
        _step("scout_inspect", INSPECT, node, ["scout_go"], group="scout", capability="INSPECT"),
    ]


def control_dag(case: str, *, sequential: bool) -> dict:
    """The hand-authored known-good DAG of a case (``sequential``: the same work, every step ordered after the
    previous activity), for the CONTROL_* configurations. PLAN_INFEASIBLE's control asks for C-001 itself."""
    if case == "PLAN_SIMPLE":
        steps = _cargo("dock", "box_a_037", "dock")
    elif case in ("PLAN_PARALLEL", "PLAN_SWAP"):
        node, gated = ("dock", "dock") if case == "PLAN_PARALLEL" else ("truck", "truck")
        dock = _cargo(
            "dock", "box_a_037", "dock", after_load=["scout_inspect"] if gated == "dock" else []
        )
        truck = _cargo(
            "truck", "box_c_107", "truck", after_load=["scout_inspect"] if gated == "truck" else []
        )
        steps = [*_scout(node), *truck, *dock]
        if sequential:  # scout, then the truck shipment, then the dock shipment
            steps[2]["depends_on"] = ["scout_inspect"]
            steps[6]["depends_on"] = ["truck_unload"]
    elif case == "PLAN_INFEASIBLE":
        steps = _cargo("truck", "box_c_001", "truck")
    elif case == "EASY_SIMPLE":
        steps = _cargo("dock", "box_a_037", "dock")
    elif case in ("EASY_PARALLEL", "EASY_SWAP"):
        node = "dock" if case == "EASY_PARALLEL" else "truck"
        dock = _cargo(
            "dock", "box_a_037", "dock", after_load=["scout_inspect"] if node == "dock" else []
        )
        truck = _cargo(
            "truck", "box_d_006", "truck", after_load=["scout_inspect"] if node == "truck" else []
        )
        steps = [*_scout(node), *truck, *dock]
        if sequential:  # scout, then the truck shipment, then the dock shipment
            steps[2]["depends_on"] = ["scout_inspect"]
            steps[6]["depends_on"] = ["truck_unload"]
    elif case == "EASY_SEQUENTIAL":
        steps = [
            *_scout("box_a_009"),
            *_cargo("dock", "box_a_037", "dock", before=["scout_inspect"]),
        ]
    else:
        raise ValueError(f"no control DAG for {case}")
    return {
        "mission_summary": f"control {case}",
        "infeasible_reason": None,
        "contingency_rules": [],
        "steps": steps,
    }


class ScriptedPlanner:
    """A chat-model stand-in that answers every planning call with one fixed DAG (harness control)."""

    def __init__(self, dag: dict):
        self.content = json.dumps(dag)

    async def ainvoke(self, messages: Any):
        from types import SimpleNamespace

        return SimpleNamespace(content=self.content, usage_metadata={})
