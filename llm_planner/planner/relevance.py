"""Relevance filter for events (step 7), in code, before any LLM call.

CoMuRoS lets the LLM decide whether an event is relevant. We filter first in code, because each
LLM call costs seconds and free-tier tokens ("cloud re-evaluation count" metric), and pass only the
relevant events on. The LLM can still answer no_action for an event that passed the filter.

    nav_recovered, recovery_started, contact   -> not relevant: Nav2 solved it locally (scenario 5A)
    nav_failed, no_path, stalled, item_problem -> relevant, but they arrive together with an
                                                  INTERRUPTED status, which triggers the replan
    robot_offline                              -> relevant (the heartbeat watchdog triggers it)
    obstacle_seen, person_seen, other          -> relevant only if they concern a robot, place or item
                                                  of a step that is not COMPLETED yet
"""
from __future__ import annotations

from typing import Iterable

from .messages import RobotEvent

LOCAL = ('nav_recovered', 'recovery_started', 'contact')
WITH_STATUS = ('nav_failed', 'no_path', 'stalled', 'item_problem', 'robot_offline')


def relevance(event: RobotEvent, open_steps: Iterable) -> tuple[bool, str]:
    """(relevant?, why). open_steps: the plan's steps that are PENDING or IN_PROGRESS
    (objects with robot, location, item)."""
    if event.kind in LOCAL:
        return False, f'{event.kind}: handled locally by the robot'
    if event.kind in WITH_STATUS:
        return True, f'{event.kind}: comes with INTERRUPTED / OFFLINE'
    steps = list(open_steps)
    robots = {s.robot for s in steps}
    places = {s.location for s in steps if s.location}
    items = {s.item for s in steps if s.item}
    text = event.text or ''
    if event.robot in robots:
        return True, f'{event.kind}: concerns {event.robot}, which still has work'
    if event.location in places:
        return True, f'{event.kind}: at {event.location}, which a remaining step uses'
    hit = next((i for i in items if i in text), None) or next((p for p in places if p in text), None)
    if hit:
        return True, f'{event.kind}: mentions {hit}, used by a remaining step'
    return False, f'{event.kind}: no remaining step uses its robot, place or item'
