"""Task Manager prompt = static part (system message) + dynamic part (user message).

Static part: the same for every call with the same fleet. Built from the CoMuRoS prompt
(github.com/CoMuRoS/CoMuRoS, chatty/chatty/task_manager.py, build_system_prompt, commit 507eede),
with these changes (state them in the report):
  - Coordinated / team tasks and Mixed tasks removed (team decision).
  - STOP steps removed: the replanner stops the affected robots in code before a new plan.
  - Free-text output ("Plan:" / "Independent Tasks:") replaced by one JSON object (planner/schemas.py).
  - "Ask the user for help" removed: no human in the fleet (team decision). Infeasible instead.
  - "Think step by step" kept as an instruction, but no written reasoning in the answer (team decision).
  - Live status and chat history moved out of the system prompt into the dynamic part.
Each rule below has a comment [C<n>] = from CoMuRoS prompt section n, or [ours].

Dynamic part: rebuilt on every call from a Snapshot (time, robot states, task table, events,
chat history, places, items, and the message that triggered the call).
"""
from __future__ import annotations

import json
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from .config import FleetConfig

# ---------------------------------------------------------------------------------------------
# Static part
# ---------------------------------------------------------------------------------------------

ROLE = (
    "You are a Task Manager AI for a team of warehouse robots. Your job is to ensure that all assigned "
    "valid tasks are completed efficiently by distributing work among the robots based on their "
    "capabilities."
)  # [C header]

PLANNING_RULES = [
    # [C output format, first paragraph]
    "Before answering, think step by step: imagine all the real-world actions the task needs, understand "
    "what the user wants and the current scene, and check which robots and skills are needed. Only then "
    "choose the task type. Do not write this thinking in the answer.",
    # [C1, C7]
    "Use task_type \"independent\" whenever the work can be done in parallel by different robots. Use "
    "\"sequential\" ONLY if the user asks for an order or if a step really depends on another step being "
    "finished first (for example, a robot cannot pick a box before another robot has put it down). Sequential "
    "plans are slower, so prefer independent when possible.",
    # [ours] (no mixed)
    "If a mission has a dependent chain and also unrelated work, put all of it in one sequential plan.",
    # [C1]
    "Each step of a sequential plan must make all preconditions of the next steps true. Do not skip steps "
    "a robot needs: a robot must be at a place before it acts there. Take care of feasibility and safety "
    "when choosing the order.",
    # [ours] (one robot per step, needed by the dispatcher)
    "Each step is for exactly one robot. In an independent plan, a robot may have several steps; they run "
    "in order for that robot, and different robots run in parallel.",
    # [C2]
    "Never break a robot's morphology: payload, which shelf level its arm reaches, carry distance, size. "
    "Use only the skills listed for each robot.",
    # [ours] (first real runs, 2026-12-01: the first answer gave a pick the robot cannot do, 3 of 3 times)
    "Before you give a robot a pick step, check it against the Items list and the robot's morphology: the "
    "box's mass against the payload, whether it is an easy shelf box for that robot's shelf level, whether "
    "it is a tall box, and (for jackal1) whether the trip with the box is at most 45 m.",
    # [ours] (one place per step, needed by the dispatcher)
    "Each step happens at ONE place, given in \"location\". A pick step is at the box's pick place "
    "(\"pick it at place ...\" in the Items list). To move a box elsewhere, use a separate step at the "
    "destination (skills navigate, carry, and place if it is put down there). Never pick and place in one step.",
    # [ours] (place = floor, warehouse_gripper pick.py)
    "Robots cannot hand a box directly to each other. For a handoff: robot A puts the box down at a drop "
    "place, station or dock (that place becomes the box's pick place), robot A then moves away (for example to its home), and "
    "only then robot B goes to that place and picks the box. This is a sequential plan.",
    # [C6]
    "If a task is beyond a robot's payload, reach or other limits, give it to another robot that can do it "
    "and say so in \"note\". If no robot can do it, answer task_type \"infeasible\" and state clearly in "
    "\"infeasible_reason\" which limit makes it impossible.",
    # [ours]
    "Use only robot, place and item names that appear in this prompt. Never invent names. A robot that is "
    "offline cannot be given steps.",
    # [C general conversation line]
    "If the message is not a request for robot work (for example a greeting or a question), answer "
    "task_type \"no_action\" and put a short reply in \"note\".",
]

REPLANNING_RULES = [
    # [C0]
    "An event is RELEVANT if it directly affects or changes the state of a robot, object, place or "
    "condition used by an active or pending task. Events can come from robots, cameras or the system.",
    # [C0b]
    "If the event is IRRELEVANT, answer task_type \"no_action\" and do not reassign anything; the robots "
    "keep their current tasks.",
    # [C0b]
    "If the event is RELEVANT, give a new plan for ALL the remaining work, so that every task is finished "
    "in the end, including the tasks that were in progress before the event. If a robot failed, let other "
    "robots help based on their capabilities.",
    # [ours] (replaces the CoMuRoS STOP rules)
    "Do not add STOP steps. All robots in the task table have already been stopped before you are called.",
    # [C0b, C1 resume rules]
    "Base the new plan strictly on the CURRENT TASK TABLE, not on the chat history:\n"
    "    - COMPLETED: never give this task again (unless the human explicitly asks).\n"
    "    - IN_PROGRESS: the robot was stopped in the middle. Its task MUST be resumed: give it again with "
    "\"resume\": true, before any new tasks for that robot, unless the event makes it impossible.\n"
    "    - INTERRUPTED: the robot could not finish it (its task failed). Give the task again, to the same "
    "robot if it can still do it, otherwise to another capable robot. Always with \"resume\": false, even "
    "for the same robot and the same task (explain in \"note\").\n"
    "    - PENDING: not started yet. It still has to be done; include it in the new plan.",
    # [C1]
    "\"resume\": true only for tasks that were IN_PROGRESS at the time of the event. Never for COMPLETED "
        "or INTERRUPTED tasks. Do not assume a robot is idle because its last task is COMPLETED; check the robot "
    "states.",
    # [ours] (S6 run 3: a cancel command dropped another robot's delivery)
    "A human command changes only the work it talks about. Keep every other task, and never leave a robot "
    "holding a box at the end of the plan: it must put the box down at a drop place, station or dock.",
    # [ours] (Gazebo 2026-12-18: the same robot got the same unreachable place 4 times)
    "If an event says a robot failed several times at a place, never give that robot a step at that place "
    "again: give the work to another capable robot (an idle one first), or answer infeasible.",
]

OUTPUT_FORMAT = """Answer with ONE JSON object and nothing else (no text before or after, no markdown):
{
  "task_type": "independent" | "sequential" | "infeasible" | "no_action",
  "steps": [
    {"id": 1, "mode": "independent" | "sequential", "robot": "<robot name>",
     "task": "<what the robot must do, in plain words, with the place and item names>",
     "skills": [<one or more of "navigate", "pick", "place", "carry", "sort">],
     "location": "<place name where the step happens, or null>",
     "item": "<item name handled in this step, or null>",
     "resume": false}
  ],
  "multirobot_list": [<robots that have steps in a sequential plan>],
  "singlerobot_list": [<robots that have steps in an independent plan>],
  "infeasible_reason": null,
  "note": null
}
Rules for the JSON:
- Step ids are 1, 2, 3... in order. In a sequential plan this is the execution order.
- Every step's "mode" equals the task_type ("independent" or "sequential").
- "multirobot_list" lists exactly the robots of a sequential plan; "singlerobot_list" exactly the robots of an independent plan; the other list is [].
- "skills" lists every skill the step needs: moving to a place needs "navigate", taking a box needs "pick", putting it down on the floor needs "place", moving while holding a box needs "carry".
- "infeasible" and "no_action": "steps" is [], both lists are [], and for "infeasible" give "infeasible_reason".
- "infeasible_reason" is null for every other task_type. Use "note" for short remarks (e.g. why a task was reassigned)."""

# Example sets (step 4 experiment, 2026-12-08). Select with config/llm.json "prompt_examples" or plan.py --examples.
# v1: the examples of every run up to 2026-12-08. Its second example carries item_Y without picking or
#     placing it, which check_plan now rejects.
# v2: v1 corrected (pick, then carry and place at the destination), plus a handoff example with the
#     "move away" step that S2's first answers kept leaving out (3 of 3 times on Groq, 2026-12-08).
EXAMPLES_V1 = """Examples (placeholder names; use the real names from this prompt):
Independent, two robots in parallel:
{"task_type": "independent", "steps": [
  {"id": 1, "mode": "independent", "robot": "robot_A", "task": "Go to place_P and pick item_X.", "skills": ["navigate", "pick"], "location": "place_P", "item": "item_X", "resume": false},
  {"id": 2, "mode": "independent", "robot": "robot_B", "task": "Carry item_Y to place_Q.", "skills": ["navigate", "carry"], "location": "place_Q", "item": "item_Y", "resume": false}],
 "multirobot_list": [], "singlerobot_list": ["robot_A", "robot_B"], "infeasible_reason": null, "note": null}
Infeasible:
{"task_type": "infeasible", "steps": [], "multirobot_list": [], "singlerobot_list": [],
 "infeasible_reason": "item_Z weighs 30 kg; the robots that can pick have a 16 kg payload.", "note": null}"""

EXAMPLES_V2 = """Examples (placeholder names; use the real names from this prompt):
Independent, two robots in parallel, each picks a box and puts it down at its destination:
{"task_type": "independent", "steps": [
  {"id": 1, "mode": "independent", "robot": "robot_A", "task": "Go to pick_place_X and pick item_X.", "skills": ["navigate", "pick"], "location": "pick_place_X", "item": "item_X", "resume": false},
  {"id": 2, "mode": "independent", "robot": "robot_A", "task": "Carry item_X to station_S and put it down.", "skills": ["navigate", "carry", "place"], "location": "station_S", "item": "item_X", "resume": false},
  {"id": 3, "mode": "independent", "robot": "robot_B", "task": "Go to pick_place_Y and pick item_Y.", "skills": ["navigate", "pick"], "location": "pick_place_Y", "item": "item_Y", "resume": false},
  {"id": 4, "mode": "independent", "robot": "robot_B", "task": "Carry item_Y to dock_D and put it down.", "skills": ["navigate", "carry", "place"], "location": "dock_D", "item": "item_Y", "resume": false}],
 "multirobot_list": [], "singlerobot_list": ["robot_A", "robot_B"], "infeasible_reason": null, "note": null}
Sequential handoff: robot_A can pick item_W but cannot carry it all the way; it puts it down at a drop place and MOVES AWAY before robot_B comes:
{"task_type": "sequential", "steps": [
  {"id": 1, "mode": "sequential", "robot": "robot_A", "task": "Go to pick_place_W and pick item_W.", "skills": ["navigate", "pick"], "location": "pick_place_W", "item": "item_W", "resume": false},
  {"id": 2, "mode": "sequential", "robot": "robot_A", "task": "Carry item_W to drop_place_1 and put it down.", "skills": ["navigate", "carry", "place"], "location": "drop_place_1", "item": "item_W", "resume": false},
  {"id": 3, "mode": "sequential", "robot": "robot_A", "task": "Move away to home_robot_A so robot_B can reach the box.", "skills": ["navigate"], "location": "home_robot_A", "item": null, "resume": false},
  {"id": 4, "mode": "sequential", "robot": "robot_B", "task": "Go to drop_place_1 and pick item_W from the floor.", "skills": ["navigate", "pick"], "location": "drop_place_1", "item": "item_W", "resume": false},
  {"id": 5, "mode": "sequential", "robot": "robot_B", "task": "Carry item_W to station_S and put it down.", "skills": ["navigate", "carry", "place"], "location": "station_S", "item": "item_W", "resume": false}],
 "multirobot_list": ["robot_A", "robot_B"], "singlerobot_list": [], "infeasible_reason": null, "note": null}
Infeasible:
{"task_type": "infeasible", "steps": [], "multirobot_list": [], "singlerobot_list": [],
 "infeasible_reason": "item_Z is on level 5, which no robot's arm reaches.", "note": null}"""

EXAMPLE_SETS = {'v1': EXAMPLES_V1, 'v2': EXAMPLES_V2}
EXAMPLES = EXAMPLES_V1        # kept for old imports


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def _group_robots(fleet: FleetConfig, group: str) -> str:
    """'huskies_level_2' -> 'husky1 and mir1' (the robots of the fleet with that shelf_group)."""
    names = [r for r in fleet.robot_names if fleet.robot_specs[r].shelf_group == group]
    return _join(names) if names else group


def build_static_prompt(fleet: FleetConfig, extra_rules: list[str] | None = None, examples: str = 'v1') -> str:
    """System message. Depends only on the fleet config (+ scenario rules), not on the live state."""
    robots = []
    for name in fleet.robot_names:
        spec = fleet.robot_specs[name]
        robots.append(
            f"- {name}: {fleet.robot_capabilities[name].strip()}\n"
            f"    Morphology: {fleet.robot_morphology[name].strip()}\n"
            f"    Skills: {', '.join(spec.skills)}")
    rules = list(fleet.task_specific_rules) + list(extra_rules or [])
    replan = REPLANNING_RULES + list(fleet.task_replanning_rules)
    parts = [
        ROLE,
        "## Robots\n" + "\n".join(robots),
        "## Warehouse rules\n" + _bullets(rules),
        "## How to plan\n" + _bullets(PLANNING_RULES),
        "## Replanning after an event\n" + _bullets(replan),
        "## Output format\n" + OUTPUT_FORMAT,
        EXAMPLE_SETS[examples],
    ]
    text = "\n\n".join(parts)   # sections: [C header], [C9], [C11], [ours]+[C1,2,6,7], [C0], [ours], [ours]
    # the carry limit in the planning rules follows the fleet (a scenario may lower it, S2H: 20 m)
    limit = fleet.robot_specs.get('jackal1').max_carry_trip_m if 'jackal1' in fleet.robot_specs else None
    if limit:
        text = text.replace('whether the trip with the box is at most 45 m.',
                            f'whether the trip with the box is at most {limit:g} m.')
    return text


def _bullets(lines: list[str]) -> str:
    return "\n".join(f"- {line}" for line in lines)


# ---------------------------------------------------------------------------------------------
# Dynamic part
# ---------------------------------------------------------------------------------------------

TaskStatus = Literal['PENDING', 'IN_PROGRESS', 'COMPLETED', 'INTERRUPTED']


class TaskRow(BaseModel):
    """One line of the task table (kept by the dispatcher)."""
    model_config = ConfigDict(extra='forbid')
    step_id: int
    robot: str
    task: str
    status: TaskStatus


class ChatLine(BaseModel):
    model_config = ConfigDict(extra='forbid')
    time: str            # "HH:MM:SS"
    sender: str          # human, task_manager, robot name, event
    text: str


class Snapshot(BaseModel):
    """Everything the dynamic part needs. Built by the Task Manager / replanner (step 3, 7)."""
    model_config = ConfigDict(extra='forbid')
    time: str = Field(description='current time HH:MM:SS (sim time later)')
    robot_states: dict[str, dict]
    items: dict[str, dict] = Field(default_factory=dict, description='items of this mission')
    task_table: list[TaskRow] = Field(default_factory=list)
    events: list[str] = Field(default_factory=list, description='events since the last plan, already filtered')
    chat: list[ChatLine] = Field(default_factory=list, description='chat of the current mission only')
    trigger: str = Field(description='the message this call answers: a human command or an event')
    trigger_kind: Literal['command', 'event'] = 'command'


# Chat history = the whole chat of the CURRENT mission (team decision): the Task Manager starts a new,
# empty chat for each new mission (step 3). The cap only protects the token budget if a mission runs very long.
MAX_CHAT_LINES = 50
PLACE_KINDS = ('station', 'dock', 'drop', 'zone', 'home')
# Left out of the prompt: the 36 rack places (first real runs, 2026-12-07: the LLM picked at rack_a1_0
# instead of the box's shelf_box_ place, 2 of 3 times), the 519 shelf_box_ places and the 575 box places (each item line already says where to pick it from)
# and the team's generic 'home' (we list one home per robot instead).


def describe_places(fleet: FleetConfig) -> str:
    lines = []
    for name, loc in fleet.locations.items():
        kind = loc.get('kind')
        if kind not in PLACE_KINDS:
            continue
        if kind == 'home':
            if not name.startswith('home_') or name[len('home_'):] not in fleet.robot_names:
                continue   # generic home, or the home of a robot that is not in this fleet
            what = 'robot home'
        elif kind == 'rack':                       # rack_c2_0 -> beside rack C2, part 0 (zone C, row 2)
            zone, row, part = name[5].upper(), name[6], name.split('_')[-1]
            what = f'beside rack {zone}{row}, part {part} (zone {zone}, row {row})'
        else:
            what = loc.get('description', kind).split(' (')[0]
        lines.append(f'- {name}: {what}')
    return '\n'.join(lines)


DISTANCE_KINDS = ('station', 'dock', 'drop', 'home', 'zone')   # places listed with distances per item


def describe_items(items: dict[str, dict], places: dict[str, dict] | None = None,
                   robots: list[str] | None = None, fleet: FleetConfig | None = None) -> str:
    """One line per mission box: mass, size, where it is, where to pick it, and the straight-line
    distance from there to the stations, docks, drop places, homes and zone centres (so the LLM can
    check jackal1's 45 m carry limit)."""
    if not items:
        return '(none)'
    lines = []
    for name, it in items.items():
        size = 'x'.join(f'{v:g}' for v in it.get('size_m', [])) or '?'
        facts = [f"{it['mass_kg']:g} kg", f'{size} m']
        if it.get('tall'):
            facts.append('TALL box')
        if it.get('fixed'):
            facts.append('FIXED in place: no robot can pick it')
        pick_at = None
        if it.get('on'):
            facts.append(f"held by {it['on']}")
        elif it.get('spawn_at'):
            pick_at = it['spawn_at']
            facts.append(f"on the floor at {pick_at}, pick it at place {pick_at}")
        elif it.get('rack'):
            groups = it.get('easy_for') or []
            easy = ('easy shelf box for ' + ' and '.join(
                _group_robots(fleet, g) if fleet else {'huskies_level_2': 'husky1 and mir1',
                                                       'jackal_level_1': 'jackal1'}.get(g, g) for g in groups)
                    if groups else 'not an easy shelf box')
            pick_at = it['pick_location']
            facts.append(f"on shelf {it['rack']} level {it['level']} ({easy}), pick it at place {pick_at}")
        else:
            pick_at = it.get('pick_location')
            facts.append(f"on the floor, pick it at place {pick_at}")
        desc = f" - {it['description']}" if it.get('description') else ''
        line = f"- {name}: {', '.join(facts)}{desc}"
        if places and pick_at in places:
            p0 = places[pick_at]
            dists = []
            for pname, p in places.items():
                if p.get('kind') not in DISTANCE_KINDS or pname == 'home':
                    continue
                if p.get('kind') == 'home' and robots is not None and pname[len('home_'):] not in robots:
                    continue
                d = ((p['x'] - p0['x']) ** 2 + (p['y'] - p0['y']) ** 2) ** 0.5
                dists.append((d, pname))
            line += '\n    distance from its pick place: ' + ', '.join(f'{n} {d:.1f} m' for d, n in sorted(dists))
        lines.append(line)
    return '\n'.join(lines)


def describe_states(states: dict[str, dict]) -> str:
    lines = []
    for name, st in states.items():
        st = dict(st)
        online = 'online' if st.pop('online', True) else 'OFFLINE'
        lines.append(f"- {name} ({online}): " + ', '.join(f'{k}: {v}' for k, v in st.items()))
    return '\n'.join(lines)


def describe_task_table(rows: list[TaskRow]) -> str:
    if not rows:
        return '(no tasks yet)'
    return '\n'.join(f'- step {r.step_id} | {r.robot} | {r.status} | {r.task}' for r in rows)


def build_dynamic_prompt(fleet: FleetConfig, snap: Snapshot) -> str:
    chat = snap.chat[-MAX_CHAT_LINES:]
    parts = [
        f'Current time: {snap.time}',
        '## Places\n' + describe_places(fleet),
        '## Items\n' + describe_items(snap.items, fleet.locations, fleet.robot_names, fleet),
        '## Robot states\n' + describe_states(snap.robot_states),
        '## CURRENT TASK TABLE\n' + describe_task_table(snap.task_table),
        '## Events since the last plan\n' + ('\n'.join(f'- {e}' for e in snap.events) or '(none)'),
        '## Chat history (oldest first)\n' + ('\n'.join(f'[{c.time}] {c.sender}: {c.text}' for c in chat)
                                              or '(empty)'),
    ]
    if snap.trigger_kind == 'event':
        parts.append(f'## EVENT to handle now\n{snap.trigger}\n'
                     'Decide if it is relevant. Answer with the JSON object only.')
    else:
        parts.append(f'## COMMAND from the human\n{snap.trigger}\nAnswer with the JSON object only.')
    return '\n\n'.join(parts)


def build_messages(fleet: FleetConfig, snap: Snapshot, extra_rules: list[str] | None = None,
                   examples: str = 'v1') -> list[dict]:
    """OpenAI-style messages (Groq and Gemini OpenAI-compatible endpoints)."""
    return [{'role': 'system', 'content': build_static_prompt(fleet, extra_rules, examples)},
            {'role': 'user', 'content': build_dynamic_prompt(fleet, snap)}]


def prompt_version(fleet: FleetConfig, extra_rules: list[str] | None = None, examples: str = 'v1') -> str:
    """Short tag of the static prompt, e.g. 'v2-3f9a1c2e': the example set plus a hash of the whole text,
    so any change to rules, robots or examples gets a new tag in the logs."""
    import hashlib
    text = build_static_prompt(fleet, extra_rules, examples)
    return f"{examples}-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]}"


def estimate_tokens(text: str) -> int:
    """Rough estimate. Calibrated on the first real Gemini call (2026-11-30): S4 was 3,446 prompt tokens,
    about 3.25 characters per token. The real count is in the call log (usage from the API)."""
    return int(len(text) / 3.25)


def example_json_ok(examples: str | None = None) -> bool:
    """Used by the tests: every example in the prompt must be a valid MissionPlan."""
    from .schemas import MissionPlan
    for name, text in EXAMPLE_SETS.items():
        if examples and name != examples:
            continue
        blocks, depth, start = [], 0, None
        for i, ch in enumerate(text):
            if ch == '{':
                depth += 1
                start = i if depth == 1 else start
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    blocks.append(text[start:i + 1])
        for b in blocks:
            MissionPlan(**json.loads(b))
        if len(blocks) != {'v1': 2, 'v2': 3}[name]:
            return False
    return True
