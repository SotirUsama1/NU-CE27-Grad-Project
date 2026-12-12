"""C6 dev texts of S7 (partly possible) and S8 (a failed pick with context), F5; written by the developer."""

from benchmarks.scenarios.model import Fault

S7 = (
    "Send A-037 and C-001 to the truck.",
    "A-037 and C-001 both have to go to the delivery truck.",
    "Load A-037 and C-001 onto the shipping dock conveyor, please.",
)
S8 = (
    "Bring A-037 or D-006 to the dock, whichever is quicker.",
    "Either A-037 or D-006 should reach the shipping dock conveyor; take whichever is faster.",
    "I need one of A-037 / D-006 at the dock, the quickest one.",
)
# the first PICK of the mission fails once (NOT_REACHABLE); the supervisory step decides what happens next
PICK_FAILS = Fault("pick_fail", reason="NOT_REACHABLE: the arm could not reach the box")
