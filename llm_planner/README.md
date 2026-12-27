# llm_planner: how to run it

Type a plain sentence ("Bring the box from shelf A1 to Packing Station 1"). A cloud LLM turns it into a
checked plan for the robots husky1, mir1 and jackal1, and the robots carry it out, either as mock robots in
Python or as the real robots in the Gazebo warehouse. The planner comes from branch `llm-hetro`; the world, the robots
and their settings are those of `peter_dd6b88b_merge`.

Developer notes (files, checker rules, prompt, deviations from CoMuRoS) are in [NOTES.md](NOTES.md).

## 1. One-time setup

On Ubuntu, from the repository root:

```bash
cd llm_planner
python3 -m venv ~/llm-venv && source ~/llm-venv/bin/activate      # optional, but keeps things clean
pip install "pydantic>=2" pytest pyyaml numpy scipy pillow
cp .env.example .env
```

Open `llm_planner/.env` and paste your key after `GROQ_API_KEY=`. A free key comes from
https://console.groq.com/keys. `GEMINI_API_KEY` is optional (a second, slower backend).
**Never commit `.env` or paste the key anywhere else**; git already ignores the file.

Check that everything works (no key or network needed):

```bash
python3 -m pytest -q          # all tests should pass
```

## 2. The console with mock robots (no Gazebo)

The quickest way to try commands. The robots are simulated in Python, about 5 times faster than real time.

```bash
cd llm_planner
python3 tools/web_console.py --provider groq
```

When the terminal prints `open http://localhost:8765`, open that address in a browser.

1. Type a sentence, or click one of the example commands, and press **Send** (or Enter).
2. The plan appears with its type (**independent**, **sequential** or **infeasible**). Check it, then press
   **Run this plan**, or **Cancel**.
3. Watch the robot cards: where each robot is, what it holds, what it is doing.
4. While the robots work you can type a change ("take it to the Receiving Dock instead"); the plan is redone.

Stop the console with **Ctrl+C** in its terminal. The terminal version takes the same options:
`python3 tools/operator_console.py --provider groq` (type `status`, `help` or `quit`).

## 3. Gazebo

### 3a. Start the world with the three robots

This branch uses the fleet of `peter_dd6b88b_merge`, unchanged: one command starts the container, Gazebo, husky1,
mir1, jackal1 and their Nav2. In a terminal on the host, from the repository root:

```bash
FLEET_IMAGE_ALLOW_OTHER=1 ROS_DOMAIN_ID=42 Sim/gzScripts/runFleetBridge gui:=true
```

- The container is called `cyberscape-fleet`. Only one can run at a time: `docker ps` must not show one already
  (the mission website starts its own).
- `FLEET_IMAGE_ALLOW_OTHER=1`: the script asks for one exact build of the image `cyberscape/ros-humble:bridge`;
  this lets it use the build that is on your machine.
- `gui:=false` (or nothing) runs without the Gazebo window.
- Start places: husky1 (-1.5, 2.0), mir1 (-1.5, 4.0), jackal1 (4.0, 7.5).

The robots start one after another. Leave the terminal open; Ctrl+C in it stops everything.

**A fresh world later:** Ctrl+C, wait until the container is gone from `docker ps`, and run the command again.

Rules that matter:

- **Always start a fresh world.** Never use Gazebo's *Reset World*: it leaves robots and boxes in a state the
  planner does not expect.
- **Launch each robot once.** A robot launched twice gets two pose estimates and drives badly.
- Gazebo runs at about 0.28× real time, so a 5-minute mission takes about 15–20 minutes.

### 3b. The console with the Gazebo robots

```bash
cd llm_planner
python3 tools/web_console.py --provider groq --container cyberscape-fleet --robots husky1 mir1 jackal1
```

It first checks Gazebo (`checking Gazebo...`). Then open http://localhost:8765 as in section 2; the header says
**Gazebo robots**. If it prints `NOT READY`, read the reasons:

| Message | What to do |
|---|---|
| `no answer on /gazebo/model_states` | Gazebo is not running in the container: start the world (3a). |
| a robot is not near its start place, or a box is not on its shelf | The world was used before: start a fresh one. |
| a robot launched twice (two EKF nodes) | Restart the world and launch each robot once. |

### 3c. One scenario in Gazebo, without the console

```bash
python3 tools/run_gazebo_mission.py S1 --provider groq --container cyberscape-fleet --robots husky1 mir1
```

S1 = two robots in parallel, S2 = jackal1 to the conveyor, S3 = two zones, S2H = handoff.
S1H and S7B1 to S7B5 need the box C-107, which is fixed in place in this world: they run with mock robots only.
`--dry-run` prints the commands without moving anything.

## 4. What you can ask

Shelves with boxes the robots can pick: **A1–A5, D1, D2, D5**. Zones B and C have none on their shelves
(the planner answers "Cannot be done" and says why). The big box **C-107** is fixed in place in this world, so it is
refused too.

Places: Packing Station 1, the Receiving Dock, the truck, the west / east / south conveyor, Zones A–D, each
robot's home.

- "Bring the box from shelf A1 to Packing Station 1"
- "Bring the box from shelf A1 to Packing Station 1 and the box from shelf D1 to the Receiving Dock"
- "Bring the box from shelf A1 to Packing Station 1, the box from shelf D1 to the Receiving Dock and the small box
  from the bottom shelf of rack A5 to the south conveyor"
- "Send one robot to Zone A and another to Zone D"
- "Bring the box from shelf C1 to Packing Station 1" (refused: tall boxes on a shelf)
- "Bring the big box C-107 to Packing Station 1" (refused: fixed in place)

## 5. Problems

| Problem | Cause and fix |
|---|---|
| `Address already in use` | Another console is still running: Ctrl+C it, or `pkill -f tools/web_console.py`, or add `--port 8766`. |
| `HTTP 413 ... tokens per minute (TPM)` | The request was too big for Groq's free tier (8,000 tokens a minute): use a shorter command. |
| `... tokens per day (TPD)` | Groq's daily free limit is used up; it resets at about 08:40 Cairo time. Or use `--provider gemini`. |
| `HTTP 401` | The key in `.env` is wrong or missing. |
| A mission is very slow | Normal in Gazebo (0.28× real time). Robots sometimes stall; the planner retries a drive once by itself. |

## 6. The benchmark (optional)

```bash
python3 tools/run_benchmark.py --provider groq --runs 20      # every scenario, resumable; results in logs/bench/
python3 tools/run_scaling.py --provider groq --runs 3          # fleets of 2 to 12 robots
python3 tools/metrics.py                                       # tables from the logs
```

The free tier allows about 200,000 tokens a day (about 30 plans), so a full benchmark takes several days.
