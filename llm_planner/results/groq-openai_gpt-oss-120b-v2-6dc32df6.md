# Benchmark groq-openai_gpt-oss-120b-v2-6dc32df6

```
| scenario   | model                    | prompt      | runs | pass  | 1st ok | shape | halluc | api  | retries | llm s med (max) | wait s | tokens (cached) |
|------------|--------------------------|-------------|------|-------|--------|-------|--------|------|---------|-----------------|--------|-----------------|
| S1         | groq/openai/gpt-oss-120b | v2-6dc32df6 | 20   | 20/20 | 20/20  | 0/20  | 0/20   | 0/20 | 0.00    | 1.82 (2.35)     | 20     | 4357 (24%)      |
| S2         | groq/openai/gpt-oss-120b | v2-6dc32df6 | 20   | 20/20 | 18/20  | 0/20  | 2/20   | 0/20 | 0.10    | 2.41 (8.01)     | 13     | 4967 (64%)      |
| S4         | groq/openai/gpt-oss-120b | v2-6dc32df6 | 20   | 20/20 | 20/20  | 0/20  | 0/20   | 0/20 | 0.00    | 0.67 (1.15)     | 9      | 3828 (54%)      |
| S5B replan | groq/openai/gpt-oss-120b | v2-6dc32df6 | 10   | -     | 10/10  | 0/10  | 0/10   | 0/10 | 0.00    | 1.9 (2.45)      | 7      | 4634 (70%)      |

Most common first-answer mistakes (runs with that mistake):
  S2 groq/openai/gpt-oss-120b v2-6dc32df6: no move-away (place occupied) 1, jackal over 8 m 1

Missions on mock robots (sim time; replans = cloud re-evaluations per mission, filtered = events dropped by the code filter):
| scenario | plan                                          | faults                   | runs | pass  | completed | replans | replan llm s | filtered | mission s (median) | parallel | steps done |
|----------|-----------------------------------------------|--------------------------|------|-------|-----------|---------|--------------|----------|--------------------|----------|------------|
| S5A      | reference (replans: groq/openai/gpt-oss-120b) | husky1:recover_on_step=2 | 20   | 20/20 | 20/20     | 0       | -            | 2        | 235.6              | 1.84     | 80/80      |
| S5B      | reference (replans: groq/openai/gpt-oss-120b) | husky1:stuck_on_step=2   | 10   | 10/10 | 10/10     | 1       | 1.9          | 0        | 270.1              | -        | 40/70      |

saved /home/tasneem/NU-CE27-Grad-Project/llm_planner/tools/../logs/bench/groq-openai_gpt-oss-120b-v2-6dc32df6.csv

```
