# F3 run machine (2026-12-11, 04:43–05:13)

- GPU: NVIDIA GeForce RTX 3060 Laptop GPU, 6144 MiB, 570.195.03
- Model: Ollama qwen2.5:7b-instruct (id 845dbda0ea48), context 8192, container c5-ollama, 127.0.0.1:11434.
  5.4 GB loaded, 13% CPU / 87% GPU (does not fit the 6 GB card): see ollama-ps-*.txt.
- sim_mock, --runs 1, --llm-timeout 240, one run per case. Script: tests/run_f3.sh; summary: scripts/f3_summary.py.
- Latencies are comparable between the arms of this run only, not with C5 (GTX 1060 capped at 35 W).
  Output tokens do not depend on the machine.
- Commit of the code under test: a23c5a7 plus the staged and unstaged C6 F3 changes.
