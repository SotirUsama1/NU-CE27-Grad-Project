"""Planner output records: the mission DAG the LLM writes and the rule path's intent."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from stores.agents.compact.schema import Rejection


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
    rejected: list[Rejection] = Field(default_factory=list)  # C6 US6: left out, with the reason
    steps: list[DAGStepSpec] = Field(default_factory=list)
