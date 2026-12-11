"""The rule-based (M0) interpretation node: parse two phrasings, ground the places, record the intent."""

from __future__ import annotations

import logging

from helpers.box_catalog import box_conflicts
from stores.agents.execution import plan_steps
from stores.agents.interpretation.grounding import build_grounding_index, ground_location
from stores.agents.interpretation.regex_intent import regex_intent
from stores.agents.interpretation.schema import MissionIntent
from stores.agents.state import WorkflowState
from stores.topo.TopoGraphStore import TopoGraphStore

logger = logging.getLogger("stores.agents.interpretation")  # the name it had before the split


def make_rule_node(topo: TopoGraphStore, db=None):
    full_summary = topo.location_summary()
    index = build_grounding_index(full_summary)
    labels = build_grounding_index(full_summary, include_ids=False)

    async def reject(state: WorkflowState, reason: str) -> dict:
        mission_id = state.get("mission_id")
        if (
            db is not None
            and mission_id
            and not await db.record_mission_interpretation(mission_id, None)
        ):
            return {}
        logger.warning("Mission %s rejected: %s", mission_id, reason)
        return {"intent": None, "error": reason, "status": "REJECTED", "tasks": []}

    async def interpretation_node(state: WorkflowState) -> dict:
        text = state.get("text") or ""
        try:
            parsed = MissionIntent.model_validate(regex_intent(text))
        except Exception as exc:  # noqa: BLE001
            return await reject(state, f"could not parse the mission: {exc}")

        source = ground_location(index, parsed.source, labels=labels)
        destination = ground_location(index, parsed.destination, labels=labels)
        if parsed.destination and destination is None:
            return await reject(
                state,
                f"destination {parsed.destination!r} is not a known warehouse location",
            )
        if parsed.source and source is None:
            return await reject(
                state,
                f"source {parsed.source!r} is not a known warehouse location",
            )
        if source is None and destination is None:
            return await reject(state, "the mission names no resolvable location")
        if destination is None:
            return await reject(state, "mission intent is missing or ungrounded")

        grounded = {
            "mission_type": parsed.mission_type,
            "item": parsed.item,
            "source": parsed.source,
            "destination": parsed.destination,
            "notes": parsed.notes,
            "source_node": source[0] if source else None,
            "source_kind": source[1] if source else None,
            "destination_node": destination[0] if destination else None,
            "destination_kind": destination[1] if destination else None,
        }
        # The same check as the LLM path's validator, over the steps the rule path would persist.
        conflicts = box_conflicts(plan_steps(grounded))
        if conflicts:
            return await reject(state, " ".join(conflicts))
        mission_id = state.get("mission_id")
        if (
            db is not None
            and mission_id
            and not await db.record_mission_interpretation(mission_id, grounded)
        ):
            return {}
        return {"intent": grounded, "error": None}

    return interpretation_node
