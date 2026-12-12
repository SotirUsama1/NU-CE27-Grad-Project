Cells: plan right on first answer / accepted plan right / run right, of n; median first-call output
tokens.

| arm | S1 | S2 | S3 | S4 | S5 | S6 | S9 |
|---|---|---|---|---|---|---|---|
| M0 | 0/0/0 of 3; out - | 0/0/0 of 3; out - | 0/0/0 of 3; out - | 0/0/0 of 3; out - | 0/0/0 of 3; out - | 0/0/0 of 3; out - | 0/0/0 of 3; out - |
| LLM_COMPACT | 3/3/3 of 3; out 84 | 2/3/3 of 3; out 95 | 0/0/0 of 3; out 125 | 0/2/2 of 3; out 151 | 0/0/2 of 3; out 223 | 0/0/0 of 3; out 236 | 0/0/0 of 3; out 272 |
| LLM_OLD | 3/3/3 of 3; out 425 | 2/3/3 of 3; out 429 | 0/0/0 of 3; out 426 | 0/0/0 of 3; out 406 | 1/2/2 of 3; out 786 | 0/0/1 of 3; out 941 | 0/0/0 of 3; out 835 |

Median first-call latency (s): {'M0': '-', 'LLM_COMPACT': '9', 'LLM_OLD': '17'}

SC-002 on 4 EASY cases: median first-call output tokens LLM_OLD=457, LLM_COMPACT=199.5; plan_first correct LLM_OLD=2, LLM_COMPACT=1 -> FAIL
