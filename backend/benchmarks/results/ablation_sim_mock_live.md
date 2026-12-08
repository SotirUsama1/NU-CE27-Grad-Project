# Warehouse benchmark (sim_mock)

Model: nvidia/nemotron-3.5-super-vl:free

| config | cases | SR | GCR | DSR | RU | Exe | VCR | EscR | LLM_Calls | Total_Tokens | Plan_Latency_ms | Makespan_s | capability_violations |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0_RULE_BASED | 12 | 0.333 | 0.375 | 0.417 | 0.167 | 1.000 | 0 | 0.000 | 0 | 0 | 7.277 | 0.033 | 0 |
| M1_LLM_OPEN_LOOP | 12 | 0.333 | 0.375 | 0.417 | 0.167 | 0.917 | 0 | 0.000 | 1 | 3427.250 | 20582.921 | 0.033 | 0 |
| M2_CYBERSCAPE_FULL | 12 | 0.333 | 0.396 | 0.417 | 0.250 | 0.368 | 2 | 0.200 | 2.833 | 1788.833 | 70613.410 | 5.057 | 0 |
