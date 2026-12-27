"""The compact plan the planner writes: only decisions (what, which box, where, after what).

A step is PICK (a box), PLACE (a box at a place) or INSPECT (a place). The backend adds the movement, the
affinity groups and the capabilities when it expands the plan (expand.py).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

# For each command: does it take a box, does it take a place?
NEEDS = {"PICK": (True, False), "PLACE": (True, True), "INSPECT": (False, True)}


class CompactStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: Name
    do: Literal["PICK", "PLACE", "INSPECT"]
    box: Name | None = None
    at: Name | None = None
    after: list[Name] = Field(default_factory=list)

    @model_validator(mode="after")
    def fields_match_command(self) -> CompactStep:
        takes_box, takes_place = NEEDS[self.do]
        if (self.box is not None) != takes_box:
            raise ValueError(f"{self.do} {self.id!r}: {'give' if takes_box else 'drop'} the box")
        if (self.at is not None) != takes_place:
            raise ValueError(
                f"{self.do} {self.id!r}: {'give' if takes_place else 'drop'} the place (at)"
            )
        return self


class Rejection(BaseModel):
    """A box the mission names that the plan leaves out, and why (C6 US6)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    item: Name
    reason: Name


class CompactPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    summary: Name
    infeasible_reason: Name | None = None
    question: Name | None = None  # the mission is not clear: ask the person (ask_unclear.py)
    rejected: list[Rejection] = Field(default_factory=list)
    steps: list[CompactStep] = Field(default_factory=list)

    @model_validator(mode="after")
    def a_question_is_no_plan(self) -> CompactPlan:
        if self.question and self.steps:
            raise ValueError("give either a question or steps, not both")
        self.infeasible_reason = self.infeasible_reason or self.question  # when it is not asked
        return self
