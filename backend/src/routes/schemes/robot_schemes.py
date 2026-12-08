from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel

from models.enums import RobotStatus


class RegisterRobotRequest(BaseModel):
    """Body for POST /robots."""

    robot_id: str
    current_node: str | None = None
    robot_type: str | None = None
    capabilities: list[str] | None = None
    specs: dict[str, Any] | None = None


class Robot(BaseModel):
    id: str
    status: RobotStatus = RobotStatus.IDLE
    current_node: str | None = None
    robot_type: str | None = None
    capabilities: list[str] | None = None
    specs: dict[str, Any] | None = None
    x: float | None = None
    y: float | None = None
    yaw: float | None = None
    assigned_mission_id: str | None = None
    updated_at: datetime | None = None
    created_at: datetime | None = None


class TelemetryPayload(BaseModel):
    robot_id: str
    x: float
    y: float
    yaw: float
    sim_time: str | None = None
