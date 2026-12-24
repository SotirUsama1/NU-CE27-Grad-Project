"""The LLM planner node: render the prompt, call the model, read its JSON answer."""

from __future__ import annotations

from helpers.box_catalog import mentioned_box_facts
from helpers.rack_lookup import mission_box_facts
from stores.agents.compact.exchange import advice, changed_errors, circles, targets
from stores.agents.compact.read import COMPACT, read_compact
from stores.agents.compact.shown import shown_boxes
from stores.agents.compact.temporary_place import in_the_way_errors
from stores.agents.interpretation.llm_json import extract_json
from stores.agents.interpretation.world_state import (
    get_live_state,
    get_planning_world_state,
    get_robot_work,
)
from stores.agents.prompts import build_interpretation_messages
from stores.agents.state import WorkflowState
from stores.topo.TopoGraphStore import TopoGraphStore, extract_relevant_location_summary


def make_planner_node(
    topo: TopoGraphStore,
    db,
    llm,
    box_cap: int,
    redis_client,
    targeted_retrieval: bool,
    box_facts: bool,
    planner_prompt: str,
):
    async def plan_dag(state: WorkflowState) -> dict:
        text = state.get("text") or ""
        fleet, quarantined_nodes = await get_planning_world_state(db, redis_client)
        live, work = (
            (await get_live_state(db), await get_robot_work(db)) if compact else (None, None)
        )
        # the compact prompt always has its facts section, with the boxes on the racks the mission names
        facts = (
            mission_box_facts(text) if compact else mentioned_box_facts(text) if box_facts else None
        )
        summary = (
            extract_relevant_location_summary(topo, text, box_cap)
            if targeted_retrieval
            else topo.location_summary(max_boxes_per_zone=box_cap)
        )
        errors, kept = state.get("validation_errors"), state.get("kept_targets") or {}
        nodes = topo.ensure_loaded().nodes if compact else {}
        # no planning_error: the validator refused a whole plan
        if compact and errors and not state.get("planning_error"):
            ends = targets(state.get("compact_candidate"))
            taken = frozenset(live.moved.values() if live else ()) | set(quarantined_nodes)
            help_ = advice(ends, errors, nodes, taken)
            if help_:
                kept = {box: ends[box] for circle in circles(ends) for box in circle}
                errors = [*errors, *help_]
        messages = build_interpretation_messages(
            text,
            summary,
            fleet,
            quarantined_nodes,
            validation_feedback=errors,
            box_facts=facts,
            variant=planner_prompt,
            previous_candidate=state.get("compact_candidate" if compact else "dag_candidate"),
            live=live,
            robot_work=work,
        )
        try:
            response = await llm.ainvoke(messages)
        except Exception as exc:  # noqa: BLE001
            return {
                "dag_candidate": None,
                "planning_error": f"Planner request failed ({type(exc).__name__}).",
                "planning_failure": {
                    "stage": "llm_request",
                    "exception": type(exc).__name__,
                },
            }
        try:
            data = extract_json(response.content)
        except (TypeError, ValueError) as exc:
            return {
                "dag_candidate": None,
                "planning_error": f"Could not read DAG JSON: {exc}",
                "planning_failure": {"stage": "json_parse"},
            }
        if compact:  # PICK / PLACE / INSPECT, expanded into the DAG the validator checks
            free = frozenset(live.free_spots if live else ())
            shown = shown_boxes(summary, facts, live)

            def more(plan):
                return [*changed_errors(plan, kept), *in_the_way_errors(plan, nodes)]

            read = read_compact(data, free, live and live.moved, shown, more)
            return {**read, "kept_targets": kept}
        return {"dag_candidate": data, "planning_error": None, "planning_failure": None}

    compact = planner_prompt == COMPACT
    return plan_dag
