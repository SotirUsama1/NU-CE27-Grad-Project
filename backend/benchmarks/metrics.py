"""Score task and mission records against ground-truth warehouse predicates."""

from collections import Counter
from dataclasses import asdict, dataclass
from statistics import mean, pstdev

from helpers.box_catalog import box_requirements, group_boxes
from stores.agents.interpretation import TaskRequirements, normalize_location_name
from stores.agents.robot_match import robot_meets_requirements

from .scenarios import Goal, Scenario


@dataclass(frozen=True)
class Metrics:
    SR: float
    GCR: float
    DSR: float
    RU: float
    Exe: float
    VCR: int
    EscR: float
    LLM_Calls: int
    Total_Tokens: int
    Plan_Latency_ms: float
    Makespan_s: float
    capability_violations: int


def _matching(goal: Goal, tasks: list[dict], fleet: dict[str, dict]) -> list[dict]:
    matches = []
    for task in tasks:
        robot = fleet.get(task.get("assigned_robot_id") or "", {})
        params = task.get("params") or {}
        if (
            task["primitive_type"] == goal.primitive
            and task["target_node"] == goal.node
            and (goal.robot_type is None or robot.get("robot_type") == goal.robot_type)
            and (goal.robot_id is None or robot.get("id") == goal.robot_id)
            and (
                goal.item is None
                or (
                    params.get("cargo_verified") is True
                    and normalize_location_name(params.get("item"))
                    == normalize_location_name(goal.item)
                )
            )
            and (goal.primitive != "INSPECT_ZONE" or params.get("inspection_result") == "CLEAR")
        ):
            matches.append(task)
    return matches


def _goal_met(goal: Goal, tasks: list[dict], fleet: dict[str, dict], history: list[dict]) -> bool:
    if goal.primitive == "PATCH_DAG":
        return any(event.get("decision") == "PATCH_DAG" for event in history)
    if goal.primitive == "BLOCKED_INSPECTION":
        return any(
            event.get("node_id") == goal.node
            and event.get("robot_id") == goal.robot_id
            and (event.get("values") or {}).get("inspection_result") == "BLOCKED"
            for event in history
        )
    if goal.primitive == "MAINTENANCE":
        return fleet.get(goal.robot_id or "", {}).get("status") == "MAINTENANCE"
    if goal.primitive == "AVOID":
        return not any(task["target_node"] == goal.node and task["claimed_at"] for task in tasks)
    return any(task["status"] == "COMPLETED" for task in _matching(goal, tasks, fleet))


def _before(left: Goal, right: Goal, tasks: list[dict], fleet: dict[str, dict]) -> bool:
    starts = [row["claimed_at"] for row in _matching(right, tasks, fleet) if row["claimed_at"]]
    return bool(starts) and any(
        row["status"] == "COMPLETED" and row["completed_at"] and row["completed_at"] <= min(starts)
        for row in _matching(left, tasks, fleet)
    )


def _utilization(tasks: list[dict], fleet: dict[str, dict], expected: int) -> float:
    events = [
        (instant, change, task["assigned_robot_id"])
        for task in tasks
        if task["claimed_at"] and task["completed_at"] and task["completed_at"] > task["claimed_at"]
        for instant, change in ((task["claimed_at"], 1), (task["completed_at"], -1))
    ]
    active: Counter[str] = Counter()
    best = 0
    for _, change, robot_id in sorted(events):
        active[robot_id] += change
        running = [key for key, count in active.items() if count > 0]
        types = {fleet[robot]["robot_type"] for robot in running}
        if running:
            best = max(best, len(running) if len(types) >= 2 else 1)
    return min(1.0, best / expected)


def _task_group(row: dict) -> tuple[str, ...] | None:
    """The cargo group of a stored task: its affinity group, its DAG step, or the rule-path chain."""
    if row.get("affinity_group") is not None:
        return ("group", row["affinity_group"])
    if row.get("step_key") is not None:
        return ("step", row["step_key"])
    return None if row["primitive_type"] == "REPORT_STATUS" else ("chain",)


def _eligible(row: dict, robot: dict, boxes: dict) -> bool:
    """The stored requirements and, independently, those of the boxes the task's group loads (C2b)."""
    capability = row.get("required_capability") or (
        "INSPECT" if row["primitive_type"] == "INSPECT_ZONE" else None
    )
    stored = TaskRequirements.model_validate(row.get("params") or {})
    loaded = boxes.get(_task_group(row))
    return robot_meets_requirements(robot, capability, stored) and (
        not loaded
        or robot_meets_requirements(
            robot, capability, TaskRequirements.model_validate(box_requirements(loaded))
        )
    )


def score(
    scenario: Scenario,
    mission: dict,
    tasks: list[dict],
    robots: list[dict],
    *,
    calls: int,
    tokens: int,
    proposed: int,
    plan_latency_ms: float,
    rejection_reason_ok: bool | None = None,
) -> Metrics:
    fleet = {robot["id"]: robot for robot in robots}
    plan = mission.get("plan") or {}
    history = plan.get("supervisory_history", [])
    status = mission["status"]
    boxes = group_boxes(tasks, _task_group)
    eligible = [
        row
        for row in tasks
        if row["assigned_robot_id"] in fleet
        and _eligible(row, fleet[row["assigned_robot_id"]], boxes)
    ]
    violations = sum(bool(row["assigned_robot_id"]) for row in tasks) - len(eligible)
    gcr = (
        mean(_goal_met(goal, tasks, fleet, history) for goal in scenario.goals)
        if scenario.goals
        else float(not tasks)
    )
    dsr = (
        mean(_before(left, right, tasks, fleet) for left, right in scenario.dependencies)
        if scenario.dependencies
        else 1.0
    )
    starts = [row["claimed_at"] for row in tasks if row["claimed_at"]]
    ends = [row["completed_at"] for row in tasks if row["completed_at"]]
    if starts and status in ("ESCALATED", "CANCELED"):
        ends.append(mission["updated_at"])
    makespan = max(0.0, (max(ends) - min(starts)).total_seconds()) if starts and ends else 0.0
    planned_count = len(plan.get("steps", [])) if calls else len(tasks)
    return Metrics(
        SR=float(
            gcr == 1
            and dsr == 1
            and status == scenario.expected
            and not violations
            and rejection_reason_ok is not False
        ),
        GCR=float(gcr),
        DSR=float(dsr),
        RU=_utilization(eligible, fleet, scenario.parallel_robots),
        Exe=min(1.0, planned_count / proposed)
        if proposed
        else float(bool(tasks) or status == "REJECTED"),
        VCR=int(bool(planned_count and plan.get("validation_stats", {}).get("retries"))),
        EscR=float(scenario.expected == "COMPLETED" and status == "ESCALATED"),
        LLM_Calls=calls,
        Total_Tokens=tokens,
        Plan_Latency_ms=plan_latency_ms,
        Makespan_s=makespan,
        capability_violations=violations,
    )


def aggregate(rows: list[dict]) -> list[dict]:
    table = []
    for config in dict.fromkeys(row["config"] for row in rows):
        cases = [row for row in rows if row["config"] == config]
        feasible = [row for row in cases if row["expected"] == "COMPLETED"]
        metrics = {
            key: mean(row["metrics"][key] for row in cases)
            for key in cases[0]["metrics"]
            if key not in ("VCR", "EscR")
        }
        metrics["VCR"] = sum(row["metrics"]["VCR"] for row in cases)
        metrics["EscR"] = mean(row["metrics"]["EscR"] for row in feasible) if feasible else 0.0
        infeasible = [row for row in cases if row["expected"] == "REJECTED"]
        per_run = [
            mean(row["metrics"]["SR"] for row in cases if row.get("run", 1) == run)
            for run in sorted({row.get("run", 1) for row in cases})
        ]
        table.append(
            {
                "config": config,
                "cases": len(cases),
                **metrics,
                # success on missions that should run; of those that should not: rejected at all (RejR),
                # and rejected for the right reason (CRR, SR is gated on the reason)
                "SR_feasible": mean(row["metrics"]["SR"] for row in feasible) if feasible else 0.0,
                "RejR": mean(row["status"] == "REJECTED" for row in infeasible) if infeasible else 0.0,
                "CRR": mean(row["metrics"]["SR"] for row in infeasible) if infeasible else 0.0,
                "SR_std_runs": pstdev(per_run) if len(per_run) > 1 else 0.0,
                "runs": len(per_run),
            }
        )
    return table


SUMMARY_NAMES = ("SR_feasible", "RejR", "CRR", "SR_std_runs", "runs")


METRIC_NAMES = tuple(Metrics.__dataclass_fields__)


def as_metrics(values: Metrics) -> dict:
    return asdict(values)
