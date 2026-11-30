# llm_planner

LLM task planner for the warehouse fleet, based on CoMuRoS (arXiv 2511.22354, github.com/CoMuRoS/CoMuRoS).
Plain Python, no ROS yet. Built on branch `devvv` at 7cfedbf.

- **Step 1:** fleet config, places and boxes, plan schema, hallucination checker, messages, ground truth.
- **Step 2:** the Task Manager prompt (static + dynamic part).
- **Step 3:** the Task Manager: LLM client (Gemini, Groq), checks, retries, call log, `tools/plan.py`.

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

## Places: one list for the planner and `go_to.py`

The planner uses the team's `Sim/ros_ws/src/warehouse_navigation/config/waypoints.yaml` (618 places,
the same list `go_to.py` drives to) plus the 5 places in `config/extra_places.json`. A name in both files
is an error. The team added the 5 places to `waypoints.yaml` (commit 8347770, not pushed yet). Until it is on `devvv`,
the planner takes them from `extra_places.json`; once it is, the loader uses `waypoints.yaml` and only
checks that both agree (same pose within 0.1 m).

- Every box has a place with its own name: item `box_c_012` is picked at place `box_c_012`.
- The prompt lists stations, docks, zones, the 36 racks and the robots' homes (47 lines). The 575 box
  places are left out, because each item line says where to pick it.

## Fleet (measured in Gazebo on 2026-11-21, sim time, robots without arms)

| Robot (= ROS namespace) | Skills | Payload | Footprint | Home (spawn) |
|---|---|---|---|---|
| husky1 + UR10e arm (picking simulated, reach rule 1.3 m) | navigate, pick, place, carry | 12.5 kg | 1.00 × 0.69 m | (−1.5, 2.0) |
| husky2 | navigate, carry | 75 kg | 1.00 × 0.69 m | (−1.5, 4.0) |
| jackal1 | navigate, carry | 20 kg | 0.52 × 0.44 m | (−5.5, 4.0) |

Speeds: max 0.8 m/s (MPPI), about 0.5 m/s average on long trips; the collision monitor slows robots to
0.5 m/s within 25 cm of an obstacle. All rack aisles are 1.97 m wide. No battery in the simulation.
The `sort` skill and `sort_items` function stay for a stationary arm that may be added later.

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

Two messages per call, about 2,700 tokens in total for S1/S2/S4:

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
- Chat history = whole current mission; all 36 racks listed (team decision, 2026-11-21). Revisit only if free-tier limits are too tight.
- Arms: added later by the team. Until then husky1 assumes a UR10e (12.5 kg), husky2 and jackal1 have none. Picking has no gripper, so it is simulated.
- The 1.3 m pick-height rule for husky1 is agreed, not measured.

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
