# Implementation Plan: C6 — Planning v2

Spec: `spec.md`. Rules: `constitution.md`. Order (decided 2026-12-11): safety net (R0, done), features (F),
robots (L); the full refactor waits. A feature that must change a file over 100 lines splits that file first
("refactor on touch"); new code goes in new small files.

## Decisions

| # | Decision | Why |
|---|---|---|
| D1 | Features before the full refactor; refactor on touch | The benchmark answer comes first; files outside the planning path (ROS bridge, dispatcher, task model) wait, and so do conflicts with Mahmoud's work |
| D2 | Split in place first (R1–R2), move between layers second (R3) | A split and a move in one commit hide behaviour changes |
| D3 | Baseline recorded before any change: pytest pass/fail set, M0 twelve cases, CONTROL_* on EASY (`runs/baseline/`) | The refactor gates compare against it |
| D4 | Compact commands expand to today's primitives (`stores/agents/compact/expand.py`, D11) | Dispatcher, database and sim_mock unchanged; old and new plans run on the same executor |
| D5 | Group per box and capability per command are derived, not written by the model | The model writes only decisions; the forgotten-step error cannot happen |
| D6 | New prompt variant `compact`; `default` and `c5_easy` stay | Old vs new format is one benchmark arm each |
| D7 | Facts by code lookup in the prompt, no tool calling | Measured: latency is set by answer length (spec, Measured facts) |
| D8 | M0+ uses the same compact format, expansion and validator as the LLM | The arms differ only in who writes the plan |
| D9 | Benchmark expectations, held-out texts and M0+ rules live in `benchmarks/`; `src/` never imports them | Constitution §4 |
| D10 | `COMPLETED_PARTIAL` and `rejected` are the only schema changes (F5) | Smallest change that lets a plan be partly feasible |
| D12 | `data/fleet_specs.json` describes parts (`platform`, `arm`, `sensors`); a loader derives the capability list and the flat specs the database and SQL use today | A new robot model is data, not code; SQL eligibility unchanged |
| D11 | Compact-plan code lives in `stores/agents/compact/` until R3 moves all planning to `controllers/planning/` | The hook is in `stores/agents`; a store importing a controller would break the layer rule |

## Compact plan format

```json
{"summary": "D-006 to the truck after the check, A-037 to the dock",
 "rejected": [],
 "steps": [
  {"id": "check", "do": "INSPECT", "at": "truck"},
  {"id": "a037",  "do": "PICK",  "box": "box_a_037"},
  {"id": "a037p", "do": "PLACE", "box": "box_a_037", "at": "dock"},
  {"id": "d006",  "do": "PICK",  "box": "box_d_006"},
  {"id": "d006p", "do": "PLACE", "box": "box_d_006", "at": "truck", "after": ["check"]}]}
```

A `PLACE` depends on the latest `PICK` of its box without saying so. `after` on a `PLACE` gates the loaded trip.
`at: "slot:box_d_006"` means the spot D-006 sat on. Estimated size: about 170 output tokens against 902 today.
This is an estimate; F3 measures it.

## Target layout (`backend/src`)

```
routes/                      views (unchanged layout; files already small)
controllers/
  mission/ robot/ override/  today's controllers, split per action where over the limit
  planning/
    schema/                  plan records: DAGStepSpec, PlannedMissionDAG, compact format
    grounding/               names → node IDs
    validate/                order, groups, domain steps, fleet fit, box rules, validate_dag
    expand/                  compact → primitive steps (new)
    rules/                   M0 regex_intent (M0+ rules live in benchmarks/)
    recovery/                dag_recovery, supervisory decision
    persist/                 plan_steps, task creation (was execution.py)
    graph/                   LangGraph wiring and nodes
  dispatch/                  decisions taken out of tasks/dispatcher (segment plan, primitive results)
models/
  task/ mission/ robot/      one file per query group (claim, create, patch, status, failures, read)
stores/
  llm/                       client, JSON extraction, prompts/ (templates + rendering)
  ros/                       messages, pose math, connection, subscriptions, navigate, path action, leases
  redis/ topo/               split per concern
tasks/
  dispatcher/ heartbeat/ mission_worker/   loops only
helpers/                     config, dependencies, fleet and box catalog readers
```

## Big files and their splits

| File (lines) | Becomes |
|---|---|
| `stores/ros/RosBridgeStore.py` (1,033) | `stores/ros/`: `status.py` (GoalStatus, results), `messages.py` (builders), `pose.py`, `connection.py`, `subscriptions.py`, `arrival.py`, `navigate_pose.py`, `navigate_node.py`, `path_action.py` (split: the function is 106 lines), `leases.py`, `callbacks.py`, `store.py` (thin facade) |
| `tasks/dispatcher.py` (741) | `tasks/dispatcher/` loop, pubsub, sweep, cancel; `controllers/dispatch/` claim, execute, primitives, inspection, reserved navigation, segments |
| `models/TaskModel.py` (728) | `models/task/`: `claim.py` (`_claim_candidate` is 106 lines: split), `create.py`, `batch.py`, `patch.py` (`_apply_dag_patch` 115 lines: split), `status.py`, `failures.py`, `read.py` |
| `stores/agents/validator.py` (460) | `controllers/planning/validate/`: `order.py`, `groups.py`, `domain_step.py`, `fleet_fit.py`, `resolve.py`, `validate_dag.py` (150 lines: split), `node.py` |
| `stores/agents/interpretation.py` (370) | `planning/schema/`, `planning/grounding/`, `planning/rules/regex_intent.py`, `stores/llm/extract_json.py`, `planning/graph/interpret_node.py` |
| `stores/agents/worker.py` (366) | `tasks/mission_worker/` loop, pubsub, sweeps; handling in `controllers/mission/` |
| `stores/agents/prompts.py` (293) | `stores/llm/prompts/`: one file per template plus `render.py` |
| remaining files over 100 lines | split by the same rule in R2 |
| `benchmarks/` (2,517 in 8 files) | `scenarios/` per kind, `expectations/`, `evaluate/` (plan, runtime, parallelism), `controls/`, `runner/`, `report/`, `cli.py` |

## Verification

Every refactor commit passes the gates in constitution §3. Every feature task adds its own tests. F3 and F6 runs
use the approved local model only, with every call's messages saved beside the results.

## Risks

| Risk | Mitigation |
|---|---|
| Refactor breaks behaviour the tests do not cover | Baseline gates include M0 and CONTROL_* task rows, not only pytest |
| Mahmoud's parallel work conflicts with moved files | O1 agreed before R3; R1–R2 split in place first, in short-lived commits |
| Compact format hides a real model weakness | The old format stays as a benchmark arm |
| M0+ is written weak on purpose or by accident | One-day time box, written before the held-out set is opened, frozen by hash |
| 7B model too slow or weak for S6/S9 | Reported as a result; a larger model is a later, separate arm |
