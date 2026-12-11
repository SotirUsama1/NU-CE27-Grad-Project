"""Compact plans: the planner writes PICK / PLACE / INSPECT, the backend expands them into today's primitives
(docs/plans/C6-planning-v2, US2)."""

from stores.agents.compact.expand import expand_plan
from stores.agents.compact.rules import compact_errors
from stores.agents.compact.schema import CompactPlan, CompactStep

__all__ = ["CompactPlan", "CompactStep", "compact_errors", "expand_plan"]
