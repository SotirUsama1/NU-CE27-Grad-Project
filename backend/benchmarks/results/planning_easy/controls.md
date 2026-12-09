# Warehouse benchmark (sim_mock)

Model: none

| config | cases | SR | GCR | DSR | RU | Exe | VCR | EscR | LLM_Calls | Total_Tokens | Plan_Latency_ms | Makespan_s | capability_violations | SR_feasible | RejR | CRR | SR_std_runs | runs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CONTROL_PARALLEL | 4 | 1.000 | 1.000 | 1.000 | 0.792 | 1.000 | 0 | 0.000 | 1 | 0 | 148.530 | 2.381 | 0 | 1.000 | 0.000 | 0.000 | 0.000 | 1 |

SR_feasible: success on missions expected to complete. RejR: missions expected to be rejected that were rejected. CRR: those rejected for the expected reason (SR counts only these). SR_std_runs: standard deviation of SR across runs.

## Failure stages (cases per first cause)

| config | none |
| --- | --- |
| CONTROL_PARALLEL | 4 |

## C5 planning verdicts (n/N)

| config | scenario | runs | first_try_semantic | accepted_semantic | correct_rejection | execution | three_way_overlap | makespan_s_successful | plan_latency_ms_mean | tokens_mean | timeouts |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CONTROL_PARALLEL | EASY_SIMPLE | 1 | 1/1 | 1/1 | - | 1/1 | - | [0.798] | 138.9 | 0 | 0 |
| CONTROL_PARALLEL | EASY_PARALLEL | 1 | 1/1 | 1/1 | - | 1/1 | 0/1 | [4.499] | 141.5 | 0 | 0 |
| CONTROL_PARALLEL | EASY_SWAP | 1 | 1/1 | 1/1 | - | 1/1 | 1/1 | [2.325] | 196.8 | 0 | 0 |
| CONTROL_PARALLEL | EASY_SEQUENTIAL | 1 | 1/1 | 1/1 | - | 1/1 | - | [1.903] | 116.9 | 0 | 0 |

first_try_semantic: the first model answer is a correct plan (or, for an infeasible case, a reasoned infeasible answer). accepted_semantic: the plan the system accepted. execution: both shipments completed correctly. three_way_overlap: three robots ran tasks over a common interval.
