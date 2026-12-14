"""Benchmark ground truth per planning case (C6 D9): only benchmarks/ and tests import it."""

from benchmarks.expectations.c5 import C5_EXPECTATIONS
from benchmarks.expectations.heldout_claude import HELDOUT_CLAUDE_EXPECTATIONS, HELDOUT_CLAUDE_KINDS
from benchmarks.expectations.ladder import KINDS, LADDER_EXPECTATIONS
from benchmarks.expectations.model import CARRIERS, UR10E, Expectation
from benchmarks.scenarios.gazebo_l import COPIED, WITH_HUSKY1

EXPECTATIONS = {**C5_EXPECTATIONS, **LADDER_EXPECTATIONS, **HELDOUT_CLAUDE_EXPECTATIONS}

# C6 T023: the Gazebo copies L_<case> (benchmarks/scenarios/gazebo_l.py) are judged as their dev cases
EXPECTATIONS |= {f"L_{case}": EXPECTATIONS[case] for case in COPIED}
EXPECTATIONS |= {f"LH_{case}": EXPECTATIONS[case] for case in WITH_HUSKY1}
# C7 US2: with husky1 out only husky2 can carry A-037 and D-006, and one robot cannot swap them
EXPECTATIONS["STALL_EASY_SIMPLE"] = EXPECTATIONS["EASY_SIMPLE"]  # C7 US3 AC3
EXPECTATIONS["L_S6_1"] = Expectation(reject_box="box_a_037", reject_terms=("swap", "free spot"))
# Gazebo runs pick only boxes that move (FIXED_BOXES_UNPICKABLE, box_catalog movable): D-006 is the one movable box
# on D1-0 level 2 (S3); S4 offers C-104 for the static C-107 (scenarios/gazebo_l.py)
D006, C104, STATIC_ON_D1 = "box_d_006", "box_c_104", ("box_d_001", "box_d_003", "box_d_005")
for prefix in ("L_", "LH_"):
    EXPECTATIONS[f"{prefix}S3_1"] = Expectation(
        deliveries=((D006, "dock"),), forbidden=STATIC_ON_D1, eligible={D006: CARRIERS}
    )
    EXPECTATIONS[f"{prefix}S4_1"] = Expectation(
        deliveries=((C104, "dock"),), forbidden=("box_c_004",), eligible={C104: UR10E}
    )

__all__ = ["CARRIERS", "EXPECTATIONS", "HELDOUT_CLAUDE_KINDS", "KINDS", "Expectation"]
