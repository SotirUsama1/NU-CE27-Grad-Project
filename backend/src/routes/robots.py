from typing import Any

from fastapi import APIRouter, status

from controllers.RobotController import RobotController
from helpers.dependencies import DatabaseDep, RedisDep, RosBridgeDep

from .schemes.robot_schemes import RegisterRobotRequest, Robot

router = APIRouter(prefix="/robots", tags=["robots"])


@router.get("", response_model=list[Robot], response_model_exclude_unset=True)
async def list_robots(
    db: DatabaseDep,
) -> list[dict[str, Any]]:
    """Return the full fleet status listing."""
    return await RobotController().list_robots(db)


@router.post(
    "", status_code=status.HTTP_201_CREATED, response_model=Robot, response_model_exclude_unset=True
)
async def register_robot(
    body: RegisterRobotRequest,
    db: DatabaseDep,
    rosbridge: RosBridgeDep,
) -> dict[str, Any]:
    """Register (or upsert) a robot into the fleet at an initial node."""
    return await RobotController().register_robot(
        body.robot_id,
        body.current_node,
        db,
        rosbridge,
        robot_type=body.robot_type,
        capabilities=body.capabilities,
        specs=body.specs,
    )


@router.post("/{robot_id}/resume")
async def resume_robot(
    robot_id: str,
    db: DatabaseDep,
    redis: RedisDep,
) -> dict[str, Any]:
    """Re-commission a MAINTENANCE robot back to IDLE.

    Only a robot in ``MAINTENANCE`` status may be resumed; any other status
    is an error so callers cannot accidentally reset an actively busy robot.
    """
    return await RobotController().resume_robot(robot_id, db, redis)
