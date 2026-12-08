from typing import Annotated, Any

from fastapi import APIRouter, Header, Response, status

from controllers.MissionController import MissionController
from helpers.dependencies import DatabaseDep, DispatcherDep, RedisDep

from .schemes.mission_schemes import MissionRequest

router = APIRouter(prefix="/missions", tags=["missions"])


@router.post("", status_code=status.HTTP_201_CREATED)
async def submit_mission(
    body: MissionRequest,
    db: DatabaseDep,
    redis: RedisDep,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=255)] = None,
) -> dict[str, Any]:
    """Accept a natural-language mission and dispatch it to the agent worker.

    Returns the new mission record so callers can poll ``GET /missions/{id}``.
    """
    return await MissionController().submit_mission(body.text, db, redis, idempotency_key)


@router.get("/{mission_id}")
async def get_mission(
    mission_id: str,
    db: DatabaseDep,
) -> dict[str, Any]:
    """Return a mission record and all of its primitive tasks."""
    return await MissionController().get_mission(mission_id, db)


@router.post(
    "/{mission_id}/cancel", responses={202: {"description": "Waiting for navigation to stop"}}
)
async def cancel_mission(
    mission_id: str,
    response: Response,
    dispatcher: DispatcherDep,
) -> dict[str, str]:
    """Cancel queued work or ask Nav2 to stop an active mission."""
    result = await MissionController().cancel_mission(mission_id, dispatcher)
    if result["status"] == "CANCELING":
        response.status_code = status.HTTP_202_ACCEPTED
    return result
