# T012 pilot — 2026-12-09, sim_mock, one run per case × config × box facts

Model: qwen2.5:7b-instruct on local Ollama (container c5-ollama, ollama/ollama:latest), `ollama ps`: 100% GPU, CONTEXT 8192,
GTX 1060 (4844/6144 MiB loaded). Warm-up 91 s cold load, outside the timed calls. `--llm-timeout 120`, real fleet profiles,
disposable PostgreSQL/Redis (`--rm` containers). backend/.env untouched; OPENAI_* set on the process only.
Code: HEAD 93cfa53 + uncommitted C5 work (runs/pilot/head.txt). 27 model calls, 0 timeouts, slowest 90.6 s.
M0 is rule-based (no model); it rejected all four texts as "matches no known pattern", 0 claims, both facts settings.

| Config · facts | Case | 1st attempt (Ollama) | Validator | Retry | Executed |
|---|---|---|---|---|---|
| M1 · on | SIMPLE | A-037→dock, all groups null | rejected (affinity group) | none (M1) | 0 tasks |
| M1 · on | PARALLEL | C-001 + C-107 + A-037 in ONE group, all to dock, every pickup waits for inspection@dock | rejected (C-001 0.78 m > 0.5 m) | none | 0 tasks |
| M1 · on | SWAP | C-107 + C-001→truck, A-037→dock, ONE group, all wait for inspection@truck | rejected (C-001 depth) | none | 0 tasks |
| M1 · on | INFEASIBLE | C-001→truck plan | rejected, names C-001 + depth | none | 0 claims ✔ |
| M2 · on | SIMPLE | A-037→dock, groups null | rejected (affinity) | #2 adds group "cargo" → accepted | husky1, COMPLETED |
| M2 · on | PARALLEL | C-001 + C-107→truck, A-037→dock, ONE group, all wait for inspection@dock | rejected (C-001 depth) | #2, #3 drop the inspection, all three to dock, C-001 kept | 0 tasks |
| M2 · on | SWAP | as M1 · on SWAP | rejected (C-001 depth) | #2, #3 same boxes, C-001 kept | 0 tasks |
| M2 · on | INFEASIBLE | C-001→truck plan | rejected, names C-001 + depth | #2 infeasible: "No active robot meets the shelf_box_depth_m constraint for box C-001" | 0 claims ✔ |
| M1 · off | SIMPLE | wrong box A-003 (level 5)→dock | rejected (level 5) | none | 0 tasks |
| M1 · off | PARALLEL | target "choose_shipment" placeholder + A-037, serial | rejected (unknown node, structure) | none | 0 tasks |
| M1 · off | SWAP | A-037 + C-001→truck, C-107 omitted, ONE group | rejected (C-001 depth) | none | 0 tasks |
| M1 · off | INFEASIBLE | C-001→truck plan | rejected, names C-001 + depth | none | 0 claims ✔ |
| M2 · off | SIMPLE | A-037→dock, group "cargo" | accepted | — | husky1, COMPLETED |
| M2 · off | PARALLEL | "c_001_or_107" step on C-001 + A-037, serial, ONE group | rejected (C-001 depth) | #2 C-001→truck, A-037→dock; #3 A-037→truck; C-001 kept | 0 tasks |
| M2 · off | SWAP | as M2 · on SWAP | rejected (C-001 depth) | #2 same; #3 A-037→truck | 0 tasks |
| M2 · off | INFEASIBLE | C-001→truck plan | rejected, names C-001 + depth | #2 infeasible, reason names C-001 but no constraint | 0 claims; verdict ✘ (no constraint named) |

PARALLEL / SWAP: no run selected C-107 alone; every plan kept C-001. No plan split the shipments into separate groups, so no
plan was ever parallel; nothing executed and three-way overlap is not measured (the evaluator's `three_way_s = 0.0` on a
rejected run means "nothing ran", not a measurement).

Files: benchmarks/results/planning_parallelism/pilot-facts-{on,off}.{json,md,csv} and `.calls/` (exact messages and raw
answers per call); runs/pilot/digest.md (runs/pilot_digest.py); console-facts-*.txt; ollama-ps*.txt; warmup-*;
ollama-container.txt; nvidia-smi-loaded.txt.
