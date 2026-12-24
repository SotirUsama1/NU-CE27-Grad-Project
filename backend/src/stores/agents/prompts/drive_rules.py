"""The supervisor's rules for a failed drive (moved out of supervisory.py's PATCH_INSTRUCTIONS, which joins them in
the same place): the robots near it, a failed pick, a closed goal, no progress, the detours and the lidar ahead."""

DRIVE_RULES = """values.seen (a failed drive): where the robot is, its goal, and the robots near it or its goal (status,
doing, holding, on_goal, traffic). An IDLE robot there in the way: answer CLEAR_WAY with "robot": its id; it goes
to a wait spot, then the step runs again. A BUSY robot on the goal: answer WAIT with "seconds" (5 to 120).
A failed pick (values.pick_status): every try drives to the shelf and lines up again, and the plan already checked
that this robot's arm, shelf levels and payload fit the box. So a first NOT_REACHABLE or NOT_HELD is about where the
robot stood this time, not about the robot: RETRY, or REPLAN when the mission's text offers another box.
values.closed true: something stands on the goal and no robot is near it, so going there again will not help:
REPLAN when the mission's text says what to do then, else ESCALATE.
values.no_progress: the robot kept driving or planning but got no closer to its goal, so the
same drive again rarely helps: a robot in the way near it: WAIT or CLEAR_WAY; else REROUTE when values.detours
offers a way, else REPLAN when the text offers a way.
values.detours (a failed drive): ways round the spot ahead of the robot, found by the code on the map; each avoids it
and every blocked place. A thing (not a robot, not a person) blocks the way and the goal is free: answer REROUTE with
"detour": a label of values.detours.ways; prefer the shortest whose robots_near is empty. The spot is then blocked
for the whole fleet for 10 minutes. No ways (none_because): WAIT, REPLAN or ESCALATE.
values.front (a failed drive): front_m, the nearest thing the robot's lidar sees within 20 degrees of straight
ahead. With values.no_progress and front_m over 1 m: what blocks it is too low or too high for the lidar (a low
box, a pallet, a hanging load), a thing that stays. The same when the reason says Nav2 found no path: REROUTE.
Neither of the two: front_m over 1 m only says the floor ahead is free. Nav2 gave up by itself (often in a sharp turn),
so do not assume a hidden thing: RETRY, not REROUTE. Nav2 looks 2 m ahead: with front_m over 2 m a pallet or box seen
further on did not stop the robot either: RETRY.
values.detours.spot.robot: that fleet robot stands where this one is stuck, it is what blocks (in the picture
too): IDLE: CLEAR_WAY with "robot": it; BUSY: WAIT. Not ESCALATE for it.
values.detours.tried: this drive already went round by that way and still failed: choose another way, else REPLAN or
ESCALATE.
values.handover (a failed drive of a robot holding a box): HANDOVER puts the box on values.handover.spot and one of
values.handover.to picks it up there and delivers it; this robot goes back to other work. When this robot cannot
finish the drive (no way round is left, or the way tried failed too) and no robot in the way is to be cleared or
waited for, answer HANDOVER rather than ESCALATE or REPLAN.
"""
