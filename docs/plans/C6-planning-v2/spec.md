# Feature Specification: C6 — Planning v2 (MVC refactor, compact commands, LLM-vs-rules benchmark)

**Feature dir**: `docs/plans/C6-planning-v2/` · **Created**: 2026-12-11 · **Starting state**: `final_state` at
`18bc8d6` (devvv2 + devvv merged), `tests/` untracked · **Rules**: `constitution.md`

## Questions

1. On which kinds of mission does the LLM planner do what a rule planner cannot? Measured on mission text that
   nobody tuning either planner has seen.
2. Does a compact command set (`PICK`, `PLACE`, `INSPECT`) cut the planner's output and latency without losing
   plan correctness?
3. Can the backend follow the MVC rules and the 100-line limit with no change in behaviour?

## Why

- The planner writes every mechanical step itself: "go to the box" before every load, "go to the zone" before
  every inspection. A 10-step plan is about 900 output tokens and 55 s on the local model. It also forgets
  steps: in the 2026-12-09 pilot `EASY_SWAP` was rejected three times because the scout's `INSPECT_ZONE` had no
  `NAVIGATE_TO` before it. The rule was in the prompt and in the worked example.
- `WAIT_FOR_LOAD` / `WAIT_FOR_UNLOAD` are a timed sleep (`dispatcher.py`, `LOAD_UNLOAD_DELAY_S`); no backend
  command picks or places anything.
- The rule planner (M0, `regex_intent`) understands two sentence shapes: "move X from A to B" and "go to A".
  Any benchmark comparison against it is unfair to the rules and proves nothing.
- `EASY_SWAP` / `PLAN_SWAP` swap no boxes; they move the inspection gate to the other shipment.
- 20 of the 52 `src/` files are over 100 lines (largest: `RosBridgeStore.py` 1,033, `dispatcher.py` 741,
  `TaskModel.py` 728). Several single functions are over 100 lines.

## Measured facts (2026-12-11, local Ollama `qwen2.5:7b-instruct`, GPU)

| Fact | Value |
|---|---|
| Planner prompt, EASY case | 3,876 tokens |
| Reading it: first call / same prompt again / same system prompt, other mission | 5.6 s / 0.05 s / 0.13 s |
| Writing a 902-token answer | 54.6 s (16.5 tokens/s) |
| Retries | `temperature 0`: the same input gives the same answer. The 2026-12-09 attempts 2 and 3 were byte-identical |
| Backend tests on `final_state` | 303 passed, 1 failed (`evidence.schema.json` never committed) |

Conclusion: answer length sets the latency. Prompt caching saves at most about 5 s per call, and Ollama already
does it.

## Fixture facts (from `data/box_catalog.json`)

| Box | Rack, level | Mass | Depth × width | Who can take it |
|---|---|---|---|---|
| A-037 | rack_a2_1, 2 | 2 kg | 0.40 × 0.50 m | husky1, husky2 |
| D-006 | rack_d1_0, 2 | 2 kg | 0.40 × 0.50 m | husky1, husky2 |
| D-001 | rack_d1_0, 2 | 4 kg | 0.40 × 0.85 m | nobody (too wide) |
| D-003, D-005 | rack_d1_0, 2 | 8 kg | 0.78 × 0.60 m | nobody (too deep) |
| C-001 | level 2 | 8 kg | 0.78 × 0.60 m | nobody (too deep) |
| C-107 | off-rack | 8 kg | – | husky1 only (10 kg limit) |
| A-009 | rack_a1_0, 1 | 2 kg | 0.40 × 0.50 m | inspection spot for jackal1 |

A-037 and D-006 are the same size on the same level, so each fits the other's spot (exchange case).

## User stories

### US1 — Backend follows MVC and the 100-line limit, same behaviour (P1)

- AC1: No `.py` file in `src/` or `benchmarks/` is over 100 lines; `regression_tests/test_file_size.py` enforces it.
- AC2: Imports follow the constitution's direction. A test checks the layer folders' imports.
- AC3: The refactor gates in the constitution (§3) pass after every refactor commit.
- AC4: `stores/agents` is gone. Its planning logic is in `controllers/planning/`, the LLM client and prompt
  rendering are in `stores/llm/`, and the mission worker is in `tasks/`.

### US2 — Compact commands (P1)

The planner writes `PICK(box)`, `PLACE(box, at)` and `INSPECT(at)`. The backend expands them into today's
tasks, so the dispatcher, the database and sim_mock do not change.

- AC1: `PICK b` expands to `NAVIGATE_TO b` + `WAIT_FOR_LOAD b`. `PLACE b at X` expands to `NAVIGATE_TO X` +
  `WAIT_FOR_UNLOAD X`. `INSPECT X` expands to `NAVIGATE_TO X` + `INSPECT_ZONE X`. Each box gets one affinity
  group, the scout gets one, and the capability comes from the command.
- AC2: `after` on a `PICK` gates the start of that box's work. `after` on a `PLACE` gates only the loaded trip.
  These are the two kinds of waiting in C5.
- AC3: For each existing EASY case, the hand-written compact plan expands to the same tasks as today's control
  DAG.
- AC4: The validator rejects: a box whose `PICK`s and `PLACE`s do not alternate in dependency order (PICK,
  PLACE, PICK, PLACE…; a one-robot exchange picks a box twice); `at: slot:<box>` without an `after` on that
  box's `PICK`; an unknown box or place; a box nobody can take.
- AC5: The old step format still works, behind the prompt variant `c5_easy`, so the old and new formats can be
  compared.

### US3 — Static prompt first, facts looked up by code (P1)

- AC1: The new prompt's system message is byte-identical for every mission. Fleet state, facts and the mission
  text come after it.
- AC2: When the text names a rack or a rack and level, the code adds every box there with its level, mass, size
  and who can take it. The model chooses among them; the code chooses nothing.
- AC3: No tool calling. Each lookup would cost output tokens and a round trip, and a 7B model is unreliable
  with tools.

### US9 — The planner knows what each robot can do and what is happening now (P1)

Today the planner gets each robot's capabilities and specs as raw JSON, plus status, node and blocked places.
It does not know what a robot holds, where a box is now (the backend never updates a box's place after a
move), which shelf spots are free, or which rack a robot is working at. The jackal has an arm (UR3e, 3 kg,
shelf level 1, the only robot that reaches level 1 in the Sim), but no carry capability in
`data/fleet_specs.json`, so no plan can give it a box.

- AC1: **Capability card per robot, in the static part of the prompt**, generated from `data/fleet_specs.json`
  (one source, drift-tested against the Sim): the commands it can run and its limits in plain words, e.g.
  "husky2: PICK/PLACE boxes up to 5 kg, shelf level 2, at most 0.5 m deep and 0.6 m wide; no INSPECT".
  A robot's card shows what it is built to do, even before the backend can execute all of it on the real robot.
- AC2: **Live state per call, at the end of the prompt**: per robot its status, node, the box it holds (or
  none) and the mission it is busy with; per box the mission names (or the rack it names) its current place
  and level; free spots on the racks the mission names; blocked places; racks a robot is working at now.
- AC3: The backend keeps that state: the box a robot holds (from completed loads not yet unloaded), each box's
  current place (catalog place, then the last unload), and shelf occupancy (catalog spots minus boxes taken
  plus boxes placed). sim_mock first; Gazebo reads it from the Sim in phase L.
- AC4: The live part stays short (target under 600 tokens for the S1–S9 missions) and the static part stays
  byte-identical across missions, so the prompt cache holds. Both are measured in F3.
- AC5: Capabilities are derived from parts (D12): a platform that holds cargo gives `CARRY` (limit: platform
  payload), an arm gives `ARM` (limits: arm payload, shelf levels, box size, shapes), an inspection sensor gives
  `INSPECT`. `PICK`/`PLACE` by a robot itself need `CARRY` and `ARM`; the specs filter by mass, level and size.
  The jackal's arm counts, so level-1 boxes become possible. A carrier without an arm (`CARRY` only) is
  representable now; being loaded by another robot or a person (a hand-over command) is later work.

### US4 — Scenario ladder S1–S9 (P1)

| ID | Kind | Dev example | Correct outcome |
|---|---|---|---|
| S1 | plain | "Move A-037 to the dock." | PICK A-037, PLACE dock |
| S2 | same meaning, other words (English, Arabic, mixed) | "ودّي A-037 الـ dock" | as S1 |
| S3 | description instead of a name | "Take a box we can carry from level 2 of rack D1 to the truck." | D-006 only |
| S4 | choice by fleet (existing PLAN_PARALLEL) | "The truck needs one of C-001 or C-107; pick the one we can handle." | C-107 |
| S5 | two kinds of waiting (existing EASY_PARALLEL, renamed TRUCK_GATE, SEQUENTIAL) | as today | gate on the right step |
| S6 | exchange | "Swap the places of A-037 and D-006." | two robots: each PLACE after the other box's PICK; one robot: via a free spot |
| S7 | partly possible | "Send A-037 and C-001 to the truck." | A-037 runs; C-001 rejected with the reason (depth 0.78 m) |
| S8 | failure with context | "Bring A-037 or D-006 to the dock, whichever is quicker." + `pick_fail` on the first PICK | retry, husky2 takes it, or switch to the other box; the rule supervisor has only RETRY / ESCALATE |
| S9 | combination | "Send a box we can carry from level 2 of rack D1 to the truck after the scout checks it, and A-037 to the dock at the same time." | S3 + S5 + parallel |

- AC1: Each kind has 3 dev texts and an expectation in `benchmarks/`.
- AC2: `EASY_SWAP` → `EASY_PARALLEL_TRUCK_GATE`, `PLAN_SWAP` → `PLAN_PARALLEL_TRUCK_GATE`; old results stay
  readable.

### US5 — A fair rule planner and a held-out set (P1)

- AC1: **M0+**: a rule planner written against the dev texts of S1–S9, time-boxed to one working day, emitting the
  same compact format, through the same expansion and validator. Its commit hash is recorded when it is frozen.
- AC2: **Held-out set**: about 20 missions written by two or three people outside the work, from a one-page
  brief (map, fleet, kinds of mission; no prompts, no rules). Expectations are written before any run.
- AC3: The report has one row per arm (M0, M0+, LLM old format, LLM compact) and one column per kind, for dev
  and held-out, with plan correctness, run correctness, output tokens and latency.

### US6 — Partial plans (P2, the one schema change)

- AC1: The plan gains `rejected: [{item, reason}]`. A mission with some steps and some rejected items runs its
  steps and records the rejections. The mission ends as `COMPLETED_PARTIAL`.
- AC2: A rejection without a reason the validator can check (a fleet fact) is itself rejected.

### US7 — Pick failure in sim_mock (P2)

- AC1: Fault `pick_fail` makes a chosen `WAIT_FOR_LOAD` return `NOT_REACHABLE` (later also `DROPPED`).
- AC2: The supervisory step runs on it as it does on a Nav2 abort, and sees the mission text and the plan.

### US8 — Real PICK and PLACE on the robots (P3, after this iteration's report)

`PICK` / `PLACE` call `go_to.py` and `pick.py` over rosbridge and return their status (`CARRYING`,
`NOT_REACHABLE`, `TOO_HEAVY`, `DROPPED`, `PLACED`, `PLACED_BADLY`). `pick.py` gains `--spot` so an exchange can
put a box on a named spot. The husky1 carry failure (open since 2026-12-10) is not fixed by this.

## Success criteria

- SC-001: US1 AC1–AC4 hold; refactor gates pass on every refactor commit.
- SC-002: On the EASY cases the compact format halves output tokens or better, with plan correctness no lower
  than the old format.
- SC-003: The report of US5 AC3 exists for dev and held-out, every arm, every kind, with each call's raw messages
  saved.
- SC-004: No result is left out because it favours one arm.

## Out of scope

Tool calling; cloud models; changing how the dispatcher picks a robot (first idle eligible robot today; nearest
robot is a later change); the husky1 navigation failures; new hardware behaviour beyond `--spot`.

## Open questions

- ~~O1~~ Decided 2026-12-11 (Mahmoud agreed, via the user): move `stores/agents` into `controllers/planning`, `stores/llm` and `tasks/`
  (US1 AC4). Without it, the refactor splits files in place.
- ~~O2~~ Decided 2026-12-11: two held-out sets, reported apart: one by Claude (written after the prompt and M0+
  are frozen, so less independent), one by the user and classmates by hand.
- O5: What "to the truck" means. In the Sim the truck is loaded by the dock conveyor: robots put boxes on the
  conveyor's LOAD point and never reach the truck. The backend has `dock` and `truck` as two drop-off nodes
  (C5). Decided 2026-12-11: fix it first in F4 (T015a), then test it in F6 and phase L.
- O3: `evidence.schema.json` is committed by Mahmoud, or the test that reads it is marked as needing it.
- ~~O4~~ Decided 2026-12-11: capabilities come from a robot's parts, not from its name (D12). Adding a robot
  model means describing its parts in `data/fleet_specs.json`; nothing else changes.
