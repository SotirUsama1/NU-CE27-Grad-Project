# Quickstart: verify C2b

From `backend/`, always with `OPENAI_API_KEY=` and disposable services (never 5432/6379):

1. Catalog: `python3 scripts/build_box_catalog.py --check` → exit 0.
2. Unit + DB tests: start throwaway Postgres/Redis (as `C1b qs/step9.sh` does), export `DATABASE_URL`/`REDIS_URL`,
   then `python3 -m pytest -q regression_tests/test_box_catalog.py regression_tests/test_box_requirements.py`.
3. Impact report: `PYTHONPATH=src python3 -m benchmarks.box_feasibility` (markdown table, 12 scenarios).
4. Gates: ruff check + format --check on changed/new backend files; pyright on `src benchmarks scripts` and the
   new tests; full suite = 355 + N, 0 failures, skips exactly the two known ones.
5. sim_mock M0 benchmark with the real fleet over the 12 scenarios (throwaway services), results in
   `docs/plans/C2b-box-grounding/runs/`.

All of 1, 2 and 4 in one gated script: `bash docs/plans/C2b-box-grounding/qs/gate.sh`. It starts and stops its own
disposable services, checks the protected test is byte-identical to HEAD, writes `runs/suite.xml`, and prints
`GATE PASS`.
