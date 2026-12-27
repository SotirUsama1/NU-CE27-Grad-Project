#!/usr/bin/env python3
"""Serves the Warehouse Missions page on this computer and runs its missions in Gazebo.

    python3 web/server.py                       page on http://127.0.0.1:8080
    python3 web/server.py --no-window           Gazebo without its window
    python3 web/server.py --planner rules       no paid model: only "move X from A to B" and "go to A"
    python3 web/server.py --backend URL         use a backend that is already running, start nothing

The first mission sent from the page starts Gazebo, the robots and the backend (tools/gazebo.py). Ctrl+C here, or
"Close Gazebo" on the page, stops them. Without Docker the page still has previews and recorded runs.
The API key stays here and is never sent to the browser. The database is only ever read, to show who does which task.
"""

import argparse
import json
import os
import re
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
from gazebo import Gazebo, Problem  # noqa: E402
from pg import Postgres, PostgresError  # noqa: E402

PUBLIC = Path(__file__).resolve().parent / "public"
ID = r"[0-9A-Za-z][0-9A-Za-z_-]{0,63}"
DEV_KEY = "cyberscape-secret-key"  # the backend's own default (helpers/config.py)
DEV_DB = "postgresql://cyberscape:cyberscape@127.0.0.1:5432/cyberscape"

# json_build_object keeps the answer to one text column; %s is a checked id
DETAIL = """
SELECT json_build_object(
  'plan', (SELECT plan FROM missions WHERE id = '{id}'),
  'now', extract(epoch FROM now()),
  'tasks', (SELECT coalesce(json_agg(t ORDER BY t.sequence_order), '[]') FROM (
     SELECT id, sequence_order, primitive_type, target_node, status, params, {extra} assigned_robot_id,
            extract(epoch FROM claimed_at) AS claimed, extract(epoch FROM completed_at) AS completed,
            extract(epoch FROM created_at) AS created, extract(epoch FROM updated_at) AS updated
     FROM tasks WHERE mission_id = '{id}') t),
  'before', (SELECT coalesce(json_agg(b ORDER BY b.completed_at), '[]') FROM (
     SELECT assigned_robot_id AS robot, primitive_type AS type, target_node AS node, params, completed_at
     FROM tasks WHERE mission_id <> '{id}' AND status = 'COMPLETED' AND primitive_type IN ('WAIT_FOR_LOAD', 'WAIT_FOR_UNLOAD')
       AND completed_at < (SELECT created_at FROM missions WHERE id = '{id}')) b))
"""
EXTRA = "step_key, depends_on, affinity_group,"


class Trouble(Exception):
    def __init__(self, status, text):
        super().__init__(text)
        self.status, self.text = status, text


class Backend:
    def __init__(self, url, key, database, gazebo=None):
        self.gazebo, self.lock, self.pg = gazebo, threading.Lock(), None
        self.use(url, key, database)

    def use(self, url, key, database):
        with self.lock:
            self.drop()
            self.url, self.key, self.database = url.rstrip("/"), key, database
            self.next_try, self.extra = 0.0, EXTRA

    def ready(self):
        """Is there a system to send a mission to? The one from our own Gazebo comes and goes with it."""
        if self.gazebo:
            now = self.gazebo.backend
            if not now:
                return False
            if now[0] != self.url:
                self.use(*now)
            return True  # tools/gazebo.py watches it
        return self.up()

    def call(self, method, path, body=None, timeout=20):
        request = urllib.request.Request(self.url + path, method=method, headers={"X-API-Key": self.key, "Accept": "application/json"})
        if body is not None:
            request.data = json.dumps(body).encode()
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as answer:
                return json.loads(answer.read() or b"null")
        except urllib.error.HTTPError as error:
            raise Trouble(error.code, reason(error)) from None
        except (OSError, ValueError):
            raise Trouble(502, "The robots’ system does not answer. Is the backend running?") from None

    def up(self):
        try:
            self.call("GET", "/health", timeout=2)
            return True
        except Trouble:
            return False

    def detail(self, mission):
        """Tasks with their robot, waits and times, and the plan. None when the database cannot be read."""
        if not self.database:
            return None
        with self.lock:
            if self.pg is None and time.monotonic() < self.next_try:
                return None
            for _ in range(2):
                try:
                    self.pg = self.pg or Postgres(self.database)
                    return json.loads(self.pg.value(DETAIL.format(id=mission, extra=self.extra)))
                except PostgresError as error:
                    if error.code == "42703" and self.extra:  # an older schema without these columns
                        self.extra = ""
                        continue
                    self.drop()
                except (OSError, ValueError, EOFError):
                    self.drop()
                break
            self.next_try = time.monotonic() + 15
            return None

    def drop(self):
        if self.pg:
            self.pg.close()
        self.pg = None


def reason(error):
    if error.code == 401:
        return "The backend refused the API key. Give it with AUTH_API_KEY or --env-file."
    try:
        detail = json.loads(error.read()).get("detail")
    except (ValueError, AttributeError, OSError):
        detail = None
    return detail if isinstance(detail, str) else f"The backend answered {error.code}."


class Page(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".woff2": "font/woff2", ".json": "application/json"}

    def __init__(self, *args, backend, hosts, **kwargs):
        self.backend, self.hosts = backend, hosts
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def translate_path(self, path):
        found = Path(super().translate_path(path))  # already without any ".."
        if found.is_relative_to(PUBLIC / "tests"):  # the checks live next to public/, see tests/run.html
            return str(PUBLIC.parent / found.relative_to(PUBLIC))
        return str(found) + ("/" if path.endswith("/") else "")

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "frame-ancestors 'self'")
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404)

    def log_message(self, *args):
        pass

    def reply(self, status, value):
        data = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def ours(self):
        """Only this page may use the API: not another site open in the same browser."""
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in self.hosts or (origin and origin.split("://")[-1] not in self.hosts):
            raise Trouble(403, "This address is not allowed to use the robots.")

    def body(self):
        if self.headers.get_content_type() != "application/json":
            raise Trouble(415, "Send JSON.")
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 < size <= 20_000:
            raise Trouble(413, "That is too long.")
        try:
            value = json.loads(self.rfile.read(size))
        except ValueError:
            raise Trouble(400, "That is not JSON.") from None
        text = value.get("text") if isinstance(value, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise Trouble(400, "Write something first.")
        return text.strip()

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self.api(self.get)
        return super().do_GET()

    def do_POST(self):
        self.api(self.post)

    def api(self, work):
        try:
            self.ours()
            self.reply(*work(self.path.split("?")[0]))
        except Trouble as trouble:
            if self.command == "POST":
                self.close_connection = True  # the body may not have been read
            self.reply(trouble.status, {"error": trouble.text})
        except (BrokenPipeError, ConnectionResetError):
            pass

    def get(self, path):
        if path == "/api/info":
            return 200, {"on": self.backend.ready(), "gazebo": self.backend.gazebo and self.backend.gazebo.info()}
        if m := re.fullmatch(rf"/api/missions/({ID})", path):
            call = self.backend.call
            return 200, {"mission": call("GET", f"/missions/{m[1]}"), "robots": call("GET", "/robots"), "questions": self.questions(m[1]), "detail": self.backend.detail(m[1])}
        raise Trouble(404, "Not found.")

    def questions(self, mission):
        try:
            return [q for q in self.backend.call("GET", "/questions") if q.get("mission_id") == mission]
        except Trouble as trouble:
            if trouble.status == 404:  # a backend from before questions
                return []
            raise

    def post(self, path):
        if path == "/api/missions":
            return 201, self.backend.call("POST", "/missions", {"text": self.body()})
        if path == "/api/gazebo" and self.backend.gazebo:
            on = self.body() == "open"
            try:
                if on:
                    self.backend.gazebo.start()
                else:
                    threading.Thread(target=self.backend.gazebo.stop, daemon=True).start()
            except Problem as problem:
                raise Trouble(409, str(problem)) from None
            return 202, self.backend.gazebo.info()
        if m := re.fullmatch(rf"/api/missions/({ID})/cancel", path):
            self.body()
            return 202, self.backend.call("POST", f"/missions/{m[1]}/cancel")
        if m := re.fullmatch(rf"/api/questions/({ID})/answer", path):
            return 202, self.backend.call("POST", f"/questions/{m[1]}/answer", {"text": self.body(), "admin_token": self.backend.key})
        raise Trouble(404, "Not found.")


def settings(env_file):
    """AUTH_API_KEY and DATABASE_URL from the environment or the file; nothing else in the file is looked at."""
    found = {}
    if env_file:
        for line in Path(env_file).read_text(encoding="utf-8").splitlines():
            if m := re.match(r"\s*(AUTH_API_KEY|DATABASE_URL)\s*=\s*(.*?)\s*$", line):
                found[m[1]] = m[2].strip("'\"")
    return os.environ.get("AUTH_API_KEY") or found.get("AUTH_API_KEY") or DEV_KEY, os.environ.get("DATABASE_URL") or found.get("DATABASE_URL") or DEV_DB


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--code", help="the project checkout to run in Gazebo; it is only read (default: peter-merge next to this one, else this one)")
    parser.add_argument("--no-window", action="store_true", help="run Gazebo without its window (lighter)")
    parser.add_argument("--planner", choices=("auto", "claude", "rules"), default="auto", help="auto: Claude if backend/.env has AWS keys, else rules")
    parser.add_argument("--backend", help="use a backend that is already running, e.g. http://127.0.0.1:8000")
    parser.add_argument("--env-file", help="with --backend: a .env file with AUTH_API_KEY and DATABASE_URL")
    parser.add_argument("--no-database", action="store_true", help="do not read the database")
    args = parser.parse_args()
    key, database = settings(args.env_file)
    hosts = {f"127.0.0.1:{args.port}", f"localhost:{args.port}"}
    checkout = Path(__file__).resolve().parents[1]
    newest = checkout.parent / "peter-merge"
    gazebo = None if args.backend else Gazebo(args.code or (newest if newest.is_dir() else checkout), not args.no_window, args.planner)
    backend = Backend(args.backend or "", key, None if args.no_database else database, gazebo)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), partial(Page, backend=backend, hosts=hosts))
    server.daemon_threads = True
    print(f"Warehouse Missions: http://127.0.0.1:{args.port}   (Ctrl+C stops it)", flush=True)
    if gazebo and gazebo.missing:
        print(f"Missions cannot run in Gazebo: {gazebo.missing}", flush=True)

    def leave(*_):
        raise KeyboardInterrupt

    for sign in (signal.SIGTERM, signal.SIGHUP):  # also when the terminal is closed
        signal.signal(sign, leave)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        if gazebo and gazebo.state in ("starting", "ready", "stopping"):
            for sign in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                signal.signal(sign, signal.SIG_IGN)
            print("Closing Gazebo", flush=True)
            gazebo.stop()


if __name__ == "__main__":
    main()
