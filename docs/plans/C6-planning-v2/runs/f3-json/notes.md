# F3 with JSON mode (2026-12-11, after T015b/T015c; LLM_COMPACT and LLM_OLD, same 22 dev cases)

The model server is asked for `response_format: {"type": "json_object"}` (OPENAI_JSON_MODE=1): Ollama then only
lets the model write valid JSON. Without it, 5 compact first answers ended in junk after the plan (runs/f3-ab).

| arm | first plan right of 22 | run right of 22 | EASY first right (of 4) | median EASY output tokens |
|---|---|---|---|---|
| LLM_COMPACT, no JSON mode (runs/f3-ab) | 9 | 18 | 1 | 216.5 |
| LLM_COMPACT, JSON mode | 15 | 18 | 3 | 215.5 |
| LLM_OLD, no JSON mode (runs/f3) | 6 | 9 | 2 | 457 |
| LLM_OLD, JSON mode | 7 | 9 | 3 | 649.5 |

SC-002: PASS with JSON mode (tokens 649.5 -> 215.5, -67 %; plan_first 3 vs 3). Decision: JSON mode on for every
LLM arm from here on (tests/run_f3.sh default JSON_MODE=1); the setting stays off by default in the backend.
