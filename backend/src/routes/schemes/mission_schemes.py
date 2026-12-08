from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from models.enums import PrimitiveType, TaskStatus


class MissionRequest(BaseModel):
    text: str


class Mission(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    text: str
    status: str = "SUBMITTED"
    created_at: datetime | None = None
    updated_at: datetime | None = None


class Task(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    mission_id: str
    sequence_order: int
    status: TaskStatus = TaskStatus.PENDING
    primitive_type: PrimitiveType
    target_node: str | None = None
    step_key: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    required_capability: str | None = None
    affinity_group: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    assigned_robot_id: str | None = None
    claimed_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
