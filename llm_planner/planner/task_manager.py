"""Task Manager (step 3): command or event -> prompt -> LLM -> checked plan.

    prompt (step 2) -> LLM -> extract JSON -> Pydantic (shape) -> check_plan (content) -> plan
                                   ^                                     |
                                   +------ error text, max 2 retries ----+

Every attempt is written to the call log (one JSON line), and the FIRST attempt's outcome is kept
separately, because that is what the shape-error and hallucination rates count.

Outcomes of one attempt:
  ok             schema-valid and no check_plan() errors
  shape_error    no JSON object, broken JSON, or Pydantic rejects it
  content_error  valid shape, but check_plan() finds errors (hallucination)
"""
from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Literal, Optional

from pydantic import ValidationError

from .calllog import CallLog
from .config import FleetConfig, check_plan
from .llm_client import LLMClient, LLMError
from .prompts import ChatLine, Snapshot, TaskRow, build_messages, prompt_version
from .schemas import MissionPlan

Outcome = Literal['ok', 'shape_error', 'content_error', 'api_error']


@dataclass
class Attempt:
    n: int                              # 1 = first answer, 2-3 = retries
    outcome: Outcome
    errors: list[str]
    raw_text: str
    extracted: bool = False             # JSON had to be cut out of extra text / code fences
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    cached_tokens: Optional[int] = None
    reasoning_tokens: Optional[int] = None
    latency_s: float = 0.0
    rate_limit_wait_s: float = 0.0


@dataclass
class PlanResult:
    plan_id: str
    ok: bool
    plan: Optional[MissionPlan]
    attempts: list[Attempt] = field(default_factory=list)
    provider: str = ''
    model: str = ''
    trigger_kind: str = 'command'
    wall_time_s: float = 0.0
    prompt_version: str = ''

    @property
    def first_outcome(self) -> Outcome:
        return self.attempts[0].outcome if self.attempts else 'api_error'

    @property
    def retries(self) -> int:
        return max(0, len(self.attempts) - 1)

    @property
    def llm_latency_s(self) -> float:
        """Time spent in LLM calls, without rate-limit waits (the replanning latency to report)."""
        return sum(a.latency_s for a in self.attempts)

    @property
    def rate_limit_wait_s(self) -> float:
        return sum(a.rate_limit_wait_s for a in self.attempts)

    def run_record(self, run: str, scenario: str | None = None, passed: Optional[bool] = None,
                   problems: list[str] | None = None) -> dict:
        """One 'run' line for the call log: what tools/metrics.py counts."""
        return {'type': 'run', 'run': run, 'scenario': scenario, 'plan_id': self.plan_id,
                'provider': self.provider, 'model': self.model, 'prompt_version': self.prompt_version,
                'trigger_kind': self.trigger_kind, 'first_outcome': self.first_outcome, 'ok': self.ok,
                'passed': passed, 'problems': problems or [], 'retries': self.retries,
                'attempt_outcomes': [a.outcome for a in self.attempts],
                'first_errors': self.attempts[0].errors if self.attempts else [],
                'llm_latency_s': round(self.llm_latency_s, 3), 'wait_s': round(self.rate_limit_wait_s, 3),
                'wall_s': round(self.wall_time_s, 3), 'tokens': self.tokens,
                'task_type': self.plan.task_type if self.plan else None,
                'steps': len(self.plan.steps) if self.plan else None}

    @property
    def tokens(self) -> dict:
        def total(key):
            vals = [getattr(a, key) for a in self.attempts if getattr(a, key) is not None]
            return sum(vals) if vals else None
        return {'prompt': total('prompt_tokens'), 'completion': total('completion_tokens'),
                'reasoning': total('reasoning_tokens'), 'cached': total('cached_tokens')}


def extract_json(text: str) -> tuple[Optional[dict], bool, str]:
    """Answer text -> (dict or None, extracted?, error). Accepts ```json fences or text around the
    object, but marks it as extracted so the log shows the model did not follow 'JSON only'."""
    stripped = text.strip()
    try:
        data = json.loads(stripped)
        return (data, False, '') if isinstance(data, dict) else (None, False, 'the answer is JSON but not an object')
    except ValueError:
        pass
    start, end = stripped.find('{'), stripped.rfind('}')
    if start == -1 or end <= start:
        return None, False, 'no JSON object found in the answer'
    try:
        data = json.loads(stripped[start:end + 1])
    except ValueError as e:
        return None, True, f'broken JSON: {e}'
    return (data, True, '') if isinstance(data, dict) else (None, True, 'the answer is JSON but not an object')


def pydantic_errors(e: ValidationError) -> list[str]:
    out = []
    for err in e.errors():
        where = '.'.join(str(p) for p in err['loc']) or 'plan'
        out.append(f'{where}: {err["msg"]}')
    return out


def check_answer(text: str, fleet: FleetConfig, items: dict, states: dict) -> tuple[Optional[MissionPlan], Outcome, list[str], bool]:
    data, extracted, err = extract_json(text)
    if data is None:
        return None, 'shape_error', [err], extracted
    try:
        plan = MissionPlan(**data)
    except ValidationError as e:
        return None, 'shape_error', pydantic_errors(e), extracted
    errors = check_plan(plan, fleet, items=items, states=states)
    if errors:
        return plan, 'content_error', errors, extracted
    return plan, 'ok', [], extracted


def feedback_message(errors: list[str]) -> str:
    lines = '\n'.join(f'- {e}' for e in errors)
    return ('Your previous answer was rejected for these reasons:\n'
            f'{lines}\n'
            'Fix them and answer again with the complete corrected plan as ONE JSON object only.')


# ---- items for a live command (the benchmark gives them in the scenario file instead) ----

_BOX = re.compile(r'\bbox_[a-d]_\d{3}\b', re.I)
_RACK = re.compile(r'\b(?:rack|shelf|shelves)\s*_?([a-d])\s*_?([1-5])(?:_([01]))?\b', re.I)
_SHORT_BOX = re.compile(r'\b(?:box\s*)?([a-d])[-_ ]?(\d{3})\b', re.I)
_ZONE = re.compile(r'\bzone\s*_?([a-d])\b', re.I)
MAX_ITEMS = 10          # a sentence naming racks found up to 30 boxes: 9,937 tokens, over Groq's 8,000 a
#                         minute (web console, Gazebo 2026-12-23); each box costs about 160 tokens


def find_items(command: str, fleet: FleetConfig) -> dict[str, dict]:
    """Boxes a free-text command refers to: box names (box_c_012) and racks ("shelf C2", "rack_c2_0").
    Also "box C-107" / "C-107" and "zone C" (the floor boxes of zone C). A command that names no box, rack
    or zone finds nothing; the LLM then answers infeasible or asks."""
    found: dict[str, dict] = {}
    for name in _BOX.findall(command):
        name = name.lower()
        if name in fleet.items:
            found[name] = fleet.items[name]
    for zone, num in _SHORT_BOX.findall(command):               # "box C-107", "C-107", "box c107"
        name = f'box_{zone.lower()}_{num}'
        if name in fleet.items:
            found[name] = fleet.items[name]
    for zone in _ZONE.findall(command):                         # "from zone C": the floor boxes of that zone
        floor = [(n, it) for n, it in fleet.items.items() if not it.get('rack') and n.startswith(f'box_{zone.lower()}_')]
        floor.sort(key=lambda kv: bool(kv[1].get('fixed')))      # movable ones first; a few fixed ones at most
        for name, it in floor[:4]:
            if len(found) < MAX_ITEMS:
                found[name] = it
    racks = _RACK.findall(command)
    share = max(2, min(3, (MAX_ITEMS - len(found)) // max(1, len(racks))))   # each rack named gets its share of the cap
    for zone, row, part in racks:
        prefix = f'rack_{zone.lower()}{row}_' + (part or '')
        on_rack = [(n, it) for n, it in fleet.items.items() if (it.get('rack') or '').startswith(prefix)]
        easy = [kv for kv in on_rack if kv[1].get('easy_for') and not kv[1].get('fixed')]
        other = [kv for kv in on_rack if kv not in easy]
        # pickable boxes first; of the others a few, so the LLM can still say why a rack cannot be done
        for name, it in (easy[:share] + other[:1 if easy else 2]):
            if len(found) < MAX_ITEMS:
                found[name] = it
    return found


class TaskManager:
    def __init__(self, fleet: FleetConfig, client: LLMClient, log: CallLog | None = None,
                 extra_rules: list[str] | None = None, max_retries: int | None = None, run_tag: str = '',
                 examples: str | None = None):
        self.fleet = fleet
        self.client = client
        self.log = log
        self.extra_rules = list(extra_rules or [])
        self.examples = examples or client.cfg.get('prompt_examples', 'v1')
        self.prompt_version = prompt_version(fleet, self.extra_rules, self.examples)
        self.max_retries = client.cfg['max_retries'] if max_retries is None else max_retries
        self.run_tag = run_tag
        self.new_mission()

    def new_mission(self) -> None:
        """The chat history covers the current mission only (team decision)."""
        self.mission_id = uuid.uuid4().hex[:8]
        self.chat: list[ChatLine] = []
        self.plan_count = 0

    def _now(self) -> str:
        return time.strftime('%H:%M:%S')

    def plan(self, trigger: str, *, kind: Literal['command', 'event'] = 'command',
             items: dict | None = None, states: dict | None = None, task_table: list[TaskRow] | None = None,
             events: list[str] | None = None, time_str: str | None = None,
             extra_check=None) -> PlanResult:
        """Answer one command or event. items=None -> found from the command text (find_items).
        extra_check(plan) -> list of errors, added to check_plan's (the resume rule when replanning)."""
        t_start = time.monotonic()
        now = time_str or self._now()
        items = find_items(trigger, self.fleet) if items is None else items
        states = states if states is not None else {k: dict(v) for k, v in self.fleet.robot_states.items()}
        snap = Snapshot(time=now, robot_states=states, items=items, task_table=task_table or [],
                        events=events or [], chat=list(self.chat), trigger=trigger, trigger_kind=kind)
        messages = build_messages(self.fleet, snap, self.extra_rules, self.examples)
        self.plan_count += 1
        result = PlanResult(plan_id=f'{self.mission_id}-{self.plan_count}', ok=False, plan=None,
                            provider=self.client.provider, model=self.client.model, trigger_kind=kind,
                            prompt_version=self.prompt_version)

        for n in range(1, self.max_retries + 2):
            try:
                reply = self.client.chat(messages)
            except LLMError as e:
                result.attempts.append(Attempt(n=n, outcome='api_error', errors=[str(e)], raw_text='',
                                               rate_limit_wait_s=e.waited))
                self._log(result, result.attempts[-1], trigger)
                break
            plan, outcome, errors, extracted = check_answer(reply.text, self.fleet, items, states)
            if outcome in ('ok', 'content_error') and extra_check is not None:
                more = extra_check(plan)
                if more:
                    errors, outcome = errors + more, 'content_error'
            att = Attempt(n=n, outcome=outcome, errors=errors, raw_text=reply.text, extracted=extracted,
                          prompt_tokens=reply.prompt_tokens, completion_tokens=reply.completion_tokens,
                          cached_tokens=reply.cached_tokens, reasoning_tokens=reply.reasoning_tokens,
                          latency_s=reply.latency_s,
                          rate_limit_wait_s=reply.rate_limit_wait_s)
            result.attempts.append(att)
            self._log(result, att, trigger)
            if outcome == 'ok':
                result.ok, result.plan = True, plan
                break
            messages = messages + [{'role': 'assistant', 'content': reply.text},
                                   {'role': 'user', 'content': feedback_message(errors)}]

        result.wall_time_s = time.monotonic() - t_start
        # chat history of the mission (what the next call will see)
        sender = 'human' if kind == 'command' else 'event'
        self.chat.append(ChatLine(time=now, sender=sender, text=trigger))
        self.chat.append(ChatLine(time=now, sender='task_manager', text=summarize(result)))
        return result

    def _log(self, result: PlanResult, att: Attempt, trigger: str) -> None:
        if self.log is None:
            return
        self.log.write({'type': 'llm_attempt', 'run': self.run_tag, 'mission': self.mission_id,
                        'plan_id': result.plan_id, 'trigger_kind': result.trigger_kind, 'trigger': trigger,
                        'provider': result.provider, 'model': result.model,
                        'prompt_version': result.prompt_version, **asdict(att)})


def summarize(result: PlanResult) -> str:
    """One chat line about the answer, so later calls in the mission know what was planned."""
    if not result.ok:
        return f'plan {result.plan_id}: FAILED after {len(result.attempts)} attempts'
    p = result.plan
    if p.task_type == 'infeasible':
        return f'plan {result.plan_id}: infeasible: {p.infeasible_reason}'
    if p.task_type == 'no_action':
        return f'plan {result.plan_id}: no action' + (f' ({p.note})' if p.note else '')
    steps = '; '.join(f'{s.id}. {s.robot}: {s.task}' for s in p.steps)
    return f'plan {result.plan_id}: {p.task_type}: {steps}'
