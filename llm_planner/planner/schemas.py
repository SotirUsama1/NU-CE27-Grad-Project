"""JSON output of the Task Manager LLM, validated with Pydantic.

Replaces the free-text CoMuRoS output ("Plan:" / "Independent Tasks:" + multirobot_list /
singlerobot_list, parsed with regex in task_manager.py) with one JSON object.

Mapping to CoMuRoS (deviations to state in the report):
  task_type "sequential"  = CoMuRoS "Plan:"                (steps run one after another, in id order)
  task_type "independent" = CoMuRoS "Independent Tasks:"   (each robot runs its own steps, robots in parallel)
  CoMuRoS also allows a Plan and Independent Tasks in one answer; we leave that out (team decision).
  A mission with a chain plus unrelated work is planned as one sequential chain.
  task_type "infeasible"  = CoMuRoS "Impossible Tasks" rule 6, with the reason in infeasible_reason
  task_type "no_action"   = CoMuRoS "event is IRRELEVANT: ignore it and don't reassign any tasks"
  Coordinated/Team tasks are left out (not used in this project).
  STOP steps are left out: the replanner stops the affected robots in code before dispatching a new plan.

Only checks that need nothing but the JSON itself live here. Checks against the fleet config
(robot exists, has the skill, location exists, payload...) are in planner/config.py: check_plan().
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

TaskType = Literal['independent', 'sequential', 'infeasible', 'no_action']
StepMode = Literal['sequential', 'independent']
Skill = Literal['navigate', 'pick', 'place', 'carry', 'sort']


class Step(BaseModel):
    """One task for one robot. The robot brain turns `task` into function calls."""
    model_config = ConfigDict(extra='forbid')

    id: int = Field(ge=1, description='1, 2, 3... unique in the plan')
    mode: StepMode = Field(description='sequential: waits for the previous sequential step to be COMPLETED; '
                                       'independent: runs in parallel with other robots')
    robot: str = Field(min_length=1, description='robot name from the config')
    task: str = Field(min_length=3, description='what the robot must do, in plain words')
    skills: list[Skill] = Field(min_length=1, description='skills this step needs')
    location: Optional[str] = Field(default=None, description='where the step happens (location name)')
    item: Optional[str] = Field(default=None, description='item handled in this step, if any')
    resume: bool = Field(default=False, description='true if this resumes a task that was IN_PROGRESS '
                                                    'when the event happened (CoMuRoS resume rule)')


class MissionPlan(BaseModel):
    """The whole Task Manager answer for one mission or one replanning event."""
    model_config = ConfigDict(extra='forbid')

    task_type: TaskType
    steps: list[Step] = Field(default_factory=list)
    multirobot_list: list[str] = Field(default_factory=list,
                                       description='robots in sequential steps (CoMuRoS multirobot_list)')
    singlerobot_list: list[str] = Field(default_factory=list,
                                        description='robots in independent steps (CoMuRoS singlerobot_list)')
    infeasible_reason: Optional[str] = Field(default=None, description='required when task_type is infeasible')
    note: Optional[str] = Field(default=None, description='optional, e.g. why a task was reassigned')

    @model_validator(mode='after')
    def _consistent(self) -> 'MissionPlan':
        ids = [s.id for s in self.steps]
        if ids != list(range(1, len(ids) + 1)):
            raise ValueError(f'step ids must be 1..{len(ids)} in order, got {ids}')

        modes = {s.mode for s in self.steps}
        if self.task_type in ('infeasible', 'no_action'):
            if self.steps:
                raise ValueError(f'task_type {self.task_type} must have no steps')
            if self.multirobot_list or self.singlerobot_list:
                raise ValueError(f'task_type {self.task_type} must have empty robot lists')
        else:
            if not self.steps:
                raise ValueError(f'task_type {self.task_type} needs at least one step')
            expected = {'sequential': {'sequential'}, 'independent': {'independent'}}[self.task_type]
            if modes != expected:
                raise ValueError(f'task_type {self.task_type} needs step modes {sorted(expected)}, got {sorted(modes)}')

        if self.task_type == 'infeasible':
            if not (self.infeasible_reason and self.infeasible_reason.strip()):
                raise ValueError('task_type infeasible needs infeasible_reason')
        elif self.infeasible_reason:
            raise ValueError('infeasible_reason is only for task_type infeasible (use note instead)')

        seq_robots = {s.robot for s in self.steps if s.mode == 'sequential'}
        ind_robots = {s.robot for s in self.steps if s.mode == 'independent'}
        if set(self.multirobot_list) != seq_robots:
            raise ValueError(f'multirobot_list {self.multirobot_list} must list the robots of the '
                             f'sequential steps {sorted(seq_robots)}')
        if set(self.singlerobot_list) != ind_robots:
            raise ValueError(f'singlerobot_list {self.singlerobot_list} must list the robots of the '
                             f'independent steps {sorted(ind_robots)}')
        return self


def plan_json_schema() -> dict:
    """JSON Schema of MissionPlan, to put in the prompt or pass to an API's structured-output option."""
    return MissionPlan.model_json_schema()
