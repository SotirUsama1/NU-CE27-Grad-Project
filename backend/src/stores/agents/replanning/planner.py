"""A real supervisory REPLAN (docs/plans/PLAN.md, "Design: a real REPLAN"): the compact planner plans the work
still to do from the live state, and its answer becomes a PATCH_DAG checked by dag_recovery.validate_patch.

Two tries, the second with the first one's errors; no valid patch -> the caller retries the failed step.
"""

from __future__ import annotations

import logging

from pydantic import ValidationError

from helpers.config import get_settings
from helpers.rack_lookup import mission_box_facts
from stores.agents.box_choice import failed_box, without_rejection
from stores.agents.compact.expand import expand_steps
from stores.agents.compact.read import schema_errors
from stores.agents.compact.rules import compact_errors
from stores.agents.compact.schema import CompactPlan
from stores.agents.compact.shown import shown_boxes
from stores.agents.dag_recovery import DAGPatch, validate_patch
from stores.agents.interpretation.llm_json import extract_json
from stores.agents.interpretation.world_state import get_live_state, get_robot_work
from stores.agents.prompts.compact import build_compact_messages
from stores.agents.replanning.work import Work, replan_note, split_work
from stores.topo.TopoGraphStore import extract_relevant_location_summary

logger = logging.getLogger(__name__)


def prefix_for(tasks: list[dict]) -> str:
    """r<n>_ for the first n no step key of the mission starts with: the new keys are new to the mission."""
    n = 1
    while any(row["step_key"].startswith(f"r{n}_") for row in tasks):
        n += 1
    return f"r{n}_"


def renamed(steps: list[dict], prefix: str) -> list[dict]:
    new = {step["step_key"] for step in steps}
    return [
        {
            **step,
            "step_key": prefix + step["step_key"],
            "depends_on": [prefix + key if key in new else key for key in step["depends_on"]],
        }
        for step in steps
    ]


def plan_errors(plan: CompactPlan, work: Work, free_spots: list[str], shown) -> list[str]:
    if plan.infeasible_reason:
        return [f"Plan the work still to do; infeasible_reason: {plan.infeasible_reason}"]
    errors = compact_errors(plan, frozenset(free_spots), frozenset(work.held), shown)
    for step in plan.steps:
        if step.box in work.delivered:
            errors.append(f"{step.box} is already at {work.delivered[step.box]}; leave it out.")
        elif step.box in work.busy:
            errors.append(f"{work.busy[step.box]} is moving {step.box} now; leave it out.")
    return errors


async def replan_compact(db, llm, topo, mission, tasks, failure, fleet, blocked):
    """(validated patch, []) or (None, the last errors)."""
    work = split_work(tasks, failure)
    live, robot_work = await get_live_state(db), await get_robot_work(db)
    text = mission["text"]
    facts = mission_box_facts(text)
    summary = extract_relevant_location_summary(
        topo, text, get_settings().PROMPT_MAX_BOXES_PER_ZONE
    )
    note = replan_note(work, failure)
    errors: list[str] = []
    data = None
    for _ in (1, 2):
        messages = build_compact_messages(
            text, summary, fleet, blocked, errors, facts, data, live, robot_work
        )
        messages[-1] = ("user", messages[-1][1] + note)
        try:
            data = extract_json((await llm.ainvoke(messages)).content)
            plan = without_rejection(CompactPlan.model_validate(data), failed_box(tasks, failure))
            errors = plan_errors(plan, work, live.free_spots, shown_boxes(summary, facts, live))
            if not errors:
                steps = renamed(expand_steps(plan, live.moved, work.held), prefix_for(tasks))
                patch = DAGPatch.model_validate(
                    {"cancel_step_keys": work.cancel, "add_steps": steps}
                )
                result, errors = validate_patch(
                    patch, mission, tasks, failure, topo, fleet, blocked
                )
                if result is not None:
                    return result, []
        except ValidationError as exc:
            errors = schema_errors(exc)
        except Exception as exc:  # noqa: BLE001 - transport failure or no JSON
            errors = [f"Could not read the plan: {exc}"]
    logger.info("Replan of mission %s not valid: %s", mission.get("id"), " ".join(errors))
    return None, errors
