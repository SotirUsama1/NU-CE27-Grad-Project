"""A Nav2 failure event on ``cyberscape:failure:nav2``: its wire format and the worker's reading of it
(split out of worker.py)."""

from __future__ import annotations

import contextlib
import logging

from stores.ros.RosBridgeStore import FailureContext

logger = logging.getLogger(__name__)

#: ``FailureContext.to_dict()`` keys the worker copies into ``failure_context``.
_FAILURE_FIELDS = (
    "robot_id",
    "goal_id",
    "status",
    "node_id",
    "goal_pose",
    "values",
    "reason",
    "timed_out",
    "event_id",
    "step_key",
)


def failure_context_of(data: dict) -> dict | None:
    """The ``failure_context`` of a ``cyberscape:failure:nav2`` payload: a FailureContext (flat, from
    ``FailureContext.to_dict()``, or nested under ``failure_context``) plus ``task_id``, ``mission_id`` and
    ``attempts``; None without one."""
    source = data.get("failure_context") if isinstance(data, dict) else None
    if not isinstance(source, dict):
        source = data
    failure_context: dict = {field: source.get(field) for field in _FAILURE_FIELDS}
    status = source.get("status")
    if isinstance(status, (int, str)):
        with contextlib.suppress(ValueError):
            failure_context["status"] = int(status)
    for key in ("task_id", "mission_id", "attempts"):
        if source.get(key) is not None:
            failure_context[key] = source[key]

    if not any(failure_context.get(field) is not None for field in _FAILURE_FIELDS):
        logger.warning("Worker dropping failure event without FailureContext")
        return None
    return failure_context


def build_failure_payload(
    failure: FailureContext, task_id: str, mission_id: str, attempts: int
) -> dict:
    """Wire-format for ``cyberscape:failure:nav2`` (FailureContext + refs)."""
    return {
        **failure.to_dict(),
        "task_id": task_id,
        "mission_id": mission_id,
        "attempts": attempts,
    }
