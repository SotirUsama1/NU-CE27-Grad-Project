"""Exercise benchmark ablations against real stores and the mock Nav2 socket."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_dag_recovery import divert, dock_rule, inspect, patch, transport
from test_stress_failures import BACKEND
from test_stress_failures import services as postgres_redis_services

from benchmarks.run_benchmark import write_results
from benchmarks.runtime import run_case
from benchmarks.scenarios import SCENARIOS
from helpers.config import get_settings
from stores.topo import TopoGraphStore
from stores.topo.path_reservations import PathReservations

services = postgres_redis_services
SCENARIO_BY_ID = {case.id: case for case in SCENARIOS}


@pytest.fixture(scope="module")
def warehouse():
    topo = TopoGraphStore(str(BACKEND / "data/topo_graph.json")).ensure_loaded()
    return topo, PathReservations(topo)


class ScriptedLLM:
    def __init__(self, *plans):
        self.plans = iter(plans)
        self.prompts = []

    async def ainvoke(self, messages):
        self.prompts.append(messages)
        return SimpleNamespace(
            content=json.dumps(next(self.plans)), usage_metadata={"total_tokens": 20}
        )


@pytest.mark.asyncio
async def test_rule_baseline_runs_all_twelve_scenarios(services, warehouse, monkeypatch, tmp_path):
    db, redis = services
    topo, reservations = warehouse
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0.02)
    assert len(SCENARIOS) == 12
    for scenario in SCENARIOS:
        nodes = [
            goal.node
            for goal in scenario.goals + tuple(g for pair in scenario.dependencies for g in pair)
        ]
        if scenario.fault:
            nodes.append(scenario.fault.node)
        assert all(node in topo.nodes for node in nodes if node)
    rows = [
        await run_case(db, redis, topo, scenario, "M0_RULE_BASED", reservations=reservations)
        for scenario in SCENARIOS
    ]
    assert [row["metrics"]["SR"] for row in rows[:3]] == [1.0, 1.0, 0.0]
    assert all(row["status"] == "REJECTED" for row in rows[2:])
    # T1_03 and T4_03 are rejected, but only because the regex cannot read them: not correct rejections
    assert [row["scenario"] for row in rows if row["metrics"]["SR"]] == ["T1_01", "T1_02"]
    for row in (rows[2], rows[-1]):
        assert row["trace"]["failure_stage"] == "rule_parse"
        assert row["trace"]["rejection_reason_ok"] is False
    assert all(not row["metrics"]["LLM_Calls"] for row in rows)
    output = tmp_path / "summary.json"
    write_results(output, rows, "sim_mock", None)
    assert len(json.loads(output.read_text())["results"]) == 12
    assert "M0_RULE_BASED" in output.with_suffix(".md").read_text()
    assert "Makespan_s" in output.with_suffix(".csv").read_text()


@pytest.mark.asyncio
@pytest.mark.parametrize("full", [False, True])
async def test_scripted_model_pipeline_and_metrics(services, warehouse, monkeypatch, full):
    db, redis = services
    topo, reservations = warehouse
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0.02)
    plan = {
        "mission_summary": "Inspect and deliver",
        "steps": inspect("dock") + transport("box_a_037", "dock", checks=["check_dock"]),
    }
    malformed = deepcopy(plan)
    malformed["steps"][0]["target_node"] = "dock 99"
    llm = ScriptedLLM(malformed, plan) if full else ScriptedLLM(plan)
    result = await run_case(
        db,
        redis,
        topo,
        SCENARIO_BY_ID["T2_01"],
        "M2_CYBERSCAPE_FULL" if full else "M1_LLM_OPEN_LOOP",
        llm=llm,
        reservations=reservations,
        fleet_specs=False,  # Track B fleet: the scripted cargo steps need 18 kg
        box_facts=False,  # the last assert is about retrieval; C5 box facts would name the box too
    )
    metrics = result["metrics"]
    assert result["status"] == "COMPLETED"
    assert metrics["SR"] == metrics["GCR"] == metrics["DSR"] == 1
    assert metrics["VCR"] == int(full)
    assert metrics["LLM_Calls"] == 1 + int(full)
    assert metrics["Total_Tokens"] == metrics["LLM_Calls"] * 20
    assert metrics["Exe"] == (0.5 if full else 1.0)
    assert 0 < metrics["RU"] <= 1
    assert metrics["Makespan_s"] > 0 and metrics["Plan_Latency_ms"] > 0
    assert ("box_a_037" in llm.prompts[0][0][1]) == full


@pytest.mark.asyncio
async def test_scripted_model_recovers_fault_in_mock_nav2_pipeline(
    services, warehouse, monkeypatch
):
    db, redis = services
    topo, reservations = warehouse
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0.02)
    item = "box_c_012"
    plan = {
        "mission_summary": "Deliver with contingency",
        "steps": transport(item, "dock"),
        "contingency_rules": [dock_rule("UNREACHABLE")],
    }
    llm = ScriptedLLM(plan, patch(["unload"], divert(item, ["load"])))
    result = await run_case(
        db,
        redis,
        topo,
        SCENARIO_BY_ID["T3_02"],
        "M2_CYBERSCAPE_FULL",
        llm=llm,
        reservations=reservations,
        fleet_specs=False,  # Track B fleet: the scripted cargo steps need 18 kg
    )
    assert result["status"] == "COMPLETED"
    assert result["metrics"]["SR"] == 1
    assert result["metrics"]["EscR"] == 0
    assert result["metrics"]["LLM_Calls"] == 2


@pytest.mark.asyncio
async def test_real_fleet_rejects_cargo_heavier_than_any_arm(services, warehouse, monkeypatch):
    """With data/fleet_specs.json (arms lift 10, 5 and 3 kg), an 18 kg cargo plan cannot be assigned."""
    db, redis = services
    topo, reservations = warehouse
    monkeypatch.setattr(get_settings(), "LOAD_UNLOAD_DELAY_S", 0.02)
    plan = {
        "mission_summary": "Inspect and deliver",
        "steps": inspect("dock") + transport("box_a_037", "dock", checks=["check_dock"]),
    }
    result = await run_case(
        db, redis, topo, SCENARIO_BY_ID["T2_01"], "M1_LLM_OPEN_LOOP",
        llm=ScriptedLLM(plan), reservations=reservations,
    )

    assert result["status"] == "REJECTED"
    assert result["trace"]["failure_stage"] == "validator"
    [attempt] = result["trace"]["validator_attempts"]
    assert any("18" in error for error in attempt["errors"]), attempt["errors"]
