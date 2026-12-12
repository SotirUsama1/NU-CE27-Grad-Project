# Warehouse benchmark (gazebo)

Model: qwen2.5:7b-instruct

| config | cases | SR | GCR | DSR | RU | Exe | VCR | EscR | LLM_Calls | Total_Tokens | Plan_Latency_ms | Makespan_s | capability_violations | SR_feasible | RejR | CRR | SR_std_runs | runs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M2_CYBERSCAPE_FULL | 1 | 0.000 | 0.667 | 1.000 | 0.500 | 1.000 | 0 | 0.000 | 4 | 14303 | 14484.435 | 205.117 | 0 | 0.000 | 0.000 | 0.000 | 0.000 | 1 |

SR_feasible: success on missions expected to complete. RejR: missions expected to be rejected that were rejected. CRR: those rejected for the expected reason (SR counts only these). SR_std_runs: standard deviation of SR across runs.

## Failure stages (cases per first cause)

| config | execution_timeout |
| --- | --- |
| M2_CYBERSCAPE_FULL | 1 |

## C5 planning verdicts (n/N)

| config | scenario | runs | first_try_semantic | accepted_semantic | correct_rejection | execution | three_way_overlap | makespan_s_successful | plan_latency_ms_mean | tokens_mean | timeouts |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M2_CYBERSCAPE_FULL | L_EASY_SEQUENTIAL | 1 | 1/1 | 1/1 | - | 0/1 | - | [] | 14484.4 | 14303 | 0 |

first_try_semantic: the first model answer is a correct plan (or, for an infeasible case, a reasoned infeasible answer). accepted_semantic: the plan the system accepted. execution: both shipments completed correctly. three_way_overlap: three robots ran tasks over a common interval.
