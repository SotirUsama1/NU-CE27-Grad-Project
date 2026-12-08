"""Track C4a: every planner attempt and every failed benchmark case says where and why it failed."""

import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_dag_planner import FLEET, FleetDB, MockLLM, delivery_plan, navigate_plan, topo  # noqa: F401

from benchmarks.metrics import score
from benchmarks.run_benchmark import write_results
from benchmarks.scenarios import SCENARIOS
from benchmarks.trace import (
    FAILURE_STAGES,
    build_trace,
    failure_stage,
    rejection_reason_ok,
    stage_counts,
)
from stores.agents.graph import build_graph


class ScriptedLLM(MockLLM):
    """MockLLM whose scripted responses may be exceptions to raise."""

    async def ainvoke(self, messages):
        self.messages.append(messages)
        response = next(self.responses)
        if isinstance(response, BaseException):
            raise response
        return SimpleNamespace(content=response)


@pytest.mark.asyncio
async def test_history_classifies_timeout_unreadable_json_and_schema_failures(topo):  # noqa: F811
    malformed = deepcopy(delivery_plan())
    del malformed["steps"][0]["target_node"]
    llm = ScriptedLLM(asyncio.TimeoutError(), "no json here", json.dumps(malformed))
    graph = build_graph(db=FleetDB(deepcopy(FLEET)), topo=topo, llm=llm, validator_max_retries=2)

    result = await graph.ainvoke({"text": "Plan the warehouse operation."})

    assert result["status"] == "REJECTED"
    history = result["validation_history"]
    assert [entry["stage"] for entry in history] == ["llm_request", "json_parse", "schema"]
    assert [entry["attempt"] for entry in history] == [1, 2, 3]
    assert history[0]["exception"] == "TimeoutError"
    assert history[0]["errors"] == ["Planner request failed (TimeoutError)."]
    assert history[2]["errors"] == ["steps.0.target_node: Field required"]


@pytest.mark.asyncio
async def test_history_records_validator_rejection_then_acceptance(topo):  # noqa: F811
    corrected = delivery_plan()
    bad = deepcopy(corrected)
    bad["steps"][0]["target_node"] = "dock 99"
    llm = MockLLM(json.dumps(bad), json.dumps(corrected))
    graph = build_graph(db=FleetDB(deepcopy(FLEET)), topo=topo, llm=llm)

    result = await graph.ainvoke({"text": "Plan the warehouse operation."})

    assert result["status"] == "PLANNED"
    assert [entry["stage"] for entry in result["validation_history"]] == ["validator", "accepted"]
    assert (
        "Step 'inspect' target location 'dock 99' is not a known node ID or exact label."
        in result["validation_history"][0]["errors"]
    )
    assert result["validation_history"][1]["errors"] == []


@pytest.mark.asyncio
async def test_history_marks_planner_declared_infeasible(topo):  # noqa: F811
    plan = {**navigate_plan("dock 99"), "infeasible_reason": "The destination is unavailable."}
    graph = build_graph(topo=topo, llm=MockLLM(plan))

    result = await graph.ainvoke({"text": "Go to the dock."})

    assert result["validation_history"] == [
        {"attempt": 1, "stage": "planner_infeasible", "errors": ["The destination is unavailable."]}
    ]


@pytest.mark.parametrize(
    ("expected", "status", "success", "attempts", "tasks", "stage"),
    [
        ("COMPLETED", "COMPLETED", True, [], [], "none"),
        ("REJECTED", "REJECTED", True, [], [], "none"),
        ("COMPLETED", "REJECTED", False, [], [], "rule_parse"),
        ("COMPLETED", "REJECTED", False, [{"stage": "llm_request", "exception": "TimeoutError"}], [], "llm_timeout"),
        ("COMPLETED", "REJECTED", False, [{"stage": "llm_request", "exception": "APIError"}], [], "llm_request"),
        ("COMPLETED", "REJECTED", False, [{"stage": "schema"}, {"stage": "validator"}], [], "validator"),
        ("COMPLETED", "REJECTED", False, [{"stage": "planner_infeasible"}], [], "planner_infeasible"),
        ("REJECTED", "COMPLETED", False, [{"stage": "accepted"}], [], "false_accept"),
        ("COMPLETED", "TIMED_OUT", False, [], [], "execution_timeout"),
        ("COMPLETED", "ESCALATED", False, [], [], "escalated"),
        ("COMPLETED", "FAILED", False, [], [{"status": "FAILED"}], "execution"),
        ("COMPLETED", "COMPLETED", False, [], [{"status": "COMPLETED"}], "goal_mismatch"),
    ],
)
def test_failure_stage_names_the_first_cause(expected, status, success, attempts, tasks, stage):
    assert stage in FAILURE_STAGES
    assert (
        failure_stage(
            expected=expected, status=status, success=success, attempts=attempts, tasks=tasks
        )
        == stage
    )


def test_trace_keeps_rule_rejection_failed_tasks_and_supervisory_decisions():
    states = [
        {"status": "REJECTED", "error": "could not parse the mission: no pattern"},
        {"decision": "ESCALATE", "decision_reason": "robot pinned"},
    ]
    tasks = [
        {"status": "FAILED", "primitive_type": "NAVIGATE_TO", "step_key": "go", "target_node": "dock",
         "assigned_robot_id": "husky1"},
        {"status": "COMPLETED", "primitive_type": "INSPECT_ZONE", "step_key": "look", "target_node": "dock",
         "assigned_robot_id": "jackal1"},
    ]
    trace = build_trace(
        expected="COMPLETED", status="REJECTED", success=False, states=states, tasks=tasks,
        mission={"plan": None}, llm_calls=[],
    )

    assert trace["failure_stage"] == "rule_parse"
    assert trace["rule_rejection"] == "could not parse the mission: no pattern"
    assert trace["failed_tasks"] == [
        {"step_key": "go", "primitive_type": "NAVIGATE_TO", "target_node": "dock", "robot": "husky1"}
    ]
    assert trace["supervisory"] == [{"decision": "ESCALATE", "reason": "robot pinned"}]


def _row(config, scenario, expected, sr, stage, run=1):
    metrics = {
        "SR": sr, "GCR": sr, "DSR": 1.0, "RU": 0.0, "Exe": 1.0, "VCR": 0, "EscR": 0.0, "LLM_Calls": 0,
        "Total_Tokens": 0, "Plan_Latency_ms": 1.0, "Makespan_s": 0.0, "capability_violations": 0,
    }
    return {"config": config, "scenario": scenario, "expected": expected, "status": expected,
            "metrics": metrics, "run": run, "trace": {"failure_stage": stage}}


def test_summary_separates_feasible_success_from_correct_rejection(tmp_path):
    rows = [
        _row("M1", "T1", "COMPLETED", 1.0, "none", run=1),
        _row("M1", "T2", "COMPLETED", 0.0, "validator", run=1),
        _row("M1", "T3", "REJECTED", 1.0, "none", run=1),
        _row("M1", "T1", "COMPLETED", 0.0, "llm_timeout", run=2),
        _row("M1", "T2", "COMPLETED", 0.0, "validator", run=2),
        _row("M1", "T3", "REJECTED", 1.0, "none", run=2),
    ]
    output = tmp_path / "summary.json"
    write_results(output, rows, "sim_mock", None)

    saved = json.loads(output.read_text())
    [summary] = saved["summary"]
    assert summary["SR_feasible"] == 0.25
    assert summary["CRR"] == 1.0
    assert summary["runs"] == 2
    assert summary["SR_std_runs"] == pytest.approx(1 / 6)
    assert saved["failure_stages"] == {"M1": {"none": 3, "llm_timeout": 1, "validator": 2}}
    assert stage_counts(rows) == saved["failure_stages"]["M1"]
    markdown = output.with_suffix(".md").read_text()
    assert "## Failure stages" in markdown
    assert "| M1 | 3 | 1 | 2 |" in markdown
    assert "SR_feasible" in output.with_suffix(".csv").read_text()


T1_03_TERMS = ("99",)


@pytest.mark.parametrize(
    ("attempts", "rule_rejection", "ok"),
    [
        # M0: the regex could not read the sentence -> rejected, but not because bay 99 is unknown
        ([], "could not parse the mission: no LLM configured and the mission text matches no known pattern",
         False),
        # M0: parsed, then the destination did not ground
        ([], "destination 'loading bay 99' is not a known warehouse location", True),
        # LLM: validator named the unknown location
        ([{"stage": "validator", "errors": [
            "Step 'go' target location 'loading bay 99' is not a known node ID or exact label."]}], None, True),
        # LLM: planner declared it infeasible for the right reason
        ([{"stage": "planner_infeasible", "errors": ["Loading bay 99 does not exist."]}], None, True),
        # LLM: every attempt timed out -> REJECTED, but no reason about the mission
        ([{"stage": "llm_request", "exception": "TimeoutError",
           "errors": ["Planner request failed (TimeoutError)."]}], None, False),
        # LLM: unreadable answer on the last attempt, even though an earlier one named bay 99
        ([{"stage": "validator", "errors": ["'loading bay 99' is not a known node ID"]},
          {"stage": "json_parse", "errors": ["Could not read DAG JSON: no JSON object found"]}], None, False),
    ],
)
def test_correct_rejection_needs_the_expected_reason(attempts, rule_rejection, ok):
    assert rejection_reason_ok(T1_03_TERMS, "REJECTED", attempts, rule_rejection) is ok


def test_reason_check_only_applies_to_rejected_missions_with_terms():
    assert rejection_reason_ok(T1_03_TERMS, "COMPLETED", [], None) is None
    assert rejection_reason_ok((), "REJECTED", [], "anything") is None


def test_wrong_reason_is_its_own_failure_stage():
    attempts = [{"stage": "validator", "errors": ["No IDLE or BUSY robot has required capability 'LIFT'."]}]
    assert failure_stage(
        expected="REJECTED", status="REJECTED", success=False, attempts=attempts, tasks=[]
    ) == "wrong_rejection_reason"
    assert failure_stage(
        expected="REJECTED", status="REJECTED", success=False,
        attempts=[{"stage": "llm_request", "exception": "TimeoutError"}], tasks=[],
    ) == "llm_timeout"


def test_success_rate_is_gated_on_the_rejection_reason():
    scenario = next(case for case in SCENARIOS if case.id == "T1_03")
    mission = {"status": "REJECTED", "plan": None, "updated_at": None}
    kwargs = {"calls": 0, "tokens": 0, "proposed": 0, "plan_latency_ms": 1.0}

    assert score(scenario, mission, [], [], **kwargs, rejection_reason_ok=True).SR == 1.0
    assert score(scenario, mission, [], [], **kwargs, rejection_reason_ok=False).SR == 0.0
    assert all(case.rejection_terms for case in SCENARIOS if case.expected == "REJECTED")
