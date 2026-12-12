# Warehouse benchmark (sim_mock)

Model: qwen2.5:7b-instruct

| config | cases | SR | GCR | DSR | RU | Exe | VCR | EscR | LLM_Calls | Total_Tokens | Plan_Latency_ms | Makespan_s | capability_violations | SR_feasible | RejR | CRR | SR_std_runs | runs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M2_CYBERSCAPE_FULL | 48 | 0.792 | 0.905 | 0.969 | 0.833 | 0.931 | 1 | 0.000 | 1.229 | 4175.333 | 6295.446 | 1.108 | 0 | 0.786 | 0.000 | 0.000 | 0.000 | 1 |

SR_feasible: success on missions expected to complete. RejR: missions expected to be rejected that were rejected. CRR: those rejected for the expected reason (SR counts only these). SR_std_runs: standard deviation of SR across runs.

## Failure stages (cases per first cause)

| config | none | planner_infeasible | validator | execution | goal_mismatch |
| --- | --- | --- | --- | --- | --- |
| M2_CYBERSCAPE_FULL | 38 | 1 | 2 | 3 | 4 |

## C5 planning verdicts (n/N)

| config | scenario | runs | first_try_semantic | accepted_semantic | correct_rejection | execution | three_way_overlap | makespan_s_successful | plan_latency_ms_mean | tokens_mean | timeouts |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M2_CYBERSCAPE_FULL | EASY_SIMPLE | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.25] | 3762.5 | 3074 | 0 |
| M2_CYBERSCAPE_FULL | EASY_PARALLEL | 1 | 0/1 | 0/1 | - | 0/1 | 0/1 | [] | 6936.5 | 3345 | 0 |
| M2_CYBERSCAPE_FULL | EASY_PARALLEL_TRUCK_GATE | 1 | 0/1 | 0/1 | - | 1/1 | 0/1 | [0.383] | 6586.5 | 3339 | 0 |
| M2_CYBERSCAPE_FULL | EASY_SEQUENTIAL | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.329] | 5950.3 | 3265 | 0 |
| M2_CYBERSCAPE_FULL | S1_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.226] | 3637.4 | 3061 | 0 |
| M2_CYBERSCAPE_FULL | S1_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.227] | 2212.7 | 3004 | 0 |
| M2_CYBERSCAPE_FULL | S1_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.226] | 2260.6 | 3013 | 0 |
| M2_CYBERSCAPE_FULL | S2_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.226] | 2264.6 | 3016 | 0 |
| M2_CYBERSCAPE_FULL | S2_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.251] | 2352.3 | 3015 | 0 |
| M2_CYBERSCAPE_FULL | S2_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.23] | 3738.6 | 3064 | 0 |
| M2_CYBERSCAPE_FULL | S3_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.252] | 5826.7 | 4492 | 0 |
| M2_CYBERSCAPE_FULL | S3_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.226] | 2735.2 | 3486 | 0 |
| M2_CYBERSCAPE_FULL | S3_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.251] | 5178.0 | 4501 | 0 |
| M2_CYBERSCAPE_FULL | S4_1 | 1 | 1/1 | 1/1 | - | 0/1 | - | [] | 5146.4 | 3230 | 0 |
| M2_CYBERSCAPE_FULL | S4_2 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 5813.8 | 3275 | 0 |
| M2_CYBERSCAPE_FULL | S4_3 | 1 | 1/1 | 1/1 | - | 0/1 | - | [] | 4822.3 | 3246 | 0 |
| M2_CYBERSCAPE_FULL | S6_1 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 22549.7 | 10607 | 0 |
| M2_CYBERSCAPE_FULL | S6_2 | 1 | 0/1 | 1/1 | - | 1/1 | - | [0.398] | 18465.4 | 10401 | 0 |
| M2_CYBERSCAPE_FULL | S6_3 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 6371.2 | 3296 | 0 |
| M2_CYBERSCAPE_FULL | S7_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.268] | 5042.9 | 3233 | 0 |
| M2_CYBERSCAPE_FULL | S7_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.251] | 4508.4 | 3238 | 0 |
| M2_CYBERSCAPE_FULL | S7_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.249] | 4675.9 | 3239 | 0 |
| M2_CYBERSCAPE_FULL | S8_1 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 3787.4 | 7502 | 0 |
| M2_CYBERSCAPE_FULL | S8_2 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 6212.8 | 7587 | 0 |
| M2_CYBERSCAPE_FULL | S8_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [19.006] | 3898.6 | 6470 | 0 |
| M2_CYBERSCAPE_FULL | S9_1 | 1 | 0/1 | 0/1 | - | 0/1 | 0/1 | [] | 9620.6 | 4771 | 0 |
| M2_CYBERSCAPE_FULL | S9_2 | 1 | 0/1 | 0/1 | - | 1/1 | 1/1 | [0.413] | 8951.7 | 3812 | 0 |
| M2_CYBERSCAPE_FULL | S9_3 | 1 | 0/1 | 0/1 | - | 1/1 | 0/1 | [0.472] | 9499.5 | 4767 | 0 |
| M2_CYBERSCAPE_FULL | HC_S1_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.262] | 4179.1 | 3012 | 0 |
| M2_CYBERSCAPE_FULL | HC_S1_2 | 1 | 0/1 | 0/1 | - | 1/1 | - | [0.322] | 6655.5 | 3096 | 0 |
| M2_CYBERSCAPE_FULL | HC_S1_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.266] | 4048.0 | 3005 | 0 |
| M2_CYBERSCAPE_FULL | HC_S2_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.232] | 3110.0 | 3015 | 0 |
| M2_CYBERSCAPE_FULL | HC_S2_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.253] | 4074.2 | 3019 | 0 |
| M2_CYBERSCAPE_FULL | HC_S2_3 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.227] | 5397.3 | 3052 | 0 |
| M2_CYBERSCAPE_FULL | HC_S3_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.231] | 5198.3 | 3389 | 0 |
| M2_CYBERSCAPE_FULL | HC_S3_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.268] | 3754.2 | 3508 | 0 |
| M2_CYBERSCAPE_FULL | HC_S4_1 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 18938.5 | 10407 | 0 |
| M2_CYBERSCAPE_FULL | HC_S4_2 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 4807.6 | 3177 | 0 |
| M2_CYBERSCAPE_FULL | HC_S5_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.352] | 7437.5 | 3267 | 0 |
| M2_CYBERSCAPE_FULL | HC_S5_2 | 1 | 0/1 | 0/1 | - | 1/1 | 0/1 | [0.435] | 8247.7 | 3348 | 0 |
| M2_CYBERSCAPE_FULL | HC_S6_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.476] | 9528.9 | 3311 | 0 |
| M2_CYBERSCAPE_FULL | HC_S6_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.395] | 5723.4 | 3222 | 0 |
| M2_CYBERSCAPE_FULL | HC_S7_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.256] | 6154.4 | 3261 | 0 |
| M2_CYBERSCAPE_FULL | HC_S7_2 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 6295.4 | 3245 | 0 |
| M2_CYBERSCAPE_FULL | HC_S8_1 | 1 | 1/1 | 1/1 | - | 1/1 | - | [4.885] | 4332.2 | 5880 | 0 |
| M2_CYBERSCAPE_FULL | HC_S8_2 | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 8817.2 | 7000 | 0 |
| M2_CYBERSCAPE_FULL | HC_S9_1 | 1 | 0/1 | 0/1 | - | 1/1 | 0/1 | [0.408] | 8542.4 | 3628 | 0 |
| M2_CYBERSCAPE_FULL | HC_S9_2 | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.262] | 4131.0 | 3225 | 0 |

first_try_semantic: the first model answer is a correct plan (or, for an infeasible case, a reasoned infeasible answer). accepted_semantic: the plan the system accepted. execution: both shipments completed correctly. three_way_overlap: three robots ran tasks over a common interval.
