"""H01 (2026-12-16, Gazebo): two swaps at the same time. Each of the two carriers took a box of a different swap and
waited for the other for ever. The validator now wants one swap after the other when the carriers are too few."""

from compact_plans import pick, place, plan
from test_cargo_holding import SWAP, A, D, topo  # noqa: F401  (topo: fixture)
from test_planning_easy import fleet

from stores.agents.compact.expand import expand_plan
from stores.agents.interpretation.schema import PlannedMissionDAG
from stores.agents.validator import validate_dag

B, E = "box_a_042", "box_d_038"


def second(*after):
    return (
        pick("b", B, *after),
        pick("e", E, *after),
        place("bp", B, f"slot:{E}", "e"),
        place("ep", E, f"slot:{B}", "b"),
    )


def check(topo, steps, robots=None, settled=None):  # noqa: F811
    dag = PlannedMissionDAG.model_validate(expand_plan(plan(*steps)))
    robots = robots or [{**r, "status": "IDLE"} for r in fleet()]
    grounded, errors = validate_dag(dag, topo, robots, [], settled=settled)
    return errors if grounded is None else []


def test_two_swaps_at_once_with_two_carriers_are_rejected_with_the_way_out(topo):  # noqa: F811
    assert check(topo, SWAP + second()) == [
        (
            "Two exchanges at the same time, A-037 and D-006 and A-042 and D-038: each robot could hold a box of a "
            "different one and wait for ever (only husky1, mir1 can carry them). Do one after the other: make the "
            "picks of A-042 and D-038 wait until A-037 and D-006 are put down."
        )
    ]


def test_one_swap_after_the_other_passes(topo):  # noqa: F811
    assert check(topo, SWAP + second("ap", "dp")) == []
    assert check(topo, SWAP + second("a", "d")) == []  # both boxes of the first are held by then


def test_one_pick_left_unordered_is_still_rejected(topo):  # noqa: F811
    half = (pick("b", B, "ap", "dp"), pick("e", E), *second()[2:])
    assert len(check(topo, SWAP + half)) == 1


def test_two_swaps_at_once_pass_with_four_carriers(topo):  # noqa: F811
    carriers = [{**r, "status": "IDLE"} for r in fleet() if r["id"] in ("husky1", "mir1")]
    more = [{**r, "id": f"{r['id']}_b"} for r in carriers]
    assert check(topo, SWAP + second(), robots=carriers + more) == []


def test_deliveries_beside_a_swap_or_beside_each_other_still_run_at_the_same_time(topo):  # noqa: F811
    delivery = (pick("b", B), place("bp", B, "dock"))
    assert check(topo, SWAP + delivery) == []
    assert check(topo, (*delivery, pick("e", E), place("ep", E, "dock"))) == []
    assert {A, D}.isdisjoint({B, E})
