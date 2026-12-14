"""What a REPLAN keeps and what it plans again (planner.py), per affinity group of the mission's tasks.

A group with a CLAIMED step is in progress on a robot and is kept. Any other group with a PENDING step, or the
failed step, is planned again: its PENDING steps are canceled. A cargo group with more completed loads than
unloads is a box its robot holds now.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from helpers.box_catalog import box_catalog
from stores.agents.prompts.supervisory import REPLAN_NOTE

ENDS = ("_go", "_load", "_unload", "_check")  # the step keys compact/expand.py writes
LOAD, UNLOAD, CHECK = "WAIT_FOR_LOAD", "WAIT_FOR_UNLOAD", "INSPECT_ZONE"


@dataclass
class Work:
    """cancel: PENDING keys planned again. held: box -> its completed load key. delivered: box -> where it is.
    busy: box or place -> the robot on it now. todo: the work planned again, one line each."""

    cancel: list[str] = field(default_factory=list)
    held: dict[str, str] = field(default_factory=dict)
    delivered: dict[str, str] = field(default_factory=dict)
    inspected: list[str] = field(default_factory=list)
    busy: dict[str, str] = field(default_factory=dict)
    todo: list[str] = field(default_factory=list)


def is_compact(tasks: list[dict]) -> bool:
    """A mission the compact planner wrote: the only kind a REPLAN plans again."""
    return bool(tasks) and all(row["step_key"].endswith(ENDS) for row in tasks)


def place(node: str) -> str:
    """A node as a compact plan names a place: a box spot is "slot:<box>"."""
    return f"slot:{node}" if node in box_catalog() else node


def split_work(tasks: list[dict], failure: dict) -> Work:
    groups: dict[str, list[dict]] = {}
    for row in tasks:
        groups.setdefault(row["affinity_group"], []).append(row)
    work = Work()
    for group, rows in groups.items():
        box = group.removeprefix("cargo_") if group.startswith("cargo_") else None
        done = [row for row in rows if row["status"] == "COMPLETED"]
        left = [r for r in rows if r["status"] == "PENDING" or r["id"] == failure.get("task_id")]
        claimed = [row for row in rows if row["status"] == "CLAIMED"]
        if claimed:
            work.busy[box or claimed[0]["target_node"]] = claimed[0]["assigned_robot_id"]
            continue
        if not left:
            unloads = [row for row in done if row["primitive_type"] == UNLOAD]
            checks = [row for row in done if row["primitive_type"] == CHECK]
            if box and unloads:
                work.delivered[box] = unloads[-1]["target_node"]
            work.inspected += [row["target_node"] for row in checks]
            continue
        work.cancel += [row["step_key"] for row in left if row["status"] == "PENDING"]
        if box is None:
            work.todo.append(f"INSPECT {place(left[-1]['target_node'])}")
            continue
        loads = [row for row in done if row["primitive_type"] == LOAD]
        holder = ""
        if len(loads) > sum(row["primitive_type"] == UNLOAD for row in done):
            work.held[box] = loads[-1]["step_key"]
            holder = f" (held by {loads[-1]['assigned_robot_id']})"
        unload = next((r for r in reversed(left) if r["primitive_type"] == UNLOAD), left[-1])
        work.todo.append(f"{box}{holder} to {place(unload['target_node'])}")
    return work


def replan_note(work: Work, failure: dict) -> str:
    recovery = (failure.get("values") or {}).get("recovery") or {}
    unstick = (
        f"unstick {'worked' if recovery.get('success') else 'failed'}: {recovery.get('detail')}"
        if recovery.get("ran")
        else "unstick did not run"
    )
    failed = (
        f"{failure.get('robot_id')} step {failure.get('step_key')} to {failure.get('node_id')}: "
        f"{failure.get('reason')}; {unstick}"
    )

    def show(items) -> str:
        return ", ".join(items) or "(none)"

    return REPLAN_NOTE.format(
        failure=failed,
        done=show(
            [f"{box} at {node}" for box, node in work.delivered.items()]
            + [f"{node} inspected" for node in work.inspected]
        ),
        held=show(work.held),
        busy=show(f"{what} ({robot})" for what, robot in work.busy.items()),
        todo=show(work.todo),
    )
