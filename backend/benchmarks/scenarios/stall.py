"""C7 US3 AC3: EASY_SIMPLE with its first drive to A-037 stalled once (Nav2 aborts it, as "Failed to make
progress" does). In sim_mock the robots' pick bridge is stood in for by benchmarks.sim_picker, so the run shows
the recovery, the supervisory RETRY and the completed mission. Opt-in; judged as EASY_SIMPLE."""

from dataclasses import replace

from benchmarks.scenarios.easy import EASY_SCENARIOS
from benchmarks.scenarios.model import Fault

STALL_ONCE = Fault("nav2_stall_once", "box_a_037", reason="Failed to make progress")
STALL_SCENARIOS = (
    replace(EASY_SCENARIOS[0], id="STALL_EASY_SIMPLE", fault=STALL_ONCE, opt_in=True),
)
