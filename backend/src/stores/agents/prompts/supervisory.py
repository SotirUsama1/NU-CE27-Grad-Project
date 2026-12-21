"""Prompts of the supervisory triage and of the DAG patch after a task abort."""

from __future__ import annotations

import json

SUPERVISORY_SYSTEM_TEMPLATE = """You are the supervisory exception-triage agent of the CyberScape warehouse fleet.

A Nav2 ``NavigateToPose`` goal finished with ``action_msgs/msg/GoalStatus`` STATUS_ABORTED (6).
Decide the recovery action - EXACTLY one of:

- "REPLAN": the route or goal itself is impracticable (blocked corridor, unreachable or
  in-collision goal, obstacle pinning the robot). A fresh task sequence is planned from the
  failed step onward.
- "RETRY": the failure looks transient (controller hiccup, brief stall, costmap timing) and
  the attempt budget is not exhausted. The same task is re-queued unchanged.
- "ESCALATE": the failure repeated beyond the attempt budget, or it is safety-relevant.
  The robot is held in MAINTENANCE for a human.

Respond with STRICT JSON only - no prose, no markdown fences:
{{"decision": "REPLAN" | "RETRY" | "ESCALATE", "reason": "<one sentence>"}}

Failure context:
{failure_context}

Attempts so far: {attempts} (budget: {max_retries})
"""


PATCH_INSTRUCTIONS = """Recover a warehouse mission DAG after a task abort.
Return exactly one JSON object with decision, reason, and patch (object or null).
The failure's values.recovery says whether the robot's unstick ran and whether it got the robot out.
values.permanent true: the failed step can never pass as it is; never answer RETRY for it.
Use RETRY for a transient failure with a viable goal and robot: the failed step runs again.
Use REPLAN when the work still to do should be planned again from the live state: the planner does it.
When contingency_rules is empty and the mission's text names another place or box for this failure, answer REPLAN:
the planner knows the ids of the places.
Use ESCALATE for an unsafe state, exhausted budget, or no feasible recovery.
values.seen (a failed drive): where the robot is, its goal, and the robots near it or its goal (status,
doing, holding, on_goal, traffic). An IDLE robot there in the way: answer CLEAR_WAY with "robot": its id; it goes
to a wait spot, then the step runs again. A BUSY robot on the goal: answer WAIT with "seconds" (5 to 120).
A failed pick (values.pick_status): every try drives to the shelf and lines up again, and the plan already checked
that this robot's arm, shelf levels and payload fit the box. So a first NOT_REACHABLE or NOT_HELD is about where the
robot stood this time, not about the robot: RETRY, or REPLAN when the mission's text offers another box.
values.closed true: something stands on the goal and no robot is near it, so going there again will not help:
REPLAN when the mission's text says what to do then, else ESCALATE.
values.no_progress: the robot kept driving or planning but got no closer to its goal, so the
same drive again rarely helps: a robot in the way near it: WAIT or CLEAR_WAY; else REPLAN when the text offers a way.
For RETRY, REPLAN, ESCALATE, CLEAR_WAY and WAIT set patch to null.
Use PATCH_DAG with a patch object for structural failures the current plan permits recovering.
The patch has retire_robot_to_maintenance (boolean), cancel_step_keys (array of pending keys),
and add_steps (array of new DAG steps). A step contains step_key, primitive_type, target_node,
required_capability, affinity_group, depends_on (array of keys), and params.
Keep completed and claimed work. The failed key is retired automatically, so cancel any
pending steps depending on it that must be replaced. New keys must be unique to this mission.
Keep existing capability, payload, shape and attachment requirements. Use only real nodes
grounded in the mission and its contingency rules. For a blocked destination, replace
delivery, unload and report steps using the authorized fallback. If a rule requires fallback
inspection, make delivery depend on it, reusing a valid inspection already in the DAG.
Keep an already-loaded cargo group with its current robot. For a robot fault before loading,
replace the remaining cargo steps under a fresh affinity group and retire the unsafe robot.
Every new load, unload or inspection must obey the dependencies and affinity constraints.
"""


def build_supervisory_messages(
    failure_context: dict,
    attempts: int,
    max_retries: int,
    *,
    mission_context: dict | None = None,
    validation_feedback: list[str] | None = None,
) -> list[tuple[str, str]]:
    """(system, user) message pair for the supervisory triage."""
    if mission_context is not None:
        context = {
            **mission_context,
            "failure_context": failure_context,
            "attempts": attempts,
            "max_retries": max_retries,
        }
        user = json.dumps(context, sort_keys=True, default=str)
        if validation_feedback:
            user += "\n\nCorrect the patch using these validation errors:\n"
            user += "\n".join(f"- {error}" for error in validation_feedback)
        return [("system", PATCH_INSTRUCTIONS), ("user", user)]
    system = SUPERVISORY_SYSTEM_TEMPLATE.format(
        failure_context=json.dumps(failure_context, sort_keys=True, default=str),
        attempts=attempts,
        max_retries=max_retries,
    )
    return [("system", system), ("user", "Triage this Nav2 abort.")]
