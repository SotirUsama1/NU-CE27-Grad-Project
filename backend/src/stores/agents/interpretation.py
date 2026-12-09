"""Interpret mission text as an LLM DAG candidate or a grounded regex intent."""

from __future__ import annotations

import json
import logging
import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from helpers.box_catalog import box_conflicts, mentioned_box_facts
from helpers.config import get_settings
from stores.agents.execution import plan_steps
from stores.agents.prompts import build_interpretation_messages
from stores.agents.state import WorkflowState
from stores.topo.TopoGraphStore import TopoGraphStore, extract_relevant_location_summary

logger = logging.getLogger(__name__)


class MissionIntent(BaseModel):
    """The interpreter's validated output before location grounding."""

    mission_type: str = "TRANSPORT"
    item: str | None = None
    source: str | None = None
    destination: str | None = None
    notes: str | None = None


NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
ConstraintString = Annotated[str, StringConstraints(min_length=1)]


class TaskRequirements(BaseModel):
    """Reserved eligibility keys within a task's extensible params dictionary."""

    model_config = ConfigDict(strict=True)

    required_capabilities: list[ConstraintString] = Field(default_factory=list)
    min_payload_kg: float = Field(default=0, ge=0, allow_inf_nan=False)
    required_shape: ConstraintString = ""
    # Derived from the box catalog for cargo steps (helpers/box_catalog.py); checked only when present.
    required_shelf_levels: list[Annotated[int, Field(ge=1)]] = Field(default_factory=list)
    shelf_box_depth_m: float = Field(default=0, ge=0, allow_inf_nan=False)
    shelf_box_width_m: float = Field(default=0, ge=0, allow_inf_nan=False)


class DAGStepSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    step_key: NonEmptyString
    primitive_type: Literal[
        "NAVIGATE_TO", "WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD", "INSPECT_ZONE", "REPORT_STATUS"
    ]
    target_node: NonEmptyString
    required_capability: NonEmptyString
    affinity_group: NonEmptyString | None = None
    depends_on: list[NonEmptyString] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)

    @field_validator("params")
    @classmethod
    def validate_requirements(cls, params: dict[str, Any]) -> dict[str, Any]:
        TaskRequirements.model_validate(params)
        return params


class ContingencyRule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    trigger_node: NonEmptyString
    condition: Literal["BLOCKED", "UNREACHABLE", "QUARANTINED"]
    fallback_node: NonEmptyString
    requires_inspection: bool = False


class PlannedMissionDAG(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    mission_summary: NonEmptyString
    infeasible_reason: NonEmptyString | None = None
    contingency_rules: list[ContingencyRule] = Field(default_factory=list)
    steps: list[DAGStepSpec] = Field(default_factory=list)


_ITEM_VERB = r"(?:move|carry|bring|transport|take|shuttle|ferry|deliver)\b"
_GO_TO = r"(?:go|navigate|drive|head|travel)\s+to\b"


# ---------------------------------------------------------------------------
# JSON plumbing (shared with the supervisory triage)
# ---------------------------------------------------------------------------


def extract_json(content: Any) -> dict:
    """Pull the first JSON object out of an LLM response ``content``.

    Accepts plain strings (with or without ```json fences), dict content
    (structured output) and content-block lists. Raises ``ValueError`` for
    anything that is not a JSON object.
    """
    if isinstance(content, dict):
        return content
    if isinstance(content, (list, tuple)):
        content = " ".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    text = str(content).strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found in the LLM response")
    data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise TypeError("the LLM response is not a JSON object")
    return data


# ---------------------------------------------------------------------------
# Grounding: names -> topological node ids
# ---------------------------------------------------------------------------


def normalize_location_name(name: Any) -> str:
    """Canonical form of a location mention (lowercased, no leading 'the')."""
    normalized = re.sub(r"[\s_-]+", " ", str(name or "").casefold()).strip()
    return normalized.removeprefix("the ")


def build_grounding_index(
    summary: dict[str, dict],
    *,
    include_ids: bool = True,
) -> dict[str, tuple[str, str]]:
    """normalized location -> (node_id, kind); the first label wins ties."""
    index: dict[str, tuple[str, str]] = {}
    canonical_ids: dict[str, tuple[str, str]] = {}
    for zone_data in summary.values():
        entries: list[tuple[str, str, str]] = []
        for box in zone_data.get("boxes") or []:
            entries.append((box["label"], box["id"], "box"))
        for landmark in zone_data.get("landmarks") or []:
            entries.append((landmark["label"], landmark["id"], landmark.get("kind", "landmark")))
        for junction in zone_data.get("junctions") or []:
            entries.append((junction["id"], junction["id"], "junction"))
        for label, node_id, kind in entries:
            index.setdefault(normalize_location_name(label), (node_id, kind))
            if include_ids:
                canonical_ids.setdefault(normalize_location_name(node_id), (node_id, kind))
    return index | canonical_ids


def ground_location(
    index: dict[str, tuple[str, str]],
    name: str | None,
    *,
    labels: dict[str, tuple[str, str]] | None = None,
    exact: bool = False,
) -> tuple[str, str] | None:
    """Resolve a location mention to ``(node_id, kind)``, or ``None``.

    Exact (normalized) match first, then containment - preferring the
    shortest matching label, so "rack A2" resolves to ``rack_a2_0`` (the
    first sorted bay) rather than something accidental.
    """
    if not name:
        return None
    key = normalize_location_name(name)
    if not key:
        return None
    hit = index.get(key)
    if hit or exact:
        return hit
    candidates = [
        (known, resolved)
        for known, resolved in (index if labels is None else labels).items()
        if known and (key in known or known in key)
    ]
    if candidates:
        return min(candidates, key=lambda kv: len(kv[0]))[1]
    return None


def regex_intent(text: str) -> dict:
    """Deterministic intent extraction for LLM-free operation.

    Handles the canonical phrasings ("move X from A to B", "go to A");
    raises ``ValueError`` for anything else so the mission is rejected
    instead of guessed.
    """
    flat = " ".join(str(text or "").split())
    moved = re.search(
        _ITEM_VERB + r"\s+(?P<item>.+?)\s+from\s+(?P<source>.+?)\s+to\s+"
        r"(?P<destination>.+?)\s*[.?!]?$",
        flat,
        flags=re.IGNORECASE,
    )
    if moved:
        return {
            "mission_type": "TRANSPORT",
            "item": moved.group("item"),
            "source": moved.group("source"),
            "destination": moved.group("destination"),
            "notes": None,
        }
    go = re.search(_GO_TO + r"\s+(?P<destination>.+?)\s*[.?!]?$", flat, flags=re.IGNORECASE)
    if go:
        return {
            "mission_type": "NAVIGATE",
            "item": None,
            "source": None,
            "destination": go.group("destination"),
            "notes": None,
        }
    raise ValueError("no LLM configured and the mission text matches no known pattern")


# ---------------------------------------------------------------------------
# The node
# ---------------------------------------------------------------------------


async def get_planning_world_state(db, redis_client) -> tuple[list[dict], list[str]]:
    """Read planner-relevant fields from the fleet and active Redis markers."""
    fields = ("id", "robot_type", "status", "current_node", "capabilities", "specs")
    robots = await db.list_all_robots() if db is not None else []
    fleet = [{field: robot.get(field) for field in fields} for robot in robots]

    blocked_nodes: set[str] = set()
    if redis_client is not None:
        redis = redis_client.redis
        if redis is None:
            raise RuntimeError("Redis is not connected for mission planning")
        for prefix in ("quarantine:node:", "sim:zone_blocked:"):
            async for key in redis.scan_iter(match=f"{prefix}*"):
                blocked_nodes.add(key.removeprefix(prefix))
    return fleet, sorted(blocked_nodes)


def make_interpretation_node(
    topo: TopoGraphStore,
    db=None,
    llm=None,
    max_boxes_per_zone: int | None = None,
    redis_client=None,
    targeted_retrieval: bool = True,
    box_facts: bool = True,
    planner_prompt: str = "default",
):
    """Build the LLM planner or the deterministic legacy interpreter.

    ``box_facts``: give the planner the catalog facts of the boxes the mission names (every attempt).
    ``planner_prompt``: a prompts.PLANNER_PROMPT_VARIANTS name; "c5_easy" is the C5 easy-box benchmark variant."""
    box_cap = (
        get_settings().PROMPT_MAX_BOXES_PER_ZONE
        if max_boxes_per_zone is None
        else max_boxes_per_zone
    )

    if llm is not None:

        async def plan_dag(state: WorkflowState) -> dict:
            text = state.get("text") or ""
            fleet, quarantined_nodes = await get_planning_world_state(db, redis_client)
            messages = build_interpretation_messages(
                text,
                extract_relevant_location_summary(topo, text, box_cap)
                if targeted_retrieval
                else topo.location_summary(max_boxes_per_zone=box_cap),
                fleet,
                quarantined_nodes,
                validation_feedback=state.get("validation_errors"),
                box_facts=mentioned_box_facts(text) if box_facts else None,
                variant=planner_prompt,
                previous_candidate=state.get("dag_candidate"),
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
                return {
                    "dag_candidate": extract_json(response.content),
                    "planning_error": None,
                    "planning_failure": None,
                }
            except (TypeError, ValueError) as exc:
                return {
                    "dag_candidate": None,
                    "planning_error": f"Could not read DAG JSON: {exc}",
                    "planning_failure": {"stage": "json_parse"},
                }

        return plan_dag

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
