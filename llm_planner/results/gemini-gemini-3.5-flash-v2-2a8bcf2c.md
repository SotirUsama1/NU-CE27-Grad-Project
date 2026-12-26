# Benchmark gemini-gemini-3.5-flash-v2-2a8bcf2c

```
| scenario   | model                   | prompt      | runs | pass | 1st ok | shape | halluc | api   | retries | llm s med (max) | wait s | tokens (cached) |
|------------|-------------------------|-------------|------|------|--------|-------|--------|-------|---------|-----------------|--------|-----------------|
| S1H        | gemini/gemini-3.5-flash | v2-2a8bcf2c | 5    | 5/5  | 5/5    | 0/5   | 0/5    | 0/5   | 0.00    | 22.76 (29.33)   | 5      | 5351 (0%)       |
| S2H        | gemini/gemini-3.5-flash | v2-4aa2be9f | 5    | 5/5  | 5/5    | 0/5   | 0/5    | 0/5   | 0.00    | 21.92 (22.33)   | 1      | 4704 (0%)       |
| S4P        | gemini/gemini-3.5-flash | v2-2a8bcf2c | 19   | 5/19 | 5/19   | 0/19  | 0/19   | 14/19 | 0.00    | 22.69 (46.2)    | 82     | 1098 (0%)       |
| S5B replan | gemini/gemini-3.5-flash | v2-2a8bcf2c | 21   | -    | 1/21   | 0/21  | 0/21   | 20/21 | 0.00    | 12.52 (12.52)   | 105    | 245 (0%)        |

Most common first-answer mistakes (runs with that mistake):
  S4P gemini/gemini-3.5-flash v2-2a8bcf2c: api error 14
  S5B replan gemini/gemini-3.5-flash v2-2a8bcf2c: api error 20

Missions on mock robots (sim time; replans = cloud re-evaluations per mission, filtered = events dropped by the code filter):
| scenario | plan                                         | faults                 | runs | pass | completed | replans | replan llm s | filtered | mission s (median) | parallel | steps done |
|----------|----------------------------------------------|------------------------|------|------|-----------|---------|--------------|----------|--------------------|----------|------------|
| S5B      | reference (replans: gemini/gemini-3.5-flash) | husky1:stuck_on_step=2 | 21   | 1/21 | 1/21      | 1       | 0.0          | 0        | 609.9              | -        | 27/90      |

saved /home/tasneem/NU-CE27-Grad-Project/llm_planner/tools/../logs/bench/gemini-gemini-3.5-flash-v2-2a8bcf2c.csv

```
