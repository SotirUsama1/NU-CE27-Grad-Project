# llm_planner: developer notes

LLM task planner for the warehouse fleet, based on CoMuRoS (arXiv 2511.22354, github.com/CoMuRoS/CoMuRoS).
Plain Python, no ROS yet. Built on branch `devvv` at 7cfedbf.

- **Step 1:** fleet config, places and boxes, plan schema, hallucination checker, messages, ground truth.
- **Step 2:** the Task Manager prompt (static + dynamic part).
- **Step 3:** the Task Manager: LLM client (Gemini, Groq), checks, retries, call log, `tools/plan.py`.
- **Step 4:** metrics: prompt versions in the log, one summary line per run, `tools/metrics.py`.
- **Step 5:** dispatcher + mock robots (no ROS): `tools/run_mission.py`.
- **Step 9:** Gazebo robots (`planner/gazebo_robot.py`) and `tools/run_gazebo_mission.py`: the LLM's plan runs go_to.py / pick.py in the simulation container.
- **Step 8:** offline benchmark runner `tools/run_benchmark.py` (resumable, N runs per scenario).
- **Step 7:** replanning loop: triggers, relevance filter, resume rule, scenarios 5A/5B/5C/6.

```bash
cd llm_planner
pip install "pydantic>=2" pytest pyyaml numpy scipy pillow
python3 -m pytest -q                 # 63 tests, no API key or network needed
python3 tools/show_prompt.py S2      # the exact prompt the LLM gets for scenario 2
python3 tools/build_boxes.py         # (from the repo root) only if the world changes
```

## Files

| File | What it is |
|---|---|
| `config/warehouse_fleet.json` | The fleet. First six keys are the CoMuRoS config format; `robot_specs`, `functions` and the file keys are ours. |
| `config/extra_places.json` | Places the planner needs that `waypoints.yaml` doesn't have yet: `packing_station_1`, `receiving_dock`, one home per robot. |
| `config/boxes.json` | All 575 boxes: mass, size, rack, level, height (generated from the world). |
| `planner/schemas.py` | `MissionPlan`: the JSON the LLM must return. |
| `planner/config.py` | `load_fleet()`, `check_plan()` (hallucination check), `check_program()`. |
| `planner/messages.py` | Task, stop, status, event, heartbeat, human and robot-brain messages; `go_to.py` status mapping. |
| `planner/prompts.py` | Static prompt (system message) + dynamic prompt (user message). |
| `benchmark/scenario.py` | Scenario format, `score(plan, scenario)`, `snapshot_for(scenario)`. |
| `benchmark/scenarios/S1,S2,S4.json` | Ground truth for scenarios 1, 2, 4, adapted from the GP I report. |
| `tools/build_boxes.py`, `tools/show_prompt.py` | Rebuild `boxes.json`; print a prompt. |
| `config/llm.json` | LLM settings: provider, model, temperature 0, retries, rate-limit waits. No keys. |
| `planner/llm_client.py` | Thin client for Gemini and Groq (OpenAI-compatible endpoints, standard library only). |
| `planner/task_manager.py` | Prompt → LLM → JSON → Pydantic → `check_plan` → up to 2 retries; mission chat; item lookup. |
| `planner/calllog.py` | One JSON line per LLM attempt in `logs/` (step 4 computes the metrics from it). |
| `tools/plan.py` | Ask the LLM for a plan for a scenario or a free command, and grade it. |
| `tools/metrics.py` | Result tables from `logs/*.jsonl`, per scenario, model and prompt version (`--csv` to save). |
| `planner/dispatcher.py` | Runs a plan: independent steps in parallel per robot, sequential steps after COMPLETED; heartbeat watchdog; stops on INTERRUPTED. |
| `planner/mock_robot.py` | Mock robots with the real pick rules and Gazebo-fitted timing; fault hooks (offline, stuck, no path). |
| `planner/robot_brain.py` | Plan step → `navigate_to` / `pick` / `place` calls (rule-based; LLM brain in step 6). |
| `planner/simclock.py` | Virtual sim-time clock: missions run instantly and always give the same timeline. |
| `planner/mission.py` | The replanning loop: dispatch → trigger → replan (resume rule) → dispatch, until done. |
| `planner/relevance.py` | Code filter for events before any LLM call (local recoveries and far-away events are dropped). |
| `tools/operator_console.py` | Type a sentence, see the plan, confirm, the robots carry it out (mock or Gazebo); type again mid-mission to replan. |
| `tools/run_gazebo_mission.py` | Step 9: plan a scenario and carry it out in Gazebo (`--container NAME`, `--robots`, `--dry-run`). |
| `tools/run_benchmark.py` | Step 8: runs every scenario N times (default 20), resumable, writes `logs/bench/<model>-<prompt>.md/.csv`. |
| `tools/run_mission.py` | Plan a scenario with the LLM (or `--reference`), run the whole mission on mock robots with replanning, grade it. |

## Places: one list for the planner and `go_to.py`

The planner uses the team's `Sim/ros_ws/src/warehouse_navigation/config/waypoints.yaml` (618 places,
the same list `go_to.py` drives to) plus the 5 places in `config/extra_places.json`. A name in both files
is an error. `devvv` (f0819a8) has the 5 places the planner needs (packing station, receiving dock, robot homes), so
`extra_places.json` is empty. If a name is ever in both files, the loader checks both agree (0.1 m).

- Every box has a place with its own name: item `box_c_012` is picked at place `box_c_012`.
- The prompt lists stations, docks, drop places, zones and the robots' homes (about 13 lines). Racks,
  shelf_box_ places and box places are left out: each item line names its exact pick place and gives
  distances. (The 36 racks were dropped after the LLM picked at `rack_a1_0` instead of `shelf_box_a_004`.)

## Fleet (Feature/Hetro-World dd6b88b: three different robots with UR arms and suction grippers)

| Robot (= ROS namespace) | Arm, payload | Shelf picks (easy boxes only) | Carry |
|---|---|---|---|
| husky1 | UR10e, 10 kg; the only one that lifts tall 8 kg boxes (floor only) | level 2, up to 4 kg, ≤ 0.6 m wide | above itself, any distance |
| mir1 | MiR-250 + UR10e, 10 kg (tall boxes: not tested on the MiR, so not allowed) | level 2, up to 4 kg, ≤ 0.6 m wide | above itself, any distance |
| jackal1 | UR3e, 3 kg | level 1, 2 kg | behind itself, at most 45 m per trip |

Rules come from `warehouse_gripper/scripts/pick.py` (PAYLOAD_KG, SHELF_LEVELS, TALL_BOX) and
`warehouse_nav/navigator.py` (MAX_CARRY_BEHIND_M). `place` puts the box on the floor behind the robot,
or, at `conveyor_west` / `conveyor_east` / `conveyor_south`, onto the belt (`--place --on-conveyor`).
A handoff goes through the floor: robot A puts it down, moves away, robot B picks it there. `conveyor_lineup_*`
are parking slots: never a drop place. On this branch `waypoints.yaml` has mir1's home `home_mir1`, and `extra_places.json` is empty.
Easy shelf boxes: `config/shelf_easy_boxes.yaml` (25 for husky1/mir1 on level 2, 23 for jackal1 on level 1; only
these boxes are dynamic in the world, so only these can be picked).
Speeds (about 0.5 m/s average, max 0.8 m/s) and footprints measured in Gazebo on 2026-11-21.

## What the checker replays (`check_plan`)

Besides names and skills, the plan is replayed step by step (where each robot is, which box it holds):
a pick happens at the box's current place (`shelf_box_...`, `box_...`, or where it was put down); only
easy shelf boxes of the robot's level; payload; tall boxes; one box at a time; place/carry only a held
box; no pick and place in one step; jackal1 at most 45 m per trip while holding a box; in a sequential plan, no
robot drives to a place where another robot still stands (they would collide); boxes go down only at a
drop place, station or dock (zone centres lie on 74 of 171 routes, and lidars can't see a box on the floor).

## Scenarios (rebuilt from real boxes)

| | Command | Correct answer |
|---|---|---|
| S1 | box from shelf A1 (`box_a_004`) → Packing Station 1, box from shelf D1 (`box_d_006`) → Receiving Dock | independent: husky1 and mir1, one box each |
| S2 | small box from the bottom shelf of rack A5 (`box_a_117`) → south end of the shipping conveyor | jackal1 alone (only it reaches level 1; 31.3 m < 45 m), onto the belt at `conveyor_south`. (On devvv S2 was a handoff: the Jackal could carry only 8 m.) |
| S4 | toolbox from the top shelf of rack A4 → the dock | infeasible: level 5 is not reachable by any arm |

## The plan JSON

```json
{"task_type": "sequential",
 "steps": [{"id": 1, "mode": "sequential", "robot": "husky1", "task": "Go to receiving_dock and pick box_a_147.",
            "skills": ["navigate", "pick"], "location": "receiving_dock", "item": "box_a_147", "resume": false}],
 "multirobot_list": ["husky1"], "singlerobot_list": [], "infeasible_reason": null, "note": null}
```

`task_type`: `independent` | `sequential` | `infeasible` | `no_action` (no `mixed`, team decision).

## Metrics from the checks

- **Shape error rate:** first LLM answers that fail Pydantic (`MissionPlan`).
- **Hallucination rate:** first answers that pass Pydantic but fail `check_plan()`.
- Up to 2 retries after an error; only the first answer is counted.
- Plans are graded by rules (`score`), not by exact text, and each scenario is run several times.

## The prompt (step 2)

Two messages per call, about 4,000 tokens in total for S1/S2/S4 (item lines include distances):

| Part | Role | Contents | Changes when |
|---|---|---|---|
| Static | system | role, robots (capabilities, morphology, skills), warehouse rules, how to plan, replanning rules, JSON format, 2 examples | the fleet or scenario rules change |
| Dynamic | user | time, places, mission items, robot states, task table, events, the whole chat of the current mission (cap 50 lines), the command or event | every call |

Follows CoMuRoS: a static part (rules, formats, planning and replanning logic) and a dynamic part
(command, chat history, robot status, task status, events). Every rule has a code comment saying which
CoMuRoS prompt section it comes from, or `[ours]`.

## Deviations from CoMuRoS (put these in the report)

- CoMuRoS merges the static and dynamic parts into one system message rebuilt on every call; we send two
  messages, and put the scenario configuration (robots, rules) in the static one because it doesn't
  change during a run.
- JSON + Pydantic instead of free text parsed with regex.
- No coordinated/team tasks, no Mixed tasks, no STOP steps (the replanner stops robots in code), no human
  in the fleet, no written reasoning before the plan.
- Task status adds PENDING (not started) to COMPLETED / IN PROGRESS / INTERRUPTED; resume rule extended.
- Steps carry `skills`, `location` and `item` so plans can be checked automatically.
- The robot brain returns a list of function calls (`RobotProgram`), never Python for `exec()`.
- Temperature 0 (the paper uses 0.5).

## Still open

- Heartbeat: every 1 s, OFFLINE after 3 s, both in SIM time (measured 2026-11-30: sim gaps 1.000 s, wall gaps 3.3 s at RTF 0.3). The dispatcher must also detect a frozen simulation (/clock stops).
- Chat history = whole current mission (team decision, 2026-11-21). Racks no longer listed (2026-12-07).
- Step 9 (robot code), from the Gazebo tests on 2026-12-07/08: a pick of a shelf box drives to its
  `shelf_box_` place; a pick of a box on the floor (after a handoff) uses `go_to.py --robot R --box B`,
  which parks ~1.1 m (Husky) / 0.85 m (Jackal) from the box's live Gazebo pose, facing it. The plan still
  names the place where the box was put down; the robot code uses the box's real pose. Only one robot at a
  time works at a rack (pick.py claims /rack_busy). pick.py can also put a box back onto a shelf
  (`--place --onto-shelf`); the planner doesn't use that yet.
- Navigation side, open: jackal1 creeps after driving (cause not found; parking every trip would stop it),
  and a Jackal holding a box got stuck next to a rack after a shelf pick on f9e602a.

## Step 3: run the Task Manager on your computer

1. Make the key file (once): `cp .env.example .env`, then put your keys in `.env`:
   ```
   GEMINI_API_KEY=...
   GROQ_API_KEY=...
   ```
   `.env` and `logs/` are in `.gitignore`. Never commit or paste your keys.
2. Check the model IDs in `config/llm.json` against AI Studio and the Groq console (they change often).
3. Run:
   ```bash
   python3 tools/plan.py S2 --dry-run                 # shows the request, sends nothing
   python3 tools/plan.py S2                           # one real call (Gemini by default)
   python3 tools/plan.py S2 --provider groq --runs 5  # 5 runs + summary
   python3 tools/plan.py --command "Bring box_a_147 to packing_station_1"
   ```

Each run prints the first answer's outcome (`ok`, `shape_error`, `content_error`, `api_error`), the
retries, LLM time (without rate-limit waits), tokens (prompt / completion / cached), the plan, and
for scenarios the grade (PASS or FAIL with reasons). Every attempt is appended to `logs/<date>.jsonl`.

**Design choices (put in the report):**
- JSON mode (`response_format: json_object`) on both providers; the strict schema mode is not used
  because it was reported ignored on Gemini's OpenAI-compatible endpoint and on Groq's gpt-oss-120b.
  Our own Pydantic + `check_plan` stay the real check.
- Temperature 0. Gemini 3 models can't turn reasoning off, so `reasoning_effort: low` (same on Groq gpt-oss).
- Rate limits: on HTTP 429/5xx the client waits (`retry-after`), up to 3 times, max 65 s each. Waiting
  time is logged apart, so replanning latency can be reported with and without it.
- Retries: the rejected answer and the list of errors go back to the LLM; max 2 retries.
- Items for a free command come from `find_items` (box names and rack names in the text). Basic: a
  command that names no box or rack gets no items.

**Unverified until the first real run:** the default model IDs, whether Gemini accepts
`reasoning_effort` together with JSON mode on this endpoint (if you get HTTP 400, set
`"reasoning_effort": null` in `llm.json`), and how many tokens Groq really caches.

## Step 4: metrics

Every LLM attempt in `logs/<date>.jsonl` carries a **prompt version** (`v1-e83bfec9`: the example set plus a
hash of the whole static prompt, so any change to rules, robots or examples gets a new tag), and every run
of `tools/plan.py` ends with one `run` line: scenario, model, prompt version, first-answer outcome, final
grade, retries, LLM time, waiting time, tokens. `tools/metrics.py` turns them into this table:

| Column | Meaning |
|---|---|
| pass | final plan passes the scenario's rules, after retries (planning success rate) |
| 1st ok / shape / halluc / api | outcome of the FIRST answer: right / format error / content error (hallucination) / call failed |
| retries | mean number of retries |
| llm s med (max) | LLM time per run without rate-limit waits (planning latency): median and worst |
| wait s | mean time waiting on rate limits or overload (free-tier cost, reported apart) |
| tokens (cached) | mean prompt + completion tokens per run, and the share of prompt tokens the provider cached |

Below the table: the most common first-answer mistakes per row (e.g. "no move-away", "pick at wrong place").
Runs logged before step 4 are rebuilt from their attempt lines: no grade, prompt version `untagged`.

**Prompt example sets** (`config/llm.json` `prompt_examples`, or `plan.py --examples`):
`v1` = the examples of every run up to 2026-12-08; `v2` = corrected parallel example + a handoff example
with the "move away" step. First experiment: S2 x 5 runs with `v1` and with `v2`.

```bash
python3 tools/plan.py S2 --provider groq --runs 5 --examples v1
python3 tools/plan.py S2 --provider groq --runs 5 --examples v2
python3 tools/metrics.py --scenario S2
```

Not yet measured here (need the dispatcher and robots, steps 5-10): task completion, execution success,
replanning correctness and latency, IoU against ground truth.

## Step 5: dispatcher + mock robots (no ROS)

```bash
python3 tools/run_mission.py S2 --provider groq          # LLM plan, then mock run with a timeline
python3 tools/run_mission.py S2 --reference              # the scenario's reference plan, no LLM call
python3 tools/run_mission.py S2 --reference --fault jackal1:offline_at=60
python3 tools/run_mission.py S2 --reference --fault husky1:stuck_on_step=5
python3 tools/run_mission.py S1 --reference --fault mir1:no_path_to=receiving_dock
python3 tools/metrics.py                                 # second table: missions
```

- **Dispatcher:** independent plan → each robot runs its own steps, robots in parallel; sequential plan →
  step k is sent only after step k-1 reports COMPLETED. Heartbeat watchdog (1 s / 3 s, sim time) marks a
  silent robot OFFLINE. On the first INTERRUPTED step it stops sending steps, saves the task table **as it
  was at that moment** (the replanner's input in step 7), sends STOP to robots still working, and returns.
- **Mock robots** use the same messages as ROS will (sent as JSON and parsed back), the rule-based robot
  brain, the real pick rules, and timing fitted to the Gazebo handoff test of 2026-12-07:
  drive 15 s + distance / 0.3 m/s (half speed with a box hanging behind), shelf pick 70 s, floor pick 35 s,
  place 28 s. S2's reference plan takes 392.7 s on the mocks; the same mission in Gazebo took about 390 s.
  Two robots cannot stand on one place (Gazebo test 2026-11-30).
- **Faults** for the replanning scenarios: `offline_at=<s>` (5C), `stuck_on_step=<n>` (Nav2 gives up, 5B),
  `no_path_to=<place>` (5B).
- **Virtual clock:** missions run instantly, in exact sim seconds, with the same timeline every time.
  `--pace 0.02` slows it to 50x real time to watch.
- **Mission metrics** (second table of `metrics.py`): completed / interrupted, mission time (sim), parallel
  work (robot-seconds per mission second: 1.0 = one robot at a time), steps done.

## Step 7: replanning

```bash
python3 tools/run_mission.py S5B --provider groq --runs 3          # faults come with the scenario
python3 tools/run_mission.py S5C --reference --provider groq       # start from the reference plan
python3 tools/metrics.py                                            # 'replan' rows + missions table
```

The four triggers (GP I report, CoMuRoS): **INTERRUPTED** step, **relevant event**, **heartbeat timeout**
(robot OFFLINE), **human command**. On a trigger the dispatcher stops the robots and saves the task table
as it was (the failed step shows INTERRUPTED, steps that were running show IN_PROGRESS). The mission
runner then asks the LLM with the current world (robot places, boxes held or put down, who is offline),
the task table, the events and the mission chat. The answer is checked by `check_plan` (replayed from
the current world) and `check_replan` (the CoMuRoS **resume rule**: after an event, every robot that was
IN_PROGRESS must continue that work first, with `"resume": true`; `resume` only for such robots; not
enforced after a human command, which may change a robot's task). The robots wait while the LLM answers
(its time is added to the mission's sim time). `infeasible` ends the mission as FAILED with the reason;
`no_action` continues the interrupted plan; at most 3 replans.

**Relevance filter** (`planner/relevance.py`, in code, before any LLM call): local Nav2 recoveries and
events that no remaining step's robot, place or item touches are dropped; this is what keeps the cloud
re-evaluation count down (scenario 5A: 2 events, 0 LLM calls).

| Scenario | Fault or event | Correct result |
|---|---|---|
| S5A | husky1 recovers locally from an obstacle; a person far away | 0 replans, both events filtered, +20 s |
| S5B | husky1's Nav2 gives up while carrying its box | 1 replan; mir1 resumes; husky1 retries; both delivered |
| S5C | mir1 offline at 20 s (heartbeat timeout) | 1 replan; husky1 resumes and takes over mir1's box |
| S6 | human at 120 s: cancel the D1 delivery, mir1 home | 1 replan; box A delivered, box D stays, mir1 at home |
| S5C2 | jackal1 offline at 60 s on S2 (only it reaches level 1) | 1 replan answering infeasible; mission FAILED with the reason |

New checks from this step: a robot may not be sent to a place where an OFFLINE robot stands (it never
moves); a robot stopped while driving ends at the nearer of its start and goal.
