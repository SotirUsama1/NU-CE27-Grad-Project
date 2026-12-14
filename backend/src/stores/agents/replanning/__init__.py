"""A real supervisory REPLAN (docs/plans/PLAN.md, "Design: a real REPLAN"). work.py: what is done, held, in
progress or planned again; planner.py: the compact planner's new plan as a checked patch; outcome.py: the
decision it becomes. (replan.py, beside this folder, is the older REPLAN of rule-path missions.)"""

from stores.agents.replanning.outcome import escalate, replan_outcome
from stores.agents.replanning.work import is_compact

__all__ = ["escalate", "is_compact", "replan_outcome"]
