"""C6 T015: the F3 summary counts each verdict per kind and judges SC-002 on the EASY cases."""

from scripts.f3_summary import EASY, case, cell, sc002


def result(first=True, out=100, calls=1):
    planning = {k: {"ok": first} for k in ("plan_first", "plan_accepted", "runtime")}
    trace = [{"phase": "planning", "tokens": {"output": out}, "latency_ms": 2000.0}] * calls
    return {"planning": planning, "trace": {"llm_calls": trace}}


def test_a_case_keeps_its_verdicts_and_its_first_call():
    assert case(result(out=84, calls=2)) == {
        "first": True,
        "accepted": True,
        "run": True,
        "out": 84,
        "secs": 2.0,
        "calls": 2,
    }
    assert case({"planning": {}, "trace": {}})["out"] is None


def test_a_cell_counts_right_answers_and_the_median_output():
    cases = [case(result(out=50)), case(result(first=False, out=70)), case(result(out=90))]
    assert cell(cases) == "2/2/2 of 3; out 70"


def test_sc002_needs_half_the_tokens_and_no_fewer_right_plans():
    old = {c: case(result(out=400)) for c in EASY}
    half = {c: case(result(out=200)) for c in EASY}
    worse = {**half, EASY[0]: case(result(first=False, out=200))}
    assert sc002({"LLM_OLD": old, "LLM_COMPACT": half}, "LLM_OLD", "LLM_COMPACT")[0].endswith(
        "PASS"
    )
    assert sc002({"LLM_OLD": old, "LLM_COMPACT": worse}, "LLM_OLD", "LLM_COMPACT")[0].endswith(
        "FAIL"
    )
    more = {c: case(result(out=201)) for c in EASY}
    assert sc002({"LLM_OLD": old, "LLM_COMPACT": more}, "LLM_OLD", "LLM_COMPACT")[0].endswith(
        "FAIL"
    )
