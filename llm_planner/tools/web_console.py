#!/usr/bin/env python3
"""The operator console in the browser: the same planner as tools/operator_console.py, with a page instead of
a terminal. Type a sentence, check the plan, press Run, watch the robots; type again during a mission to
change it.

    cd llm_planner
    python3 tools/web_console.py --provider groq                                   # mock robots
    python3 tools/web_console.py --provider groq --container NAME --robots husky1 mir1 jackal1   # Gazebo
    then open http://localhost:8765

Plain Python (http.server); the page is tools/web/console.html. Only this PC can open it (127.0.0.1).
"""
import argparse
import asyncio
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
from operator_console import Console, gazebo_setup  # noqa: E402
from planner.calllog import CallLog  # noqa: E402
from planner.config import load_fleet  # noqa: E402
from planner.llm_client import LLMClient, LLMError  # noqa: E402

PAGE = os.path.join(HERE, 'web', 'console.html')
LOG_KEEP = 500


def nice(name):
    """box_c_107 -> C-107, packing_station_1 -> Packing Station 1 (for the page only)."""
    if not name:
        return name
    if name.startswith('box_') and name.count('_') == 2:
        _, rack, num = name.split('_')
        return f'{rack.upper()}-{num}'
    return ' '.join(w if w[:1].isdigit() else w.capitalize() for w in name.split('_'))


class WebConsole:
    """Phases: idle -> planning -> confirm (plan shown, Run / Cancel) -> running -> idle."""

    def __init__(self, fleet, client, log, robots=None, pace=0.2, gazebo=None):
        self.fleet = fleet
        self.lock = threading.Lock()
        self.log: list[dict] = []
        self.seq = 0
        self.phase = 'idle'
        self.pending = None                 # (tm, command, items, plan result)
        self.shown = None                   # the plan on the page: {'type', 'reason', 'note', 'steps'}
        self.live = None                    # (dispatcher, world, clock) while a mission runs
        self.live_type = None               # the task type of the plan running now (a replan can change it)
        self.result = None                  # the last mission's end line
        self.gazebo = gazebo is not None
        self.c = Console(fleet, client, log, robots=robots, pace=pace, gazebo=gazebo,
                         ask=lambda prompt: 'n', say=self._say_console, on_start=self._on_start)

    # ---- log -------------------------------------------------------------------------------------------------
    def say(self, text, kind='info'):
        with self.lock:
            self.seq += 1
            self.log.append({'n': self.seq, 't': time.strftime('%H:%M:%S'), 'kind': kind, 'text': str(text)})
            del self.log[:-LOG_KEEP]

    def _on_start(self, dispatcher, world, clock):
        self.live = (dispatcher, world, clock)

    def _say_console(self, text):
        # the console prints a replan as show_plan(): its first line is the new task type
        first = str(text).strip().split('\n')[0].split(':')[0].strip()
        if '\n' in str(text) and first in ('sequential', 'independent', 'infeasible', 'no_action'):
            self.live_type = first
        self.say(text)

    # ---- actions ---------------------------------------------------------------------------------------------
    def command(self, text: str) -> dict:
        text = (text or '').strip()
        if not text:
            return {'ok': False, 'error': 'empty command'}
        if self.phase == 'running':
            self.say(text, 'you')
            self.c.lines.put(text)          # the console's pump sends it to the planner (a replan)
            return {'ok': True}
        if self.phase == 'planning':
            return {'ok': False, 'error': 'still planning the last command'}
        self.pending, self.shown, self.phase = None, None, 'planning'
        self.say(text, 'you')
        threading.Thread(target=self._plan, args=(text,), daemon=True).start()
        return {'ok': True}

    def _plan(self, text):
        try:
            tm, items, res = self.c.plan(text)
        except LLMError as e:
            self.say(f'LLM error: {e}', 'error')
            self.phase = 'idle'
            return
        except Exception as e:                                      # never leave the page stuck in planning
            self.say(f'error: {e}', 'error')
            self.phase = 'idle'
            return
        if res.plan is None:
            why = '; '.join(res.attempts[-1].errors)[:300] if res.attempts else ''
            self.say(f'No valid plan after {res.retries} retries. {why}', 'error')
            self.phase = 'idle'
            return
        p = res.plan
        self.shown = {'type': p.task_type, 'reason': p.infeasible_reason, 'note': p.note,
                      'steps': [{'id': s.id, 'robot': s.robot, 'task': s.task, 'mode': s.mode, 'status': 'PENDING'}
                                for s in p.steps]}
        self.say(f'Plan ready in {res.llm_latency_s:.1f} s ({len(p.steps)} steps'
                 + (', fixed by a retry' if res.retries else '') + ').', 'llm')
        if p.task_type in ('infeasible', 'no_action'):
            self.say('Cannot be done: ' + (p.infeasible_reason or p.note or p.task_type), 'error')
            self.phase = 'idle'
            return
        self.pending = (tm, text, items, res)
        self.phase = 'confirm'

    def run(self) -> dict:
        if self.phase != 'confirm' or not self.pending:
            return {'ok': False, 'error': 'no plan to run'}
        self.phase, self.result, self.live_type = 'running', None, None
        threading.Thread(target=self._run, daemon=True).start()
        return {'ok': True}

    def _run(self):
        tm, command, items, res = self.pending
        self.pending = None
        self.say('Running. Type a message to change the plan while the robots work.', 'info')
        try:
            out = asyncio.run(self.c._run(tm, command, items, res.plan))
            self.c.session.update(out, items)
            self.shown = self._rows() or self.shown
            self.result = {'status': out.status, 'reason': out.reason, 'time_s': round(out.mission_time_s),
                           'replans': out.replans}
            self.say(f'Mission {out.status}' + (f' ({out.reason})' if out.reason else '')
                     + f' in {out.mission_time_s:.0f} s, replans {out.replans}.',
                     'done' if out.status == 'COMPLETED' else 'error')
        except Exception as e:
            self.say(f'error: {e}', 'error')
        finally:
            self.live = None
            self.phase = 'idle'

    def cancel(self) -> dict:
        if self.phase != 'confirm':
            return {'ok': False, 'error': 'nothing to cancel'}
        self.pending, self.shown, self.phase = None, None, 'idle'
        self.say('Plan cancelled.', 'info')
        return {'ok': True}

    # ---- the page's view -------------------------------------------------------------------------------------
    def _rows(self):
        if not self.live:
            return None
        d = self.live[0]
        rows = list(d.rows.values())
        if not rows:
            return None
        return {'type': self.live_type or (self.shown or {}).get('type'), 'reason': None, 'note': (self.shown or {}).get('note'),
                'steps': [{'id': r.step_id, 'robot': r.robot, 'task': r.task, 'mode': r.mode, 'status': r.status}
                          for r in rows]}

    def state(self, since: int = 0) -> dict:
        s = self.c.session
        live = self.live
        rows = self._rows() if live else None
        plan = rows or self.shown
        if rows:
            self.shown = rows
        robots = []
        for r in self.fleet.robot_names:
            spec, st = self.fleet.robot_specs[r], s.states.get(r, {})
            online = st.get('online', True) and not (live and r in live[0].offline)
            where, holding, doing = st.get('location'), None, None
            if live:
                d, world, _ = live
                where = world.robot_place.get(r)
                holding = next((n for n, h in world.held_by.items() if h == r), None)
                step = next((x for x in list(d.rows.values()) if x.robot == r and x.status == 'IN_PROGRESS'), None)
                if step:
                    last = next((e for e in reversed(list(d.timeline)) if e[1] == r and e[2] == step.step_id), None)
                    doing = step.task + (f' ({last[4]})' if last and last[4] else '')
            else:
                holding = next((n for n, it in s.items.items() if it.get('on') == r), None)
            mine = [x for x in (plan or {}).get('steps', []) if x['robot'] == r]
            robots.append({
                'name': r, 'arm': (spec.arm or '').upper(), 'payload_kg': spec.payload_kg,
                'tall': bool(spec.can_lift_tall), 'carry_limit_m': spec.max_carry_trip_m,
                'online': bool(online), 'where': nice(where) if where else ('driving' if live else '?'),
                'holding': nice(holding), 'doing': doing,
                'steps_done': sum(x['status'] == 'COMPLETED' for x in mine), 'steps': len(mine)})
        moved = [{'box': nice(n), 'at': nice(it.get('spawn_at')) if it.get('spawn_at') else f"on {it['on']}"}
                 for n, it in s.items.items() if it.get('on') or it.get('spawn_at')]
        with self.lock:
            log = [e for e in self.log if e['n'] > since]
        return {'phase': self.phase, 'gazebo': self.gazebo, 'plan': plan, 'robots': robots, 'moved': moved,
                'mission_s': round(live[2].now()) if live else None, 'result': self.result, 'log': log}


def make_handler(app: WebConsole):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):          # keep the terminal quiet
            pass

        def _send(self, code, body, ctype='application/json'):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            u = urlparse(self.path)
            if u.path in ('/', '/index.html'):
                with open(PAGE, 'rb') as f:
                    return self._send(200, f.read(), 'text/html; charset=utf-8')
            if u.path == '/api/state':
                since = int((parse_qs(u.query).get('since') or ['0'])[0] or 0)
                return self._send(200, app.state(since))
            self._send(404, {'error': 'not found'})

        def do_POST(self):
            n = int(self.headers.get('Content-Length') or 0)
            try:
                body = json.loads(self.rfile.read(n) or b'{}')
            except ValueError:
                body = {}
            routes = {'/api/command': lambda: app.command(body.get('text', '')),
                      '/api/run': app.run, '/api/cancel': app.cancel}
            fn = routes.get(urlparse(self.path).path)
            if not fn:
                return self._send(404, {'error': 'not found'})
            self._send(200, fn())
    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--provider')
    ap.add_argument('--model')
    ap.add_argument('--robots', nargs='*', help='robots that are running (the others count as offline)')
    ap.add_argument('--pace', type=float, default=0.2, help='mock robots: real s per sim s (0.2 = 5x fast)')
    ap.add_argument('--container', help='Gazebo: the docker container (docker ps); without it: mock robots')
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--log', default=os.path.join(HERE, '..', 'logs', 'operator-' + time.strftime('%Y-%m-%d') + '.jsonl'))
    a = ap.parse_args()
    fleet = load_fleet()
    gazebo = gazebo_setup(fleet, a.container, a.robots) if a.container else None
    app = WebConsole(fleet, LLMClient(provider=a.provider, model=a.model), CallLog(a.log),
                     robots=a.robots, pace=a.pace, gazebo=gazebo)
    app.say('Ready. ' + ('Gazebo robots.' if gazebo else 'Mock robots (no Gazebo).'))
    server = ThreadingHTTPServer(('127.0.0.1', a.port), make_handler(app))
    print(f'open http://localhost:{a.port}   (Ctrl+C to stop)', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nstopped. In Gazebo the robots may still move: restart the launches.')


if __name__ == '__main__':
    main()
