"""Validate and ground LLM mission plans before they reach the task queue."""

from __future__ import annotations

import logging
import re
from collections import defaultdict, deque
from itertools import pairwise
from typing import Any

from pydantic import ValidationError

from helpers.box_catalog import (
    box_conflicts,
    derive_requirements,
    describe,
    group_boxes,
    planner_authored,
)
from helpers.config import get_settings
from stores.agents.interpretation import (
    DAGStepSpec,
    PlannedMissionDAG,
    TaskRequirements,
    build_grounding_index,
    get_planning_world_state,
    ground_location,
)
from stores.agents.state import WorkflowState
from stores.topo.TopoGraphStore import TopoGraphStore

logger = logging.getLogger(__name__)

_PLACE_NOUN = (
    r"(?:(?:dock|bay|destination|drop[- ]?off|zone|rack|junction|slot|truck)s?|box(?:es)?)"
)
_PLACE_MODIFIERS = r"(?:(?:the|a|an|shipping|loading|unloading|delivery|storage|warehouse)\s+){0,2}"
_DESTINATION_CHOICE = re.compile(
    r"\b(?:any|available|free|unblocked|non[- ]quarantined|another|alternative|either)"
    rf"\s+{_PLACE_MODIFIERS}{_PLACE_NOUN}\b"
    rf"|\b{_PLACE_NOUN}(?:\s+[\w-]+){{0,2}},?\s+or\s+{_PLACE_MODIFIERS}{_PLACE_NOUN}\b",
    re.IGNORECASE,
)


def _order_steps(
    steps: list[DAGStepSpec], errors: list[str]
) -> tuple[list[str], dict[str, set[str]]]:
    """Apply Kahn's sort with input order as the tie breaker for independent roots."""
    predecessors: dict[str, set[str]] = {}
    successors: dict[str, list[str]] = defaultdict(list)
    integrity_errors = []
    keys = {step.step_key for step in steps}
    for step in steps:
        key = step.step_key
        if key in predecessors:
            integrity_errors.append(f"Duplicate step_key {key!r}.")
            continue
        predecessors[key] = set(step.depends_on)
        for dependency in dict.fromkeys(step.depends_on):
            if dependency not in keys:
                integrity_errors.append(f"Step {key!r} depends on unknown step_key {dependency!r}.")
            successors[dependency].append(key)
    if integrity_errors:
        errors.extend(integrity_errors)
        return [], {}

    indegree = {key: len(dependencies) for key, dependencies in predecessors.items()}
    ready = deque(key for key, count in indegree.items() if count == 0)
    ordered: list[str] = []
    ancestors: dict[str, set[str]] = {}
    while ready:
        key = ready.popleft()
        ordered.append(key)
        ancestors[key] = predecessors[key].union(*(ancestors[dep] for dep in predecessors[key]))
        for successor in successors[key]:
            indegree[successor] -= 1
            if not indegree[successor]:
                ready.append(successor)

    if len(ordered) != len(steps):
        remaining = ", ".join(key for key, count in indegree.items() if count)
        errors.append(f"Dependency cycle prevents ordering these steps: {remaining}.")
        return [], {}
    return ordered, ancestors


def _validate_group(
    name: str,
    steps: list[DAGStepSpec],
    ancestors: dict[str, set[str]],
    eligible: dict[str, set[str]],
    settled: dict[str, str | None],
    active: set[str],
    errors: list[str],
) -> None:
    for previous, step in pairwise(steps):
        if previous.step_key not in ancestors[step.step_key]:
            errors.append(
                f"Affinity group {name!r} must be strictly ordered: "
                f"{previous.step_key!r} and {step.step_key!r} can run concurrently."
            )

    # A currently unavailable robot can start claiming tasks again after planning.
    pinned = {settled[step.step_key] for step in steps if step.step_key in settled}
    if pinned:
        for step in steps:
            if step.step_key not in settled and not pinned <= (eligible[step.step_key] & active):
                errors.append(
                    f"Affinity group {name!r} is already assigned to a robot that cannot run "
                    f"step {step.step_key!r}."
                )
        return

    starters = eligible[steps[0].step_key]
    for step in steps[1:]:
        for robot_id in sorted(starters - eligible[step.step_key]):
            errors.append(
                f"Robot {robot_id!r} can start affinity group {name!r} "
                f"but lacks {step.required_capability} or specs for step {step.step_key!r}. "
                "Apply the group's capability and spec constraints to its first step."
            )


def cargo_group(step: dict) -> tuple[str, str]:
    """A DAG step's cargo group: its affinity group, else the step alone (one robot does a group)."""
    if step.get("affinity_group") is not None:
        return "group", step["affinity_group"]
    return "step", step["step_key"]


def robot_meets_requirements(
    robot: dict, required_capability: str | None, requirements: TaskRequirements
) -> bool:
    """Match a fleet entry using the same optional constraints as the claim query."""
    capabilities = set(robot.get("capabilities") or [])
    required = set(requirements.required_capabilities)
    if required_capability is not None:
        required.add(required_capability)
    if not required <= capabilities:
        return False

    specs = robot.get("specs") or {}
    weight = specs.get("max_payload_kg")
    payload_limit = (
        weight if isinstance(weight, (int, float)) and not isinstance(weight, bool) else 0
    )
    shapes = specs.get("supported_shapes")
    return (
        (
            "min_payload_kg" not in requirements.model_fields_set
            or payload_limit >= requirements.min_payload_kg
        )
        and (
            not requirements.required_shape
            or (isinstance(shapes, list) and requirements.required_shape in shapes)
        )
        and _shelf_ok(specs, requirements)
    )


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _shelf_ok(specs: dict, requirements: TaskRequirements) -> bool:
    """Shelf level and shelf box size: a robot whose specs omit shelf_levels or max_shelf_box_m is not
    constrained by that key; a present but malformed value makes it ineligible (TaskModel agrees)."""
    asked = requirements.model_fields_set
    if "required_shelf_levels" in asked and "shelf_levels" in specs:
        levels = specs["shelf_levels"]
        if not isinstance(levels, list) or not set(requirements.required_shelf_levels) <= {
            level for level in levels if _number(level)
        }:
            return False
    limits = specs.get("max_shelf_box_m")
    for key, field in (("depth", "shelf_box_depth_m"), ("width", "shelf_box_width_m")):
        if field not in asked or "max_shelf_box_m" not in specs:
            continue
        limit = limits.get(key) if isinstance(limits, dict) else None
        if not _number(limit) or limit < getattr(requirements, field):
            return False
    return True


def _validate_domain_step(
    step: DAGStepSpec,
    group: list[DAGStepSpec],
    ancestors: dict[str, set[str]],
    errors: list[str],
) -> None:
    primitive = step.primitive_type
    capabilities = {
        "INSPECT_ZONE": "INSPECT",
        "WAIT_FOR_LOAD": "TRANSPORT_HEAVY",
        "WAIT_FOR_UNLOAD": "TRANSPORT_HEAVY",
    }
    required = capabilities.get(primitive)
    if required is None:
        return
    context = f"Step {step.step_key!r} ({primitive})"
    if step.required_capability != required:
        errors.append(f"{context} must require {required}.")
    if step.affinity_group is None:
        errors.append(f"{context} must have an affinity_group shared with its navigation step.")
        return

    preceding = [earlier for earlier in group if earlier.step_key in ancestors[step.step_key]]
    navigation = next(
        (earlier for earlier in reversed(preceding) if earlier.primitive_type == "NAVIGATE_TO"),
        None,
    )
    if (
        navigation is None
        or navigation.target_node != step.target_node
        or navigation.required_capability != required
    ):
        errors.append(
            f"{context} must follow NAVIGATE_TO {step.target_node!r} with {required} "
            "in the same affinity_group."
        )
    elif primitive == "INSPECT_ZONE" and navigation.step_key not in step.depends_on:
        errors.append(f"{context} must directly depend on {navigation.step_key!r}.")

    if primitive == "WAIT_FOR_UNLOAD" and not any(
        earlier.primitive_type == "WAIT_FOR_LOAD"
        and navigation is not None
        and earlier.step_key in ancestors[navigation.step_key]
        for earlier in preceding
    ):
        errors.append(
            f"{context} must transitively depend on WAIT_FOR_LOAD in the same affinity_group "
            "before the destination navigation."
        )


def validate_dag(
    plan: PlannedMissionDAG,
    topo: TopoGraphStore,
    fleet_state: list[dict],
    quarantined_nodes: list[str],
    *,
    text: str = "",
    settled: dict[str, str | None] | None = None,
    reject_blocked: bool = False,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Return the grounded, ordered plan and exact validator diagnostics."""
    if plan.infeasible_reason or not plan.steps:
        return None, [plan.infeasible_reason or "The planner returned an empty DAG."]

    index = build_grounding_index(topo.location_summary())
    errors: list[str] = []

    def resolve(name: str, context: str) -> str:
        node = ground_location(index, name, exact=True)
        if node is None:
            errors.append(f"{context} location {name!r} is not a known node ID or exact label.")
            return name
        return node[0]

    contingencies = [
        rule.model_copy(
            update={
                "trigger_node": resolve(rule.trigger_node, f"Contingency {i} trigger"),
                "fallback_node": resolve(rule.fallback_node, f"Contingency {i} fallback"),
            }
        )
        for i, rule in enumerate(plan.contingency_rules, start=1)
    ]
    steps = [
        step.model_copy(
            update={"target_node": resolve(step.target_node, f"Step {step.step_key!r} target")}
        )
        for step in plan.steps
    ]
    settled = settled or {}
    # A load step naming two different boxes (target and item) is ambiguous; settled steps are history.
    errors.extend(
        box_conflicts([step.model_dump() for step in steps if step.step_key not in settled])
    )
    # The boxes decide what a cargo group's robot must do (payload, shelf level, box depth and width).
    derived = derive_requirements([step.model_dump() for step in steps], cargo_group)
    steps = [DAGStepSpec.model_validate(step) for step in derived]
    boxes = group_boxes(derived, cargo_group)

    blocked = set(quarantined_nodes)
    alternative_requested = bool(_DESTINATION_CHOICE.search(text))
    contingency_triggers = {rule.trigger_node for rule in contingencies}
    for step in steps:
        target = step.target_node
        if (
            step.primitive_type == "NAVIGATE_TO"
            and step.step_key not in settled
            and target in blocked
            and target in topo.nodes
            and (reject_blocked or alternative_requested or target in contingency_triggers)
        ):
            kind = topo.nodes[target]["type"]
            others = ", ".join(
                sorted(
                    node_id
                    for node_id, node in topo.nodes.items()
                    if node.get("type") == kind and node_id not in blocked
                )
            )
            errors.append(
                f"Step {step.step_key!r} targets quarantined or blocked node {target!r}. "
                f"Available {kind} nodes: {others or 'none'}."
            )

    active = {robot["id"] for robot in fleet_state if robot["status"] in ("IDLE", "BUSY")}
    capabilities = {
        capability
        for robot in fleet_state
        if robot["id"] in active
        for capability in (robot.get("capabilities") or [])
    }
    needed = {step.required_capability for step in steps if step.step_key not in settled}
    for capability in sorted(needed - capabilities):
        errors.append(f"No IDLE or BUSY robot has required capability {capability!r}.")

    ordered, ancestors = _order_steps(steps, errors)
    if not ordered:
        return None, errors

    eligible: dict[str, set[str]] = {}
    for step in steps:
        requirements = TaskRequirements.model_validate(step.params)
        matches = {
            robot["id"]
            for robot in fleet_state
            if robot_meets_requirements(robot, step.required_capability, requirements)
        }
        eligible[step.step_key] = matches
        if (
            step.step_key not in settled
            and step.required_capability in capabilities
            and not active & matches
        ):
            constraints = requirements.model_dump(exclude_unset=True)
            loaded = boxes.get(cargo_group(step.model_dump()))
            cause = ""
            if loaded:
                unmet = [
                    key
                    for key, value in constraints.items()
                    if not any(
                        robot["id"] in active
                        and robot_meets_requirements(
                            robot,
                            step.required_capability,
                            TaskRequirements.model_validate({key: value}),
                        )
                        for robot in fleet_state
                    )
                ]
                cause = f" Box {describe(loaded)}; no active robot meets {', '.join(unmet) or 'all of them at once'}."
            errors.append(
                f"No IDLE or BUSY robot satisfies step {step.step_key!r} with capability "
                f"{step.required_capability!r} and constraints {constraints!r}.{cause}"
            )

    by_key = {step.step_key: step for step in steps}
    groups: dict[str, list[DAGStepSpec]] = defaultdict(list)
    for key in ordered:
        step = by_key[key]
        if step.affinity_group is not None:
            groups[step.affinity_group].append(step)
    for name, group in groups.items():
        _validate_group(name, group, ancestors, eligible, settled, active, errors)
    for key in ordered:
        step = by_key[key]
        _validate_domain_step(step, groups.get(step.affinity_group or "", []), ancestors, errors)

    if errors:
        return None, errors

    grounded = plan.model_dump()
    grounded["contingency_rules"] = [rule.model_dump() for rule in contingencies]
    grounded["steps"] = [
        {**by_key[key].model_dump(), "sequence_order": order}
        for order, key in enumerate(ordered, 1)
    ]
    return grounded, []


def planner_steps(steps: list[DAGStepSpec]) -> list[DAGStepSpec]:
    """Planner-written steps without the reserved key that only derivation writes (box_catalog.PLANNER_PAYLOAD)."""
    return [DAGStepSpec.model_validate(planner_authored(step.model_dump())) for step in steps]


def planner_plan(plan: PlannedMissionDAG) -> PlannedMissionDAG:
    return plan.model_copy(update={"steps": planner_steps(plan.steps)})


def make_validator_node(
    topo: TopoGraphStore, db=None, redis_client=None, max_retries: int | None = None
):
    """Validate each candidate and route rejected or correctable plans."""
    budget = get_settings().VALIDATOR_MAX_RETRIES if max_retries is None else max_retries

    async def validator_node(state: WorkflowState) -> dict:
        attempts = state.get("validation_attempts", 0) + 1
        stats = {"attempts": attempts, "retries": attempts - 1}
        grounded = None
        infeasible = False
        parse_error = state.get("planning_error")
        failure = dict(state.get("planning_failure") or {})
        if parse_error:
            errors = [parse_error]
            stage = failure.pop("stage", "llm_request")
        else:
            try:
                plan = planner_plan(PlannedMissionDAG.model_validate(state.get("dag_candidate")))
            except ValidationError as exc:
                errors = [
                    f"{'.'.join(map(str, error['loc'])) or 'DAG'}: {error['msg']}"
                    for error in exc.errors(include_url=False, include_input=False)
                ]
                stage = "schema"
            else:
                infeasible = bool(plan.infeasible_reason or not plan.steps)
                fleet, quarantined_nodes = (
                    ([], []) if infeasible else await get_planning_world_state(db, redis_client)
                )
                grounded, errors = validate_dag(
                    plan, topo, fleet, quarantined_nodes, text=state.get("text", "")
                )
                stage = (
                    "planner_infeasible"
                    if infeasible
                    else "accepted" if grounded is not None else "validator"
                )

        entry = {"attempt": attempts, "stage": stage, "errors": list(errors), **failure}
        result: dict[str, Any] = {
            "validation_attempts": attempts,
            "validation_errors": errors,
            "validation_history": [*(state.get("validation_history") or []), entry],
        }
        if grounded is not None:
            return {
                **result,
                "dag_plan": {**grounded, "validation_stats": stats},
                "retry_validation": False,
            }
        if not infeasible and attempts <= budget:
            return {**result, "retry_validation": True}

        result["retry_validation"] = False
        mission_id = state.get("mission_id")
        if db is not None and mission_id:
            details = {"validation_errors": errors, "validation_stats": stats}
            if not await db.record_mission_interpretation(mission_id, details, rejected=True):
                return result
        reason = " ".join(errors)
        logger.warning("Mission %s rejected: %s", mission_id, reason)
        return {**result, "status": "REJECTED", "error": reason, "tasks": []}

    return validator_node
