# Benchmark groq-openai_gpt-oss-120b-v2-2a8bcf2c

```
| scenario    | model                    | prompt      | runs | pass  | 1st ok | shape | halluc | api  | retries | llm s med (max) | wait s | tokens (cached) |
|-------------|--------------------------|-------------|------|-------|--------|-------|--------|------|---------|-----------------|--------|-----------------|
| S1          | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 20   | 20/20 | 20/20  | 0/20  | 0/20   | 0/20 | 0.00    | 1.13 (2.41)     | 16     | 4637 (44%)      |
| S1H         | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 20   | 20/20 | 20/20  | 0/20  | 0/20   | 0/20 | 0.00    | 1.39 (1.89)     | 17     | 5184 (51%)      |
| S2          | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 20   | 20/20 | 20/20  | 0/20  | 0/20   | 0/20 | 0.00    | 0.97 (13.11)    | 7      | 4299 (70%)      |
| S2H         | groq/openai/gpt-oss-120b | v2-4aa2be9f | 22   | 20/22 | 16/22  | 0/22  | 4/22   | 2/22 | 0.18    | 1.57 (3.42)     | 38     | 5152 (50%)      |
| S3          | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 20   | 20/20 | 20/20  | 0/20  | 0/20   | 0/20 | 0.00    | 0.97 (2.07)     | 12     | 3919 (51%)      |
| S4          | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 20   | 20/20 | 20/20  | 0/20  | 0/20   | 0/20 | 0.00    | 0.67 (4.13)     | 5      | 4062 (70%)      |
| S4P         | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 20   | 20/20 | 20/20  | 0/20  | 0/20   | 0/20 | 0.00    | 0.61 (1.87)     | 10     | 4105 (62%)      |
| S5B replan  | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 20   | -     | 15/20  | 0/20  | 5/20   | 0/20 | 0.25    | 1.74 (4.37)     | 9      | 6458 (83%)      |
| S5C replan  | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 22   | -     | 20/22  | 0/22  | 0/22   | 2/22 | 0.00    | 1.32 (1.65)     | 36     | 4813 (61%)      |
| S5C2 replan | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 24   | -     | 20/24  | 0/24  | 0/24   | 4/24 | 0.00    | 0.71 (3.49)     | 66     | 4712 (53%)      |
| S6 replan   | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 20   | -     | 20/20  | 0/20  | 0/20   | 0/20 | 0.00    | 1.15 (1.57)     | 6      | 4710 (86%)      |
| S6R replan  | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 20   | -     | 20/20  | 0/20  | 0/20   | 0/20 | 0.00    | 1.01 (1.39)     | 17     | 5760 (56%)      |
| S7B1        | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 4    | 4/4   | 4/4    | 0/4   | 0/4    | 0/4  | 0.00    | 1.48 (2.32)     | 4      | 5180 (68%)      |
| S7B2        | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 4    | 4/4   | 3/4    | 0/4   | 1/4    | 0/4  | 0.25    | 1.57 (2.42)     | 20     | 6570 (59%)      |
| S7B3        | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 4    | 4/4   | 4/4    | 0/4   | 0/4    | 0/4  | 0.00    | 1.41 (1.43)     | 12     | 5257 (69%)      |
| S7B4        | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 4    | 3/4   | 4/4    | 0/4   | 0/4    | 0/4  | 0.00    | 1.52 (1.75)     | 14     | 5394 (68%)      |
| S7B5        | groq/openai/gpt-oss-120b | v2-2a8bcf2c | 4    | 4/4   | 4/4    | 0/4   | 0/4    | 0/4  | 0.00    | 1.45 (1.47)     | 12     | 5223 (69%)      |

Most common first-answer mistakes (runs with that mistake):
  S2H groq/openai/gpt-oss-120b v2-4aa2be9f: drop at a non-drop place 3, no move-away (place occupied) 3, api error 2, jackal over its carry limit 1
  S5B replan groq/openai/gpt-oss-120b v2-2a8bcf2c: missing resume 4, resume on a failed/new task 1
  S5C replan groq/openai/gpt-oss-120b v2-2a8bcf2c: api error 2
  S5C2 replan groq/openai/gpt-oss-120b v2-2a8bcf2c: api error 4
  S7B2 groq/openai/gpt-oss-120b v2-2a8bcf2c: pick at wrong place 1

Missions on mock robots (sim time; replans = cloud re-evaluations per mission, filtered = events dropped by the code filter):
| scenario | plan                                          | faults                   | runs | pass  | completed | replans | replan llm s | filtered | mission s (median) | parallel | steps done |
|----------|-----------------------------------------------|--------------------------|------|-------|-----------|---------|--------------|----------|--------------------|----------|------------|
| S5A      | reference (replans: groq/openai/gpt-oss-120b) | husky1:recover_on_step=2 | 20   | 20/20 | 20/20     | 0       | -            | 2        | 235.6              | 1.84     | 80/80      |
| S5B      | reference (replans: groq/openai/gpt-oss-120b) | husky1:stuck_on_step=2   | 20   | 20/20 | 20/20     | 1       | 1.74         | 0        | 270.6              | -        | 98/158     |
| S5C      | reference (replans: groq/openai/gpt-oss-120b) | mir1:offline_at=20       | 22   | 19/22 | 19/22     | 1       | 1.27         | 0        | 400.3              | -        | 76/164     |
| S5C2     | reference (replans: groq/openai/gpt-oss-120b) | jackal1:offline_at=60    | 24   | 20/24 | 0/24      | 1       | 0.69         | 0        | -                  | -        | 0/48       |
| S6       | reference (replans: groq/openai/gpt-oss-120b) | none                     | 20   | 20/20 | 20/20     | 1       | 1.15         | 0        | 232.2              | -        | 60/120     |
| S6R      | reference (replans: groq/openai/gpt-oss-120b) | none                     | 20   | 20/20 | 20/20     | 1       | 1.0          | 0        | 274.8              | -        | 40/60      |

saved /home/tasneem/NU-CE27-Grad-Project/llm_planner/tools/../logs/bench/groq-openai_gpt-oss-120b-v2-2a8bcf2c.csv

```
