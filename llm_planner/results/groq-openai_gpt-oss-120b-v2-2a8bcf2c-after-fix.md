# Benchmark groq-openai_gpt-oss-120b-v2-2a8bcf2c-after-fix

```
| scenario   | model                    | prompt      | runs | pass | 1st ok | shape | halluc | api  | retries | llm s med (max) | wait s | tokens (cached) |
|------------|--------------------------|-------------|------|------|--------|-------|--------|------|---------|-----------------|--------|-----------------|
| S5C replan | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 20   | -    | 11/20  | 0/20  | 9/20   | 0/20 | 0.45    | 1.47 (2.36)     | 13     | 7674 (71%)      |

Most common first-answer mistakes (runs with that mistake):
  S5C replan groq/openai/gpt-oss-120b v2-2a8bcf2c: false infeasible 9

Missions on mock robots (sim time; replans = cloud re-evaluations per mission, filtered = events dropped by the code filter):
| scenario | plan                                          | faults             | runs | pass  | completed | replans | replan llm s | filtered | mission s (median) | parallel | steps done |
|----------|-----------------------------------------------|--------------------|------|-------|-----------|---------|--------------|----------|--------------------|----------|------------|
| S5C      | reference (replans: groq/openai/gpt-oss-120b) | mir1:offline_at=20 | 20   | 20/20 | 20/20     | 1       | 1.48         | 0        | 401.5              | -        | 80/160     |

saved /home/tasneem/NU-CE27-Grad-Project/llm_planner/tools/../logs/bench/groq-openai_gpt-oss-120b-v2-2a8bcf2c-after-fix.csv

```
