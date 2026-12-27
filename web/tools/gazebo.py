"""Starts and stops everything a mission needs to really run: Gazebo with the three robots, the backend, its database.

The project's checkout is only read. Its Sim and backend folders are copied to web/.gazebo/code and run from there, so
building and logging never touch the checkout. Only containers started here are ever stopped.
"""

import contextlib
import fcntl
import os
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

HOME = Path(__file__).resolve().parents[1] / ".gazebo"
CODE, LOGS, IDS = HOME / "code", HOME / "logs", HOME / "ids"
API = Path(__file__).resolve().parent / "robots_api.py"
FLEET, FLEET_IMAGE, BACKEND_IMAGE = "cyberscape-fleet", "cyberscape/ros-humble:bridge", "cyberscape/backend-tests"
IMAGES = (FLEET_IMAGE, BACKEND_IMAGE, "postgres:16-alpine", "redis:7-alpine")
ROBOTS = ("husky1", "mir1", "jackal1")
ROS = "source /opt/ros/humble/setup.bash; source /opt/ros2_robots/install/setup.bash; source /main/ros_ws/install/setup.bash; "
STEPS = ("code", "gazebo", "robots", "planner")
# as the project's own Gazebo runs (tests/run_gazebo_l.sh)
SETTINGS = {
    "ROBOT_CARGO": "1", "NAV_KEEP_FREE_ROUTE": "1", "FIXED_BOXES_UNPICKABLE": "1", "ROSBRIDGE_WS_URL": "ws://localhost:9090",
    "CAMERA_PICTURE_DIR": "/pictures", "PYTHONPATH": "src", "PYTHONDONTWRITEBYTECODE": "1", "HOME": "/tmp", "OPENAI_API_KEY": "",
    # those runs have no heartbeat check. With the default 10 s, one short gap would shut a robot out for good
    "HEARTBEAT_TIMEOUT_S": "15", "HEARTBEAT_QUARANTINE_S": "120",
}  # fmt: skip


class Problem(Exception):
    """Something to tell the person, in plain words."""


class Stopped(Exception):
    pass


def run(*command, timeout=60, **more):
    return subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, **more)


def port_open(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Gazebo:
    def __init__(self, source, window=True, planner="auto"):
        self.source, self.window = Path(source).resolve(), window and bool(os.environ.get("DISPLAY"))
        env = self.source / "backend" / ".env"
        # only whether a key is there; the value goes from the file to the container and is never read here
        paid = env.is_file() and bool(re.search(r"^\s*AWS_ACCESS_KEY_ID\s*=\s*\S", env.read_text(encoding="utf-8"), re.M))
        self.planner = ("claude" if paid else "rules") if planner == "auto" else planner
        self.env = env if self.planner == "claude" and env.is_file() else None
        self.lock, self.change = None, threading.RLock()
        self.state, self.step, self.awake, self.error, self.since = "off", None, set(), None, time.time()
        self.halt, self.worker, self.fleet, self.backend = threading.Event(), None, None, None
        self.missing = self.find_missing()

    def find_missing(self):
        if not (self.source / "Sim/gzScripts/runFleetBridge").is_file() or not (self.source / "backend/src/fleet_services.py").is_file():
            return f"The project's code is not in {self.source}. Give its folder with --code."
        for tool in ("docker", "rsync"):
            if not shutil.which(tool):
                return f"{tool} is not installed on this computer."
        try:
            have = run("docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}")
        except subprocess.TimeoutExpired:
            return "Docker does not answer."
        if have.returncode:
            return "Docker does not answer."
        names = {name.removesuffix(":latest") for name in have.stdout.split()}
        lack = [i for i in IMAGES if i not in names]
        return f"These Docker images are not on this computer: {', '.join(lack)}." if lack else None

    def info(self):
        with self.change:
            return {"can": not self.missing, "why": self.missing, "state": self.state, "step": self.step, "steps": STEPS, "awake": sorted(self.awake),
                    "error": self.error, "seconds": round(time.time() - self.since), "planner": self.planner, "window": self.window}  # fmt: skip

    def set(self, **values):
        with self.change:
            for k, v in values.items():
                setattr(self, k, v)

    # ---- on and off

    def start(self):
        with self.change:
            if self.missing:
                raise Problem(self.missing)
            if self.state in ("starting", "ready"):
                return
            if self.state == "stopping":
                raise Problem("Gazebo is still closing. Try again in a few seconds.")
            self.halt.clear()
            self.set(state="starting", step="code", awake=set(), error=None, since=time.time())
            self.worker = threading.Thread(target=self.work, daemon=True)
            self.worker.start()

    def stop(self):
        with self.change:
            worker = self.worker
            if self.state in ("starting", "ready"):
                self.set(state="stopping", step=None)
        self.halt.set()
        if worker and worker is not threading.current_thread():
            worker.join(90)

    def work(self):
        error = None
        try:
            self.take_lock()
            self.copy()
            self.open_gazebo()
            self.wake_robots()
            self.connect_planner()
            self.set(state="ready", step=None, since=time.time())
            self.watch()
        except Stopped:
            pass
        except Problem as problem:
            error = str(problem)
        except Exception as problem:  # noqa: BLE001 - shown on the page, whatever it is
            error = f"Starting Gazebo went wrong: {problem}"
        self.clean()
        self.set(state="failed" if error else "off", step=self.step if error else None, error=error, since=time.time())

    def wait(self, seconds):
        if self.halt.wait(seconds):
            raise Stopped

    def take_lock(self):
        """One Gazebo per computer; and whatever an earlier page server left running is closed first."""
        for folder in (CODE, LOGS, IDS, HOME / "pictures"):
            folder.mkdir(parents=True, exist_ok=True)
        lock = open(HOME / "lock", "w")  # noqa: SIM115 - held as long as Gazebo is open
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            lock.close()
            raise Problem("Another copy of this page has Gazebo open already.") from None
        self.lock = lock
        self.close_containers()
        names = run("docker", "ps", "-a", "--format", "{{.Names}}").stdout.split()
        if FLEET in names or port_open(9090):
            raise Problem("Another Gazebo is already open on this computer, maybe a test. Wait until it ends, then try again.")

    # ---- the four steps

    def copy(self):
        if shutil.disk_usage(HOME).free < 700e6:
            raise Problem("There is less than 700 MB free on the disk.")
        skip = ["--exclude=__pycache__", "--exclude=.env", "--exclude=*.egg-info", "--exclude=.*_cache"]
        jobs = {"Sim": ["/ros_ws/build", "/ros_ws/install", "/ros_ws/log", "/ros2_ws"], "backend": ["/camera_pictures", "/tests"]}
        for folder, leave in jobs.items():
            done = run("rsync", "-a", "--delete", *skip, *[f"--exclude={x}" for x in leave], f"{self.source / folder}/", f"{CODE / folder}/", timeout=300)
            if done.returncode:
                raise Problem(f"Copying the project's {folder} folder failed: {done.stderr.strip()[-200:]}")
        (CODE / "backend/.env").touch()
        self.wait(0)

    def container(self, name, *command, **more):
        cid = IDS / name
        cid.unlink(missing_ok=True)
        done = run("docker", "run", "--rm", "-d", "--cidfile", cid, *command, **more)
        if done.returncode:
            raise Problem(f"The {name} did not start: {done.stderr.strip()[-200:]}")
        return cid.read_text().strip()

    def open_gazebo(self):
        self.set(step="gazebo")
        self.database = self.container("database", "-p", "127.0.0.1::5432", "-e", "POSTGRES_USER=ops", "-e", "POSTGRES_PASSWORD=ops", "-e", "POSTGRES_DB=ops",
                                       "-v", f"{CODE / 'backend/sql/schema.sql'}:/docker-entrypoint-initdb.d/01-schema.sql:ro", "postgres:16-alpine")  # fmt: skip
        self.queue = self.container("queue", "-p", "127.0.0.1::6379", "redis:7-alpine")
        (IDS / "fleet").unlink(missing_ok=True)
        env = {**os.environ, "FLEET_IMAGE_ALLOW_OTHER": "1", "FLEET_CIDFILE": str(IDS / "fleet"), "ROS_DOMAIN_ID": os.environ.get("ROS_DOMAIN_ID", "42")}
        awake = ["systemd-inhibit", "--what=sleep:idle", "--who=Warehouse Missions", "--why=Gazebo is running"] if shutil.which("systemd-inhibit") else []
        with open(LOGS / "gazebo.log", "w") as log:
            self.fleet = subprocess.Popen([*awake, str(CODE / "Sim/gzScripts/runFleetBridge"), f"gui:={str(self.window).lower()}"],
                                          stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)  # fmt: skip
        self.until(lambda: port_open(9090), 900, "Gazebo did not open in 15 minutes.")

    def until(self, ready, seconds, late, every=1.0):
        end = time.time() + seconds
        while not ready():
            if self.fleet.poll() is not None:
                raise Problem("Gazebo closed by itself. The reason is in web/.gazebo/logs/gazebo.log.")
            if time.time() > end:
                raise Problem(late)
            self.wait(every)

    def wake_robots(self):
        awake = set()

        def ready():
            # one call for all three: each `ros2` start costs a second or two
            ask = "; ".join(f'(ros2 lifecycle get /{r}/bt_navigator 2>/dev/null | grep -q "^active" && echo {r}) &' for r in ROBOTS if r not in awake)
            with contextlib.suppress(subprocess.TimeoutExpired):
                awake.update(run("docker", "exec", FLEET, "bash", "-c", ROS + ask.replace("&;", "&") + " wait", timeout=40).stdout.split())
            self.set(awake=set(awake))
            return len(awake) == len(ROBOTS)

        self.set(step="robots")
        self.until(ready, 420, "The robots were not ready after 7 minutes.", every=2)

    def published(self, container, port):
        return run("docker", "port", container, f"{port}/tcp").stdout.splitlines()[0].strip()

    def connect_planner(self):
        self.set(step="planner")
        tables = ("docker", "exec", "-e", "PGPASSWORD=ops", self.database, "psql", "-h", "127.0.0.1", "-U", "ops", "-d", "ops", "-Atqc", "select to_regclass('public.robots') is not null")
        self.until(lambda: run(*tables).stdout.strip() == "t", 90, "The database did not start.")
        port, key = free_port(), secrets.token_hex(24)
        url = f"postgresql://ops:ops@{self.published(self.database, 5432)}/ops"
        values = {**SETTINGS, "REDIS_URL": f"redis://{self.published(self.queue, 6379)}/0", "LLM_PROVIDER": "bedrock" if self.planner == "claude" else "openai"}
        mounts = ["-v", f"{CODE}:{CODE}:ro", "-v", f"{API}:/robots_api.py:ro", "-v", f"{HOME / 'pictures'}:/pictures"]
        if self.env:
            mounts += ["-v", f"{self.env}:{CODE / 'backend/.env'}:ro"]
        # the key and the address go through the environment: a command line can be read by every program on the computer
        api = self.container("backend", "--network", "host", "-u", f"{os.getuid()}:{os.getgid()}", "-e", "AUTH_API_KEY", "-e", "DATABASE_URL",
                             *[x for k, v in values.items() for x in ("-e", f"{k}={v}")], *mounts, "-w", CODE / "backend", BACKEND_IMAGE,
                             "python3", "/robots_api.py", port, env={**os.environ, "AUTH_API_KEY": key, "DATABASE_URL": url})  # fmt: skip
        with open(LOGS / "backend.log", "w") as log:
            subprocess.Popen(["docker", "logs", "-f", api], stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)

        def ready():
            if not self.alive(api):
                raise Problem("The robots' system stopped while starting. The reason is in web/.gazebo/logs/backend.log.")
            try:
                ask = urllib.request.Request(f"http://127.0.0.1:{port}/robots", headers={"X-API-Key": key})
                with urllib.request.urlopen(ask, timeout=3) as answer:
                    return answer.read().count(b'"x":null') == 0
            except OSError:
                return False

        self.until(ready, 90, "The robots' system did not hear from all three robots.")
        self.api, self.backend = api, (f"http://127.0.0.1:{port}", key, url)

    def alive(self, container):
        return run("docker", "inspect", "-f", "{{.State.Running}}", container).stdout.strip() == "true"

    def watch(self):
        while True:
            self.wait(3)
            if self.fleet.poll() is not None:
                raise Problem("Gazebo was closed.")
            if not self.alive(self.api):
                raise Problem("The robots' system stopped. The reason is in web/.gazebo/logs/backend.log.")

    # ---- cleaning up

    def close_containers(self):
        mine = {f.name: f.read_text().strip() for f in IDS.glob("*") if f.is_file()}
        mine = {name: cid for name, cid in mine.items() if re.fullmatch(r"[0-9a-f]{64}", cid)}
        for some in (["backend"], ["fleet", "database", "queue"]):  # the backend first: it uses the others
            if ids := [mine[name] for name in some if name in mine]:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    run("docker", "stop", "-t", "8", *ids, timeout=80)
        for f in IDS.glob("*"):
            f.unlink(missing_ok=True)

    def clean(self):
        self.backend = None
        if not self.lock:
            return
        self.close_containers()
        if self.fleet:
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.fleet.wait(20)
            self.fleet = None
        self.lock.close()
        self.lock = None
