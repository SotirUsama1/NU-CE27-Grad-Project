"""C6 T023: S1, S5 and S6 in Gazebo with husky2 and jackal1 only (husky1 is held in MAINTENANCE: its carry
failure, open since 2026-12-10, is not fixed). Same texts, goals and expectations as the dev cases they copy;
ids L_<case>. Opt-in; run with --mode gazebo and ROBOT_CARGO=1 (real PICK / PLACE by pick.py)."""

from dataclasses import replace

from benchmarks.scenarios.easy import EASY_SCENARIOS
from benchmarks.scenarios.ladder import LADDER_SCENARIOS
from benchmarks.scenarios.model import Fault

# S1–S9 of the ladder, one text each (S5 = EASY_SEQUENTIAL). S8's pick_fail is replaced by husky1's maintenance
COPIED = ("S1_1", "S2_1", "S3_1", "S4_1", "EASY_SEQUENTIAL", "S6_1", "S7_1", "S8_1", "S9_1")
HUSKY1_OUT = Fault("maintenance", robot_id="husky1")
BY_ID = {scenario.id: scenario for scenario in EASY_SCENARIOS + LADDER_SCENARIOS}
GAZEBO_SCENARIOS = tuple(
    replace(BY_ID[case], id=f"L_{case}", fault=HUSKY1_OUT, opt_in=True) for case in COPIED
)
# Two carriers taking turns (husky1 working, after its carry fix): the swap and the truck gate, ids LH_<case>
WITH_HUSKY1 = ("S6_1", "EASY_PARALLEL_TRUCK_GATE", "S4_1")
GAZEBO_SCENARIOS += tuple(replace(BY_ID[case], id=f"LH_{case}", opt_in=True) for case in WITH_HUSKY1)
