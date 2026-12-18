"""Ground truth and fault triggers for the twelve warehouse benchmark scenarios, and the opt-in planning
experiment cases (C5; their plan/runtime/parallelism evaluation is in planning.py)."""

from benchmarks.scenarios.easy import EASY_SCENARIOS
from benchmarks.scenarios.gazebo_l import GAZEBO_SCENARIOS
from benchmarks.scenarios.hard40 import HARD40_SCENARIOS
from benchmarks.scenarios.heldout_claude import HELDOUT_CLAUDE_SCENARIOS
from benchmarks.scenarios.ladder import LADDER_SCENARIOS
from benchmarks.scenarios.model import Fault, Goal, Scenario, deliver, inspect, load, unload
from benchmarks.scenarios.planning import PLANNING_SCENARIOS
from benchmarks.scenarios.stall import STALL_SCENARIOS
from benchmarks.scenarios.tier1_2 import TIER_1_2
from benchmarks.scenarios.tier3_4 import TIER_3_4

SCENARIOS = TIER_1_2 + TIER_3_4
# C6 US4 AC2: the SWAP cases swap no boxes, they move the inspection gate to the truck. Results written before
# the rename use the old IDs.
RENAMED = {"EASY_SWAP": "EASY_PARALLEL_TRUCK_GATE", "PLAN_SWAP": "PLAN_PARALLEL_TRUCK_GATE"}
ALL_SCENARIOS = (
    SCENARIOS
    + PLANNING_SCENARIOS
    + EASY_SCENARIOS
    + LADDER_SCENARIOS
    + HELDOUT_CLAUDE_SCENARIOS
    + GAZEBO_SCENARIOS
    + STALL_SCENARIOS
    + HARD40_SCENARIOS
)

__all__ = [
    "ALL_SCENARIOS",
    "EASY_SCENARIOS",
    "LADDER_SCENARIOS",
    "PLANNING_SCENARIOS",
    "RENAMED",
    "SCENARIOS",
    "Fault",
    "Goal",
    "Scenario",
    "deliver",
    "inspect",
    "load",
    "unload",
]
