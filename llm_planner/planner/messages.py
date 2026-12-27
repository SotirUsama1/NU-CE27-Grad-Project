"""Messages between the Task Manager, dispatcher, robots and the human.

Phase 1 (mock robots): these objects go through asyncio queues in one Python process.
Phase 2 (ROS 2): the same objects, as JSON in std_msgs/String, on the topics below. CoMuRoS also
sends JSON strings on String topics (/robot_states, <robot>_task_status), so this keeps its pattern.

  Robot names = ROS namespaces: husky1, mir1, jackal1 (Feature/Hetro-World).
  Topic                    Direction                Message
  /<robot>/task            dispatcher -> robot      TaskAssignment, StopCommand
  /fleet/status            robots -> dispatcher     StatusUpdate
  /fleet/events            robots, camera -> TM     RobotEvent
  /fleet/heartbeat         robots -> dispatcher     Heartbeat         (1 s, OFFLINE after 3 s, both in SIM time)
  /chat/human              human <-> TM             HumanCommand

Every message has a `msg` field, so parse_message() can tell them apart.
"""
from __future__ import annotations

import time
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .schemas import Skill

TaskStatus = Literal['PENDING', 'IN_PROGRESS', 'COMPLETED', 'INTERRUPTED']
# PENDING      dispatcher only: not sent to the robot yet (waiting for an earlier sequential step)
# IN_PROGRESS  robot accepted the task and is working on it
# COMPLETED    robot finished it                       (CoMuRoS: "TASKS COMPLETE")
# INTERRUPTED  robot could not finish it: Nav2 gave up after its own recoveries, robot stopped,
#              or robot went OFFLINE (set by the dispatcher on heartbeat timeout)

# Heartbeat timing, decided from the Gazebo test on 2026-11-30 (3 robots driving, 10 min, RTF 0.30):
# all gaps were 1.000 s in SIM time, but 3.3-3.6 s in wall time. So every heartbeat time is SIM time
# (use_sim_time / Heartbeat.stamp from /clock). Rule: timeout = max(3 s, 2 x max gap) = 3 s sim time
# (about 10 s wall time at RTF 0.3).
# Caveat: if Gazebo freezes, sim time stops and no robot ever times out. The dispatcher must also
# watch /clock and report "simulation stalled" (not "robot offline") if it stops for 10 s wall time.
HEARTBEAT_CLOCK = 'sim'
HEARTBEAT_PERIOD_S = 1.0
HEARTBEAT_TIMEOUT_S = 3.0
SIM_STALL_WALL_S = 10.0


def now() -> float:
    return time.time()


class _Msg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    stamp: float = Field(default_factory=now, description='seconds (time.time(), or sim time in phase 2)')


class Pose2D(BaseModel):
    model_config = ConfigDict(extra='forbid')
    x: float
    y: float
    yaw: float = 0.0


class TaskAssignment(_Msg):
    """One plan step sent to one robot."""
    msg: Literal['task'] = 'task'
    plan_id: str
    step_id: int
    robot: str
    task: str
    skills: list[Skill]
    location: Optional[str] = None
    item: Optional[str] = None
    resume: bool = False


class StopCommand(_Msg):
    """Stop now and drop the current task (replanner, before a new plan)."""
    msg: Literal['stop'] = 'stop'
    robot: str
    reason: str = ''


class StatusUpdate(_Msg):
    """Task status from a robot."""
    msg: Literal['status'] = 'status'
    robot: str
    plan_id: str
    step_id: int
    status: TaskStatus
    detail: str = ''


EventKind = Literal[
    # What Nav2 Humble + our go_to.py can really report (measured on devvv, 2026-11-21).
    # Nav2 Humble results carry NO error code; the reason is only a log line on /rosout,
    # which the robot wrapper copies into `text` (e.g. "Planning algorithm GridBased failed to
    # generate a valid path to (19.90, 25.70)").
    'recovery_started',  # spin / backup / wait action goal EXECUTING (/<ns>/{spin,backup,wait}/_action/status)
    'nav_recovered',     # goal SUCCEEDED after feedback.number_of_recoveries > 0 (scenario 5A): never replan
    'nav_failed',        # goal ABORTED (GoalStatus 6); the robot also sends INTERRUPTED
    'no_path',           # planner found no path: ComputePathToPose ABORTED / 'failed to generate a valid path' (5B)
    'stalled',           # go_to.py STALLED or STUCK: no 0.15 m / 0.15 rad of movement for 25 s
    'contact',           # bumper contact (/<ns>/contacts/<part>/bumper_states), e.g. touched rack_A4_1::post_0_1
    'obstacle_seen',     # camera or scripted event: something new in the way
    'person_seen',
    'item_problem',      # item missing, dropped, too heavy...
    'robot_offline',     # made by the dispatcher on heartbeat timeout (scenario 5C)
    'other',
]


# go_to.py result status -> our task status (go_to_statuses measured on devvv, 2026-11-21)
GO_TO_STATUS: dict[str, TaskStatus] = {
    'SUCCEEDED': 'COMPLETED',
    'ABORTED': 'INTERRUPTED', 'TIMEOUT': 'INTERRUPTED', 'CANCELED': 'INTERRUPTED',
    'STALLED': 'INTERRUPTED', 'STUCK': 'INTERRUPTED', 'NAV2_DOWN': 'INTERRUPTED',
    'INVALID_GOAL': 'INTERRUPTED', 'UNKNOWN_PLACE': 'INTERRUPTED', 'UNKNOWN': 'INTERRUPTED',
}


class RobotEvent(_Msg):
    """Something happened that the Task Manager may need to know about."""
    msg: Literal['event'] = 'event'
    source: Literal['robot', 'camera', 'system']
    robot: Optional[str] = None
    kind: EventKind
    text: str
    location: Optional[str] = None
    relevant: Optional[bool] = Field(default=None, description='set by the relevance filter; None = not checked yet')


class Heartbeat(_Msg):
    """Periodic 'I am alive' + where I am.
    Pose: from TF map->base_link on /<ns>/tf, NOT /<ns>/amcl_pose (that one is only published after a
    0.10 m / 0.10 rad move, so it is silent while the robot stands still). No battery in the simulation."""
    msg: Literal['heartbeat'] = 'heartbeat'
    robot: str
    pose: Optional[Pose2D] = None
    location: Optional[str] = Field(default=None, description='nearest named location, if within 1 m')
    carrying: list[str] = Field(default_factory=list)
    mobility_state: Literal['idle', 'moving', 'fixed', 'stopped'] = 'idle'
    battery_pct: Optional[float] = Field(default=None, description='always None in simulation (no battery sensor)')


class HumanCommand(_Msg):
    """A chat line from the human: a new mission, a change ('take it to the dock instead'), or 'done'."""
    msg: Literal['human'] = 'human'
    text: str
    sender: str = 'human'


Message = Annotated[Union[TaskAssignment, StopCommand, StatusUpdate, RobotEvent, Heartbeat, HumanCommand],
                    Field(discriminator='msg')]
_adapter = TypeAdapter(Message)


def parse_message(raw: str | bytes | dict):
    """JSON string (e.g. std_msgs/String.data) or dict -> the right message object."""
    if isinstance(raw, dict):
        return _adapter.validate_python(raw)
    return _adapter.validate_json(raw)


# ---- Robot brain output (step 4): a list of predefined function calls, never Python code ----

class FunctionCall(BaseModel):
    model_config = ConfigDict(extra='forbid')
    fn: str
    args: dict[str, str] = Field(default_factory=dict)


class RobotProgram(BaseModel):
    """What a robot brain returns for one TaskAssignment, e.g.
    {"calls": [{"fn": "navigate_to", "args": {"location": "pick_C2_0"}},
               {"fn": "pick", "args": {"item": "box_C_012"}}]}
    Checked against the robot's function list in planner/config.py: check_program().
    """
    model_config = ConfigDict(extra='forbid')
    calls: list[FunctionCall] = Field(min_length=1)
