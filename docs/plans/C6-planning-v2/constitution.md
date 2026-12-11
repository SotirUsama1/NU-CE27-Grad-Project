# Constitution: CyberScape backend code rules (proposed with C6)

Applies to `backend/src`, `backend/benchmarks` and `backend/regression_tests` from C6 on. A rule changes only
by editing this file in a reviewed commit.

## 1. MVC layers

The backend keeps its MVC layout. Every module belongs to exactly one layer.

| Layer | Folder | Does | Never does |
|---|---|---|---|
| View | `routes/`, `routes/schemes/` | HTTP in/out: check the request with a scheme, call one controller method, shape the response | business rules, SQL, calls to ROS, Redis or the LLM |
| Controller | `controllers/` | one use case each: mission intake, LLM planning, validation, recovery, dispatch decisions, robot and override actions | HTTP details, raw SQL, socket or protocol details |
| Model | `models/` | data: SQL per table, enums, plain records | decisions that need the fleet, the plan or the LLM |
| Store | `stores/` | adapters to outside systems: LLM client and prompt rendering, ROS bridge, Redis, topo graph file | business decisions |
| Task | `tasks/` | background loops: dispatcher, heartbeat, mission worker. Loop, schedule, hand over | decisions (they call controllers) |
| Helper | `helpers/` | config, dependency wiring, pure utilities | importing controllers, models, stores or tasks (except `helpers/dependencies.py`) |

Import direction (enforced by `regression_tests/test_layers.py`), each layer may also import itself, `helpers`
and `utils`:

| Layer | May import |
|---|---|
| routes | controllers, `models.enums` |
| controllers | models, stores |
| tasks | controllers, stores (pub/sub, clients) |
| stores | models (records only) |
| models, helpers | nothing else |

`main.py` and `helpers/dependencies.py` wire everything together and may import any layer. A controller that
needs a task object (for example the dispatcher) gets it injected; it does not import it. Imports under
`if TYPE_CHECKING:` do not count.

## 2. Small files

- **At most 100 lines per `.py` file** (physical lines, docstrings and blanks included). A test fails on any
  file over the limit. Aim for 80.
- One job per file. The file name says the job (`claim_task.py`, `validate_groups.py`), not the layer.
- Functions aim for 40 lines or fewer. Review checks this; no test does.
- A module that outgrows the limit becomes a package. Its `__init__.py` exports the public names and nothing
  else. Old module paths are removed and callers are updated in the same commit: no shim modules.
- Exempt: `regression_tests/test_stress_failures.py` (protected, must stay byte-identical), generated data files,
  `sql/schema.sql`.

## 3. Refactoring keeps behaviour

A refactor commit changes structure only. `bash tests/run_baseline.sh compare` must exit 0 before the next one
starts. It checks, against `runs/baseline/`:

- `pytest`: the same passed/failed set
- benchmark M0 on the historical twelve cases and `CONTROL_PARALLEL` / `CONTROL_SEQUENTIAL` on the EASY cases
  in sim_mock: the same verdicts and task rows (IDs, times, latencies, overlap seconds, robot choice and robot
  utilisation RU excluded: they vary between identical runs)
- `pyright` (with `PYTHONPATH=src:.`) on `src/` and `benchmarks/`: 0 errors, as at the start
- `ruff check` and `ruff format --check`: no finding that is not in the baseline. The 25 findings at the start
  (13 of them CamelCase module names) may only go away; R3 ends with none.

A change that adds tests on purpose (a new test file) re-records the baseline in the same commit.

A behaviour change goes in its own commit, with its own test.

## 4. Benchmark honesty

- Ground truth (expected plans, expected answers) lives in `benchmarks/` and is never imported by `src/`.
- `src/` contains no scenario IDs and no logic keyed to a benchmark case.
- The held-out mission set is not read by whoever tunes prompts or rules until both are frozen (commit hash
  recorded).
- Results are reported for every arm, including the cases where the rule planner equals or beats the LLM.

## 5. Workflow

- One task, one local commit, made when the branch owner asks. No push without the owner's approval.
- `.agents/Agents.md` still applies: no unused imports or dead code; lint, type check and tests pass before a
  task is done.
