Cells: plan right on first answer / accepted plan right / run right, of n; median first-call output
tokens.

| arm | S1 | S2 | S3 | S4 | S5 | S6 | S7 | S8 | S9 |
|---|---|---|---|---|---|---|---|---|---|
| M0 | 0/0/0 of 3; out - | 0/0/0 of 3; out - | 0/0/0 of 3; out - | 0/0/0 of 3; out - | 0/0/0 of 3; out - | 0/0/0 of 3; out - | 0/0/0 of 3; out - | 0/0/0 of 3; out - | 0/0/0 of 3; out - |
| M0_PLUS | 3/3/3 of 3; out 0 | 3/3/3 of 3; out 0 | 3/3/3 of 3; out 0 | 3/3/3 of 3; out 0 | 3/3/3 of 3; out 0 | 3/3/3 of 3; out 0 | 3/3/3 of 3; out 0 | 3/3/3 of 3; out 0 | 3/3/3 of 3; out 0 |
| LLM_COMPACT | 3/3/3 of 3; out 86 | 3/3/3 of 3; out 89 | 3/3/3 of 3; out 145 | 2/2/0 of 3; out 181 | 1/1/2 of 3; out 256 | 1/1/1 of 3; out 263 | 3/3/3 of 3; out 167 | 1/1/1 of 3; out 137 | 0/0/2 of 3; out 256 |
| LLM_OLD | 3/3/3 of 3; out 425 | 2/3/3 of 3; out 428 | 0/0/0 of 3; out 425 | 0/0/0 of 3; out 370 | 0/0/0 of 3; out 843 | 0/0/1 of 3; out 941 | 0/0/0 of 3; out 904 | 0/1/1 of 3; out 696 | 0/0/0 of 3; out 878 |

Held-out set written by Claude (reported apart):

| arm | S1 | S2 | S3 | S4 | S5 | S6 | S7 | S8 | S9 |
|---|---|---|---|---|---|---|---|---|---|
| M0 | 0/0/0 of 3; out - | 0/0/0 of 3; out - | 0/0/0 of 2; out - | 0/0/0 of 2; out - | 0/0/0 of 2; out - | 0/0/0 of 2; out - | 0/0/0 of 2; out - | 0/0/0 of 2; out - | 0/0/0 of 2; out - |
| M0_PLUS | 2/2/2 of 3; out 0 | 2/2/2 of 3; out 0 | 1/1/1 of 2; out 0 | 2/2/2 of 2; out 0 | 0/0/0 of 2; out 0 | 2/2/2 of 2; out 0 | 1/1/1 of 2; out 0 | 2/2/2 of 2; out 0 | 0/0/0 of 2; out 0 |
| LLM_COMPACT | 2/2/3 of 3; out 87 | 3/3/3 of 3; out 85 | 2/2/2 of 2; out 120 | 0/0/0 of 2; out 170 | 1/1/2 of 2; out 222 | 2/2/2 of 2; out 208 | 1/1/1 of 2; out 176 | 1/1/1 of 2; out 154 | 1/1/2 of 2; out 169 |
| LLM_OLD | 3/2/2 of 3; out 425 | 1/2/2 of 3; out 253 | 0/0/0 of 2; out 327 | 0/0/0 of 2; out 284 | 1/0/0 of 2; out 655 | 0/0/1 of 2; out 814 | 0/0/0 of 2; out 927 | 0/1/1 of 2; out 546 | 0/0/0 of 2; out 944 |

Median first-call latency (s): {'M0': '-', 'M0_PLUS': '0', 'LLM_COMPACT': '5', 'LLM_OLD': '25'}

SC-002 on 4 EASY cases: median first-call output tokens LLM_OLD=646.0, LLM_COMPACT=222.0; plan_first correct LLM_OLD=1, LLM_COMPACT=2 -> PASS
