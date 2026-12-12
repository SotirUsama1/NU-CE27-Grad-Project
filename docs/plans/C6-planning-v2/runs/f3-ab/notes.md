# F3 rerun after T015b + T015c (2026-12-11, LLM_COMPACT only, same 22 cases, same machine as runs/f3)

| kind | before (runs/f3) | after | what changed |
|---|---|---|---|
| S1 | 3/3/3 | 0/3/3 | all 3 first answers end in junk after the steps (`]-lnd>`, `]yyyyMMddHHmmssSSS}`): JSON parse error, plan itself right; the retry fixes it |
| S2 | 2/3/3 | 2/3/3 | one junk tail, as S1 |
| S3 | 0/0/0 | 3/3/3 | robots_that_can_carry: the model picks D-006 |
| S4 | 0/2/2 | 1/2/2 | two first answers still pick C-001 (no carrier) |
| S5 | 0/0/2 | 1/1/3 | EASY_SEQUENTIAL right; EASY_PARALLEL(_TRUCK_GATE) still put "after" on the PICK; EASY_SIMPLE junk tail |
| S6 | 0/0/0 | 1/2/2 | one PLACE on the slot before the other PICK (retry fixes); one sends D-006 to zone_a |
| S9 | 0/0/0 | 1/1/2 | one gates both PICKs; one names box_a_007 (not in the mission) |

Median first-call latency 9 s -> 4 s. Median first-call input tokens 2804 -> 2983 (the carrier lists).
SC-002 (4 EASY cases): first plan right LLM_OLD 2 (runs/f3) vs LLM_COMPACT 1; median output tokens 216.5 -> still FAIL.
Of the 5 junk tails, EASY_SIMPLE alone would make it 2 vs 2.
