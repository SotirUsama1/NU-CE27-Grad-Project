# Warehouse benchmark (sim_mock)

Model: none

| config | cases | SR | GCR | DSR | RU | Exe | VCR | EscR | LLM_Calls | Total_Tokens | Plan_Latency_ms | Makespan_s | capability_violations | SR_feasible | RejR | CRR | SR_std_runs | runs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0_RULE_BASED | 12 | 0.167 | 0.375 | 0.417 | 0.167 | 1.000 | 0 | 0.000 | 0 | 0 | 115.823 | 0.081 | 0 | 0.200 | 1 | 0.000 | 0.000 | 1 |

SR_feasible: success on missions expected to complete. RejR: missions expected to be rejected that were rejected. CRR: those rejected for the expected reason (SR counts only these). SR_std_runs: standard deviation of SR across runs.

## Failure stages (cases per first cause)

| config | none | rule_parse |
| --- | --- | --- |
| M0_RULE_BASED | 2 | 10 |
