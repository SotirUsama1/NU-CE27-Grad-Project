# F6 report (T020, US5 AC3, SC-003, SC-004), 2026-12-11 night run

Run: `HELDOUT=1 OUT=tests/runs/f6-full bash tests/run_f3.sh`, 07:36–08:30, sim_mock, one run per case, the frozen
prompt and M0+ (runs/freeze.md), qwen2.5:7b-instruct on Ollama (GTX 6 GB), JSON mode for the LLM arms, temperature 0.
Raw data: f6-full/*.json (every result, with its trace), f6-full/calls.tar.gz (every call's raw messages, SC-003),
f6-full/summary.md (per kind), f6-full/sets.md (per set). Nothing was left out (SC-004): all 48 cases × 4 arms.

Sets: **dev** = the 28 texts the prompt and M0+ were written against (S1–S9 × 3 + the 4 EASY cases; one EASY case
counts in no kind). **Held-out (Claude)** = 20 texts written by Claude after the freeze (T017), other boxes, racks,
places and wording (English, Egyptian Arabic, MSA, mixed, fragments). The user's own held-out set is still to come.

## Per arm × set

| arm | set | n | plan right, first answer | plan right, accepted | run right | first-call output tokens (median) | first-call latency s (median / p90) | planning calls per case |
|---|---|---|---|---|---|---|---|---|
| M0 | dev | 28 | 0 | 1 | 1 | – | – | 0 |
| M0 | held-out | 20 | 0 | 0 | 0 | – | – | 0 |
| M0+ | dev | 28 | **28** | 28 | 28 | 0 | 0 | 1.00 |
| M0+ | held-out | 20 | **12** | 12 | 12 | 0 | 0 | 1.00 |
| LLM compact | dev | 28 | 18 | 18 | 19 | 167.5 | 5.0 / 7.6 | 1.07 |
| LLM compact | held-out | 20 | **13** | 13 | **16** | 152 | 5.2 / 7.9 | 1.10 |
| LLM old format | dev | 28 | 6 | 8 | 9 | 460.5 | 22.5 / 51.1 | 1.86 |
| LLM old format | held-out | 20 | 5 | 5 | 6 | 441 | 25.4 / 50.2 | 1.95 |

## Per kind (first / accepted / run, of n; median first-call output tokens)

See f6-full/summary.md for the full table. Held-out, by kind:

| arm | S1 | S2 | S3 | S4 | S5 | S6 | S7 | S8 | S9 |
|---|---|---|---|---|---|---|---|---|---|
| M0+ | 2/2/2 of 3 | 2/2/2 of 3 | 1/1/1 of 2 | 2/2/2 of 2 | 0/0/0 of 2 | 2/2/2 of 2 | 1/1/1 of 2 | 2/2/2 of 2 | 0/0/0 of 2 |
| LLM compact | 2/2/3 of 3 | 3/3/3 of 3 | 2/2/2 of 2 | 0/0/0 of 2 | 1/1/2 of 2 | 2/2/2 of 2 | 1/1/1 of 2 | 1/1/1 of 2 | 1/1/2 of 2 |
| LLM old | 3/2/2 of 3 | 1/2/2 of 3 | 0/0/0 of 2 | 0/0/0 of 2 | 1/0/0 of 2 | 0/0/1 of 2 | 0/0/0 of 2 | 0/1/1 of 2 | 0/0/0 of 2 |

SC-002 (EASY, 4 cases): median output tokens old 646 → compact 222 (−66 %), first plan right old 1, compact 2: PASS.

## What failed, by the first check that failed

- **M0+** (8, all held-out): "dock staging area" read as the dock (HC_S1_1, HC_S5_1, HC_S5_2, HC_S7_1, HC_S9_1);
  MSA HC_S2_2 and an Arabic rack phrase HC_S3_2 matched no rule (infeasible); HC_S9_2 inspected the box, not the
  truck. Rules written against 28 texts do not carry to new wording: 100 % → 60 %.
- **LLM compact** (17 of 48): broken chains (5: a later step not waiting on the PICK of the same box, or an `after`
  to a step that is not there, HC_S4_1), the second delivery not gated on the inspection (S9, EASY_PARALLEL*:
  5), a box that should stay touched (S8: both boxes moved, 3), an inspection nobody asked for (2), one infeasible
  answer (HC_S7_2). S4 (one carriable box, one not) and S9 (gate on an inspection) are the weak kinds on both
  sets. Run right is above plan right (19 vs 18, 16 vs 13): the run check asks only that the right boxes end in the right places, so an extra inspection (HC_S1_2) or a gate missed in a run that happens to finish in order still passes it.
- **LLM old** (37 of 48): broken chains (16) and touched boxes (12); answers three times longer and five times
  slower, and almost two calls per case.

## Reading

1. Dev → held-out: the compact LLM holds (64 % → 65 % first plan right; run right 68 % → 80 %), M0+ drops
   (100 % → 60 %). On held-out the compact LLM is ahead of M0+ by one first plan and four runs. This held-out set
   is Claude's (less independent, D5 in night-report.md); the user's set is the real test.
2. The compact format is the gain over the old one on every axis: plan right ×2.5–3, tokens −64 %, latency −78 %.
3. Latency: median 5 s, p90 8 s per planning call on the 6 GB GPU (old format 23–25 s, p90 50 s).
4. What is left for the model: S4 and S9 (gating and partial choices). These are reasoning limits of a 7B
   model at temperature 0 with this prompt; the prompt is frozen, so no further tuning before the user's set.
