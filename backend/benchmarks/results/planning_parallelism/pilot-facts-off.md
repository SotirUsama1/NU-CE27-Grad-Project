# Warehouse benchmark (sim_mock)

Model: qwen2.5:7b-instruct

| config | cases | SR | GCR | DSR | RU | Exe | VCR | EscR | LLM_Calls | Total_Tokens | Plan_Latency_ms | Makespan_s | capability_violations | SR_feasible | RejR | CRR | SR_std_runs | runs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0_RULE_BASED | 4 | 0.000 | 0.250 | 0.500 | 0.000 | 1.000 | 0 | 0.000 | 0 | 0 | 51.123 | 0.000 | 0 | 0.000 | 1 | 0.000 | 0.000 | 1 |
| M1_LLM_OPEN_LOOP | 4 | 0.250 | 0.250 | 0.500 | 0.000 | 0.000 | 0 | 0.000 | 1 | 3604 | 30388.894 | 0.000 | 0 | 0.000 | 1 | 1.000 | 0.000 | 1 |
| M2_CYBERSCAPE_FULL | 4 | 0.500 | 0.500 | 0.500 | 0.250 | 0.250 | 0 | 0.000 | 2.250 | 10893.500 | 119079.842 | 1.672 | 0 | 0.333 | 1 | 1.000 | 0.000 | 1 |

SR_feasible: success on missions expected to complete. RejR: missions expected to be rejected that were rejected. CRR: those rejected for the expected reason (SR counts only these). SR_std_runs: standard deviation of SR across runs.

## Failure stages (cases per first cause)

| config | none | validator | rule_parse |
| --- | --- | --- | --- |
| M0_RULE_BASED | 0 | 0 | 4 |
| M1_LLM_OPEN_LOOP | 1 | 3 | 0 |
| M2_CYBERSCAPE_FULL | 2 | 2 | 0 |

## C5 planning verdicts (n/N)

| config | scenario | runs | first_try_semantic | accepted_semantic | correct_rejection | execution | three_way_overlap | makespan_s_successful | plan_latency_ms_mean | tokens_mean | timeouts |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0_RULE_BASED | PLAN_SIMPLE | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 17.4 | 0 | 0 |
| M0_RULE_BASED | PLAN_PARALLEL | 1 | 0/1 | 0/1 | - | 0/1 | 0/1 | [] | 60.8 | 0 | 0 |
| M0_RULE_BASED | PLAN_SWAP | 1 | 0/1 | 0/1 | - | 0/1 | 0/1 | [] | 61.0 | 0 | 0 |
| M0_RULE_BASED | PLAN_INFEASIBLE | 1 | 0/1 | - | 0/1 | - | - | [] | 65.3 | 0 | 0 |
| M1_LLM_OPEN_LOOP | PLAN_SIMPLE | 1 | 0/1 | 0/1 | - | 0/1 | - | [] | 12381.7 | 3222 | 0 |
| M1_LLM_OPEN_LOOP | PLAN_PARALLEL | 1 | 0/1 | 0/1 | - | 0/1 | 0/1 | [] | 46090.1 | 3941 | 0 |
| M1_LLM_OPEN_LOOP | PLAN_SWAP | 1 | 0/1 | 0/1 | - | 0/1 | 0/1 | [] | 45292.2 | 3919 | 0 |
| M1_LLM_OPEN_LOOP | PLAN_INFEASIBLE | 1 | 0/1 | - | 1/1 | - | - | [] | 17791.5 | 3334 | 0 |
| M2_CYBERSCAPE_FULL | PLAN_SIMPLE | 1 | 1/1 | 1/1 | - | 1/1 | - | [6.689] | 25467.6 | 3348 | 0 |
| M2_CYBERSCAPE_FULL | PLAN_PARALLEL | 1 | 0/1 | 0/1 | - | 0/1 | 0/1 | [] | 183974.7 | 15052 | 0 |
| M2_CYBERSCAPE_FULL | PLAN_SWAP | 1 | 0/1 | 0/1 | - | 0/1 | 0/1 | [] | 243173.2 | 18315 | 0 |
| M2_CYBERSCAPE_FULL | PLAN_INFEASIBLE | 1 | 0/1 | - | 0/1 | - | - | [] | 23703.8 | 6859 | 0 |

first_try_semantic: the first model answer is a correct plan (or, for an infeasible case, a reasoned infeasible answer). accepted_semantic: the plan the system accepted. execution: both shipments completed correctly. three_way_overlap: three robots ran tasks over a common interval.
