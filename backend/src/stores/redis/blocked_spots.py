"""Spots where a robot found the way blocked by a thing (Part C), shared by the whole fleet in Redis.

Each robot's Nav2 knows only what its own lidar sees now, and forgets it when the robot turns away. A spot saved
here closes the map lines around it for every robot's detour search and normal routing, and the planner and the
supervisor see it in "Blocked places" (its key's suffix, the nearest place). It expires after SPOT_TTL_S (things in
the way get cleared), or a person clears it after an ESCALATE.
"""

from __future__ import annotations

import json
import time

PREFIX = "blocked:spot:"
SPOT_TTL_S = 600  # 10 minutes
# the detours offered with a failure (tasks/detour_offer.py), kept for the supervisor's REROUTE (agents/reroute.py)
OFFER_KEY, OFFER_TTL_S = "detour:offer:{}", 3600


async def save_spot(redis_client, spot: dict, robot: str, reason: str) -> dict:
    """Save ``spot`` (stores/topo/spot_lines.spot_ahead: name, x, y, lines) found by ``robot``; a spot of the same
    name is replaced."""
    saved = {**spot, "robot": robot, "reason": reason, "since": time.time()}
    await redis_client.redis.set(PREFIX + saved["name"], json.dumps(saved), ex=SPOT_TTL_S)
    return saved


async def blocked_spots(redis_client) -> list[dict]:
    """Every saved spot that has not expired, by name."""
    redis = getattr(redis_client, "redis", None)
    if redis is None:
        return []
    keys = sorted([key async for key in redis.scan_iter(match=PREFIX + "*")])
    values = await redis.mget(keys) if keys else []
    return [json.loads(value) for value in values if value is not None]


async def closed_lines(redis_client) -> set[str]:
    """The map lines all saved spots close, for detour searches and routing."""
    return {key for spot in await blocked_spots(redis_client) for key in spot["lines"]}


async def clear_spot(redis_client, name: str) -> bool:
    """A person cleared what blocked the way at ``name``; False when no such spot was saved."""
    return bool(await redis_client.redis.delete(PREFIX + name))


async def save_offered_spot(redis_client, failure: dict, reason: str) -> dict | None:
    """Save the spot of the detours offered with ``failure`` (tasks/detour_offer.py) when it is a thing, not a robot:
    a HANDOVER leaves it for another robot, whose drives must go round it too (Part D)."""
    found = await offered_spot(redis_client, failure)
    return None if found is None else await save_spot(redis_client, *found, reason)


async def offered_spot(redis_client, failure: dict) -> tuple[dict, str] | None:
    """(the spot of the detours offered with ``failure``, the robot that met it) when it is a thing, not a robot."""
    offered = (failure.get("values") or {}).get("detours") or {}
    if not offered.get("offer") or (offered.get("spot") or {}).get("robot"):
        return None
    raw = await redis_client.redis.get(OFFER_KEY.format(offered["offer"]))
    found = json.loads(raw) if raw else {}
    return (found["spot"], found["robot"]) if found.get("spot") else None
