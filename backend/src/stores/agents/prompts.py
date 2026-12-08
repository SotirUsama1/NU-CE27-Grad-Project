"""Prompts for the CyberScape agent worker (Phase 6, English only).

Every prompt is grounded in the real warehouse layout: the interpreter's
system prompt embeds a landmark index rendered from
``TopoGraph.location_summary()``, so the LLM can only pick locations that
actually exist on the map instead of hallucinating names or coordinates.
"""

from __future__ import annotations

import json

INTERPRETATION_SYSTEM_TEMPLATE = """You plan missions for the CyberScape warehouse robot fleet.
Output exactly one JSON object with mission_summary (string), infeasible_reason (string or null),
contingency_rules (array), and steps (array). Do not output markdown, coordinates, or sequence_order.
Each step has step_key (unique string), primitive_type (NAVIGATE_TO, WAIT_FOR_LOAD, WAIT_FOR_UNLOAD,
INSPECT_ZONE, or REPORT_STATUS), target_node, required_capability (a capability from the fleet),
affinity_group (string or null), depends_on (array of step keys), and params
(object). Each contingency has trigger_node, condition (BLOCKED, UNREACHABLE, or QUARANTINED),
fallback_node, and requires_inspection (boolean). Include contingencies only when the request
authorizes them. Both contingency nodes and every target_node must be an exact ID or label
from the warehouse index. When the user names an unknown location, mark the mission infeasible.

Use fleet capabilities and availability. If no IDLE or BUSY robot has a required capability,
supply an infeasible_reason and an empty steps array. Use the robot's specs for load limits,
arm attachments and supported shapes. Put any extra capabilities in params.required_capabilities
(array of strings), cargo weight in params.min_payload_kg (number), and the exact shape in
params.required_shape (string). For a catalog box the system adds the box's weight, shelf
level and size itself. Only use capabilities listed by the fleet. Include relevant
constraints from the first step of the affinity group so every robot that can claim it can
complete the group.
When the user allows a choice of destinations, select an available node and avoid any
quarantined or blocked alternatives.

Use parallel roots for independent work and join them with dependencies before work that needs
both results. Serialize all steps in the same affinity group through dependency paths.
An INSPECT_ZONE step directly depends on NAVIGATE_TO to the same node. Both steps must use
INSPECT and share a non-null affinity group.
For transport, chain NAVIGATE_TO(source), WAIT_FOR_LOAD(source), NAVIGATE_TO(destination),
WAIT_FOR_UNLOAD(destination) in the same non-null affinity group with TRANSPORT_HEAVY.
Put the cargo identifier in params.item for load and unload steps.

Examples of the output:
{examples}

Warehouse landmark index:
{location_index}

Fleet state:
{fleet_state}

Quarantined or blocked node IDs:
{quarantined_nodes}"""


_DAG_EXAMPLES = """Mission: Carry box B-003 to the open floor near the start.
{"mission_summary":"Transport box B-003 to the open floor","infeasible_reason":null,"contingency_rules":[],"steps":[
  {"step_key":"pickup","primitive_type":"NAVIGATE_TO","target_node":"box_b_003","required_capability":"TRANSPORT_HEAVY","affinity_group":"cargo","depends_on":[],"params":{}},
  {"step_key":"load","primitive_type":"WAIT_FOR_LOAD","target_node":"box_b_003","required_capability":"TRANSPORT_HEAVY","affinity_group":"cargo","depends_on":["pickup"],"params":{"item":"box_b_003"}},
  {"step_key":"deliver","primitive_type":"NAVIGATE_TO","target_node":"home","required_capability":"TRANSPORT_HEAVY","affinity_group":"cargo","depends_on":["load"],"params":{}},
  {"step_key":"unload","primitive_type":"WAIT_FOR_UNLOAD","target_node":"home","required_capability":"TRANSPORT_HEAVY","affinity_group":"cargo","depends_on":["deliver"],"params":{"item":"box_b_003"}}
]}

Mission: Scout the centre of zone D while picking up box C-003, then deliver there after inspection.
{"mission_summary":"Scout zone D and deliver box C-003","infeasible_reason":null,"contingency_rules":[],"steps":[
  {"step_key":"scout","primitive_type":"NAVIGATE_TO","target_node":"zone_d","required_capability":"INSPECT","affinity_group":"scout","depends_on":[],"params":{}},
  {"step_key":"inspect","primitive_type":"INSPECT_ZONE","target_node":"zone_d","required_capability":"INSPECT","affinity_group":"scout","depends_on":["scout"],"params":{}},
  {"step_key":"pickup","primitive_type":"NAVIGATE_TO","target_node":"box_c_003","required_capability":"TRANSPORT_HEAVY","affinity_group":"cargo","depends_on":[],"params":{}},
  {"step_key":"load","primitive_type":"WAIT_FOR_LOAD","target_node":"box_c_003","required_capability":"TRANSPORT_HEAVY","affinity_group":"cargo","depends_on":["pickup"],"params":{"item":"box_c_003"}},
  {"step_key":"deliver","primitive_type":"NAVIGATE_TO","target_node":"zone_d","required_capability":"TRANSPORT_HEAVY","affinity_group":"cargo","depends_on":["inspect","load"],"params":{}},
  {"step_key":"unload","primitive_type":"WAIT_FOR_UNLOAD","target_node":"zone_d","required_capability":"TRANSPORT_HEAVY","affinity_group":"cargo","depends_on":["deliver"],"params":{"item":"box_c_003"}}
]}"""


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


def render_location_summary(summary: dict[str, dict]) -> str:
    """Human-readable landmark index from ``TopoGraph.location_summary()``.

    Boxes and landmarks render as ``label (id)``; junctions as bare ids.
    Unlabeled aisles are skipped - they are internal corridors, not places
    a mission would name.
    """
    sections: list[str] = []
    for zone in sorted(summary):
        data = summary[zone]
        lines = [f"Zone {zone}:"]
        for box in data.get("boxes") or []:
            lines.append(f"  - {box['label']} (id: {box['id']})")
        for landmark in data.get("landmarks") or []:
            lines.append(
                f"  - {landmark['label']} ({landmark.get('kind', 'landmark')}; id: {landmark['id']})"
            )
        for junction in data.get("junctions") or []:
            lines.append(f"  - junction {junction['id']}")
        if len(lines) == 1:
            lines.append("  - (no named locations)")
        sections.append("\n".join(lines))
    return "\n".join(sections)


def build_interpretation_messages(
    text: str,
    location_summary: dict[str, dict],
    fleet_state: list[dict] | None = None,
    quarantined_nodes: list[str] | None = None,
    validation_feedback: list[str] | None = None,
) -> list[tuple[str, str]]:
    """Render the grounded fleet planner prompt and any exact validation errors."""
    system = INTERPRETATION_SYSTEM_TEMPLATE.format(
        examples=_DAG_EXAMPLES,
        location_index=render_location_summary(location_summary),
        fleet_state=json.dumps(fleet_state or [], sort_keys=True),
        quarantined_nodes=json.dumps(quarantined_nodes or []),
    )
    user = f"Mission: {text}"
    if validation_feedback:
        user += "\n\nCorrect the previous plan using these validation errors:\n"
        user += "\n".join(f"- {error}" for error in validation_feedback)
    return [("system", system), ("user", user)]


_PATCH_INSTRUCTIONS = """Recover a warehouse mission DAG after a task abort.
Return exactly one JSON object with decision, reason, and patch (object or null).
Use RETRY for a transient failure with a viable goal and robot. Use REPLAN for the same work.
Use ESCALATE for an unsafe state, exhausted budget, or no feasible recovery.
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
        return [("system", _PATCH_INSTRUCTIONS), ("user", user)]
    system = SUPERVISORY_SYSTEM_TEMPLATE.format(
        failure_context=json.dumps(failure_context, sort_keys=True, default=str),
        attempts=attempts,
        max_retries=max_retries,
    )
    return [("system", system), ("user", "Triage this Nav2 abort.")]
