"""What the compact planner is told on a REPLAN (replanning/work.py fills it, planner.py appends it)."""

REPLAN_NOTE = """

REPLAN: this mission started and a step failed. Plan ONLY the work still to do, as a new plan.
Failed: {failure}
Done, do not repeat: {done}
Held by a robot now, PLACE it with no PICK: {held}
In progress on another robot, leave out: {busy}
Still to do: {todo}
If the mission says what to do when this place cannot be reached, do that now instead of going there again.
"""
