"""Robot brain: one plan step -> a list of predefined function calls (RobotProgram).

Step 5 uses the rule-based brain below (no LLM, no tokens). Step 6 adds an LLM brain that must give
the same kind of output; both are checked with planner/config.py check_program, and nothing is ever
run with exec().

Rules (one place per step, see check_plan):
    navigate or carry in skills, with a location  -> navigate_to(location)
    pick                                          -> pick(item)
    place                                         -> place(item)
"""
from __future__ import annotations

from .config import FleetConfig, check_program
from .messages import RobotProgram, TaskAssignment


class BrainError(ValueError):
    pass


def rule_program(task: TaskAssignment, fleet: FleetConfig) -> RobotProgram:
    calls = []
    skills = set(task.skills)
    if skills & {'navigate', 'carry'} and task.location:
        calls.append({'fn': 'navigate_to', 'args': {'location': task.location}})
    if 'pick' in skills:
        calls.append({'fn': 'pick', 'args': {'item': task.item}})
    if 'place' in skills:
        calls.append({'fn': 'place', 'args': {'item': task.item}})
    if not calls:
        raise BrainError(f'step {task.step_id}: nothing to do for skills {sorted(skills)}')
    program = RobotProgram(calls=calls)
    errors = check_program(program, task.robot, fleet)
    if errors:
        raise BrainError('; '.join(errors))
    return program
