# Writing warehouse missions: a brief for the second held-out set

You write about 20 missions as a warehouse manager would type them. A planning system reads each one and plans
the robots' work. Write what you would really say; do not look at the system's prompts, rules or code, and do not
look at the missions already written (they would bias you). For each mission also write, apart and before any run,
what a correct plan does: which box goes where, which box must not be touched, and what must wait for what.

## The warehouse

- Four zones, A, B, C, D, each with racks named like `rack A2-1` or `rack D3-0`. Boxes have labels like `A-042`
  or `D-056` (zone letter, number). A box sits on a rack shelf (levels 1 to 5) or on the floor.
- Places to deliver to: the **shipping dock conveyor** (also called the dock, the truck or the delivery truck:
  a box put on the conveyor goes into the truck), the **dock staging area** beside the conveyor, **home** (open
  floor near the start), the **centre of zone A/B/C/D**, and the shelf spot of another box.

## The fleet

| robot | can carry | reaches shelf level | lifts at most | boxes up to (w x d) |
|---|---|---|---|---|
| husky1 | yes | 2 | 10 kg | 0.6 x 0.5 m |
| husky2 | yes | 2 | 5 kg | 0.6 x 0.5 m |
| jackal1 | yes (small boxes) | 1 | 3 kg | 0.6 x 0.5 m |

jackal1 is the only robot with an inspection camera: it is the scout. Many boxes cannot be moved by anyone (too
heavy, too deep, on a shelf nobody reaches). The system knows each box's size, mass and level; you need not.

## Kinds of mission (write about two of each, mix them as you like)

1. Move one named box to a place.
2. The same in another language or style: Egyptian Arabic, MSA, mixed, a short fragment.
3. "Any box we can carry" from a named rack (and level): the system must pick a movable one.
4. A choice between named boxes, only one of which can be moved.
5. Waiting: a scout checks a place or a shelf spot first, and a delivery (or a robot's whole job) waits for it.
6. Swap two boxes: each goes to the other's shelf spot.
7. Several boxes, some of which cannot be moved: the rest should still be done.
8. "One of X or Y, whichever is quicker" (the robot may fail to pick it once).
9. A combination of the above, with several robots at once.

Ask the team for a box label's facts (who can carry it) when you write the expected plan, not when you write the
mission text. Send the texts and the expected plans in one file; they will be run as a set of their own and
reported apart from the developer's texts and from Claude's held-out set.
