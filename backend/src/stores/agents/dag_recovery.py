"""Validate proposed supervisory changes against the live mission DAG."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from helpers.box_catalog import LOAD, SHELF_KEYS, box_requirements, load_boxes, planner_payload
from stores.agents.box_choice import not_replaced
from stores.agents.interpretation import DAGStepSpec, NonEmptyString, PlannedMissionDAG
from stores.agents.text_fallback import text_rules
from stores.agents.validator import planner_steps, validate_dag
from stores.topo.TopoGraphStore import TopoGraphStore

_SETTLED = {"COMPLETED", "CLAIMED"}
_LIVE = _SETTLED | {"PENDING"}
_STEP_FIELDS = tuple(DAGStepSpec.model_fields)


class DAGPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    retire_robot_to_maintenance: bool = False
    cancel_step_keys: list[NonEmptyString] = Field(default_factory=list)
    add_steps: list[DAGStepSpec] = Field(default_factory=list)


class SupervisoryDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    decision: Literal["RETRY", "REPLAN", "PATCH_DAG", "ESCALATE"]
    reason: NonEmptyString
    patch: DAGPatch | None = None


def _preserves_constraints(old: dict, new: dict) -> bool:
    old_params = old.get("params") or {}
    new_params = new.get("params") or {}
    return (
        old["required_capability"] == new["required_capability"]
        and set(old_params.get("required_capabilities", []))
        <= set(new_params.get("required_capabilities", []))
        and new_params.get("min_payload_kg", 0) >= old_params.get("min_payload_kg", 0)
        and (
            "required_shape" not in old_params
            or new_params.get("required_shape") == old_params["required_shape"]
        )
        and set(old_params.get("required_shelf_levels", []))
        <= set(new_params.get("required_shelf_levels", []))
        and all(
            new_params.get(key, 0) >= old_params.get(key, 0)
            for key in ("shelf_box_depth_m", "shelf_box_width_m")
        )
    )


def _own_constraints(old: dict, rows: list[dict]) -> dict:
    """What a removed cargo step's replacement must keep. Planner-written constraints stay as stored. The
    catalog-derived ones (C2b) were derived for the old step's whole group; a replacement in another group is
    re-derived from its own box, so it must keep only what that box needs (its shelf keys) and the payload of
    that box or of the planner's own request for this step (PLANNER_PAYLOAD), whichever is larger.

    A step stored before PLANNER_PAYLOAD was recorded (22117bd) cannot tell the planner's payload from its
    group's: its replacement keeps the stored payload (conservative; a light box split from a heavy group then
    still needs the group's payload)."""
    own = load_boxes({**old, "primitive_type": LOAD})
    group = old.get("affinity_group")
    if not own and group is not None:
        # an unload whose item is not a catalog name: the box of the same group's load with the same item
        item = (old.get("params") or {}).get("item")
        own = [
            box
            for row in rows
            if row.get("affinity_group") == group
            and row.get("primitive_type") == LOAD
            and (row.get("params") or {}).get("item") == item
            for box in load_boxes(row)
        ]
    if not own:
        return old
    stored = old.get("params") or {}
    needed = box_requirements(own)
    params = {key: value for key, value in stored.items() if key not in SHELF_KEYS}
    params.update({key: needed[key] for key in SHELF_KEYS if key in needed})
    known, planned = planner_payload(stored)
    if known:
        params["min_payload_kg"] = max(needed["min_payload_kg"], planned or 0)
    return {**old, "params": params}


def _cargo_patch_errors(
    removed: list[dict],
    kept: list[dict],
    added: list[dict],
    contingencies: list[dict],
    failed: dict,
) -> list[str]:
    errors = []
    all_steps = {step["step_key"]: step for step in kept + added}
    ancestors: dict[str, set[str]] = {}

    def dependencies(key: str) -> set[str]:
        if key not in ancestors:
            direct = all_steps[key]["depends_on"]
            ancestors[key] = set(direct).union(*(dependencies(parent) for parent in direct))
        return ancestors[key]

    for old in removed:
        if old["primitive_type"] not in ("WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD"):
            continue
        item = (old.get("params") or {}).get("item")
        group = old["affinity_group"]
        has_load = any(
            step["primitive_type"] == "WAIT_FOR_LOAD" and step["affinity_group"] == group
            for step in kept
        )
        replacements = [
            step
            for step in added
            if step["primitive_type"] == old["primitive_type"]
            and step["params"].get("item") == item
            and _preserves_constraints(_own_constraints(old, removed + kept), step)
            and (not has_load or step["affinity_group"] == group)
        ]
        rule = next(
            (
                rule
                for rule in contingencies
                if old["primitive_type"] == "WAIT_FOR_UNLOAD"
                and rule["trigger_node"] == old["target_node"] == failed["target_node"]
            ),
            None,
        )
        target = rule["fallback_node"] if rule is not None else old["target_node"]
        replacements = [step for step in replacements if step["target_node"] == target]
        if not replacements:
            errors.append(
                f"Replace cargo step {old['step_key']!r} with the same cargo, required "
                "capabilities/specs and authorized target; keep the loaded robot's affinity."
            )
        elif rule and rule["requires_inspection"]:
            for replacement in replacements:
                if replacement["target_node"] != rule["fallback_node"]:
                    continue
                preceding = [all_steps[key] for key in dependencies(replacement["step_key"])]
                deliveries = [
                    step
                    for step in preceding
                    if step["primitive_type"] == "NAVIGATE_TO"
                    and step["target_node"] == replacement["target_node"]
                    and step["affinity_group"] == replacement["affinity_group"]
                ]
                if not any(
                    all_steps[key]["primitive_type"] == "INSPECT_ZONE"
                    and all_steps[key]["target_node"] == replacement["target_node"]
                    for delivery in deliveries
                    for key in dependencies(delivery["step_key"])
                ):
                    errors.append(
                        f"Fallback {replacement['target_node']!r} requires inspection before delivery."
                    )
    return errors


def validate_patch(
    patch: DAGPatch,
    mission: dict,
    tasks: list[dict],
    failure: dict,
    topo: TopoGraphStore,
    fleet: list[dict],
    blocked: list[str],
) -> tuple[dict[str, Any] | None, list[str]]:
    """Check patch scope, validate the resulting DAG, and preserve in-flight cargo."""
    by_key = {row["step_key"]: row for row in tasks}
    failed = next((row for row in tasks if row["id"] == failure["task_id"]), None)
    if failed is None or failed["status"] != "FAILED":
        return None, ["The referenced failure is no longer active."]

    if not patch.add_steps:
        return None, ["PATCH_DAG must add replacement steps."]
    cancel_keys = set(patch.cancel_step_keys)
    if not cancel_keys <= {key for key, row in by_key.items() if row["status"] == "PENDING"}:
        return None, ["Only existing PENDING steps may be canceled."]
    if any(step.step_key in by_key for step in patch.add_steps):
        return None, ["Replacement step keys must be new to this mission."]

    if patch.retire_robot_to_maintenance:
        robot_id = failure["robot_id"]
        failed_group = failed["affinity_group"]
        if failed_group is not None:
            pending_in_group = {
                row["step_key"]
                for row in tasks
                if row["affinity_group"] == failed_group and row["status"] == "PENDING"
            }
            if pending_in_group - cancel_keys or any(
                step.affinity_group == failed_group for step in patch.add_steps
            ):
                return None, [
                    "Replace all remaining work of the retired robot under a fresh group."
                ]
        if any(
            row["primitive_type"] == "WAIT_FOR_LOAD"
            and row["status"] in _SETTLED
            and row["assigned_robot_id"] == robot_id
            and row["affinity_group"] == failed["affinity_group"]
            for row in tasks
        ):
            return None, ["A robot with cargo already loaded or loading requires human recovery."]
        fleet = [
            {**robot, "status": "MAINTENANCE"} if robot["id"] == robot_id else robot
            for robot in fleet
        ]

    kept = [row for row in tasks if row["status"] in _LIVE and row["step_key"] not in cancel_keys]
    settled = {
        row["step_key"]: row["assigned_robot_id"] for row in kept if row["status"] in _SETTLED
    }
    saved = mission["plan"]
    plan = PlannedMissionDAG.model_validate(
        {
            "mission_summary": saved["mission_summary"],
            "contingency_rules": saved.get("contingency_rules", []),
            "steps": [{field: row[field] for field in _STEP_FIELDS} for row in kept]
            + [step.model_dump() for step in planner_steps(patch.add_steps)],
        }
    )
    reason = str((failure.get("reason"), failure.get("values"))).lower()
    conditions = set()
    if failed["target_node"] in blocked:
        conditions.update(("BLOCKED", "QUARANTINED"))
    if "blocked" in reason:
        conditions.add("BLOCKED")
    if any(signal in reason for signal in ("unreachable", "no path", "no valid")):
        conditions.add("UNREACHABLE")
    if "quarantin" in reason:
        conditions.add("QUARANTINED")
    blocked_targets = sorted(set(blocked) | ({failed["target_node"]} if conditions else set()))
    grounded, errors = validate_dag(
        plan,
        topo,
        fleet,
        blocked_targets,
        text=mission["text"],
        settled=settled,
        reject_blocked=True,
    )
    if grounded is None:
        return None, errors

    added_keys = {step.step_key for step in patch.add_steps}
    added = [step for step in grounded["steps"] if step["step_key"] in added_keys]
    grounded_kept = [step for step in grounded["steps"] if step["step_key"] not in added_keys]
    removed = [failed, *(by_key[key] for key in patch.cancel_step_keys)]
    removed = not_replaced(mission["text"], tasks, failure, removed, added)
    rules = [rule for rule in grounded["contingency_rules"] if rule["condition"] in conditions]
    rules = rules or text_rules(mission["text"], failed, added, topo)
    errors = _cargo_patch_errors(removed, grounded_kept, added, rules, failed)
    if errors:
        return None, errors
    # The validated DAG re-derives the box requirements of every kept step (a box added to a group raises the
    # whole group's needs); a PENDING or CLAIMED row whose stored params differ is rewritten with the patch, in
    # its transaction, only if its status, robot and params are still the ones validated here (apply_dag_patch).
    # A CLAIMED row counts too: released to PENDING later (unclaim, retry), it must not reopen at the old needs.
    update_params = []
    for step in grounded_kept:
        row = by_key[step["step_key"]]
        stored = row["params"] or {}
        if row["status"] in ("PENDING", "CLAIMED") and step["params"] != stored:
            update_params.append(
                {
                    "task_id": row["id"],
                    "status": row["status"],
                    "robot_id": row.get("assigned_robot_id"),
                    "expected": stored,
                    "params": step["params"],
                }
            )
    return {
        "cancel_step_keys": patch.cancel_step_keys,
        "new_steps": added,
        "retire_robot": patch.retire_robot_to_maintenance,
        "expected_tasks": {row["id"]: row["status"] for row in tasks},
        "update_params": update_params,
    }, []
