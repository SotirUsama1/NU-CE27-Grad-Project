"""REROUTE {detour} (Part C): the supervisor picks one of the ways round the blocked spot that the code offered
with the failure (values.detours, tasks/detour_offer.py). The spot is saved for the whole fleet
(stores/redis/blocked_spots.py), and the step runs again through the way's via points: a RETRY with task params,
so it counts as one. A REROUTE with no detour is asked again, not guessed: in H12 run 3 (2026-12-22) Sonnet chose B
in its reason but left the field out, and the shortest way, A, had just been refused."""

from __future__ import annotations

import json

from stores.agents.state import Decision
from stores.redis.blocked_spots import OFFER_KEY, save_spot


async def reroute_outcome(decision, failure: dict, history: list, redis_client):
    """(the RETRY with params.detour, []) for a valid REROUTE; (None, errors) for the LLM otherwise."""
    values = failure.get("values") or {}
    offered = values.get("detours") or {}
    labels = [way["label"] for way in offered.get("ways") or []]
    if values.get("closed"):
        return None, [
            "REROUTE: values.closed, the goal itself is blocked, so no detour reaches it."
        ]
    if not labels:
        why = offered.get("none_because") or "this failure has no values.detours"
        return None, [f"REROUTE: no detour offered ({why}); answer WAIT, REPLAN or ESCALATE."]
    label = decision.detour
    if label is None:
        return None, [f'REROUTE needs "detour": one of {labels}.']
    if label not in labels:
        return None, [f"REROUTE detour {label!r} is not one of {labels}."]
    raw = await redis_client.redis.get(OFFER_KEY.format(offered["offer"]))
    if raw is None:
        return None, [
            "REROUTE: the detours offered have expired; answer RETRY, REPLAN or ESCALATE."
        ]
    found = json.loads(raw)
    way = next(way for way in found["ways"] if way["label"] == label)
    spot = await save_spot(redis_client, found["spot"], found["robot"], decision.reason)
    robot = found["robot"]
    detour = {"label": label, "via": way["via"], "robot": robot, "spot": spot["name"]}
    return {
        "decision": Decision.RETRY,
        "decision_reason": f"REROUTE {label}: {decision.reason}",
        "retry_params": {"detour": detour},
        "supervisory_history": history,
    }, []
