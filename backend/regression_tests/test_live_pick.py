"""C6 T022a: a PICK of a box an earlier mission moved goes to where it stands now (helpers.live_state)."""

from compact_plans import pick, place, plan

from stores.agents.compact import expand_plan
from stores.agents.compact.read import read_compact

A, D = "box_a_037", "box_d_006"


def targets(dag, kind):
    return [s["target_node"] for s in dag["steps"] if s["primitive_type"] == kind]


def test_a_pick_goes_to_the_box_spot_when_nothing_moved_it():
    dag = expand_plan(plan(pick("a", A), place("ap", A, "dock")))
    assert targets(dag, "WAIT_FOR_LOAD") == [A]


def test_a_pick_goes_to_where_an_earlier_mission_put_the_box():
    dag = expand_plan(plan(pick("a", A), place("ap", A, "home")), {A: "dock"})
    assert targets(dag, "WAIT_FOR_LOAD") == ["dock"]
    assert targets(dag, "NAVIGATE_TO")[0] == "dock"


def test_a_second_pick_in_the_same_plan_goes_to_where_the_plan_put_it():
    compact = plan(pick("a", A), place("ap", A, "home"), pick("b", A, "ap"), place("bp", A, "dock"))
    assert targets(expand_plan(compact), "WAIT_FOR_LOAD") == [A, "home"]


def test_read_compact_passes_the_moved_boxes_on():
    compact = plan(pick("d", D), place("dp", D, "dock")).model_dump(exclude_none=True)
    dag = read_compact(compact, moved={D: "staging"})["dag_candidate"]
    assert targets(dag, "WAIT_FOR_LOAD") == ["staging"]
