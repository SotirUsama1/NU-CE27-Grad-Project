# Warehouse benchmark (sim_mock)

Model: none

| config | cases | SR | GCR | DSR | RU | Exe | VCR | EscR | LLM_Calls | Total_Tokens | Plan_Latency_ms | Makespan_s | capability_violations | SR_feasible | RejR | CRR | SR_std_runs | runs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0_PLUS | 48 | 0.833 | 0.899 | 0.917 | 0.833 | 1.000 | 0 | 0.000 | 1.104 | 0 | 31.055 | 0.268 | 0 | 0.857 | 0.000 | 0.000 | 0.000 | 1 |

SR_feasible: success on missions expected to complete. RejR: missions expected to be rejected that were rejected. CRR: those rejected for the expected reason (SR counts only these). SR_std_runs: standard deviation of SR across runs.

## Failure stages (cases per first cause)

| config | none | planner_infeasible | goal_mismatch |
| --- | --- | --- | --- |
| M0_PLUS | 40 | 2 | 6 |

## C5 planning verdicts (n/N)

| config | scenario | runs | first_try_semantic | accepted_semantic | correct_rejection | execution | three_way_overlap | makespan_s_successful | plan_latency_ms_mean | tokens_mean | timeouts |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0_PLUS | EASY_SIMPLE | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.247] | 36.9 | 0 | 0 |
| M0_PLUS | EASY_PARALLEL | 1 | 1/1 | 1/1 | - | 1/1 | 0/1 | [0.365] | 31.3 | 0 | 0 |
| M0_PLUS | EASY_PARALLEL_TRUCK_GATE | 1 | 1/1 | 1/1 | - | 1/1 | 0/1 | [0.344] | 29.6 | 0 | 0 |
| M0_PLUS | EASY_SEQUENTIAL | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.33] | 33.2 | 0 | 0 |
| M0_PLUS | S1_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.228] | 28.1 | 0 | 0 |
| M0_PLUS | S1_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.231] | 60.4 | 0 | 0 |
| M0_PLUS | S1_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.23] | 28.5 | 0 | 0 |
| M0_PLUS | S2_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.228] | 28.0 | 0 | 0 |
| M0_PLUS | S2_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.249] | 28.1 | 0 | 0 |
| M0_PLUS | S2_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.247] | 27.9 | 0 | 0 |
| M0_PLUS | S3_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.225] | 28.3 | 0 | 0 |
| M0_PLUS | S3_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.228] | 27.8 | 0 | 0 |
| M0_PLUS | S3_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.251] | 29.2 | 0 | 0 |
| M0_PLUS | S4_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.282] | 30.0 | 0 | 0 |
| M0_PLUS | S4_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.259] | 28.3 | 0 | 0 |
| M0_PLUS | S4_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.263] | 28.1 | 0 | 0 |
| M0_PLUS | S6_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.41] | 29.8 | 0 | 0 |
| M0_PLUS | S6_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.378] | 29.9 | 0 | 0 |
| M0_PLUS | S6_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.4] | 30.7 | 0 | 0 |
| M0_PLUS | S7_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.25] | 29.8 | 0 | 0 |
| M0_PLUS | S7_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.251] | 28.9 | 0 | 0 |
| M0_PLUS | S7_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.227] | 29.6 | 0 | 0 |
| M0_PLUS | S8_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.283] | 28.6 | 0 | 0 |
| M0_PLUS | S8_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.281] | 30.7 | 0 | 0 |
| M0_PLUS | S8_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.262] | 28.8 | 0 | 0 |
| M0_PLUS | S9_1 | 1 | 1/1 | 1/1 | - | 1/1 | 0/1 | [0.364] | 33.4 | 0 | 0 |
| M0_PLUS | S9_2 | 1 | 1/1 | 1/1 | - | 1/1 | 0/1 | [0.389] | 31.4 | 0 | 0 |
| M0_PLUS | S9_3 | 1 | 1/1 | 1/1 | - | 1/1 | 0/1 | [0.382] | 31.2 | 0 | 0 |
| M0_PLUS | HC_S1_1 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 67.2 | 0 | 0 |
| M0_PLUS | HC_S1_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.23] | 28.9 | 0 | 0 |
| M0_PLUS | HC_S1_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.268] | 28.2 | 0 | 0 |
| M0_PLUS | HC_S2_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.23] | 28.1 | 0 | 0 |
| M0_PLUS | HC_S2_2 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 22.3 | 0 | 0 |
| M0_PLUS | HC_S2_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.222] | 28.7 | 0 | 0 |
| M0_PLUS | HC_S3_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.232] | 32.7 | 0 | 0 |
| M0_PLUS | HC_S3_2 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 26.6 | 0 | 0 |
| M0_PLUS | HC_S4_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.251] | 34.2 | 0 | 0 |
| M0_PLUS | HC_S4_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.228] | 34.3 | 0 | 0 |
| M0_PLUS | HC_S5_1 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 29.7 | 0 | 0 |
| M0_PLUS | HC_S5_2 | 1 | 0/1 | 0/1 | - | 0/1 | 0/1 | [] | 30.2 | 0 | 0 |
| M0_PLUS | HC_S6_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.342] | 29.8 | 0 | 0 |
| M0_PLUS | HC_S6_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.384] | 28.7 | 0 | 0 |
| M0_PLUS | HC_S7_1 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 29.3 | 0 | 0 |
| M0_PLUS | HC_S7_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.25] | 28.0 | 0 | 0 |
| M0_PLUS | HC_S8_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.258] | 28.6 | 0 | 0 |
| M0_PLUS | HC_S8_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.268] | 28.1 | 0 | 0 |
| M0_PLUS | HC_S9_1 | 1 | 0/1 | 0/1 | - | 0/1 | 0/1 | [] | 31.5 | 0 | 0 |
| M0_PLUS | HC_S9_2 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 29.0 | 0 | 0 |

first_try_semantic: the first model answer is a correct plan (or, for an infeasible case, a reasoned infeasible answer). accepted_semantic: the plan the system accepted. execution: both shipments completed correctly. three_way_overlap: three robots ran tasks over a common interval.
