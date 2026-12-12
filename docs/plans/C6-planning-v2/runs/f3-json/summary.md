Cells: plan right on first answer / accepted plan right / run right, of n; median first-call output
tokens.

| arm | S1 | S2 | S3 | S4 | S5 | S6 | S9 |
|---|---|---|---|---|---|---|---|
| LLM_COMPACT | 3/3/3 of 3; out 83 | 3/3/3 of 3; out 86 | 3/3/3 of 3; out 140 | 1/2/2 of 3; out 93 | 2/2/3 of 3; out 247 | 1/2/2 of 3; out 241 | 1/1/2 of 3; out 243 |
| LLM_OLD | 3/3/3 of 3; out 425 | 2/3/3 of 3; out 425 | 0/0/0 of 3; out 423 | 0/0/0 of 3; out 411 | 2/2/2 of 3; out 842 | 0/0/1 of 3; out 947 | 0/0/0 of 3; out 883 |

Median first-call latency (s): {'LLM_COMPACT': '4', 'LLM_OLD': '17'}

SC-002 on 4 EASY cases: median first-call output tokens LLM_OLD=649.5, LLM_COMPACT=215.5; plan_first correct LLM_OLD=3, LLM_COMPACT=3 -> PASS
